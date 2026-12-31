import { useEffect, useRef, useState } from 'react';
import { Check, Copy, KeyRound, Plus, X } from 'lucide-react';
import { request } from './api';
import { FormError } from './auth-page';

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });

function formatDate(value, fallback) {
  return value ? <time dateTime={value}>{dateFormat.format(new Date(value))}</time> : fallback;
}

function KeyDialog({ mode, pending, error, created, onClose, onCreate, onRevoke }) {
  const dialogRef = useRef(null);
  const secretRef = useRef(null);
  const copyButton = useRef(null);
  const [copyState, setCopyState] = useState(null);
  const removing = mode.type === 'revoke';

  useEffect(() => {
    if (!dialogRef.current.open) dialogRef.current.showModal();
  }, []);

  useEffect(() => {
    if (created) copyButton.current?.focus();
  }, [created]);

  async function copyKey() {
    try {
      await navigator.clipboard.writeText(created.key);
      setCopyState('copied');
    } catch {
      secretRef.current.select();
      setCopyState('manual');
    }
  }

  function close() {
    dialogRef.current.close();
  }

  function submit(event) {
    event.preventDefault();
    if (removing) onRevoke(mode.key);
    else onCreate(new FormData(event.currentTarget).get('name').trim());
  }

  return (
    <dialog className="key-dialog" ref={dialogRef} aria-labelledby="key-dialog-title" onClose={onClose} onCancel={(event) => { if (pending) event.preventDefault(); }}>
      <button type="button" className="icon-button dialog-close" aria-label="Close" onClick={close} disabled={pending}><X size={20} aria-hidden="true" /></button>
      <h2 id="key-dialog-title">{created ? 'Copy your API key' : removing ? 'Revoke API key?' : 'Create API key'}</h2>
      {created ? (
        <>
          <p>Save this key in your backend or as <code>FRAUD_API_KEY</code>. The full key is available only in this window.</p>
          <label htmlFor="issued-key">API key</label>
          <div className="key-secret">
            <input id="issued-key" ref={secretRef} value={created.key} autoComplete="off" spellCheck={false} readOnly />
            <button type="button" className="secondary" ref={copyButton} onClick={copyKey}>
              {copyState === 'copied' ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
              {copyState === 'copied' ? 'Copied' : 'Copy key'}
            </button>
          </div>
          <div className="key-copy-status" role="status">{copyState === 'manual' ? 'The key is selected. Copy it using your keyboard or browser menu.' : copyState === 'copied' ? 'Copied to clipboard.' : ''}</div>
          <div className="dialog-actions"><button className="primary" type="button" onClick={close}>Done</button></div>
        </>
      ) : (
        <form onSubmit={submit}>
          {removing ? <p>Requests using <strong>{mode.key.name}</strong> will stop working immediately. You can create a replacement key at any time.</p> : (
            <><p>Give the key a name that identifies the service using it.</p><label htmlFor="key-name">Key name</label><input id="key-name" name="name" placeholder="Billing backend" maxLength={80} pattern=".*\S.*" autoFocus required /></>
          )}
          <FormError error={error} />
          <div className="dialog-actions">
            <button className="secondary" type="button" onClick={close} disabled={pending}>Cancel</button>
            <button className={removing ? 'danger' : 'primary'} type="submit" disabled={pending}>{removing ? pending ? 'Revoking…' : 'Revoke key' : pending ? 'Creating…' : 'Create key'}</button>
          </div>
        </form>
      )}
    </dialog>
  );
}

export function KeysPage({ onSessionExpired }) {
  const heading = useRef(null);
  const [keys, setKeys] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [reload, setReload] = useState(0);
  const [dialog, setDialog] = useState(null);
  const [pending, setPending] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [created, setCreated] = useState(null);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    request('/auth/keys', { signal: controller.signal }).then(setKeys).catch((error) => {
      if (controller.signal.aborted) return;
      if (error.status === 401) onSessionExpired();
      else setLoadError(error);
    });
    return () => controller.abort();
  }, [onSessionExpired, reload]);

  function openDialog(mode) {
    setActionError(null);
    setNotice('');
    setDialog(mode);
  }

  function closeDialog() {
    setCreated(null);
    setDialog(null);
    heading.current?.focus();
  }

  async function changeKey(operation) {
    setPending(true);
    setActionError(null);
    try {
      await operation();
    } catch (error) {
      if (error.status === 401) onSessionExpired();
      else setActionError(error);
    } finally {
      setPending(false);
    }
  }

  function createKey(name) {
    return changeKey(async () => {
      const { key, ...summary } = await request('/auth/keys', { method: 'POST', body: { name } });
      setKeys((previous) => [summary, ...previous]);
      setCreated({ key });
    });
  }

  function revokeKey(key) {
    return changeKey(async () => {
      await request(`/auth/keys/${key.id}`, { method: 'DELETE' });
      setKeys((previous) => previous.map((entry) => entry.id === key.id ? { ...entry, revoked_at: new Date().toISOString() } : entry));
      setNotice(`Revoked ${key.name}.`);
      closeDialog();
    });
  }

  const createButton = () => openDialog({ type: 'create' });

  return (
    <>
      <div className="keys-heading">
        <div><h1 ref={heading} tabIndex={-1}>API keys</h1><p className="intro">Manage the credentials your services use to score transactions.</p></div>
        {keys?.length > 0 && <button className="primary key-create" onClick={createButton}><Plus size={18} aria-hidden="true" /> Create API key</button>}
      </div>
      <div className="key-notice" role="status">{notice}</div>
      {loadError ? (
        <div className="key-state"><FormError error={loadError} /><button className="secondary" onClick={() => { setLoadError(null); setReload(reload + 1); }}>Try again</button></div>
      ) : keys === null ? <div className="key-state" role="status">Loading API keys…</div> : keys.length === 0 ? (
        <div className="key-state key-empty"><span className="integration-icon"><KeyRound size={22} aria-hidden="true" /></span><h2>No API keys yet</h2><p>Create a key to connect your backend or terminal to TickState.</p><button className="primary" onClick={createButton}><Plus size={18} aria-hidden="true" /> Create API key</button></div>
      ) : (
        <table className="key-table">
          <caption className="visually-hidden">Your scoring API keys</caption>
          <thead><tr><th scope="col">Key</th><th scope="col">Status</th><th scope="col">Created</th><th scope="col">Last used</th><th scope="col"><span className="visually-hidden">Actions</span></th></tr></thead>
          <tbody>{keys.map((key) => (
            <tr key={key.id}>
              <td><strong>{key.name}</strong><code>{key.prefix}…</code></td>
              <td><span className={key.revoked_at ? 'key-status revoked' : 'key-status'}>{key.revoked_at ? 'Revoked' : 'Active'}</span></td>
              <td><span className="key-mobile-label" aria-hidden="true">Created </span>{formatDate(key.created_at)}</td>
              <td><span className="key-mobile-label" aria-hidden="true">Last used </span>{formatDate(key.last_used_at, 'Never used')}</td>
              <td>{!key.revoked_at && <button className="key-revoke" aria-label={`Revoke ${key.name}`} onClick={() => openDialog({ type: 'revoke', key })}>Revoke</button>}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
      {dialog && <KeyDialog mode={dialog} pending={pending} error={actionError} created={created} onClose={closeDialog} onCreate={createKey} onRevoke={revokeKey} />}
    </>
  );
}
