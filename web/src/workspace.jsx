import { ChartNoAxesColumnIncreasing, FlaskConical, KeyRound, LayoutDashboard, LogOut } from 'lucide-react';
import { NavLink, Outlet } from 'react-router-dom';
import { FormError } from './auth-page';
import { Brand, DocsLink } from './brand';

export function Workspace({ account, onSignOut, pending, error }) {
  return (
    <div className="workspace">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className="workspace-sidebar">
        <Brand to="/overview" />
        <nav aria-label="Workspace">
          <NavLink to="/overview"><LayoutDashboard size={18} aria-hidden="true" /> Overview</NavLink>
          <NavLink to="/keys"><KeyRound size={18} aria-hidden="true" /> API keys</NavLink>
          <NavLink to="/playground"><FlaskConical size={18} aria-hidden="true" /> Playground</NavLink>
          <NavLink to="/account-usage"><ChartNoAxesColumnIncreasing size={18} aria-hidden="true" /> Usage</NavLink>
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
          <Outlet />
        </div>
      </main>
    </div>
  );
}
