import { ArrowUpRight, BookOpen, Boxes, KeyRound, LayoutDashboard, LogOut, Terminal } from 'lucide-react';
import { Brand, DocsLink } from './brand';
import { FormError } from './auth-page';

export function Overview({ account, onSignOut, pending, error }) {
  return (
    <div className="workspace">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className="workspace-sidebar">
        <Brand to="/overview" />
        <nav aria-label="Workspace">
          <a href="/overview" aria-current="page"><LayoutDashboard size={18} aria-hidden="true" /> Overview</a>
          <a href="#integration"><Boxes size={18} aria-hidden="true" /> Integration</a>
          <DocsLink />
        </nav>
        <div className="sidebar-account">
          <span className="account-avatar" aria-hidden="true">{account.email[0].toUpperCase()}</span>
          <div><span>Developer account</span><strong title={account.email}>{account.email}</strong></div>
        </div>
      </aside>
      <main className="workspace-main" id="main-content">
        <header className="workspace-top"><span>Developer portal</span><button className="secondary" onClick={onSignOut} disabled={pending}><LogOut size={17} aria-hidden="true" />{pending ? 'Signing out…' : 'Sign out'}</button></header>
        <div className="workspace-content">
          <FormError error={error} />
          <h1>Overview</h1>
          <p className="intro">Connect your backend to TickState and score your first transaction.</p>
          <section className="getting-started" aria-labelledby="setup-title">
            <div className="setup-copy"><span className="integration-icon"><KeyRound size={22} aria-hidden="true" /></span><h2 id="setup-title">Create a scoring key</h2><p>In the API reference, open <strong>Developer keys</strong> and use <code>POST /auth/keys</code>. Copy the key when it is displayed.</p><DocsLink className="setup-link" /></div>
            <div className="code-panel"><span><Terminal size={15} aria-hidden="true" /> Terminal</span><pre><code>{'fraudctl sample > transaction.json\nfraudctl score --file transaction.json'}</code></pre></div>
          </section>
          <section className="integration" id="integration" aria-labelledby="integration-title">
            <h2 id="integration-title">Integration</h2>
            <div className="integration-list">
              <a href="/docs#/Inference" target="_blank" rel="noreferrer"><span className="integration-icon"><BookOpen size={20} aria-hidden="true" /></span><span><strong>Scoring API</strong><small>View the request schema and response codes.</small></span><ArrowUpRight size={19} aria-hidden="true" /></a>
              <a href="https://github.com/BasilZafar11/TickState#command-line-client" target="_blank" rel="noreferrer"><span className="integration-icon"><Terminal size={20} aria-hidden="true" /></span><span><strong>Command-line client</strong><small>Install fraudctl and use your developer key.</small></span><ArrowUpRight size={19} aria-hidden="true" /></a>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
