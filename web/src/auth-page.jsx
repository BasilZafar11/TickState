import { useState } from 'react';
import { ArrowRight, Eye, EyeOff } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Brand, DocsLink, ScoreIllustration } from './brand';

export function FormError({ error }) {
  if (!error) return null;
  return <div className="form-error" role="alert">{error.message}{error.retryAfter && <small>Retry after {error.retryAfter} seconds.</small>}{error.requestId && <small>Request ID {error.requestId}</small>}</div>;
}

export function AuthPage({ register, onSubmit, registeredEmail }) {
  const [visible, setVisible] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(null);
  const title = register ? 'Create your account' : 'Sign in';

  async function submit(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setPending(true);
    setError(null);
    try {
      await onSubmit({ email: fields.get('email').trim(), password: fields.get('password') });
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="auth-layout">
      <aside className="auth-feature">
        <Brand />
        <div className="feature-content">
          <h2>Fraud scoring for developers.</h2>
          <p>Score transactions in real time from your backend or the command line.</p>
          <ScoreIllustration />
        </div>
      </aside>
      <main className="auth-main" id="main-content">
        <header className="auth-nav"><div className="mobile-brand"><Brand /></div><DocsLink className="text-link" /></header>
        <div className="auth-content">
          <h1>{title}</h1>
          <p>{register ? 'Get access to the TickState developer portal.' : 'Open your TickState developer workspace.'}</p>
          {registeredEmail && <p className="success-message" role="status">Account created. Sign in to continue.</p>}
          <form onSubmit={submit}>
            <label htmlFor="email">Email address</label>
            <input id="email" name="email" type="email" autoComplete="email" placeholder="you@example.com" defaultValue={registeredEmail} required maxLength={254} />
            <label htmlFor="password">Password</label>
            <div className="password-field">
              <input id="password" name="password" type={visible ? 'text' : 'password'} autoComplete={register ? 'new-password' : 'current-password'} minLength={register ? 15 : undefined} maxLength={128} placeholder="Enter your password" aria-describedby={register ? 'password-hint' : undefined} required />
              <button type="button" className="icon-button" aria-label={visible ? 'Hide password' : 'Show password'} onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={19} /> : <Eye size={19} />}</button>
            </div>
            {register && <small className="field-hint" id="password-hint">Use at least 15 characters.</small>}
            <FormError error={error} />
            <button className="primary" type="submit" disabled={pending}>{pending ? 'Please wait…' : title}<ArrowRight size={18} aria-hidden="true" /></button>
          </form>
          <p className="auth-switch">{register ? 'Already have an account?' : 'New to TickState?'} <Link to={register ? '/login' : '/register'}>{register ? 'Sign in' : 'Create an account'}</Link></p>
        </div>
      </main>
    </div>
  );
}
