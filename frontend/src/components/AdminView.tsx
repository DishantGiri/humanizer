'use client';

import React, { useState, useEffect, useCallback } from 'react';
import {
  BarChart3,
  Users,
  Ticket,
  Globe,
  RefreshCw,
  KeyRound,
  LogOut,
  ArrowLeft,
  Menu,
  X,
  Loader2,
} from 'lucide-react';
import {
  fetchAdminAnalytics,
  fetchAdminUsers,
  fetchAdminCoupons,
  fetchAdminSeo,
  updateAdminCredentials,
  type AdminAnalyticsResponse,
  type AdminUser,
  type AdminCoupon,
  type PageSeoSettings,
  type User,
} from '@/lib/api';
import { toast } from '@/components/Toast';
import { getAvatarInitial } from '@/lib/utils';
import Logo from '@/components/Logo';
import ThemeToggle from '@/components/ThemeToggle';
import { useTheme } from '@/hooks/useTheme';
import AnalyticsSection from '@/components/admin/AnalyticsSection';
import UsersSection from '@/components/admin/UsersSection';
import CouponsSection from '@/components/admin/CouponsSection';
import SeoSection from '@/components/admin/SeoSection';
import '@/components/admin/admin.css';

interface AdminViewProps {
  user: User | null;
  token: string | null;
  standalone?: boolean;
  onLogout?: () => void;
  onNavigateToApp?: () => void;
}

type AdminTab = 'analytics' | 'users' | 'coupons' | 'seo';

const TAB_META: Record<AdminTab, { title: string; subtitle: string }> = {
  analytics: {
    title: 'Analytics & Overview',
    subtitle: 'Usage volume, conversion rate, tier distribution, and recent activity',
  },
  users: {
    title: 'User Management',
    subtitle: 'Search accounts, inspect rewrite usage, and manage plans or roles',
  },
  coupons: {
    title: 'Coupon Generator',
    subtitle: 'Issue promo codes with usage caps and expiration dates',
  },
  seo: {
    title: 'SEO & Metadata Suite',
    subtitle: 'Configure page meta tags, structured data, and crawler directives',
  },
};

export default function AdminView({
  user,
  token,
  standalone = false,
  onLogout,
  onNavigateToApp,
}: AdminViewProps) {
  const { resolvedTheme } = useTheme();
  const [activeTab, setActiveTab] = useState<AdminTab>('analytics');
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  // Analytics state
  const [timeframeDays, setTimeframeDays] = useState<number>(14);
  const [analytics, setAnalytics] = useState<AdminAnalyticsResponse | null>(null);
  const [analyticsLoading, setAnalyticsLoading] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  // Users state
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [userSearch, setUserSearch] = useState('');
  const [userPlanFilter, setUserPlanFilter] = useState('all');
  const [usersLoading, setUsersLoading] = useState(false);

  // Coupons state
  const [coupons, setCoupons] = useState<AdminCoupon[]>([]);
  const [couponsLoading, setCouponsLoading] = useState(false);

  // SEO state
  const [seoPages, setSeoPages] = useState<PageSeoSettings[]>([]);
  const [selectedPageSlug, setSelectedPageSlug] = useState<string>('home');
  const [seoLoading, setSeoLoading] = useState(false);
  const [seoForm, setSeoForm] = useState<Partial<PageSeoSettings>>({});

  // Security credentials modal state
  const [showCredModal, setShowCredModal] = useState(false);
  const [newAdminEmail, setNewAdminEmail] = useState(user?.email || '');
  const [newAdminName, setNewAdminName] = useState(user?.name || '');
  const [newAdminPassword, setNewAdminPassword] = useState('');
  const [currAdminPassword, setCurrAdminPassword] = useState('');
  const [updatingCreds, setUpdatingCreds] = useState(false);

  const [refreshing, setRefreshing] = useState(false);

  const refreshAnalytics = useCallback(
    async (silent = false, daysOverride?: number) => {
      if (!token) return;
      if (!silent) setRefreshing(true);
      try {
        const data = await fetchAdminAnalytics(token, daysOverride ?? timeframeDays);
        setAnalytics(data);
        setLastUpdated(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
      } catch (err) {
        if (!silent) toast.danger(err instanceof Error ? err.message : 'Failed to load analytics.');
      } finally {
        setAnalyticsLoading(false);
        if (!silent) setRefreshing(false);
      }
    },
    [token, timeframeDays]
  );

  const refreshUsers = useCallback(
    async (silent = false) => {
      if (!token) return;
      if (!silent) setUsersLoading(true);
      try {
        const res = await fetchAdminUsers(token, userSearch, userPlanFilter);
        setUsers(res.users);
      } catch (err) {
        if (!silent) toast.danger(err instanceof Error ? err.message : 'Failed to load users.');
      } finally {
        setUsersLoading(false);
      }
    },
    [token, userSearch, userPlanFilter]
  );

  const refreshCoupons = useCallback(
    async (silent = false) => {
      if (!token) return;
      if (!silent) setCouponsLoading(true);
      try {
        const res = await fetchAdminCoupons(token);
        setCoupons(res.coupons);
      } catch (err) {
        if (!silent) toast.danger(err instanceof Error ? err.message : 'Failed to load coupons.');
      } finally {
        setCouponsLoading(false);
      }
    },
    [token]
  );

  const refreshSeo = useCallback(async () => {
    if (!token) return;
    setSeoLoading(true);
    try {
      const res = await fetchAdminSeo(token);
      setSeoPages(res.pages || []);
      const current = res.pages.find((p) => p.page_slug === selectedPageSlug) || res.pages[0];
      if (current) {
        setSelectedPageSlug(current.page_slug);
        setSeoForm({ ...current });
      }
    } catch (err) {
      toast.danger(err instanceof Error ? err.message : 'Failed to load SEO settings.');
    } finally {
      setSeoLoading(false);
    }
  }, [token, selectedPageSlug]);

  // Tab-scoped data loading & background polling (async callbacks only)
  useEffect(() => {
    if (!token) return;
    let cancelled = false;

    if (activeTab === 'analytics') {
      fetchAdminAnalytics(token, timeframeDays)
        .then((data) => {
          if (cancelled) return;
          setAnalytics(data);
          setLastUpdated(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
        })
        .catch((err) => {
          if (!cancelled) toast.danger(err instanceof Error ? err.message : 'Failed to load analytics.');
        })
        .finally(() => {
          if (!cancelled) setAnalyticsLoading(false);
        });

      const interval = setInterval(() => {
        fetchAdminAnalytics(token, timeframeDays)
          .then((data) => {
            if (!cancelled) {
              setAnalytics(data);
              setLastUpdated(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
            }
          })
          .catch(() => {});
      }, 15000);

      return () => {
        cancelled = true;
        clearInterval(interval);
      };
    }

    if (activeTab === 'users') {
      const timer = setTimeout(() => {
        fetchAdminUsers(token, userSearch, userPlanFilter)
          .then((res) => {
            if (!cancelled) setUsers(res.users);
          })
          .catch((err) => {
            if (!cancelled) toast.danger(err instanceof Error ? err.message : 'Failed to load users.');
          })
          .finally(() => {
            if (!cancelled) setUsersLoading(false);
          });
      }, 200);

      const interval = setInterval(() => {
        fetchAdminUsers(token, userSearch, userPlanFilter)
          .then((res) => {
            if (!cancelled) setUsers(res.users);
          })
          .catch(() => {});
      }, 15000);

      return () => {
        cancelled = true;
        clearTimeout(timer);
        clearInterval(interval);
      };
    }

    if (activeTab === 'coupons') {
      fetchAdminCoupons(token)
        .then((res) => {
          if (!cancelled) setCoupons(res.coupons);
        })
        .catch((err) => {
          if (!cancelled) toast.danger(err instanceof Error ? err.message : 'Failed to load coupons.');
        })
        .finally(() => {
          if (!cancelled) setCouponsLoading(false);
        });

      const interval = setInterval(() => {
        fetchAdminCoupons(token)
          .then((res) => {
            if (!cancelled) setCoupons(res.coupons);
          })
          .catch(() => {});
      }, 15000);

      return () => {
        cancelled = true;
        clearInterval(interval);
      };
    }

    if (activeTab === 'seo') {
      fetchAdminSeo(token)
        .then((res) => {
          if (cancelled) return;
          setSeoPages(res.pages || []);
          const current = res.pages.find((p) => p.page_slug === selectedPageSlug) || res.pages[0];
          if (current) {
            setSelectedPageSlug(current.page_slug);
            setSeoForm({ ...current });
          }
        })
        .catch((err) => {
          if (!cancelled) toast.danger(err instanceof Error ? err.message : 'Failed to load SEO settings.');
        })
        .finally(() => {
          if (!cancelled) setSeoLoading(false);
        });

      return () => {
        cancelled = true;
      };
    }
  }, [activeTab, token, timeframeDays, userSearch, userPlanFilter, selectedPageSlug]);

  const handleManualRefresh = () => {
    if (activeTab === 'analytics') refreshAnalytics(false);
    else if (activeTab === 'users') refreshUsers(false);
    else if (activeTab === 'coupons') refreshCoupons(false);
    else if (activeTab === 'seo') refreshSeo();
  };

  const handleSelectSeoPage = (slug: string) => {
    setSelectedPageSlug(slug);
    const found = seoPages.find((p) => p.page_slug === slug);
    if (found) setSeoForm({ ...found });
  };

  const handleSaveAdminCredentials = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token) return;
    if (!newAdminEmail.trim()) {
      toast.danger('Please enter a valid admin email address.');
      return;
    }
    if (!currAdminPassword.trim()) {
      toast.danger('Please enter your current password to update credentials.');
      return;
    }

    setUpdatingCreds(true);
    try {
      const res = await updateAdminCredentials(token, {
        name: newAdminName.trim(),
        email: newAdminEmail.trim(),
        new_password: newAdminPassword.trim() || undefined,
        current_password: currAdminPassword.trim(),
      });

      localStorage.setItem('humanizer_token', res.token);
      localStorage.setItem('humanizer_user', JSON.stringify(res.user));
      document.cookie = `humanizer_token=${res.token}; path=/; max-age=2592000; SameSite=Lax`;

      toast.success('Admin credentials updated successfully!');
      setShowCredModal(false);
      setNewAdminPassword('');
      setCurrAdminPassword('');
    } catch (err) {
      toast.danger(err instanceof Error ? err.message : 'Failed to update admin credentials.');
    } finally {
      setUpdatingCreds(false);
    }
  };

  const openSecurityModal = () => {
    setNewAdminEmail(user?.email || '');
    setNewAdminName(user?.name || '');
    setShowCredModal(true);
    setMobileNavOpen(false);
  };

  const navItems: { id: AdminTab; label: string; icon: React.ComponentType<{ size?: number }>; count?: number }[] = [
    { id: 'analytics', label: 'Overview', icon: BarChart3 },
    { id: 'users', label: 'Users', icon: Users, count: analytics?.stats.total_users ?? (users.length || undefined) },
    { id: 'coupons', label: 'Coupons', icon: Ticket, count: analytics?.stats.total_coupons ?? (coupons.length || undefined) },
    { id: 'seo', label: 'SEO Suite', icon: Globe },
  ];

  const activeContent = (
    <>
      {activeTab === 'analytics' && (
        <AnalyticsSection
          analytics={analytics}
          loading={analyticsLoading}
          timeframeDays={timeframeDays}
          onChangeTimeframe={(days) => {
            setTimeframeDays(days);
            refreshAnalytics(false, days);
          }}
        />
      )}

      {activeTab === 'users' && token && (
        <UsersSection
          token={token}
          users={users}
          loading={usersLoading}
          search={userSearch}
          planFilter={userPlanFilter}
          onSearchChange={setUserSearch}
          onPlanFilterChange={setUserPlanFilter}
          onUsersChange={setUsers}
        />
      )}

      {activeTab === 'coupons' && token && (
        <CouponsSection
          token={token}
          coupons={coupons}
          loading={couponsLoading}
          onRefreshCoupons={() => refreshCoupons(false)}
          onCouponsChange={setCoupons}
        />
      )}

      {activeTab === 'seo' && token && (
        <SeoSection
          token={token}
          seoPages={seoPages}
          selectedPageSlug={selectedPageSlug}
          loading={seoLoading}
          onSelectPage={handleSelectSeoPage}
          onSeoPagesChange={setSeoPages}
          seoForm={seoForm}
          onSeoFormChange={setSeoForm}
        />
      )}
    </>
  );

  const credentialsModal = showCredModal ? (
    <div className="adm-modal-backdrop" onClick={() => setShowCredModal(false)}>
      <div className="adm-modal" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <h3 className="adm-panel__title" style={{ fontSize: '1.05rem' }}>
            Admin Security Credentials
          </h3>
          <button
            type="button"
            className="adm-btn adm-btn--sm"
            onClick={() => setShowCredModal(false)}
            aria-label="Close security modal"
          >
            <X size={15} />
          </button>
        </div>

        <form onSubmit={handleSaveAdminCredentials} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div className="adm-field">
            <label className="adm-label" htmlFor="adm-sec-name">Admin Name</label>
            <input
              id="adm-sec-name"
              type="text"
              className="adm-input"
              value={newAdminName}
              onChange={(e) => setNewAdminName(e.target.value)}
              required
            />
          </div>

          <div className="adm-field">
            <label className="adm-label" htmlFor="adm-sec-email">Admin Email</label>
            <input
              id="adm-sec-email"
              type="email"
              className="adm-input"
              value={newAdminEmail}
              onChange={(e) => setNewAdminEmail(e.target.value)}
              required
            />
          </div>

          <div className="adm-field">
            <label className="adm-label" htmlFor="adm-sec-new-pass">New Password (Optional)</label>
            <input
              id="adm-sec-new-pass"
              type="password"
              className="adm-input"
              placeholder="Leave blank to keep current"
              value={newAdminPassword}
              onChange={(e) => setNewAdminPassword(e.target.value)}
            />
          </div>

          <div className="adm-field">
            <label className="adm-label" htmlFor="adm-sec-curr-pass">Current Password (Required)</label>
            <input
              id="adm-sec-curr-pass"
              type="password"
              className="adm-input"
              placeholder="Enter current password to save"
              value={currAdminPassword}
              onChange={(e) => setCurrAdminPassword(e.target.value)}
              required
            />
          </div>

          <div style={{ display: 'flex', gap: '10px', marginTop: '4px' }}>
            <button
              type="button"
              className="adm-btn"
              onClick={() => setShowCredModal(false)}
              style={{ flex: 1 }}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="adm-btn adm-btn--primary"
              disabled={updatingCreds}
              style={{ flex: 1 }}
            >
              {updatingCreds ? <Loader2 size={15} className="spinner-animate" /> : 'Update Credentials'}
            </button>
          </div>
        </form>
      </div>
    </div>
  ) : null;

  if (!standalone) {
    return (
      <div className="adm-embedded" style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
        <div className="adm-embedded-header">
          <div className="adm-embedded-tabs" role="tablist" aria-label="Admin sections">
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === item.id}
                  className={`adm-embedded-tab ${activeTab === item.id ? 'adm-embedded-tab--active' : ''}`}
                  onClick={() => setActiveTab(item.id)}
                >
                  <Icon size={15} />
                  <span>{item.label}</span>
                  {item.count !== undefined && (
                    <span className="adm-nav-item__count">{item.count}</span>
                  )}
                </button>
              );
            })}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <button type="button" className="adm-btn adm-btn--sm" onClick={handleManualRefresh} disabled={refreshing}>
              <RefreshCw size={13} className={refreshing ? 'spinner-animate' : undefined} /> Refresh
            </button>
            <button type="button" className="adm-btn adm-btn--sm" onClick={openSecurityModal}>
              <KeyRound size={13} /> Security
            </button>
          </div>
        </div>

        {activeContent}
        {credentialsModal}
      </div>
    );
  }

  const meta = TAB_META[activeTab];

  return (
    <div className="adm-shell">
      {/* Mobile Drawer Backdrop */}
      <div
        className={`adm-drawer-backdrop ${mobileNavOpen ? 'adm-drawer-backdrop--open' : ''}`}
        onClick={() => setMobileNavOpen(false)}
      />

      {/* Sidebar */}
      <aside className={`adm-sidebar ${mobileNavOpen ? 'adm-sidebar--open' : ''}`}>
        <div className="adm-sidebar__brand">
          <Logo variant="full" size="sm" theme={resolvedTheme} />
          <span className="adm-sidebar__badge">Admin</span>
        </div>

        <nav className="adm-sidebar__nav" aria-label="Admin navigation">
          <div className="adm-nav-section-label">Workspace</div>
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                className={`adm-nav-item ${activeTab === item.id ? 'adm-nav-item--active' : ''}`}
                onClick={() => {
                  setActiveTab(item.id);
                  setMobileNavOpen(false);
                }}
              >
                <span className="adm-nav-item__left">
                  <Icon size={16} />
                  <span>{item.label}</span>
                </span>
                {item.count !== undefined && (
                  <span className="adm-nav-item__count">{item.count}</span>
                )}
              </button>
            );
          })}

          <div className="adm-nav-section-label" style={{ marginTop: '14px' }}>Navigation</div>
          {onNavigateToApp && (
            <button type="button" className="adm-nav-item" onClick={onNavigateToApp}>
              <span className="adm-nav-item__left">
                <ArrowLeft size={16} />
                <span>Humanizer App</span>
              </span>
            </button>
          )}
          <button type="button" className="adm-nav-item" onClick={openSecurityModal}>
            <span className="adm-nav-item__left">
              <KeyRound size={16} />
              <span>Security Settings</span>
            </span>
          </button>
        </nav>

        <div className="adm-sidebar__footer">
          {onLogout && (
            <button type="button" className="adm-nav-item" onClick={onLogout} style={{ color: 'var(--adm-rose)' }}>
              <span className="adm-nav-item__left">
                <LogOut size={16} />
                <span>Sign Out</span>
              </span>
            </button>
          )}

          {user && (
            <div className="adm-sidebar__user">
              <div className="adm-avatar">
                {user.avatar_url ? (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img src={user.avatar_url} alt={user.name} referrerPolicy="no-referrer" />
                ) : (
                  getAvatarInitial(user.name) || 'A'
                )}
              </div>
              <div className="adm-sidebar__user-meta">
                <div className="adm-sidebar__user-name">{user.name}</div>
                <div className="adm-sidebar__user-email">{user.email}</div>
              </div>
            </div>
          )}
        </div>
      </aside>

      {/* Main Column */}
      <div className="adm-main">
        <header className="adm-topbar">
          <div className="adm-topbar__left">
            <button
              type="button"
              className="adm-mobile-menu-btn"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open admin navigation"
            >
              <Menu size={18} />
            </button>
            <div style={{ minWidth: 0 }}>
              <h1 className="adm-topbar__title">{meta.title}</h1>
            </div>
            <span className="adm-topbar__subtitle">{meta.subtitle}</span>
          </div>

          <div className="adm-topbar__right">
            {lastUpdated && activeTab === 'analytics' && (
              <span style={{ fontSize: '0.74rem', color: 'var(--adm-text-muted)' }}>
                Updated {lastUpdated}
              </span>
            )}
            <button type="button" className="adm-btn adm-btn--sm" onClick={handleManualRefresh} disabled={refreshing}>
              <RefreshCw size={13} className={refreshing ? 'spinner-animate' : undefined} />
              <span>Refresh</span>
            </button>
            <ThemeToggle size="sm" />
          </div>
        </header>

        <main className="adm-content">{activeContent}</main>
      </div>

      {credentialsModal}
    </div>
  );
}
