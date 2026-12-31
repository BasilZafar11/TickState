import { useState } from 'react';
import { Copy, Download, FileJson, Play } from 'lucide-react';
import { Link } from 'react-router-dom';
import { request } from './api';
import { FormError } from './auth-page';

function createSample() {
  return JSON.stringify({
    transaction_id: crypto.randomUUID(),
    Time: 100,
    Amount: 25.5,
    ...Object.fromEntries(Array.from({ length: 28 }, (_, index) => [`V${index + 1}`, 0])),
  }, null, 2);
}

function parsePayload(source) {
  let payload;
  try {
    payload = JSON.parse(source, (_, value) => {
      if (typeof value === 'number' && !Number.isFinite(value)) throw new Error('Invalid number');
      return value;
    });
  } catch {
    throw new Error('Enter valid JSON with finite numbers.');
  }
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('The transaction must be a JSON object.');
  }
  return payload;
}

function integrationExamples(origin) {
  return {
    cURL: [
      `curl --fail-with-body '${origin}/score' \\`,
      '  -H "X-API-Key: $FRAUD_API_KEY" \\',
      "  -H 'Content-Type: application/json' \\",
      '  --data-binary @transaction.json',
    ].join('\n'),
    Python: [
      'import json',
      'import os',
      'from pathlib import Path',
      'from urllib.request import Request, urlopen',
      '',
      'request = Request(',
      `    "${origin}/score",`,
      '    data=Path("transaction.json").read_bytes(),',
      '    headers={',
      '        "X-API-Key": os.environ["FRAUD_API_KEY"],',
      '        "Content-Type": "application/json",',
      '    },',
      '    method="POST",',
      ')',
      'with urlopen(request, timeout=10) as response:',
      '    print(json.load(response))',
    ].join('\n'),
    'Node.js': [
      'const { readFile } = require("node:fs/promises");',
      '',
      'async function score() {',
      `  const response = await fetch("${origin}/score", {`,
      '    method: "POST",',
      '    headers: {',
      '      "X-API-Key": process.env.FRAUD_API_KEY,',
      '      "Content-Type": "application/json",',
      '    },',
      '    body: await readFile("transaction.json", "utf8"),',
      '    signal: AbortSignal.timeout(10000),',
      '  });',
      '  if (!response.ok) throw new Error(`HTTP ${response.status}: ${await response.text()}`);',
      '  console.log(await response.json());',
      '}',
      '',
      'score().catch((error) => { console.error(error.message); process.exitCode = 1; });',
    ].join('\n'),
  };
}

function Examples() {
  const [language, setLanguage] = useState('cURL');
  const [notice, setNotice] = useState('');
  const snippets = integrationExamples(window.location.origin);

  async function copyExample() {
    try {
      await navigator.clipboard.writeText(snippets[language]);
      setNotice(`${language} example copied.`);
    } catch {
      setNotice('Select the code to copy it manually.');
    }
  }

  return (
    <section className="portal-panel examples" aria-labelledby="examples-title">
      <h2 id="examples-title">Integration examples</h2>
      <p className="panel-description">Download <code>transaction.json</code> and set <code>FRAUD_API_KEY</code> in your terminal or backend before running an example.</p>
      <div className="example-toolbar">
        <div className="example-languages" role="group" aria-label="Example language">
          {Object.keys(snippets).map((option) => <button key={option} type="button" aria-pressed={language === option} onClick={() => { setLanguage(option); setNotice(''); }}>{option}</button>)}
        </div>
        <button type="button" className="secondary" onClick={copyExample}><Copy size={15} aria-hidden="true" /> Copy example</button>
      </div>
      <div className="code-panel example-code"><pre><code>{snippets[language]}</code></pre></div>
      {notice && <p className="panel-description" role="status">{notice}</p>}
    </section>
  );
}

function ScoreResult({ result }) {
  return (
    <section className="portal-panel score-result" aria-labelledby="score-title" aria-live="polite">
      <h2 id="score-title">Score result</h2>
      {result ? (
        <>
          <p className={`score-status${result.is_fraud ? ' flagged' : ''}`}>{result.is_fraud ? 'Flagged for review' : 'Below the fraud threshold'}</p>
          <dl>
            <div><dt>Anomaly score</dt><dd>{result.anomaly_score}</dd></div>
            <div><dt>Threshold</dt><dd>{result.threshold_used}</dd></div>
            <div><dt>Transaction ID</dt><dd><code>{result.transaction_id}</code></dd></div>
            <div><dt>Scored at</dt><dd><time dateTime={result.scored_at}>{new Date(result.scored_at).toLocaleString()}</time></dd></div>
          </dl>
          <Link className="setup-link" to="/account-usage">View account usage</Link>
        </>
      ) : <p className="panel-description">Submit a transaction to see how the model scored it.</p>}
    </section>
  );
}

export function Playground() {
  const [source, setSource] = useState(createSample);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [pending, setPending] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setError(null);
    setResult(null);
    const apiKey = new FormData(event.currentTarget).get('apiKey').trim();
    if (!apiKey) {
      setError(new Error('Enter a developer API key.'));
      return;
    }
    setPending(true);
    try {
      setResult(await request('/score', { method: 'POST', body: parsePayload(source), apiKey }));
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  function downloadPayload() {
    try {
      const body = JSON.stringify(parsePayload(source), null, 2);
      const url = URL.createObjectURL(new Blob([body], { type: 'application/json' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'transaction.json';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setError(null);
    } catch (failure) {
      setError(failure);
    }
  }

  return (
    <>
      <h1>Scoring playground</h1>
      <p className="intro">Send a sample transaction to the live scoring API and inspect the response.</p>
      <div className="playground-grid">
        <form className="portal-panel scoring-form" onSubmit={submit}>
          <h2>Transaction request</h2>
          <label htmlFor="scoring-key">Developer API key</label>
          <input id="scoring-key" name="apiKey" type="password" autoComplete="off" required aria-describedby="scoring-key-hint" />
          <p className="field-hint" id="scoring-key-hint">Paste a saved key or <Link to="/keys">create one in API keys</Link>.</p>
          <div className="editor-heading">
            <label htmlFor="transaction-json">Transaction JSON</label>
            <div className="editor-actions">
              <button type="button" className="secondary" disabled={pending} onClick={() => { setSource(createSample()); setError(null); setResult(null); }}><FileJson size={15} aria-hidden="true" /> Load sample</button>
              <button type="button" className="secondary" disabled={pending} onClick={downloadPayload}><Download size={15} aria-hidden="true" /> Download JSON</button>
            </div>
          </div>
          <textarea id="transaction-json" value={source} onChange={(event) => setSource(event.target.value)} rows={12} spellCheck={false} disabled={pending} required />
          <FormError error={error} />
          <button className="primary" type="submit" disabled={pending}><Play size={16} aria-hidden="true" />{pending ? 'Scoring…' : 'Score transaction'}</button>
        </form>
        <ScoreResult result={result} />
      </div>
      <Examples />
    </>
  );
}
