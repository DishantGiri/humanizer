'use client';

import React, { useMemo, useState } from 'react';
import {
  Users,
  Crown,
  Sparkles,
  FileText,
  Ticket,
  Search,
  X,
  Activity,
} from 'lucide-react';
import {
  formatModeLabel,
  formatPlanLabel,
  type AdminAnalyticsResponse,
  type AdminDailyTrend,
} from '@/lib/api';
import { getAvatarInitial } from '@/lib/utils';

interface AnalyticsSectionProps {
  analytics: AdminAnalyticsResponse | null;
  loading: boolean;
  timeframeDays: number;
  onChangeTimeframe: (days: number) => void;
}

type ChartMetric = 'rewrites' | 'words' | 'new_users';

const TIER_COLORS: Record<string, string> = {
  free: '#71717a',
  plus: '#3b82f6',
  pro: '#10b981',
  enterprise: '#f59e0b',
};

export default function AnalyticsSection({
  analytics,
  loading,
  timeframeDays,
  onChangeTimeframe,
}: AnalyticsSectionProps) {
  const [chartMetric, setChartMetric] = useState<ChartMetric>('rewrites');
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const [activityQuery, setActivityQuery] = useState('');

  const stats = analytics?.stats;
  const trends: AdminDailyTrend[] = useMemo(
    () => analytics?.daily_trends || [],
    [analytics?.daily_trends]
  );

  const chartStats = useMemo(() => {
    const values = trends.map((d) => d[chartMetric]);
    const maxVal = Math.max(1, ...values);
    const total = values.reduce((sum, v) => sum + v, 0);
    return { values, maxVal, total };
  }, [trends, chartMetric]);

  const filteredActivity = useMemo(() => {
    const list = analytics?.recent_activity || [];
    const q = activityQuery.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (item) =>
        item.user_name.toLowerCase().includes(q) ||
        item.user_email.toLowerCase().includes(q) ||
        item.original_snippet.toLowerCase().includes(q) ||
        item.mode.toLowerCase().includes(q)
    );
  }, [analytics?.recent_activity, activityQuery]);

  const planRows = useMemo(() => {
    const bd = analytics?.plan_breakdown || {};
    const freeCount = bd.free || 0;
    const plusCount = (bd.plus || 0) + (bd.starter || 0);
    const proCount = bd.pro || 0;
    const entCount = bd.enterprise || 0;
    const total = Math.max(1, freeCount + plusCount + proCount + entCount);

    return [
      { key: 'free', label: 'Free', price: '$0/mo', count: freeCount, pct: Math.round((freeCount / total) * 100), mrr: 0, color: TIER_COLORS.free },
      { key: 'plus', label: 'Plus', price: '$1/mo', count: plusCount, pct: Math.round((plusCount / total) * 100), mrr: plusCount * 1, color: TIER_COLORS.plus },
      { key: 'pro', label: 'Pro', price: '$2/mo', count: proCount, pct: Math.round((proCount / total) * 100), mrr: proCount * 2, color: TIER_COLORS.pro },
      { key: 'enterprise', label: 'Enterprise', price: '$5/mo', count: entCount, pct: Math.round((entCount / total) * 100), mrr: entCount * 5, color: TIER_COLORS.enterprise },
    ];
  }, [analytics?.plan_breakdown]);

  // SVG chart dimensions
  const svgW = 640;
  const svgH = 210;
  const padL = 44;
  const padR = 12;
  const padT = 14;
  const padB = 28;
  const plotW = svgW - padL - padR;
  const plotH = svgH - padT - padB;

  const points = useMemo(() => {
    if (trends.length === 0) return [];
    const step = trends.length > 1 ? plotW / (trends.length - 1) : plotW / 2;
    return trends.map((d, i) => {
      const val = d[chartMetric];
      const x = trends.length > 1 ? padL + i * step : padL + plotW / 2;
      const y = padT + plotH - (val / chartStats.maxVal) * plotH;
      return { x, y, val, item: d };
    });
  }, [trends, chartMetric, chartStats.maxVal, plotW, plotH]);

  const linePath = useMemo(() => {
    if (points.length === 0) return '';
    return points.map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
  }, [points]);

  const areaPath = useMemo(() => {
    if (points.length === 0) return '';
    const baseY = padT + plotH;
    const first = points[0];
    const last = points[points.length - 1];
    return `${linePath} L ${last.x.toFixed(1)} ${baseY} L ${first.x.toFixed(1)} ${baseY} Z`;
  }, [linePath, points, plotH]);

  const hoveredPoint = hoveredIdx !== null ? points[hoveredIdx] : null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      {/* ── Unified 5-Cell KPI Strip ──────────────────────────────────────── */}
      <div className="adm-kpi-strip">
        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label-row">
            <span className="adm-kpi-cell__label">Total Users</span>
            <span className="adm-kpi-cell__icon"><Users size={15} /></span>
          </div>
          <div className="adm-kpi-cell__value">
            {loading && !stats ? '—' : (stats?.total_users ?? 0).toLocaleString()}
          </div>
          <div className="adm-kpi-cell__meta">
            <span className="adm-delta-pos">+{stats?.new_users_7d ?? 0}</span>
            <span>last 7 days</span>
          </div>
        </div>

        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label-row">
            <span className="adm-kpi-cell__label">Paid Subscribers</span>
            <span className="adm-kpi-cell__icon"><Crown size={15} /></span>
          </div>
          <div className="adm-kpi-cell__value">
            {loading && !stats ? '—' : (stats?.active_subscribers ?? 0).toLocaleString()}
          </div>
          <div className="adm-kpi-cell__meta">
            <span>{stats?.conversion_rate ?? 0}% conv.</span>
            <span>·</span>
            <span className="adm-delta-pos">${stats?.estimated_mrr_usd ?? 0}/mo MRR</span>
          </div>
        </div>

        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label-row">
            <span className="adm-kpi-cell__label">Humanizations</span>
            <span className="adm-kpi-cell__icon"><Sparkles size={15} /></span>
          </div>
          <div className="adm-kpi-cell__value">
            {loading && !stats ? '—' : (stats?.total_rewrites ?? 0).toLocaleString()}
          </div>
          <div className="adm-kpi-cell__meta">
            <span className="adm-delta-pos">{stats?.rewrites_today ?? 0} today</span>
            <span>·</span>
            <span>{stats?.rewrites_7d ?? 0} in 7d</span>
          </div>
        </div>

        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label-row">
            <span className="adm-kpi-cell__label">Words Processed</span>
            <span className="adm-kpi-cell__icon"><FileText size={15} /></span>
          </div>
          <div className="adm-kpi-cell__value">
            {loading && !stats ? '—' : (stats?.total_words ?? 0).toLocaleString()}
          </div>
          <div className="adm-kpi-cell__meta">
            <span>~{(stats?.avg_words_per_rewrite ?? 0).toLocaleString()} words / doc</span>
          </div>
        </div>

        <div className="adm-kpi-cell">
          <div className="adm-kpi-cell__label-row">
            <span className="adm-kpi-cell__label">Active Coupons</span>
            <span className="adm-kpi-cell__icon"><Ticket size={15} /></span>
          </div>
          <div className="adm-kpi-cell__value">
            {loading && !stats ? '—' : (stats?.active_coupons ?? stats?.total_coupons ?? 0).toLocaleString()}
          </div>
          <div className="adm-kpi-cell__meta">
            <span>{stats?.redeemed_coupons ?? 0} used</span>
            <span>·</span>
            <span>{stats?.expired_coupons ?? 0} expired</span>
          </div>
        </div>
      </div>

      {/* ── Row 1: Activity Trend Chart + Subscription Distribution ───────── */}
      <div className="adm-grid-analytics">
        <div className="adm-panel">
          <div className="adm-panel__header">
            <div>
              <h3 className="adm-panel__title">Platform Activity Trend</h3>
              <p className="adm-panel__desc">
                {chartStats.total.toLocaleString()}{' '}
                {chartMetric === 'rewrites' ? 'humanizations' : chartMetric === 'words' ? 'words processed' : 'new signups'}{' '}
                over the last {timeframeDays} days
              </p>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <div className="adm-segmented" role="tablist" aria-label="Chart metric">
                <button
                  type="button"
                  className={`adm-segmented__btn ${chartMetric === 'rewrites' ? 'adm-segmented__btn--active' : ''}`}
                  onClick={() => setChartMetric('rewrites')}
                >
                  Humanizations
                </button>
                <button
                  type="button"
                  className={`adm-segmented__btn ${chartMetric === 'words' ? 'adm-segmented__btn--active' : ''}`}
                  onClick={() => setChartMetric('words')}
                >
                  Words
                </button>
                <button
                  type="button"
                  className={`adm-segmented__btn ${chartMetric === 'new_users' ? 'adm-segmented__btn--active' : ''}`}
                  onClick={() => setChartMetric('new_users')}
                >
                  New Users
                </button>
              </div>
              <div className="adm-segmented" role="tablist" aria-label="Timeframe">
                {[7, 14, 30].map((d) => (
                  <button
                    key={d}
                    type="button"
                    className={`adm-segmented__btn ${timeframeDays === d ? 'adm-segmented__btn--active' : ''}`}
                    onClick={() => onChangeTimeframe(d)}
                  >
                    {d}D
                  </button>
                ))}
              </div>
            </div>
          </div>

          {trends.length === 0 ? (
            <div className="adm-empty" style={{ height: '220px', justifyContent: 'center' }}>
              <Activity size={20} />
              <span>No daily trend data available yet.</span>
            </div>
          ) : (
            <div
              className="adm-chart-wrap"
              onMouseLeave={() => setHoveredIdx(null)}
            >
              <svg
                viewBox={`0 0 ${svgW} ${svgH}`}
                preserveAspectRatio="none"
                className="adm-chart-svg"
                role="img"
                aria-label="Daily platform activity chart"
              >
                <defs>
                  <linearGradient id="admAreaFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--adm-accent)" stopOpacity="0.22" />
                    <stop offset="100%" stopColor="var(--adm-accent)" stopOpacity="0.01" />
                  </linearGradient>
                </defs>

                {/* Horizontal Y gridlines */}
                {[0, 0.25, 0.5, 0.75, 1].map((ratio) => {
                  const y = padT + plotH * (1 - ratio);
                  const labelVal = Math.round(chartStats.maxVal * ratio);
                  return (
                    <g key={ratio}>
                      <line
                        x1={padL}
                        x2={svgW - padR}
                        y1={y}
                        y2={y}
                        stroke="var(--adm-border)"
                        strokeDasharray={ratio === 0 ? undefined : '3 3'}
                      />
                      <text
                        x={padL - 8}
                        y={y + 3}
                        textAnchor="end"
                        fill="var(--adm-text-muted)"
                        fontSize="10"
                      >
                        {labelVal >= 1000 ? `${(labelVal / 1000).toFixed(1)}k` : labelVal}
                      </text>
                    </g>
                  );
                })}

                {/* Area & Line */}
                <path d={areaPath} fill="url(#admAreaFill)" />
                <path
                  d={linePath}
                  fill="none"
                  stroke="var(--adm-accent)"
                  strokeWidth="2"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />

                {/* X-axis ticks */}
                {points.map((pt, idx) => {
                  const showTick =
                    idx === 0 ||
                    idx === points.length - 1 ||
                    idx % Math.max(1, Math.floor(points.length / 5)) === 0;
                  if (!showTick) return null;
                  return (
                    <text
                      key={pt.item.date}
                      x={pt.x}
                      y={svgH - 6}
                      textAnchor="middle"
                      fill="var(--adm-text-muted)"
                      fontSize="10"
                    >
                      {pt.item.label}
                    </text>
                  );
                })}

                {/* Active hover rule & dot */}
                {hoveredPoint && (
                  <g>
                    <line
                      x1={hoveredPoint.x}
                      x2={hoveredPoint.x}
                      y1={padT}
                      y2={padT + plotH}
                      stroke="var(--adm-border-strong)"
                      strokeDasharray="3 3"
                    />
                    <circle
                      cx={hoveredPoint.x}
                      cy={hoveredPoint.y}
                      r="4.5"
                      fill="var(--adm-accent)"
                      stroke="var(--adm-surface)"
                      strokeWidth="2"
                    />
                  </g>
                )}

                {/* Hover hit columns */}
                {points.map((pt, idx) => {
                  const colW = points.length > 1 ? plotW / (points.length - 1) : plotW;
                  return (
                    <rect
                      key={pt.item.date}
                      x={Math.max(padL, pt.x - colW / 2)}
                      y={padT}
                      width={colW}
                      height={plotH}
                      fill="transparent"
                      style={{ cursor: 'crosshair' }}
                      onMouseEnter={() => setHoveredIdx(idx)}
                    />
                  );
                })}
              </svg>

              {hoveredPoint && (
                <div
                  className="adm-chart-tooltip"
                  style={{
                    left: hoveredPoint.x > svgW * 0.65 ? undefined : `${Math.min(72, (hoveredPoint.x / svgW) * 100 + 2)}%`,
                    right: hoveredPoint.x > svgW * 0.65 ? `${Math.min(72, ((svgW - hoveredPoint.x) / svgW) * 100 + 2)}%` : undefined,
                  }}
                >
                  <div className="adm-chart-tooltip__date">{hoveredPoint.item.label}</div>
                  <div className="adm-chart-tooltip__row">
                    <span>Humanizations</span>
                    <span className="adm-chart-tooltip__val">{hoveredPoint.item.rewrites}</span>
                  </div>
                  <div className="adm-chart-tooltip__row">
                    <span>Words</span>
                    <span className="adm-chart-tooltip__val">{hoveredPoint.item.words.toLocaleString()}</span>
                  </div>
                  <div className="adm-chart-tooltip__row">
                    <span>New users</span>
                    <span className="adm-chart-tooltip__val">{hoveredPoint.item.new_users}</span>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Subscription Distribution */}
        <div className="adm-panel" style={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
          <div>
            <div className="adm-panel__header">
              <div>
                <h3 className="adm-panel__title">Subscription Tiers</h3>
                <p className="adm-panel__desc">Active accounts by plan &amp; est. MRR</p>
              </div>
              <span className="adm-badge">{stats?.total_users ?? 0} total</span>
            </div>

            <div className="adm-stacked-bar" aria-label="Subscription tier distribution">
              {planRows.map((row) =>
                row.count > 0 ? (
                  <div
                    key={row.key}
                    style={{ width: `${Math.max(row.pct, 3)}%`, background: row.color }}
                    title={`${row.label}: ${row.count} (${row.pct}%)`}
                  />
                ) : null
              )}
            </div>

            <div className="adm-tier-list">
              {planRows.map((row) => (
                <div key={row.key} className="adm-tier-row">
                  <div className="adm-tier-row__left">
                    <span className="adm-dot" style={{ background: row.color }} />
                    <span>{row.label}</span>
                    <span style={{ fontWeight: 400, fontSize: '0.74rem', color: 'var(--adm-text-muted)' }}>
                      {row.price}
                    </span>
                  </div>
                  <div className="adm-tier-row__right">
                    <strong style={{ color: 'var(--adm-text)' }}>{row.count}</strong>
                    <span style={{ width: '36px', textAlign: 'right' }}>{row.pct}%</span>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div
            style={{
              marginTop: '14px',
              paddingTop: '12px',
              borderTop: '1px solid var(--adm-border)',
              display: 'flex',
              justifyContent: 'space-between',
              fontSize: '0.8rem',
              color: 'var(--adm-text-secondary)',
            }}
          >
            <span>Estimated Monthly Recurring</span>
            <strong style={{ color: 'var(--adm-text)', fontVariantNumeric: 'tabular-nums' }}>
              ${stats?.estimated_mrr_usd ?? 0}/mo
            </strong>
          </div>
        </div>
      </div>

      {/* ── Row 2: Writing Modes & Intensity + Top Users ──────────────────── */}
      <div className="adm-grid-2col">
        <div className="adm-panel">
          <div className="adm-panel__header">
            <div>
              <h3 className="adm-panel__title">Writing Modes &amp; Intensity</h3>
              <p className="adm-panel__desc">Share of rewrites across humanizer modes and levels</p>
            </div>
          </div>

          {(analytics?.mode_breakdown || []).length === 0 ? (
            <div className="adm-empty">
              <span>No humanization history recorded yet.</span>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              {(analytics?.mode_breakdown || []).slice(0, 6).map((m) => (
                <div key={m.mode} className="adm-bar-row">
                  <div className="adm-bar-row__top">
                    <span style={{ fontWeight: 600, color: 'var(--adm-text)' }}>{m.mode}</span>
                    <span style={{ color: 'var(--adm-text-secondary)' }}>
                      {m.count} ({m.percentage}%) · {m.words.toLocaleString()} words
                    </span>
                  </div>
                  <div className="adm-bar-track">
                    <div className="adm-bar-fill" style={{ width: `${m.percentage}%` }} />
                  </div>
                </div>
              ))}

              {(analytics?.level_breakdown || []).length > 0 && (
                <div style={{ marginTop: '8px', paddingTop: '14px', borderTop: '1px solid var(--adm-border)' }}>
                  <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--adm-text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '10px' }}>
                    Rewrite Intensity Distribution
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '8px' }}>
                    {(analytics?.level_breakdown || []).map((lvl) => (
                      <div
                        key={lvl.level}
                        style={{
                          padding: '10px',
                          borderRadius: '8px',
                          background: 'var(--adm-surface-subtle)',
                          border: '1px solid var(--adm-border)',
                        }}
                      >
                        <div style={{ fontSize: '0.74rem', color: 'var(--adm-text-muted)' }}>
                          Level {lvl.level} · {lvl.label}
                        </div>
                        <div style={{ fontSize: '1.05rem', fontWeight: 700, color: 'var(--adm-text)', marginTop: '3px', fontVariantNumeric: 'tabular-nums' }}>
                          {lvl.count}{' '}
                          <span style={{ fontSize: '0.75rem', fontWeight: 500, color: 'var(--adm-text-secondary)' }}>
                            ({lvl.percentage}%)
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="adm-panel">
          <div className="adm-panel__header">
            <div>
              <h3 className="adm-panel__title">Top Active Users</h3>
              <p className="adm-panel__desc">Highest volume accounts by processed words &amp; rewrites</p>
            </div>
          </div>

          {(analytics?.top_users || []).length === 0 ? (
            <div className="adm-empty">
              <span>No user activity yet.</span>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              {(analytics?.top_users || []).map((tu, idx) => (
                <div
                  key={tu.id}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '12px',
                    padding: '10px 12px',
                    borderRadius: '8px',
                    background: 'var(--adm-surface-subtle)',
                    border: '1px solid var(--adm-border)',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
                    <span style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--adm-text-muted)', width: '16px', fontVariantNumeric: 'tabular-nums' }}>
                      {idx + 1}.
                    </span>
                    <div className="adm-avatar">{getAvatarInitial(tu.name) || 'U'}</div>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--adm-text)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {tu.name}
                      </div>
                      <div style={{ fontSize: '0.74rem', color: 'var(--adm-text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {tu.email}
                      </div>
                    </div>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexShrink: 0 }}>
                    <span className="adm-badge">{formatPlanLabel(tu.plan)}</span>
                    <div style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                      <div style={{ fontSize: '0.82rem', fontWeight: 700, color: 'var(--adm-text)' }}>
                        {tu.words > 0 ? `${tu.words.toLocaleString()} w` : `${tu.rewrites} runs`}
                      </div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--adm-text-muted)' }}>
                        {tu.rewrites} {tu.rewrites === 1 ? 'rewrite' : 'rewrites'}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* ── Row 3: Recent Humanizations Log ───────────────────────────────── */}
      <div className="adm-panel adm-panel--flush">
        <div
          style={{
            padding: '16px 20px',
            borderBottom: '1px solid var(--adm-border)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '12px',
          }}
        >
          <div>
            <h3 className="adm-panel__title">Recent Humanizations</h3>
            <p className="adm-panel__desc">Latest documents processed across the platform</p>
          </div>

          <div className="adm-search-wrap" style={{ maxWidth: '280px' }}>
            <Search size={14} className="adm-search-wrap__icon" />
            <input
              type="text"
              className="adm-input adm-input--search"
              placeholder="Filter logs by user or mode..."
              value={activityQuery}
              onChange={(e) => setActivityQuery(e.target.value)}
            />
            {activityQuery && (
              <button
                type="button"
                className="adm-search-clear"
                onClick={() => setActivityQuery('')}
                aria-label="Clear activity filter"
              >
                <X size={14} />
              </button>
            )}
          </div>
        </div>

        <div className="adm-table-wrap">
          <table className="adm-table">
            <thead>
              <tr>
                <th>User</th>
                <th>Excerpt</th>
                <th>Mode</th>
                <th>Words</th>
                <th>Processed</th>
              </tr>
            </thead>
            <tbody>
              {filteredActivity.length === 0 ? (
                <tr>
                  <td colSpan={5}>
                    <div className="adm-empty">
                      <span>No matching humanization activity found.</span>
                    </div>
                  </td>
                </tr>
              ) : (
                filteredActivity.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <div style={{ fontWeight: 600, color: 'var(--adm-text)' }}>{item.user_name}</div>
                      <div style={{ fontSize: '0.75rem', color: 'var(--adm-text-muted)' }}>{item.user_email}</div>
                    </td>
                    <td style={{ maxWidth: '340px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {item.original_snippet}
                    </td>
                    <td>
                      <span className="adm-badge adm-badge--blue">{formatModeLabel(item.mode)}</span>
                    </td>
                    <td style={{ fontWeight: 600, color: 'var(--adm-text)', fontVariantNumeric: 'tabular-nums' }}>
                      {item.word_count.toLocaleString()}
                    </td>
                    <td style={{ fontSize: '0.78rem', whiteSpace: 'nowrap' }}>
                      {new Date(item.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
