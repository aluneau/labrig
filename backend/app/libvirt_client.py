"""libvirt connection wrapper"""
import base64
import json
import libvirt
import socket
import threading
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr
from typing import Optional, List, Dict, Any, BinaryIO
import logging

from app import domain_xml
from app.config import settings
from app.events import event_bus
from app.services import power_history

logger = logging.getLogger(__name__)

# XML namespace of the app's own metadata on libvirt objects (lab groups):
# <metadata><vmm:group xmlns:vmm="..." name="..." role="..."/></metadata>
VMM_NS = "https://github.com/aluneau/vm-manager/group"

# Errors are raised as libvirtError; don't also print them to stderr
libvirt.registerErrorHandler(lambda _ctx, _err: None, None)

DOMAIN_STATES = {
    libvirt.VIR_DOMAIN_NOSTATE: "nostate",
    libvirt.VIR_DOMAIN_RUNNING: "running",
    libvirt.VIR_DOMAIN_BLOCKED: "blocked",
    libvirt.VIR_DOMAIN_PAUSED: "paused",
    libvirt.VIR_DOMAIN_SHUTDOWN: "shutdown",
    libvirt.VIR_DOMAIN_SHUTOFF: "shutoff",
    libvirt.VIR_DOMAIN_CRASHED: "crashed",
    libvirt.VIR_DOMAIN_PMSUSPENDED: "pmsuspended",
}

DOMAIN_EVENTS = {
    libvirt.VIR_DOMAIN_EVENT_DEFINED: "defined",
    libvirt.VIR_DOMAIN_EVENT_UNDEFINED: "undefined",
    libvirt.VIR_DOMAIN_EVENT_STARTED: "started",
    libvirt.VIR_DOMAIN_EVENT_SUSPENDED: "suspended",
    libvirt.VIR_DOMAIN_EVENT_RESUMED: "resumed",
    libvirt.VIR_DOMAIN_EVENT_STOPPED: "stopped",
    libvirt.VIR_DOMAIN_EVENT_SHUTDOWN: "shutdown",
    libvirt.VIR_DOMAIN_EVENT_PMSUSPENDED: "pmsuspended",
    libvirt.VIR_DOMAIN_EVENT_CRASHED: "crashed",
}


def _start_event_loop() -> None:
    """libvirt delivers events (and keepalives) only while an event loop runs.
    It must be registered before the first connection is opened."""
    libvirt.virEventRegisterDefaultImpl()

    def run():
        while True:
            libvirt.virEventRunDefaultImpl()

    threading.Thread(target=run, daemon=True, name="libvirt-events").start()


_start_event_loop()

VOLUME_TYPES = {
    libvirt.VIR_STORAGE_VOL_FILE: "file",
    libvirt.VIR_STORAGE_VOL_BLOCK: "block",
    libvirt.VIR_STORAGE_VOL_DIR: "dir",
    libvirt.VIR_STORAGE_VOL_NETWORK: "network",
    libvirt.VIR_STORAGE_VOL_NETDIR: "netdir",
    libvirt.VIR_STORAGE_VOL_PLOOP: "ploop",
}


class LibvirtUnavailable(Exception):
    """The libvirt daemon is not running (no socket to connect to). Served as HTTP 503."""

    def __init__(self, detail: str = ""):
        super().__init__("libvirt is stopped")
        self.detail = detail


# Errors from libvirt.open() meaning "nothing listens on the socket" (daemon and its sockets stopped)
_UNAVAILABLE_CODES = {libvirt.VIR_ERR_SYSTEM_ERROR, libvirt.VIR_ERR_NO_CONNECT}
# Objects deleted by another request/client while we iterate over a listing
_VANISHED_CODES = {libvirt.VIR_ERR_NO_DOMAIN, libvirt.VIR_ERR_NO_NETWORK,
                   libvirt.VIR_ERR_NO_STORAGE_POOL, libvirt.VIR_ERR_NO_STORAGE_VOL}


def _vanished(exc: libvirt.libvirtError) -> bool:
    return exc.get_error_code() in _VANISHED_CODES


class LibvirtClient:
    """libvirt connection wrapper.

    Connects on demand (each API call goes through connect()) and is closed by close_if_idle()
    when nothing used it for a while, so socket-activated daemons can time out. Nothing here
    reconnects by itself: a stopped libvirt stays stopped until someone starts it.
    """

    def __init__(self, uri: str = None):
        self.uri = uri or settings.LIBVIRT_URI
        self.conn: Optional[libvirt.virConnect] = None
        self._lock = threading.RLock()
        self._callback_ids: List[Any] = []  # (deregister function, id) for the current connection
        self._last_used = 0.0
        # (domain uuid, device alias) reported by DEVICE_REMOVED events, for detach_disk()
        self._removed = set()
        self._removed_cv = threading.Condition()

    def connect(self) -> libvirt.virConnect:
        """Return a live connection, opening one if needed. Raises LibvirtUnavailable if the daemon is down."""
        with self._lock:
            self._last_used = time.monotonic()
            if self.conn is not None:
                try:
                    if self.conn.isAlive():
                        return self.conn
                except libvirt.libvirtError:
                    pass
                self._drop()  # daemon went away: forget the dead connection
            try:
                conn = libvirt.open(self.uri)
            except libvirt.libvirtError as e:
                if e.get_error_code() in _UNAVAILABLE_CODES:
                    logger.debug(f"libvirt unavailable at {self.uri}: {e}")
                    raise LibvirtUnavailable(e.get_error_message() or str(e)) from e
                logger.error(f"Failed to connect to libvirt: {e}")
                raise
            logger.info(f"Connected to libvirt at {self.uri}")
            self.conn = conn
            self._register_events(conn)
        event_bus.publish({"kind": "connection", "event": "connected"})
        return conn

    def is_alive(self) -> bool:
        """True if a connection is open and alive. Never connects."""
        conn = self.conn
        try:
            return conn is not None and bool(conn.isAlive())
        except libvirt.libvirtError:
            return False

    def idle_seconds(self) -> float:
        return time.monotonic() - self._last_used

    def _register_events(self, conn: libvirt.virConnect) -> None:
        try:
            conn.setKeepAlive(5, 3)
        except libvirt.libvirtError:
            pass  # not supported by local-only drivers (e.g. test:///)

        def on_close(_conn, reason, _opaque):
            logger.warning(f"libvirt connection closed (reason {reason})")
            event_bus.publish({"kind": "connection", "event": "disconnected"})

        def on_domain(_conn, dom, event, detail, _opaque):
            self._record_lifecycle(dom.name(), event, detail)
            try:
                state = DOMAIN_STATES.get(dom.state()[0], "unknown")
            except libvirt.libvirtError:
                state = "undefined"
            event_bus.publish({"kind": "vm", "event": DOMAIN_EVENTS.get(event, str(event)),
                               "uuid": dom.UUIDString(), "name": dom.name(), "state": state})

        def on_reboot(_conn, dom, _opaque):
            power_history.record(dom.name(), "rebooted", "libvirt", "reset or guest reboot (an ACPI reboot the app sent "
                                 "shows as a vm-manager entry just before)")
            event_bus.publish({"kind": "vm", "event": "rebooted", "uuid": dom.UUIDString(),
                               "name": dom.name(), "state": "running"})

        def on_device_removed(_conn, dom, alias, _opaque):
            with self._removed_cv:
                self._removed.add((dom.UUIDString(), alias))
                self._removed_cv.notify_all()
            self._publish_vm(dom, "device_removed", device=alias)

        def on_network(_conn, net, event, _detail, _opaque):
            event_bus.publish({"kind": "network", "event": event, "name": net.name()})

        def on_pool(_conn, pool, event, _detail, _opaque):
            event_bus.publish({"kind": "pool", "event": event, "name": pool.name()})

        # Each registration holds a reference on the connection: they are deregistered in _drop(),
        # otherwise close() would leave the socket open and keep the daemon alive.
        registrations = [
            (lambda: conn.domainEventRegisterAny(None, libvirt.VIR_DOMAIN_EVENT_ID_LIFECYCLE, on_domain, None),
             conn.domainEventDeregisterAny),
            (lambda: conn.domainEventRegisterAny(None, libvirt.VIR_DOMAIN_EVENT_ID_REBOOT, on_reboot, None),
             conn.domainEventDeregisterAny),
            (lambda: conn.domainEventRegisterAny(None, libvirt.VIR_DOMAIN_EVENT_ID_DEVICE_REMOVED,
                                                 on_device_removed, None),
             conn.domainEventDeregisterAny),
            (lambda: conn.networkEventRegisterAny(None, libvirt.VIR_NETWORK_EVENT_ID_LIFECYCLE, on_network, None),
             conn.networkEventDeregisterAny),
            (lambda: conn.storagePoolEventRegisterAny(None, libvirt.VIR_STORAGE_POOL_EVENT_ID_LIFECYCLE, on_pool, None),
             conn.storagePoolEventDeregisterAny),
        ]
        self._callback_ids = []
        try:
            conn.registerCloseCallback(on_close, None)
            self._callback_ids.append((lambda _id: conn.unregisterCloseCallback(), None))
        except libvirt.libvirtError as e:
            logger.warning(f"Could not register libvirt close callback: {e}")
        for register, deregister in registrations:
            try:
                self._callback_ids.append((deregister, register()))
            except libvirt.libvirtError as e:
                logger.warning(f"Could not register libvirt event callback: {e}")

    def _drop(self) -> None:
        """Deregister callbacks and close the current connection (lock held)"""
        conn, self.conn = self.conn, None
        if conn is None:
            return
        for deregister, callback_id in reversed(self._callback_ids):
            try:
                deregister(callback_id)
            except libvirt.libvirtError:
                pass  # connection already dead
        self._callback_ids = []
        try:
            conn.close()
        except libvirt.libvirtError:
            pass

    @staticmethod
    def _publish_vm(dom: libvirt.virDomain, event: str, **extra) -> None:
        try:
            state = DOMAIN_STATES.get(dom.state()[0], "unknown")
        except libvirt.libvirtError:
            state = "undefined"
        event_bus.publish({"kind": "vm", "event": event, "uuid": dom.UUIDString(), "name": dom.name(),
                           "state": state, **extra})

    def disconnect(self):
        """Close the connection (if any)"""
        with self._lock:
            if self.conn is not None:
                self._drop()
                logger.info("Disconnected from libvirt")

    def close_if_idle(self, idle_seconds: float) -> bool:
        """Close the connection if it was not used for idle_seconds; True if it was closed"""
        with self._lock:
            if self.conn is None or self.idle_seconds() < idle_seconds:
                return False
            self._drop()
        logger.info(f"Closed the idle libvirt connection (unused for {idle_seconds / 60:g} min)")
        return True

    # VM Operations

    def _domain_dict(self, domain: libvirt.virDomain) -> Dict[str, Any]:
        state, max_mem, mem, vcpu, cpu_time = domain.info()
        return {
            "uuid": domain.UUIDString(),
            "name": domain.name(),
            "id": domain.ID(),
            "state": DOMAIN_STATES.get(state, "unknown"),
            "max_memory": max_mem,
            "memory": max_mem if state != libvirt.VIR_DOMAIN_RUNNING else mem,
            "vcpu": vcpu,
            "cpu_time": cpu_time,
        }

    def list_vms(self) -> List[Dict[str, Any]]:
        """List all VMs (running and defined)"""
        conn = self.connect()
        vms = []
        for d in conn.listAllDomains(0):
            try:
                vms.append(self._domain_dict(d))
            except libvirt.libvirtError:
                pass  # undefined meanwhile (e.g. by another client)
        return vms

    def get_vm(self, name: str) -> Optional[Dict[str, Any]]:
        """Get VM by name"""
        conn = self.connect()
        try:
            domain = conn.lookupByName(name)
        except libvirt.libvirtError:
            return None
        return {
            **self._domain_dict(domain),
            "xml": domain.XMLDesc(0),
            "autostart": bool(domain.autostart()),
        }

    def get_vm_xml(self, name: str, inactive: bool = False) -> Optional[str]:
        try:
            return self.connect().lookupByName(name).XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE if inactive else 0)
        except libvirt.libvirtError:
            return None

    def create_vm(self, name: str, memory: int, vcpu: int,
                  disk_xml: str, network_xml: str,
                  arch: str = "x86_64", boot_devs: Optional[List[str]] = None,
                  metadata_xml: str = "", iommu: bool = False) -> str:
        """Define a new VM. memory is in MiB. metadata_xml goes inside <metadata>.
        iommu: add a virtual IOMMU (domain_xml.set_iommu), for vfio / VF passthrough in the guest."""
        conn = self.connect()
        boot_xml = "\n".join(f"<boot dev='{d}'/>" for d in (boot_devs or ["hd"]))
        if settings.private_consoles:
            graphics = "<graphics type='vnc'><listen type='none'/></graphics>"
        else:
            listen = quoteattr(settings.VNC_LISTEN)
            graphics = (f"<graphics type='vnc' port='-1' autoport='yes' listen={listen}>"
                        f"<listen type='address' address={listen}/></graphics>")
        # libvirt only creates as many pcie-root-ports as the devices need, and hot-plugging a
        # disk or NIC on q35 needs a free one: declare 16 (~8 spare after the built-in devices)
        root_ports = "<controller type='pci' index='0' model='pcie-root'/>" + \
            "<controller type='pci' model='pcie-root-port'/>" * 16

        # No <emulator> and machine='q35': libvirt resolves the emulator binary
        # and the latest q35 machine version from the host's capabilities.
        xml = f"""
        <domain type='kvm'>
            <name>{escape(name)}</name>
            {f"<metadata>{metadata_xml}</metadata>" if metadata_xml else ""}
            <memory unit='MiB'>{int(memory)}</memory>
            <currentMemory unit='MiB'>{int(memory)}</currentMemory>
            <vcpu placement='static'>{int(vcpu)}</vcpu>
            <os>
                <type arch={quoteattr(arch)} machine='q35'>hvm</type>
                {boot_xml}
            </os>
            <features>
                <acpi/>
                <apic/>
                {"<ioapic driver='qemu'/>" if iommu else ""}
            </features>
            <cpu mode='host-passthrough' check='none'/>
            <clock offset='utc'/>
            <on_poweroff>destroy</on_poweroff>
            <on_reboot>restart</on_reboot>
            <on_crash>destroy</on_crash>
            <devices>
                {disk_xml}
                {network_xml}
                {root_ports}
                <serial type='pty'>
                    <target port='0'/>
                </serial>
                <console type='pty'>
                    <target type='serial' port='0'/>
                </console>
                <channel type='unix'>
                    <target type='virtio' name='org.qemu.guest_agent.0'/>
                </channel>
                <input type='tablet' bus='usb'/>
                {graphics}
                <video>
                    <model type='virtio'/>
                </video>
                <rng model='virtio'>
                    <backend model='random'>/dev/urandom</backend>
                </rng>
                <vsock model='virtio'>
                    <cid auto='yes'/>
                </vsock>
                {domain_xml.IOMMU_XML if iommu else ""}
            </devices>
        </domain>
        """

        domain = conn.defineXML(xml)
        logger.info(f"Defined VM {name} with UUID {domain.UUIDString()}")
        return domain.UUIDString()

    def running_vm_names(self) -> List[str]:
        return sorted(d.name() for d in self.connect().listAllDomains(libvirt.VIR_CONNECT_LIST_DOMAINS_ACTIVE))

    @staticmethod
    def _record_lifecycle(name: str, event: int, detail: int) -> None:
        """Power history (services/power_history): starts, shutdowns (guest or host initiated), stops"""
        try:
            if event == libvirt.VIR_DOMAIN_EVENT_STARTED:
                what = {libvirt.VIR_DOMAIN_EVENT_STARTED_BOOTED: "booted",
                        libvirt.VIR_DOMAIN_EVENT_STARTED_RESTORED: "restored",
                        libvirt.VIR_DOMAIN_EVENT_STARTED_FROM_SNAPSHOT: "started from a snapshot"}.get(detail)
                if what:
                    power_history.record(name, "started", "libvirt", what)
            elif event == libvirt.VIR_DOMAIN_EVENT_SHUTDOWN and detail in (1, 2):  # GUEST, HOST
                power_history.record(name, "shutting down", "guest" if detail == 1 else "libvirt",
                                     "the guest OS shut down by itself" if detail == 1
                                     else "ACPI power button pressed by a libvirt client")
            elif event == libvirt.VIR_DOMAIN_EVENT_STOPPED:
                what = {libvirt.VIR_DOMAIN_EVENT_STOPPED_SHUTDOWN: "powered off",
                        libvirt.VIR_DOMAIN_EVENT_STOPPED_DESTROYED: "forced off",
                        libvirt.VIR_DOMAIN_EVENT_STOPPED_CRASHED: "crashed",
                        libvirt.VIR_DOMAIN_EVENT_STOPPED_FAILED: "failed"}.get(detail)
                if what:
                    power_history.record(name, "stopped", "libvirt", what)
            elif event == libvirt.VIR_DOMAIN_EVENT_CRASHED:
                power_history.record(name, "crashed", "libvirt", "guest panic")
        except Exception:  # never break event delivery
            logger.exception("power history")

    def start_vm(self, name: str) -> None:
        self._make_console_private(name)
        self.connect().lookupByName(name).create()
        power_history.app_action(name, "start")
        logger.info(f"Started VM {name}")

    def stop_vm(self, name: str, force: bool = False) -> None:
        domain = self.connect().lookupByName(name)
        if force:
            domain.destroy()
        else:
            domain.shutdown()
        power_history.app_action(name, "force stop" if force else "stop (ACPI)")
        logger.info(f"Stopped VM {name} (force={force})")

    def reboot_vm(self, name: str) -> None:
        self.connect().lookupByName(name).reboot()
        power_history.app_action(name, "reboot (ACPI)")
        logger.info(f"Rebooted VM {name}")

    def suspend_vm(self, name: str) -> None:
        self.connect().lookupByName(name).suspend()

    def resume_vm(self, name: str) -> None:
        self.connect().lookupByName(name).resume()

    def set_autostart(self, name: str, autostart: bool) -> None:
        self.connect().lookupByName(name).setAutostart(1 if autostart else 0)

    def delete_vm(self, name: str, delete_disks: bool = False) -> bool:
        """Delete a VM. Returns False if it did not exist in libvirt."""
        conn = self.connect()
        try:
            domain = conn.lookupByName(name)
        except libvirt.libvirtError:
            return False
        power_history.forget(name)

        disk_paths = []
        if delete_disks:
            # Running + saved config: disks attached or detached for the next start count too
            roots = [ET.fromstring(domain.XMLDesc(0)),
                     ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))]
            for root in roots:
                for disk in domain_xml.disk_elements(root):
                    path = domain_xml.disk_info(disk)["path"]
                    # Data disks and our generated cloud-init seed, never shared install ISOs
                    if path and path not in disk_paths and (disk.get("device") == "disk" or domain_xml.is_seed(path)):
                        disk_paths.append(path)

        if domain.isActive():
            domain.destroy()
        if not delete_disks:
            # kept disks must not carry the internal snapshots' data (unreachable once the VM is undefined)
            self.drop_snapshots(domain)
        try:
            domain.undefineFlags(
                libvirt.VIR_DOMAIN_UNDEFINE_MANAGED_SAVE
                | libvirt.VIR_DOMAIN_UNDEFINE_SNAPSHOTS_METADATA
                | libvirt.VIR_DOMAIN_UNDEFINE_NVRAM
            )
        except libvirt.libvirtError:
            domain.undefine()  # driver without support for those flags

        for path in disk_paths:
            try:
                conn.storageVolLookupByPath(path).delete(0)
            except libvirt.libvirtError as e:
                logger.warning(f"Could not delete disk {path}: {e}")

        logger.info(f"Deleted VM {name}")
        return True

    def list_vm_metadata(self, uri: str) -> Dict[str, str]:
        """{vm name: metadata element XML} for every domain carrying metadata in namespace uri"""
        result = {}
        for dom in self.connect().listAllDomains(0):
            try:
                result[dom.name()] = dom.metadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, uri,
                                                  libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            except libvirt.libvirtError:
                pass  # no metadata in that namespace
        return result

    def get_vm_console(self, name: str) -> Optional[Dict[str, Any]]:
        """Get VM graphical console information"""
        xml = self.get_vm_xml(name)
        if xml is None:
            return None
        graphics = ET.fromstring(xml).find("./devices/graphics")
        if graphics is None:
            return None
        port = int(graphics.get("port", "-1"))
        listen = graphics.get("listen", "127.0.0.1")
        return {
            "type": graphics.get("type", "vnc"),
            "host": listen if listen not in ("0.0.0.0", "::") else "127.0.0.1",
            "port": port if port > 0 else None,
        }

    def console_on_tcp(self, name: str) -> bool:
        """The running VM's console listens on a TCP port"""
        console = self.get_vm_console(name)
        return bool(console and console["port"])

    def open_console(self, name: str) -> socket.socket:
        """Socket connected to the running VM's VNC server. Goes through libvirt (works without any VNC port),
        else through the port of VMs that have one."""
        try:
            fd = self._domain(name).openGraphicsFD(0, libvirt.VIR_DOMAIN_OPEN_GRAPHICS_SKIPAUTH)
            return socket.socket(fileno=fd)
        except libvirt.libvirtError as e:
            console = self.get_vm_console(name)
            if not console or not console["port"]:
                raise OSError(str(e))
        return socket.create_connection((console["host"], console["port"]), timeout=10)

    def _make_console_private(self, name: str) -> None:
        """Before a cold start: VMs of lab groups and clusters created when consoles had a TCP port lose it
        (VNC_LISTEN=none). Other VMs may be used with another viewer: left alone."""
        if not settings.private_consoles:
            return
        try:
            domain = self._domain(name)
            if domain.isActive():
                return
            root = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE | libvirt.VIR_DOMAIN_XML_SECURE))
            if not domain_xml.is_lab_vm(root) or not domain_xml.make_console_private(root):
                return
            self.connect().defineXML(ET.tostring(root, encoding="unicode"))
            logger.info(f"{name}: console port removed")
        except libvirt.libvirtError as e:
            logger.warning(f"Could not remove the console port of {name}: {e}")

    def get_vm_nics(self, name: str) -> List[Dict[str, Any]]:
        """NICs of the running and saved definitions, in device order (available when the VM is off).

        Each: {network, mac, type, model, link_state, device, pending}; pending (running VM only) is
        "attach" (appears at next start), "detach" (goes away when the guest releases it / at shutdown)
        or "change" (saved network / link state differ from the running ones).
        """
        try:
            domain = self._domain(name)
        except libvirt.libvirtError:
            return []
        live, config = self._xml_roots(domain)
        current = live if live is not None else config
        nics, seen = [], set()
        for root in (current, config):
            for el in domain_xml.interface_elements(root):
                info = domain_xml.nic_info(el)
                if info["mac"] in seen:
                    continue
                seen.add(info["mac"])
                info.pop("alias")
                info["pending"] = None
                # A NIC on an SR-IOV VF pool network runs as <interface type='hostdev'> (no source network)
                info["vf"] = info["type"] == "hostdev"
                if live is not None and info["mac"]:
                    el_live = domain_xml.find_interface(live, info["mac"])
                    el_config = domain_xml.find_interface(config, info["mac"])
                    if info["type"] == "hostdev" and el_config is not None:
                        saved = domain_xml.nic_info(el_config)
                        info["network"] = saved["network"]
                        info["vlan"] = info["vlan"] or saved["vlan"]
                    if el_live is None:
                        info["pending"] = "attach"
                    elif el_config is None:
                        info["pending"] = "detach"
                    else:
                        saved = domain_xml.nic_info(el_config)
                        if (saved["network"], saved["link_state"]) != (info["network"], info["link_state"]):
                            info["pending"] = "change"
                nics.append(info)
        # Shut off: a VF pool NIC is a plain type='network' without model; ask the network
        for info in nics:
            if not info["vf"] and info["type"] == "network" and not info["model"] and info["network"]:
                info["vf"] = self.network_forward_mode(info["network"]) == "hostdev"
        return nics

    def vm_has_iommu(self, name: str) -> Dict[str, Any]:
        """{"enabled": in the saved config, "active": in the running instance (None when shut off)}"""
        live, config = self._xml_roots(self._domain(name))
        return {"enabled": domain_xml.has_iommu(config),
                "active": domain_xml.has_iommu(live) if live is not None else None}

    def set_vm_iommu(self, name: str, enabled: bool) -> None:
        """Add / remove the vIOMMU in the saved config (applies at the next cold start)"""
        domain = self._domain(name)
        _live, config = self._xml_roots(domain)
        if domain_xml.has_iommu(config) == enabled:
            return
        if config.find("./os/type") is None or "q35" not in (config.find("./os/type").get("machine") or ""):
            raise ValueError("A virtual IOMMU needs a q35 machine")
        domain_xml.set_iommu(config, enabled)
        self.connect().defineXML(ET.tostring(config, encoding="unicode"))
        self._publish_vm(domain, "devices")

    def attach_nic(self, name: str, xml: str) -> Dict[str, Any]:
        """Attach a NIC (hot-plug when running, like attach_disk); returns {"pending", "error", "mac"}"""
        result = self.attach_disk(name, xml)  # generic attach: live + config, config-only fallback
        el = ET.fromstring(xml)
        mac = domain_xml.nic_info(el)["mac"]
        if mac is None:
            # libvirt generated the MAC: the newest interface of the saved config
            _live, config = self._xml_roots(self._domain(name))
            ifaces = domain_xml.interface_elements(config)
            mac = domain_xml.nic_info(ifaces[-1])["mac"] if ifaces else None
        return {**result, "mac": mac}

    def detach_nic(self, name: str, mac: str, timeout: float = 15.0) -> Dict[str, Any]:
        """Detach a NIC; when running, hot-unplug and wait for the guest to release it (DEVICE_REMOVED).
        Returns {"pending"}: True = removed from the saved config, still plugged until the next shutdown."""
        domain = self._domain(name)
        live, config = self._xml_roots(domain)
        el_config = domain_xml.find_interface(config, mac)
        el_live = domain_xml.find_interface(live, mac) if live is not None else None
        if el_config is None and el_live is None:
            raise LookupError(f"VM {name} has no NIC {mac}")

        if el_live is None:
            domain.detachDeviceFlags(ET.tostring(el_config, encoding="unicode"), libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            self._publish_vm(domain, "devices")
            return {"pending": False}

        key = (domain.UUIDString(), domain_xml.nic_info(el_live)["alias"])
        with self._removed_cv:
            self._removed.discard(key)
        flags = libvirt.VIR_DOMAIN_AFFECT_LIVE | (libvirt.VIR_DOMAIN_AFFECT_CONFIG if el_config is not None else 0)
        try:
            domain.detachDeviceFlags(ET.tostring(el_live, encoding="unicode"), flags)
        except libvirt.libvirtError as e:
            if el_config is None:
                raise
            logger.warning(f"Hot-unplug of NIC {mac} from {name} refused, detaching at next shutdown: {e}")
            domain.detachDeviceFlags(ET.tostring(el_config, encoding="unicode"), libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            self._publish_vm(domain, "devices")
            return {"pending": True}

        def gone() -> bool:
            return not domain.isActive() or domain_xml.find_interface(ET.fromstring(domain.XMLDesc(0)), mac) is None

        deadline = time.monotonic() + timeout
        with self._removed_cv:
            while key not in self._removed and time.monotonic() < deadline:
                self._removed_cv.wait(min(deadline - time.monotonic(), 2.0))
                if key not in self._removed and gone():
                    break
            self._removed.discard(key)
        removed = gone()
        self._publish_vm(domain, "devices")
        return {"pending": not removed}

    def update_nic(self, name: str, mac: str, link_state: Optional[str] = None,
                   network: Optional[str] = None) -> Dict[str, Any]:
        """Change a NIC's link state (up/down: cable plugged or not) and/or source network, live when
        running and in the saved config. Returns {"pending", "error"}: pending = only saved (the running
        instance refused the change, e.g. a hostdev VF can't change network live)."""
        domain = self._domain(name)
        live, config = self._xml_roots(domain)
        el_config = domain_xml.find_interface(config, mac)
        el_live = domain_xml.find_interface(live, mac) if live is not None else None
        if el_config is None and el_live is None:
            raise LookupError(f"VM {name} has no NIC {mac}")
        pending, error = False, None
        if el_live is not None:
            try:
                domain.updateDeviceFlags(domain_xml.nic_update_xml(el_live, link_state, network),
                                         libvirt.VIR_DOMAIN_AFFECT_LIVE)
            except libvirt.libvirtError as e:
                if el_config is None:
                    raise
                pending, error = True, e.get_error_message() or str(e)
        elif live is not None:
            pending = True  # attached for the next start only
        if el_config is not None:
            domain.updateDeviceFlags(domain_xml.nic_update_xml(el_config, link_state, network),
                                     libvirt.VIR_DOMAIN_AFFECT_CONFIG)
        self._publish_vm(domain, "devices")
        return {"pending": pending, "error": error}

    def network_forward_mode(self, name: str) -> Optional[str]:
        """Forward mode of a libvirt network (nat, route, bridge, hostdev, ...; "isolated" without
        <forward>), None if it doesn't exist"""
        try:
            root = ET.fromstring(self.connect().networkLookupByName(name).XMLDesc(0))
        except libvirt.libvirtError:
            return None
        forward = root.find("forward")
        return forward.get("mode", "nat") if forward is not None else "isolated"

    def network_pf(self, name: str) -> Optional[str]:
        """PF of an SR-IOV VF pool network (<forward mode='hostdev'><pf dev/>), None otherwise"""
        try:
            root = ET.fromstring(self.connect().networkLookupByName(name).XMLDesc(0))
        except libvirt.libvirtError:
            return None
        pf = root.find("./forward[@mode='hostdev']/pf")
        return pf.get("dev") if pf is not None else None

    def get_vm_interfaces(self, name: str) -> List[Dict[str, Any]]:
        """Interfaces with IPs from DHCP leases (only for running VMs)"""
        conn = self.connect()
        try:
            domain = conn.lookupByName(name)
        except libvirt.libvirtError:
            return []
        if not domain.isActive():
            return []
        try:
            ifaces = domain.interfaceAddresses(libvirt.VIR_DOMAIN_INTERFACE_ADDRESSES_SRC_LEASE)
        except libvirt.libvirtError:
            return []
        return [
            {
                "name": iface_name,
                "mac": data.get("hwaddr"),
                "addresses": [a["addr"] for a in (data.get("addrs") or [])],
            }
            for iface_name, data in ifaces.items()
        ]

    # VM devices: CD-ROM, boot order, disks

    def _domain(self, name: str) -> libvirt.virDomain:
        return self.connect().lookupByName(name)

    @staticmethod
    def _xml_roots(domain: libvirt.virDomain):
        """(running XML or None if shut off, saved persistent XML)"""
        live = ET.fromstring(domain.XMLDesc(0)) if domain.isActive() else None
        config = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE | libvirt.VIR_DOMAIN_XML_SECURE))
        return live, config

    def get_vm_devices(self, name: str) -> Optional[Dict[str, Any]]:
        """Disks (with size and pending changes), the user CD-ROM and the boot order"""
        try:
            domain = self._domain(name)
        except libvirt.libvirtError:
            return None
        live, config = self._xml_roots(domain)
        current = live if live is not None else config
        boot = domain_xml.boot_disk(config)
        boot_target = domain_xml.disk_info(boot)["target"] if boot is not None else None

        disks = []
        seen = set()
        for root in (current, config):
            for el in domain_xml.disk_elements(root):
                info = domain_xml.disk_info(el)
                if info["target"] in seen:
                    continue
                seen.add(info["target"])
                info.pop("alias")
                info.pop("boot_order")
                info["boot"] = info["target"] == boot_target
                info["pending"] = None
                if live is not None:
                    in_live = domain_xml.find_disk(live, info["target"]) is not None
                    in_config = domain_xml.find_disk(config, info["target"]) is not None
                    info["pending"] = "attach" if not in_live else "detach" if not in_config else None
                info["capacity"] = self._disk_capacity(
                    domain, info, in_live=live is not None and info["pending"] != "attach")
                disks.append(info)

        cdrom = None
        cd_config = domain_xml.user_cdrom(config)
        cd_live = domain_xml.user_cdrom(live) if live is not None else None
        if cd_config is not None or cd_live is not None:
            info = domain_xml.disk_info(cd_live if cd_live is not None else cd_config)
            cdrom = {"target": info["target"], "path": info["path"],
                     # added while running: the device only exists from the next start
                     "pending": live is not None and cd_live is None}
        return {"disks": disks, "cdrom": cdrom, "boot_order": domain_xml.boot_order(config)}

    def _disk_capacity(self, domain: libvirt.virDomain, info: Dict[str, Any], in_live: bool) -> Optional[int]:
        if info["device"] != "disk" or not info["path"]:
            return None
        try:
            if in_live:
                return domain.blockInfo(info["target"])[0]
            return self.connect().storageVolLookupByPath(info["path"]).info()[1]
        except libvirt.libvirtError:
            return None

    def set_cdrom(self, name: str, iso_path: Optional[str]) -> Dict[str, Any]:
        """Insert (or eject with None) the user CD-ROM's media; adds a SATA CD-ROM if the VM has none.

        Returns {"target", "pending"}: pending=True when it only applies at the next start.
        """
        domain = self._domain(name)
        live, config = self._xml_roots(domain)
        cd_config = domain_xml.user_cdrom(config)
        cd_live = domain_xml.user_cdrom(live) if live is not None else None

        if cd_config is None and cd_live is None:
            if not iso_path:
                return {"target": None, "pending": False}
            # SATA CD-ROMs can't be hot-plugged: add it to the saved config
            target = domain_xml.next_target([r for r in (live, config) if r is not None], "sd")
            domain.attachDeviceFlags(domain_xml.cdrom_xml(target, iso_path), libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            self._publish_vm(domain, "devices")
            return {"target": target, "pending": live is not None, "added": True}

        if cd_live is not None:
            # Two calls: the running and saved definitions may differ (e.g. a one-shot boot order
            # puts <boot order='1'/> on the running CD-ROM only). FORCE: eject even if the tray is locked.
            domain.updateDeviceFlags(domain_xml.media_change_xml(cd_live, iso_path),
                                     libvirt.VIR_DOMAIN_AFFECT_LIVE | libvirt.VIR_DOMAIN_DEVICE_MODIFY_FORCE)
            if cd_config is not None:
                domain.updateDeviceFlags(domain_xml.media_change_xml(cd_config, iso_path),
                                         libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            pending = False
        else:
            domain.updateDeviceFlags(domain_xml.media_change_xml(cd_config, iso_path),
                                     libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            pending = live is not None
        self._publish_vm(domain, "devices")
        target = domain_xml.disk_info(cd_live if cd_live is not None else cd_config)["target"]
        return {"target": target, "pending": pending, "added": False}

    def set_boot_order(self, name: str, order: List[str]) -> None:
        """Persistent boot order (applies at the next cold start)"""
        domain = self._domain(name)
        _live, config = self._xml_roots(domain)
        domain_xml.set_boot_order(config, order)
        self.connect().defineXML(ET.tostring(config, encoding="unicode"))
        self._publish_vm(domain, "devices")

    def start_vm_with_boot_order(self, name: str, order: List[str]) -> None:
        """One-shot boot order: define it, start, then restore the saved definition.

        The running instance keeps this order (guest reboots too); the next cold start uses the original.
        """
        self._make_console_private(name)
        conn = self.connect()
        domain = conn.lookupByName(name)
        original = domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE | libvirt.VIR_DOMAIN_XML_SECURE)
        once = ET.fromstring(original)
        domain_xml.set_boot_order(once, order)
        conn.defineXML(ET.tostring(once, encoding="unicode"))
        try:
            domain.create()
        finally:
            conn.defineXML(original)
        logger.info(f"Started VM {name} with one-shot boot order {order}")

    def attach_disk(self, name: str, xml: str) -> Dict[str, Any]:
        """Attach a disk to the saved config and, if running, live (hot-plug).

        Returns {"pending", "error"}: pending=True when it only applies at the next start
        (error = why hot-plug failed, if it was tried).
        """
        domain = self._domain(name)
        if domain.isActive():
            try:
                domain.attachDeviceFlags(xml, libvirt.VIR_DOMAIN_AFFECT_LIVE | libvirt.VIR_DOMAIN_AFFECT_CONFIG)
                self._publish_vm(domain, "devices")
                return {"pending": False, "error": None}
            except libvirt.libvirtError as e:
                logger.warning(f"Hot-plug into {name} failed, attaching for next start: {e}")
                domain.attachDeviceFlags(xml, libvirt.VIR_DOMAIN_AFFECT_CONFIG)
                self._publish_vm(domain, "devices")
                return {"pending": True, "error": e.get_error_message() or str(e)}
        domain.attachDeviceFlags(xml, libvirt.VIR_DOMAIN_AFFECT_CONFIG)
        self._publish_vm(domain, "devices")
        return {"pending": False, "error": None}

    def detach_disk(self, name: str, target: str, timeout: float = 15.0) -> Dict[str, Any]:
        """Detach a disk; when running, hot-unplug and wait for the guest to release it.

        Returns {"pending", "path"}: pending=True when the guest didn't release it in time (or the bus
        can't hot-unplug). It is removed from the saved config either way, so it goes away at the
        next shutdown.
        """
        domain = self._domain(name)
        live, config = self._xml_roots(domain)
        el_config = domain_xml.find_disk(config, target)
        el_live = domain_xml.find_disk(live, target) if live is not None else None
        if el_config is None and el_live is None:
            raise ValueError(f"No disk {target}")
        path = domain_xml.disk_info(el_live if el_live is not None else el_config)["path"]

        if el_live is None:
            domain.detachDeviceFlags(ET.tostring(el_config, encoding="unicode"), libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            self._publish_vm(domain, "devices")
            return {"pending": False, "path": path}

        key = (domain.UUIDString(), domain_xml.disk_info(el_live)["alias"])
        with self._removed_cv:
            self._removed.discard(key)
        flags = libvirt.VIR_DOMAIN_AFFECT_LIVE | (libvirt.VIR_DOMAIN_AFFECT_CONFIG if el_config is not None else 0)
        try:
            domain.detachDeviceFlags(ET.tostring(el_live, encoding="unicode"), flags)
        except libvirt.libvirtError as e:
            if el_config is None:
                raise
            logger.warning(f"Hot-unplug of {target} from {name} refused, detaching at next shutdown: {e}")
            domain.detachDeviceFlags(ET.tostring(el_config, encoding="unicode"), libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            self._publish_vm(domain, "devices")
            return {"pending": True, "path": path}

        def gone() -> bool:
            return not domain.isActive() or domain_xml.find_disk(ET.fromstring(domain.XMLDesc(0)), target) is None

        # The guest must acknowledge the unplug: wait for libvirt's DEVICE_REMOVED event
        deadline = time.monotonic() + timeout
        with self._removed_cv:
            while key not in self._removed and time.monotonic() < deadline:
                self._removed_cv.wait(min(deadline - time.monotonic(), 2.0))
                if key not in self._removed and gone():
                    break  # event missed (e.g. libvirt reconnected); the device is gone anyway
            self._removed.discard(key)
        removed = gone()
        self._publish_vm(domain, "devices")
        return {"pending": not removed, "path": path}

    def resize_disk(self, name: str, target: str, capacity: int) -> None:
        """Grow a disk to capacity bytes: blockResize when running (QEMU owns the image), else vol.resize"""
        domain = self._domain(name)
        live, config = self._xml_roots(domain)
        el_live = domain_xml.find_disk(live, target) if live is not None else None
        el = el_live if el_live is not None else domain_xml.find_disk(config, target)
        if el is None or el.get("device") != "disk":
            raise ValueError(f"No disk {target}")
        if el_live is not None:
            domain.blockResize(target, int(capacity), libvirt.VIR_DOMAIN_BLOCK_RESIZE_BYTES)
        else:
            self.connect().storageVolLookupByPath(domain_xml.disk_info(el)["path"]).resize(int(capacity), 0)
        self._publish_vm(domain, "devices")

    def set_config_resources(self, name: str, memory_mib: int, vcpu: int) -> bool:
        """Change RAM / vCPUs in the saved config (applies at the next cold start). True if it changed."""
        domain = self._domain(name)
        root = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
        kib = int(memory_mib) * 1024

        def kib_of(tag: str) -> int:
            el = root.find(tag)
            if el is None:
                return 0
            unit = (el.get("unit") or "KiB").lower()
            factor = {"kib": 1, "k": 1, "mib": 1024, "m": 1024, "gib": 1024 ** 2, "g": 1024 ** 2, "b": 1 / 1024,
                      "bytes": 1 / 1024}.get(unit, 1)
            return int(int(el.text or 0) * factor)

        vcpu_el = root.find("vcpu")
        cur_vcpu = int(vcpu_el.text) if vcpu_el is not None and vcpu_el.text else 0
        if kib_of("memory") == kib and kib_of("currentMemory") in (kib, 0) and cur_vcpu == int(vcpu):
            return False
        cfg = libvirt.VIR_DOMAIN_AFFECT_CONFIG
        if kib >= kib_of("memory"):
            domain.setMemoryFlags(kib, cfg | libvirt.VIR_DOMAIN_MEM_MAXIMUM)
            domain.setMemoryFlags(kib, cfg)
        else:
            domain.setMemoryFlags(kib, cfg)
            domain.setMemoryFlags(kib, cfg | libvirt.VIR_DOMAIN_MEM_MAXIMUM)
        if int(vcpu) >= cur_vcpu:
            domain.setVcpusFlags(int(vcpu), cfg | libvirt.VIR_DOMAIN_VCPU_MAXIMUM)
            domain.setVcpusFlags(int(vcpu), cfg)
        else:
            domain.setVcpusFlags(int(vcpu), cfg)
            domain.setVcpusFlags(int(vcpu), cfg | libvirt.VIR_DOMAIN_VCPU_MAXIMUM)
        self._publish_vm(domain, "updated")
        return True

    def disk_with_serial(self, name: str, serial: str) -> Optional[Dict[str, Any]]:
        """{target, path, live, config} of the disk with this <serial>, in the running or saved config"""
        domain = self._domain(name)
        live, config = self._xml_roots(domain)
        found: Optional[Dict[str, Any]] = None
        for label, root in (("live", live), ("config", config)):
            if root is None:
                continue
            for disk in domain_xml.disk_elements(root):
                if (disk.findtext("serial") or "") == serial:
                    info = domain_xml.disk_info(disk)
                    found = found or {"target": info["target"], "path": info["path"], "live": False, "config": False}
                    found[label] = True
        return found

    def next_disk_target(self, name: str, prefix: str) -> str:
        """First free vdX / sdX across the running and saved configs"""
        live, config = self._xml_roots(self._domain(name))
        return domain_xml.next_target([r for r in (live, config) if r is not None], prefix)

    def publish_vm_event(self, name: str, event: str) -> None:
        try:
            self._publish_vm(self._domain(name), event)
        except libvirt.libvirtError:
            pass

    def free_volume_name(self, pool_name: str, stem: str, ext: str) -> str:
        """<stem>1.<ext>, <stem>2.<ext>, ...: first name not taken in the pool"""
        pool = self.connect().storagePoolLookupByName(pool_name)
        try:
            pool.refresh(0)  # files created outside libvirt
        except libvirt.libvirtError:
            pass  # refused while another volume job (e.g. a clone) runs in the pool
        taken = set(pool.listVolumes())
        n = 1
        while f"{stem}{n}.{ext}" in taken:
            n += 1
        return f"{stem}{n}.{ext}"

    # Storage Operations

    def _pool_dict(self, pool: libvirt.virStoragePool) -> Dict[str, Any]:
        _state, capacity, allocation, available = pool.info()
        xml = pool.XMLDesc(0)
        root = ET.fromstring(xml)
        path = root.findtext("./target/path")
        return {
            "uuid": pool.UUIDString(),
            "name": pool.name(),
            "type": root.get("type", "dir"),
            "path": path,
            "state": "active" if pool.isActive() else "inactive",
            "capacity": capacity,
            "allocation": allocation,
            "available": available,
            "autostart": bool(pool.autostart()),
            "xml": xml,
        }

    def list_storage_pools(self) -> List[Dict[str, Any]]:
        """List all storage pools (active and inactive)"""
        conn = self.connect()
        pools = []
        for pool in conn.listAllStoragePools(0):
            try:
                if pool.isActive():
                    try:
                        pool.refresh(0)
                    except libvirt.libvirtError:
                        pass
                pools.append(self._pool_dict(pool))
            except libvirt.libvirtError as e:
                if not _vanished(e):
                    raise
        return pools

    def create_storage_pool(self, name: str, path: str,
                            pool_type: str = "dir", autostart: bool = True) -> str:
        """Define, build and start a directory storage pool"""
        conn = self.connect()
        xml = f"""
        <pool type={quoteattr(pool_type)}>
            <name>{escape(name)}</name>
            <target>
                <path>{escape(path)}</path>
            </target>
        </pool>
        """
        pool = conn.storagePoolDefineXML(xml, 0)
        try:
            pool.build(libvirt.VIR_STORAGE_POOL_BUILD_NO_OVERWRITE)
        except libvirt.libvirtError:
            pass  # directory already exists
        pool.create()
        pool.setAutostart(1 if autostart else 0)
        logger.info(f"Created storage pool {name}")
        return pool.UUIDString()

    def ensure_pool(self, name: str, path: str) -> libvirt.virStoragePool:
        """Return an active pool by name, creating it if needed"""
        conn = self.connect()
        try:
            pool = conn.storagePoolLookupByName(name)
        except libvirt.libvirtError:
            same_path = [p for p in conn.listAllStoragePools(0)
                         if ET.fromstring(p.XMLDesc(0)).findtext("./target/path") == path]
            if same_path:
                pool = same_path[0]
            else:
                self.create_storage_pool(name, path)
                pool = conn.storagePoolLookupByName(name)
        if not pool.isActive():
            pool.create()
        return pool

    def budget_domains(self) -> List[Dict[str, Any]]:
        """Every domain with its state, vCPUs, max memory (KiB) and, when running, its resident memory
        (memoryStats rss, KiB; None when QEMU doesn't report it): the host resource budget's input"""
        conn = self.connect()
        result = []
        for d in conn.listAllDomains(0):
            try:
                state, max_mem, _mem, vcpu, _t = d.info()
                rss = None
                if state == libvirt.VIR_DOMAIN_RUNNING:
                    try:
                        rss = d.memoryStats().get("rss")
                    except libvirt.libvirtError:
                        pass
                result.append({"name": d.name(), "state": DOMAIN_STATES.get(state, "unknown"),
                               "max_memory": max_mem, "vcpu": vcpu, "rss": rss})
            except libvirt.libvirtError:
                pass  # undefined meanwhile
        return result

    def pool_available(self, name: str) -> Optional[int]:
        """Free bytes of an active storage pool (refreshed first), None when it doesn't exist / isn't active"""
        try:
            pool = self.connect().storagePoolLookupByName(name)
            if not pool.isActive():
                return None
            try:
                pool.refresh(0)
            except libvirt.libvirtError:
                pass
            return int(pool.info()[3])
        except libvirt.libvirtError:
            return None

    def start_storage_pool(self, name: str) -> None:
        self.connect().storagePoolLookupByName(name).create()

    def stop_storage_pool(self, name: str) -> None:
        self.connect().storagePoolLookupByName(name).destroy()

    def delete_storage_pool(self, name: str) -> bool:
        """Undefine a storage pool (keeps its files on disk)"""
        conn = self.connect()
        try:
            pool = conn.storagePoolLookupByName(name)
        except libvirt.libvirtError:
            return False
        if pool.isActive():
            pool.destroy()
        pool.undefine()
        logger.info(f"Deleted storage pool {name}")
        return True

    def list_volumes(self, pool_name: str) -> List[Dict[str, Any]]:
        """List volumes in a pool"""
        pool = self.connect().storagePoolLookupByName(pool_name)
        if not pool.isActive():
            return []
        volumes = []
        for vol in pool.listAllVolumes(0):
            try:
                vol_type, capacity, allocation = vol.info()
                xml = vol.XMLDesc(0)
            except libvirt.libvirtError as e:
                if _vanished(e):
                    continue  # deleted meanwhile (e.g. a VM removed with its disks)
                raise
            root = ET.fromstring(xml)
            fmt = root.find("./target/format")
            volumes.append({
                "name": vol.name(),
                "key": vol.key(),
                "path": vol.path(),
                "type": VOLUME_TYPES.get(vol_type, "file"),
                "format": fmt.get("type") if fmt is not None else None,
                "capacity": capacity,
                "allocation": allocation,
            })
        return volumes

    def create_volume(self, pool_name: str, name: str,
                      capacity: int, format: str = "qcow2") -> str:
        """Create a volume, returns its path. capacity is in bytes."""
        pool = self.connect().storagePoolLookupByName(pool_name)
        xml = f"""
        <volume>
            <name>{escape(name)}</name>
            <capacity unit='bytes'>{int(capacity)}</capacity>
            <target>
                <format type={quoteattr(format)}/>
            </target>
        </volume>
        """
        vol = pool.createXML(xml, 0)
        logger.info(f"Created volume {name} in pool {pool_name}")
        return vol.path()

    def upload_volume(self, pool_name: str, name: str, size: int,
                      fileobj: BinaryIO, format: str = "raw") -> str:
        """Create a volume and stream file content into it, returns its path"""
        conn = self.connect()
        path = self.create_volume(pool_name, name, size, format)
        vol = conn.storageVolLookupByPath(path)
        stream = conn.newStream(0)
        try:
            vol.upload(stream, 0, size, 0)
            while True:
                chunk = fileobj.read(1024 * 1024)
                if not chunk:
                    break
                stream.send(chunk)
            stream.finish()
        except Exception:
            try:
                stream.abort()
            except libvirt.libvirtError:
                pass
            vol.delete(0)
            raise
        logger.info(f"Uploaded volume {name} to pool {pool_name}")
        return path

    def refresh_pool(self, pool_name: str) -> None:
        """Rescan a pool (picks up the real format of uploaded images)"""
        pool = self.connect().storagePoolLookupByName(pool_name)
        # Refused while another volume job (e.g. a cloud image clone) runs in the pool: retry
        for attempt in range(30):
            try:
                pool.refresh(0)
                return
            except libvirt.libvirtError as e:
                if attempt == 29:
                    logger.warning(f"Could not refresh pool {pool_name}: {e}")
                    return
                time.sleep(2)

    def clone_volume(self, pool_name: str, source_path: str, name: str, capacity: int) -> str:
        """Full qcow2 copy of source_path, grown to at least capacity bytes; returns its path"""
        conn = self.connect()
        source = conn.storageVolLookupByPath(source_path)
        pool = conn.storagePoolLookupByName(pool_name)
        xml = f"""
        <volume>
            <name>{escape(name)}</name>
            <capacity unit='bytes'>{int(source.info()[1])}</capacity>
            <target>
                <format type='qcow2'/>
            </target>
        </volume>
        """
        vol = pool.createXMLFrom(xml, source, 0)
        if capacity > vol.info()[1]:
            try:
                vol.resize(int(capacity), 0)
            except libvirt.libvirtError:
                vol.delete(0)
                raise
        logger.info(f"Cloned {source_path} to {name} in pool {pool_name}")
        return vol.path()

    def volume_exists(self, path: Optional[str]) -> bool:
        if not path:
            return False
        try:
            self.connect().storageVolLookupByPath(path)
            return True
        except libvirt.libvirtError:
            return False

    def volume_capacity(self, path: str) -> int:
        return self.connect().storageVolLookupByPath(path).info()[1]

    def delete_volume_by_path(self, path: str) -> bool:
        try:
            self.connect().storageVolLookupByPath(path).delete(0)
            return True
        except libvirt.libvirtError:
            return False

    def delete_volume(self, pool_name: str, name: str) -> bool:
        conn = self.connect()
        try:
            vol = conn.storagePoolLookupByName(pool_name).storageVolLookupByName(name)
        except libvirt.libvirtError:
            return False
        vol.delete(0)
        logger.info(f"Deleted volume {name} from pool {pool_name}")
        return True

    # Network Operations

    def list_networks(self) -> List[Dict[str, Any]]:
        """List all networks (active and inactive)"""
        conn = self.connect()
        networks = []
        for net in conn.listAllNetworks(0):
            try:
                networks.append({
                    "uuid": net.UUIDString(),
                    "name": net.name(),
                    "active": bool(net.isActive()),
                    "autostart": bool(net.autostart()),
                    "persistent": bool(net.isPersistent()),
                    "xml": net.XMLDesc(0),
                })
            except libvirt.libvirtError as e:
                if not _vanished(e):
                    raise
        return networks

    def create_network(self, name: str, xml: str, autostart: bool = True) -> str:
        net = self.connect().networkDefineXML(xml)
        net.create()
        net.setAutostart(1 if autostart else 0)
        logger.info(f"Created network {name}")
        return net.UUIDString()

    def start_network(self, name: str) -> None:
        self.connect().networkLookupByName(name).create()

    def stop_network(self, name: str) -> None:
        self.connect().networkLookupByName(name).destroy()

    def set_network_autostart(self, name: str, autostart: bool) -> None:
        self.connect().networkLookupByName(name).setAutostart(1 if autostart else 0)

    def get_network_leases(self, name: str) -> List[Dict[str, Any]]:
        net = self.connect().networkLookupByName(name)
        if not net.isActive():
            return []
        return net.DHCPLeases()

    def get_network_xml(self, name: str) -> str:
        return self.connect().networkLookupByName(name).XMLDesc(0)

    def redefine_network(self, xml: str, restart: bool) -> None:
        """Replace a network's persistent definition; restart it to apply if it is running"""
        conn = self.connect()
        net = conn.networkDefineXML(xml)
        if restart and net.isActive():
            net.destroy()
            net.create()

    def restart_network(self, name: str) -> None:
        net = self.connect().networkLookupByName(name)
        if net.isActive():
            net.destroy()
        net.create()

    def update_dhcp_host(self, name: str, command: str, mac: str, ip: str, hostname: Optional[str]) -> None:
        """Add / modify / delete a static DHCP host, live (no restart) and in the saved config"""
        net = self.connect().networkLookupByName(name)
        commands = {
            "add": libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
            "modify": libvirt.VIR_NETWORK_UPDATE_COMMAND_MODIFY,
            "delete": libvirt.VIR_NETWORK_UPDATE_COMMAND_DELETE,
        }
        name_attr = f" name={quoteattr(hostname)}" if hostname else ""
        xml = f"<host mac={quoteattr(mac)}{name_attr} ip={quoteattr(ip)}/>"
        flags = libvirt.VIR_NETWORK_UPDATE_AFFECT_CONFIG
        if net.isActive():
            flags |= libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE
        net.update(commands[command], libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST, -1, xml, flags)

    def update_dns_host(self, name: str, command: str, ip: str, hostnames: List[str]) -> None:
        """Add / delete a <dns><host> record, live (no restart) and in the saved config"""
        net = self.connect().networkLookupByName(name)
        commands = {"add": libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
                    "delete": libvirt.VIR_NETWORK_UPDATE_COMMAND_DELETE}
        names = "".join(f"<hostname>{escape(h)}</hostname>" for h in hostnames)
        xml = f"<host ip={quoteattr(ip)}>{names}</host>"
        flags = libvirt.VIR_NETWORK_UPDATE_AFFECT_CONFIG
        if net.isActive():
            flags |= libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE
        net.update(commands[command], libvirt.VIR_NETWORK_SECTION_DNS_HOST, -1, xml, flags)

    def network_interfaces(self, name: str) -> List[Dict[str, Any]]:
        """VM interfaces attached to a network: [{vm, mac, active}]"""
        result = []
        for dom in self.connect().listAllDomains(0):
            root = ET.fromstring(dom.XMLDesc(0))
            for iface in root.findall("./devices/interface[@type='network']"):
                source, mac = iface.find("source"), iface.find("mac")
                if source is not None and source.get("network") == name and mac is not None:
                    result.append({"vm": dom.name(), "mac": mac.get("address"), "active": bool(dom.isActive())})
        return result

    def delete_network(self, name: str) -> bool:
        conn = self.connect()
        try:
            net = conn.networkLookupByName(name)
        except libvirt.libvirtError:
            return False
        if net.isActive():
            net.destroy()
        net.undefine()
        logger.info(f"Deleted network {name}")
        return True

    # Snapshots (internal qcow2: disks + the memory state when the VM runs; docs/snapshots.md)

    def snapshot_blockers(self, name: str) -> List[str]:
        """Plain-words reasons why this VM can't have internal snapshots (empty list = it can)"""
        domain = self._domain(name)
        live, config = self._xml_roots(domain)
        reasons: List[str] = []
        for root in [r for r in (live, config) if r is not None]:
            os_el = root.find("os")
            loader = os_el.find("loader") if os_el is not None else None
            if ((os_el is not None and os_el.get("firmware") == "efi")
                    or (loader is not None and loader.get("type") == "pflash") or root.find("./os/nvram") is not None):
                reasons.append("it boots with UEFI firmware (its NVRAM can't be part of an internal snapshot)")
            if (root.find("./devices/hostdev") is not None
                    or root.find("./devices/interface[@type='hostdev']") is not None):
                reasons.append("it has a passed-through device (an SR-IOV VF NIC or a host PCI device): "
                               "its state lives in the hardware and can't be saved")
            for disk in domain_xml.disk_elements(root):
                if disk.get("device") != "disk":
                    continue  # CD-ROMs are read-only: not part of the snapshot
                info = domain_xml.disk_info(disk)
                if disk.get("type") not in ("file", "volume"):
                    reasons.append(f"disk {info['target']} is not a file ({disk.get('type')}): "
                                   "internal snapshots need qcow2 disk files")
                elif info["format"] != "qcow2":
                    reasons.append(f"disk {info['target']} is {info['format'] or 'raw'}, not qcow2: "
                                   "internal snapshots need qcow2 disks")
        return list(dict.fromkeys(reasons))

    @staticmethod
    def _snapshot_dict(snap: libvirt.virDomainSnapshot) -> Dict[str, Any]:
        root = ET.fromstring(snap.getXMLDesc(0))
        memory = root.find("memory")
        created = root.findtext("creationTime")
        meta = None
        dom_el = root.find("domain")
        if dom_el is not None and dom_el.find(f"./metadata/{{{VMM_NS}}}group") is not None:
            meta = LibvirtClient._group_meta(ET.tostring(dom_el, encoding="unicode"))
        try:
            current = bool(snap.isCurrent(0))
        except libvirt.libvirtError:
            current = False
        return {
            "name": root.findtext("name"),
            "description": root.findtext("description") or None,
            "created": int(created) if created else None,
            "state": root.findtext("state"),
            "memory": memory is not None and memory.get("snapshot") == "internal",
            "parent": root.findtext("./parent/name"),
            "current": current,
            "group_meta": meta,  # the domain's vmm:group metadata at snapshot time (router: the group spec)
        }

    def list_snapshots(self, name: str) -> List[Dict[str, Any]]:
        """Snapshots of a VM, oldest first"""
        snaps = []
        for snap in self._domain(name).listAllSnapshots(0):
            try:
                snaps.append(self._snapshot_dict(snap))
            except libvirt.libvirtError:
                pass  # deleted meanwhile
        return sorted(snaps, key=lambda s: (s["created"] or 0, s["name"]))

    def has_snapshot(self, name: str, snap_name: str) -> bool:
        try:
            self._domain(name).snapshotLookupByName(snap_name, 0)
            return True
        except libvirt.libvirtError:
            return False

    def create_snapshot(self, name: str, snap_name: str, description: Optional[str] = None) -> Dict[str, Any]:
        """Internal snapshot: disks, plus the memory state when the VM runs (or is paused)"""
        domain = self._domain(name)
        active = domain.isActive()
        desc = f"<description>{escape(description)}</description>" if description else ""
        memory = "<memory snapshot='internal'/>" if active else "<memory snapshot='no'/>"
        xml = f"<domainsnapshot><name>{escape(snap_name)}</name>{desc}{memory}</domainsnapshot>"
        snap = domain.snapshotCreateXML(xml, 0)
        logger.info(f"Created snapshot {snap_name} of {name} (memory={active})")
        self._publish_snapshot(domain, "created", snap_name)
        return self._snapshot_dict(snap)

    def revert_snapshot(self, name: str, snap_name: str, paused: bool = False, running: bool = False) -> None:
        """Revert to a snapshot. paused / running override the state it was taken in (memory snapshots only)."""
        domain = self._domain(name)
        snap = domain.snapshotLookupByName(snap_name, 0)
        flags = (libvirt.VIR_DOMAIN_SNAPSHOT_REVERT_PAUSED if paused
                 else libvirt.VIR_DOMAIN_SNAPSHOT_REVERT_RUNNING if running else 0)
        try:
            domain.revertToSnapshot(snap, flags)
        except libvirt.libvirtError as e:
            if e.get_error_code() != libvirt.VIR_ERR_SNAPSHOT_REVERT_RISKY:
                raise
            # e.g. the running VM's config changed since: the revert has to restart QEMU
            domain.revertToSnapshot(snap, flags | libvirt.VIR_DOMAIN_SNAPSHOT_REVERT_FORCE)
        logger.info(f"Reverted {name} to snapshot {snap_name}")
        self._publish_snapshot(domain, "reverted", snap_name)

    def delete_snapshot(self, name: str, snap_name: str) -> None:
        domain = self._domain(name)
        domain.snapshotLookupByName(snap_name, 0).delete(0)
        logger.info(f"Deleted snapshot {snap_name} of {name}")
        self._publish_snapshot(domain, "deleted", snap_name)

    @staticmethod
    def _publish_snapshot(domain: libvirt.virDomain, event: str, snap_name: str) -> None:
        event_bus.publish({"kind": "snapshot", "event": event, "uuid": domain.UUIDString(),
                           "name": domain.name(), "snapshot": snap_name})

    def set_guest_time(self, name: str, tolerance: float = 5.0) -> Optional[str]:
        """Set the guest clock to the host's through the guest agent. None if it's in sync afterwards,
        else why not (no agent, command forbidden...). qemu-ga also runs `hwclock -w`, which fails in
        guests without hwclock although the clock was set: the clock is read back to tell."""
        domain = self._domain(name)
        error = None
        for _attempt in range(5):  # the agent may need a moment after a resume
            now = time.time()
            try:
                domain.setTime({"seconds": int(now), "nseconds": int((now % 1) * 1e9)}, 0)
                return None
            except libvirt.libvirtError as e:
                error = e.get_error_message() or str(e)
                try:
                    guest_ns = self.agent_command(name, "guest-get-time", timeout=5)
                    if guest_ns is not None and abs(guest_ns / 1e9 - time.time()) <= tolerance:
                        return None
                except libvirt.libvirtError:
                    pass
            time.sleep(2)
        return error

    def drop_snapshots(self, domain: libvirt.virDomain) -> None:
        """Delete every snapshot of a domain (their data lives inside its qcow2 disks)"""
        try:
            snaps = domain.listAllSnapshots(0)
        except libvirt.libvirtError:
            return
        for snap in snaps:
            try:
                snap.delete(0)
            except libvirt.libvirtError as e:
                logger.warning(f"Could not delete snapshot {snap.getName()} of {domain.name()}: {e}")

    # Lab groups: app metadata on domains / networks

    @staticmethod
    def _group_meta(xml: str) -> Optional[Dict[str, Any]]:
        """Parse <metadata><vmm:group name role member><vmm:spec>json</vmm:spec></vmm:group>"""
        el = ET.fromstring(xml).find(f"./metadata/{{{VMM_NS}}}group")
        if el is None:
            return None
        meta: Dict[str, Any] = {k: el.get(k) for k in ("name", "role", "member")}
        spec = el.findtext(f"{{{VMM_NS}}}spec")
        if spec:
            try:
                meta["spec"] = json.loads(spec)
            except ValueError:
                pass
        return meta

    @staticmethod
    def group_metadata_xml(group: str, role: str, member: Optional[str] = None,
                           spec: Optional[Dict[str, Any]] = None, qualified: bool = True) -> str:
        """The vmm:group element. qualified=False gives the bare element setMetadata() expects."""
        p = "vmm:" if qualified else ""
        ns = f" xmlns:vmm={quoteattr(VMM_NS)}" if qualified else ""
        member_attr = f" member={quoteattr(member)}" if member else ""
        spec_xml = f"<{p}spec>{escape(json.dumps(spec, sort_keys=True))}</{p}spec>" if spec is not None else ""
        return (f"<{p}group{ns} name={quoteattr(group)} role={quoteattr(role)}"
                f"{member_attr}>{spec_xml}</{p}group>")

    def list_group_objects(self) -> List[Dict[str, Any]]:
        """Domains and networks carrying group metadata: [{kind, name, uuid, group, role, member, spec?}]"""
        conn = self.connect()
        found = []
        for dom in conn.listAllDomains(0):
            # persistent config: setMetadata(CONFIG) on a running domain only changes that one
            try:
                xml = dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)
            except libvirt.libvirtError:
                continue
            meta = self._group_meta(xml)
            if meta:
                found.append({"kind": "domain", "name": dom.name(), "uuid": dom.UUIDString(),
                              "group": meta.pop("name"), **meta})
        for net in conn.listAllNetworks(0):
            try:
                meta = self._group_meta(net.XMLDesc(libvirt.VIR_NETWORK_XML_INACTIVE))
            except libvirt.libvirtError:
                continue
            if meta:
                found.append({"kind": "network", "name": net.name(), "uuid": net.UUIDString(),
                              "group": meta.pop("name"), **meta})
        return found

    def domain_group(self, name: str) -> Optional[Dict[str, Any]]:
        """Group metadata of a domain (None if it has none or doesn't exist)"""
        try:
            dom = self.connect().lookupByName(name)
            return self._group_meta(dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
        except libvirt.libvirtError:
            return None

    def set_domain_group_metadata(self, name: str, group: str, role: str, member: Optional[str] = None,
                                  spec: Optional[Dict[str, Any]] = None) -> None:
        """Replace the vmm:group element of a domain (persistent config, and live if running)"""
        dom = self.connect().lookupByName(name)
        flags = libvirt.VIR_DOMAIN_AFFECT_CONFIG
        if dom.isActive():
            flags |= libvirt.VIR_DOMAIN_AFFECT_LIVE
        xml = self.group_metadata_xml(group, role, member, spec, qualified=False)
        dom.setMetadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, xml, "vmm", VMM_NS, flags)

    def set_domain_metadata(self, name: str, xml: Optional[str], key: str, uri: str) -> None:
        """Set (xml, an element without namespace prefix) or remove (None) a domain's metadata element of `uri`
        (persistent config, and live if running)"""
        dom = self.connect().lookupByName(name)
        flags = libvirt.VIR_DOMAIN_AFFECT_CONFIG
        if dom.isActive():
            flags |= libvirt.VIR_DOMAIN_AFFECT_LIVE
        dom.setMetadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, xml, key if xml else None, uri, flags)

    def all_macs(self) -> List[str]:
        """MAC addresses of every domain interface on this host"""
        macs = []
        for dom in self.connect().listAllDomains(0):
            try:
                xml = dom.XMLDesc(0)
            except libvirt.libvirtError:
                continue
            for mac in ET.fromstring(xml).findall("./devices/interface/mac"):
                if mac.get("address"):
                    macs.append(mac.get("address").lower())
        return macs

    def network_subnets(self) -> List[Dict[str, str]]:
        """IPv4 subnets of libvirt networks: [{network, cidr}]"""
        import ipaddress
        result = []
        for net in self.connect().listAllNetworks(0):
            for ip in ET.fromstring(net.XMLDesc(0)).findall("ip"):
                if ip.get("family", "ipv4") != "ipv4" or not ip.get("address"):
                    continue
                prefix = ip.get("prefix") or (
                    str(ipaddress.ip_network(f"0.0.0.0/{ip.get('netmask')}").prefixlen) if ip.get("netmask") else "24")
                cidr = ipaddress.ip_network(f"{ip.get('address')}/{prefix}", strict=False)
                result.append({"network": net.name(), "cidr": str(cidr)})
        return result

    # QEMU guest agent (needs the org.qemu.guest_agent.0 channel, present in every VM we define)

    def agent_command(self, name: str, command: str, arguments: Optional[Dict[str, Any]] = None,
                      timeout: int = 10) -> Any:
        """Run a raw guest agent command, returns its "return" value (raises libvirtError)"""
        import libvirt_qemu  # part of the libvirt Python bindings
        dom = self.connect().lookupByName(name)
        payload: Dict[str, Any] = {"execute": command}
        if arguments is not None:
            payload["arguments"] = arguments
        out = libvirt_qemu.qemuAgentCommand(dom, json.dumps(payload), timeout, 0)
        return json.loads(out).get("return")

    def agent_ping(self, name: str) -> bool:
        try:
            self.agent_command(name, "guest-ping", timeout=3)
            return True
        except libvirt.libvirtError:
            return False

    def agent_exec(self, name: str, path: str, args: Optional[List[str]] = None, input_data: Optional[bytes] = None,
                   timeout: float = 60) -> Dict[str, Any]:
        """guest-exec + poll guest-exec-status: {exitcode, stdout, stderr} (raises TimeoutError)"""
        arguments: Dict[str, Any] = {"path": path, "arg": args or [], "capture-output": True}
        if input_data is not None:
            arguments["input-data"] = base64.b64encode(input_data).decode()
        pid = self.agent_command(name, "guest-exec", arguments)["pid"]
        deadline = time.monotonic() + timeout
        while True:
            status = self.agent_command(name, "guest-exec-status", {"pid": pid})
            if status.get("exited"):
                return {
                    "exitcode": status.get("exitcode", status.get("signal", -1)),
                    "stdout": base64.b64decode(status.get("out-data", "")).decode(errors="replace"),
                    "stderr": base64.b64decode(status.get("err-data", "")).decode(errors="replace"),
                }
            if time.monotonic() > deadline:
                raise TimeoutError(f"{path} did not finish within {timeout:.0f}s in {name}")
            time.sleep(0.5)

    def agent_write_file(self, name: str, path: str, data: bytes, chunk: int = 48 * 1024) -> None:
        """guest-file-open/write/close: replace a file inside the guest"""
        handle = self.agent_command(name, "guest-file-open", {"path": path, "mode": "w"})
        try:
            for i in range(0, max(len(data), 1), chunk):
                self.agent_command(name, "guest-file-write",
                                   {"handle": handle, "buf-b64": base64.b64encode(data[i:i + chunk]).decode()})
        finally:
            self.agent_command(name, "guest-file-close", {"handle": handle})

    # Host Info

    def get_host_info(self) -> Dict[str, Any]:
        conn = self.connect()
        model, memory, cpus, mhz, nodes, sockets, cores, threads = conn.getInfo()
        caps = ET.fromstring(conn.getCapabilities())
        return {
            "hostname": conn.getHostname(),
            "arch": caps.findtext("./host/cpu/arch") or model,
            "cpu_model": caps.findtext("./host/cpu/model"),
            "memory": memory,  # MiB
            "cpus": cpus,
            "mhz": mhz,
            "nodes": nodes,
            "sockets": sockets,
            "cores": cores,
            "threads": threads,
            "libvirt_version": conn.getLibVersion(),
            "hypervisor_version": conn.getVersion(),
            "emulator_available": caps.find("./guest") is not None,
        }

    def get_capabilities_xml(self) -> str:
        return self.connect().getCapabilities()


libvirt_client = LibvirtClient()
