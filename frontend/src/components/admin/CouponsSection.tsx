'use client';

import React, { useMemo, useState } from 'react';
import {
  Plus,
  Copy,
  Check,
  Trash2,
  Loader2,
  Search,
  X,
  Calendar,
  ChevronLeft,
  ChevronRight,
  Ticket,
} from 'lucide-react';
import {
  generateAdminCoupons,
  revokeAdminCoupon,
  formatPlanLabel,
  type AdminCoupon,
} from '@/lib/api';
import { toast } from '@/components/Toast';

interface CouponsSectionProps {
  token: string;
  coupons: AdminCoupon[];
  loading: boolean;
  onRefreshCoupons: () => void;
  onCouponsChange: React.Dispatch<React.SetStateAction<AdminCoupon[]>>;
}

type ExpiryPreset = 'none' | '7' | '30' | '90' | 'custom';
type StatusFilter = 'all' | 'active' | 'redeemed' | 'expired';

function getDefaultCustomDateTime(): string {
  const dt = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T23:59`;
}

function getMinLocalDateTime(): string {
  const dt = new Date(Date.now() + 5 * 60 * 1000);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
}

function resolveCouponStatus(c: AdminCoupon): 'active' | 'redeemed' | 'expired' {
  if (c.status) return c.status;
  if (c.is_redeemed) return 'redeemed';
  if (c.is_expired) return 'expired';
  if (c.expires_at) {
    const expMs = new Date(c.expires_at.replace(' ', 'T') + 'Z').getTime();
    if (!Number.isNaN(expMs) && Date.now() > expMs) {
      return 'expired';
    }
  }
  return 'active';
}

function formatExpiryDisplay(expiresAt?: string | null): { text: string; sub: string | null } {
  if (!expiresAt) return { text: 'Never', sub: null };
  const normalized = expiresAt.includes('T') ? expiresAt : expiresAt.replace(' ', 'T');
  const iso = normalized.endsWith('Z') ? normalized : `${normalized}Z`;
  const expDate = new Date(iso);
  if (Number.isNaN(expDate.getTime())) {
    return { text: expiresAt, sub: null };
  }
  const diffMs = expDate.getTime() - Date.now();
  const formatted = expDate.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  if (diffMs <= 0) {
    return { text: formatted, sub: 'Expired' };
  }
  const diffDays = Math.ceil(diffMs / (1000 * 60 * 60 * 24));
  return { text: formatted, sub: `${diffDays}d left` };
}

export default function CouponsSection({
  token,
  coupons,
  loading,
  onRefreshCoupons,
  onCouponsChange,
}: CouponsSectionProps) {
  // Generator form state
  const [genPlan, setGenPlan] = useState('plus');
  const [genPrefix, setGenPrefix] = useState('CLOAK');
  const [genQuantity, setGenQuantity] = useState(1);
  const [genMaxUses, setGenMaxUses] = useState(1);
  const [expiryPreset, setExpiryPreset] = useState<ExpiryPreset>('30');
  const [customExpiry, setCustomExpiry] = useState<string>(getDefaultCustomDateTime);
  const [generating, setGenerating] = useState(false);
  const [generatedBatch, setGeneratedBatch] = useState<{ codes: string[]; expires_at?: string | null } | null>(null);
  const [copiedCode, setCopiedCode] = useState<string | null>(null);

  // Table filtering & pagination
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const summary = useMemo(() => {
    let active = 0;
    let redeemed = 0;
    let expired = 0;
    for (const c of coupons) {
      const st = resolveCouponStatus(c);
      if (st === 'redeemed') redeemed += 1;
      else if (st === 'expired') expired += 1;
      else active += 1;
    }
    return { total: coupons.length, active, redeemed, expired };
  }, [coupons]);

  const filteredCoupons = useMemo(() => {
    const q = searchQuery.trim().toUpperCase();
    return coupons.filter((c) => {
      const st = resolveCouponStatus(c);
      if (statusFilter !== 'all' && st !== statusFilter) return false;
      if (q && !c.code.toUpperCase().includes(q) && !c.plan.toUpperCase().includes(q)) return false;
      return true;
    });
  }, [coupons, searchQuery, statusFilter]);

  const totalPages = Math.max(1, Math.ceil(filteredCoupons.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const startIndex = (safePage - 1) * pageSize;
  const paginatedCoupons = filteredCoupons.slice(startIndex, startIndex + pageSize);

  const codePreview = `${(genPrefix.trim() || 'CLOAK').toUpperCase()}-${genPlan.toUpperCase()}-A1B2C3`;

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    let expiresAtPayload: string | null = null;
    let expiresInDaysPayload: number | null = null;

    if (expiryPreset === 'custom') {
      if (!customExpiry) {
        toast.danger('Please select a custom expiry date and time.');
        return;
      }
      const selected = new Date(customExpiry);
      if (Number.isNaN(selected.getTime()) || selected.getTime() <= Date.now()) {
        toast.danger('Expiry date must be in the future.');
        return;
      }
      expiresAtPayload = selected.toISOString().slice(0, 19);
    } else if (expiryPreset !== 'none') {
      expiresInDaysPayload = Number(expiryPreset);
    }

    setGenerating(true);
    try {
      const res = await generateAdminCoupons(token, {
        plan: genPlan,
        prefix: genPrefix,
        quantity: genQuantity,
        max_uses: genMaxUses,
        expires_at: expiresAtPayload,
        expires_in_days: expiresInDaysPayload,
      });
      setGeneratedBatch({ codes: res.codes, expires_at: res.expires_at });
      toast.success(`Generated ${res.codes.length} coupon code(s)!`);
      onRefreshCoupons();
    } catch (err) {
      toast.danger(err instanceof Error ? err.message : 'Coupon generation failed.');
    } finally {
      setGenerating(false);
    }
  };

  const handleRevoke = async (code: string) => {
    if (!window.confirm(`Revoke coupon code ${code}?`)) return;
    try {
      await revokeAdminCoupon(token, code);
      onCouponsChange((prev) => prev.filter((c) => c.code !== code));
      toast.success(`Coupon ${code} revoked.`);
    } catch (err) {
      toast.danger(err instanceof Error ? err.message : 'Failed to revoke coupon.');
    }
  };

  const copyText = (text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedCode(text);
    toast.success('Copied to clipboard!');
    setTimeout(() => setCopiedCode(null), 2000);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      {/* Summary Strip */}
      <div className="adm-kpi-strip" style={{ gridTemplateColumns: 'repeat(4, minmax(0, 1fr))' }}>
        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label">Total Coupons</div>
          <div className="adm-kpi-cell__value">{summary.total}</div>
        </div>
        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label">Active</div>
          <div className="adm-kpi-cell__value" style={{ color: 'var(--adm-emerald)' }}>{summary.active}</div>
        </div>
        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label">Redeemed</div>
          <div className="adm-kpi-cell__value">{summary.redeemed}</div>
        </div>
        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label">Expired</div>
          <div className="adm-kpi-cell__value" style={{ color: 'var(--adm-amber)' }}>{summary.expired}</div>
        </div>
      </div>

      {/* Generator Panel */}
      <div className="adm-panel">
        <div className="adm-panel__header">
          <div>
            <h3 className="adm-panel__title">Generate Promo Coupons</h3>
            <p className="adm-panel__desc">
              Create single-use or multi-use promo codes with an optional expiration date
            </p>
          </div>
          <span className="adm-code-pill" title="Code format preview">{codePreview}</span>
        </div>

        <form onSubmit={handleGenerate} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div className="adm-grid-4col">
            <div className="adm-field">
              <label className="adm-label" htmlFor="coupon-plan">Target Plan</label>
              <select
                id="coupon-plan"
                className="adm-select"
                value={genPlan}
                onChange={(e) => setGenPlan(e.target.value)}
              >
                <option value="plus">Plus ($1/mo)</option>
                <option value="pro">Pro ($2/mo)</option>
                <option value="enterprise">Enterprise ($5/mo)</option>
              </select>
            </div>

            <div className="adm-field">
              <label className="adm-label" htmlFor="coupon-prefix">Code Prefix</label>
              <input
                id="coupon-prefix"
                type="text"
                className="adm-input"
                value={genPrefix}
                onChange={(e) => setGenPrefix(e.target.value.toUpperCase())}
                placeholder="CLOAK"
                maxLength={16}
              />
            </div>

            <div className="adm-field">
              <label className="adm-label" htmlFor="coupon-qty">Quantity (1–50)</label>
              <input
                id="coupon-qty"
                type="number"
                className="adm-input"
                min={1}
                max={50}
                value={genQuantity}
                onChange={(e) => setGenQuantity(Math.min(50, Math.max(1, parseInt(e.target.value, 10) || 1)))}
              />
            </div>

            <div className="adm-field">
              <label className="adm-label" htmlFor="coupon-max-uses">Max Uses Per Code</label>
              <input
                id="coupon-max-uses"
                type="number"
                className="adm-input"
                min={1}
                value={genMaxUses}
                onChange={(e) => setGenMaxUses(Math.max(1, parseInt(e.target.value, 10) || 1))}
              />
            </div>
          </div>

          {/* Expiry Date Controls */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: '14px',
              padding: '12px 14px',
              borderRadius: '10px',
              background: 'var(--adm-surface-subtle)',
              border: '1px solid var(--adm-border)',
            }}
          >
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', flex: '1 1 320px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <Calendar size={14} color="var(--adm-text-muted)" />
                <span className="adm-label">Expiry Date</span>
              </div>
              <div className="adm-chip-row">
                {(
                  [
                    { id: 'none', label: 'No Expiry' },
                    { id: '7', label: '7 Days' },
                    { id: '30', label: '30 Days' },
                    { id: '90', label: '90 Days' },
                    { id: 'custom', label: 'Custom Date' },
                  ] as const
                ).map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    className={`adm-chip ${expiryPreset === preset.id ? 'adm-chip--active' : ''}`}
                    onClick={() => setExpiryPreset(preset.id)}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>

            {expiryPreset === 'custom' && (
              <div className="adm-field" style={{ minWidth: '220px' }}>
                <label className="adm-label" htmlFor="coupon-custom-expiry">Custom Expiry (Local Time)</label>
                <input
                  id="coupon-custom-expiry"
                  type="datetime-local"
                  className="adm-input"
                  min={getMinLocalDateTime()}
                  value={customExpiry}
                  onChange={(e) => setCustomExpiry(e.target.value)}
                  required
                />
              </div>
            )}

            <button
              type="submit"
              className="adm-btn adm-btn--primary"
              disabled={generating}
              style={{ padding: '10px 18px', alignSelf: 'flex-end' }}
            >
              {generating ? <Loader2 size={15} className="spinner-animate" /> : <Plus size={15} />}
              {generating ? 'Generating...' : 'Generate Batch'}
            </button>
          </div>
        </form>

        {/* Newly Generated Batch Result */}
        {generatedBatch && generatedBatch.codes.length > 0 && (
          <div
            style={{
              marginTop: '14px',
              padding: '14px',
              borderRadius: '10px',
              border: '1px solid var(--adm-border-strong)',
              background: 'var(--adm-surface-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: '10px',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px' }}>
              <div style={{ fontSize: '0.82rem', fontWeight: 600, color: 'var(--adm-text)' }}>
                Generated {generatedBatch.codes.length} code(s)
                {generatedBatch.expires_at ? ` · Expires ${formatExpiryDisplay(generatedBatch.expires_at).text}` : ' · No expiry'}
              </div>
              <div style={{ display: 'flex', gap: '6px' }}>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm"
                  onClick={() => copyText(generatedBatch.codes.join('\n'))}
                >
                  <Copy size={13} /> Copy All
                </button>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm"
                  onClick={() => setGeneratedBatch(null)}
                  aria-label="Dismiss generated batch"
                >
                  <X size={13} />
                </button>
              </div>
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
              {generatedBatch.codes.map((code) => (
                <button
                  key={code}
                  type="button"
                  className="adm-code-pill"
                  onClick={() => copyText(code)}
                  style={{ cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                  title="Click to copy"
                >
                  <span>{code}</span>
                  {copiedCode === code ? <Check size={12} color="var(--adm-emerald)" /> : <Copy size={12} />}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Coupons Filter & Table */}
      <div className="adm-panel adm-panel--flush">
        <div
          style={{
            padding: '14px 16px',
            borderBottom: '1px solid var(--adm-border)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '12px',
          }}
        >
          <div className="adm-search-wrap" style={{ maxWidth: '280px' }}>
            <Search size={14} className="adm-search-wrap__icon" />
            <input
              type="text"
              className="adm-input adm-input--search"
              placeholder="Search coupon code or plan..."
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setPage(1);
              }}
            />
            {searchQuery && (
              <button
                type="button"
                className="adm-search-clear"
                onClick={() => {
                  setSearchQuery('');
                  setPage(1);
                }}
                aria-label="Clear coupon search"
              >
                <X size={14} />
              </button>
            )}
          </div>

          <div className="adm-segmented" role="tablist" aria-label="Filter coupons by status">
            {(['all', 'active', 'redeemed', 'expired'] as const).map((st) => (
              <button
                key={st}
                type="button"
                className={`adm-segmented__btn ${statusFilter === st ? 'adm-segmented__btn--active' : ''}`}
                onClick={() => {
                  setStatusFilter(st);
                  setPage(1);
                }}
              >
                {st.charAt(0).toUpperCase() + st.slice(1)}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="adm-empty">
            <Loader2 size={24} className="spinner-animate" />
            <span>Loading coupons...</span>
          </div>
        ) : (
          <>
            <div className="adm-table-wrap">
              <table className="adm-table">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Plan</th>
                    <th>Usage</th>
                    <th>Status</th>
                    <th>Expires</th>
                    <th>Created</th>
                    <th style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredCoupons.length === 0 ? (
                    <tr>
                      <td colSpan={7}>
                        <div className="adm-empty">
                          <Ticket size={20} />
                          <span>No coupons match the current filter.</span>
                        </div>
                      </td>
                    </tr>
                  ) : (
                    paginatedCoupons.map((c) => {
                      const st = resolveCouponStatus(c);
                      const expInfo = formatExpiryDisplay(c.expires_at);
                      const usagePct = c.max_uses > 0 ? Math.min(100, Math.round((c.used_count / c.max_uses) * 100)) : 0;
                      return (
                        <tr key={c.code}>
                          <td>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                              <code className="adm-code-pill">{c.code}</code>
                              <button
                                type="button"
                                className="adm-btn adm-btn--sm"
                                onClick={() => copyText(c.code)}
                                aria-label={`Copy ${c.code}`}
                                style={{ padding: '4px 6px' }}
                              >
                                {copiedCode === c.code ? <Check size={12} color="var(--adm-emerald)" /> : <Copy size={12} />}
                              </button>
                            </div>
                          </td>
                          <td>
                            <span className="adm-badge adm-badge--blue">{formatPlanLabel(c.plan)}</span>
                          </td>
                          <td>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontVariantNumeric: 'tabular-nums' }}>
                              <span style={{ fontWeight: 600, color: 'var(--adm-text)' }}>
                                {c.used_count} / {c.max_uses}
                              </span>
                              <div className="adm-bar-track" style={{ width: '48px' }}>
                                <div className="adm-bar-fill" style={{ width: `${usagePct}%` }} />
                              </div>
                            </div>
                          </td>
                          <td>
                            <span
                              className={`adm-badge ${
                                st === 'active'
                                  ? 'adm-badge--active'
                                  : st === 'expired'
                                  ? 'adm-badge--expired'
                                  : 'adm-badge--redeemed'
                              }`}
                            >
                              <span
                                className="adm-dot"
                                style={{
                                  width: '6px',
                                  height: '6px',
                                  background:
                                    st === 'active'
                                      ? 'var(--adm-emerald)'
                                      : st === 'expired'
                                      ? 'var(--adm-amber)'
                                      : 'var(--adm-rose)',
                                }}
                              />
                              {st === 'active' ? 'Active' : st === 'expired' ? 'Expired' : 'Redeemed'}
                            </span>
                          </td>
                          <td style={{ fontSize: '0.78rem', whiteSpace: 'nowrap' }}>
                            <div style={{ color: st === 'expired' ? 'var(--adm-amber)' : 'var(--adm-text)', fontWeight: 500 }}>
                              {expInfo.text}
                            </div>
                            {expInfo.sub && (
                              <div style={{ fontSize: '0.71rem', color: 'var(--adm-text-muted)' }}>
                                {expInfo.sub}
                              </div>
                            )}
                          </td>
                          <td style={{ fontSize: '0.78rem', whiteSpace: 'nowrap' }}>
                            {new Date(c.created_at).toLocaleDateString()}
                          </td>
                          <td style={{ textAlign: 'right' }}>
                            <button
                              type="button"
                              className="adm-btn adm-btn--sm adm-btn--danger"
                              onClick={() => handleRevoke(c.code)}
                            >
                              <Trash2 size={13} /> Revoke
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {filteredCoupons.length > 0 && (
              <div className="adm-pagination">
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                  <span>
                    Showing {startIndex + 1}–{Math.min(startIndex + pageSize, filteredCoupons.length)} of {filteredCoupons.length}
                  </span>
                  <select
                    aria-label="Coupons per page"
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
    </div>
  );
}
