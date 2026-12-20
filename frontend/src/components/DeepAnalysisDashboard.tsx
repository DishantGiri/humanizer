'use client';

import React, { useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  Download,
  FileText,
  Printer,
  CheckCircle2,
  AlertTriangle,
} from 'lucide-react';
import type { DeepAnalysisReport, DeepSentenceItem } from '@/lib/api';

interface DeepAnalysisDashboardProps {
  report: DeepAnalysisReport;
}

function CircularScore({ label, value }: { label: string; value: number }) {
  const pct = Math.min(100, Math.max(0, value));
  const r = 24;
  const c = 2 * Math.PI * r;
  const offset = c * (1 - pct / 100);
  const color = pct >= 80 ? '#10b981' : pct >= 60 ? '#f59e0b' : '#f43f5e';

  return (
    <div className="deep-ring-card">
      <svg viewBox="0 0 60 60" className="deep-ring-svg" aria-hidden="true">
        <circle cx="30" cy="30" r={r} fill="none" stroke="rgba(148,163,184,0.22)" strokeWidth="5" />
        <circle
          cx="30"
          cy="30"
          r={r}
          fill="none"
          stroke={color}
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={offset}
          transform="rotate(-90 30 30)"
        />
        <text x="30" y="34" textAnchor="middle" fontSize="12" fontWeight="700" fill="currentColor">
          {Math.round(pct)}
        </text>
      </svg>
      <span className="deep-ring-label">{label}</span>
    </div>
  );
}

export default function DeepAnalysisDashboard({ report }: DeepAnalysisDashboardProps) {
  const [selectedSent, setSelectedSent] = useState<DeepSentenceItem | null>(
    report.sentences.find((s) => s.status === 'needs_review') ?? report.sentences[0] ?? null,
  );
  const [openSection, setOpenSection] = useState<'sentences' | 'macro' | 'micro'>('sentences');

  const handleDownloadJson = () => {
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'cloakwriter-deep-analysis.json';
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleDownloadCsv = () => {
    const header = ['Sentence ID', 'Words', 'Complexity', 'Status', 'Grammar Issues', 'Readability Issues', 'Clarity Suggestions', 'Text'];
    const rows = report.sentences.map((s) => [
      s.sentence_id,
      s.word_count,
      s.sentence_complexity,
      s.status,
      s.grammar_issues.join('; '),
      s.readability_issues.join('; '),
      s.clarity_suggestions.join('; '),
      `"${(s.original_sentence || '').replace(/"/g, '""')}"`,
    ]);
    const csv = [header.join(','), ...rows.map((r) => r.join(','))].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'cloakwriter-deep-analysis.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  const { assessment, macro, micro } = report;

  return (
    <div className="deep-analysis-panel glass-card">
      <div className="deep-analysis-header">
        <div>
          <h3 className="deep-analysis-title">4-Stage Linguistic Quality Report</h3>
          <p className="deep-analysis-sub">
            Editorial quality is measured independently from AI authorship signals ({report.processing_time_ms} ms).
          </p>
        </div>
        <div className="deep-analysis-exports">
          <button type="button" className="diff-copy-btn" onClick={handleDownloadJson}>
            <Download size={12} />
            <span>JSON</span>
          </button>
          <button type="button" className="diff-copy-btn" onClick={handleDownloadCsv}>
            <FileText size={12} />
            <span>CSV</span>
          </button>
          <button type="button" className="diff-copy-btn" onClick={() => window.print()}>
            <Printer size={12} />
            <span>PDF / Print</span>
          </button>
        </div>
      </div>

      {/* Stage 4: Circular Quality Indicators */}
      <div className="deep-rings-grid">
        <CircularScore label="Editorial Quality" value={assessment.overall_editorial_quality} />
        <CircularScore label="Grammar" value={assessment.grammar_quality} />
        <CircularScore label="Readability" value={assessment.readability} />
        <CircularScore label="Clarity" value={assessment.clarity} />
        <CircularScore label="Vocab Diversity" value={assessment.vocabulary_diversity} />
        <CircularScore label="Consistency" value={assessment.writing_consistency} />
        <CircularScore label="Low Repetition" value={assessment.repetition} />
        {assessment.meaning_preservation !== null && (
          <CircularScore label="Meaning Kept" value={assessment.meaning_preservation} />
        )}
      </div>

      {/* Expandable Stage 2: Interactive Sentence Highlighting */}
      <div className="deep-accordion">
        <button
          type="button"
          className="deep-accordion__trigger"
          onClick={() => setOpenSection(openSection === 'sentences' ? 'macro' : 'sentences')}
        >
          <span>Stage 2 — Interactive Sentence Analysis ({report.sentences.length} sentences)</span>
          {openSection === 'sentences' ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
        </button>
        {openSection === 'sentences' && (
          <div className="deep-sentences-split">
            <div className="deep-sentence-doc">
              {report.sentences.map((s) => {
                const isSelected = selectedSent?.sentence_id === s.sentence_id;
                return (
                  <button
                    key={s.sentence_id}
                    type="button"
                    onClick={() => setSelectedSent(s)}
                    className={`deep-sent-chip deep-sent-chip--${s.status} ${isSelected ? 'deep-sent-chip--selected' : ''}`}
                    title={`Sentence ${s.sentence_id} (${s.sentence_complexity} complexity)`}
                  >
                    {s.original_sentence}{' '}
                  </button>
                );
              })}
            </div>
            {selectedSent && (
              <div className="deep-sent-detail">
                <div className="deep-sent-detail__head">
                  <strong>Sentence #{selectedSent.sentence_id}</strong>
                  <span className="diff-chip">
                    {selectedSent.word_count} words · {selectedSent.sentence_complexity} complexity
                  </span>
                </div>
                <p className="deep-sent-detail__quote">{selectedSent.original_sentence}</p>
                {selectedSent.status === 'clean' ? (
                  <div className="deep-sent-clean">
                    <CheckCircle2 size={14} color="#10b981" />
                    <span>No grammar, readability, or clarity issues flagged.</span>
                  </div>
                ) : (
                  <ul className="deep-sent-issues">
                    {selectedSent.grammar_issues.map((g, i) => (
                      <li key={`g-${i}`}><AlertTriangle size={12} color="#f43f5e" /> Grammar: {g}</li>
                    ))}
                    {selectedSent.readability_issues.map((r, i) => (
                      <li key={`r-${i}`}><AlertTriangle size={12} color="#f59e0b" /> Readability: {r}</li>
                    ))}
                    {selectedSent.clarity_suggestions.map((c, i) => (
                      <li key={`c-${i}`}><AlertTriangle size={12} color="#3b82f6" /> Clarity: {c}</li>
                    ))}
                    {selectedSent.repeated_expressions.length > 0 && (
                      <li>Repeated: {selectedSent.repeated_expressions.join(', ')}</li>
                    )}
                  </ul>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Expandable Stage 1: Macro Analysis */}
      <div className="deep-accordion">
        <button
          type="button"
          className="deep-accordion__trigger"
          onClick={() => setOpenSection(openSection === 'macro' ? 'micro' : 'macro')}
        >
          <span>Stage 1 — Macro Document Metrics</span>
          {openSection === 'macro' ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
        </button>
        {openSection === 'macro' && (
          <div className="deep-metrics-grid">
            <div><span>Words</span><strong>{macro.word_count}</strong></div>
            <div><span>Sentences</span><strong>{macro.sentence_count}</strong></div>
            <div><span>Paragraphs</span><strong>{macro.paragraph_count}</strong></div>
            <div><span>Avg Sentence</span><strong>{macro.avg_sentence_length}w</strong></div>
            <div><span>Readability</span><strong>{macro.readability_score} ({macro.readability_grade})</strong></div>
            <div><span>Coherence</span><strong>{macro.document_coherence}%</strong></div>
            <div><span>MTLD / MATTR</span><strong>{macro.mtld} / {macro.mattr}</strong></div>
            <div><span>Reading Time</span><strong>{macro.reading_time.label}</strong></div>
          </div>
        )}
      </div>

      {/* Expandable Stage 3: Micro Analysis */}
      <div className="deep-accordion">
        <button
          type="button"
          className="deep-accordion__trigger"
          onClick={() => setOpenSection(openSection === 'micro' ? 'sentences' : 'micro')}
        >
          <span>Stage 3 — Micro Linguistic Metrics</span>
          {openSection === 'micro' ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
        </button>
        {openSection === 'micro' && (
          <div className="deep-metrics-grid">
            <div><span>Lexical Density</span><strong>{micro.lexical_density}%</strong></div>
            <div><span>Grammatical Consistency</span><strong>{micro.grammatical_consistency}%</strong></div>
            <div><span>Common / Mod / Rare Words</span><strong>{micro.word_frequency_distribution.common} / {micro.word_frequency_distribution.moderate} / {micro.word_frequency_distribution.rare}</strong></div>
            <div><span>Redundant Expressions</span><strong>{micro.redundant_expressions.length}</strong></div>
          </div>
        )}
      </div>
    </div>
  );
}
