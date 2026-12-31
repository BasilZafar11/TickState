import { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Link } from 'react-router-dom';
import { request } from './api';
import { FormError } from './auth-page';

const number = new Intl.NumberFormat();
const time = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' });

export function UsagePage({ onSessionExpired }) {
  const [snapshot, setSnapshot] = useState(null);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(true);
  const [refreshCount, setRefreshCount] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([request('/auth/usage', options), request('/auth/keys', options)])
      .then(([usage, keys]) => {
        if (controller.signal.aborted) return;
        setSnapshot({ usage, keys: new Map(keys.map((key) => [key.id, key])), updatedAt: new Date() });
      })
      .catch((failure) => {
        if (controller.signal.aborted) return;
        if (failure.status === 401) onSessionExpired();
        else setError(failure);
      })
      .finally(() => { if (!controller.signal.aborted) setRefreshing(false); });
    return () => controller.abort();
  }, [refreshCount, onSessionExpired]);

  function refresh() {
    setError(null);
    setRefreshing(true);
    setRefreshCount((count) => count + 1);
  }

  return (
    <>
      <div className="keys-heading">
        <div><h1>Usage</h1><p className="intro">Review account-wide scoring requests and each active key’s quota.</p></div>
        <button type="button" className="secondary usage-refresh" disabled={refreshing} onClick={refresh}><RefreshCw size={16} aria-hidden="true" />{refreshing ? 'Refreshing…' : 'Refresh usage'}</button>
      </div>
      {error && <div className="usage-message"><FormError error={error} /></div>}
      {!snapshot && refreshing && <p className="usage-message" role="status">Loading usage…</p>}
      {snapshot && <UsageSnapshot snapshot={snapshot} />}
    </>
  );
}

function UsageSnapshot({ snapshot }) {
  const { usage, keys, updatedAt } = snapshot;
  const totals = [
    ['Total requests', usage.total_requests],
    ['Admitted', usage.admitted_requests],
    ['Rate limited', usage.rate_limited_requests],
  ];

  return (
    <>
      <dl className="usage-totals" aria-label="Account totals">
        {totals.map(([label, value]) => <div className="portal-panel" key={label}><dt>{label}</dt><dd>{number.format(value)}</dd></div>)}
      </dl>
      <section className="portal-panel usage-quotas" aria-labelledby="quotas-title">
        <div className="usage-quota-heading">
          <div><h2 id="quotas-title">Active key quotas</h2><p className="panel-description">Each key has a {number.format(usage.window_seconds)}-second window.</p></div>
          <p className="usage-updated" role="status">Updated <time dateTime={updatedAt.toISOString()}>{time.format(updatedAt)}</time></p>
        </div>
        {usage.keys.length === 0 ? (
          <p className="panel-description">No active keys. <Link to="/keys">Manage API keys</Link> to create one.</p>
        ) : (
          <ul className="usage-key-list">
            {usage.keys.map((quota) => {
              const key = keys.get(quota.key_id);
              const name = key?.name || `Key ${quota.key_id}`;
              const resetAt = new Date(updatedAt.getTime() + quota.reset_after_seconds * 1000);
              return (
                <li key={quota.key_id}>
                  <div className="usage-key-heading"><span><strong>{name}</strong>{key && <code>{key.prefix}…</code>}</span><span>{number.format(quota.remaining)} of {number.format(quota.limit)} remaining</span></div>
                  <progress aria-label={`${name} remaining quota`} value={quota.remaining} max={quota.limit} />
                  <p className="panel-description">{quota.reset_after_seconds > 0 ? <>Window ends at <time dateTime={resetAt.toISOString()}>{time.format(resetAt)}</time></> : 'No active window'}</p>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </>
  );
}
