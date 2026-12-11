import React, { useEffect } from 'react';
import { AnimatePresence } from 'motion/react';
import { Card, Icon, Spinner } from './components/Glass';
import { navigate, useRoute } from './components/Layout';
import { useApp } from './lib/store';
import { Landing, Login, Register } from './views/Auth';
import { Dashboard } from './views/Dashboard';
import { StudyEditor, StudyUpload } from './views/Study';
import { Library } from './views/Library';
import { Progress } from './views/Progress';
import { Profile, Subscription, Support } from './views/Account';
import {
  AdminAudit, AdminOverview, AdminPayments, AdminPlatform,
  AdminSecurity, AdminSubscriptions, AdminUsers,
} from './views/Admin';

function Splash() {
  return <div className="auth-shell"><Card className="center">
    <div className="processing-orbit" style={{ width: 90, height: 90 }}>
      <span className="processing-orbit__ring" /><span className="processing-orbit__ring" />
      <div className="processing-orbit__core"><Icon name="sparkle" size={18} /></div>
    </div>
    <p className="muted"><Spinner /> Loading PharmaPrep AI…</p>
  </Card></div>;
}

export default function App() {
  const route = useRoute();
  const { user, loading } = useApp();
  const isPublic = route === '/' || route === '/landing' || route === '/login' || route === '/register';
  const isAdminRoute = route.startsWith('/admin/');

  useEffect(() => {
    if (loading) return;
    if (!user && !isPublic) navigate('/login');
    else if (user && (route === '/login' || route === '/register' || route === '/' || route === '/landing')) navigate('/app/dashboard');
    else if (user && isAdminRoute && !['admin', 'super_admin'].includes(user.role)) navigate('/app/dashboard');
    else if (user && !isAdminRoute && ['admin', 'super_admin'].includes(user.role) && route.startsWith('/app/')) navigate('/admin/overview');
  }, [user, loading, route, isPublic, isAdminRoute]);

  if (loading) return <Splash />;
  if (isPublic) {
    if (route === '/login') return <Login />;
    if (route === '/register') return <Register />;
    return <Landing />;
  }
  if (!user) return <Splash />;

  let view: React.ReactNode;
  if (route.startsWith('/app/study/')) {
    view = <StudyEditor docId={route.split('/')[3]} />;
  } else {
    const pages: Record<string, React.ReactNode> = {
      '/app/dashboard': <Dashboard />,
      '/app/study': <StudyUpload />,
      '/app/library': <Library />,
      '/app/progress': <Progress />,
      '/app/subscription': <Subscription />,
      '/app/profile': <Profile />,
      '/app/support': <Support />,
      '/admin/overview': <AdminOverview />,
      '/admin/users': <AdminUsers />,
      '/admin/subscriptions': <AdminSubscriptions />,
      '/admin/payments': <AdminPayments />,
      '/admin/platform': <AdminPlatform />,
      '/admin/security': <AdminSecurity />,
      '/admin/audit': <AdminAudit />,
    };
    view = pages[route] || (isAdminRoute ? <AdminOverview /> : <Dashboard />);
  }
  return <AnimatePresence mode="wait">{view}</AnimatePresence>;
}
