import React, { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Badge, Button, Dropdown, Icon, ToastStack } from './Glass';
import { useMotion } from '../lib/motion';
import { useApp } from '../lib/store';

export function navigate(path: string) {
  if (window.location.hash === `#${path}`) window.dispatchEvent(new HashChangeEvent('hashchange'));
  else window.location.hash = path;
}

export function useRoute() {
  const [hash, setHash] = useState('/landing');
  useEffect(() => {
    const onChange = () => setHash(window.location.hash.replace(/^#/, '') || '/landing');
    onChange();
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);
  return hash;
}

type NavItem = { path: string; label: string; icon: string; group?: string };

const STUDENT_NAV: NavItem[] = [
  { path: '/app/dashboard', label: 'Dashboard', icon: 'home', group: 'Learn' },
  { path: '/app/study', label: 'Study', icon: 'upload' },
  { path: '/app/library', label: 'My documents', icon: 'folder' },
  { path: '/app/progress', label: 'Progress', icon: 'trophy', group: 'Your journey' },
  { path: '/app/subscription', label: 'Subscription', icon: 'card' },
  { path: '/app/profile', label: 'Profile', icon: 'user' },
  { path: '/app/support', label: 'Help & support', icon: 'mail' },
];

const ADMIN_NAV: NavItem[] = [
  { path: '/admin/overview', label: 'Overview', icon: 'chart', group: 'Platform' },
  { path: '/admin/users', label: 'Users', icon: 'users' },
  { path: '/admin/subscriptions', label: 'Subscriptions', icon: 'card' },
  { path: '/admin/payments', label: 'Payments', icon: 'download', group: 'Operations' },
  { path: '/admin/platform', label: 'Platform settings', icon: 'settings' },
  { path: '/admin/security', label: 'Roles & security', icon: 'shield' },
  { path: '/admin/audit', label: 'Audit history', icon: 'clock' },
];

function Brand() {
  return <div className="glass-sidebar__brand">
    <div className="glass-sidebar__brand-mark"><Icon name="sparkle" size={20} /></div>
    <div><div style={{ lineHeight: 1.1 }}>PharmaPrep</div><div className="dim" style={{ fontSize: '0.68rem', letterSpacing: '0.14em' }}>AI</div></div>
  </div>;
}

function Sidebar({ items, active }: { items: NavItem[]; active: string }) {
  const { user, logout } = useApp();
  let lastGroup = '';
  return <aside className="glass-sidebar app-sidebar-wrap">
    <Brand />
    <nav aria-label="Main navigation" style={{ display: 'flex', flexDirection: 'column', gap: 2, flex: 1 }}>
      {items.map((item) => {
        const group = item.group && item.group !== lastGroup ? item.group : '';
        if (item.group) lastGroup = item.group;
        return <React.Fragment key={item.path}>
          {group && <div className="glass-sidebar__group">{group}</div>}
          <button className={`glass-sidebar__link ${active.startsWith(item.path) ? 'glass-sidebar__link--active' : ''}`}
                  onClick={() => navigate(item.path)} aria-current={active.startsWith(item.path) ? 'page' : undefined}>
            <Icon name={item.icon} size={18} />{item.label}
          </button>
        </React.Fragment>;
      })}
    </nav>
    <div className="glass-sidebar__foot">
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ color: 'var(--text)', fontSize: '0.78rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{user?.full_name}</div>
          <div className="dim" style={{ fontSize: '0.68rem' }}>{user?.role.replace('_', ' ')}</div>
        </div>
        <Button variant="subtle" size="sm" icon onClick={() => void logout()} aria-label="Sign out"><Icon name="logout" size={16} /></Button>
      </div>
    </div>
  </aside>;
}

function BottomNav({ items, active }: { items: NavItem[]; active: string }) {
  return <nav className="glass-bottom-nav mobile-only" aria-label="Mobile navigation">
    {items.map((item) => (
      <button key={item.path} className={`glass-bottom-nav__item ${active.startsWith(item.path) ? 'glass-bottom-nav__item--active' : ''}`}
              onClick={() => navigate(item.path)} aria-current={active.startsWith(item.path) ? 'page' : undefined}>
        <Icon name={item.icon} size={20} /><span>{item.label.split(' ')[0]}</span>
      </button>
    ))}
  </nav>;
}

export function PageHead({ title, subtitle, action }: { title: string; subtitle?: string; action?: React.ReactNode }) {
  return <div className="page-head">
    <div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div>
    {action && <div className="row">{action}</div>}
  </div>;
}

export function AppLayout({ title, subtitle, role = 'student', children, actions }: {
  title: string; subtitle?: string; role?: 'student' | 'admin';
  children: React.ReactNode; actions?: React.ReactNode;
}) {
  const route = useRoute();
  const { user, subscription, logout } = useApp();
  const motionApi = useMotion();
  const items = role === 'admin' ? ADMIN_NAV : STUDENT_NAV;
  const mobileItems = role === 'admin'
    ? ADMIN_NAV.slice(0, 5)
    : [STUDENT_NAV[0], STUDENT_NAV[1], STUDENT_NAV[2], STUDENT_NAV[3], STUDENT_NAV[5]];

  return (
    <div className="app-shell">
      <Sidebar items={items} active={route} />
      <main className="app-main">
        <header className="topbar">
          <div style={{ minWidth: 0 }}>
            <h1 className="topbar__title">{title}</h1>
            {subtitle && <div className="topbar__sub">{subtitle}</div>}
          </div>
          <div className="topbar__actions">
            {actions}
            {subscription?.expiring_soon && <button onClick={() => navigate('/app/subscription')}>
              <Badge tone="warning" dot>Expiring soon</Badge>
            </button>}
            <Dropdown trigger={<button className="avatar" aria-label="Account menu">{user?.full_name?.split(' ').map((p) => p[0]).slice(0, 2).join('').toUpperCase() || 'PP'}</button>}>
              <button className="glass-dropdown__item" onClick={() => navigate(role === 'admin' ? '/admin/overview' : '/app/profile')}>
                <Icon name="user" size={16} /> My profile
              </button>
              <button className="glass-dropdown__item" onClick={() => void logout()}>
                <Icon name="logout" size={16} /> Sign out
              </button>
            </Dropdown>
          </div>
        </header>
        <div className="app-container">
          <AnimatePresence mode="wait">
            <motion.div key={route} variants={motionApi.page} initial="initial" animate="animate" exit="exit">
              {children}
            </motion.div>
          </AnimatePresence>
        </div>
      </main>
      <BottomNav items={mobileItems} active={route} />
      <ToastStack />
    </div>
  );
}
