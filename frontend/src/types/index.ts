export interface VM {
  id: number;
  name: string;
  description?: string | null;
  memory: number; // MiB
  vcpu: number;
  os_type?: string | null;
  arch: string;
  uuid?: string | null;
  status: string;
  template_id?: number | null;
  created_at: string;
  updated_at: string;
}

export interface VMDisk {
  device?: string | null; // disk | cdrom
  path?: string | null;
  target?: string | null; // vda, sda, ...
  bus?: string | null;
  format?: string | null;
  capacity?: number | null; // bytes (disks only)
  boot: boolean; // the boot disk (can't be detached)
  // running VM only: 'attach' = appears at next start, 'detach' = goes away when the guest releases it / at shutdown
  pending?: 'attach' | 'detach' | null;
}

export interface VMCdrom {
  target?: string | null;
  path?: string | null; // inserted ISO, null = empty
  pending: boolean; // drive added while running: exists from the next start
}

export type BootDevice = 'hd' | 'cdrom' | 'network';

export interface VMBoot {
  order: BootDevice[]; // persistent order (next cold start)
  once?: BootDevice[] | null; // one-shot order for the next start through this app
}

export interface VMBootUpdate {
  order?: BootDevice[];
  once?: boolean;
}

export interface VMDiskCreate {
  size_gb: number;
  pool?: string;
  format?: 'qcow2' | 'raw';
  bus?: 'virtio' | 'sata';
}

export interface DeviceChange {
  message: string;
  pending: boolean; // applies at the next start / shutdown, not now
  target?: string | null;
  path?: string | null;
}

export interface VMInterface {
  name: string;
  mac?: string | null;
  addresses: string[];
}

export type NicModel = 'virtio' | 'e1000e' | 'igb' | 'e1000' | 'rtl8139';
export type LinkState = 'up' | 'down';

export interface VMNic {
  network?: string | null;
  mac?: string | null;
  type?: string | null; // network | bridge | direct | hostdev ...
  model?: string | null; // null for SR-IOV VFs (hostdev networks)
  link_state: LinkState;
  device?: string | null; // host tap while running
  vf: boolean; // SR-IOV VF passed through from the host (VF pool network)
  vlan?: number | null; // VF pool NICs: VLAN tag set on this NIC (overrides the pool's)
  // running VM only: 'attach' = appears at next start, 'detach' = goes away when released, 'change' = saved differs
  pending?: 'attach' | 'detach' | 'change' | null;
}

export interface VMNicCreate {
  network: string;
  model?: NicModel;
  mac?: string;
  link_state?: LinkState;
  vlan?: number; // SR-IOV VF pool networks only: VLAN tag the PF applies to this VF
}

export interface VMNicUpdate {
  link_state?: LinkState;
  network?: string;
}

export interface VMIommu {
  enabled: boolean; // saved config
  active?: boolean | null; // running instance (null = shut off)
}

export interface ConsoleInfo {
  type: string;
  host: string;
  port?: number | null;
}

export interface VMDetail extends VM {
  autostart: boolean;
  disks: VMDisk[];
  interfaces: VMInterface[];
  nics: VMNic[];
  iommu?: VMIommu | null;
  console?: ConsoleInfo | null;
  cdrom?: VMCdrom | null;
  boot?: VMBoot | null;
  xml_config?: string | null;
}

export interface VMCreate {
  name: string;
  description?: string;
  memory: number;
  vcpu: number;
  arch?: string;
  os_type?: string;
  disk_size?: number; // GiB
  iso_path?: string;
  cloud_image_id?: number;
  cloudinit_username?: string;
  cloudinit_password?: string;
  cloudinit_ssh_keys?: string[];
  cloudinit_userdata?: string;
  cloudinit_keyboard?: string;
  network_name?: string;
  extra_nics?: VMNicCreate[];
  iommu?: boolean;
  guest_kernel_args?: string;
  autostart?: boolean;
  start?: boolean;
}

export interface VMUpdate {
  description?: string;
  os_type?: string;
  autostart?: boolean;
}

export type VMPowerAction = 'start' | 'stop' | 'force_stop' | 'reboot' | 'suspend' | 'resume';

export interface StoragePool {
  id: number;
  uuid?: string | null;
  name: string;
  type: string;
  path?: string | null;
  capacity: number;
  allocation: number;
  available: number;
  state: string;
  autostart: boolean;
  created_at: string;
  updated_at: string;
}

export interface StoragePoolCreate {
  name: string;
  path: string;
  autostart?: boolean;
}

export interface Volume {
  id: number;
  name: string;
  pool_id: number;
  pool_name?: string | null;
  vm_id?: number | null;
  type: string;
  format?: string | null;
  capacity: number;
  allocation: number;
  path?: string | null;
  created_at: string;
  updated_at: string;
}

export interface VolumeCreate {
  name: string;
  format: string;
  capacity: number; // bytes
}

export interface ISOImage {
  name: string;
  pool_name: string;
  path: string;
  size: number;
}

export interface CloudImage {
  id: number;
  name: string;
  distribution: string;
  version: string;
  arch: string;
  url: string;
  path?: string | null;
  size: number;
  status: 'downloading' | 'ready' | 'error' | string;
  download_progress: number;
  description?: string | null;
  created_at: string;
  updated_at: string;
}

export interface CloudImageDistribution {
  name: string;
  label: string;
  requires?: 'rhel_token' | null; // rhel: needs the Red Hat account (offline token)
  versions: { version: string; url: string }[];
}

// Red Hat account (RHEL image downloads + VM registration); secrets are write-only
export interface RhelStatus {
  offline_token: boolean;
  registration?: 'activation_key' | 'password' | null;
  org_id?: string | null;
  username?: string | null;
  activation_key: boolean;
  password: boolean;
}

export interface RhelCredentialsIn {
  offline_token?: string | null;
  org_id?: string | null;
  activation_key?: string | null;
  username?: string | null;
  password?: string | null;
}

export interface RhelCheck {
  ok: boolean;
  latest: Record<string, string | null>;
}

export interface CloudImageDownload {
  distribution: string;
  version: string;
  url?: string;
}

export interface Network {
  id: number;
  name: string;
  uuid?: string | null;
  type: string;
  bridge_name?: string | null;
  forward_mode: string;
  forward_dev?: string | null;
  vlan?: number | null; // SR-IOV VF pools: VLAN tag set on every VF of the pool
  domain?: string | null;
  ip_address?: string | null;
  prefix?: number | null;
  netmask?: string | null;
  dhcp_enabled: boolean;
  dhcp_start?: string | null;
  dhcp_end?: string | null;
  active: boolean;
  autostart: boolean;
  persistent: boolean;
  created_at: string;
  updated_at: string;
}

export interface DHCPLease {
  ip_address: string;
  mac_address: string;
  hostname?: string | null;
  expiry?: string | null;
}

export interface NetworkDetail extends Network {
  leases: DHCPLease[];
}

export interface DHCPHost {
  mac: string;
  ip: string;
  name?: string | null;
}

export interface NetworkConfig {
  network: NetworkDetail;
  hosts: DHCPHost[];
  interfaces: NetworkInterface[];
  xml: string;
}

export interface NetworkInterface {
  vm: string;
  mac: string;
  active: boolean; // the VM is running
}

export interface LeaseRelease {
  mac: string;
  ip: string;
  released: boolean;
}

export interface NetworkUpdate {
  forward_mode: string;
  forward_dev?: string | null;
  domain?: string | null;
  ip_address?: string | null;
  prefix?: number | null;
  dhcp_enabled: boolean;
  dhcp_start?: string | null;
  dhcp_end?: string | null;
  restart: boolean;
}

export interface NetworkCreate {
  name: string;
  forward_mode: string; // nat | route | isolated | hostdev (SR-IOV VF pool: forward_dev = PF)
  forward_dev?: string;
  vlan?: number; // SR-IOV VF pools only: VLAN tag set on every VF of the pool
  ip_address?: string;
  prefix?: number;
  dhcp_enabled: boolean;
  autostart: boolean;
}

export interface Task {
  id: number;
  uuid: string;
  name: string;
  description?: string | null;
  type: string;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled' | string;
  progress: number;
  result?: Record<string, unknown> | null;
  error_message?: string | null;
  target_type?: string | null;
  target_name?: string | null;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
}

// Kubernetes clusters (backend/app/schemas/cluster.py)

export type ClusterType = 'k3s' | 'kubeadm' | 'openshift';
export type ClusterStatus = 'provisioning' | 'ready' | 'starting' | 'stopping' | 'stopped' | 'error';

export interface NodeResources {
  memory: number; // MiB
  vcpu: number;
  disk_size: number; // GiB
}

export interface ClusterCreate {
  name: string;
  type?: ClusterType;
  version?: string | null;
  ctlplanes?: number;
  workers?: number;
  ctlplane?: NodeResources;
  worker?: NodeResources;
  cloud_image_id?: number | null;
  domain?: string;
  network?: string | null;
  group_id?: number | null; // kubeadm: existing lab group; null = a group created for the cluster
  router_memory?: number | null;
  cidr?: string | null;
  pod_cidr?: string;
  service_cidr?: string;
  pod_cidr6?: string; // dual stack: IPv6 pod network (/48-/64), default fd00:10:244::/56
  service_cidr6?: string; // dual stack: IPv6 service network (/108-/120), default fd00:10:96::/112
  extra_args?: string | null;
  username?: string | null;
  password?: string | null;
  ssh_keys?: string[];
  keyboard?: string | null;
  openshift?: OpenShiftOptions | null; // type 'openshift' (counts and sizes follow the topology)
  kubeadm?: KubeadmOptions | null; // type 'kubeadm': MetalLB
  disconnected?: boolean; // kubeadm, create only: mirror registry on the router, egress blocked
  mirror_images?: string[]; // disconnected: extra images mirrored at create
  bare_metal?: BareMetalDeploy | null; // type 'openshift' on bare metal (physical hosts via BMC)
}

export interface BareMetalNode {
  host_id: number;
  ip: string; // static IPv4 on the machine network
}

export interface BareMetalDeploy {
  hosts: BareMetalNode[];
  prefix: number;
  gateway: string;
  dns: string[];
  machine_network?: string | null;
  root_device?: string | null;
  ntp?: string[]; // empty = the host's own NTP servers
}

export interface MirroredImage {
  source: string; // upstream reference, e.g. docker.io/library/nginx:alpine
  mirror: string; // registry.<domain>:8443/docker/library/nginx:alpine
}

export interface ClusterRegistry {
  url: string;
  uplink_url?: string | null;
  enabled: boolean;
  egress: 'open' | 'blocked' | 'proxy';
  // kubeadm disconnected
  images?: MirroredImage[];
  failed?: string[];
  kube_version?: string | null;
  demo_image?: string | null;
  exempt?: string[]; // node addresses still allowed out (package install in progress)
}

export interface ClusterNode {
  name: string;
  role: 'ctlplane' | 'worker' | string;
  ip?: string | null;
  ip6?: string | null; // dual stack groups: the node's IPv6 address (DHCPv6 reservation)
  mac?: string | null;
  vm_id?: number | null;
  state: string; // libvirt state, or 'missing'
  fqdn?: string | null;
}

export interface Cluster {
  id: number;
  name: string;
  type: ClusterType | string;
  version?: string | null;
  network: string;
  network_owned: boolean;
  group_id?: number | null;
  group_name?: string | null;
  group_owned: boolean;
  load_balancer?: {
    name: string; port: number; backends: string[]; router_ip?: string | null; uplink_ip?: string | null;
  } | null;
  domain: string;
  api_hostname: string;
  api_ip?: string | null;
  api_endpoint?: string | null;
  status: ClusterStatus | string;
  status_message?: string | null;
  task_id?: number | null;
  task_running: boolean;
  task_progress?: number | null;
  has_kubeconfig: boolean;
  console_url?: string | null; // OpenShift web console
  // Disconnected (OpenShift / kubeadm): the group's mirror registry and egress state
  registry?: ClusterRegistry | null;
  ctlplanes: number;
  workers: number;
  dual_stack?: boolean; // IPv6 dual stack (pods / services of both families)
  ip_family?: IpFamily; // OpenShift ipv6 = IPv6 only (nodes' `ip` reserved but unused, `ip6` is their address)
  spec?: Record<string, any> | null;
  nodes: ClusterNode[];
  created_at: string;
  updated_at: string;
  // ACM relationship (GET /clusters/{hub_id}/acm for the details)
  acm?: { role: 'hub' | 'managed' | 'spoke'; hub_id?: number | null; hub_name?: string | null; state?: string | null } | null;
}

// OpenShift (backend/app/schemas/openshift.py)

export type OpenShiftTopology = 'sno' | 'compact' | 'ha';
export type OpenShiftStorage = 'none' | 'lvms' | 'odf';

export interface OperatorRequest {
  name: string; // package name
  channel?: string | null; // null = the package's defaultChannel
  source?: string; // default redhat-operators
  namespace?: string | null;
}

export interface SriovOptions {
  enabled: boolean;
  nics: number; // igb NICs per node (1-4)
  vfs: number; // VFs per NIC (1-7)
  device_type: 'netdevice' | 'vfio-pci';
  ipam_range: string;
}

export interface MetalLBOptions {
  enabled: boolean;
  mode?: 'l2' | 'bgp'; // l2: pool in the group network, ARP; bgp: a /27 outside it, announced to the router
  addresses: number; // L2 pool size (2-64); BGP pools are a /27
  demo: boolean;
  bfd?: boolean; // bgp: BFD on the router + a MetalLB BFDProfile (sub-second failover)
  pool?: string | null; // assigned: "10.43.5.230-10.43.5.245" (l2) or "10.45.0.0/27" (bgp)
}

/** type 'kubeadm': MetalLB installed by the app */
export interface KubeadmOptions {
  metallb: MetalLBOptions;
  // IPv6 dual stack (group with IPv6); null/absent = on when the group has IPv6; true + new group = group with IPv6
  dual_stack?: boolean | null;
}

export type OdfProfile = 'lab' | 'lean';

export type OpenShiftDistribution = 'ocp' | 'okd';
export type OpenShiftPlatform = 'none' | 'baremetal';

export type IpFamily = 'ipv4' | 'dual_stack' | 'ipv6';

export interface OpenShiftOptions {
  // ocp = OpenShift (pull secret), okd = OKD on CentOS Stream CoreOS (no pull secret, community operators)
  distribution?: OpenShiftDistribution;
  version?: string | null; // null = latest of the channel
  channel: string;
  topology: OpenShiftTopology;
  // none = router haproxy + DNS; baremetal = in-cluster keepalived VIPs (compact / ha only)
  platform?: OpenShiftPlatform;
  api_vip?: string | null; // baremetal: assigned from the group network when empty
  ingress_vip?: string | null;
  storage: OpenShiftStorage;
  storage_disk_size: number; // GiB per storage node
  odf_profile?: OdfProfile; // lab (default): small Ceph, no object storage; lean: Red Hat sizing
  operators: OperatorRequest[];
  sriov: SriovOptions;
  metallb: MetalLBOptions;
  acm?: boolean; // Advanced Cluster Management hub (operator + MultiClusterHub)
  dual_stack?: boolean; // IPv6 dual stack (create only; the group needs IPv6, a new group gets it)
  // ipv4 | dual_stack | ipv6 = IPv6 single stack (needs disconnected, platform none, no MetalLB); null = from dual_stack
  ip_family?: IpFamily | null;
  disable_updates: boolean;
  // Disconnected install (create time only): mirror registry on the group router, group egress blocked
  disconnected?: boolean;
  // assigned (disconnected): what the cluster pulls from (no credentials)
  mirror?: { registry: string; uplink_registry?: string | null; catalog_sources: Record<string, string> } | null;
}

export interface PullSecretIn {
  content?: string | null;
  path?: string | null;
}

export interface PullSecretStatus {
  configured: boolean;
  registries: string[];
  source?: string | null;
}

export interface OpenShiftChannel {
  name: string; // stable-4.20
  minor: string; // 4.20
  latest?: string | null;
}

export interface OpenShiftVersion {
  version: string;
  payload?: string | null;
  cached: boolean; // openshift-install + oc already downloaded
}

export interface CatalogOperator {
  name: string;
  display_name: string;
  description: string;
  source: string;
  category: string;
  managed_by?: 'storage:lvms' | 'storage:odf' | 'sriov' | 'metallb' | string | null;
  min_nodes: number;
}

export interface InstalledOperator {
  name: string;
  namespace: string;
  channel?: string | null;
  source?: string | null;
  csv?: string | null;
  phase?: string | null; // Succeeded, Installing, Failed...
  version?: string | null;
}

export interface PackageManifest {
  name: string;
  display_name?: string | null;
  provider?: string | null;
  source: string;
  default_channel?: string | null;
  channels: string[];
  description?: string | null;
  suggested_namespace?: string | null;
  all_namespaces_only: boolean;
}

export interface ClusterCredentials {
  username: string;
  password?: string | null;
  console_url?: string | null;
}

export type AddonKind = 'operator' | 'lvms' | 'odf' | 'sriov' | 'metallb' | 'metallb-demo' | 'acm' | 'gitops';

/** ACM: a managed cluster of a hub (GET /clusters/{id}/acm) */
export interface AcmManagedCluster {
  name: string;
  cluster_id?: number | null;
  cluster_type?: string | null;
  state: string; // importing | available | unavailable | detaching | error | unknown
  method?: string | null; // secret (auto-import-secret) | manifests (applied by the app)
  message?: string | null;
  joined?: boolean | null;
  available?: boolean | null;
  hub_accepted?: boolean | null;
  kubernetes_version?: string | null;
  vendor?: string | null;
  conditions: { type: string; status: string; reason?: string; message?: string }[];
}

/** A spoke = a cluster of the app (id) provisioned by the hub */
export interface AcmSpoke {
  id: number;
  name: string;
  machine: string;
  version?: string;
  state: string; // the cluster's status: provisioning | ready | error | stopped
  message?: string | null;
  ip?: string | null;
  bmh_state?: string | null;
  install_state?: string | null;
  progress?: number | null;
  console_url?: string | null;
  real_bmh?: boolean; // built on a real physical server vs an emulated-BMC VM member
  topology?: string | null; // sno | tna | compact | ha
  node_count?: number;
  gitops?: boolean; // deployed from git (Argo CD applied its manifests) rather than applied directly
}

/** A static network for a real bare-metal spoke (no lab-group router / DHCP). For a single-node spoke `ip` is
 *  the node's address; for a multi-node spoke the per-node IPs come from the hosts list and these are the
 *  shared parameters + the api/ingress VIPs (the on-cluster keepalived load balancer). */
export interface AcmSpokeNet {
  ip?: string;
  prefix: number;
  gateway: string;
  dns: string[];
  ntp?: string[];
  root_device?: string | null;
  api_vip?: string;
  ingress_vip?: string;
}

/** One physical host of a multi-node real bare-metal spoke */
export interface AcmSpokeNode {
  host_id: number;
  ip: string;
  role: 'master' | 'arbiter' | 'worker';
  root_device?: string;
}

/** The in-lab git server (Gitea) the app runs so the hub's Argo CD can clone the spoke manifests */
export interface AcmGitServer {
  enabled: boolean;
  running: boolean;
  version: string;
  clone_url?: string | null; // anonymous HTTP clone URL (what Argo CD uses)
  web_url?: string | null; // Gitea web UI base (open in a browser)
  repo_web_url?: string | null; // the spokes repo's page in the Gitea UI
  admin_user?: string | null; // the admin login (password: separate secret read)
  bootstrapped?: boolean;
  repo_path: string;
  error?: string | null;
  firewall?: string | null;
}

/** The in-lab Gitea admin login (secret read) */
export interface AcmGitCredentials {
  username: string;
  password: string;
  web_url?: string | null;
  repo_web_url?: string | null;
  running?: boolean;
}

/** The Argo CD Application that syncs the spokes onto the hub */
export interface AcmArgoApplication {
  name: string;
  sync?: string | null; // Synced | OutOfSync
  health?: string | null; // Healthy | Progressing | Degraded
  revision?: string | null;
  repo_url?: string | null;
  url?: string | null; // deep-link into the Argo CD web console for this Application
  reconciled_at?: string | null; // last time Argo CD compared git with the hub
  /** the last sync operation: phase Running | Succeeded | Failed | Error + Argo CD's message */
  operation?: { phase?: string | null; message?: string | null; started_at?: string | null; finished_at?: string | null } | null;
  /** per spoke (folder clusters/<name>/): worst sync / health of its resources on the hub */
  spokes?: Record<string, { sync?: string | null; health?: string | null; resources?: number; out_of_sync?: number }>;
}

/** The GitOps repo of spoke manifests (the source of truth for deploying clusters from git) */
export interface AcmGitops {
  enabled: boolean;
  initialized: boolean;
  repo_path: string;
  clone_url?: string | null;
  spokes: string[];
  path?: string | null; // the hub's folder in the repo (clusters/<hub>), synced by its Argo CD Application
  missing_from_git?: string[]; // GitOps spokes of this hub whose folder is no longer in git (deleted there)
  commits: { commit: string; date: string; message: string }[];
  argocd_installed: boolean;
  argocd_url?: string | null; // the Argo CD web console (openshift-gitops-server Route on the hub)
  git_server: AcmGitServer;
  application?: AcmArgoApplication | null;
  application_manifest: string;
  apply_command: string;
}

export interface AcmStatus {
  enabled: boolean;
  state?: string | null; // add-on state
  message?: string | null;
  hub_phase?: string | null;
  hub_version?: string | null;
  mce_phase?: string | null;
  console_url?: string | null;
  hub_api?: string | null;
  sizing?: string | null;
  managed: AcmManagedCluster[];
  importable: { id: number; name: string; type: string; status: string; note?: string | null }[];
  spokes: AcmSpoke[];
  spoke_machines: { name: string; memory: number; vcpu: number }[];
  spoke_hosts: { id: number; name: string; memory_gib?: number | null; cpu_count?: number | null }[];
  error?: string | null;
}

export interface AddonRequest {
  kind: AddonKind;
  operator?: OperatorRequest | null;
  sriov?: SriovOptions | null;
  metallb?: MetalLBOptions | null;
}

export interface ScenarioCheck {
  name: string;
  ok?: boolean | null; // null = not run / unknown
  detail: string;
}

export interface MetalLBEndpoint {
  pod: string;
  node: string;
  ip: string;
  ready?: boolean | null;
}

export interface MetalLBScenario {
  enabled: boolean;
  mode?: 'l2' | 'bgp' | string;
  bgp_peers?: { node: string; ip?: string | null; state: string; bfd?: string | null }[]; // bgp: each node's session with the router
  bfd?: boolean; // bgp: BFD on the router (BGPPeer with a BFDProfile)
  state?: string | null; // kubeadm: last apply (pending | installing | done | error)
  message?: string | null;
  bgp_nexthops?: string[]; // bgp: nodes the router sends the service IP to (ECMP)
  pool?: string | null;
  service_ip?: string | null;
  hostname?: string | null; // hello.<domain>
  announcing_node?: string | null;
  endpoints: MetalLBEndpoint[];
  router_ip?: string | null;
  group_cidr?: string | null;
  wireguard: boolean;
  wireguard_port?: number | null; // host relay UDP port, null when remote access is off
  checks: ScenarioCheck[];
}

export interface AssistedHost {
  name: string;
  role?: string | null;
  status?: string | null;
  stage?: string | null;
  progress?: number | null;
}

export interface ClusterOperatorStatus {
  name: string;
  available?: boolean | null;
  progressing?: boolean | null;
  degraded?: boolean | null;
  message?: string | null;
  version?: string | null;
}

export type InstallPhase = 'preparing' | 'booting' | 'installing' | 'finalizing' | 'addons' | 'ready' | 'error' | 'stopped';

export interface AddonState {
  kind: string;
  name: string;
  state: 'pending' | 'installing' | 'done' | 'error' | string;
  message?: string | null;
}

export interface InstallStatus {
  phase: InstallPhase | string;
  day2?: boolean; // a day-2 add-on install on a ready cluster: show add-on progress, not the cluster stepper
  assisted_status?: string | null;
  assisted_info?: string | null;
  progress?: number | null;
  hosts: AssistedHost[];
  version?: string | null;
  cluster_operators: ClusterOperatorStatus[];
  addons: AddonState[];
}

export interface ClusterCommandOutput {
  command: string;
  node: string;
  exitcode: number;
  stdout: string;
  stderr: string;
}

export interface HostResources {
  cpu_count: number;
  cpu_usage_percent: number;
  memory_total: number;
  memory_used: number;
  memory_free: number;
  memory_usage_percent: number;
  disk_total: number;
  disk_used: number;
  disk_free: number;
  disk_usage_percent: number;
}

/** POST /hosts/budget (services/budget.py): ONE of the create forms, names may be left out */
export interface BudgetRequest {
  vm?: Partial<VMCreate>;
  group?: { name?: string; router?: Partial<GroupSpec['router']>; members?: Partial<MemberSpec>[] };
  group_id?: number;
  members?: Partial<MemberSpec>[];
  cluster?: Partial<ClusterCreate>;
  cluster_id?: number;
  count?: number;
  worker?: NodeResources;
}

export interface BudgetItem {
  name: string;
  memory_mib: number;
  vcpus: number;
  disk_gib: number;
  /** written at creation (cloud image copies) */
  copy_gib: number;
  pool?: string;
}

export interface BudgetResult {
  ok: boolean;
  /** problems would refuse the create (409) unless forced */
  blocking: boolean;
  forced: boolean;
  enforced: boolean;
  problems: string[];
  warnings: string[];
  message: string;
  need: { memory_mib: number; vcpus: number; disk_gib: number; copy_gib: number };
  host: {
    memory_total_mib: number | null;
    memory_available_mib: number | null;
    reserve_mib: number;
    running_growth_mib: number;
    starting_mib: number;
    starting: string[];
    usable_mib: number | null;
    cpus: number;
    vcpus_allocated: number;
    vcpu_overcommit: number;
    pools: { name: string; free_gib: number | null; disk_gib: number; copy_gib: number }[];
  };
  items: BudgetItem[];
}

export interface HostInfo {
  hostname: string;
  arch: string;
  cpu_model?: string | null;
  cpus: number;
  sockets: number;
  cores: number;
  threads: number;
  mhz: number;
  memory: number; // bytes
  os_type: string;
  os_version: string;
  kernel_version: string;
  libvirt_uri: string;
  libvirt_version: string;
  qemu_version?: string | null;
  kvm_available: boolean;
  emulator_available: boolean;
  issues: string[];
  resources: HostResources;
  total_vms: number;
  running_vms: number;
  stopped_vms: number;
  paused_vms: number;
  total_pools: number;
  total_volumes: number;
  total_networks: number;
  active_networks: number;
}

export type LibvirtState = 'running' | 'stopped' | 'starting' | 'stopping';

export interface LibvirtUnit {
  name: string;
  active_state: string;
  enabled?: string | null;
}

/** GET /hosts/libvirt: read from systemd, never starts libvirt */
export interface LibvirtStatus {
  state: LibvirtState;
  connected: boolean; // the app holds a connection right now
  manageable: boolean; // Start/Stop available (qemu:///system + systemd)
  mode?: 'monolithic' | 'modular' | null;
  daemon_active: boolean; // false when only the sockets listen (socket activation)
  units: LibvirtUnit[];
  idle_timeout_minutes: number;
  helper_installed: boolean;
  dhcp_release_available: boolean;
  uri: string;
}

export type LibvirtStopMode = 'refuse' | 'shutdown' | 'force';

export interface LibvirtAction {
  status: LibvirtStatus;
  task?: Task | null;
  warning?: string | null;
}

// Lab groups (backend/app/schemas/group.py)

export interface DNSRecord {
  name: string; // relative to the group domain ("api.ocp", "*.apps.ocp"), absolute if it ends with '.'
  a?: string | null;
  aaaa?: string | null; // IPv6 (with or without a)
  cname?: string | null;
  owner?: string | null; // managed by the app (e.g. "cluster:k1"): read-only
}

/** Host on the group network that is not a member (e.g. a cluster node), owned by the app */
export interface ReservationSpec {
  name: string;
  mac: string;
  ip: string;
  owner?: string | null;
}

/** TCP load balancer on the router (haproxy), reachable on the router's LAN and uplink addresses */
export interface LoadBalancerSpec {
  name: string;
  port: number;
  backends: string[]; // ip:port
  mode?: 'tcp';
  owner?: string | null;
}

export interface GroupCloudInit {
  username?: string | null;
  password?: string | null;
  ssh_keys?: string[];
  keyboard?: string | null;
}

export interface MemberSpec {
  name: string;
  // cloud_image: `image` + cloud-init; iso: boots `iso` (path or name); empty: blank disk.
  // iso/empty members get no cloud-init: the router gives them their reserved IP + name by DHCP.
  source?: 'cloud_image' | 'iso' | 'empty';
  image?: string | null;
  iso?: string | null;
  memory?: number; // MiB
  vcpu?: number;
  disk_size?: number; // GiB
  role?: string;
  ip?: string | null;
  mac?: string | null;
  cloud_init?: GroupCloudInit | null;
  user_data?: string | null;
  bmc?: boolean; // emulated BMC (Redfish): empty / iso members only
}

/** GET /groups/{id}/bmc */
export interface BmcStatus {
  enabled: boolean;
  address?: string | null; // listen:port of the group's emulator
  running: boolean;
  username?: string | null;
  members: { name: string; vm: string; uuid?: string | null; mac?: string | null; ip?: string | null; redfish_url?: string | null }[];
  error?: string | null;
  firewall?: string | null;
}

export interface RouterSpec {
  flavour?: 'el' | 'vyos';
  image?: string | null;
  memory?: number;
  vcpu?: number;
  disk_size?: number;
  dns?: DNSSpec;
  bgp?: BGPSpec | null;
  wireguard?: WireGuardSpec | null;
  vlans?: unknown[];
  egress?: EgressSpec;
  registry?: RegistrySpec;
  path?: PathSpec;
  ip?: string | null;
  lan_mac?: string | null;
  uplink_mac?: string | null;
  uplink_ip?: string | null; // fixed (reserved) address on the uplink network
}

/** Router DNS: forwarders, records, split DNS zones + resolver knobs (docs/router-cases.md) */
export interface DNSSpec {
  forwarders?: string[];
  records?: DNSRecord[];
  zones?: DNSZone[];
  stop_rebind?: boolean;
  no_negcache?: boolean;
  cache_size?: number | null;
}

/** Conditional forwarding: names in domain go to servers (IPv4, ip#port or a member name) */
export interface DNSZone {
  domain: string;
  servers: string[];
  allow_private?: boolean;
}

/** Squid on the router (egress mode proxy) */
export interface ProxySpec {
  port?: number;
  allow_domains?: string[];
  connect_ports?: number[];
  username?: string | null;
  password?: string | null;
  member_env?: boolean;
}

/** The router as a narrow hop (MTU / PMTUD cases) */
export interface PathSpec {
  mtu?: number | null;
  drop_frag_needed?: boolean;
  clamp_mss?: boolean;
}

/** Egress switch of the group router (disconnected labs, docs/disconnected.md; proxy: docs/router-cases.md) */
export interface EgressSpec {
  exempt?: { source: string; owner?: string | null }[]; // group sources still allowed out when blocked
  mode: 'open' | 'blocked' | 'proxy';
  allow?: string[]; // CIDRs / addresses still reachable when blocked / proxy
  proxy?: ProxySpec;
}

export interface ProxyInfo {
  url: string;
  url_with_auth: string;
  fqdn_url: string;
  no_proxy: string;
  env: Record<string, string>;
}

/** Mirror registry (mirror-registry / Quay) on the group router */
export interface RegistrySpec {
  enabled: boolean;
  port?: number;
  disk_gb?: number;
  memory_mb?: number;
  vcpus?: number;
  hostname?: string | null; // assigned: registry.<domain>
  ca_pem?: string | null;   // read back from the router
}

export interface OperatorPackage {
  name: string;
  channel?: string | null;
}

export interface OperatorCatalog {
  catalog?: string | null; // default registry.redhat.io/redhat/redhat-operator-index:v<minor>
  packages: OperatorPackage[];
}

export interface MirrorRequest {
  openshift_version?: string | null;
  operators?: OperatorCatalog[];
  additional_images?: string[];
}

export interface MirrorRecord {
  id: string;
  status: 'running' | 'done' | 'failed' | 'cancelled' | 'interrupted' | string;
  openshift_version?: string | null;
  operators: OperatorCatalog[];
  additional_images: string[];
  started_at?: string | null;
  finished_at?: string | null;
  task_id?: number | null;
  images?: number | null;
  error?: string | null;
}

export interface RegistryStatus {
  enabled: boolean;
  ready: boolean;
  state: 'disabled' | 'not-installed' | 'installing' | 'restart-required' | 'ready' | 'stopped' | 'error' | 'starting' | string;
  message?: string | null;
  url?: string | null;
  uplink_url?: string | null;
  hostname?: string | null;
  port?: number | null;
  ca_pem?: string | null;
  disk_used_gb?: number | null;
  disk_total_gb?: number | null;
  memory_mb?: number | null;
  vcpus?: number | null;
  router_memory_mb?: number | null;
  egress: 'open' | 'blocked' | string;
  egress_allow: string[];
  mirrors: MirrorRecord[];
  setup_task_id?: number | null;
  mirror_task_id?: number | null;
}

export interface ImageCopyRequest {
  source: string;
  dest_repo?: string | null;
  dest_tag?: string | null;
  username?: string | null;
  password?: string | null;
}

export interface RegistryImage {
  repository: string;
  tags: string[];
  added: boolean;
  sources: Record<string, string>;
}

export interface RegistryImages {
  registry: string;
  uplink_registry?: string | null;
  images: RegistryImage[];
  truncated: boolean;
}

export interface RegistryCredentials {
  username: string;
  password: string;
  registry: string;
  uplink_registry?: string | null;
}

/** BGP on the router (FRR): sessions from the group network (listen) + explicit neighbors */
export interface BGPNeighbor {
  ip: string;
  asn: number;
  name?: string | null;
  owner?: string | null;
}

/** Prefixes the router accepts (and anything more specific) */
export interface BGPAnnounceRange {
  prefix: string;
  name?: string | null;
  owner?: string | null; // "cluster:<name>" (MetalLB BGP pool)
}

export interface BGPSpec {
  enabled?: boolean;
  asn?: number;
  listen?: boolean;
  peer_asn?: number | null; // null = any other ASN
  neighbors?: BGPNeighbor[];
  announce_ranges?: BGPAnnounceRange[];
  maximum_paths?: number;
  bfd?: BFDSpec | null;
}

/** BFD on the router's BGP sessions: a dead peer is detected in detect_multiplier x interval */
export interface BFDSpec {
  enabled: boolean;
  detect_multiplier: number;
  receive_interval: number; // ms
  transmit_interval: number; // ms
}

export interface BFDPeer {
  peer: string;
  name?: string | null;
  status: string; // up | down | init | adm-down
  uptime_seconds?: number | null;
  downtime_seconds?: number | null;
  diagnostic?: string | null;
  detect_multiplier?: number | null;
  receive_interval?: number | null;
  transmit_interval?: number | null;
  remote_receive_interval?: number | null;
  remote_transmit_interval?: number | null;
  remote_detect_multiplier?: number | null;
  detect_ms?: number | null; // how long the router waits before declaring the peer down
  multihop?: boolean; // IPv6 sessions: multihop BFD
}

export interface BGPSettings {
  enabled: boolean;
  asn?: number | null;
  listen?: boolean | null;
  peer_asn?: number | null;
  any_peer_asn?: boolean;
  maximum_paths?: number | null;
  announce_ranges?: BGPAnnounceRange[] | null;
  neighbors?: BGPNeighbor[] | null;
  bfd?: BFDSpec | null;
}

export interface BGPSession {
  peer: string;
  afi?: 'ipv4' | 'ipv6' | string;
  name?: string | null;
  remote_as?: number | null;
  state: string;
  established: boolean;
  uptime?: string | null;
  uptime_seconds?: number | null;
  prefixes_received?: number | null;
  dynamic: boolean;
  description?: string | null;
  bfd_status?: string | null; // BFD session with that peer, null = no BFD
}

export interface BGPRoute {
  prefix: string;
  installed: boolean;
  selected: boolean;
  nexthops: { ip?: string | null; name?: string | null; interface?: string | null; active: boolean }[];
}

export interface BGPStatus {
  configured: boolean;
  enabled: boolean;
  asn?: number | null;
  router_ip?: string | null;
  router_ip6?: string | null;
  listen: boolean;
  listen_range?: string | null;
  listen_range6?: string | null;
  peer_asn?: number | null;
  maximum_paths?: number | null;
  neighbors: BGPNeighbor[];
  announce_ranges: BGPAnnounceRange[];
  router_running: boolean;
  router_error?: string | null;
  frr_version?: string | null;
  sessions: BGPSession[];
  bfd?: BFDSpec | null;
  bfd_peers?: BFDPeer[];
  routes: BGPRoute[];
}

/** GET /groups/{id}/topology */
export interface TopologyMachine {
  kind: 'member' | 'node' | 'reservation' | string;
  name: string;
  vm_name?: string | null;
  vm_id?: number | null;
  role?: string | null;
  cluster?: string | null;
  ip?: string | null;
  ip6?: string | null;
  ipv6_only?: boolean; // IPv6-only OpenShift node: ip is null, ip6 is its only address
  mac?: string | null;
  fqdn?: string | null;
  state: string;
  bgp_state?: string | null;
  bfd_state?: string | null; // BFD session with the router (up / down), when BFD is on
  bgp_prefixes: string[];
  l2_announces: string[];
}

export interface TopologyVip {
  address: string;
  address6?: string | null; // dual stack cluster: the Service's IPv6 address
  kind: 'metallb-l2' | 'metallb-bgp' | 'bgp-route' | string;
  name?: string | null;
  hostname?: string | null;
  cluster?: string | null;
  via: string[];
}

export interface TopologyCluster {
  id: number;
  name: string;
  type: string;
  status: string;
  nodes: string[];
  api_url?: string | null;
  console_url?: string | null;
  apps_domain?: string | null;
  load_balancer_ports: number[];
  metallb_enabled: boolean;
  metallb_mode?: 'l2' | 'bgp' | null;
  metallb_pool?: string | null;
  service_ip?: string | null;
  service_ip6?: string | null; // dual stack: the demo Service's IPv6 address
  dual_stack?: boolean;
  service_hostname?: string | null;
  ip_family?: IpFamily;
}

export interface GroupTopology {
  id: number;
  name: string;
  cidr: string;
  ipv6_prefix?: string | null;
  domain: string;
  network_name: string;
  state: string;
  status: string;
  router: {
    name: string;
    vm_id?: number | null;
    state: string;
    lan_ip?: string | null;
    lan_ip6?: string | null;
    uplink_ip?: string | null;
    uplink_network?: string | null;
    tunnel_ip?: string | null;
    roles: string[];
    dhcp_range?: string | null;
    dns_records: number;
    dns_forwarders: string[];
    load_balancers: { name: string; port: number; backends: string[]; owner?: string | null }[];
    config_applied: boolean;
    // router cases (docs/router-cases.md)
    proxy_port?: number | null;
    dns_zones?: string[];
    network_mtu?: number;
    lan_mtu?: number;
    path_mtu?: number | null;
    drop_frag_needed?: boolean;
    clamp_mss?: boolean;
  };
  wireguard: {
    enabled: boolean;
    subnet?: string | null;
    subnet6?: string | null;
    router_ip?: string | null;
    router_ip6?: string | null;
    host_port?: number | null;
    listen_port?: number | null;
    endpoint?: string | null;
    relay_listening: boolean;
    client_allowed_ips: string[];
    peers: { name: string; ip?: string | null; ip6?: string | null; latest_handshake?: number | null; endpoint?: string | null }[];
  };
  bgp: BGPStatus;
  machines: TopologyMachine[];
  clusters: TopologyCluster[];
  vips: TopologyVip[];
  address_pools: { name: string; start: string; end: string; owner?: string | null }[];
  errors: string[];
}

/** A device allowed in through the router's WireGuard (only its public key is stored) */
export interface WireGuardPeer {
  name?: string | null;
  public_key: string;
  ip?: string | null; // tunnel address (assigned)
  endpoint?: string | null; // site-to-site peers only
  allowed_ips?: string[];
}

/** Remote access: wg0 on the router, relayed from the host's UDP host_port */
export interface WireGuardSpec {
  enabled?: boolean;
  listen_port?: number; // on the router
  host_port?: number | null; // assigned: UDP port on the host
  subnet?: string | null; // assigned tunnel subnet
  subnet6?: string | null; // assigned IPv6 tunnel /64 (groups with IPv6)
  public_key?: string | null; // the router's, read back from it
  peers?: WireGuardPeer[];
}

export interface WireGuardPeerInfo {
  name: string;
  public_key: string;
  ip?: string | null;
  ip6?: string | null;
  allowed_ips: string[];
  endpoint?: string | null;
  latest_handshake?: number | null; // epoch s, 0 = never
  rx_bytes?: number | null;
  tx_bytes?: number | null;
}

export interface WireGuardStatus {
  configured: boolean;
  enabled: boolean;
  listen_port?: number | null;
  host_port?: number | null;
  subnet?: string | null;
  subnet6?: string | null;
  router_tunnel_ip?: string | null;
  router_tunnel_ip6?: string | null;
  public_key?: string | null;
  endpoint_host: string;
  endpoint?: string | null;
  client_allowed_ips: string[];
  relay_listening: boolean;
  relay_error?: string | null;
  host_port_range: string; // WG_HOST_PORTS, e.g. 51820-51869
  firewall?: string | null; // ufw | firewalld: must let host_port/udp in
  router_running: boolean;
  router_error?: string | null;
  peers: WireGuardPeerInfo[];
}

export interface WireGuardPeerCreated {
  peer: WireGuardPeerInfo;
  config: string;
  filename: string;
  has_private_key: boolean;
  warning?: string | null;
}

export interface GroupSpec {
  name: string;
  cidr: string;
  domain?: string | null;
  uplink?: string | null;
  dhcp?: { start: string; end: string } | null;
  router?: RouterSpec;
  cloud_init?: GroupCloudInit;
  members: MemberSpec[];
  reservations?: ReservationSpec[];
  load_balancers?: LoadBalancerSpec[];
  owner?: string | null; // "cluster:<name>": created for that cluster, deleted with it
  dhcp_hosts?: GroupDHCPHost[];
  network?: GroupNetworkSpec;
  template?: TemplateRef | null; // set when created from a customer-case template
}

/** Dual stack (docs/ipv6.md): the group network also gets an IPv6 /64 */
export interface IPv6Spec {
  enabled?: boolean;
  prefix?: string | null; // assigned /64 (ULA of IPV6_ULA_POOL) when unset
  egress?: 'reject' | 'drop'; // IPv6 from the lab to outside it: fails at once, or hangs (dropped)
}

export interface GroupNetworkSpec {
  mtu?: number | null;
  ipv6?: IPv6Spec | null;
}

export interface GroupHostInfo {
  name: string;
  ip: string;
  ip6?: string | null;
  mac: string;
  owner?: string | null;
  fqdn?: string | null;
  vm_id?: number | null;
  state: string;
}

/** Static DHCP reservation of a non-member machine on the group network */
export interface GroupDHCPHost {
  mac: string;
  ip: string;
  hostname?: string | null; // also served as <hostname>.<domain>
}

export interface GroupMemberInfo {
  name: string;
  role: string;
  hostname?: string | null;
  fqdn?: string | null;
  ip?: string | null;
  ip6?: string | null; // dual stack groups
  mac?: string | null;
  vm_id?: number | null;
  vm_name?: string | null;
  vm_uuid?: string | null;
  state: string;
  image?: string | null;
  memory?: number | null;
  vcpu?: number | null;
}

export interface Group {
  id: number;
  name: string;
  cidr: string;
  domain: string;
  uplink?: string | null;
  status: 'creating' | 'ready' | 'updating' | 'error' | 'deleting' | 'missing' | string;
  state: 'running' | 'stopped' | 'partial' | string;
  error_message?: string | null;
  network_name: string;
  network_id?: number | null;
  router: GroupMemberInfo;
  members: GroupMemberInfo[];
  member_count: number;
  hosts: GroupHostInfo[]; // reserved hosts (cluster nodes)
  clusters: { id: number; name: string; type: string }[];
  config_applied: boolean;
  config_applied_at?: string | null;
  config_error?: string | null;
  spec: GroupSpec;
  created_at: string;
  updated_at: string;
}

export interface GroupLease {
  ip: string;
  mac: string; // "" for a DHCPv6 lease whose MAC is unknown
  family?: 'ipv4' | 'ipv6';
  duid?: string | null;
  iaid?: number | null;
  hostname?: string | null;
  expiry?: number | null;
  kind?: 'member' | 'reservation' | 'dynamic';
  member?: string | null;
  vm_name?: string | null; // VM with this MAC on the group network
  vm_running?: boolean;
}

export interface GroupDetail extends Group {
  router_uplink_ips: string[];
  leases: GroupLease[];
  proxy?: ProxyInfo | null; // egress mode proxy
}

export interface RouterConfig {
  flavour: string;
  user_data: string;
  network_config: string;
  files: Record<string, string>;
  apply_command: string;
  config_applied: boolean;
  config_applied_at?: string | null;
  config_error?: string | null;
}

export interface SriovCheck {
  id: string;
  label: string;
  status: 'ok' | 'warning' | 'error' | 'info';
  detail: string;
  fix?: string | null; // exact command when there is one
}

export interface SriovVF {
  index: number;
  pci?: string | null;
  driver?: string | null; // igbvf, iavf, mlx5_core, vfio-pci (passed through), ...
  netdev?: string | null;
  in_use: boolean; // bound to vfio-pci: passed through to a VM
  iommu_group?: number | null;
  group_others: string[]; // other devices in its IOMMU group (non-empty = can't be passed through)
  mac?: string | null;
  vlan?: number | null;
  spoofchk?: boolean | null;
  trust?: boolean | null;
  link_state?: string | null;
}

export interface SriovPF {
  name: string;
  pci?: string | null;
  driver?: string | null;
  vendor_id?: string | null;
  device_id?: string | null;
  vf_device_id?: string | null;
  total_vfs: number; // firmware limit (0 = SR-IOV off in the NIC firmware)
  num_vfs: number;
  operstate?: string | null;
  carrier: boolean;
  persistent: boolean; // VF count + options restored at boot (vm-manager-sriov.service)
  persisted_num_vfs?: number | null;
  trust?: boolean | null; // VF options applied to every VF (null = never set from the app)
  spoofchk?: boolean | null;
  vfs: SriovVF[];
  checks: SriovCheck[];
}

export interface SriovStatus {
  iommu: { enabled: boolean; groups: number; message?: string | null };
  checks: SriovCheck[];
  pfs: SriovPF[];
  helper_version?: number | null;
}

export interface SriovPFUpdate {
  num_vfs?: number;
  trust?: boolean;
  spoofchk?: boolean;
  persistent?: boolean;
}

// Authentication (backend schemas/auth.py)
export type AuthRole = 'admin' | 'viewer';

export interface AuthUser {
  name: string;
  role: AuthRole;
  via: 'session' | 'token' | 'disabled';
}

export interface AuthStatus {
  enabled: boolean;
  user: AuthUser | null;
  admin_groups: string[];
  viewer_groups: string[];
}

export interface ApiToken {
  id: number;
  username: string;
  name: string;
  prefix: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  last_used_ip: string | null;
}

export interface ApiTokenCreated extends ApiToken {
  token: string;
}

// Customer-case templates (docs/templates.md)

export interface TemplateRef {
  id: string;
  title?: string | null;
  case?: string | null;
  params: Record<string, unknown>;
  guide?: string | null;
  created_at?: string | null;
}

export type TemplateParamType = 'string' | 'int' | 'bool' | 'choice' | 'cloud_image' | 'cidr';

export interface TemplateParam {
  name: string;
  label?: string | null;
  type: TemplateParamType;
  required: boolean;
  default?: unknown;
  help?: string | null;
  pattern?: string | null;
  choices: unknown[];
  min?: number | null;
  max?: number | null;
}

export interface TemplateResources {
  vcpus: number;
  memory_mb: number;
  disk_gb: number;
}

export interface TemplateInfo {
  id: string;
  title: string;
  summary: string;
  tags: string[];
  requires: string[];
  resources: TemplateResources;
  params: TemplateParam[];
  heavy: boolean;
  has_cluster: boolean;
  cluster_type?: string | null;
  custom: boolean;
  author?: string | null;
}

export interface TemplateDetail extends TemplateInfo {
  name: string;
  group: Record<string, unknown>;
  cluster?: Record<string, unknown> | null;
  guide: string;
  yaml: string;
}

export interface TemplateList {
  templates: TemplateInfo[];
  errors: { file: string; error: string }[];
}

export interface TemplateEstimate {
  vcpus: number;
  memory_mb: number;
  disk_gb: number;
  host_memory_free_mb?: number | null;
  fits: boolean;
  detail: string[];
}

export interface TemplateRender {
  ok: boolean;
  params: Record<string, unknown>;
  group?: GroupSpec | null;
  cluster?: Record<string, unknown> | null;
  yaml: string;
  guide: string;
  hcl: string;
  errors: string[];
  warnings: string[];
  estimate: TemplateEstimate | Record<string, never>;
}

export interface TemplateCreated {
  group_id: number;
  group_name: string;
  task_id: number;
  cluster_task_id?: number | null;
}

export interface TemplateSave {
  group_id: number;
  id: string;
  title: string;
  summary?: string;
  tags?: string[];
  guide?: string | null;
}

// Version and updates from GitHub releases (GET /hosts/update, docs/updates.md)
export interface UpdateRelease {
  version: string;
  tag?: string | null;
  notes: string;
  url?: string | null;
  published_at?: string | null;
  prerelease: boolean;
}

export interface UpdateStatus {
  version: string; // running
  mode: 'release' | 'checkout';
  channel: 'stable' | 'nightly';
  repo: string;
  check_enabled: boolean;
  latest: UpdateRelease | null;
  available: boolean;
  error: string | null;
  checked_at: number | null;
  can_update: boolean; // release install: the Update now button works
  updating: boolean;
  command: string; // how to update by hand
  log: string;
}

// Bare-metal hosts (physical servers driven through their BMC / Redfish)
export interface BareMetalHostNicInfo {
  id?: string;
  mac: string;
  link?: string | null;
  speed_mbps?: number | null;
  ipv4: string[];
}

export interface BareMetalInventory {
  manufacturer?: string | null;
  model?: string | null;
  serial?: string | null;
  power_state?: string | null;
  health?: string | null;
  bios_version?: string | null;
  memory_gib?: number | null;
  cpu_count?: number | null;
  cpu_model?: string | null;
  boot_override?: string | null;
  nics?: BareMetalHostNicInfo[];
}

export interface BareMetalHost {
  id: number;
  name: string;
  bmc_address: string;
  bmc_username: string;
  boot_mac?: string | null;
  inventory?: BareMetalInventory | null;
  status: string; // available | provisioning | provisioned | error
  status_message?: string | null;
  cluster_name?: string | null;
  created_at: string;
  updated_at: string;
}

export interface BareMetalHostCreate {
  name: string;
  bmc_address: string;
  bmc_username: string;
  bmc_password: string;
  boot_mac?: string | null;
}

export interface BareMetalHostUpdate {
  bmc_address?: string;
  bmc_username?: string;
  bmc_password?: string;
  boot_mac?: string | null;
}

export interface IronicImageProxyStatus {
  enabled: boolean;
  configured: boolean;
  listen_ip?: string | null;
  backend_ip?: string | null;
  port: number;
  sources: string[];
}

export interface IronicImageProxyConfig {
  listen_ip: string;
  backend_ip: string;
  sources: string[];
}

export interface BareMetalLinuxInstall {
  name: string;
  iso_name: string;
  target_disk?: string;
  admin_username?: string;
  ssh_authorized_key: string;
  repo_url?: string;
}

export interface BareMetalInstallStatus {
  id: number;
  host_id: number;
  name: string;
  target_disk: string;
  status: string;
  status_message?: string | null;
  created_at: string;
  updated_at: string;
}

// Host DNS resolver (dnsmasq) status — resolves api/*.apps of groupless/bare-metal OpenShift clusters
export interface HostDnsZone {
  cluster: string;
  zone: string;
  ip: string | null;
  apps_ip?: string | null; // *.apps target (a multi-node spoke's ingress VIP); defaults to ip
}

// A user-managed custom record on the host resolver: an A record (name -> ip) or an alias (name -> cname)
export interface HostDnsRecord {
  name: string;
  ip: string | null;
  cname: string | null;
  type: 'A' | 'CNAME';
}

export interface HostDnsRecordCreate {
  name: string;
  ip?: string;
  cname?: string;
}

export interface HostDnsStatus {
  enabled: boolean;
  installed: boolean;
  running: boolean;
  host_ip: string | null;
  upstreams: string[];
  zones: HostDnsZone[];
  records: HostDnsRecord[];
}

/** OpenShift ClusterVersion in plain words (GET /clusters/{id}/upgrades) */
export interface UpgradeRisk { name?: string | null; message?: string | null; url?: string | null }
export interface ConditionalUpdate {
  version: string;
  recommended?: boolean | null; // null: risks not evaluated yet
  reason?: string | null;
  message?: string | null;
  risks: UpgradeRisk[];
}
export interface ClusterUpgrades {
  cluster_id: number;
  version?: string | null;
  disconnected: boolean;
  reachable: boolean;
  error?: string | null;
  task_running: boolean;
  task_id?: number | null;
  upgrade?: { target?: string; from?: string; state?: string; started?: string; completed?: string; message?: string | null } | null;
  current?: string | null;
  desired?: string | null;
  channel?: string | null;
  channels: string[];
  updating: boolean;
  progress?: number | null;
  message?: string | null;
  failing?: string | null;
  upgradeable: boolean;
  upgradeable_message?: string | null;
  retrieved: boolean;
  retrieved_message?: string | null;
  available: string[];
  conditional: ConditionalUpdate[];
  history: { version?: string | null; state?: string | null; started?: string | null; completed?: string | null }[];
  operators_total: number;
  operators_updated: number;
  operators_pending: string[];
}

// Snapshots (backend/app/schemas/snapshot.py, docs/snapshots.md)

export interface SnapshotCreate {
  name: string;
  description?: string | null;
}

export interface VMSnapshot {
  name: string;
  description?: string | null;
  created?: string | null;
  state?: string | null; // running, paused (group snapshot), shutoff
  memory: boolean;
  parent?: string | null;
  current: boolean;
}

export interface VMSnapshotList {
  snapshots: VMSnapshot[];
  supported: boolean;
  reasons: string[];
}

export interface GroupSnapshot {
  name: string;
  description?: string | null;
  created?: string | null;
  vms: { vm: string; state?: string | null; memory: boolean }[];
  revertable: boolean;
  problem?: string | null;
}

export interface GroupSnapshotList {
  snapshots: GroupSnapshot[];
  vms: string[];
  supported: boolean;
  reasons: string[];
}
