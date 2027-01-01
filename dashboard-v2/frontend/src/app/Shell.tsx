import { Suspense, useEffect } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { useIsFetching } from '@tanstack/react-query';

import { trackDashboardAccess } from '../lib/accessAnalytics';

const navClass = ({ isActive }: { isActive: boolean }) => `nav-link ${isActive ? 'active' : ''}`;

export function ConnectionStatus() {
  const fetching = useIsFetching();
  const retrying = useIsFetching({ predicate: (query) => query.state.fetchFailureCount > 0 });
  if (retrying) {
    return <div className="topbar-status waking" title="The server restarts after a quiet spell and reloads its data. This can take up to a minute."><i /> Waking up the server…</div>;
  }
  if (fetching) {
    return <div className="topbar-status loading"><i /> Loading data…</div>;
  }
  return <div className="topbar-status"><i /> Dashboard loaded</div>;
}

export function Shell() {
  const location = useLocation();

  useEffect(() => {
    trackDashboardAccess(location.pathname);
  }, [location.pathname]);

  useEffect(() => {
    const trackWhenActive = () => {
      if (document.visibilityState === 'visible') {
        trackDashboardAccess(location.pathname);
      }
    };

    window.addEventListener('focus', trackWhenActive);
    document.addEventListener('visibilitychange', trackWhenActive);
    return () => {
      window.removeEventListener('focus', trackWhenActive);
      document.removeEventListener('visibilitychange', trackWhenActive);
    };
  }, [location.pathname]);

  return <div className="app-shell">
    <header className="topbar">
      <div className="topbar-inner">
        <div className="brand-mark"><span>Daraz</span><strong>EL Intelligence</strong></div>
        <nav>
          <NavLink className={navClass} to="/pricing">Pricing</NavLink>
          <NavLink className={navClass} to="/availability">Availability</NavLink>
          <NavLink className={navClass} to="/products">Product</NavLink>
          <NavLink className={navClass} to="/weekly-brief">Weekly Brief</NavLink>
          <NavLink className={navClass} to="/consumer-voice">Consumer Voice</NavLink>
          <NavLink className={navClass} to="/social-intelligence">Social Voice</NavLink>
          <NavLink className={navClass} to="/golden-eye">Golden Eye</NavLink>
        </nav>
        <ConnectionStatus />
      </div>
    </header>
    <main className="main-content"><Suspense fallback={<div className="page-loading" role="status">Loading page…</div>}><Outlet /></Suspense></main>
  </div>;
}
