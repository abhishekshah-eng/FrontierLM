from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.db.session import get_session
from frontierlm.modules.gpu.installs import InstallService
from frontierlm.modules.gpu.schemas import (
    CheckOut,
    GpuSettingsOut,
    HostKeyOut,
    HostKeyTrust,
    HostScan,
    InstallCreate,
    InstallDetail,
    InstallOptions,
    InstallOut,
    MachineCreate,
    MachineOut,
    MachineUpdate,
)
from frontierlm.modules.gpu.service import GpuService, settings_out

router = APIRouter(prefix="/gpu", tags=["gpu"])


@router.get("/settings", response_model=GpuSettingsOut)
async def gpu_settings():
    return settings_out()


@router.post("/machines/scan", response_model=HostKeyOut)
async def scan_host(body: HostScan, session: AsyncSession = Depends(get_session)):
    return await GpuService(session).scan(body)


@router.get("/machines", response_model=list[MachineOut])
async def list_machines(session: AsyncSession = Depends(get_session)):
    return await GpuService(session).list()


@router.post("/machines", response_model=MachineOut, status_code=status.HTTP_201_CREATED)
async def create_machine(body: MachineCreate, session: AsyncSession = Depends(get_session)):
    svc = GpuService(session)
    return await svc.out(await svc.create(body))


@router.get("/machines/{machine_id}", response_model=MachineOut)
async def get_machine(machine_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    svc = GpuService(session)
    return await svc.out(await svc.get(machine_id))


@router.patch("/machines/{machine_id}", response_model=MachineOut)
async def update_machine(
    machine_id: uuid.UUID, body: MachineUpdate, session: AsyncSession = Depends(get_session)
):
    svc = GpuService(session)
    return await svc.out(await svc.update(machine_id, body))


@router.delete("/machines/{machine_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_machine(machine_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    await GpuService(session).delete(machine_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/machines/{machine_id}/checks", response_model=CheckOut, status_code=status.HTTP_202_ACCEPTED)
async def recheck_machine(machine_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await GpuService(session).recheck(machine_id)


@router.post("/machines/{machine_id}/host-key", response_model=MachineOut)
async def trust_host_key(
    machine_id: uuid.UUID, body: HostKeyTrust, session: AsyncSession = Depends(get_session)
):
    svc = GpuService(session)
    return await svc.out(await svc.trust_host_key(machine_id, body))


@router.get("/checks/{check_id}", response_model=CheckOut)
async def get_check(check_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await GpuService(session).get_check(check_id)


@router.get("/machines/{machine_id}/install-options", response_model=InstallOptions)
async def install_options(machine_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await InstallService(session).options(machine_id)


@router.get("/machines/{machine_id}/installs", response_model=list[InstallOut])
async def list_installs(machine_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await InstallService(session).list(machine_id)


@router.post(
    "/machines/{machine_id}/installs", response_model=InstallOut, status_code=status.HTTP_202_ACCEPTED
)
async def create_install(
    machine_id: uuid.UUID, body: InstallCreate, session: AsyncSession = Depends(get_session)
):
    return await InstallService(session).create(machine_id, body.method, body.version)


@router.get("/installs/{install_id}", response_model=InstallDetail)
async def get_install(install_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await InstallService(session).get(install_id)


@router.post("/installs/{install_id}/cancel", response_model=InstallOut)
async def cancel_install(install_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await InstallService(session).cancel(install_id)


@router.delete("/installs/{install_id}", response_model=InstallOut)
async def remove_install(install_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await InstallService(session).remove(install_id)
