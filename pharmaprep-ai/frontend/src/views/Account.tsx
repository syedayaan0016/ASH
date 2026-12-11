import React, { useEffect, useState } from 'react';
import { Badge, Button, Card, Field, Icon, Input, Modal, Spinner } from '../components/Glass';
import { AppLayout, navigate, PageHead } from '../components/Layout';
import { api, rupees } from '../lib/api';
import { useApp } from '../lib/store';

interface PaymentRow {
  id: string; amount_paise: number; status: string; provider: string;
  gateway_ref: string | null; created_at: string;
}

export function Subscription() {
  const { subscription, config, refresh, notify } = useApp();
  const [history, setHistory] = useState<PaymentRow[]>([]);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);

  useEffect(() => {
    void api<{ payments: PaymentRow[] }>('/api/subscription').then((d) => setHistory(d.payments)).catch(() => {});
  }, [subscription?.id]);

  const purchase = async () => {
    setBusy(true);
    try {
      const { order } = await api<{ order: { id: string; mode: string } }>('/api/payments/create-order', { method: 'POST' });
      let paymentId = '', signature = '', amount = 0;
      if (order.mode === 'sandbox') {
        const sandbox = await api<{ payment_id: string; signature: string; amount_paise: number }>('/api/payments/sandbox/confirm', {
          method: 'POST', body: { order_id: order.id },
        });
        paymentId = sandbox.payment_id; signature = sandbox.signature; amount = sandbox.amount_paise;
      } else {
        throw new Error('Live gateway checkout is not configured on this deployment. Contact support.');
      }
      await api('/api/payments/verify', {
        method: 'POST', body: { order_id: order.id, payment_id: paymentId, signature, amount_paise: amount },
      });
      await refresh();
      notify('Your subscription is active.', 'success');
      setConfirm(false);
    } catch (err: any) { notify(err.message || 'Payment could not be completed', 'error'); }
    finally { setBusy(false); }
  };

  const redeem = async () => {
    if (!code.trim()) return;
    setBusy(true);
    try {
      await api('/api/subscription/redeem', { method: 'POST', body: { code } });
      await refresh(); setCode(''); notify('Code redeemed successfully.', 'success');
    } catch (err: any) { notify(err.message || 'Could not redeem code', 'error'); }
    finally { setBusy(false); }
  };

  const price = config ? rupees(config.price_paise) : '₹50';
  const months = config ? Math.round(config.duration_days / 30) : 3;

  return <AppLayout title="Subscription" subtitle="One price, one plan, no automatic renewal">
    <PageHead title="Subscription" subtitle="Everyone gets the same core features. No forced upgrades." />
    <div className="grid grid--2" style={{ gridTemplateColumns: 'minmax(0, 1.4fr) minmax(0, 1fr)' }}>
      <Card>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <div>
            <Badge tone={subscription ? (subscription.lifetime ? 'success' : subscription.plan_type === 'paid' ? 'success' : 'accent') : 'muted'} dot>
              {subscription ? subscription.plan_type.toUpperCase() : 'NO ACTIVE PLAN'}
            </Badge>
            <h2 style={{ margin: '14px 0 6px', fontSize: '1.4rem', letterSpacing: '-0.02em' }}>
              {subscription ? (subscription.lifetime ? 'Lifetime access' : `${subscription.days_remaining} days remaining`) : 'Full access is one payment away'}
            </h2>
            <p className="muted" style={{ margin: 0, fontSize: '0.88rem' }}>
              {subscription ? `Activated ${new Date(subscription.starts_at || '').toLocaleDateString('en-IN')} · ${subscription.source || 'admin grant'}` : 'Three months of unlimited study sets and PDF exports.'}
            </p>
          </div>
          <Icon name="card" size={34} />
        </div>
        {subscription?.expiring_soon && <div className="announcement" style={{ marginTop: 18 }}><Icon name="clock" size={16} />Your access expires in {subscription.days_remaining} day(s). Renew any time — nothing is charged automatically.</div>}
        <div className="row" style={{ marginTop: 24 }}>
          {config?.paid_enabled && <Button variant="primary" size="lg" onClick={() => setConfirm(true)} disabled={busy}>
            {subscription ? `Renew for ${price}` : `Get ${months} months for ${price}`}
          </Button>}
          {!config?.paid_enabled && <Badge tone="warning">Paid subscriptions are temporarily disabled</Badge>}
        </div>
        <p className="dim tiny" style={{ marginTop: 14 }}>{config?.payment_provider === 'sandbox' ? 'SANDBOX MODE — payments are test transactions verified on the server. No real money moves.' : 'Payments are verified server-side with the payment gateway before access is granted.'}</p>
      </Card>

      <div className="stack">
        <Card>
          <h3 style={{ margin: '0 0 12px', fontSize: '1rem' }}>Have a code?</h3>
          <p className="muted" style={{ fontSize: '0.84rem', margin: '0 0 14px' }}>Redeem a free-access or promotional code from your admin.</p>
          <div className="row">
            <Input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="ENTER CODE" aria-label="Promotional code" />
            <Button onClick={() => void redeem()} disabled={busy || !code.trim()}>Redeem</Button>
          </div>
        </Card>
        <Card>
          <h3 style={{ margin: '0 0 12px', fontSize: '1rem' }}>What you get</h3>
          <div className="question-list">
            {['Unlimited question-paper uploads', 'Structured answer drafts', 'Editable answers and PDF export', 'Progress tracking and achievements'].map((item) => (
              <div key={item} className="question-row" style={{ padding: '8px 10px' }}>
                <span className="question-row__num" style={{ color: 'var(--success)' }}><Icon name="check" size={13} /></span>
                <span className="question-row__text">{item}</span>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </div>

    <Card style={{ marginTop: 24 }}>
      <div className="section-head" style={{ marginTop: 0 }}><h2>Payment history</h2></div>
      {history.length === 0 ? <p className="muted tiny">No payments yet.</p> : <div className="table-wrap"><table className="data-table">
        <thead><tr><th>Date</th><th>Amount</th><th>Status</th><th>Reference</th></tr></thead>
        <tbody>{history.map((payment) => <tr key={payment.id}>
          <td>{new Date(payment.created_at).toLocaleString('en-IN')}</td>
          <td className="mono">{rupees(payment.amount_paise)}</td>
          <td><Badge tone={payment.status === 'captured' ? 'success' : payment.status === 'failed' ? 'error' : 'muted'} dot>{payment.status}</Badge></td>
          <td className="mono tiny">{payment.gateway_ref || '—'}</td>
        </tr>)}</tbody>
      </table></div>}
    </Card>

    <Modal open={confirm} onClose={() => setConfirm(false)} title="Confirm your purchase"
      actions={<><Button variant="subtle" onClick={() => setConfirm(false)}>Cancel</Button>
        <Button variant="primary" onClick={() => void purchase()} disabled={busy}>{busy ? 'Processing…' : `Pay ${price}`}</Button></>}>
      <p>You are about to {subscription ? 'renew' : 'purchase'} {months} months of full access for <strong>{price}</strong>.</p>
      <p className="muted tiny">Automatic renewal is OFF. You will be charged only once, and only after the gateway confirms the payment.</p>
      {config?.payment_provider === 'sandbox' && <div className="announcement"><Icon name="alert" size={15} />Sandbox test mode: this is a verified test transaction, not a real charge.</div>}
    </Modal>
  </AppLayout>;
}

export function Profile() {
  const { user, logout, notify } = useApp();
  const [fullName, setFullName] = useState(user?.full_name || '');
  const [studentId, setStudentId] = useState(user?.student_id || '');
  const [busy, setBusy] = useState(false);
  useEffect(() => { setFullName(user?.full_name || ''); setStudentId(user?.student_id || ''); }, [user]);

  const save = async () => {
    setBusy(true);
    try {
      await api('/api/auth/me', { method: 'PATCH', body: { full_name: fullName, student_id: studentId } });
      await notify('Profile saved.', 'success');
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    } catch (err: any) { notify(err.message || 'Could not save profile', 'error'); }
    finally { setBusy(false); }
  };

  return <AppLayout title="Profile" subtitle="Your account details">
    <PageHead title="Your profile" subtitle="Keep your details up to date so your admin can find you." />
    <div className="grid grid--2">
      <Card>
        <div className="row" style={{ marginBottom: 24 }}>
          <div className="avatar" style={{ width: 60, height: 60, fontSize: '1.2rem' }}>
            {user?.full_name?.split(' ').map((p) => p[0]).slice(0, 2).join('').toUpperCase()}
          </div>
          <div><strong style={{ fontSize: '1.1rem' }}>{user?.full_name}</strong><div className="muted tiny">{user?.email}</div></div>
        </div>
        <div className="stack">
          <Field label="Full name"><Input value={fullName} onChange={(e) => setFullName(e.target.value)} /></Field>
          <Field label="Student ID"><Input value={studentId} onChange={(e) => setStudentId(e.target.value)} placeholder="Optional" /></Field>
          <Field label="Email" hint="Your email cannot be changed here"><Input value={user?.email || ''} disabled /></Field>
          <Button variant="primary" onClick={() => void save()} disabled={busy}>{busy ? 'Saving…' : 'Save changes'}</Button>
        </div>
      </Card>
      <Card>
        <h3 style={{ margin: '0 0 16px', fontSize: '1rem' }}>Account</h3>
        <div className="question-list">
          {[['Role', user?.role.replace('_', ' ')], ['Member since', new Date(user?.created_at || '').toLocaleDateString('en-IN')], ['Account status', user?.is_active ? 'Active' : 'Suspended']].map(([label, value]) => (
            <div key={label} className="question-row" style={{ padding: '10px 12px' }}>
              <span className="question-row__text"><span className="dim tiny" style={{ display: 'block' }}>{label}</span><strong style={{ textTransform: 'capitalize' }}>{value}</strong></span>
            </div>
          ))}
        </div>
        <Button variant="danger" onClick={() => void logout()} style={{ marginTop: 20 }}><Icon name="logout" size={16} /> Sign out</Button>
      </Card>
    </div>
  </AppLayout>;
}

const FAQ = [
  ['How does pricing work?', 'One payment gives you three months of full access. There is no automatic renewal and no hidden premium tier.'],
  ['Are the answer drafts always correct?', 'Drafts are structured outlines, clearly marked for review. Always verify them against your course material before use.'],
  ['Can I edit my answers?', 'Yes. Every answer is editable, saveable and exportable to a revision PDF.'],
  ['Who can see my documents?', 'Only your account. Administrators can see metadata and support information, not your private answers.'],
];

export function Support() {
  const { config } = useApp();
  const [open, setOpen] = useState<number | null>(0);
  return <AppLayout title="Help & support" subtitle="We are here to help you study, not to sell you more">
    <PageHead title="Help & support" subtitle="Find answers below or get in touch." />
    <div className="grid grid--2" style={{ gridTemplateColumns: 'minmax(0, 1.5fr) minmax(0, 1fr)' }}>
      <Card>
        <h3 style={{ margin: '0 0 14px', fontSize: '1rem' }}>Frequently asked questions</h3>
        {FAQ.map(([question, answer], i) => <div key={question} style={{ borderBottom: '1px solid var(--glass-border)', padding: '12px 0' }}>
          <button className="row" style={{ width: '100%', border: 0, background: 'none', textAlign: 'left' }}
            onClick={() => setOpen(open === i ? null : i)} aria-expanded={open === i}>
            <strong style={{ flex: 1, fontSize: '0.9rem' }}>{question}</strong>
            <Icon name="chevron" size={16} style={{ transform: open === i ? 'rotate(90deg)' : undefined, transition: 'transform 200ms' }} />
          </button>
          {open === i && <p className="muted" style={{ fontSize: '0.85rem', margin: '8px 0 0' }}>{answer}</p>}
        </div>)}
      </Card>
      <Card>
        <div className="empty-state__icon" style={{ marginBottom: 16 }}><Icon name="mail" size={26} /></div>
        <h3 style={{ margin: '0 0 8px', fontSize: '1rem' }}>Contact us</h3>
        <p className="muted" style={{ fontSize: '0.86rem' }}>Email our support team and include your student ID if you have one.</p>
        <a className="glass-button glass-button--primary" href={`mailto:${config?.support_email || 'support@pharmaprep.ai'}`} style={{ marginTop: 12 }}>
          <Icon name="mail" size={16} /> {config?.support_email || 'support@pharmaprep.ai'}
        </a>
        <div className="row" style={{ marginTop: 20 }}>
          <a href={config?.terms_url || '/terms'} className="glass-button glass-button--subtle glass-button--sm">Terms</a>
          <a href={config?.privacy_url || '/privacy'} className="glass-button glass-button--subtle glass-button--sm">Privacy</a>
        </div>
      </Card>
    </div>
  </AppLayout>;
}
