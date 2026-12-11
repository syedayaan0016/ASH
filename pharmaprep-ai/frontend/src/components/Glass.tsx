import React, { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { modalVariants, spring, useMotion } from '../lib/motion';
import { useApp } from '../lib/store';

/* ---------------- Icons (inline SVG, no icon dependency) ---------------- */
const PATHS: Record<string, React.ReactNode> = {
  home: <><path d="M3 10.5 12 3l9 7.5" /><path d="M5 9.5V21h14V9.5" /><path d="M9 21v-7h6v7" /></>,
  upload: <><path d="M12 16V4" /><path d="m7 9 5-5 5 5" /><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" /></>,
  book: <><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v18H6.5A2.5 2.5 0 0 1 4 18.5z" /><path d="M4 18.5A2.5 2.5 0 0 1 6.5 16H20" /></>,
  chart: <><path d="M4 20V10" /><path d="M10 20V4" /><path d="M16 20v-7" /><path d="M22 20H2" /></>,
  card: <><rect x="2" y="5" width="20" height="14" rx="3" /><path d="M2 10h20" /></>,
  user: <><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>,
  users: <><circle cx="9" cy="8" r="3.5" /><path d="M2.5 21a6.5 6.5 0 0 1 13 0" /><path d="M17 5.5a3.5 3.5 0 0 1 0 7" /><path d="M18 15a6 6 0 0 1 3.5 6" /></>,
  settings: <><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.88l.06.06-2.83 2.83-.06-.06A1.7 1.7 0 0 0 15 19.4a1.7 1.7 0 0 0-1 1.56V21h-4v-.04A1.7 1.7 0 0 0 9 19.4a1.7 1.7 0 0 0-1.88.34l-.06.06-2.83-2.83.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.56-1H3v-4h.04A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.34-1.88l-.06-.06 2.83-2.83.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.56V3h4v.04A1.7 1.7 0 0 0 15 4.6a1.7 1.7 0 0 0 1.88-.34l.06-.06 2.83 2.83-.06.06A1.7 1.7 0 0 0 19.4 9v.04A1.7 1.7 0 0 0 21 10h.04v4H21a1.7 1.7 0 0 0-1.6 1z" /></>,
  shield: <><path d="M12 3 4 6v6c0 5 3.4 8.6 8 9 4.6-.4 8-4 8-9V6z" /><path d="m9 12 2 2 4-4" /></>,
  logout: <><path d="M10 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h5" /><path d="m14 8 4 4-4 4" /><path d="M18 12H9" /></>,
  plus: <><path d="M12 5v14" /><path d="M5 12h14" /></>,
  search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 4.5 4.5" /></>,
  check: <path d="m5 12 5 5L20 7" />,
  x: <><path d="M6 6l12 12" /><path d="M18 6 6 18" /></>,
  edit: <><path d="M12 20h9" /><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" /></>,
  copy: <><rect x="9" y="9" width="12" height="12" rx="2" /><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" /></>,
  download: <><path d="M12 3v12" /><path d="m7 11 5 5 5-5" /><path d="M4 20h16" /></>,
  refresh: <><path d="M20 11a8 8 0 1 0-2.3 5.7" /><path d="M20 4v7h-7" /></>,
  sparkle: <><path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" /><path d="m19 16 .8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z" /></>,
  chevron: <path d="m9 6 6 6-6 6" />,
  alert: <><path d="M12 4 2.5 20h19z" /><path d="M12 10v5" /><path d="M12 18h.01" /></>,
  clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3.5 2" /></>,
  folder: <path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />,
  file: <><path d="M6 3h8l4 4v14H6z" /><path d="M14 3v4h4" /></>,
  menu: <><path d="M4 7h16" /><path d="M4 12h16" /><path d="M4 17h16" /></>,
  bell: <><path d="M18 9a6 6 0 1 0-12 0c0 7-3 7-3 8h18c0-1-3-1-3-8" /><path d="M10 21h4" /></>,
  trophy: <><path d="M7 4h10v5a5 5 0 0 1-10 0z" /><path d="M7 6H4v2a3 3 0 0 0 3 3" /><path d="M17 6h3v2a3 3 0 0 1-3 3" /><path d="M12 14v4" /><path d="M8 21h8" /></>,
  eye: <><path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6-10-6-10-6" /><circle cx="12" cy="12" r="2.5" /></>,
  lock: <><rect x="4" y="10" width="16" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></>,
  mail: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3 7 9 6 9-6" /></>,
  bookOpen: <><path d="M12 6c-2.5-2-5.5-2-9-1v14c3.5-1 6.5-1 9 1 2.5-2 5.5-2 9-1V5c-3.5-1-6.5-1-9 1" /><path d="M12 6v14" /></>,
  target: <><circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="5" /><circle cx="12" cy="12" r="1" /></>,
};

export function Icon({ name, size = 20, className = '', style }: { name: string; size?: number; className?: string; style?: React.CSSProperties }) {
  return (
    <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none"
         stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"
         aria-hidden="true" style={{ flexShrink: 0 }}>
      {PATHS[name] || PATHS.sparkle}
    </svg>
  );
}

/* ---------------- Primitives ---------------- */
export function Card({ children, className = '', tight = false, flush = false, ...rest }:
  React.HTMLAttributes<HTMLDivElement> & { tight?: boolean; flush?: boolean }) {
  return <div className={`glass glass-card ${tight ? 'glass-card--tight' : ''} ${flush ? 'glass-card--flush' : ''} ${className}`} {...rest}>{children}</div>;
}

type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'default' | 'primary' | 'subtle' | 'danger';
  size?: 'sm' | 'md' | 'lg'; block?: boolean; icon?: boolean;
};
export function Button({ variant = 'default', size = 'md', block, icon, className = '', children, ...rest }: ButtonProps) {
  return (
    <button className={`glass-button ${variant !== 'default' ? `glass-button--${variant}` : ''} ${size !== 'md' ? `glass-button--${size}` : ''} ${block ? 'glass-button--block' : ''} ${icon ? 'glass-button--icon' : ''} ${className}`} {...rest}>
      {children}
    </button>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return <div className="glass-field"><label>{label}</label>{children}{hint && <span className="glass-field__hint">{hint}</span>}</div>;
}

export const Input = (props: React.InputHTMLAttributes<HTMLInputElement>) => <input className="glass-input" {...props} />;
export const Textarea = (props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea className="glass-textarea" {...props} />;
export const Select = (props: React.SelectHTMLAttributes<HTMLSelectElement>) => <select className="glass-select" {...props} />;

export function Badge({ children, tone = 'accent', dot = false }:
  { children: React.ReactNode; tone?: 'accent' | 'success' | 'warning' | 'error' | 'muted'; dot?: boolean }) {
  return <span className={`glass-badge ${tone !== 'accent' ? `glass-badge--${tone}` : ''}`}>
    {dot && <span className="glass-dot" />}{children}
  </span>;
}

export function Progress({ value, tone = 'accent', label }: { value: number; tone?: 'accent' | 'success'; label?: string }) {
  const pct = Math.max(0, Math.min(100, value));
  return <div>
    {label && <div className="glass-progress__label"><span>{label}</span><span className="mono">{Math.round(pct)}%</span></div>}
    <div className="glass-progress" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
      <div className={`glass-progress__fill ${tone === 'success' ? 'glass-progress__fill--success' : ''}`} style={{ width: `${pct}%` }} />
    </div>
  </div>;
}

export function Modal({ open, onClose, title, children, actions, danger = false }: {
  open: boolean; onClose: () => void; title: string; children: React.ReactNode;
  actions?: React.ReactNode; danger?: boolean;
}) {
  const motionApi = useMotion();
  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="glass-modal__backdrop" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
                    onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
          <motion.div className="glass-modal" role="dialog" aria-modal="true" aria-label={title}
                      variants={motionApi.modal} initial="initial" animate="animate" exit="exit">
            <div className="glass-modal__head">
              <h3 className="glass-modal__title">{title}</h3>
              <Button variant="subtle" size="sm" icon onClick={onClose} aria-label="Close dialog"><Icon name="x" size={18} /></Button>
            </div>
            <div className="glass-modal__body">{children}</div>
            {actions && <div className="glass-modal__actions">{actions}</div>}
            {danger && <span className="sr-only">This action may not be reversible.</span>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export function ConfirmDialog({ open, onClose, onConfirm, title, message, confirmLabel = 'Confirm', danger = true }: {
  open: boolean; onClose: () => void; onConfirm: () => void | Promise<void>;
  title: string; message: string; confirmLabel?: string; danger?: boolean;
}) {
  return <Modal open={open} onClose={onClose} title={title}
    actions={<>
      <Button variant="subtle" onClick={onClose}>Cancel</Button>
      <Button variant={danger ? 'danger' : 'primary'} onClick={() => { void onConfirm(); onClose(); }}>{confirmLabel}</Button>
    </>}>
    <p style={{ margin: 0 }}>{message}</p>
  </Modal>;
}

export function ToastStack() {
  const { toasts, dismiss } = useApp();
  return <div className="glass-toast-stack" aria-live="polite">
    <AnimatePresence>
      {toasts.map((toast) => (
        <motion.div key={toast.id} className={`glass-toast glass-toast--${toast.kind}`}
                    initial={{ opacity: 0, x: 40, scale: 0.96 }} animate={{ opacity: 1, x: 0, scale: 1 }}
                    exit={{ opacity: 0, x: 30 }} transition={spring}>
          <Icon name={toast.kind === 'error' ? 'alert' : toast.kind === 'success' ? 'check' : 'bell'} size={18} />
          <span style={{ flex: 1 }}>{toast.message}</span>
          <button className="glass-button glass-button--subtle glass-button--sm glass-button--icon" onClick={() => dismiss(toast.id)} aria-label="Dismiss notification">
            <Icon name="x" size={15} />
          </button>
        </motion.div>
      ))}
    </AnimatePresence>
  </div>;
}

export function UploadZone({ onFile, accept, disabled }: { onFile: (file: File) => void; accept: string; disabled?: boolean }) {
  const [active, setActive] = useState(false);
  return (
    <div className={`glass-upload-zone ${active ? 'glass-upload-zone--active' : ''}`}
         onDragOver={(e) => { e.preventDefault(); setActive(true); }}
         onDragLeave={() => setActive(false)}
         onDrop={(e) => { e.preventDefault(); setActive(false); const f = e.dataTransfer.files?.[0]; if (f) onFile(f); }}>
      <input type="file" accept={accept} disabled={disabled} onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); }} aria-label="Choose a question paper" />
      <div className="glass-upload-zone__icon"><Icon name="upload" size={30} /></div>
      <div>
        <strong style={{ display: 'block', fontSize: '1.02rem' }}>Drop your question paper here</strong>
        <span className="muted" style={{ fontSize: '0.84rem' }}>or tap to browse · PDF, JPG, PNG, TXT, MD</span>
      </div>
      <span className="glass-badge glass-badge--muted">Your files stay private to your account</span>
    </div>
  );
}

export function StatCard({ label, value, foot, icon, tone }: { label: string; value: React.ReactNode; foot?: string; icon?: string; tone?: 'success' | 'warning' | 'error' }) {
  return <Card tight className="glass-stat-card">
    <div className="row" style={{ justifyContent: 'space-between' }}>
      <span className="glass-stat-card__label">{label}</span>
      {icon && <span className="glass-stat-card__icon" style={{ color: tone === 'success' ? 'var(--success)' : tone === 'warning' ? 'var(--warning)' : tone === 'error' ? 'var(--error)' : undefined }}><Icon name={icon} size={18} /></span>}
    </div>
    <span className="glass-stat-card__value mono">{value}</span>
    {foot && <span className="glass-stat-card__foot">{foot}</span>}
  </Card>;
}

export function ChartCard({ title, action, children }: { title: string; action?: React.ReactNode; children: React.ReactNode }) {
  return <Card className="glass-chart-card">
    <div className="glass-chart-card__head"><h3 style={{ margin: 0, fontSize: '0.98rem' }}>{title}</h3>{action}</div>
    {children}
  </Card>;
}

export function Tabs({ tabs, active, onChange }: { tabs: { id: string; label: string }[]; active: string; onChange: (id: string) => void }) {
  return <div className="glass-tab-bar" role="tablist">
    {tabs.map((tab) => (
      <button key={tab.id} role="tab" aria-selected={active === tab.id}
              className={`glass-tab-bar__tab ${active === tab.id ? 'glass-tab-bar__tab--active' : ''}`}
              onClick={() => onChange(tab.id)}>{tab.label}</button>
    ))}
  </div>;
}

export function EmptyState({ icon = 'folder', title, message, action }: { icon?: string; title: string; message: string; action?: React.ReactNode }) {
  return <div className="empty-state">
    <div className="empty-state__icon"><Icon name={icon} size={28} /></div>
    <h3 style={{ margin: '0 0 6px', fontSize: '1.05rem' }}>{title}</h3>
    <p className="muted" style={{ margin: '0 auto var(--s-4)', maxWidth: 420, fontSize: '0.88rem' }}>{message}</p>
    {action}
  </div>;
}

export function Spinner({ label }: { label?: string }) {
  return <span className="row" style={{ gap: 10 }}><span className="glass-spinner" />{label && <span className="muted tiny">{label}</span>}</span>;
}

export function Skeleton({ height = 14, width = '100%' }: { height?: number; width?: string | number }) {
  return <div className="glass-skeleton" style={{ height, width }} />;
}

export function Dropdown({ trigger, children }: { trigger: React.ReactNode; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const ref = React.useRef<HTMLDivElement>(null);
  useEffect(() => {
    const handler = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);
  return <div className="glass-dropdown" ref={ref}>
    <div onClick={() => setOpen((v) => !v)}>{trigger}</div>
    {open && <div className="glass-dropdown__menu" role="menu">{children}</div>}
  </div>;
}
