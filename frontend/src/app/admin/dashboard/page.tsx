'use client';

import React, { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';
import { getCurrentUser, type User } from '@/lib/api';
import AdminView from '@/components/AdminView';
import { toast } from '@/components/Toast';

export default function AdminDashboardPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  // Check auth status & live database admin role on mount
  useEffect(() => {
    const savedTheme =
      (localStorage.getItem('humyn_theme') as 'dark' | 'light') ||
      (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
    document.documentElement.setAttribute('data-theme', savedTheme);

    const savedToken = localStorage.getItem('humanizer_token');
    if (!savedToken) {
      router.push('/login?redirect=/admin/dashboard');
      return;
    }

    // Query live DB user record to verify current role
    getCurrentUser(savedToken)
      .then((userData) => {
        if (userData.role !== 'admin') {
          toast.danger('Access Denied: Admin privileges required.');
          router.push('/dashboard');
          return;
        }

        // Fresh DB check confirmed user is admin
        setToken(savedToken);
        setUser(userData);
        localStorage.setItem('humanizer_user', JSON.stringify(userData));
      })
      .catch(() => {
        localStorage.removeItem('humanizer_token');
        localStorage.removeItem('humanizer_user');
        document.cookie = 'humanizer_token=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax';
        setToken(null);
        setUser(null);
        router.push('/login?redirect=/admin/dashboard');
      })
      .finally(() => {
        setLoading(false);
      });
  }, [router]);

  const handleAdminLogout = async () => {
    localStorage.removeItem('humanizer_token');
    localStorage.removeItem('humanizer_user');
    document.cookie = 'humanizer_token=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax';
    setToken(null);
    setUser(null);
    toast.info('Logged out of Admin Portal.');
    router.push('/login');
  };

  if (loading) {
    return (
      <div style={{
        minHeight: '100vh',
        background: '#090d16',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: '#94a3b8'
      }}>
        <Loader2 size={32} className="spinner-animate" />
      </div>
    );
  }

  const isAdmin = user && user.role === 'admin';

  // Unauthenticated or non-admin -> Show loading spinner while redirecting
  if (!token || !isAdmin) {
    return (
      <div style={{
        minHeight: '100vh',
        background: '#090d16',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: '#94a3b8'
      }}>
        <Loader2 size={32} className="spinner-animate" />
      </div>
    );
  }

  // Authenticated Admin User -> Render Standalone Admin Management Portal
  return (
    <AdminView
      user={user}
      token={token}
      standalone
      onLogout={handleAdminLogout}
      onNavigateToApp={() => router.push('/dashboard')}
    />
  );
}
