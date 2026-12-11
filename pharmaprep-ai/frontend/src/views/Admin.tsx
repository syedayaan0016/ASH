import React, { useCallback, useEffect, useState } from 'react';
import { Badge, Button, Card, ChartCard, ConfirmDialog, Field, Icon, Input, Modal, Progress, Select, Skeleton, Spinner, StatCard, Textarea } from '../components/Glass';
import { AppLayout, PageHead } from '../components/Layout';
import { BarChart, Donut, LineChart } from '../components/Charts';
import { api, rupees } from '../lib/api';
import { useApp } from '../lib/store';

type AnyRow = Record<string, any>;

function useLoad<T>(path: string, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const reload = useCallback(() => {
    setError('');
    void api<T>(path).then(setData).catch((e) => setError(e.message));
  }, [path]);
  useEffect(() => { reload(); }, [reload, ...deps]);
  return { data, error, reload, setData };
}

function csv(rows: AnyRow[], filename: string) {
  if (!rows.length) return;
  const headers = Object.keys(rows[0]);
  const content = [headers.join(','), ...rows.map((row) => headers.map((h) => `"${String(row[h] ?? '').replace(/"/g, '""')}"`).join(','))].join('\n');
  const url = URL.createObjectURL(new Blob([content], { type: 'text/csv' }));
  const link = document.createElement('a');
  link.href = url; link.download = filename; link.click();
  URL.revokeObjectURL(url);
}

const roleBadge = (role: string) => <Badge tone={role === 'super_admin' ? 'success' : role === 'admin' ? 'accent' : role === 'support_admin' ? 'warning' : 'muted'}>{role.replace('_', ' ')}</Badge>;
const statusBadge = (status: string) => <Badge tone={status === 'captured' || status === 'active' ? 'success' : status === 'failed' || status === 'refunded' ? 'error' : status === 'expired' ? 'warning' : 'muted'} dot>{status}</Badge>;

/* -------------------------------- Overview -------------------------------- */
export function AdminOverview() {
  const { data, error } = useLoad<any>('/api/admin/overview');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [filtered, setFiltered] = useState<any>(null);
  const counts = filtered?.counts || data?.counts;
  const revenue = filtered?.revenue || data?.revenue || [];
  const signups = filtered?.signups || data?.signups || [];

  const applyDates = async () => {
    try {
      const query = new URLSearchParams();
      if (from) query.set('from', from);
      if (to) query.set('to', to);
      setFiltered(await api('/api/admin/overview', { query: query.toString() }));
    } catch { /* keep current view */ }
  };

  return <AppLayout role="admin" title="Overview" subtitle="Platform health at a glance">
    <PageHead title="Platform overview" subtitle="Real numbers from your database — no demo data."
      action={<div className="row">
        <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From date" style={{ width: 150 }} />
        <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} aria-label="To date" style={{ width: 150 }} />
        <Button size="sm" onClick={() => void applyDates()}>Apply</Button>
        {(from || to) && <Button size="sm" variant="subtle" onClick={() => { setFrom(''); setTo(''); setFiltered(null); }}>Clear</Button>}
      </div>} />
    {error && <div className="announcement"><Icon name="alert" size={16} />{error}</div>}
    {!counts ? <div className="grid grid--4">{[1, 2, 3, 4].map((i) => <Card key={i}><Skeleton height={16} width="60%" /><Skeleton height={32} width="40%" /></Card>)}</div>
      : <div className="stack">
        <div className="grid grid--4">
          <StatCard label="Total students" value={counts.total_users} icon="users" foot="Registered accounts" />
          <StatCard label="Active subscriptions" value={counts.active_subscriptions} icon="card" tone="success" foot="Paid, free, promo & lifetime" />
          <StatCard label="Monthly revenue" value={rupees(counts.monthly_revenue_paise)} icon="chart" foot="In selected period" />
          <StatCard label="Failed payments" value={counts.failed_payments} icon="alert" tone="error" foot="Requires review" />
        </div>
        <div className="grid grid--4">
          <StatCard label="Free subscriptions" value={counts.free_subscriptions} icon="sparkle" />
          <StatCard label="Paid subscribers" value={counts.paid_subscribers} icon="card" />
          <StatCard label="Successful payments" value={counts.successful_payments} icon="check" tone="success" />
          <StatCard label="Refund total" value={rupees(counts.refund_total_paise)} icon="refresh" tone="warning" />
        </div>
        <div className="grid grid--3">
          <ChartCard title="New registrations"><LineChart data={signups.map((s: AnyRow) => ({ label: s.date.slice(5), value: s.count }))} /></ChartCard>
          <ChartCard title="Revenue by month"><BarChart data={revenue.map((r: AnyRow) => ({ label: r.month.slice(2), value: Math.round(r.paise / 100) }))} label="₹" /></ChartCard>
          <Card>
            <h3 style={{ margin: '0 0 16px', fontSize: '0.98rem' }}>Activity & health</h3>
            <Donut value={counts.successful_payments} total={counts.successful_payments + counts.failed_payments} label="Payment success rate" color="#43D6A0" />
            <div className="question-list" style={{ marginTop: 20 }}>
              {[['AI operations', counts.ai_operations], ['PDF exports', counts.exports], ['New registrations', counts.new_registrations], ['Expired subscriptions', counts.expired_subscriptions]].map(([label, value]) => (
                <div key={String(label)} className="question-row" style={{ padding: '8px 10px' }}>
                  <span className="question-row__text tiny">{label}</span><strong className="mono">{String(value)}</strong>
                </div>
              ))}
            </div>
            <Badge tone={(filtered?.health || data?.health)?.maintenance ? 'warning' : 'success'} dot>
              {(filtered?.health || data?.health)?.maintenance ? 'Maintenance mode on' : 'Systems healthy'}
            </Badge>
          </Card>
        </div>
      </div>}
  </AppLayout>;
}

/* -------------------------------- Users -------------------------------- */
export function AdminUsers() {
  const { user: me } = useApp();
  const [query, setQuery] = useState('');
  const [role, setRole] = useState('');
  const [status, setStatus] = useState('');
  const [selected, setSelected] = useState<AnyRow | null>(null);
  const [detail, setDetail] = useState<any>(null);
  const [grantDays, setGrantDays] = useState('30');
  const [grantReason, setGrantReason] = useState('');
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmAction, setConfirmAction] = useState<{ title: string; message: string; run: () => Promise<void> } | null>(null);

  const params = new URLSearchParams();
  if (query) params.set('q', query);
  if (role) params.set('role', role);
  if (status) params.set('status', status);
  const { data, reload } = useLoad<any>(`/api/admin/users${params.size ? `?${params}` : ''}`, [query, role, status]);

  const openUser = async (user: AnyRow) => {
    setSelected(user);
    setNotes(user.admin_notes || '');
    setDetail(await api(`/api/admin/users/${user.id}`));
  };

  const act = async (path: string, body: unknown, message: string) => {
    setBusy(true);
    try { await api(path, { method: 'POST', body, }); reload(); useAppNotify(message); if (selected) await openUser(selected); }
    catch (e: any) { useAppNotify(e.message || 'Action failed', 'error'); }
    finally { setBusy(false); }
  };

  // small notify bridge (avoids hook inside callbacks)
  function useAppNotify(message: string, kind: 'success' | 'error' = 'success') { window.dispatchEvent(new CustomEvent('pp-toast', { detail: { message, kind } })); }

  return <AppLayout role="admin" title="Users" subtitle="Search, manage access and review accounts">
    <PageHead title="User management" subtitle="Never expose passwords, tokens or private documents."
      action={<Button size="sm" variant="subtle" onClick={() => data && csv(data.users.map((u: AnyRow) => ({ name: u.full_name, email: u.email, student_id: u.student_id, role: u.role, status: u.is_active ? 'active' : 'suspended', created_at: u.created_at })), 'pharmaprep_users.csv')}>
        <Icon name="download" size={15} /> Export permitted records
      </Button>} />
    <div className="filter-bar">
      <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search name, email or student ID…" aria-label="Search users" />
      <Select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Filter by role">
        <option value="">All roles</option><option value="student">Student</option><option value="support_admin">Support admin</option><option value="admin">Admin</option><option value="super_admin">Super admin</option>
      </Select>
      <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
        <option value="">All statuses</option><option value="active">Active</option><option value="suspended">Suspended</option>
      </Select>
      <span className="dim tiny">{data?.total ?? '—'} users</span>
    </div>
    <Card className="glass-card--flush">
      {!data ? <div style={{ padding: 24 }}><Spinner /></div> : <div className="table-wrap" style={{ border: 0 }}>
        <table className="data-table">
          <thead><tr><th>Student</th><th>Student ID</th><th>Role</th><th>Subscription</th><th>Joined</th><th></th></tr></thead>
          <tbody>{data.users.map((u: AnyRow) => <tr key={u.id}>
            <td><strong>{u.full_name}</strong><div className="dim tiny">{u.email}</div></td>
            <td className="mono tiny">{u.student_id || '—'}</td>
            <td>{roleBadge(u.role)}</td>
            <td>{u.subscription ? <Badge tone="success" dot>{u.subscription.plan_type} · {u.subscription.lifetime ? 'lifetime' : `${u.subscription.days_remaining}d`}</Badge> : <Badge tone="muted" dot>none</Badge>}</td>
            <td className="tiny">{new Date(u.created_at).toLocaleDateString('en-IN')}</td>
            <td><Button size="sm" variant="subtle" onClick={() => void openUser(u)}>Manage</Button></td>
          </tr>)}</tbody>
        </table>
      </div>}
    </Card>

    <Modal open={!!selected} onClose={() => setSelected(null)} title={selected?.full_name || 'User'}
      actions={<><Button variant="subtle" onClick={() => setSelected(null)}>Close</Button>
        <Button variant="primary" disabled={busy} onClick={async () => {
          setBusy(true);
          try { await api(`/api/admin/users/${selected.id}`, { method: 'PATCH', body: { admin_notes: notes } });
            window.dispatchEvent(new CustomEvent('pp-toast', { detail: { message: 'Notes saved', kind: 'success' } })); reload(); }
          catch (e: any) { window.dispatchEvent(new CustomEvent('pp-toast', { detail: { message: e.message, kind: 'error' } })); }
          finally { setBusy(false); }
        }}>Save notes</Button></>}>
      {detail ? <div className="stack">
        <div className="row">{roleBadge(detail.user.role)}<Badge tone={detail.user.is_active ? 'success' : 'error'} dot>{detail.user.is_active ? 'Active' : 'Suspended'}</Badge>
          <span className="dim tiny">{detail.user.email}</span></div>
        <Field label="Internal admin notes"><Textarea value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Private note for administrators" /></Field>
        <div>
          <div className="section-head"><h3>Free access</h3></div>
          <div className="row">
            <Select value={grantDays} onChange={(e) => setGrantDays(e.target.value)} aria-label="Grant duration">
              {[7, 30, 90, 180, 365].map((d) => <option key={d} value={d}>{d} days</option>)}
              <option value="custom">Custom</option><option value="lifetime">Lifetime</option>
            </Select>
            <Input value={grantReason} onChange={(e) => setGrantReason(e.target.value)} placeholder="Reason (audited)" aria-label="Grant reason" />
            <Button size="sm" disabled={busy} onClick={() => setConfirmAction({
              title: 'Grant free access?', message: `This will grant ${grantDays === 'lifetime' ? 'lifetime' : grantDays} access to ${selected.full_name}. It is recorded in the audit log.`,
              run: () => act(`/api/admin/users/${selected.id}/grant`, { days: grantDays === 'lifetime' ? null : Number(grantDays), reason: grantReason || 'administrative grant' }, 'Access granted'),
            })}>Grant access</Button>
          </div>
        </div>
        <div className="row">
          <Button size="sm" disabled={busy} onClick={() => setConfirmAction({
            title: 'Extend access?', message: `Add 30 days to ${selected.full_name}'s current subscription.`,
            run: () => act(`/api/admin/users/${selected.id}/extend`, { days: 30 }, 'Access extended'),
          })}><Icon name="clock" size={15} /> Extend 30 days</Button>
          {selected.is_active ? <Button size="sm" variant="danger" disabled={busy} onClick={() => setConfirmAction({
            title: 'Suspend account?', message: `${selected.full_name} will lose access immediately and all sessions will be revoked.`,
            run: () => actSafe(`/api/admin/users/${selected.id}`, { is_active: false }, 'Account suspended'),
          })}><Icon name="lock" size={15} /> Suspend</Button>
            : <Button size="sm" disabled={busy} onClick={() => actSafe(`/api/admin/users/${selected.id}`, { is_active: true }, 'Account reactivated')}>Reactivate</Button>}
          {me?.role === 'super_admin' && <Select aria-label="Change role" onChange={(e) => {
            if (!e.target.value) return;
            setConfirmAction({
              title: 'Change role?', message: `Change ${selected.full_name}'s role to ${e.target.value}. Role changes are audited.`,
              run: () => actSafe(`/api/admin/users/${selected.id}`, { role: e.target.value }, 'Role updated'),
            });
          }} defaultValue=""><option value="">Change role…</option><option value="student">Student</option><option value="support_admin">Support admin</option><option value="admin">Admin</option><option value="super_admin">Super admin</option></Select>}
        </div>
        <div>
          <div className="section-head"><h3>Subscription history</h3></div>
          {(detail.subscriptions || []).map((s: AnyRow) => <div key={s.id} className="question-row" style={{ marginBottom: 6 }}>
            <span className="question-row__text tiny"><strong>{s.plan_type}</strong> · {s.reason}<div className="dim">{new Date(s.created_at).toLocaleString('en-IN')} · {s.expires_at ? `expires ${new Date(s.expires_at).toLocaleDateString('en-IN')}` : 'lifetime'}</div></span>
            <Badge tone={s.active ? 'success' : 'muted'}>{s.active ? 'active' : 'inactive'}</Badge>
          </div>)}
        </div>
      </div> : <Spinner />}
    </Modal>

    <ConfirmDialog open={!!confirmAction} onClose={() => setConfirmAction(null)} danger
      title={confirmAction?.title || 'Confirm'} message={confirmAction?.message || ''} confirmLabel="Confirm"
      onConfirm={async () => { if (confirmAction) await confirmAction.run(); setConfirmAction(null); }} />

    <ToastBridge />
  </AppLayout>;

  async function actSafe(path: string, body: unknown, message: string) {
    setBusy(true);
    try { await api(path, { method: 'PATCH', body }); reload(); if (selected) await openUser(selected);
      window.dispatchEvent(new CustomEvent('pp-toast', { detail: { message, kind: 'success' } })); }
    catch (e: any) { window.dispatchEvent(new CustomEvent('pp-toast', { detail: { message: e.message, kind: 'error' } })); }
    finally { setBusy(false); }
  }
}

/* A tiny bridge that renders toasts dispatched from admin callbacks. */
function ToastBridge() {
  const { notify } = useApp();
  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail?.message) notify(detail.message, detail.kind || 'success');
    };
    window.addEventListener('pp-toast', handler);
    return () => window.removeEventListener('pp-toast', handler);
  }, [notify]);
  return null;
}

/* ---------------------------- Subscriptions ---------------------------- */
export function AdminSubscriptions() {
  const { notify } = useApp();
  const { data: config, reload: reloadConfig } = useLoad<any>('/api/admin/config');
  const { data: codes, reload: reloadCodes } = useLoad<any>('/api/admin/codes');
  const { data: grants } = useLoad<any>('/api/admin/grants');
  const { data: users } = useLoad<any>('/api/admin/users?limit=200');
  const [selectedUsers, setSelectedUsers] = useState<string[]>([]);
  const [days, setDays] = useState('30');
  const [reason, setReason] = useState('');
  const [code, setCode] = useState('');
  const [codeDays, setCodeDays] = useState('30');
  const [maxUses, setMaxUses] = useState('10');
  const [busy, setBusy] = useState(false);

  const saveConfig = async (patch: AnyRow) => {
    setBusy(true);
    try { await api('/api/admin/config', { method: 'PATCH', body: patch }); reloadConfig(); notify('Configuration saved and audited.', 'success'); }
    catch (e: any) { notify(e.message || 'Save failed', 'error'); }
    finally { setBusy(false); }
  };

  const bulkGrant = async () => {
    setBusy(true);
    try {
      const result = await api<{ granted: number }>('/api/admin/grants/bulk', { method: 'POST',
        body: { user_ids: selectedUsers, days: days === 'lifetime' ? null : Number(days), reason: reason || 'bulk grant' } });
      notify(`${result.granted} users granted access.`, 'success'); setSelectedUsers([]);
    } catch (e: any) { notify(e.message || 'Grant failed', 'error'); }
    finally { setBusy(false); }
  };

  const createCode = async () => {
    setBusy(true);
    try {
      await api('/api/admin/codes', { method: 'POST', body: { code, duration_days: Number(codeDays), max_uses: Number(maxUses), note: reason || 'promotion' } });
      setCode(''); reloadCodes(); notify('Code created.', 'success');
    } catch (e: any) { notify(e.message || 'Could not create code', 'error'); }
    finally { setBusy(false); }
  };

  return <AppLayout role="admin" title="Subscriptions" subtitle="Centralized pricing, grants and promo codes">
    <PageHead title="Subscriptions" subtitle="Pricing is configured here — never hardcoded in the app." />
    <div className="grid grid--2">
      <Card>
        <div className="section-head" style={{ marginTop: 0 }}><h2>Plan configuration</h2><Badge tone="success" dot>Live config</Badge></div>
        {!config ? <Spinner /> : <div className="stack">
          <div className="grid grid--2">
            <Field label="Product name"><Input defaultValue={config.config.product_name} id="cfg-name" /></Field>
            <Field label="Price (paise)"><Input type="number" defaultValue={config.config.price_paise} id="cfg-price" /></Field>
            <Field label="Duration (days)"><Input type="number" defaultValue={config.config.duration_days} id="cfg-days" /></Field>
            <Field label="Upload limit (MB)"><Input type="number" defaultValue={config.config.upload_limit_mb} id="cfg-upload" /></Field>
          </div>
          <div className="row">
            <label className="row" style={{ gap: 8 }}><input type="checkbox" defaultChecked={config.config.paid_enabled === 'true'} id="cfg-paid" /> Paid subscriptions enabled</label>
            <label className="row" style={{ gap: 8 }}><input type="checkbox" defaultChecked={config.config.registration_enabled === 'true'} id="cfg-reg" /> Registration open</label>
          </div>
          <Button variant="primary" disabled={busy} onClick={() => {
            const value = (id: string) => (document.getElementById(id) as HTMLInputElement)?.value;
            const checked = (id: string) => (document.getElementById(id) as HTMLInputElement)?.checked;
            void saveConfig({ product_name: value('cfg-name'), price_paise: Number(value('cfg-price')),
              duration_days: Number(value('cfg-days')), upload_limit_mb: Number(value('cfg-upload')),
              paid_enabled: String(checked('cfg-paid')), registration_enabled: String(checked('cfg-reg')) });
          }}>Save configuration</Button>
          <p className="dim tiny" style={{ margin: 0 }}>Every change is written to the audit log with your identity.</p>
        </div>}
      </Card>

      <Card>
        <div className="section-head" style={{ marginTop: 0 }}><h2>Free access grants</h2></div>
        <div className="stack">
          <Field label="Select users" hint="Hold Ctrl/Cmd to select multiple — or use the bulk tool below">
            <select multiple size={6} className="glass-select" value={selectedUsers}
              onChange={(e) => setSelectedUsers(Array.from(e.target.selectedOptions).map((o) => o.value))}>
              {(users?.users || []).map((u: AnyRow) => <option key={u.id} value={u.id}>{u.full_name} · {u.email}</option>)}
            </select>
          </Field>
          <div className="row">
            <Select value={days} onChange={(e) => setDays(e.target.value)} aria-label="Bulk grant duration">
              {[7, 30, 90, 180, 365].map((d) => <option key={d} value={d}>{d} days</option>)}
              <option value="lifetime">Lifetime</option>
            </Select>
            <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (audited)" aria-label="Reason" />
          </div>
          <Button variant="primary" disabled={busy || !selectedUsers.length} onClick={() => void bulkGrant()}>
            <Icon name="sparkle" size={16} /> Grant selected users
          </Button>
          {(grants?.grants || []).length > 0 && <div>
            <div className="section-head"><h3>Recent grants</h3></div>
            {grants.grants.slice(0, 4).map((g: AnyRow) => <div key={g.id} className="question-row" style={{ marginBottom: 6, padding: '8px 10px' }}>
              <span className="question-row__text tiny"><strong>{g.full_name}</strong> · {g.days === null ? 'lifetime' : `${g.days} days`} · {g.reason}</span>
            </div>)}
          </div>}
        </div>
      </Card>
    </div>

    <Card style={{ marginTop: 24 }}>
      <div className="section-head" style={{ marginTop: 0 }}><h2>Promotional codes</h2></div>
      <div className="filter-bar">
        <Input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="CODE2026" aria-label="Code" />
        <Select value={codeDays} onChange={(e) => setCodeDays(e.target.value)} aria-label="Code duration">
          {[7, 30, 90, 180, 365].map((d) => <option key={d} value={d}>{d} days</option>)}
        </Select>
        <Input type="number" value={maxUses} onChange={(e) => setMaxUses(e.target.value)} style={{ width: 110 }} aria-label="Maximum uses" />
        <Button variant="primary" disabled={busy || !code.trim()} onClick={() => void createCode()}><Icon name="plus" size={15} /> Create code</Button>
      </div>
      {!codes ? <Spinner /> : <div className="table-wrap"><table className="data-table">
        <thead><tr><th>Code</th><th>Duration</th><th>Uses</th><th>Expires</th><th>Status</th></tr></thead>
        <tbody>{(codes.codes || []).map((c: AnyRow) => <tr key={c.code}>
          <td><strong className="mono">{c.code}</strong></td><td>{c.duration_days} days</td>
          <td className="mono">{c.uses} / {c.max_uses}</td><td>{c.expires_at ? new Date(c.expires_at).toLocaleDateString('en-IN') : 'no expiry'}</td>
          <td><Badge tone={c.active ? 'success' : 'muted'}>{c.active ? 'active' : 'disabled'}</Badge></td>
        </tr>)}</tbody>
      </table></div>}
    </Card>
  </AppLayout>;
}

/* -------------------------------- Payments -------------------------------- */
export function AdminPayments() {
  const { notify } = useApp();
  const { data, reload } = useLoad<any>('/api/admin/payments');
  const [target, setTarget] = useState<AnyRow | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  const refund = async () => {
    if (!target) return;
    setBusy(true);
    try {
      const result = await api<{ status?: string }>(`/api/admin/payments/${target.id}/refund`, { method: 'POST', body: { reason: reason || 'administrative refund' } });
      notify(result.status === 'manual-review' ? 'Refund recorded for manual processing.' : 'Refund processed and audited.', result.status === 'manual-review' ? 'info' : 'success');
      reload();
    }
    catch (e: any) { notify(e.message || 'Refund failed', 'error'); }
    finally { setBusy(false); setTarget(null); setReason(''); }
  };

  return <AppLayout role="admin" title="Payments" subtitle="Transactions, statuses and audited refunds">
    <PageHead title="Payment administration" subtitle="Subscriptions activate only after server-side verification." />
    <div className="grid grid--3" style={{ marginBottom: 20 }}>
      <StatCard label="Captured" value={(data?.payments || []).filter((p: AnyRow) => p.status === 'captured').length} icon="check" tone="success" />
      <StatCard label="Refunded" value={(data?.refunds || []).length} icon="refresh" tone="warning" />
      <StatCard label="Failed" value={(data?.payments || []).filter((p: AnyRow) => p.status === 'failed').length} icon="alert" tone="error" />
    </div>
    <Card className="glass-card--flush">
      {!data ? <div style={{ padding: 24 }}><Spinner /></div> : <div className="table-wrap" style={{ border: 0 }}>
        <table className="data-table">
          <thead><tr><th>ID</th><th>User</th><th>Amount</th><th>Status</th><th>Gateway ref</th><th>Date</th><th></th></tr></thead>
          <tbody>{(data.payments || []).map((p: AnyRow) => <tr key={p.id}>
            <td className="mono tiny">{p.id}</td>
            <td><strong>{p.full_name}</strong><div className="dim tiny">{p.email}</div></td>
            <td className="mono">{rupees(p.amount_paise)}</td>
            <td>{statusBadge(p.status)}</td>
            <td className="mono tiny">{p.gateway_ref || '—'}</td>
            <td className="tiny">{new Date(p.created_at).toLocaleString('en-IN')}</td>
            <td>{p.status === 'captured' ? <Button size="sm" variant="danger" onClick={() => setTarget(p)}>Refund</Button> : '—'}</td>
          </tr>)}</tbody>
        </table>
      </div>}
    </Card>
    <Modal open={!!target} onClose={() => setTarget(null)} title="Confirm refund"
      actions={<>
        <Button variant="subtle" onClick={() => setTarget(null)}>Cancel</Button>
        <Button variant="danger" disabled={busy || !reason.trim()} onClick={() => void refund()}>Process refund</Button>
      </>}>
      <p>Refund <strong>{rupees(target?.amount_paise || 0)}</strong> to <strong>{target?.full_name || 'this user'}</strong> through the payment provider. This action is recorded in the audit log.</p>
      <Field label="Reason"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why is this being refunded?" /></Field>
    </Modal>
  </AppLayout>;
}

/* -------------------------------- Platform -------------------------------- */
export function AdminPlatform() {
  const { notify } = useApp();
  const { data, reload } = useLoad<any>('/api/admin/config');
  const { data: announcements, reload: reloadAnnouncements } = useLoad<any>('/api/admin/announcements');
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const values = data?.config || {};

  const save = async (patch: AnyRow) => {
    setBusy(true);
    try { await api('/api/admin/config', { method: 'PATCH', body: patch }); await reload(); notify('Settings saved and audited.', 'success'); }
    catch (e: any) { notify(e.message || 'Save failed', 'error'); }
    finally { setBusy(false); }
  };

  return <AppLayout role="admin" title="Platform settings" subtitle="Configure the product without touching code">
    <PageHead title="Platform settings" subtitle="Sensitive provider credentials live in deployment secrets and are never displayed here." />
    <div className="grid grid--2">
      <Card>
        <div className="section-head" style={{ marginTop: 0 }}><h2>General</h2></div>
        <div className="stack">
          <Field label="Support email"><Input key={`s-${values.support_email}`} defaultValue={values.support_email} id="p-support" /></Field>
          <Field label="Terms URL"><Input key={`t-${values.terms_url}`} defaultValue={values.terms_url} id="p-terms" /></Field>
          <Field label="Privacy URL"><Input key={`pv-${values.privacy_url}`} defaultValue={values.privacy_url} id="p-privacy" /></Field>
          <Field label="AI provider" hint="Keys are set in deployment secrets, never in the browser">
            <Select key={`a-${values.ai_provider}`} defaultValue={values.ai_provider} id="p-ai">
              <option value="offline">On-device outlines</option><option value="openai_compatible">OpenAI-compatible endpoint</option>
            </Select>
          </Field>
          <Field label="Payment provider">
            <Select key={`pay-${values.payment_provider}`} defaultValue={values.payment_provider} id="p-pay">
              <option value="sandbox">Sandbox (test)</option><option value="razorpay">Razorpay (needs server keys)</option>
            </Select>
          </Field>
          <Button variant="primary" disabled={busy} onClick={() => {
            const value = (id: string) => (document.getElementById(id) as HTMLInputElement)?.value;
            void save({ support_email: value('p-support'), terms_url: value('p-terms'), privacy_url: value('p-privacy'),
              ai_provider: value('p-ai'), payment_provider: value('p-pay') });
          }}>Save settings</Button>
          <p className="dim tiny" style={{ margin: 0 }}>AI key configured: {values.ai_key_configured ? 'yes' : 'no'} · Payment keys configured: {values.payment_key_configured ? 'yes' : 'no'}</p>
        </div>
      </Card>
      <div className="stack">
        <Card>
          <div className="section-head" style={{ marginTop: 0 }}><h2>Safety switches</h2></div>
          <div className="question-list">
            {[['maintenance_mode', 'Maintenance mode', 'Blocks student access while you work.'],
              ['registration_enabled', 'Registration', 'Allow new students to sign up.'],
              ['paid_enabled', 'Paid subscriptions', 'Allow purchases (price from config).']].map(([key, label, hint]) => <div key={key} className="question-row" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
              <div className="row"><strong style={{ flex: 1, fontSize: '0.88rem' }}>{label}</strong>
                <button className={`glass-button glass-button--sm ${values[key] === 'true' ? 'glass-button--primary' : ''}`}
                  disabled={busy} onClick={() => void save({ [key]: String(values[key] !== 'true') })}>
                  {values[key] === 'true' ? 'On' : 'Off'}
                </button></div>
              <span className="dim tiny">{hint}</span>
            </div>)}
          </div>
        </Card>
        <Card>
          <div className="section-head" style={{ marginTop: 0 }}><h2>Announcement banner</h2></div>
          <div className="stack">
            <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Short title" aria-label="Announcement title" />
            <Textarea value={body} onChange={(e) => setBody(e.target.value)} placeholder="Message shown to students" aria-label="Announcement message" />
            <Button disabled={busy || !title.trim() || !body.trim()} onClick={async () => {
              try { await api('/api/admin/announcements', { method: 'POST', body: { title, body } });
                setTitle(''); setBody(''); reloadAnnouncements(); notify('Announcement published.', 'success'); }
              catch (e: any) { notify(e.message || 'Failed to publish', 'error'); }
            }}>Publish announcement</Button>
            {(announcements?.announcements || []).map((a: AnyRow) => <div key={a.id} className="question-row" style={{ padding: '8px 10px' }}>
              <span className="question-row__text tiny"><strong>{a.title}</strong><div className="dim">{a.body}</div></span>
            </div>)}
          </div>
        </Card>
      </div>
    </div>
  </AppLayout>;
}

/* ------------------------------- Security ------------------------------- */
export function AdminSecurity() {
  const { user: me } = useApp();
  const { data: users } = useLoad<any>('/api/admin/users?limit=200');
  const { data: audit } = useLoad<any>('/api/admin/audit');
  const roles = [
    { role: 'Super Admin', who: 'Platform owner', power: 'Full control: admins, pricing, payments, config, audit' },
    { role: 'Admin', who: 'Operations team', power: 'Users, subscriptions, payments, platform settings' },
    { role: 'Support Admin', who: 'Support team', power: 'Read-only support context; no grants, refunds or config' },
  ];
  return <AppLayout role="admin" title="Roles & security" subtitle="Authorization is enforced on the backend">
    <PageHead title="Administrative roles" subtitle="Only the Super Admin can create or promote administrators." />
    <div className="grid grid--3">
      {roles.map((r) => <Card key={r.role}>
        <Icon name="shield" size={22} />
        <h3 style={{ margin: '12px 0 6px', fontSize: '1rem' }}>{r.role}</h3>
        <Badge tone="muted">{r.who}</Badge>
        <p className="muted tiny" style={{ margin: '12px 0 0' }}>{r.power}</p>
      </Card>)}
    </div>
    <Card style={{ marginTop: 24 }}>
      <div className="section-head" style={{ marginTop: 0 }}><h2>Administrators</h2><span className="dim tiny">{me?.role === 'super_admin' ? 'You can change roles here' : 'Super Admin only'}</span></div>
      <div className="table-wrap"><table className="data-table">
        <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th></tr></thead>
        <tbody>{(users?.users || []).filter((u: AnyRow) => u.role !== 'student').map((u: AnyRow) => <tr key={u.id}>
          <td><strong>{u.full_name}</strong></td><td className="tiny">{u.email}</td><td>{roleBadge(u.role)}</td>
          <td><Badge tone={u.is_active ? 'success' : 'error'} dot>{u.is_active ? 'active' : 'suspended'}</Badge></td>
        </tr>)}</tbody>
      </table></div>
      <p className="dim tiny">Change roles in <strong>Users → Manage</strong>. Backend guards reject unauthorized attempts.</p>
    </Card>
    <Card style={{ marginTop: 24 }}>
      <div className="section-head" style={{ marginTop: 0 }}><h2>Recent sensitive actions</h2></div>
      {(audit?.logs || []).filter((l: AnyRow) => ['subscription_grant', 'subscription_revoke', 'refund', 'role_change', 'user_update', 'config_change'].includes(l.action)).slice(0, 8).map((l: AnyRow) => (
        <div key={l.id} className="question-row" style={{ marginBottom: 6 }}>
          <span className="question-row__text tiny"><strong>{l.action.replace('_', ' ')}</strong> · {l.detail}<div className="dim">{l.actor_role} · {new Date(l.created_at).toLocaleString('en-IN')}</div></span>
        </div>
      ))}
    </Card>
  </AppLayout>;
}

/* -------------------------------- Audit -------------------------------- */
export function AdminAudit() {
  const { data, error } = useLoad<any>('/api/admin/audit');
  const [filter, setFilter] = useState('');
  const logs = (data?.logs || []).filter((l: AnyRow) => l.action.includes(filter.toLowerCase()));
  return <AppLayout role="admin" title="Audit history" subtitle="Append-only record of administrative actions">
    <PageHead title="Audit history" subtitle="These records cannot be edited or deleted through the admin interface."
      action={<Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by action…" aria-label="Filter audit log" />} />
    {error && <div className="announcement"><Icon name="alert" size={16} />{error}</div>}
    <Card className="glass-card--flush">
      {!data ? <div style={{ padding: 24 }}><Spinner /></div> : <div className="table-wrap" style={{ border: 0 }}>
        <table className="data-table">
          <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Details</th></tr></thead>
          <tbody>{logs.map((l: AnyRow) => <tr key={l.id}>
            <td className="tiny">{new Date(l.created_at).toLocaleString('en-IN')}</td>
            <td><strong className="tiny">{l.actor_role}</strong><div className="dim tiny">{l.actor_id}</div></td>
            <td><Badge tone="muted">{l.action.replace('_', ' ')}</Badge></td>
            <td className="mono tiny">{l.target_type} {l.target_id ? `· ${l.target_id.slice(0, 12)}` : ''}</td>
            <td className="tiny">{l.detail || '—'}</td>
          </tr>)}</tbody>
        </table>
      </div>}
    </Card>
  </AppLayout>;
}
