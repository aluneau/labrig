# RHEL VMs

vm-manager can download the official **RHEL KVM guest image** and register every VM made from it with Red Hat
Subscription Management at first boot. You need a Red Hat account with RHEL subscriptions (Red Hat employees:
your employee account; others: e.g. the free Developer Subscription).

## 1. Set up the Red Hat account (once)

Storage > Cloud images > **Red Hat account**:

| Field | Where to get it | Used for |
|---|---|---|
| Offline API token | <https://access.redhat.com/management/api> > Generate token | downloading images (expires after 30 days without use) |
| Organization ID + activation key | <https://console.redhat.com/insights/connector/activation-keys> | registering VMs (recommended) |
| or username + password | your Red Hat login | registering VMs (the password is written in each VM's seed ISO) |

"Test token" exchanges the token and shows the latest release of RHEL 10 / 9 / 8.

Everything is stored in `DATA_DIR/rhel/credentials.json` (0600). The API never returns the secrets, only which ones
are set (`GET /api/v1/rhel/credentials`).

API:

```bash
curl -X PUT -H "Authorization: Bearer $VMM_TOKEN" -H 'Content-Type: application/json' \
  -d '{"offline_token":"…","org_id":"1234567","activation_key":"lab"}' http://localhost:8000/api/v1/rhel/credentials
curl -X POST -H "Authorization: Bearer $VMM_TOKEN" http://localhost:8000/api/v1/rhel/check
```

## 2. Download an image

Download cloud image > Red Hat Enterprise Linux > `RHEL 9 (latest release)`, or **A specific release…** such as
`9.4` to match a customer's minor version. The task resolves a short-lived signed URL from the Red Hat API
when it starts and checks the image's sha256. The volume is `cloudimg-rhel-<version>.qcow2`, and the image slug
for groups and templates is `rhel-<version>` (e.g. `rhel-9`, `rhel-9.4`).

OpenTofu: `resource "vmmanager_cloud_image" "rhel9" { distribution = "rhel"  version = "9" }`.

## 3. Create VMs

Pick the RHEL image like any other cloud image: standalone VM, lab group member, or kubeadm / k3s cluster
nodes. `vm_service.create_vm` adds cloud-init's `rh_subscription` module (activation key or username/password)
to the generated cloud-config. It runs before package installs, so `dnf` works at first boot. Custom
`#cloud-config` user-data gets it too, unless it has its own `rh_subscription`. Other user-data (scripts) is left
alone. Without a registration method the VM boots but has no repositories.

Group routers stay on AlmaLinux / Rocky / CentOS Stream (no subscription used per router).

## Limits

- Deleting a VM does **not** unregister it: remove stale systems at <https://console.redhat.com/insights/inventory>
  (or `subscription-manager unregister` in the guest first). Red Hat's inventory also drops systems that stop
  checking in.
- x86_64 only.
