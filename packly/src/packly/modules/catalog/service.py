import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.errors import AppError, Conflict, NotFound
from packly.core.pagination import Page, PageParams, paginate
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
from packly.modules.identity.models import OrgType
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
        The caller is responsible for committing.
        Use this with IdemContext.complete() so the business
        operation and idempotency result are committed together.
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
        commit: bool = True,
    ) -> Factory:
        fields = data.model_dump()

        async with self._unit_of_work(commit):
            await self._ensure_wa_phone_free(fields["wa_phone"])
            await self._ensure_org_linkable(fields["org_id"])

            factory = await self.factories.create_factory(**fields)

        return factory

    async def update_factory(
        self,
        factory_id: uuid.UUID,
        data: FactoryUpdate,
        *,
        commit: bool = True,
    ) -> Factory:
        changes = data.model_dump(exclude_unset=True)

        async with self._unit_of_work(commit):
            factory = await self.factories.get_by_id(factory_id)

            if factory is None:
                raise NotFound("Factory")

            if not changes:
                return factory

            if "wa_phone" in changes:
                await self._ensure_wa_phone_free(
                    changes["wa_phone"],
                    current_factory_id=factory.id,
                )

            if "org_id" in changes and changes["org_id"] is not None:
                await self._ensure_org_linkable(
                    changes["org_id"],
                    current_factory_id=factory.id,
                )

            updated = await self.factories.update_factory(
                factory_id,
                **changes,
            )

            if updated is None:
                raise NotFound("Factory")

        return updated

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

        query = self.factories.list_query(
            governorate=governorate,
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
        commit: bool = True,
    ) -> Capability:
        async with self._unit_of_work(commit):
            factory = await self.factories.get_by_id(factory_id)

            if factory is None:
                raise NotFound("Factory")

            capability = await self.capabilities.create_capability(
                factory_id,
                **data.model_dump(),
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
        commit: bool = True,
    ) -> Capability:
        changes = data.model_dump(exclude_unset=True)

        async with self._unit_of_work(commit):
            capability = await self.capabilities.get_by_id(capability_id)

            if capability is None:
                raise NotFound("Capability")

            if not changes:
                return capability

            updated = await self.capabilities.update_capability(
                capability_id,
                **changes,
            )

            if updated is None:
                raise NotFound("Capability")

        return updated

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
