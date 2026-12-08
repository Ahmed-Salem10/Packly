"""Staff catalog administration (``/v1/admin/factories``, capabilities).

Phase 4, Step 4.1 makes these writes meet the mandatory staff-catalog rules
(requirements 8.7 S1–S8; technical design 4.5):

1. lock the organization rows involved (the factory's current org and, when
   ``org_id`` changes, the new one) in ascending id order;
2. lock the factory row;
3. conflict-of-interest check on every org involved (PD-25), link
   validation (S5) and the registered guards (the verification step adds
   the critical-field rules, PD-24);
4. write; 5. audit in the same session; 6. commit (or roll back everything).
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, Conflict, NotFound
from packly.core.pagination import Page, PageParams, paginate
from packly.modules.catalog import profile
from packly.modules.catalog.models import Capability, Factory, FactoryKind
from packly.modules.catalog.repository import (
    CapabilityRepository,
    FactoryRepository,
)
from packly.modules.catalog.schemas import (
    CapabilityCreate,
    CapabilityUpdate,
    FactoryCreate,
    FactoryUpdate,
)
from packly.modules.catalog.vocabulary import service as vocabulary
from packly.modules.identity.conflicts import ensure_no_conflict
from packly.modules.identity.models import Organizations, OrgType
from packly.modules.identity.repository import OrganizationRepository

_UNIQUE_CONFLICTS = {
    "uq_factories_wa_phone": ("A factory with this WhatsApp number already exists."),
    "uq_factories_org_id": ("This organization is already linked to another factory."),
}


class CatalogService:
    """Business rules for factories and their capabilities.

    Writes take a commit flag:

    commit=True:
        The service commits the transaction.

    commit=False:
        The caller commits (``IdemContext.complete()``), so the business
        operation, its audit events and the idempotency result are committed
        together.
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.factories = FactoryRepository(session)
        self.capabilities = CapabilityRepository(session)
        self.orgs = OrganizationRepository(session)

    # ---------------------------------------------------------
    # Factories
    # ---------------------------------------------------------

    async def create_factory(
        self,
        data: FactoryCreate,
        *,
        actor_id: uuid.UUID,
        commit: bool = True,
    ) -> Factory:
        fields = data.model_dump()

        async with self._unit_of_work(commit):
            org_id = fields.pop("org_id")
            await self._lock_orgs([org_id])
            governorate = await vocabulary.resolve(
                self.session, "governorate", fields.pop("governorate")
            )
            await self._ensure_wa_phone_free(fields["wa_phone"])
            after: list = []
            if org_id is not None:
                await self._ensure_org_linkable(org_id)
                await ensure_no_conflict(self.session, actor_id, org_id)
                after = await self._guards(
                    org_id, None, actor_id, {"org_id"}, created=True
                )

            factory = await self.factories.create_factory(
                **fields,
                org_id=org_id,
                governorate_id=governorate.id,
                updated_by=actor_id,
            )
            self._audit("factory.profile_created", factory, actor_id, org_id)
            if org_id is not None:
                self._audit("factory.linked", factory, actor_id, org_id)
            for callback in after:
                await callback()

        return await self._reload(factory.id)

    async def update_factory(
        self,
        factory_id: uuid.UUID,
        data: FactoryUpdate,
        *,
        actor_id: uuid.UUID,
        commit: bool = True,
    ) -> Factory:
        changes = data.model_dump(exclude_unset=True)

        async with self._unit_of_work(commit):
            factory = await self._lock_factory(factory_id, changes.get("org_id"))
            if not changes:
                return factory

            old_org = factory.org_id
            new_org = changes.get("org_id", old_org)
            if "governorate" in changes:
                value = await vocabulary.resolve(
                    self.session,
                    "governorate",
                    changes.pop("governorate"),
                    current_id=factory.governorate_id,
                )
                changes["governorate_id"] = value.id

            if "wa_phone" in changes:
                await self._ensure_wa_phone_free(
                    changes["wa_phone"],
                    current_factory_id=factory.id,
                )

            changed = {
                ("governorate" if k == "governorate_id" else k)
                for k, v in changes.items()
                if getattr(factory, k) != v
            }
            if not changed:
                return factory
            relinked = "org_id" in changed
            involved = sorted({o for o in (old_org, new_org) if o is not None})

            if relinked and new_org is not None:
                await self._ensure_org_linkable(new_org, current_factory_id=factory.id)
            for org_id in involved:
                await ensure_no_conflict(self.session, actor_id, org_id)
            after: list = []
            for org_id in involved:
                after += await self._guards(
                    org_id, factory.id, actor_id, changed, created=False
                )

            for key, value in changes.items():
                setattr(factory, key, value)
            factory.version += 1
            factory.updated_by = actor_id
            await self.session.flush()

            fields = sorted(changed - {"org_id"})
            if fields:
                self._audit(
                    "factory.profile_updated", factory, actor_id, new_org, fields=fields
                )
            if relinked:
                if old_org is not None:
                    self._audit("factory.unlinked", factory, actor_id, old_org)
                if new_org is not None:
                    self._audit("factory.linked", factory, actor_id, new_org)
            for callback in after:
                await callback()

        return await self._reload(factory_id)

    async def get_factory(
        self,
        factory_id: uuid.UUID,
    ) -> Factory:
        factory = await self.factories.get_with_capabilities(factory_id)

        if factory is None:
            raise NotFound("Factory")

        return factory

    async def list_factories(
        self,
        params: PageParams,
        *,
        governorate: str | None = None,
        active: bool | None = None,
        kind: FactoryKind | None = None,
    ) -> Page:
        """Cursor pagination without COUNT or capability loading."""

        governorate_id = None
        if governorate is not None:
            # A filter may name an inactive value (existing rows keep it).
            value, _ = vocabulary.match_in(
                await vocabulary.values_of(self.session, "governorate"), governorate
            )
            if value is None:
                raise vocabulary.unknown("governorate")
            governorate_id = value.id

        query = self.factories.list_query(
            governorate_id=governorate_id,
            active=active,
            kind=kind,
        )

        return await paginate(
            self.session,
            query,
            Factory,
            after=params.after,
            limit=params.limit,
        )

    # ---------------------------------------------------------
    # Capabilities
    # ---------------------------------------------------------

    async def add_capability(
        self,
        factory_id: uuid.UUID,
        data: CapabilityCreate,
        *,
        actor_id: uuid.UUID,
        commit: bool = True,
    ) -> Capability:
        async with self._unit_of_work(commit):
            factory = await self._lock_factory(factory_id, None)
            if factory.org_id is not None:
                await ensure_no_conflict(self.session, actor_id, factory.org_id)

            capability = await self.capabilities.create_capability(
                factory_id,
                **data.model_dump(),
            )
            self._audit_capability(
                "capability.created", capability, actor_id, factory.org_id
            )

        return capability

    async def get_capability(
        self,
        capability_id: uuid.UUID,
    ) -> Capability:
        capability = await self.capabilities.get_by_id(capability_id)

        if capability is None:
            raise NotFound("Capability")

        return capability

    async def update_capability(
        self,
        capability_id: uuid.UUID,
        data: CapabilityUpdate,
        *,
        actor_id: uuid.UUID,
        commit: bool = True,
    ) -> Capability:
        changes = data.model_dump(exclude_unset=True)

        async with self._unit_of_work(commit):
            factory_id = await self.session.scalar(
                select(Capability.factory_id).where(Capability.id == capability_id)
            )
            if factory_id is None:
                raise NotFound("Capability")

            # Org, then factory, then the capability row; values are read
            # only after the locks, so the comparison below is not stale.
            factory = await self._lock_factory(factory_id, None)
            capability = await self.session.scalar(
                select(Capability)
                .where(Capability.id == capability_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if capability is None:
                raise NotFound("Capability")
            if not changes:
                return capability
            if factory.org_id is not None:
                await ensure_no_conflict(self.session, actor_id, factory.org_id)

            changed = sorted(
                k for k, v in changes.items() if getattr(capability, k) != v
            )
            if not changed:
                return capability

            updated = await self.capabilities.update_capability(
                capability_id,
                **changes,
            )

            if updated is None:
                raise NotFound("Capability")
            self._audit_capability(
                "capability.updated", updated, actor_id, factory.org_id, fields=changed
            )

        return updated

    # ---------------------------------------------------------
    # Locks, guards and audit
    # ---------------------------------------------------------

    async def _lock_orgs(self, org_ids) -> None:
        for org_id in sorted({o for o in org_ids if o is not None}):
            await self.session.execute(
                select(Organizations.id)
                .where(Organizations.id == org_id)
                .with_for_update()
            )

    async def _lock_factory(
        self, factory_id: uuid.UUID, new_org: uuid.UUID | None
    ) -> Factory:
        """Org rows first (ascending id), then the factory row.

        The factory's org is read before it is locked; if it changed in
        between, the locks are taken again for the new value.
        """
        for _ in range(3):
            row = (
                await self.session.execute(
                    select(Factory.id, Factory.org_id).where(Factory.id == factory_id)
                )
            ).one_or_none()
            if row is None:
                raise NotFound("Factory")
            await self._lock_orgs([row.org_id, new_org])
            factory = await self.session.scalar(
                select(Factory)
                .where(Factory.id == factory_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if factory is None:
                raise NotFound("Factory")
            if factory.org_id == row.org_id:
                return factory
        raise AppError("factory_link_changed", "The factory link changed; retry.", 409)

    async def _guards(
        self,
        org_id: uuid.UUID,
        factory_id: uuid.UUID | None,
        actor_id: uuid.UUID,
        fields: set[str],
        *,
        created: bool,
    ) -> list:
        return await profile.run_guards(
            self.session,
            profile.ProfileChange(
                organization_id=org_id,
                factory_id=factory_id,
                actor_id=actor_id,
                actor_role=None,
                source="staff",
                fields=frozenset(fields),
                created=created,
            ),
        )

    def _audit(
        self,
        action: str,
        factory: Factory,
        actor_id: uuid.UUID,
        org_id: uuid.UUID | None,
        *,
        fields: list[str] | None = None,
    ) -> None:
        metadata: dict[str, object] = {"source": "staff"}
        if action == "factory.profile_updated":
            metadata["fields"] = fields or []
        audit.record(
            self.session,
            action=action,  # type: ignore[arg-type]
            target_type="factory",
            target_id=factory.id,
            actor_user_id=actor_id,
            organization_id=org_id,
            metadata=metadata,
        )

    def _audit_capability(
        self,
        action: str,
        capability: Capability,
        actor_id: uuid.UUID,
        org_id: uuid.UUID | None,
        *,
        fields: list[str] | None = None,
    ) -> None:
        metadata: dict[str, object] = {"source": "staff"}
        if action == "capability.updated":
            metadata["fields"] = fields or []
        audit.record(
            self.session,
            action=action,  # type: ignore[arg-type]
            target_type="capability",
            target_id=capability.id,
            actor_user_id=actor_id,
            organization_id=org_id,
            metadata=metadata,
        )

    async def _reload(self, factory_id: uuid.UUID) -> Factory:
        factory = await self.session.scalar(
            select(Factory)
            .where(Factory.id == factory_id)
            .execution_options(populate_existing=True)
        )
        assert factory is not None
        return factory

    # ---------------------------------------------------------
    # Transaction management
    # ---------------------------------------------------------

    @asynccontextmanager
    async def _unit_of_work(
        self,
        commit: bool,
    ) -> AsyncIterator[None]:
        """Commit on success or roll back on any error."""

        try:
            yield

            if commit:
                await self.session.commit()

        except IntegrityError as exc:
            await self.session.rollback()

            error_text = str(exc.orig)

            message = next(
                (
                    message
                    for constraint, message in _UNIQUE_CONFLICTS.items()
                    if constraint in error_text
                ),
                None,
            )

            if message is None:
                raise

            raise Conflict(message) from exc

        except Exception:
            await self.session.rollback()
            raise

    # ---------------------------------------------------------
    # Validation helpers
    # ---------------------------------------------------------

    async def _ensure_wa_phone_free(
        self,
        wa_phone: str,
        current_factory_id: uuid.UUID | None = None,
    ) -> None:
        existing = await self.factories.get_by_wa_phone(wa_phone)

        if existing is not None and existing.id != current_factory_id:
            raise Conflict("A factory with this WhatsApp number already exists.")

    async def _ensure_org_linkable(
        self,
        org_id: uuid.UUID | None,
        current_factory_id: uuid.UUID | None = None,
    ) -> None:
        """None is allowed: the factory may not have an account yet."""

        if org_id is None:
            return

        org = await self.orgs.get_organization_by_id(org_id)

        if org is None:
            raise NotFound("Organization")

        if org.type != OrgType.factory:
            raise AppError(
                "invalid_org_type",
                "Organization must be of type 'factory'.",
                422,
            )

        linked = await self.factories.get_by_org_id(org_id)

        if linked is not None and linked.id != current_factory_id:
            raise Conflict("This organization is already linked to another factory.")
