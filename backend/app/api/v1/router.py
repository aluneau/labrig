"""API Router"""
from fastapi import APIRouter

from app.api.v1.endpoints import auth, vms, vm_devices, storage, networks, hosts, tasks, events, groups, clusters, openshift, templates, logs, bmh, snapshots, rhel

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
# Logs + diagnostics: /vms/{id}/logs|diagnostics, /clusters/{id}/pods|logs, /logs/rules
api_router.include_router(logs.router, tags=["logs"])

# Before vms: its POST /{vm_id}/{action} would otherwise catch POST /{vm_id}/disks
api_router.include_router(vm_devices.router, prefix="/vms", tags=["vms"])
api_router.include_router(snapshots.vm_router, prefix="/vms", tags=["snapshots"])
api_router.include_router(vms.router, prefix="/vms", tags=["vms"])
api_router.include_router(storage.router, prefix="/storage", tags=["storage"])
api_router.include_router(networks.router, prefix="/networks", tags=["networks"])
api_router.include_router(hosts.router, prefix="/hosts", tags=["hosts"])
api_router.include_router(tasks.router, prefix="/tasks", tags=["tasks"])
api_router.include_router(events.router, prefix="/events", tags=["events"])
api_router.include_router(snapshots.group_router, prefix="/groups", tags=["snapshots"])
api_router.include_router(groups.router, prefix="/groups", tags=["groups"])
api_router.include_router(openshift.router, prefix="/openshift", tags=["openshift"])
api_router.include_router(openshift.cluster_router, prefix="/clusters/{cluster_id}/openshift", tags=["openshift"])
api_router.include_router(clusters.router, prefix="/clusters", tags=["clusters"])
api_router.include_router(rhel.router, prefix="/rhel", tags=["rhel"])
api_router.include_router(templates.router, prefix="/templates", tags=["templates"])
api_router.include_router(bmh.router, prefix="/bare-metal-hosts", tags=["bare-metal"])
