"""scripts/vm-manager-update: it must refuse to update a service it doesn't control, and say what /health reports.

Regression (2026-12-08, rig 10.6.76.203): a dev drop-in overriding the unit's ExecStart
(/etc/systemd/system/vm-manager.service.d/dev.conf running /home/aluneau/labrig-dev-current instead of
/opt/vm-manager/current) made every update wait 2 min on /health, "fail" and roll back — the service was
healthy the whole time, it just reported the checkout's version (0.1.7-dev). Every retry also cost a
GitHub API call. docs/updates.md.
"""
import argparse
import importlib.machinery
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

UPDATER = Path(__file__).resolve().parents[2] / "scripts" / "vm-manager-update"

# systemctl show -p ExecStart -p DropInPaths, as on the rig that day (property order varies; DropInPaths first here)
DISTRO_DROPIN = "/usr/lib/systemd/system/service.d/10-timeout-abort.conf"
DEV_EXECSTART = ('{ path=/bin/sh ; argv[]=/bin/sh -c cd "/home/aluneau/labrig-dev-current/backend" && '
                 'exec "/home/aluneau/labrig-dev/backend/venv/bin/python" -m uvicorn app.main:app '
                 '--host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3 ; ignore_errors=no }')
DEV_DROPIN = "/etc/systemd/system/vm-manager.service.d/dev.conf"
RELEASE_EXECSTART = ('{ path=/bin/sh ; argv[]=/bin/sh -c cd "/opt/vm-manager/current/backend" && '
                     'exec "/opt/vm-manager/current/backend/venv/bin/python" -m uvicorn app.main:app }')


def show_stdout(execstart="", dropins=""):
    lines = ([f"DropInPaths={dropins}"] if dropins else []) + ([f"ExecStart={execstart}"] if execstart else [])
    return "\n".join(lines) + "\n"


@pytest.fixture
def upd():
    loader = importlib.machinery.SourceFileLoader("vm_manager_update", str(UPDATER))
    spec = importlib.util.spec_from_file_location("vm_manager_update", UPDATER, loader=loader)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def c():
    return {"SERVICE": "vm-manager", "HOST": "127.0.0.1", "PORT": "8000"}


def fake_systemctl(monkeypatch, stdout="", returncode=0, raises=None):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if raises:
            raise raises
        return subprocess.CompletedProcess(cmd, returncode, stdout, "")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


class FakeHealth:
    """urlopen stand-in returning a fixed /health payload (or raising)"""

    def __init__(self, payload=None, raises=None):
        self.payload, self.raises = payload, raises

    def __call__(self, url, timeout=0):
        if self.raises:
            raise self.raises
        return self

    def read(self):
        return json.dumps(self.payload).encode()


# --- the unit pre-flight: refuse to update a service the updater doesn't switch ---

def test_unit_running_the_release_is_not_an_override(upd, c, monkeypatch):
    fake_systemctl(monkeypatch, stdout=show_stdout(RELEASE_EXECSTART, DISTRO_DROPIN))
    assert upd.unit_override(c) is None


def test_unit_dropin_running_a_checkout_is_reported(upd, c, monkeypatch):
    fake_systemctl(monkeypatch, stdout=show_stdout(DEV_EXECSTART, f"{DISTRO_DROPIN} {DEV_DROPIN}"))
    why = upd.unit_override(c)
    assert why is not None
    for expected in ("labrig-dev-current", DEV_DROPIN, f"not {upd.CURRENT}", "daemon-reload"):
        assert expected in why, why
    assert DISTRO_DROPIN not in why  # the distro's drop-in isn't the override


def test_unit_override_in_the_unit_file_has_no_dropin_to_blame(upd, c, monkeypatch):
    fake_systemctl(monkeypatch, stdout=show_stdout(DEV_EXECSTART))  # no drop-in line at all
    why = upd.unit_override(c)
    assert why is not None and "drop-in" not in why and "labrig-dev-current" in why


def test_unit_property_order_does_not_matter(upd, c, monkeypatch):
    """systemd prints the properties in its own order: ExecStart first must parse the same"""
    fake_systemctl(monkeypatch, stdout=f"ExecStart={DEV_EXECSTART}\nDropInPaths={DEV_DROPIN}\n")
    why = upd.unit_override(c)
    assert why is not None and "labrig-dev-current" in why and DEV_DROPIN in why


def test_unit_unknown_or_no_systemd_is_not_an_override(upd, c, monkeypatch):
    fake_systemctl(monkeypatch, stdout="")                            # unit not loaded (fresh host)
    assert upd.unit_override(c) is None
    fake_systemctl(monkeypatch, returncode=1)                       # systemctl error (no systemd?)
    assert upd.unit_override(c) is None
    fake_systemctl(monkeypatch, raises=OSError("no systemctl"))     # not installed
    assert upd.unit_override(c) is None


def test_update_refuses_before_the_github_api_when_the_unit_is_overridden(upd, monkeypatch, tmp_path):
    """The refusal must come before resolve(): each retry costs one GitHub API call (60/h, shared IP)"""
    release = tmp_path / "releases" / "0.1.2-nightly.202610121227.523dbb5"
    release.mkdir(parents=True)
    (tmp_path / "current").symlink_to("releases/0.1.2-nightly.202610121227.523dbb5")
    monkeypatch.setattr(upd, "CURRENT", str(tmp_path / "current"))
    monkeypatch.setattr(upd, "CONF", str(tmp_path / "update.conf"))  # missing file: defaults
    monkeypatch.setattr(upd, "LOG", str(tmp_path / "update.log"))
    monkeypatch.setattr(upd, "unit_override", lambda c: f"vm-manager runs /home/aluneau/labrig-dev-current "
                                                       f"({DEV_DROPIN}), not {upd.CURRENT}")
    monkeypatch.setattr(upd, "resolve", lambda *a, **k: pytest.fail("resolve() must not run: no GitHub API call"))

    with pytest.raises(upd.Fail) as err:
        upd.cmd_update(argparse.Namespace(channel=None, version=None, expect=None, force=False))
    assert "labrig-dev-current" in str(err.value)


# --- the health check: say what /health reported instead of a bare "did not come up" ---

def test_health_reports_the_version_it_saw(upd, c, monkeypatch):
    monkeypatch.setattr(upd.urllib.request, "urlopen", FakeHealth(payload={"status": "healthy", "version": "0.1.7-dev"}))
    monkeypatch.setattr(upd.time, "sleep", lambda s: None)
    saw = upd.healthy(c, "0.1.7-nightly.202612081510.42dd215", timeout=0.05)
    assert saw is not None and "0.1.7-dev" in saw and "0.1.7-nightly.202612081510.42dd215" in saw


def test_health_matching_version_is_up(upd, c, monkeypatch):
    monkeypatch.setattr(upd.urllib.request, "urlopen",
                        FakeHealth(payload={"status": "healthy", "version": "0.1.7-nightly.202612081510.42dd215"}))
    monkeypatch.setattr(upd.time, "sleep", lambda s: None)
    assert upd.healthy(c, "0.1.7-nightly.202612081510.42dd215", timeout=5) is None


def test_health_no_answer_says_so(upd, c, monkeypatch):
    monkeypatch.setattr(upd.urllib.request, "urlopen", FakeHealth(raises=OSError("Connection refused")))
    monkeypatch.setattr(upd.time, "sleep", lambda s: None)
    saw = upd.healthy(c, "0.1.7-nightly.202612081510.42dd215", timeout=0.05)
    assert saw is not None and "Connection refused" in saw
