'use client';

import React, { useState } from 'react';
import {
  Search,
  X,
  Edit3,
  Trash2,
  Loader2,
  ChevronLeft,
  ChevronRight,
  Users as UsersIcon,
} from 'lucide-react';
import {
  updateAdminUser,
  deleteAdminUser,
  formatPlanLabel,
  type AdminUser,
} from '@/lib/api';
import { getAvatarInitial } from '@/lib/utils';
import { toast } from '@/components/Toast';

interface UsersSectionProps {
  token: string;
  users: AdminUser[];
  loading: boolean;
  search: string;
  planFilter: string;
  onSearchChange: (val: string) => void;
  onPlanFilterChange: (plan: string) => void;
  onUsersChange: React.Dispatch<React.SetStateAction<AdminUser[]>>;
}

export default function UsersSection({
  token,
  users,
  loading,
  search,
  planFilter,
  onSearchChange,
  onPlanFilterChange,
  onUsersChange,
}: UsersSectionProps) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const [editingUser, setEditingUser] = useState<AdminUser | null>(null);
  const [editPlan, setEditPlan] = useState('free');
  const [editRole, setEditRole] = useState('user');
  const [editUsage, setEditUsage] = useState(0);
  const [updatingUser, setUpdatingUser] = useState(false);

  const totalPages = Math.max(1, Math.ceil(users.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const startIndex = (safePage - 1) * pageSize;
  const paginatedUsers = users.slice(startIndex, startIndex + pageSize);

  const handleOpenEdit = (u: AdminUser) => {
    setEditingUser(u);
    setEditPlan(u.plan || 'free');
    setEditRole(u.role || 'user');
    setEditUsage(u.usage_count || 0);
  };

  const handleSaveUser = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingUser) return;
    setUpdatingUser(true);
    try {
      const updated = await updateAdminUser(token, editingUser.id, {
        plan: editPlan,
        role: editRole,
        usage_count: editUsage,
      });
      onUsersChange((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));
      toast.success(`User ${updated.email} updated successfully!`);
      setEditingUser(null);
    } catch (err) {
      toast.danger(err instanceof Error ? err.message : 'Failed to update user.');
    } finally {
      setUpdatingUser(false);
    }
  };

  const handleDeleteUser = async (u: AdminUser) => {
    if (!window.confirm(`Are you sure you want to delete user ${u.email}? This action cannot be undone.`)) {
      return;
    }
    try {
      await deleteAdminUser(token, u.id);
      onUsersChange((prev) => prev.filter((item) => item.id !== u.id));
      toast.success(`User ${u.email} deleted.`);
    } catch (err) {
      toast.danger(err instanceof Error ? err.message : 'Failed to delete user.');
    }
  };

  const getPlanBadgeClass = (planStr: string) => {
    const p = (planStr || 'free').toLowerCase().trim();
    if (p === 'enterprise') return 'adm-badge adm-badge--expired';
    if (p === 'pro') return 'adm-badge adm-badge--active';
    if (p === 'plus' || p === 'starter') return 'adm-badge adm-badge--blue';
    return 'adm-badge';
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {/* Toolbar */}
      <div className="adm-panel" style={{ padding: '14px 16px' }}>
        <div className="adm-toolbar">
          <div className="adm-search-wrap">
            <Search size={15} className="adm-search-wrap__icon" />
            <input
              type="text"
              className="adm-input adm-input--search"
              placeholder="Search users by name or email..."
              value={search}
              onChange={(e) => {
                onSearchChange(e.target.value);
                setPage(1);
              }}
            />
            {search && (
              <button
                type="button"
                className="adm-search-clear"
                onClick={() => {
                  onSearchChange('');
                  setPage(1);
                }}
                aria-label="Clear user search"
              >
                <X size={14} />
              </button>
            )}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
            <div className="adm-segmented" role="tablist" aria-label="Filter users by plan">
              {['all', 'free', 'plus', 'pro', 'enterprise'].map((p) => (
                <button
                  key={p}
                  type="button"
                  className={`adm-segmented__btn ${planFilter === p ? 'adm-segmented__btn--active' : ''}`}
                  onClick={() => {
                    onPlanFilterChange(p);
                    setPage(1);
                  }}
                >
                  {p === 'all' ? 'All' : formatPlanLabel(p)}
                </button>
              ))}
            </div>

            <span className="adm-badge" style={{ fontVariantNumeric: 'tabular-nums' }}>
              {users.length} {users.length === 1 ? 'user' : 'users'}
            </span>
          </div>
        </div>
      </div>

      {/* Users Table */}
      <div className="adm-panel adm-panel--flush">
        {loading ? (
          <div className="adm-empty">
            <Loader2 size={24} className="spinner-animate" />
            <span>Loading registered users...</span>
          </div>
        ) : (
          <>
            <div className="adm-table-wrap">
              <table className="adm-table">
                <thead>
                  <tr>
                    <th>User</th>
                    <th>Plan</th>
                    <th>Role</th>
                    <th>Usage</th>
                    <th>Joined</th>
                    <th style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {users.length === 0 ? (
                    <tr>
                      <td colSpan={6}>
                        <div className="adm-empty">
                          <UsersIcon size={20} />
                          <span>No users match your search or plan filter.</span>
                        </div>
                      </td>
                    </tr>
                  ) : (
                    paginatedUsers.map((u) => (
                      <tr key={u.id}>
                        <td>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                            <div className="adm-avatar">
                              {u.avatar_url ? (
                                /* eslint-disable-next-line @next/next/no-img-element */
                                <img src={u.avatar_url} alt={u.name} referrerPolicy="no-referrer" />
                              ) : (
                                getAvatarInitial(u.name) || 'U'
                              )}
                            </div>
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontWeight: 600, color: 'var(--adm-text)' }}>{u.name}</div>
                              <div style={{ fontSize: '0.76rem', color: 'var(--adm-text-muted)' }}>{u.email}</div>
                            </div>
                          </div>
                        </td>
                        <td>
                          <span className={getPlanBadgeClass(u.plan)}>
                            {formatPlanLabel(u.plan)}
                          </span>
                        </td>
                        <td>
                          <span className={u.role === 'admin' ? 'adm-badge adm-badge--expired' : 'adm-badge'}>
                            {u.role ? u.role.toUpperCase() : 'USER'}
                          </span>
                        </td>
                        <td style={{ fontWeight: 600, color: 'var(--adm-text)', fontVariantNumeric: 'tabular-nums' }}>
                          {u.usage_count.toLocaleString()} rewrites
                        </td>
                        <td style={{ fontSize: '0.78rem', whiteSpace: 'nowrap' }}>
                          {new Date(u.created_at).toLocaleDateString()}
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <div style={{ display: 'inline-flex', gap: '6px' }}>
                            <button
                              type="button"
                              className="adm-btn adm-btn--sm"
                              onClick={() => handleOpenEdit(u)}
                            >
                              <Edit3 size={13} /> Edit
                            </button>
                            <button
                              type="button"
                              className="adm-btn adm-btn--sm adm-btn--danger"
                              onClick={() => handleDeleteUser(u)}
                              aria-label={`Delete ${u.email}`}
                            >
                              <Trash2 size={13} />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            {users.length > 0 && (
              <div className="adm-pagination">
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <span>
                    Showing {startIndex + 1}–{Math.min(startIndex + pageSize, users.length)} of {users.length}
                  </span>
                  <select
                    aria-label="Rows per page"
                    className="adm-select"
                    value={pageSize}
                    onChange={(e) => {
                      setPageSize(Number(e.target.value));
                      setPage(1);
                    }}
                    style={{ width: 'auto', padding: '4px 8px', fontSize: '0.76rem' }}
                  >
                    <option value={10}>10 / page</option>
                    <option value={25}>25 / page</option>
                    <option value={50}>50 / page</option>
                  </select>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm"
                    disabled={safePage === 1}
                    onClick={() => setPage((p) => Math.max(p - 1, 1))}
                  >
                    <ChevronLeft size={14} /> Previous
                  </button>
                  <span style={{ fontWeight: 600, color: 'var(--adm-text)', fontVariantNumeric: 'tabular-nums' }}>
                    Page {safePage} of {totalPages}
                  </span>
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm"
                    disabled={safePage >= totalPages}
                    onClick={() => setPage((p) => Math.min(p + 1, totalPages))}
                  >
                    Next <ChevronRight size={14} />
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* Edit User Modal */}
      {editingUser && (
        <div className="adm-modal-backdrop" onClick={() => setEditingUser(null)}>
          <div className="adm-modal" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <h3 className="adm-panel__title" style={{ fontSize: '1.05rem' }}>
                Edit User Account
              </h3>
              <button
                type="button"
                className="adm-btn adm-btn--sm"
                onClick={() => setEditingUser(null)}
                aria-label="Close edit user modal"
              >
                <X size={15} />
              </button>
            </div>

            <div style={{ fontSize: '0.84rem', color: 'var(--adm-text-secondary)' }}>
              <strong style={{ color: 'var(--adm-text)' }}>{editingUser.name}</strong> ({editingUser.email})
            </div>

            <form onSubmit={handleSaveUser} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div className="adm-field">
                <label className="adm-label" htmlFor="edit-user-plan">Subscription Plan</label>
                <select
                  id="edit-user-plan"
                  className="adm-select"
                  value={editPlan}
                  onChange={(e) => setEditPlan(e.target.value)}
                >
                  <option value="free">Free ($0/mo)</option>
                  <option value="plus">Plus ($1/mo)</option>
                  <option value="pro">Pro ($2/mo)</option>
                  <option value="enterprise">Enterprise ($5/mo)</option>
                </select>
              </div>

              <div className="adm-field">
                <label className="adm-label" htmlFor="edit-user-role">Role</label>
                <select
                  id="edit-user-role"
                  className="adm-select"
                  value={editRole}
                  onChange={(e) => setEditRole(e.target.value)}
                >
                  <option value="user">User (Standard)</option>
                  <option value="admin">Admin (Full Portal Access)</option>
                </select>
              </div>

              <div className="adm-field">
                <label className="adm-label" htmlFor="edit-user-usage">Usage Count</label>
                <input
                  id="edit-user-usage"
                  type="number"
                  min={0}
                  className="adm-input"
                  value={editUsage}
                  onChange={(e) => setEditUsage(parseInt(e.target.value, 10) || 0)}
                />
              </div>

              <div style={{ display: 'flex', gap: '10px', marginTop: '4px' }}>
                <button
                  type="button"
                  className="adm-btn"
                  onClick={() => setEditingUser(null)}
                  style={{ flex: 1 }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="adm-btn adm-btn--primary"
                  disabled={updatingUser}
                  style={{ flex: 1 }}
                >
                  {updatingUser ? <Loader2 size={15} className="spinner-animate" /> : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
