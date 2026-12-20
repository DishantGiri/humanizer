'use client';

import React from 'react';
import {
  Check,
  X,
  Minus,
  ShieldCheck,
  RefreshCw,
  Loader2,
  Sparkles,
  AlertCircle,
} from 'lucide-react';
import type { DetectorCheckReport, DetectorItem } from '@/lib/api';

interface DetectorCheckPanelProps {
  report: DetectorCheckReport;
  checking?: boolean;
  retrying?: boolean;
  statusMessage?: string | null;
  onRunLiveCheck: () => void;
  onRetryHumanize: () => void;
}

function DetectorBadgeIcon({ item }: { item: DetectorItem }) {
  if (item.status === 'pass') {
    return (
      <span className="det-status det-status--pass" title={item.reason || 'Passed'}>
        <Check size={12} strokeWidth={3} />
      </span>
    );
  }
  if (item.status === 'mixed') {
    return (
      <span className="det-status det-status--mixed" title={item.reason || 'Mixed signals'}>
        <AlertCircle size={12} strokeWidth={2.5} />
      </span>
    );
  }
  if (item.status === 'fail') {
    return (
      <span className="det-status det-status--fail" title={item.reason || 'Flagged as AI-like'}>
        <X size={12} strokeWidth={3} />
      </span>
    );
  }
  return (
    <span
      className="det-status det-status--unconfigured"
      title={item.reason || (item.status === 'error' ? 'Detector API error' : 'Not configured')}
    >
      <Minus size={11} strokeWidth={2.5} />
    </span>
  );
}

export default function DetectorCheckPanel({
  report,
  checking = false,
  retrying = false,
  statusMessage = null,
  onRunLiveCheck,
  onRetryHumanize,
}: DetectorCheckPanelProps) {
  const aiPct = Math.min(100, Math.max(0, report.overall_ai_percent ?? 0));
  // Semi-circle arc length (r = 56 => pi * 56 ≈ 175.93)
  const radius = 56;
  const arcLen = Math.PI * radius;
  const dashOffset = arcLen * (1 - aiPct / 100);

  const color =
    report.overall_status === 'pass'
      ? '#10b981'
      : report.overall_status === 'fail'
        ? '#f43f5e'
        : '#f59e0b';

  const shortTag = report.external_executed_count > 0
    ? `AVG AI (${report.executed_count} checks)`
    : 'INTERNAL AI CHECK';

  return (
    <div className="detector-panel" role="region" aria-label="AI Check Results">
      <div className="detector-panel__gauge-col">
        <div className="detector-gauge">
          <svg viewBox="0 0 140 82" className="detector-gauge__svg" aria-hidden="true">
            <path
              d="M 14 70 A 56 56 0 0 1 126 70"
              fill="none"
              stroke="rgba(148, 163, 184, 0.25)"
              strokeWidth="12"
              strokeLinecap="round"
            />
            <path
              d="M 14 70 A 56 56 0 0 1 126 70"
              fill="none"
              stroke={color}
              strokeWidth="12"
              strokeLinecap="round"
              strokeDasharray={arcLen}
              strokeDashoffset={dashOffset}
              style={{ transition: 'stroke-dashoffset 0.45s ease, stroke 0.3s ease' }}
            />
          </svg>
          <div className="detector-gauge__value">
            <span className="detector-gauge__pct">{aiPct.toFixed(1)}%</span>
            <span className="detector-gauge__label" style={{ color }}>{shortTag}</span>
          </div>
        </div>
        <p className="detector-panel__verdict">{report.summary_label}</p>
        <div className="detector-panel__actions">
          <button
            type="button"
            className="diff-copy-btn"
            onClick={onRunLiveCheck}
            disabled={checking || retrying}
          >
            {checking ? <Loader2 size={12} className="spinner-animate" /> : <RefreshCw size={12} />}
            <span>{checking ? 'Checking…' : 'Check Live APIs'}</span>
          </button>
          {!report.all_passed && (
            <button
              type="button"
              className="det-retry-btn"
              onClick={onRetryHumanize}
              disabled={retrying || checking}
            >
              {retrying ? <Loader2 size={12} className="spinner-animate" /> : <Sparkles size={12} />}
              <span>{retrying ? 'Retrying…' : 'Retry Humanize'}</span>
            </button>
          )}
        </div>
        {statusMessage && <p className="detector-panel__note">{statusMessage}</p>}
      </div>

      <div className="detector-panel__grid-col">
        <div className="detector-panel__heading">
          <ShieldCheck size={14} color={color} />
          <span>Checking result ({report.executed_count} executed):</span>
        </div>

        <div className="detector-grid">
          {report.detectors.map((item) => (
            <div
              key={item.id}
              className={`detector-item detector-item--${item.status}`}
              title={item.reason || item.name}
            >
              <span className="detector-item__name">{item.name}</span>
              <div className="detector-item__right">
                {item.ai_percent !== null && (
                  <span className="detector-item__pct">{item.ai_percent.toFixed(0)}%</span>
                )}
                <DetectorBadgeIcon item={item} />
              </div>
            </div>
          ))}
        </div>

        <div className="detector-legend">
          <span className="detector-legend__item" style={{ color: '#10b981' }}>
            <Check size={12} strokeWidth={3} /> Human-written (passed)
          </span>
          <span className="detector-legend__item" style={{ color: '#f59e0b' }}>
            <AlertCircle size={12} /> Mixed signals
          </span>
          <span className="detector-legend__item" style={{ color: '#f43f5e' }}>
            <X size={12} strokeWidth={3} /> AI-flagged
          </span>
          <span className="detector-legend__item" style={{ color: 'var(--text-tertiary)' }}>
            <Minus size={11} /> Not connected / no credits
          </span>
        </div>
      </div>
    </div>
  );
}
