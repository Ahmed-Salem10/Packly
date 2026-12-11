import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.db import get_db
from packly.core.idempotency import IdemContext, idempotency
from packly.core.pagination import Page, PageParams
from packly.modules.catalog.deps import StaffReader, StaffWriter
from packly.modules.catalog.models import FactoryKind
from packly.modules.catalog.schemas import (
    CapabilityCreate,
    CapabilityResponse,
    CapabilityUpdate,
    FactoryCreate,
    FactoryDetailResponse,
    FactoryResponse,
    FactoryUpdate,
)
from packly.modules.catalog.service import CatalogService

router = APIRouter(prefix="/v1/admin", tags=["Admin - Catalog"])


async def get_catalog_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> CatalogService:
    return CatalogService(session)


CatalogServiceDep = Annotated[CatalogService, Depends(get_catalog_service)]
IdemDep = Annotated[IdemContext, Depends(idempotency)]
PageDep = Annotated[PageParams, Depends()]


# ───────── Factories ─────────
@router.post(
    "/factories",
    response_model=FactoryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_factory(
    data: FactoryCreate,
    user: StaffWriter,  # أول parameter: الـ 401/403 قبل فحص الـ Idempotency-Key
    service: CatalogServiceDep,
    idem: IdemDep,
) -> JSONResponse:
    if (replay := await idem.begin(scope=str(user.user_id))) is not None:
        return replay
    factory = await service.create_factory(data, actor_id=user.user_id, commit=False)
    body = FactoryResponse.model_validate(factory)
    return await idem.complete(status.HTTP_201_CREATED, body)  # commit هنا فقط


@router.get("/factories", response_model=Page[FactoryResponse])
async def list_factories(
    _: StaffReader,
    service: CatalogServiceDep,
    params: PageDep,
    governorate: str | None = None,
    active: bool | None = None,
    kind: FactoryKind | None = None,
) -> Page:
    return await service.list_factories(
        params, governorate=governorate, active=active, kind=kind
    )


@router.get("/factories/{factory_id}", response_model=FactoryDetailResponse)
async def get_factory(
    factory_id: uuid.UUID, _: StaffReader, service: CatalogServiceDep
) -> FactoryDetailResponse:
    return FactoryDetailResponse.model_validate(await service.get_factory(factory_id))


@router.patch("/factories/{factory_id}", response_model=FactoryResponse)
async def update_factory(
    factory_id: uuid.UUID,
    data: FactoryUpdate,
    user: StaffWriter,
    service: CatalogServiceDep,
) -> FactoryResponse:
    factory = await service.update_factory(factory_id, data, actor_id=user.user_id)
    return FactoryResponse.model_validate(factory)


# ───────── Capabilities ─────────
@router.post(
    "/factories/{factory_id}/capabilities",
    response_model=CapabilityResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_capability(
    factory_id: uuid.UUID,
    data: CapabilityCreate,
    user: StaffWriter,
    service: CatalogServiceDep,
    idem: IdemDep,
) -> JSONResponse:
    if (replay := await idem.begin(scope=str(user.user_id))) is not None:
        return replay
    capability = await service.add_capability(
        factory_id, data, actor_id=user.user_id, commit=False
    )
    body = CapabilityResponse.model_validate(capability)
    return await idem.complete(status.HTTP_201_CREATED, body)


@router.patch("/capabilities/{capability_id}", response_model=CapabilityResponse)
async def update_capability(
    capability_id: uuid.UUID,
    data: CapabilityUpdate,
    user: StaffWriter,
    service: CatalogServiceDep,
) -> CapabilityResponse:
    capability = await service.update_capability(
        capability_id, data, actor_id=user.user_id
    )
    return CapabilityResponse.model_validate(capability)
