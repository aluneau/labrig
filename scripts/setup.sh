#!/usr/bin/env bash
# VM Manager first-run setup. Safe to re-run: every step checks before changing anything.
#
#   scripts/setup.sh                 # install deps, configure libvirt + firewall, install the service
#   scripts/setup.sh --listen 0.0.0.0 --port 8000
#   scripts/setup.sh --no-service    # everything except the systemd service (use ./run.sh)
#   scripts/setup.sh --no-boot       # start libvirt and the service now, but don't enable them at boot
#                                    # (e.g. a gaming PC: sudo systemctl start vm-manager when needed)
#   scripts/setup.sh --wg-ports 51820-51869   # UDP ports opened for lab WireGuard (WG_HOST_PORTS), none = skip
#   scripts/setup.sh --bmc-ports 8180-8199    # TCP ports opened on libvirt bridges for emulated BMCs (BMC_HOST_PORTS)
#   scripts/setup.sh --git-ports 3000-3009    # TCP ports opened on the LAN for the in-lab git server (GIT_HOST_PORTS)
#   scripts/setup.sh --no-auth       # no login (AUTH_ENABLED=false in backend/.env): trusted single-user host only
#   scripts/setup.sh --auth          # turn the login back on (the default for new installs)
# Release installs (/opt/vm-manager, docs/updates.md) run it through `vm-manager-update install|update`, which
# adds --release [--user U] [--no-restart] [--import-data DIR] [--channel C] [--repo OWNER/NAME].
#
# Supported: Arch (and derivatives like CachyOS/Manjaro), Fedora, RHEL / AlmaLinux / Rocky / CentOS Stream,
# Debian / Ubuntu. Run it as the user who will use VM Manager; it calls sudo when needed.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LISTEN="127.0.0.1"
PORT="8000"
INSTALL_SERVICE=1
AT_BOOT=1
SERVICE_NAME="vm-manager"
WG_PORTS="51820-51869"
BMC_PORTS="8180-8199"
GIT_PORTS="3000-3009"
AUTH=""  # "" = keep the current setting (on by default), on, off
RELEASE=0          # code in /opt/vm-manager/releases/<ver>, data /var/lib/vm-manager, config /etc/vm-manager
RESTART=1
USER_OPT=""
IMPORT_DATA=""
CHANNEL="stable"
REPO="aluneau/labrig"

usage() { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
while [ $# -gt 0 ]; do
  case "$1" in
    --listen) LISTEN="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --no-service) INSTALL_SERVICE=0; shift ;;
    --no-boot) AT_BOOT=0; shift ;;
    --wg-ports) WG_PORTS="$2"; shift 2 ;;
    --bmc-ports) BMC_PORTS="$2"; shift 2 ;;
    --git-ports) GIT_PORTS="$2"; shift 2 ;;
    --no-auth) AUTH=off; shift ;;
    --auth) AUTH=on; shift ;;
    --release) RELEASE=1; shift ;;
    --no-restart) RESTART=0; shift ;;
    --user) USER_OPT="$2"; shift 2 ;;
    --import-data) IMPORT_DATA="$2"; shift 2 ;;
    --channel) CHANNEL="$2"; shift 2 ;;
    --repo) REPO="$2"; shift 2 ;;
    -h|--help) usage 0 ;;
    *) echo "Unknown option: $1" >&2; usage 1 ;;
  esac
done

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
step() { printf '\n\033[1;34m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
ok()   { printf '    \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '    \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mError:\033[0m %s\n' "$*" >&2; exit 1; }

if [ "$(id -u)" -eq 0 ]; then
  SUDO=""
  TARGET_USER="${SUDO_USER:-root}"
else
  command -v sudo >/dev/null || die "sudo is required (or run as root)"
  SUDO="sudo"
  TARGET_USER="$(id -un)"
fi
[ -n "$USER_OPT" ] && TARGET_USER="$USER_OPT"
id "$TARGET_USER" >/dev/null 2>&1 || die "user $TARGET_USER does not exist"
TARGET_GROUP="$(id -gn "$TARGET_USER")"
BASE=/opt/vm-manager
if [ "$RELEASE" = 1 ]; then
  case "$APP_DIR" in "$BASE"/releases/*) ;; *) die "--release: run from $BASE/releases/<version> (vm-manager-update does it)" ;; esac
  [ "$TARGET_USER" != root ] || die "--release: the service must not run as root (--user NAME)"
  RUN_DIR="$BASE/current"            # the systemd unit follows the symlink: an update = switch + restart
  ENV_FILE=/etc/vm-manager/vm-manager.env
  DATA=/var/lib/vm-manager
else
  RUN_DIR="$APP_DIR"
  ENV_FILE="$APP_DIR/backend/.env"
fi
# enable_now <unit>: start a unit, and enable it at boot unless --no-boot
enable_now() { if [ "$AT_BOOT" = 1 ]; then $SUDO systemctl enable --now "$1"; else $SUDO systemctl start "$1"; fi; }
as_user() {  # run as the app's user (from root: runuser; vm-manager-update runs setup.sh as root)
  if [ "$(id -un)" = "$TARGET_USER" ]; then "$@"
  elif [ "$(id -u)" -eq 0 ]; then runuser -u "$TARGET_USER" -- "$@"
  else $SUDO -u "$TARGET_USER" "$@"; fi
}
virsh_root() { $SUDO virsh -q -c qemu:///system "$@"; }

# ---------------------------------------------------------------------------
step "Detecting the distribution"
[ -r /etc/os-release ] || die "/etc/os-release not found"
# shellcheck disable=SC1091
. /etc/os-release
ids=" ${ID:-} ${ID_LIKE:-} "
case "$ids" in
  *" arch "*)                                   FAMILY=arch ;;
  *" fedora "*|*" rhel "*|*" centos "*)         FAMILY=rhel ;;
  *" debian "*|*" ubuntu "*)                    FAMILY=debian ;;
  *) die "Unsupported distribution '${PRETTY_NAME:-$ID}'. Install libvirt, QEMU and the libvirt Python bindings by hand, then re-run with the packages step removed." ;;
esac
ok "${PRETTY_NAME:-$ID} (family: $FAMILY), user: $TARGET_USER"

[ -e /dev/kvm ] && ok "/dev/kvm present" || warn "/dev/kvm missing: enable virtualization (VT-x/AMD-V) in the firmware, VMs will be very slow or fail"

# ---------------------------------------------------------------------------
step "Installing packages"
case "$FAMILY" in
  arch)
    pkgs=(libvirt dnsmasq edk2-ovmf libvirt-python python polkit)  # dnsmasq ships dhcp_release
    command -v qemu-system-x86_64 >/dev/null || pkgs+=(qemu-base)
    $SUDO pacman -S --needed --noconfirm "${pkgs[@]}"
    ;;
  rhel)
    # lorax/mkksiso builds the tokenised Anaconda virtual-media ISO for unattended physical Linux installs.
    # nmstate: openshift-install validates a bare-metal node's static networkConfig with nmstatectl (docs/bmh.md)
    $SUDO dnf install -y libvirt-daemon-kvm libvirt-daemon-config-network libvirt-client python3 python3-libvirt \
      dnsmasq-utils polkit nmstate lorax
    ;;
  debian)
    $SUDO apt-get update -qq
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
      libvirt-daemon-system libvirt-clients qemu-system-x86 qemu-utils ovmf dnsmasq-base python3 python3-venv python3-libvirt \
      dnsmasq-utils polkitd pkexec
    # nmstate (nmstatectl, bare-metal OpenShift static networkConfig) isn't packaged on Debian 13: optional
    if apt-cache show nmstate >/dev/null 2>&1; then
      $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nmstate
    else
      warn "nmstate isn't packaged here: bare-metal OpenShift nodes with a static networkConfig can't be validated (docs/bmh.md)"
    fi
    ;;
esac
ok "packages installed"

PYTHON=/usr/bin/python3
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "Python 3.9+ is required ($("$PYTHON" --version))"
"$PYTHON" -c 'import libvirt' 2>/dev/null || die "the libvirt Python bindings are not importable by $PYTHON"
ok "$("$PYTHON" --version) with libvirt bindings"

# ---------------------------------------------------------------------------
step "Starting libvirt"
if [ "$FAMILY" = rhel ]; then
  # Fedora/RHEL use per-driver ("modular") daemons
  for drv in qemu network nodedev nwfilter secret storage interface; do
    for sock in "virt${drv}d.socket" "virt${drv}d-ro.socket" "virt${drv}d-admin.socket"; do
      systemctl list-unit-files "$sock" >/dev/null 2>&1 && enable_now "$sock" >/dev/null 2>&1 || true
    done
  done
else
  enable_now libvirtd.service >/dev/null 2>&1
fi
for _ in $(seq 20); do virsh_root version >/dev/null 2>&1 && break; sleep 0.5; done
virsh_root version >/dev/null || die "cannot connect to qemu:///system"
virsh_root domcapabilities --virttype kvm >/dev/null 2>&1 && ok "libvirt is running with KVM" \
  || warn "libvirt runs but reports no KVM emulator; check QEMU installation and /dev/kvm"

# ---------------------------------------------------------------------------
# Installer ISOs of physical servers: built by the root helper, which only accepts this folder (any install mode)
[ -d /var/lib/vm-manager ] || $SUDO install -d -m 0755 /var/lib/vm-manager
$SUDO install -d -m 0700 -o "$TARGET_USER" -g "$TARGET_GROUP" /var/lib/vm-manager/bmh-installs

step "Allowing $TARGET_USER to manage VMs (libvirt group)"
getent group libvirt >/dev/null || die "group 'libvirt' does not exist (libvirt packaging issue)"
if [ "$TARGET_USER" = root ] || id -nG "$TARGET_USER" | tr ' ' '\n' | grep -qx libvirt; then
  ok "$TARGET_USER already in group libvirt"
else
  $SUDO usermod -aG libvirt "$TARGET_USER"
  ok "added $TARGET_USER to group libvirt (log out and back in for virsh in your own shells; the service gets it now)"
fi

# ---------------------------------------------------------------------------
step "Privileged helper and polkit rules"
# - /usr/libexec/vm-manager/helper: root-owned, fixed command whitelist (dhcp-release), run via pkexec
# - polkit: group libvirt may run it, and start/stop the libvirt daemons + sockets (Start/Stop in the UI)
HELPER_DIR=/usr/libexec/vm-manager
$SUDO install -d -o root -g root -m 0755 "$HELPER_DIR"
$SUDO install -o root -g root -m 0755 "$APP_DIR/scripts/vm-manager-helper" "$HELPER_DIR/helper"
$SUDO install -D -o root -g root -m 0644 "$APP_DIR/scripts/polkit/org.vmmanager.helper.policy" \
  /usr/share/polkit-1/actions/org.vmmanager.helper.policy
$SUDO install -d -m 0755 /etc/polkit-1/rules.d 2>/dev/null || true
$SUDO install -o root -g root -m 0644 "$APP_DIR/scripts/polkit/50-vm-manager.rules" /etc/polkit-1/rules.d/50-vm-manager.rules
# SELinux: label the copies like their directories (bin_t, etc_t, usr_t)
if command -v restorecon >/dev/null 2>&1; then
  $SUDO restorecon -RF "$HELPER_DIR" /usr/share/polkit-1/actions/org.vmmanager.helper.policy /etc/polkit-1/rules.d/50-vm-manager.rules
fi
$SUDO sh -c 'command -v pkexec' >/dev/null 2>&1 || warn "pkexec not found: DHCP lease release will not work (install polkit / pkexec)"
$SUDO sh -c 'command -v dhcp_release' >/dev/null 2>&1 || warn "dhcp_release not found: DHCP lease release will not work"
# polkitd picks up rule changes by itself; restart it only if it isn't running
systemctl is-active --quiet polkit 2>/dev/null || $SUDO systemctl start polkit 2>/dev/null || true
# Updater from GitHub releases (docs/updates.md): `sudo vm-manager-update update`, or the Host page's
# "Update now" through the helper (self-update), which only runs this root-owned copy
# (/usr/sbin link: in sudo's secure_path on every distro, /usr/local/sbin isn't on EL)
$SUDO install -o root -g root -m 0755 "$APP_DIR/scripts/vm-manager-update" "$HELPER_DIR/vm-manager-update"
$SUDO ln -sfn "$HELPER_DIR/vm-manager-update" /usr/sbin/vm-manager-update
$SUDO rm -f /usr/local/sbin/vm-manager-update
if command -v restorecon >/dev/null 2>&1; then $SUDO restorecon "$HELPER_DIR/vm-manager-update"; fi
ok "helper in $HELPER_DIR, polkit rule /etc/polkit-1/rules.d/50-vm-manager.rules, /usr/sbin/vm-manager-update"

# ---------------------------------------------------------------------------
step "Login (Linux accounts through PAM)"
# /etc/pam.d/vm-manager: the distro's normal password stack (pam_unix, SSSD…) + account checks.
# Group vm-manager: its members (and wheel / sudo, AUTH_ADMIN_GROUPS) may log in as admins.
PAM_FILE=/etc/pam.d/vm-manager
if [ -f "$PAM_FILE" ] && ! grep -q "Installed by VM Manager" "$PAM_FILE"; then
  ok "$PAM_FILE exists and is not ours: kept"
else
  if [ -f /etc/pam.d/system-auth ]; then      # EL, Fedora, Arch
    pam_stack=$'auth     include system-auth\naccount  include system-auth'
  elif [ -f /etc/pam.d/common-auth ]; then    # Debian, Ubuntu
    pam_stack=$'@include common-auth\n@include common-account'
  else
    pam_stack=$'auth     required pam_unix.so\naccount  required pam_unix.so'
  fi
  printf '#%%PAM-1.0\n# Installed by VM Manager (scripts/setup.sh): password check of the web UI login (docs/auth.md)\n%s\n' \
    "$pam_stack" | $SUDO tee "$PAM_FILE.new" >/dev/null
  $SUDO chmod 0644 "$PAM_FILE.new" && $SUDO mv -f "$PAM_FILE.new" "$PAM_FILE"
  if command -v restorecon >/dev/null 2>&1; then $SUDO restorecon "$PAM_FILE"; fi
  ok "PAM service $PAM_FILE"
fi
getent group vm-manager >/dev/null || { $SUDO groupadd --system vm-manager && ok "created group vm-manager"; }
# set_env KEY VALUE: replace or append in the config (backend/.env of a checkout, /etc/vm-manager/vm-manager.env
# of a release install: kept by updates, not in git). Release: root-owned, readable by the service's group.
if [ "$RELEASE" = 1 ]; then
  env_run() { $SUDO "$@"; }
  $SUDO install -d -m 0755 /etc/vm-manager
  [ -f "$ENV_FILE" ] || { $SUDO install -m 0640 -g "$TARGET_GROUP" /dev/null "$ENV_FILE"; ok "created $ENV_FILE"; }
else
  env_run() { as_user "$@"; }
fi
set_env() {
  if [ -f "$ENV_FILE" ] && grep -q "^$1=" "$ENV_FILE"; then env_run sed -i "s|^$1=.*|$1=$2|" "$ENV_FILE"
  else printf '%s=%s\n' "$1" "$2" | env_run tee -a "$ENV_FILE" >/dev/null; fi
}
if [ "$RELEASE" = 1 ]; then
  # Data outside the code (kept across updates): DB, OpenShift files, registry credentials…
  $SUDO install -d -m 0750 -o "$TARGET_USER" -g "$TARGET_GROUP" "$DATA"
  if [ -n "$IMPORT_DATA" ]; then
    [ -d "$IMPORT_DATA/backend" ] || die "--import-data $IMPORT_DATA: not a VM Manager checkout (no backend/)"
    if [ -e "$DATA/vmanager.db" ]; then
      warn "$DATA already has a database: --import-data skipped"
    else
      [ -d "$IMPORT_DATA/backend/data" ] && $SUDO cp -a "$IMPORT_DATA/backend/data/." "$DATA/"
      $SUDO chown -R "$TARGET_USER:$TARGET_GROUP" "$DATA"
      if [ -f "$IMPORT_DATA/backend/.env" ]; then
        grep -vE '^(DATABASE_URL|DATA_DIR|FRONTEND_DIR)=' "$IMPORT_DATA/backend/.env" | $SUDO tee -a "$ENV_FILE" >/dev/null
      fi
      ok "imported $IMPORT_DATA/backend/data and .env into $DATA, $ENV_FILE"
    fi
  fi
  # the Host page checks the channel / repo this install follows (vm-manager-update passes them on every run)
  set_env UPDATE_CHANNEL "$CHANNEL"
  set_env UPDATE_REPO "$REPO"
  $SUDO grep -q '^DATA_DIR=' "$ENV_FILE" 2>/dev/null || set_env DATA_DIR "$DATA"
  $SUDO grep -q '^DATABASE_URL=' "$ENV_FILE" 2>/dev/null || set_env DATABASE_URL "sqlite:///$DATA/vmanager.db"
  $SUDO chown root:"$TARGET_GROUP" "$ENV_FILE" && $SUDO chmod 0640 "$ENV_FILE"
fi
case "$AUTH" in
  on)  set_env AUTH_ENABLED true ;;
  off) set_env AUTH_ENABLED false ;;
esac
if [ -f "$ENV_FILE" ] && grep -qiE '^AUTH_ENABLED=(false|0|no|off)' "$ENV_FILE"; then
  AUTH_STATE=off
  warn "login DISABLED (AUTH_ENABLED=false in $ENV_FILE): anyone reaching port $PORT manages this host's VMs"
  [ "$LISTEN" = 127.0.0.1 ] || warn "and the app listens on $LISTEN: use --auth unless this network is trusted"
else
  AUTH_STATE=on
  ok "login with Linux accounts: $TARGET_USER, and members of groups vm-manager, wheel, sudo"
fi

# ---------------------------------------------------------------------------
step "Default network"
if ! virsh_root net-info default >/dev/null 2>&1; then
  template=/usr/share/libvirt/networks/default.xml
  [ -r "$template" ] || die "network 'default' does not exist and $template is missing"
  virsh_root net-define "$template" >/dev/null
  ok "defined network 'default'"
fi
if ! virsh_root net-list --name | grep -qx default; then
  if ! err="$(virsh_root net-start default 2>&1)"; then
    case "$err" in
      *"already in use"*)
        # The default 192.168.122.0/24 collides with an existing network (LAN, VPN, or we run nested):
        # move it to the first free 192.168.X.0/24.
        used="$(ip -4 -o addr show; ip -4 route show)"
        free=""
        for x in $(seq 100 254); do
          echo "$used" | grep -q "192\.168\.$x\." || { free=$x; break; }
        done
        [ -n "$free" ] || die "network 'default': no free 192.168.X.0/24 subnet found"
        old_xml="$(virsh_root net-dumpxml --inactive default)"
        old_net="$(echo "$old_xml" | grep -o "address='192\.168\.[0-9]*\." | head -1 | cut -d"'" -f2)"
        [ -n "$old_net" ] || die "network 'default' is in conflict and is not a 192.168.x.0/24 network: fix it by hand ($err)"
        tmp="$(mktemp)"
        echo "$old_xml" | sed "s/${old_net//./\\.}/192.168.$free./g" > "$tmp"
        virsh_root net-define "$tmp" >/dev/null
        rm -f "$tmp"
        virsh_root net-start default >/dev/null
        warn "192.168.122.0/24 is already used on this host: network 'default' moved to 192.168.$free.0/24"
        ;;
      *) die "cannot start network 'default': $err" ;;
    esac
  fi
fi
virsh_root net-autostart default >/dev/null
ok "network 'default' active, autostart on ($(virsh_root net-dumpxml default | grep -o "address='[0-9.]*'" | head -1 | cut -d"'" -f2)/24)"

# ---------------------------------------------------------------------------
step "Firewall"
# (ufw / firewall-cmd live in /usr/sbin on some distros: not in a normal user's PATH)
if $SUDO sh -c 'command -v ufw' >/dev/null 2>&1 && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
  # ufw's default policies drop DHCP/DNS from VMs and forwarded (NATed) traffic on libvirt bridges
  # (ufw skips rules that already exist)
  $SUDO ufw allow in on 'virbr+' to any port 67 proto udp comment 'libvirt DHCP' >/dev/null
  $SUDO ufw allow in on 'virbr+' to any port 53 comment 'libvirt DNS' >/dev/null
  $SUDO ufw route allow in on 'virbr+' comment 'libvirt NAT out' >/dev/null
  $SUDO ufw route allow out on 'virbr+' comment 'libvirt NAT in' >/dev/null
  ok "ufw: DHCP, DNS and forwarding allowed on libvirt bridges (virbr+)"
  if [ "$WG_PORTS" != none ]; then
    # lab groups' WireGuard (remote access): the app relays these UDP ports to the group routers
    $SUDO ufw allow "${WG_PORTS/-/:}/udp" comment 'vm-manager WireGuard (lab remote access)' >/dev/null
    ok "ufw: udp $WG_PORTS allowed (lab WireGuard)"
  fi
  if [ "$BMC_PORTS" != none ]; then
    # emulated BMCs (Redfish, sushy-tools): lab machines (an ACM hub's metal3) reach them on the bridge address
    $SUDO ufw allow in on 'virbr+' to any port "${BMC_PORTS/-/:}" proto tcp comment 'vm-manager BMC (Redfish emulator)' >/dev/null
    ok "ufw: tcp $BMC_PORTS allowed on libvirt bridges (emulated BMCs)"
  fi
  if [ "$GIT_PORTS" != none ]; then
    # in-lab git server (Gitea): the hub's Argo CD clones the spoke manifests from it over the LAN
    $SUDO ufw allow "${GIT_PORTS/-/:}/tcp" comment 'vm-manager git server (GitOps)' >/dev/null
    ok "ufw: tcp $GIT_PORTS allowed (in-lab git server)"
  fi
  # Host DNS resolver (bare-metal OpenShift api / *.apps), reached by nodes / clients / BMCs over the LAN
  $SUDO ufw allow 53 comment 'vm-manager DNS (bare-metal clusters)' >/dev/null
  ok "ufw: port 53 allowed (vm-manager DNS)"
elif systemctl is-active --quiet firewalld 2>/dev/null; then
  if $SUDO firewall-cmd --get-zones | tr ' ' '\n' | grep -qx libvirt; then
    ok "firewalld: libvirt manages its bridges in the 'libvirt' zone, nothing to do"
  else
    warn "firewalld has no 'libvirt' zone: VMs may not get DHCP. Allow dhcp/dns on virbr* interfaces."
  fi
  if [ "$WG_PORTS" != none ]; then
    # default zone (the LAN interface's): runtime + permanent, no reload
    if ! $SUDO firewall-cmd --query-port="$WG_PORTS/udp" >/dev/null 2>&1; then
      $SUDO firewall-cmd --add-port="$WG_PORTS/udp" >/dev/null
    fi
    if ! $SUDO firewall-cmd --permanent --query-port="$WG_PORTS/udp" >/dev/null 2>&1; then
      $SUDO firewall-cmd --permanent --add-port="$WG_PORTS/udp" >/dev/null
    fi
    ok "firewalld: udp $WG_PORTS open in zone $($SUDO firewall-cmd --get-default-zone) (lab WireGuard)"
  fi
  if [ "$BMC_PORTS" != none ] && $SUDO firewall-cmd --get-zones | tr ' ' '\n' | grep -qx libvirt; then
    # emulated BMCs: the libvirt zone (the bridges) only
    if ! $SUDO firewall-cmd --zone=libvirt --query-port="$BMC_PORTS/tcp" >/dev/null 2>&1; then
      $SUDO firewall-cmd --zone=libvirt --add-port="$BMC_PORTS/tcp" >/dev/null
    fi
    if ! $SUDO firewall-cmd --permanent --zone=libvirt --query-port="$BMC_PORTS/tcp" >/dev/null 2>&1; then
      $SUDO firewall-cmd --permanent --zone=libvirt --add-port="$BMC_PORTS/tcp" >/dev/null
    fi
    ok "firewalld: tcp $BMC_PORTS open in zone libvirt (emulated BMCs)"
  fi
  if [ "$GIT_PORTS" != none ]; then
    # in-lab git server (Gitea), reached by the hub's Argo CD over the LAN: default zone, tcp
    if ! $SUDO firewall-cmd --query-port="$GIT_PORTS/tcp" >/dev/null 2>&1; then
      $SUDO firewall-cmd --add-port="$GIT_PORTS/tcp" >/dev/null
    fi
    if ! $SUDO firewall-cmd --permanent --query-port="$GIT_PORTS/tcp" >/dev/null 2>&1; then
      $SUDO firewall-cmd --permanent --add-port="$GIT_PORTS/tcp" >/dev/null
    fi
    ok "firewalld: tcp $GIT_PORTS open in zone $($SUDO firewall-cmd --get-default-zone) (in-lab git server)"
  fi
  # Host DNS resolver (bare-metal OpenShift api / *.apps)
  for proto in udp tcp; do
    $SUDO firewall-cmd --query-port="53/$proto" >/dev/null 2>&1 || $SUDO firewall-cmd --add-port="53/$proto" >/dev/null
    $SUDO firewall-cmd --permanent --query-port="53/$proto" >/dev/null 2>&1 || $SUDO firewall-cmd --permanent --add-port="53/$proto" >/dev/null
  done
  ok "firewalld: port 53 open (vm-manager DNS)"
else
  ok "no ufw/firewalld active, nothing to do"
fi
if [ "$LISTEN" != 127.0.0.1 ] && [ "$LISTEN" != localhost ]; then
  warn "listening on $LISTEN: open port $PORT/tcp in your firewall yourself (plain http: put an https reverse proxy in front for untrusted networks)."
fi

# ---------------------------------------------------------------------------
step "Python environment"
VENV="$APP_DIR/backend/venv"
# A release's files are root-owned (the service user only reads them): its venv is built as root
if [ "$RELEASE" = 1 ]; then code_run() { $SUDO "$@"; }; else code_run() { as_user "$@"; }; fi
if [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c 'import libvirt' 2>/dev/null; then
  ok "reusing $VENV"
else
  code_run rm -rf "$VENV"
  # system site packages: use the distro's libvirt bindings (no compiler / headers needed)
  code_run "$PYTHON" -m venv --system-site-packages "$VENV"
  ok "created $VENV"
fi
grep -v '^libvirt-python' "$APP_DIR/backend/requirements.txt" | code_run tee "$APP_DIR/backend/.requirements-pip.txt" >/dev/null
code_run "$VENV/bin/pip" install -q --disable-pip-version-check -r "$APP_DIR/backend/.requirements-pip.txt"
code_run rm -f "$APP_DIR/backend/.requirements-pip.txt"
# Emulated BMCs (Redfish) for lab machines: optional, the rest of the app works without it. sushy-tools 2.x needs
# Python >= 3.10: pip picks the newest release the venv's Python supports (Python 3.9 / RHEL 9: 2.1.0)
if code_run "$VENV/bin/pip" install -q --disable-pip-version-check sushy-tools \
    && code_run "$VENV/bin/python" -c 'import sushy_tools.emulator.main' 2>/dev/null; then
  ok "sushy-tools installed (emulated BMCs)"
else
  warn "sushy-tools could not be installed: lab groups won't offer emulated BMCs (Redfish)"
fi
if [ "$RELEASE" = 1 ]; then
  code_run "$VENV/bin/python" -m compileall -q "$APP_DIR/backend/app" >/dev/null || true
  (cd "$APP_DIR/backend" && as_user env PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" -c 'import app.main') \
    || die "backend does not import, see the error above"
else
  (cd "$APP_DIR/backend" && as_user "$VENV/bin/python" -c 'import app.main') || die "backend does not import, see the error above"
fi
ok "backend dependencies installed"

# ---------------------------------------------------------------------------
step "Web UI"
if [ -f "$APP_DIR/frontend/build/index.html" ]; then
  ok "using the built UI in frontend/build"
elif command -v npm >/dev/null; then
  (cd "$APP_DIR/frontend" && as_user npm ci --legacy-peer-deps --no-audit --no-fund --loglevel=error && as_user npm run build --silent)
  ok "built the UI"
else
  die "frontend/build is missing and npm is not installed: install Node.js 20+, or use a release tarball (UI prebuilt)"
fi

# ---------------------------------------------------------------------------
if [ "$INSTALL_SERVICE" = 1 ]; then
  step "systemd service ($SERVICE_NAME)"
  unit="/etc/systemd/system/$SERVICE_NAME.service"
  $SUDO tee "$unit" >/dev/null <<EOF
[Unit]
Description=VM Manager (web UI and API for libvirt)
After=network-online.target libvirtd.service virtqemud.socket
Wants=network-online.target

[Service]
User=$TARGET_USER
Group=$TARGET_GROUP
SupplementaryGroups=libvirt
# Started through /bin/sh: with SELinux (RHEL/Fedora), systemd itself may not access files in a
# home directory, but the service process it starts may.
ExecStart=/bin/sh -c 'cd "$RUN_DIR/backend" && exec "$RUN_DIR/backend/venv/bin/python" -m uvicorn app.main:app --host $LISTEN --port $PORT --timeout-graceful-shutdown 3'
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
  # Host DNS resolver (services/dns_service.py): a dnsmasq answering api / *.apps of groupless / bare-metal
  # OpenShift clusters -> their node IP. The app writes $DATA/dns/dnsmasq.conf and restarts it (polkit rule);
  # CAP_NET_BIND_SERVICE lets it bind :53 as the non-root service user.
  [ -n "${DATA:-}" ] || DATA="$APP_DIR/backend/data"
  DNSMASQ="$(command -v dnsmasq 2>/dev/null || ls /usr/sbin/dnsmasq /usr/bin/dnsmasq 2>/dev/null | head -1)"
  [ -n "$DNSMASQ" ] || DNSMASQ=/usr/sbin/dnsmasq
  $SUDO install -d -o "$TARGET_USER" -g "$TARGET_GROUP" "$DATA/dns"
  # SELinux: dnsmasq runs confined (dnsmasq_t) and can't read var_lib_t; label the DNS dir dnsmasq_etc_t so
  # the app-written config is readable (new files inherit the dir's context).
  if command -v semanage >/dev/null 2>&1; then
    $SUDO semanage fcontext -a -t dnsmasq_etc_t "$DATA/dns(/.*)?" 2>/dev/null \
      || $SUDO semanage fcontext -m -t dnsmasq_etc_t "$DATA/dns(/.*)?" 2>/dev/null || true
  fi
  command -v restorecon >/dev/null 2>&1 && $SUDO restorecon -R "$DATA/dns" 2>/dev/null || true
  $SUDO tee /etc/systemd/system/vm-manager-dns.service >/dev/null <<EOF
[Unit]
Description=VM Manager DNS resolver (bare-metal OpenShift api / *.apps)
After=network-online.target
Wants=network-online.target

[Service]
# Runs as root to bind :53, then dnsmasq drops to the service user (like libvirt's own dnsmasq). The
# config it reads is written by the app (DATA/dns, service-user-owned).
ExecStartPre=/usr/bin/test -f $DATA/dns/dnsmasq.conf
ExecStart=$DNSMASQ --keep-in-foreground --user=$TARGET_USER --conf-file=$DATA/dns/dnsmasq.conf
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  $SUDO systemctl daemon-reload
  if [ "$AT_BOOT" = 1 ]; then
    $SUDO systemctl enable "$SERVICE_NAME" >/dev/null 2>&1
  else
    $SUDO systemctl disable "$SERVICE_NAME" >/dev/null 2>&1 || true
  fi
  if [ "$RELEASE" = 1 ]; then
    # settings of later updates (vm-manager-update reads them back)
    args="--listen $LISTEN --port $PORT --wg-ports $WG_PORTS --bmc-ports $BMC_PORTS --git-ports $GIT_PORTS"; [ "$AT_BOOT" = 1 ] || args="$args --no-boot"
    printf 'REPO=%s\nCHANNEL=%s\nSERVICE=%s\nUSER=%s\nHOST=%s\nPORT=%s\nSETUP_ARGS=%s\n' \
      "$REPO" "$CHANNEL" "$SERVICE_NAME" "$TARGET_USER" "$LISTEN" "$PORT" "$args" | $SUDO tee /etc/vm-manager/update.conf >/dev/null
    $SUDO chmod 0644 /etc/vm-manager/update.conf
    ok "/etc/vm-manager/update.conf ($REPO, channel $CHANNEL)"
  fi
  if [ "$RESTART" = 0 ]; then
    ok "unit written, not restarted (--no-restart: vm-manager-update switches the release and restarts)"
    exit 0
  fi
  $SUDO systemctl restart "$SERVICE_NAME"
  host="$LISTEN"; [ "$host" = 0.0.0.0 ] && host=127.0.0.1
  healthy() { "$PYTHON" -c "import urllib.request; urllib.request.urlopen('http://$host:$PORT/health', timeout=2)" 2>/dev/null; }
  for _ in $(seq 40); do healthy && break; sleep 0.5; done
  if healthy; then
    [ "$AT_BOOT" = 1 ] && ok "running, enabled at boot" || ok "running (not enabled at boot: sudo systemctl start $SERVICE_NAME)"
  else
    $SUDO systemctl --no-pager status "$SERVICE_NAME" | tail -15 || true
    die "the service did not come up: journalctl -u $SERVICE_NAME"
  fi
fi

# ---------------------------------------------------------------------------
echo
bold "VM Manager is ready."
if [ "$INSTALL_SERVICE" = 1 ]; then
  echo "  Open http://$([ "$LISTEN" = 0.0.0.0 ] && hostname -f || echo "$LISTEN"):$PORT"
  echo "  Logs: journalctl -u $SERVICE_NAME -f      Stop: sudo systemctl stop $SERVICE_NAME"
else
  echo "  Start it with: HOST=$LISTEN PORT=$PORT ./run.sh"
fi
if [ "$AUTH_STATE" = on ]; then
  echo "  Log in with your Linux account ($TARGET_USER) and its password."
  echo "  Other people: sudo usermod -aG vm-manager <user>   (read-only access: AUTH_VIEWER_GROUPS in backend/.env)"
  echo "  API token for scripts / OpenTofu (or create one in the UI: user menu > API tokens):"
  echo "    (cd $RUN_DIR/backend && venv/bin/python -m app.cli token create --user $TARGET_USER --name opentofu)"
else
  echo "  No login (AUTH_ENABLED=false): turn it on with scripts/setup.sh --auth"
fi
[ "$RELEASE" = 1 ] && echo "  Updates: sudo vm-manager-update update   (or Host page > Version and updates; config $ENV_FILE)"
echo "  First steps: Storage > Cloud images > Download, then Virtual machines > Create VM."
