import React, { useState } from 'react';
import { motion } from 'motion/react';
import { Button, Card, Field, Icon, Input } from '../components/Glass';
import { navigate } from '../components/Layout';
import { rupees } from '../lib/api';
import { useApp } from '../lib/store';
import { useMotion } from '../lib/motion';

function AuthBrand() {
  return <div className="auth-brand">
    <div className="glass-sidebar__brand-mark"><Icon name="sparkle" size={20} /></div>
    <div>PharmaPrep <span className="dim">AI</span></div>
  </div>;
}

export function Landing() {
  const { config, user } = useApp();
  const motionApi = useMotion();
  const price = config ? rupees(config.price_paise) : '₹50';
  const months = config ? Math.round(config.duration_days / 30) : 3;
  const features = [
    { icon: 'upload', title: 'Upload your paper', text: 'PDF or image question papers, processed into editable answer drafts.' },
    { icon: 'sparkle', title: 'Structured answers', text: '2.5, 5 and 10-mark formats built for pharmacy exams.' },
    { icon: 'download', title: 'Revision PDF', text: 'Export a clean, structured document ready for last-minute revision.' },
    { icon: 'lock', title: 'Private by design', text: 'Your documents belong to your account. No sharing, no upselling.' },
  ];
  return <div className="landing">
    <motion.div variants={motionApi.page} initial="initial" animate="animate">
      <div className="landing__hero">
        <div className="price-pill">{price} <small>total · {months} months · no renewal</small></div>
        <h1>Exam revision,<br />without the guesswork.</h1>
        <p>Turn your pharmacy question papers into clear, structured study notes. One affordable payment. No tricks, no subscriptions that quietly renew.</p>
        <div className="landing__actions">
          <Button variant="primary" size="lg" onClick={() => navigate(user ? '/app/dashboard' : '/register')}>
            {user ? 'Open my dashboard' : 'Start studying'} <Icon name="chevron" size={17} />
          </Button>
          <Button size="lg" onClick={() => navigate(user ? '/app/dashboard' : '/login')}>Sign in</Button>
        </div>
      </div>
      <div className="landing__features grid grid--2">
        {features.map((feature) => <Card key={feature.title} className="glass-card--tight">
          <div className="row" style={{ alignItems: 'flex-start' }}>
            <div className="subject-chip__icon"><Icon name={feature.icon} size={19} /></div>
            <div><h3 style={{ margin: '0 0 4px', fontSize: '0.98rem' }}>{feature.title}</h3>
              <p className="muted" style={{ margin: 0, fontSize: '0.86rem' }}>{feature.text}</p></div>
          </div>
        </Card>)}
      </div>
      <p className="center dim tiny" style={{ marginTop: 40 }}>Built for B.Pharm, D.Pharm and M.Pharm students · One price for everyone.</p>
    </motion.div>
  </div>;
}

export function Login() {
  const { login, notify, config } = useApp();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(''); setBusy(true);
    try {
      await login(email, password);
      notify('Welcome back!', 'success');
      navigate('/app/dashboard');
    } catch (err: any) {
      setError(err.message || 'Sign in failed');
    } finally { setBusy(false); }
  };
  return <div className="auth-shell">
    <motion.div className="auth-card" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}>
      <AuthBrand />
      <h1>Welcome back</h1>
      <p>Sign in to continue your revision.</p>
      {error && <div className="auth-error" role="alert">{error}</div>}
      <form onSubmit={submit} className="stack">
        <Field label="Email"><Input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></Field>
        <Field label="Password"><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Your password" /></Field>
        <Button type="submit" variant="primary" size="lg" block disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button>
      </form>
      <div className="auth-alt">New here? <button onClick={() => navigate('/register')}>Create an account</button></div>
      <div className="auth-alt"><button onClick={() => navigate('/')}>Back to home</button></div>
      {config && !config.registration_enabled && <p className="tiny dim center" style={{ marginTop: 12 }}>Registration is currently closed.</p>}
    </motion.div>
  </div>;
}

export function Register() {
  const { register, notify, config } = useApp();
  const [form, setForm] = useState({ full_name: '', email: '', student_id: '', password: '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (key: string) => (e: React.ChangeEvent<HTMLInputElement>) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(''); setBusy(true);
    try {
      await register(form);
      notify('Account created — happy studying!', 'success');
      navigate('/app/dashboard');
    } catch (err: any) {
      setError(err.message || 'Could not create your account');
    } finally { setBusy(false); }
  };
  return <div className="auth-shell">
    <motion.div className="auth-card" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}>
      <AuthBrand />
      <h1>Create your account</h1>
      <p>Free to join. {config ? `${rupees(config.price_paise)} for ${Math.round(config.duration_days / 30)} months of full access.` : 'One affordable price for full access.'}</p>
      {error && <div className="auth-error" role="alert">{error}</div>}
      <form onSubmit={submit} className="stack">
        <Field label="Full name"><Input required value={form.full_name} onChange={set('full_name')} placeholder="Your name" autoComplete="name" /></Field>
        <Field label="Email"><Input type="email" required value={form.email} onChange={set('email')} placeholder="you@example.com" autoComplete="email" /></Field>
        <Field label="Student ID" hint="Optional — helps your admin find you faster"><Input value={form.student_id} onChange={set('student_id')} placeholder="e.g. BPH-2024-118" /></Field>
        <Field label="Password" hint="At least 8 characters"><Input type="password" required minLength={8} value={form.password} onChange={set('password')} placeholder="Create a password" autoComplete="new-password" /></Field>
        <Button type="submit" variant="primary" size="lg" block disabled={busy}>{busy ? 'Creating account…' : 'Create account'}</Button>
      </form>
      <div className="auth-alt">Already registered? <button onClick={() => navigate('/login')}>Sign in</button></div>
    </motion.div>
  </div>;
}
