"""RHEL endpoints: Red Hat account used for RHEL image downloads and VM registration (secrets never returned)"""
from typing import Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.rhel_service import rhel_service

router = APIRouter()  # /rhel


class RhelCredentialsIn(BaseModel):
    """Fields left out are kept; "" or null clears one"""
    offline_token: Optional[str] = Field(None, max_length=4096)
    org_id: Optional[str] = Field(None, max_length=64)
    activation_key: Optional[str] = Field(None, max_length=255)
    username: Optional[str] = Field(None, max_length=255)
    password: Optional[str] = Field(None, max_length=255)


class RhelStatus(BaseModel):
    offline_token: bool
    registration: Optional[str] = None  # activation_key | password | None
    org_id: Optional[str] = None
    username: Optional[str] = None
    activation_key: bool = False
    password: bool = False


class RhelCheck(BaseModel):
    ok: bool
    latest: Dict[str, Optional[str]]  # major -> latest release with a KVM guest image


def _bad_request(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/credentials", response_model=RhelStatus)
def rhel_status():
    return rhel_service.status()


@router.put("/credentials", response_model=RhelStatus)
def set_rhel_credentials(data: RhelCredentialsIn):
    """Store the offline token (checked against sso.redhat.com) and / or a registration method"""
    return _bad_request(rhel_service.set_credentials, {k: getattr(data, k) for k in data.model_fields_set})


@router.delete("/credentials", response_model=RhelStatus)
def delete_rhel_credentials():
    return rhel_service.delete_credentials()


@router.post("/check", response_model=RhelCheck)
def check_rhel():
    """Exchange the offline token and find the latest KVM guest image of each major"""
    return _bad_request(rhel_service.check)
