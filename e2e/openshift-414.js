// OpenShift 4.14 (oldest minor offered, docs/openshift.md "Versions"):
//  - API: stable-4.14 / stable-4.15 offered; plain-words refusals of what needs a newer release (disconnected < 4.16,
//    ODF lean profile < 4.15)
//  - UI: create dialog on stable-4.14 + Disconnected shows the refusal and keeps Create disabled
//  - a single-node OpenShift 4.14 with LVMS: ready, ClusterVersion 4.14.x, day-0 MachineConfig 99-master-vmm-qemu-ga,
//    lvms add-on done, lvms-vg1 default StorageClass, PVC bound, Updates card data (GET /upgrades)
//  - deleted unless KEEP=1
//
// Env: BASE_URL, CHROME_PATH, PREFIX (default e2e-x414), CHANNEL (default stable-4.14), VERSION, REUSE=1, KEEP=1.
// Budget: SNO 16 GiB / 8 vCPU + router. Fresh run: ~1 h 15 (binaries + base ISO + install + LVMS).
const { chromium } = require('./auth');
const L = require('./lib-router');
const { log, waitFor, api, post } = L;

const BASE = L.BASE;
const CHROME = process.env.CHROME_PATH || '/usr/bin/google-chrome-stable';
const NAME = process.env.PREFIX || 'e2e-x414';
const CHANNEL = process.env.CHANNEL || 'stable-4.14';
process.chdir(require('path').join(__dirname, 'screenshots'));

async function mcp(name, args) {
  const r = await fetch(`${BASE}/api/mcp`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
    body: JSON.stringify({ jsonrpc: '2.0', id: Date.now(), method: 'tools/call', params: { name, arguments: args } }),
  });
  const res = await r.json();
  if (res.error) throw new Error(`${name}: ${res.error.message}`);
  const text = res.result.content[0].text;
  try { const j = JSON.parse(text); return j.stdout !== undefined ? j.stdout + (j.stderr || '') : text; } catch (e) { return text; }
}
const oc = (args, stdin) => mcp('oc', { cluster: NAME, args, ...(stdin ? { stdin } : {}) });

async function refused(pathName, body, re, label) {
  const r = await fetch(`${BASE}/api/v1${pathName}`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  const text = JSON.stringify(await r.json().catch(() => ({})));
  if (r.ok || r.status >= 500 || !re.test(text)) throw new Error(`${label}: expected a refusal matching ${re}, got ${r.status} ${text.slice(0, 300)}`);
  log(`refused (${label}): ${text.slice(0, 200)}`);
}

(async () => {
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  let failed = false;
  let id = null;
  try {
    // 1. channels
    const channels = await api('/openshift/channels');
    for (const ch of ['stable-4.14', 'stable-4.15']) {
      if (!channels.some((c) => c.name === ch)) throw new Error(`${ch} not offered: ${channels.map((c) => c.name).join(' ')}`);
    }
    const versions = await api(`/openshift/versions?channel=${CHANNEL}`);
    const version = process.env.VERSION || versions[0].version;
    log(`${CHANNEL}: ${versions.length} releases, using ${version}`);

    // 2. refusals
    const base = { type: 'openshift', workers: 0, name: `${NAME}-x` };
    await refused('/clusters', { ...base, openshift: { channel: CHANNEL, version, disconnected: true } },
      /Not on OpenShift 4\.14: Disconnected installs need OpenShift 4\.16/, 'disconnected on 4.14');
    await refused('/clusters', { ...base, openshift: { channel: CHANNEL, version, topology: 'compact', storage: 'odf', odf_profile: 'lean' } },
      /lean.*needs OpenShift 4\.15/, 'ODF lean on 4.14');

    // 3. UI: the same refusal before submit
    await page.goto(`${BASE}/clusters`, { waitUntil: 'networkidle' });
    await page.getByRole('button', { name: /create cluster/i }).first().click();
    await page.locator('#cl-type').selectOption('openshift');
    await waitFor(async () => (await page.locator('#os-channel option').allInnerTexts()).some((t) => t.includes('4.14')), 60000, 'channels in the dialog');
    await page.locator('#os-channel').selectOption(CHANNEL);
    await page.locator('#os-disconnected').check({ force: true });
    await waitFor(async () => (await page.getByText('Disconnected installs need OpenShift 4.16 or later').count()) > 0, 10000, 'UI refusal');
    if (await page.getByRole('button', { name: 'Create', exact: true }).isEnabled()) throw new Error('Create enabled with a refused option');
    await page.screenshot({ path: 'openshift-414-refusal.png', fullPage: true });
    log('UI: disconnected on 4.14 refused before submit, Create disabled');
    await page.keyboard.press('Escape');

    // 4. SNO 4.14 + LVMS
    const existing = (await api('/clusters')).find((c) => c.name === NAME);
    if (process.env.REUSE) {
      if (!existing) throw new Error(`REUSE: ${NAME} must exist`);
      id = existing.id;
    } else {
      if (existing) throw new Error(`${NAME} exists: REUSE=1 or delete it`);
      const c = await post('/clusters', { type: 'openshift', workers: 0, name: NAME, ctlplane: { memory: 16384, vcpu: 8, disk_size: 120 },
        openshift: { channel: CHANNEL, version, topology: 'sno', storage: 'lvms' } });
      id = c.id;
      log(`SNO ${c.version} created (id ${id})`);
    }
    const c = await waitFor(async () => {
      const x = await api(`/clusters/${id}`);
      if (x.status === 'error') return { failed: x.status_message };
      return x.status === 'ready' ? x : null;
    }, 150 * 60000, 'cluster ready');
    if (c.failed) throw new Error(`install failed: ${c.failed}`);
    const cv = (await oc('get clusterversion version -o jsonpath={.status.desired.version}')).trim();
    if (!/^4\.14\.\d+$/.test(cv)) throw new Error(`ClusterVersion: ${cv}`);
    log(`ready, ClusterVersion ${cv}`);
    const mc = await oc('get machineconfig 99-master-vmm-qemu-ga -o name');
    if (!/99-master-vmm-qemu-ga/.test(mc)) throw new Error(`MachineConfig: ${mc}`);
    const addons = (c.spec.addons || []).map((a) => `${a.name}:${a.state}`).join(' ');
    if (!/lvms:done/.test(addons)) throw new Error(`LVMS add-on: ${addons}`);
    const sc = await oc('get storageclass lvms-vg1 -o yaml');
    if (!/is-default-class: "true"/.test(sc)) throw new Error(`lvms-vg1 default: ${sc.slice(0, 400)}`);
    const pvc = '{"apiVersion":"v1","kind":"PersistentVolumeClaim","metadata":{"name":"e2e-x414","namespace":"default"},"spec":{"accessModes":["ReadWriteOnce"],"resources":{"requests":{"storage":"1Gi"}}}}';
    const pod = '{"apiVersion":"v1","kind":"Pod","metadata":{"name":"e2e-x414","namespace":"default"},"spec":{"containers":[{"name":"c","image":"registry.access.redhat.com/ubi9/ubi-minimal","command":["sleep","3600"],"volumeMounts":[{"name":"d","mountPath":"/d"}]}],"volumes":[{"name":"d","persistentVolumeClaim":{"claimName":"e2e-x414"}}]}}';
    await oc('apply -f -', pvc);
    await oc('apply -f -', pod);
    await waitFor(async () => (await oc('get pvc e2e-x414 -n default -o jsonpath={.status.phase}')).trim() === 'Bound', 5 * 60000, 'PVC bound');
    log(`LVMS: add-on done, lvms-vg1 default, PVC bound (${addons})`);
    await oc('delete pod/e2e-x414 pvc/e2e-x414 -n default --wait=false');
    const up = await api(`/clusters/${id}/upgrades`);
    log(`upgrades: version ${up.version || up.current || JSON.stringify(up).slice(0, 120)}`);
    await page.goto(`${BASE}/clusters/${id}`, { waitUntil: 'networkidle' });
    await page.waitForTimeout(2000);
    await page.screenshot({ path: 'openshift-414-cluster.png', fullPage: true });
    log('OK');
  } catch (e) {
    failed = true;
    log(`FAILED: ${e.stack || e.message}`);
    await page.screenshot({ path: 'openshift-414-failure.png', fullPage: true }).catch(() => {});
  } finally {
    if (id && !process.env.KEEP && !failed) {
      await api(`/clusters/${id}`, { method: 'DELETE' }).catch(() => {});
      await waitFor(async () => !(await api('/clusters')).some((x) => x.id === id), 20 * 60000, 'deleted').catch(() => {});
      log('cluster deleted');
    }
    await browser.close();
    process.exit(failed ? 1 : 0);
  }
})();
