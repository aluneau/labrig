# VM Manager

A web UI and REST API to manage KVM virtual machines through libvirt.

- **VMs**: create from a cloud image (configured with cloud-init), an install ISO, or an empty disk;
  start / shut down / reboot / pause / force off / delete; see IPs and disks. Insert / eject ISOs
  live (also from the console page), boot order and "boot from CD next start", add / grow / detach
  disks (hot-plugged while running), add / remove NICs (virtio, e1000e, igb…; hot-plug, link up/down,
  move to another network).
- **SR-IOV labs**: igb NICs (Intel 82576, emulated SR-IOV: up to 7 VFs inside the guest) + a virtual IOMMU
  for vfio/DPDK in the guest, on any host; on hosts with real SR-IOV NICs, set VF counts and hand VFs to VMs
  through "SR-IOV VF pool" networks. See [docs/sriov.md](docs/sriov.md) (incl. OpenShift operator settings).
- **In-browser console** (noVNC) with Ctrl+Alt+Del, fullscreen, power buttons; the guest keyboard
  layout is set by cloud-init (defaults to your browser language, e.g. AZERTY for `fr`).
- **Live status**: libvirt events are pushed to the browser (Server-Sent Events), so a VM shutting
  down, a download progressing or a network stopping updates on screen without refreshing.
- **Cloud images**: one-click download of Ubuntu, Debian, AlmaLinux, Rocky and CentOS Stream images
  (or any URL). A VM gets its own full copy, grown to the requested size, plus a generated NoCloud
  seed ISO with its hostname, user, password and SSH keys.
- **Storage**: pools, volumes, ISO upload or download from URL.
- **Networks**: create NAT / routed / isolated networks, start/stop, autostart; edit subnet, DHCP range,
  domain and forward mode; static DHCP reservations (applied live, "make static" from a lease); raw XML editor.
- **Kubernetes clusters**: 1 or 3 control planes + N workers from a Debian / AlmaLinux cloud image;
  kubeconfig download (works from the host), `kubectl get nodes/pods` in the UI, start/stop, add/remove workers.
  - **k3s** on a standalone NAT network (no router) with fixed addresses and DNS (`api.<cluster>.<domain>`
    = first control plane); ready in ~2 minutes.
  - **kubeadm** (vanilla Kubernetes from pkgs.k8s.io, containerd, Flannel) inside a **lab group**: an
    existing one, or one created for the cluster and deleted with it. The group router serves the node
    leases and DNS (`api` / `api-int.<cluster>.<domain>`) and load-balances the API with haproxy over every
    control plane; the host reaches it on the router's reserved uplink address. Ready in ~3 min (Debian 13).
  The cluster page has copy-paste kubectl commands (bash/zsh/fish): one sets `KUBECONFIG` for the current
  shell, the other merges the cluster into `~/.kube/config` as context `<cluster>`. For example:
  ```bash
  mkdir -p $HOME/.kube && curl -fsS --create-file-mode 600 http://127.0.0.1:8000/api/v1/clusters/<id>/kubeconfig \
    -o $HOME/.kube/<name>.yaml && export KUBECONFIG=$HOME/.kube/<name>.yaml && kubectl get nodes
  ```
- **Lab groups**: an isolated network + a router VM (CentOS Stream 9 cloud image with dnsmasq + nftables: DHCP,
  DNS zone, NAT to an uplink) + member VMs with fixed MACs, static leases and `<member>.<domain>` names,
  plus custom DNS records (wildcards too) and TCP load balancers (haproxy on the router, reachable from the
  host on the router's reserved uplink address). Members and records are added/removed live (the router config
  is re-rendered and pushed through the QEMU guest agent); start/stop/delete the whole lab; export its spec.
  Other VMs attached to the group network get dynamic leases from the router: **"Make static"** turns one
  into a reservation (optionally with `<hostname>.<domain>`), and leases of stopped VMs can be released.
  Members come from a quick "Add member" row or the full Create VM form ("Custom VM…" on the Members tab,
  or "Lab group" in Create VM): cloud image, ISO install or empty disk; ISO/empty members have no cloud-init
  and get their reserved IP + name from the router by DHCP.
  **Remote access**: connect a laptop to a lab with WireGuard (router wg0, relayed by the host; config file /
  QR code, `nmcli connection import`), reaching the group network, its DNS zone and a cluster API: see
  [docs/wireguard.md](docs/wireguard.md).
- **OpenTofu provider** (`opentofu_provider/`) with examples in `examples/opentofu/`.
- **Tasks**: progress of background downloads, with cancel.

libvirt is the source of truth: VMs, pools and networks created with `virsh` or virt-manager show up
too. The SQLite database only keeps metadata (descriptions, cloud images, task history).

## Screenshots

The React + PatternFly UI is served by the backend on the same port as the API. Everything below is
live data from a running host: libvirt state is pushed over Server-Sent Events, so counts, task
progress and power states update without a refresh (note the **Live** indicator and `libvirt: running`
badge in the header).

![Dashboard](docs/images/dashboard.png)

**Dashboard** — host overview at a glance: VM / network / storage counts, CPU model and thread count,
and live CPU, memory and VM-disk usage for the hypervisor (`qemu:///system`).

![Virtual machines](docs/images/vms.png)

**Virtual machines** — every domain with status, vCPUs, memory and detected OS (here a three-node
OpenShift control plane plus a router VM). Rows expand for disks, NICs and IPs; the screen icon opens
the in-browser noVNC console. Create from a cloud image, an install ISO, or an empty disk.

![Templates](docs/images/templates.png)

**Templates** — ready-made labs for reproducing customer cases: pick one, enter the case number, review
the rendered spec and create it. Built-ins cover OpenShift/ACM, air-gapped kubeadm with a mirror
registry, BGP + MetalLB (with BFD), FRR anycast, HTTP-proxy-only egress and IPv6 dual stack. Search and
tag filters narrow the gallery; see [docs/templates.md](docs/templates.md).

![Clusters](docs/images/clusters.png)

**Clusters** — Kubernetes and OpenShift clusters managed from one place: k3s, kubeadm, and OpenShift
(agent-based installer) as single-node or compact/HA topologies. Each row shows version, node roles,
the API endpoint and the backing network; the detail page has copy-paste `kubectl`/`oc` commands and a
kubeconfig download. See [docs/openshift.md](docs/openshift.md).

![Lab topology](docs/images/group-topology.png)

**Lab topology** — a lab group drawn as one diagram: your laptop over a WireGuard tunnel, the host
relaying it, the router (DHCP / DNS / NAT / NTP, load balancer, WireGuard, BGP), the L2 lab network with
the cluster nodes, and the MetalLB virtual IPs. Each control-plane node shows its BGP session (with BFD)
announcing the service IP, and dashed lines trace how traffic reaches a floating address. "Follow a
packet" animates a chosen flow and every box has a plain-words tooltip (with *What is BGP / L2 / NAT?*
explainers). The same view is a tab on a lab group and on an OpenShift cluster.

![BGP on the router](docs/images/bgp.png)

**BGP (FRR) on the router** — live routing state for the lab: a BGP session from each node (AS 64513 →
router AS 64512), BFD sessions with sub-second failure detection (3 × 200 ms), and the routes the router
learned — here a MetalLB service IP (`10.45.0.1/32`) reachable over **ECMP** across all three control
planes and installed in the kernel. MetalLB in BGP mode and BFD make failover ~0.6 s instead of the BGP
hold time. See [docs/bgp.md](docs/bgp.md).

![Remote access (WireGuard)](docs/images/remote-access.png)

**Remote access (WireGuard)** — connect a laptop straight into a lab over WireGuard, relayed by the host
so no inbound firewall holes are needed. The tab lists the routed subnets (lab network, tunnel, cluster
API, BGP ranges), connected devices with live handshake and traffic counters, and a per-device config /
QR download; a cluster's kubeconfig then works as-is from the connected device. See
[docs/wireguard.md](docs/wireguard.md).

![Networks](docs/images/networks.png)

**Networks** — NAT, routed and isolated libvirt networks with state, bridge, subnet, DHCP range and
autostart. Edit the subnet, DHCP range, domain and forward mode live, add static reservations, or drop
to a raw XML editor.

![Bare-metal hosts](docs/images/bare-metal-hosts.png)

**Bare-metal hosts** — real servers driven over their BMC (Redfish / Dell iDRAC): inventory, power
state and provisioning status, used to install OpenShift on physical hardware via virtual media.

![AI assistants (MCP)](docs/images/mcp.png)

**AI assistants (MCP)** — the app is also an MCP server on the same port, so Claude Code, Claude
Desktop, Cursor or VS Code can drive it (VMs, disks, NICs, lab groups, clusters, commands inside the
guests) with your role and token. Copy-paste setup per client; see [docs/mcp.md](docs/mcp.md). *(The
token in this screenshot is redacted.)*

## Architecture

- **Backend**: FastAPI + SQLAlchemy + libvirt-python (`backend/`)
- **Frontend**: React + PatternFly 5 (`frontend/`), served by the backend once built
- **Hypervisor**: QEMU/KVM via `qemu:///system`

The backend runs directly on the host. Running it in a container is what broke libvirt access
before: it needs the libvirt socket, polkit authorization, and paths that QEMU (running as
`libvirt-qemu`) can read.

## Install

Supported hosts: **Arch** (and derivatives: CachyOS, Manjaro…), **Fedora**, **RHEL / AlmaLinux / Rocky /
CentOS Stream** 9 and 10, **Debian / Ubuntu**. Tested end to end on CachyOS, AlmaLinux 9 and 10 (SELinux
enforcing, firewalld) and Debian 13 (ufw).

```bash
# from GitHub releases, updatable in one command (recommended for hosts that only run it, docs/updates.md)
curl -fLO https://raw.githubusercontent.com/aluneau/labrig/main/scripts/vm-manager-update
sudo python3 vm-manager-update install -- --listen 0.0.0.0     # later: sudo vm-manager-update update

# from a git checkout (development): Node.js 20+ is used once to build the UI; update = git pull + setup.sh
scripts/setup.sh                 # then open http://127.0.0.1:8000
```

`scripts/setup.sh` is idempotent (re-run it after an update). Run it as the user who will use VM Manager;
it uses sudo for the system parts:

1. installs libvirt, QEMU/KVM, OVMF, dnsmasq (+ `dhcp_release`), polkit/pkexec and the distro's libvirt Python bindings
2. starts libvirt (modular daemons on Fedora/RHEL, `libvirtd` elsewhere)
3. adds you to the `libvirt` group (the polkit rule that lets you manage VMs without a password)
4. installs the privileged helper `/usr/libexec/vm-manager/helper` (root-owned, fixed whitelist, run through
   `pkexec`, used to release DHCP leases) and `/etc/polkit-1/rules.d/50-vm-manager.rules`: the `libvirt`
   group may run that helper and start/stop the libvirt daemons and sockets (Start/Stop in the UI)
5. starts the `default` NAT network with autostart, and moves it to a free `192.168.X.0/24`
   when `192.168.122.0/24` is already in use (LAN, VPN, nested lab…)
6. firewall: with **ufw**, allows DHCP/DNS and forwarding on libvirt bridges (`virbr+`), otherwise VMs
   boot without an IP; with **firewalld**, libvirt's own `libvirt` zone already covers it. With either,
   opens udp 51820-51869 for lab remote access (WireGuard; `--wg-ports A-B|none`)
7. login: installs the PAM service `/etc/pam.d/vm-manager` and creates the group `vm-manager`
8. creates `backend/venv`, builds the UI if needed
9. installs the `vm-manager` systemd service (runs as you, listens on 127.0.0.1:8000)

**Log in with your Linux account** (the one that ran `setup.sh`) and its password. Other people: add them
to the `vm-manager` group (`sudo usermod -aG vm-manager alice`); members of `wheel` / `sudo` are admins too.
Read-only accounts, API tokens for scripts and OpenTofu (user menu > API tokens, or headless:
`cd backend && venv/bin/python -m app.cli token create --user $USER --name opentofu`): see
[docs/auth.md](docs/auth.md).

| Option | |
|---|---|
| `--no-boot` | start libvirt and the service now but **don't enable them at boot** (gaming PC): `sudo systemctl start vm-manager` when needed |
| `--wg-ports A-B` | UDP ports opened in ufw/firewalld for lab WireGuard (default `51820-51869`, = `WG_HOST_PORTS`); `none` to skip |
| `--no-service` | no systemd service, start with `./run.sh` |
| `--listen 0.0.0.0 --port 8000` | reachable from the network (open the port yourself; plain http: use a TLS reverse proxy on untrusted networks) |
| `--no-auth` / `--auth` | turn the login off (`AUTH_ENABLED=false` in `backend/.env`: single-user host on 127.0.0.1 only) / back on |

Service: `journalctl -u vm-manager -f`, `sudo systemctl stop vm-manager`.

**libvirt on demand**: the app connects to libvirt only when a request needs it and closes the connection
after `LIBVIRT_IDLE_TIMEOUT` minutes once no browser tab is open, so socket-activated daemons can exit
(`--timeout 120`; a monolithic `libvirtd` stays up while it has active networks). The header shows
`libvirt: running/stopped`; **Start** / **Stop** (Host page) drive systemd without sudo. Stop refuses while
VMs run unless you pick "shut down all VMs first" or "stop anyway" (QEMU keeps running, unmanaged).
Remove the helper: `sudo rm -r /usr/libexec/vm-manager /usr/share/polkit-1/actions/org.vmmanager.helper.policy /etc/polkit-1/rules.d/50-vm-manager.rules`.

Release tarball: `scripts/package.sh` → `dist/vm-manager-<version>.tar.gz`.

## Run without the service

```bash
./run.sh                 # http://127.0.0.1:8000  (UI + API, docs at /docs)
./run.sh --dev           # backend with auto-reload on :8000
cd frontend && npm start # UI with hot reload on :3000, proxies /api to :8000
```

## Configuration

Environment variables or `backend/.env`:

| Variable | Default | |
|---|---|---|
| `LIBVIRT_URI` | `qemu:///system` | Start/Stop only for `qemu:///system` |
| `LIBVIRT_IDLE_TIMEOUT` | `5` | Minutes before an unused connection is closed when no browser is attached (`0` = never) |
| `LIBVIRT_DAEMON_MODE` | `auto` | `monolithic` (libvirtd) or `modular` (virtqemud…); auto-detected from systemd |
| `HELPER_PATH` | `/usr/libexec/vm-manager/helper` | Privileged helper (installed by setup.sh) |
| `DEFAULT_POOL_NAME` / `DEFAULT_POOL_PATH` | `default` / `/var/lib/libvirt/images` | Pool for new disks, ISOs and cloud images; created if missing |
| `DEFAULT_NETWORK` | `default` | Network for new VMs |
| `VNC_LISTEN` | `none` | `none`: consoles have no port, only the app (and libvirt clients such as virt-manager) opens them. An address = a port without password: `127.0.0.1` for every local account, `0.0.0.0` for the LAN; routers then have no console autologin |
| `DATABASE_URL` | `sqlite:///backend/data/vmanager.db` | |
| `CLUSTER_SUBNET_POOL` | `10.43.0.0/16` | New cluster networks get the first free /24 of it |
| `AUTH_ENABLED` | `true` | Login with Linux accounts (PAM); `false` = no login. `AUTH_ADMIN_GROUPS`, `AUTH_VIEWER_GROUPS`… in [docs/auth.md](docs/auth.md) |

VM consoles have no TCP port; the web console reaches them through the backend's WebSocket bridge,
so nothing else needs to be exposed.

## OpenTofu

```bash
make -C opentofu_provider install
export VMMANAGER_TOKEN=vmm_…                               # API token (user menu > API tokens), unless AUTH_ENABLED=false
cd examples/opentofu/basic && tofu init && tofu apply     # one Debian VM "my-vm"
cd examples/opentofu/lab                                   # network + DHCP reservations + 2 VMs
cd examples/opentofu/k3s                                   # k3s cluster, kubeconfig as an output
cd examples/opentofu/kubeadm                               # kubeadm cluster in a lab group (auto-created or existing)
cd examples/opentofu/devices                               # extra disk, ISO in the CD-ROM, boot order
cd examples/opentofu/sriov                                 # virtio + igb NIC (vmmanager_nic), vIOMMU
cd examples/opentofu/group                                 # lab group: router + 2 members + DNS records
```

See `opentofu_provider/README.md` for all resources and arguments.

## Tests

`e2e/` drives the real UI in headless Chrome against real libvirt (creates and deletes `e2e-*` VMs):
`cd e2e && npm install && VMM_TOKEN=… node smoke.js` (then `lifecycle.js`, `full.js`, `netedit.js`, `iso.js`, `kbd.js`,
`clusters.js`, `kubeadm.js`; the last ones need ~6 GB of RAM and use the host's `kubectl` if `KUBECTL` points at one).
`devices.js`, `nics.js`, `groups.js`, `group-members.js`, `group-dhcp.js`).
`libvirtctl.js` **stops libvirt**: run it only against a nested test install (see its header).

## API overview

| | |
|---|---|
| `GET /api/v1/auth/status`, `POST …/auth/login` `{username, password}`, `POST …/auth/logout`, `/api/v1/auth/tokens` | Session login (cookie) and API tokens; scripts send `Authorization: Bearer <token>` |
| `GET/POST /api/v1/vms`, `GET/PATCH/DELETE /api/v1/vms/{id}` | VMs (`?delete_disks=true` on delete) |
| `POST /api/v1/vms/{id}/{start,stop,force_stop,reboot,suspend,resume}` | Power actions |
| `PUT /api/v1/vms/{id}/cdrom` `{iso_path\|null}` | Insert / eject an ISO (live) |
| `PUT /api/v1/vms/{id}/boot` `{order?, once?}` | Boot order; `once: true` = boot the CD on the next start only |
| `POST /api/v1/vms/{id}/disks`, `PUT/DELETE …/disks/{target}` | Add (hot-plug), grow, detach disks (`?delete_volume=true`) |
| `POST /api/v1/vms/{id}/nics` `{network, model?, mac?, link_state?}`, `PUT/DELETE …/nics/{mac}` | Add (hot-plug), change link state / network (live), remove NICs |
| `PUT /api/v1/vms/{id}/iommu` `{enabled}` | Virtual IOMMU (applies at the next cold start) |
| `GET /api/v1/hosts/sriov`, `PUT /api/v1/hosts/sriov/{pf}` `{num_vfs}` | Host IOMMU state, SR-IOV PFs / VFs; set the VF count (helper) |
| `GET /api/v1/storage/cloud-images`, `POST` (download), `GET …/distributions` | Cloud images |
| `GET /api/v1/storage/isos`, `POST …/isos/upload`, `POST …/isos/download` | ISOs |
| `/api/v1/storage/pools`, `/api/v1/storage/volumes` | Pools and volumes |
| `/api/v1/networks`, `…/{id}/start`, `…/{id}/stop`, `…/{id}/autostart`, `…/{id}/leases` | Networks |
| `GET /api/v1/tasks`, `POST /api/v1/tasks/{id}/cancel` | Background tasks |
| `GET /api/v1/events` | Live events (Server-Sent Events) |
| `WS /api/v1/vms/{id}/vnc` | VNC console (WebSocket) |
| `GET /api/v1/networks/{id}/config`, `PUT /api/v1/networks/{id}`, `PUT …/xml`, `POST/PUT/DELETE …/hosts` | Network editing, DHCP reservations |
| `GET /api/v1/hosts/info`, `GET /api/v1/hosts/resources` | Host info and setup issues |
| `GET /api/v1/hosts/libvirt`, `POST …/libvirt/start`, `POST …/libvirt/stop {mode: refuse\|shutdown\|force}` | libvirt daemon state / start / stop; other endpoints answer `503 {"detail": "libvirt is stopped"}` while it is down |
| `DELETE /api/v1/networks/{id}/leases/{mac}`, `DELETE …/hosts/{mac}?release_lease=true` | Release a DHCP lease (dnsmasq `dhcp_release` via the helper) |
| `GET/POST /api/v1/clusters`, `GET/DELETE …/{id}`, `POST …/{id}/{start,stop}` | Kubernetes clusters (create/start/stop are tasks) |
| `GET …/clusters/{id}/kubeconfig`, `GET …/{id}/kubectl/{nodes,pods}`, `POST …/{id}/workers`, `DELETE …/{id}/nodes/{name}` | Kubeconfig, kubectl views, scaling |
| `GET/POST /api/v1/groups`, `GET/PUT/DELETE /api/v1/groups/{id}` (spec; `?delete_disks=`) | Lab groups (create runs as a task) |
| `POST …/groups/{id}/{start,stop}`, `POST/DELETE …/members`, `POST/DELETE …/dns-records` | Group power (router first on start, last on stop), live members / records |
| `GET …/groups/{id}/router/config`, `POST …/router/apply`, `GET …/export` | Rendered router config, re-push, spec YAML |
| `GET/POST …/groups/{id}/dhcp-hosts`, `PUT/DELETE …/dhcp-hosts/{mac}` (`?release_lease=`) | Static reservations of non-member machines (live on the router) |
| `GET …/groups/{id}/leases`, `DELETE …/leases/{mac}` (`?force=`) | Router leases (member / reservation / dynamic), release one |

Full interactive docs: `/docs`.

## Roadmap

See [future-features.md](future-features.md): lab groups v2 (BGP, WireGuard, VLANs, snapshots, templates, VyOS router),
then **Kubernetes / OpenShift** clusters on top of groups.

## Containers

`docker-compose.yml` is kept for reference but is not the supported way to run the backend (see
Architecture). Use `scripts/setup.sh`.

## Acknowledgements

Thanks to Karim Boumedhel, whose [kcli](https://github.com/karmab/kcli) is the reference for OpenShift and Kubernetes
labs on libvirt. It served as inspiration for cluster topologies and operator add-on recipes; VM Manager takes a
different approach (agent-based installer, a router VM per lab group).
