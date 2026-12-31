import { ArrowRight, ArrowUpRight, BookOpen, FlaskConical, KeyRound, Terminal } from 'lucide-react';
import { Link } from 'react-router-dom';

export function Overview() {
  return (
    <>
      <h1>Overview</h1>
      <p className="intro">Connect your backend to TickState and score your first transaction.</p>
      <section className="getting-started" aria-labelledby="setup-title">
        <div className="setup-copy"><span className="integration-icon"><KeyRound size={22} aria-hidden="true" /></span><h2 id="setup-title">Create a scoring key</h2><p>Create a named API key, then set it as <code>FRAUD_API_KEY</code> in your backend or terminal.</p><Link to="/keys" className="setup-link">Manage API keys <ArrowRight size={16} aria-hidden="true" /></Link></div>
        <div className="code-panel"><span><Terminal size={15} aria-hidden="true" /> Terminal</span><pre><code>{'fraudctl sample > transaction.json\nfraudctl score --file transaction.json'}</code></pre></div>
      </section>
      <section className="integration" id="integration" aria-labelledby="integration-title">
        <h2 id="integration-title">Integration</h2>
        <div className="integration-list">
          <Link to="/playground"><span className="integration-icon"><FlaskConical size={20} aria-hidden="true" /></span><span><strong>Scoring playground</strong><small>Score a sample and copy a backend example.</small></span><ArrowRight size={19} aria-hidden="true" /></Link>
          <a href="/docs#/Inference" target="_blank" rel="noreferrer"><span className="integration-icon"><BookOpen size={20} aria-hidden="true" /></span><span><strong>Scoring API</strong><small>View the request schema and response codes.</small></span><ArrowUpRight size={19} aria-hidden="true" /></a>
          <a href="https://github.com/BasilZafar11/TickState#command-line-client" target="_blank" rel="noreferrer"><span className="integration-icon"><Terminal size={20} aria-hidden="true" /></span><span><strong>Command-line client</strong><small>Install fraudctl and use your developer key.</small></span><ArrowUpRight size={19} aria-hidden="true" /></a>
        </div>
      </section>
    </>
  );
}
