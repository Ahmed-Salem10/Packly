import uuid
from typing import Any, ClassVar

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from packly.modules.catalog.models import Capability, Factory, FactoryKind


class FactoryRepository:
    ALLOWED_UPDATE_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {
            "name",
            "governorate_id",
            "wa_phone",
            "kind",
            "active",
            "org_id",
            "response_rate",
            "avg_reply_min",
        }
    )

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_factory(self, **fields: Any) -> Factory:
        factory = Factory(**fields)

        self.session.add(factory)
        await self.session.flush()

        return factory

    async def get_by_id(
        self,
        factory_id: uuid.UUID,
    ) -> Factory | None:
        result = await self.session.execute(
            select(Factory).where(Factory.id == factory_id)
        )

        return result.scalar_one_or_none()

    async def get_with_capabilities(
        self,
        factory_id: uuid.UUID,
    ) -> Factory | None:
        result = await self.session.execute(
            select(Factory)
            .options(selectinload(Factory.capabilities))
            .where(Factory.id == factory_id)
            .execution_options(populate_existing=True)
        )

        return result.scalar_one_or_none()

    async def get_by_wa_phone(
        self,
        wa_phone: str,
    ) -> Factory | None:
        result = await self.session.execute(
            select(Factory).where(Factory.wa_phone == wa_phone)
        )

        return result.scalar_one_or_none()

    async def get_by_org_id(
        self,
        org_id: uuid.UUID,
    ) -> Factory | None:
        result = await self.session.execute(
            select(Factory).where(Factory.org_id == org_id)
        )

        return result.scalar_one_or_none()

    async def update_factory(
        self,
        factory_id: uuid.UUID,
        **kwargs: Any,
    ) -> Factory | None:
        invalid_fields = set(kwargs) - self.ALLOWED_UPDATE_FIELDS

        if invalid_fields:
            raise ValueError(f"Invalid factory update fields: {sorted(invalid_fields)}")

        factory = await self.get_by_id(factory_id)

        if factory is None:
            return None

        for field, value in kwargs.items():
            setattr(factory, field, value)

        await self.session.flush()
        await self.session.refresh(factory)

        return factory

    def list_query(
        self,
        governorate_id: uuid.UUID | None = None,
        active: bool | None = None,
        kind: FactoryKind | None = None,
    ) -> Select[tuple[Factory]]:
        query: Select[tuple[Factory]] = select(Factory)

        if governorate_id is not None:
            query = query.where(Factory.governorate_id == governorate_id)

        if active is not None:
            query = query.where(Factory.active == active)

        if kind is not None:
            query = query.where(Factory.kind == kind)

        return query


class CapabilityRepository:
    ALLOWED_UPDATE_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {
            "product_type",
            "summary",
            "moq",
            "lead_days",
            "materials",
            "printing",
        }
    )

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_capability(
        self,
        factory_id: uuid.UUID,
        **fields: Any,
    ) -> Capability:
        capability = Capability(
            factory_id=factory_id,
            **fields,
        )

        self.session.add(capability)
        await self.session.flush()

        return capability

    async def get_by_id(
        self,
        capability_id: uuid.UUID,
    ) -> Capability | None:
        result = await self.session.execute(
            select(Capability).where(Capability.id == capability_id)
        )

        return result.scalar_one_or_none()

    async def update_capability(
        self,
        capability_id: uuid.UUID,
        **kwargs: Any,
    ) -> Capability | None:
        invalid_fields = set(kwargs) - self.ALLOWED_UPDATE_FIELDS

        if invalid_fields:
            raise ValueError(
                f"Invalid capability update fields: {sorted(invalid_fields)}"
            )

        capability = await self.get_by_id(capability_id)

        if capability is None:
            return None

        for field, value in kwargs.items():
            setattr(capability, field, value)

        await self.session.flush()
        await self.session.refresh(capability)

        return capability
