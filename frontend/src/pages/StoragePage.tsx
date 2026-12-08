import React, { useEffect, useRef, useState } from 'react';
import {
  Alert,
  AlertActionCloseButton,
  Button,
  Checkbox,
  Form,
  FormGroup,
  FormHelperText,
  FormSelect,
  FormSelectOption,
  HelperText,
  HelperTextItem,
  Modal,
  ModalVariant,
  PageSection,
  Progress,
  Radio,
  ProgressSize,
  Tab,
  Tabs,
  TabTitleText,
  TextInput,
  Toolbar,
  ToolbarContent,
  ToolbarItem,
} from '@patternfly/react-core';
import { ActionsColumn, Table, Tbody, Td, Th, Thead, Tr } from '@patternfly/react-table';
import { CloudImage, CloudImageDistribution, RhelCredentialsIn, RhelStatus, StoragePool, Volume } from '../types';
import { rhelApi, storageApi } from '../services/api';
import { usePolling } from '../hooks/usePolling';
import { useLiveEvents } from '../hooks/useEvents';
import { errorText, formatBytes } from '../utils/format';
import { PageHeader } from '../components/common/PageHeader';
import { StatusLabel } from '../components/common/StatusLabel';
import { ConfirmModal } from '../components/common/ConfirmModal';

interface Confirm {
  title: string;
  body: string;
  action: () => Promise<unknown>;
}

const usage = (pool: StoragePool) => (pool.capacity ? Math.round((pool.allocation / pool.capacity) * 100) : 0);

// Modals

const CreatePoolModal: React.FC<{ isOpen: boolean; onClose: () => void; onDone: () => void }> = ({ isOpen, onClose, onDone }) => {
  const [name, setName] = useState('');
  const [path, setPath] = useState('');
  const [autostart, setAutostart] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setBusy(true);
    try {
      await storageApi.createPool({ name, path: path || `/var/lib/libvirt/${name}`, autostart });
      setName('');
      setPath('');
      onDone();
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal variant={ModalVariant.small} title="Create storage pool" isOpen={isOpen} onClose={onClose}
      actions={[
        <Button key="ok" onClick={submit} isDisabled={!name || busy} isLoading={busy}>Create</Button>,
        <Button key="cancel" variant="link" onClick={onClose}>Cancel</Button>,
      ]}>
      <Form onSubmit={(e) => { e.preventDefault(); submit(); }}>
        {error && <Alert variant="danger" isInline title={error} />}
        <FormGroup label="Name" isRequired fieldId="pool-name">
          <TextInput id="pool-name" value={name} onChange={(_e, v) => setName(v)} />
        </FormGroup>
        <FormGroup label="Directory" fieldId="pool-path">
          <TextInput id="pool-path" value={path} placeholder={`/var/lib/libvirt/${name || '<name>'}`} onChange={(_e, v) => setPath(v)} />
          <FormHelperText><HelperText><HelperTextItem>Created if it doesn't exist.</HelperTextItem></HelperText></FormHelperText>
        </FormGroup>
        <Checkbox id="pool-autostart" label="Autostart" isChecked={autostart} onChange={(_e, v) => setAutostart(v)} />
      </Form>
    </Modal>
  );
};

const CreateVolumeModal: React.FC<{ pools: StoragePool[]; isOpen: boolean; onClose: () => void; onDone: () => void }> = ({
  pools, isOpen, onClose, onDone,
}) => {
  const active = pools.filter((p) => p.state === 'active');
  const [poolId, setPoolId] = useState('');
  const [name, setName] = useState('');
  const [sizeGiB, setSizeGiB] = useState('20');
  const [format, setFormat] = useState('qcow2');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (isOpen && !poolId && active[0]) setPoolId(String(active[0].id));
  }, [isOpen, poolId, active]);

  const submit = async () => {
    setBusy(true);
    try {
      const fullName = name.includes('.') ? name : `${name}.${format}`;
      await storageApi.createVolume(Number(poolId), { name: fullName, format, capacity: Number(sizeGiB) * 1024 ** 3 });
      setName('');
      onDone();
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal variant={ModalVariant.small} title="Create volume" isOpen={isOpen} onClose={onClose}
      actions={[
        <Button key="ok" onClick={submit} isDisabled={!name || !poolId || !(Number(sizeGiB) > 0) || busy} isLoading={busy}>Create</Button>,
        <Button key="cancel" variant="link" onClick={onClose}>Cancel</Button>,
      ]}>
      <Form onSubmit={(e) => { e.preventDefault(); submit(); }}>
        {error && <Alert variant="danger" isInline title={error} />}
        <FormGroup label="Pool" fieldId="vol-pool">
          <FormSelect id="vol-pool" value={poolId} onChange={(_e, v) => setPoolId(v)}>
            {active.map((p) => <FormSelectOption key={p.id} value={String(p.id)} label={p.name} />)}
          </FormSelect>
        </FormGroup>
        <FormGroup label="Name" isRequired fieldId="vol-name">
          <TextInput id="vol-name" value={name} onChange={(_e, v) => setName(v)} />
        </FormGroup>
        <FormGroup label="Size (GiB)" isRequired fieldId="vol-size">
          <TextInput id="vol-size" type="number" min={1} value={sizeGiB} onChange={(_e, v) => setSizeGiB(v)} />
        </FormGroup>
        <FormGroup label="Format" fieldId="vol-format">
          <FormSelect id="vol-format" value={format} onChange={(_e, v) => setFormat(v)}>
            <FormSelectOption value="qcow2" label="qcow2 (thin, snapshots)" />
            <FormSelectOption value="raw" label="raw" />
          </FormSelect>
        </FormGroup>
      </Form>
    </Modal>
  );
};

const RhelAccountModal: React.FC<{ isOpen: boolean; onClose: () => void; onDone: (s: RhelStatus) => void }> = ({ isOpen, onClose, onDone }) => {
  const [status, setStatus] = useState<RhelStatus | null>(null);
  const [token, setToken] = useState('');
  const [method, setMethod] = useState<'activation_key' | 'password' | 'none'>('activation_key');
  const [orgId, setOrgId] = useState('');
  const [key, setKey] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    setToken(''); setKey(''); setPassword(''); setError(null); setInfo(null);
    rhelApi.status().then((s) => {
      setStatus(s);
      setMethod(s.registration ?? (s.offline_token ? 'none' : 'activation_key'));
      setOrgId(s.org_id ?? '');
      setUsername(s.username ?? '');
    }).catch((err) => setError(errorText(err)));
  }, [isOpen]);

  const save = async () => {
    // secrets left empty keep the stored value; switching method clears the other one
    const data: RhelCredentialsIn = {};
    if (token) data.offline_token = token;
    if (method === 'activation_key') {
      data.org_id = orgId;
      if (key) data.activation_key = key;
      data.username = null; data.password = null;
    } else if (method === 'password') {
      data.username = username;
      if (password) data.password = password;
      data.org_id = null; data.activation_key = null;
    } else {
      data.org_id = null; data.activation_key = null; data.username = null; data.password = null;
    }
    setBusy(true);
    try {
      const s = await rhelApi.setCredentials(data);
      setStatus(s);
      onDone(s);
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const check = async () => {
    setBusy(true); setError(null); setInfo(null);
    try {
      const r = await rhelApi.check();
      setInfo('Token works. Latest KVM guest images: ' + Object.entries(r.latest)
        .map(([major, v]) => `RHEL ${major}: ${v ?? 'none'}`).join(', '));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    try {
      const s = await rhelApi.deleteCredentials();
      onDone(s);
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const keyMissing = method === 'activation_key' && (!orgId || (!key && !status?.activation_key));
  const pwMissing = method === 'password' && (!username || (!password && !status?.password));

  return (
    <Modal variant={ModalVariant.medium} title="Red Hat account" isOpen={isOpen} onClose={onClose}
      description="Used to download RHEL KVM guest images and to register RHEL VMs at first boot. Stored on the host (0600), never shown again."
      actions={[
        <Button key="ok" onClick={save} isDisabled={busy || keyMissing || pwMissing} isLoading={busy}>Save</Button>,
        <Button key="check" variant="secondary" onClick={check} isDisabled={busy || !status?.offline_token}>Test token</Button>,
        <Button key="remove" variant="danger" onClick={remove} isDisabled={busy || !status || (!status.offline_token && !status.registration)}>Remove all</Button>,
        <Button key="cancel" variant="link" onClick={onClose}>Cancel</Button>,
      ]}>
      <Form onSubmit={(e) => { e.preventDefault(); save(); }}>
        {error && <Alert variant="danger" isInline title={error} />}
        {info && <Alert variant="success" isInline title={info} />}
        <FormGroup label="Offline API token" fieldId="rhel-token">
          <TextInput id="rhel-token" type="password" value={token} onChange={(_e, v) => setToken(v)}
            placeholder={status?.offline_token ? 'Set (leave empty to keep it)' : 'Paste the offline token'} />
          <FormHelperText><HelperText><HelperTextItem>
            Generate it at <a href="https://access.redhat.com/management/api" target="_blank" rel="noreferrer">access.redhat.com/management/api</a>.
            It expires after 30 days without use.
          </HelperTextItem></HelperText></FormHelperText>
        </FormGroup>
        <FormGroup role="radiogroup" isInline label="Register RHEL VMs with" fieldId="rhel-method">
          <Radio id="rhel-m-key" name="rhel-method" label="Activation key" isChecked={method === 'activation_key'} onChange={() => setMethod('activation_key')} />
          <Radio id="rhel-m-pw" name="rhel-method" label="Username / password" isChecked={method === 'password'} onChange={() => setMethod('password')} />
          <Radio id="rhel-m-none" name="rhel-method" label="Don't register" isChecked={method === 'none'} onChange={() => setMethod('none')} />
        </FormGroup>
        {method === 'activation_key' && (
          <>
            <FormGroup label="Organization ID" isRequired fieldId="rhel-org">
              <TextInput id="rhel-org" value={orgId} onChange={(_e, v) => setOrgId(v)} />
            </FormGroup>
            <FormGroup label="Activation key" isRequired fieldId="rhel-key">
              <TextInput id="rhel-key" type="password" value={key} onChange={(_e, v) => setKey(v)}
                placeholder={status?.activation_key ? 'Set (leave empty to keep it)' : ''} />
              <FormHelperText><HelperText><HelperTextItem>
                Both are on <a href="https://console.redhat.com/insights/connector/activation-keys" target="_blank" rel="noreferrer">console.redhat.com, Inventory, Activation Keys</a>.
              </HelperTextItem></HelperText></FormHelperText>
            </FormGroup>
          </>
        )}
        {method === 'password' && (
          <>
            <FormGroup label="Red Hat username" isRequired fieldId="rhel-user">
              <TextInput id="rhel-user" value={username} onChange={(_e, v) => setUsername(v)} />
            </FormGroup>
            <FormGroup label="Password" isRequired fieldId="rhel-pw">
              <TextInput id="rhel-pw" type="password" value={password} onChange={(_e, v) => setPassword(v)}
                placeholder={status?.password ? 'Set (leave empty to keep it)' : ''} />
              <FormHelperText><HelperText><HelperTextItem variant="warning">
                The password is written in each RHEL VM's cloud-init seed ISO. An activation key is safer.
              </HelperTextItem></HelperText></FormHelperText>
            </FormGroup>
          </>
        )}
      </Form>
    </Modal>
  );
};

const DownloadCloudImageModal: React.FC<{ isOpen: boolean; onClose: () => void; onDone: () => void; onAccount: () => void }> = ({ isOpen, onClose, onDone, onAccount }) => {
  const [distros, setDistros] = useState<CloudImageDistribution[]>([]);
  const [distro, setDistro] = useState('');
  const [version, setVersion] = useState('');
  const [custom, setCustom] = useState(false);
  const [customUrl, setCustomUrl] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rhel, setRhel] = useState<RhelStatus | null>(null);

  useEffect(() => {
    if (isOpen) rhelApi.status().then(setRhel).catch(() => setRhel(null));
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen || distros.length) return;
    storageApi.cloudImageDistributions().then((d) => {
      setDistros(d);
      setDistro(d[0]?.name ?? '');
      setVersion(d[0]?.versions[0]?.version ?? '');
    }).catch((err) => setError(errorText(err)));
  }, [isOpen, distros.length]);

  const current = distros.find((d) => d.name === distro);
  const needsToken = !custom && current?.requires === 'rhel_token' && !rhel?.offline_token;
  const isRhel = !custom && distro === 'rhel';

  const submit = async () => {
    setBusy(true);
    try {
      await storageApi.downloadCloudImage({ distribution: distro, version, url: custom ? customUrl : undefined });
      onDone();
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal variant={ModalVariant.small} title="Download cloud image" isOpen={isOpen} onClose={onClose}
      actions={[
        <Button key="ok" onClick={submit} isDisabled={!distro || !version || (custom && !customUrl) || needsToken || busy} isLoading={busy}>Download</Button>,
        <Button key="cancel" variant="link" onClick={onClose}>Cancel</Button>,
      ]}>
      <Form onSubmit={(e) => { e.preventDefault(); submit(); }}>
        {error && <Alert variant="danger" isInline title={error} />}
        <Checkbox id="ci-custom" label="Custom URL (any qcow2 cloud image with cloud-init)" isChecked={custom} onChange={(_e, v) => {
          setCustom(v);
          if (v) { setDistro(''); setVersion(''); } else if (distros[0]) { setDistro(distros[0].name); setVersion(distros[0].versions[0].version); }
        }} />
        {custom ? (
          <>
            <FormGroup label="URL" isRequired fieldId="ci-url">
              <TextInput id="ci-url" value={customUrl} onChange={(_e, v) => setCustomUrl(v)} placeholder="https://…/image.qcow2" />
            </FormGroup>
            <FormGroup label="Distribution" isRequired fieldId="ci-distro-name">
              <TextInput id="ci-distro-name" value={distro} onChange={(_e, v) => setDistro(v)} placeholder="e.g. fedora" />
            </FormGroup>
            <FormGroup label="Version" isRequired fieldId="ci-version-name">
              <TextInput id="ci-version-name" value={version} onChange={(_e, v) => setVersion(v)} placeholder="e.g. 42" />
            </FormGroup>
          </>
        ) : (
          <>
            <FormGroup label="Distribution" fieldId="ci-distro">
              <FormSelect id="ci-distro" value={distro} onChange={(_e, v) => {
                setDistro(v);
                setVersion(distros.find((d) => d.name === v)?.versions[0]?.version ?? '');
              }}>
                {distros.map((d) => <FormSelectOption key={d.name} value={d.name} label={d.label} />)}
              </FormSelect>
            </FormGroup>
            <FormGroup label="Version" fieldId="ci-version">
              <FormSelect id="ci-version" value={current?.versions.some((v) => v.version === version) ? version : '_release'}
                onChange={(_e, v) => setVersion(v === '_release' ? '' : v)}>
                {current?.versions.map((v) => <FormSelectOption key={v.version} value={v.version}
                  label={isRhel ? `RHEL ${v.version} (latest release)` : v.version} />)}
                {isRhel && <FormSelectOption value="_release" label="A specific release…" />}
              </FormSelect>
            </FormGroup>
            {isRhel && !current?.versions.some((v) => v.version === version) && (
              <FormGroup label="Release" isRequired fieldId="ci-rhel-release">
                <TextInput id="ci-rhel-release" value={version} onChange={(_e, v) => setVersion(v.trim())} placeholder="e.g. 9.4" />
              </FormGroup>
            )}
            {isRhel && (needsToken ? (
              <Alert variant="warning" isInline title="RHEL images need your Red Hat account"
                actionLinks={<Button variant="link" isInline onClick={onAccount}>Set up Red Hat account</Button>}>
                The app downloads the KVM guest image with an offline API token.
              </Alert>
            ) : (
              <Alert variant={rhel?.registration ? 'info' : 'warning'} isInline
                title={rhel?.registration ? 'VMs from this image register with Red Hat at first boot'
                  : 'No registration method set: RHEL VMs will boot without repositories (dnf fails)'}
                actionLinks={<Button variant="link" isInline onClick={onAccount}>Red Hat account</Button>} />
            ))}
          </>
        )}
      </Form>
    </Modal>
  );
};

const DownloadIsoModal: React.FC<{ isOpen: boolean; onClose: () => void; onDone: () => void }> = ({ isOpen, onClose, onDone }) => {
  const [url, setUrl] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setBusy(true);
    try {
      await storageApi.downloadIso(url);
      setUrl('');
      onDone();
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal variant={ModalVariant.small} title="Download ISO from URL" isOpen={isOpen} onClose={onClose}
      actions={[
        <Button key="ok" onClick={submit} isDisabled={!/^https?:\/\//.test(url) || busy} isLoading={busy}>Download</Button>,
        <Button key="cancel" variant="link" onClick={onClose}>Cancel</Button>,
      ]}>
      <Form onSubmit={(e) => { e.preventDefault(); submit(); }}>
        {error && <Alert variant="danger" isInline title={error} />}
        <FormGroup label="URL" isRequired fieldId="iso-url">
          <TextInput id="iso-url" value={url} onChange={(_e, v) => setUrl(v)} placeholder="https://…/installer.iso" />
          <FormHelperText><HelperText><HelperTextItem>Progress is shown on the Tasks page.</HelperTextItem></HelperText></FormHelperText>
        </FormGroup>
      </Form>
    </Modal>
  );
};

// Page

export const StoragePage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<string | number>('cloud');
  const pools = usePolling(storageApi.listPools, 10000);
  const volumes = usePolling(storageApi.listVolumes, 10000);
  const isos = usePolling(storageApi.listIsos, 10000);
  const images = usePolling(storageApi.listCloudImages, 30000);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [modal, setModal] = useState<'pool' | 'volume' | 'cloud' | 'iso' | 'rhel' | null>(null);
  const [uploading, setUploading] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const reloadAll = () => { pools.reload(); volumes.reload(); isos.reload(); images.reload(); };

  useLiveEvents(['pool', 'task', 'connection'], (event) => {
    if (event.kind === 'task' && event.status === 'running') {
      if (event.target_type === 'cloud_image') images.reload();  // download progress
      return;
    }
    reloadAll();
  });

  const run = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
      setError(null);
    } catch (err) {
      setError(errorText(err));
    }
    reloadAll();
  };

  const uploadIso = async (file: File) => {
    setUploading(true);
    setNotice(`Uploading ${file.name}…`);
    try {
      await storageApi.uploadIso(file);
      setNotice(`${file.name} uploaded`);
    } catch (err) {
      setNotice(null);
      setError(errorText(err));
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = '';
      reloadAll();
    }
  };

  const loadError = pools.error || volumes.error || isos.error || images.error;

  return (
    <>
      <PageHeader title="Storage" description="Storage pools, disk volumes, install ISOs and cloud images." />
      <PageSection>
        {(error || loadError) && (
          <Alert variant="danger" isInline title={error || loadError} style={{ marginBottom: 16 }}
            actionClose={error ? <AlertActionCloseButton onClose={() => setError(null)} /> : undefined} />
        )}
        {notice && (
          <Alert variant="info" isInline title={notice} style={{ marginBottom: 16 }}
            actionClose={!uploading ? <AlertActionCloseButton onClose={() => setNotice(null)} /> : undefined} />
        )}

        <Tabs activeKey={activeTab} onSelect={(_e, key) => setActiveTab(key)} mountOnEnter>
          <Tab eventKey="cloud" title={<TabTitleText>Cloud images</TabTitleText>}>
            <Toolbar>
              <ToolbarContent>
                <ToolbarItem><Button onClick={() => setModal('cloud')}>Download cloud image</Button></ToolbarItem>
                <ToolbarItem><Button variant="secondary" onClick={() => setModal('rhel')}>Red Hat account</Button></ToolbarItem>
              </ToolbarContent>
            </Toolbar>
            <Table aria-label="Cloud images" variant="compact">
              <Thead><Tr><Th>Distribution</Th><Th>Version</Th><Th>Status</Th><Th>Size</Th><Th>Volume</Th><Th screenReaderText="Actions" /></Tr></Thead>
              <Tbody>
                {images.data?.map((img: CloudImage) => (
                  <Tr key={img.id}>
                    <Td>{img.distribution}</Td>
                    <Td>{img.version}</Td>
                    <Td>
                      {img.status === 'downloading'
                        ? <Progress value={img.download_progress} size={ProgressSize.sm} aria-label="Download progress" style={{ minWidth: 160 }} />
                        : <StatusLabel status={img.status} />}
                    </Td>
                    <Td>{img.size ? formatBytes(img.size) : '—'}</Td>
                    <Td>{img.path || img.name}</Td>
                    <Td isActionCell>
                      <ActionsColumn items={[{
                        title: 'Delete',
                        isDisabled: img.status === 'downloading',
                        onClick: () => setConfirm({
                          title: `Delete ${img.distribution} ${img.version}?`,
                          body: 'VMs already created from this image keep working: they have their own copy.',
                          action: () => storageApi.deleteCloudImage(img.id),
                        }),
                      }]} />
                    </Td>
                  </Tr>
                ))}
                {images.data?.length === 0 && <Tr><Td colSpan={6}>No cloud images yet. Download one to create VMs in seconds.</Td></Tr>}
              </Tbody>
            </Table>
          </Tab>

          <Tab eventKey="isos" title={<TabTitleText>ISOs</TabTitleText>}>
            <Toolbar>
              <ToolbarContent>
                <ToolbarItem>
                  <Button onClick={() => fileInput.current?.click()} isLoading={uploading} isDisabled={uploading}>Upload ISO</Button>
                  <input ref={fileInput} type="file" accept=".iso" hidden
                    onChange={(e) => e.target.files?.[0] && uploadIso(e.target.files[0])} />
                </ToolbarItem>
                <ToolbarItem><Button variant="secondary" onClick={() => setModal('iso')}>Download from URL</Button></ToolbarItem>
              </ToolbarContent>
            </Toolbar>
            <Table aria-label="ISO images" variant="compact">
              <Thead><Tr><Th>Name</Th><Th>Pool</Th><Th>Size</Th><Th>Path</Th></Tr></Thead>
              <Tbody>
                {isos.data?.map((iso) => (
                  <Tr key={iso.path}>
                    <Td>{iso.name}</Td><Td>{iso.pool_name}</Td><Td>{formatBytes(iso.size)}</Td><Td>{iso.path}</Td>
                  </Tr>
                ))}
                {isos.data?.length === 0 && <Tr><Td colSpan={4}>No ISOs. Any .iso volume in an active pool shows up here.</Td></Tr>}
              </Tbody>
            </Table>
          </Tab>

          <Tab eventKey="pools" title={<TabTitleText>Pools</TabTitleText>}>
            <Toolbar>
              <ToolbarContent>
                <ToolbarItem><Button onClick={() => setModal('pool')}>Create pool</Button></ToolbarItem>
              </ToolbarContent>
            </Toolbar>
            <Table aria-label="Storage pools" variant="compact">
              <Thead><Tr><Th>Name</Th><Th>State</Th><Th>Path</Th><Th>Usage</Th><Th>Free</Th><Th>Autostart</Th><Th screenReaderText="Actions" /></Tr></Thead>
              <Tbody>
                {pools.data?.map((pool) => (
                  <Tr key={pool.id}>
                    <Td>{pool.name}</Td>
                    <Td><StatusLabel status={pool.state} /></Td>
                    <Td>{pool.path || '—'}</Td>
                    <Td>
                      {pool.state === 'active'
                        ? <Progress value={usage(pool)} size={ProgressSize.sm} aria-label="Usage"
                            label={`${formatBytes(pool.allocation)} / ${formatBytes(pool.capacity)}`} style={{ minWidth: 200 }} />
                        : '—'}
                    </Td>
                    <Td>{pool.state === 'active' ? formatBytes(pool.available) : '—'}</Td>
                    <Td>{pool.autostart ? 'Yes' : 'No'}</Td>
                    <Td isActionCell>
                      <ActionsColumn items={[
                        pool.state === 'active'
                          ? { title: 'Stop', onClick: () => run(() => storageApi.stopPool(pool.id)) }
                          : { title: 'Start', onClick: () => run(() => storageApi.startPool(pool.id)) },
                        {
                          title: 'Remove',
                          onClick: () => setConfirm({
                            title: `Remove pool ${pool.name}?`,
                            body: 'The pool is removed from libvirt. Files in its directory are kept on disk.',
                            action: () => storageApi.deletePool(pool.id),
                          }),
                        },
                      ]} />
                    </Td>
                  </Tr>
                ))}
                {pools.data?.length === 0 && <Tr><Td colSpan={7}>No storage pools. The "default" pool is created automatically with the first VM.</Td></Tr>}
              </Tbody>
            </Table>
          </Tab>

          <Tab eventKey="volumes" title={<TabTitleText>Volumes</TabTitleText>}>
            <Toolbar>
              <ToolbarContent>
                <ToolbarItem><Button onClick={() => setModal('volume')} isDisabled={!pools.data?.some((p) => p.state === 'active')}>Create volume</Button></ToolbarItem>
              </ToolbarContent>
            </Toolbar>
            <Table aria-label="Volumes" variant="compact">
              <Thead><Tr><Th>Name</Th><Th>Pool</Th><Th>Format</Th><Th>Capacity</Th><Th>Allocated</Th><Th>Path</Th><Th screenReaderText="Actions" /></Tr></Thead>
              <Tbody>
                {volumes.data?.map((vol: Volume) => (
                  <Tr key={vol.id}>
                    <Td>{vol.name}</Td>
                    <Td>{vol.pool_name}</Td>
                    <Td>{vol.format || vol.type}</Td>
                    <Td>{formatBytes(vol.capacity)}</Td>
                    <Td>{formatBytes(vol.allocation)}</Td>
                    <Td>{vol.path}</Td>
                    <Td isActionCell>
                      <ActionsColumn items={[{
                        title: 'Delete',
                        onClick: () => setConfirm({
                          title: `Delete volume ${vol.name}?`,
                          body: 'Its data is permanently lost. Make sure no VM uses it.',
                          action: () => storageApi.deleteVolume(vol.id),
                        }),
                      }]} />
                    </Td>
                  </Tr>
                ))}
                {volumes.data?.length === 0 && <Tr><Td colSpan={7}>No volumes.</Td></Tr>}
              </Tbody>
            </Table>
          </Tab>
        </Tabs>
      </PageSection>

      <CreatePoolModal isOpen={modal === 'pool'} onClose={() => setModal(null)} onDone={reloadAll} />
      <CreateVolumeModal pools={pools.data || []} isOpen={modal === 'volume'} onClose={() => setModal(null)} onDone={reloadAll} />
      <DownloadCloudImageModal isOpen={modal === 'cloud'} onClose={() => setModal(null)} onDone={reloadAll}
        onAccount={() => setModal('rhel')} />
      <RhelAccountModal isOpen={modal === 'rhel'} onClose={() => setModal(null)}
        onDone={(s) => setNotice(s.offline_token || s.registration ? 'Red Hat account saved' : 'Red Hat account removed')} />
      <DownloadIsoModal isOpen={modal === 'iso'} onClose={() => setModal(null)} onDone={() => setNotice('Download started: see the Tasks page')} />

      <ConfirmModal
        title={confirm?.title || ''}
        isOpen={!!confirm}
        confirmLabel="Delete"
        onConfirm={() => run(confirm!.action)}
        onClose={() => setConfirm(null)}
      >
        {confirm?.body}
      </ConfirmModal>
    </>
  );
};
