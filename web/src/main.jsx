import { StrictMode, useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import '@fontsource-variable/manrope';
import { request } from './api';
import { AuthPage, FormError } from './auth-page';
import { Brand } from './brand';
import { KeysPage } from './keys-page';
import { Overview } from './overview';
import { Playground } from './playground';
import { UsagePage } from './usage-page';
import { Workspace } from './workspace';
import './styles.css';

function App() {
  const navigate = useNavigate();
  const location = useLocation();
  const [session, setSession] = useState({ checking: true, account: null, error: null });
  const [retry, setRetry] = useState(0);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState(null);
  const clearSession = useCallback(() => setSession({ checking: false, account: null, error: null }), []);

  useEffect(() => {
    const controller = new AbortController();
    request('/auth/me', { signal: controller.signal })
      .then((account) => setSession({ checking: false, account, error: null }))
      .catch((error) => {
        if (controller.signal.aborted) return;
        setSession({ checking: false, account: null, error: error.status === 401 ? null : error });
      });
    return () => controller.abort();
  }, [retry]);

  async function signIn(body) {
    const account = await request('/auth/login', { method: 'POST', body });
    setSession({ checking: false, account, error: null });
    navigate('/overview', { replace: true });
  }

  async function register(body) {
    const account = await request('/auth/register', { method: 'POST', body });
    navigate('/login', { replace: true, state: { registeredEmail: account.email } });
  }

  async function signOut() {
    setSigningOut(true);
    setSignOutError(null);
    try {
      await request('/auth/logout', { method: 'POST' });
      clearSession();
      navigate('/login', { replace: true });
    } catch (error) {
      setSignOutError(error);
    } finally {
      setSigningOut(false);
    }
  }

  if (session.checking || session.error) {
    return <main className="session-state"><div><Brand />{session.checking ? <p role="status">Checking your session…</p> : <><FormError error={session.error} /><button className="primary" onClick={() => { setSession({ checking: true, account: null, error: null }); setRetry(retry + 1); }}>Try again</button></>}</div></main>;
  }

  return (
    <Routes>
      <Route path="/login" element={session.account ? <Navigate to="/overview" replace /> : <AuthPage key="login" onSubmit={signIn} registeredEmail={location.state?.registeredEmail} />} />
      <Route path="/register" element={session.account ? <Navigate to="/overview" replace /> : <AuthPage key="register" register onSubmit={register} />} />
      <Route element={session.account ? <Workspace account={session.account} onSignOut={signOut} pending={signingOut} error={signOutError} /> : <Navigate to="/login" replace />}>
        <Route path="/overview" element={<Overview />} />
        <Route path="/keys" element={<KeysPage onSessionExpired={clearSession} />} />
        <Route path="/playground" element={<Playground />} />
        <Route path="/account-usage" element={<UsagePage onSessionExpired={clearSession} />} />
      </Route>
      <Route path="*" element={<Navigate to={session.account ? '/overview' : '/login'} replace />} />
    </Routes>
  );
}

createRoot(document.getElementById('root')).render(<StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>);
