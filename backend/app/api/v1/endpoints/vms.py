"""VM endpoints"""
import asyncio
from typing import List, Literal
import libvirt
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.database import get_db, SessionLocal
from app.libvirt_client import libvirt_client
from app.schemas import VM, VMCreate, VMUpdate, VMDetail, VMConsole
from app.services.vm_service import vm_service
from app.services import budget

router = APIRouter()

PowerAction = Literal["start", "stop", "force_stop", "reboot", "suspend", "resume"]


@router.get("", response_model=List[VM])
def list_vms(db: Session = Depends(get_db)):
    """List all VMs (synced from libvirt)"""
    return vm_service.list_vms(db)


@router.post("/sync")
def sync_vms(db: Session = Depends(get_db)):
    """Sync VMs from libvirt to database"""
    vm_service.sync_vms(db)
    return {"message": "VMs synced successfully"}


@router.get("/{vm_id}", response_model=VMDetail)
def get_vm(vm_id: int, db: Session = Depends(get_db)):
    """Get VM with live details (disks, IPs, console)"""
    vm = vm_service.get_vm_detail(db, vm_id)
    if not vm:
        raise HTTPException(status_code=404, detail="VM not found")
    return vm


@router.get("/{vm_id}/power-history")
def power_history(vm_id: int, db: Session = Depends(get_db)):
    """Who started / stopped / rebooted this VM and when: the app's own actions (with the task or request that
    asked), BMC (Redfish) actions of a BMC member (e.g. a hub's metal3 driving an ACM spoke), libvirt lifecycle
    events (guest-initiated shutdowns and reboots). The app never powers a VM on its own: nothing here but
    tasks, requests and BMC clients."""
    from app.models import VM as VMModel
    from app.services import bmc_service, power_history as ph
    vm = db.query(VMModel).filter(VMModel.id == vm_id).first()
    if not vm:
        raise HTTPException(status_code=404, detail="VM not found")
    items = ph.history(vm.name, vm.uuid, bmc_service.actions_file(db, vm.name))
    return {"vm": vm.name, "entries": items, "summary": ph.summary(items)}


@router.post("", response_model=VM, status_code=201)
def create_vm(vm_data: VMCreate, force: bool = Query(False, description=budget.FORCE_HELP),
              db: Session = Depends(get_db)):
    """Create a new VM (409 when it doesn't fit on the host, see POST /hosts/budget)"""
    try:
        with budget.request(force):
            return vm_service.create_vm(db, vm_data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/{vm_id}", response_model=VM)
def update_vm(vm_id: int, vm_data: VMUpdate, db: Session = Depends(get_db)):
    """Update VM metadata / autostart"""
    vm = vm_service.update_vm(db, vm_id, vm_data)
    if not vm:
        raise HTTPException(status_code=404, detail="VM not found")
    return vm


@router.delete("/{vm_id}")
def delete_vm(
    vm_id: int,
    delete_disks: bool = Query(False, description="Also delete the VM's disk volumes"),
    db: Session = Depends(get_db),
):
    """Delete VM (powers it off first if running)"""
    if not vm_service.delete_vm(db, vm_id, delete_disks=delete_disks):
        raise HTTPException(status_code=404, detail="VM not found")
    return {"message": "VM deleted successfully"}


@router.post("/{vm_id}/{action}", response_model=VM)
def vm_power_action(vm_id: int, action: PowerAction, db: Session = Depends(get_db)):
    """Power actions: start, stop (ACPI), force_stop, reboot, suspend, resume"""
    try:
        vm = vm_service.power_action(db, vm_id, action)
    except ValueError as e:  # e.g. an SR-IOV VF pool can't hand out the VM's VFs
        raise HTTPException(status_code=400, detail=str(e))
    if not vm:
        raise HTTPException(status_code=404, detail="VM not found")
    return vm


@router.get("/{vm_id}/console", response_model=VMConsole)
def get_vm_console(vm_id: int, db: Session = Depends(get_db)):
    """Get VM graphical console information"""
    console = vm_service.get_console(db, vm_id)
    if not console:
        raise HTTPException(status_code=404, detail="Console not available")
    return console


def _open_console(vm_id: int):
    """Connected socket; None when the VM is off or has no VNC console"""
    with SessionLocal() as db:
        vm = vm_service.get_vm(db, vm_id)
        console = vm_service.get_console(db, vm_id)
    if not vm or not console or console.get("type") != "vnc" \
            or (libvirt_client.get_vm(vm.name) or {}).get("state") not in ("running", "paused"):
        return None
    return libvirt_client.open_console(vm.name)


@router.websocket("/{vm_id}/vnc")
async def vm_vnc(websocket: WebSocket, vm_id: int):
    """WebSocket <-> VNC bridge for noVNC (the VM's VNC server has no port, see VNC_LISTEN)"""
    subprotocol = "binary" if "binary" in websocket.scope.get("subprotocols", []) else None
    await websocket.accept(subprotocol=subprotocol)

    try:
        sock = await run_in_threadpool(_open_console, vm_id)
        if sock is None:
            await websocket.close(code=4404, reason="VM is not running or has no VNC console")
            return
        sock.setblocking(False)
        reader, writer = await asyncio.open_connection(sock=sock)
    except (OSError, libvirt.libvirtError) as e:  # a close reason holds 123 bytes at most
        reason = f"Cannot reach VNC server: {e}".encode()[:120].decode(errors="ignore")
        await websocket.close(code=4502, reason=reason)
        return

    async def browser_to_vnc():
        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                writer.write(message.get("bytes") or (message.get("text") or "").encode())
                await writer.drain()
        except (WebSocketDisconnect, ConnectionError):
            pass

    async def vnc_to_browser():
        try:
            while data := await reader.read(65536):
                await websocket.send_bytes(data)
        except (WebSocketDisconnect, ConnectionError, RuntimeError):
            pass

    tasks = [asyncio.create_task(browser_to_vnc()), asyncio.create_task(vnc_to_browser())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        writer.close()
        try:
            await websocket.close()
        except (WebSocketDisconnect, RuntimeError):
            pass  # already closed by the browser
