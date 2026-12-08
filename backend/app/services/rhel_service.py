"""RHEL: Red Hat account (image downloads + subscription registration)

Credentials live in DATA_DIR/rhel/credentials.json (0600), never in the DB or the API (status returns flags,
org id and username only):
  offline_token       offline API token (access.redhat.com/management/api): exchanged for a 15 min access token
                      (sso.redhat.com, client rhsm-api) to list and download KVM guest images
  org_id + activation_key   registration with an activation key (console.redhat.com > Inventory > Activation Keys)
  username + password       registration with the Red Hat login (ends up in each VM's seed ISO)

Images: GET /management/v1/images/rhel/<major.minor>/x86_64 lists the images of a release; the KVM guest image's
downloadHref answers with a redirect (or JSON body.href) to a short-lived signed CDN URL, resolved when the
download task starts. A major ("9") means its latest minor: minors are probed from the top.

Registration: VMs created from a "rhel" cloud image get cloud-init's rh_subscription module (runs in the config
stage, before runcmd and package installs), see inject_registration.
"""
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import yaml

from app.config import settings

TOKEN_URL = "https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token"
API_URL = "https://api.access.redhat.com/management/v1"
# Highest minor probed per major (a major with no newer minor just answers 404 / empty for the top ones)
MAX_MINOR = {"8": 10, "9": 10, "10": 4}
MAJORS = ["10", "9", "8"]
FIELDS = ("offline_token", "org_id", "activation_key", "username", "password")


class RhelService:

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._access: Tuple[str, float] = ("", 0.0)

    # ------------------------------------------------------------- credentials

    @property
    def _path(self) -> Path:
        return Path(settings.DATA_DIR) / "rhel" / "credentials.json"

    def _load(self) -> Dict[str, str]:
        try:
            data = json.loads(self._path.read_text())
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if k in FIELDS and isinstance(v, str) and v}

    def registration(self) -> Optional[Dict[str, str]]:
        """cloud-init rh_subscription settings, or None when no registration method is configured"""
        c = self._load()
        if c.get("org_id") and c.get("activation_key"):
            return {"activation-key": c["activation_key"], "org": c["org_id"]}
        if c.get("username") and c.get("password"):
            return {"username": c["username"], "password": c["password"]}
        return None

    def status(self) -> Dict[str, Any]:
        c = self._load()
        method = None
        if c.get("org_id") and c.get("activation_key"):
            method = "activation_key"
        elif c.get("username") and c.get("password"):
            method = "password"
        return {"offline_token": bool(c.get("offline_token")), "registration": method,
                "org_id": c.get("org_id"), "username": c.get("username"),
                "activation_key": bool(c.get("activation_key")), "password": bool(c.get("password"))}

    def set_credentials(self, changes: Dict[str, Optional[str]]) -> Dict[str, Any]:
        """Fields given replace the stored ones ("" or null clears one); fields left out are kept"""
        data = self._load()
        for key, value in changes.items():
            if key not in FIELDS:
                continue
            value = (value or "").strip()
            if value:
                data[key] = value
            else:
                data.pop(key, None)
        if bool(data.get("org_id")) != bool(data.get("activation_key")) and not (
                data.get("username") and data.get("password")):
            raise ValueError("An activation key needs the organization ID too (console.redhat.com, "
                             "Inventory > Activation Keys shows both)")
        if bool(data.get("username")) != bool(data.get("password")) and not (
                data.get("org_id") and data.get("activation_key")):
            raise ValueError("Give both the Red Hat username and password")
        if "offline_token" in changes:
            with self._lock:
                self._access = ("", 0.0)
            if data.get("offline_token"):
                self._exchange(data["offline_token"])  # a bad token is refused here, not at download time
        self._write(data)
        return self.status()

    def delete_credentials(self) -> Dict[str, Any]:
        try:
            self._path.unlink()
        except FileNotFoundError:
            pass
        with self._lock:
            self._access = ("", 0.0)
        return self.status()

    def _write(self, data: Dict[str, str]) -> None:
        folder = self._path.parent
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
        tmp = self._path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self._path)

    # ------------------------------------------------------------- Red Hat API

    @staticmethod
    def _exchange(offline_token: str) -> Tuple[str, float]:
        try:
            resp = httpx.post(TOKEN_URL, data={"grant_type": "refresh_token", "client_id": "rhsm-api",
                                               "refresh_token": offline_token}, timeout=30)
        except httpx.HTTPError as e:
            raise ValueError(f"Could not reach sso.redhat.com: {e}")
        if resp.status_code in (400, 401):
            raise ValueError("Red Hat refused the offline token (expired or revoked? Offline tokens expire after "
                             "30 days without use: generate a new one at access.redhat.com/management/api)")
        resp.raise_for_status()
        body = resp.json()
        return body["access_token"], time.time() + int(body.get("expires_in", 900)) - 60

    def _token(self) -> str:
        offline = self._load().get("offline_token")
        if not offline:
            raise ValueError("No Red Hat offline token: set it in Storage > Cloud images > Red Hat account "
                             "(generate one at access.redhat.com/management/api)")
        with self._lock:
            token, expires = self._access
            if not token or time.time() >= expires:
                self._access = self._exchange(offline)
            return self._access[0]

    def _get(self, path: str) -> httpx.Response:
        return httpx.get(API_URL + path, headers={"Authorization": f"Bearer {self._token()}"}, timeout=60)

    def list_images(self, version: str) -> List[Dict[str, Any]]:
        """Images of one RHEL release (version = major.minor), [] when it doesn't exist"""
        resp = self._get(f"/images/rhel/{version}/x86_64")
        if resp.status_code in (400, 404):
            return []
        if resp.status_code == 403:
            raise ValueError("Red Hat refused the image list (403): the account behind the offline token has "
                             "no RHEL subscription?")
        resp.raise_for_status()
        body = resp.json()
        return body.get("body", body) if isinstance(body, dict) else body

    @staticmethod
    def _kvm_image(images: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        for image in images:
            name = f"{image.get('imageName', '')} {image.get('filename', '')}".lower()
            if "kvm" in name and str(image.get("filename", "")).endswith(".qcow2"):
                return image
        return None

    def find_image(self, version: str) -> Dict[str, Any]:
        """{version (major.minor), filename, checksum, href} of the KVM guest image of a release or a major"""
        candidates = [version] if "." in version else [
            f"{version}.{m}" for m in range(MAX_MINOR.get(version, 10), -1, -1)]
        for release in candidates:
            image = self._kvm_image(self.list_images(release))
            if image:
                href = image.get("downloadHref") or f"{API_URL}/images/{image['checksum']}/download"
                return {"version": release, "filename": image.get("filename"),
                        "checksum": image.get("checksum"), "href": href}
        raise ValueError(f"No RHEL {version} KVM guest image found for x86_64")

    def signed_url(self, href: str) -> str:
        """The short-lived CDN URL behind an image's downloadHref"""
        with httpx.stream("GET", href, headers={"Authorization": f"Bearer {self._token()}"},
                          follow_redirects=False, timeout=60) as resp:
            if resp.is_redirect and resp.headers.get("location"):
                return resp.headers["location"]
            resp.raise_for_status()
            if "json" in resp.headers.get("content-type", ""):
                resp.read()
                body = resp.json()
                href = (body.get("body") or body).get("href")
                if href:
                    return href
        raise ValueError("Unexpected answer from the Red Hat image download API (no redirect / href)")

    def check(self) -> Dict[str, Any]:
        """Offline token works + latest release per major (the download dialog shows them)"""
        latest: Dict[str, Optional[str]] = {}
        for major in MAJORS:
            try:
                latest[major] = self.find_image(major)["version"]
            except ValueError as e:
                if "offline token" in str(e) or "refused" in str(e):
                    raise
                latest[major] = None
        return {"ok": True, "latest": latest}

    # ------------------------------------------------------------- cloud-init

    def inject_registration(self, user_data: str) -> str:
        """Add rh_subscription to a #cloud-config (left alone when it has its own, isn't a cloud-config, or no
        registration method is configured: the VM still boots, dnf just has no repositories)"""
        reg = self.registration()
        if not reg or not user_data.lstrip().startswith("#cloud-config"):
            return user_data
        try:
            config = yaml.safe_load(user_data) or {}
        except yaml.YAMLError:
            return user_data
        if not isinstance(config, dict) or "rh_subscription" in config:
            return user_data
        config["rh_subscription"] = reg
        return "#cloud-config\n" + yaml.safe_dump(config, sort_keys=False)


rhel_service = RhelService()
