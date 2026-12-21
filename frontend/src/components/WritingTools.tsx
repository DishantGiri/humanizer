'use client';

import { useState } from 'react';
import { Fingerprint, ScanText, Repeat2, SpellCheck, Wand2, SlidersHorizontal } from 'lucide-react';
import type { Preferences, AICheckReport, TextStats, RewriteResponse } from '@/lib/api';

export const tools = {
  humanizer: { title: 'AI Humanizer', icon: Wand2, action: 'Humanize text', description: 'Edit for clarity and flow, then compare the changes with your draft.' },
  personal: { title: 'Write Like Me', icon: Fingerprint, action: 'Rewrite in my style', description: 'Use your own writing habits to guide the next edit.' },
  paraphrase: { title: 'AI Paraphraser', icon: Repeat2, action: 'Paraphrase', description: 'Restate your ideas with new phrasing while keeping details and attribution.' },
  grammar: { title: 'Grammar Checker', icon: SpellCheck, action: 'Check grammar', description: 'Check English grammar, sentence boundaries and punctuation without spending a rewrite.' },
  detector: { title: 'AI Text Detector', icon: ScanText, action: 'Check AI signals', description: 'Inspect nine English writing patterns. This estimate cannot prove authorship.' },
};

export type Tool = keyof typeof tools;
export function ToolPicker({ active, onChange }: { active: Tool; onChange: (tool: Tool) => void }) {
  return <nav className="writing-tools" aria-label="Writing tools">
    {(Object.keys(tools) as Tool[]).map(key => {
      const { title, icon: Icon } = tools[key];
      return <button key={key} type="button" aria-pressed={active === key} onClick={() => onChange(key)}>
        <Icon size={17} />{title}
      </button>;
    })}
  </nav>;
}

export function PreferencesPanel({ value, onChange }: { value: Preferences; onChange: (p: Preferences) => void }) {
  const [terms, setTerms] = useState(value.keywords?.join(', ') || '');
  const fields = [
    ['tone', 'Tone', 'Warm and direct'],
    ['audience', 'Audience', 'First-year students'],
    ['language', 'Language or region', 'Auto-detect'],
    ['reading_level', 'Reading level', 'General reader'],
  ] as const;
  return <details className="editor-preferences">
    <summary><SlidersHorizontal size={15} /> Editing preferences
      {Object.values(value).some(v => Array.isArray(v) ? v.length : v) ? ' · Customized' : ''}
    </summary>
    <div className="preference-grid">
      {fields.map(([key, title, placeholder]) => (
        <label key={key}>{title}
          <input placeholder={placeholder} maxLength={100} value={value[key] || ''} onChange={e => onChange({ ...value, [key]: e.target.value })}/>
        </label>
      ))}
      <label>Target words
        <input type="number" min={1} max={5000} placeholder="Approximate" value={value.word_count ?? ''}
          onChange={e => onChange({ ...value, word_count: e.target.value ? Number(e.target.value) : undefined })}/>
      </label>
      <label>Protected keywords
        <input placeholder="Separate with commas" value={terms}
          onChange={e => {
            setTerms(e.target.value);
            onChange({ ...value, keywords: [...new Set(e.target.value.split(',').map(k => k.trim()).filter(Boolean))] });
          }}/>
      </label>
      <label>Output format
        <select
          value={value.output_format || 'original'}
          onChange={e => {
            const fmt = e.target.value as Preferences['output_format'];
            onChange({
              ...value,
              output_format: fmt,
              short_essay: fmt === 'short_essay',
              social_post: fmt === 'social_post',
            });
          }}
        >
          <option value="original">Original structure</option>
          <option value="short_essay">Short Essay (# Title + 3 paragraphs)</option>
          <option value="social_post">Social Post</option>
        </select>
      </label>
    </div>
    <div className="voice-row">
      <span>Use exact capitalization for keywords. Language guides regional spelling and phrasing.</span>
      <button type="button" className="voice-btn push" onClick={() => { setTerms(''); onChange({}); }}>Reset</button>
    </div>
  </details>;
}

export function CheckResults({ stats, report }: { stats: TextStats; report: AICheckReport | null }) {
  const issues = stats.grammar_issues || [];
  return <section aria-live="polite" className="card voice-panel analysis-findings">
    {report ? <>
      <strong>{report.verdict} · {report.overall_score}/{report.max_score} AI signals</strong>
      <p>These are writing patterns, not a probability. Short samples are especially hard to classify.</p>
      {Object.values(report.signals).map(s => (
        <details key={s.code}>
          <summary>{s.name} · {s.score}/3</summary>
          <p>{s.evidence.join(' · ') || 'No matching examples found.'}</p>
        </details>
      ))}
    </> : <>
      <strong>
        {stats.grammar_issues_count || 0} possible grammar {(stats.grammar_issues_count || 0) === 1 ? 'issue' : 'issues'}
      </strong>
      <p>Review these excerpts in your draft. These rules can miss mistakes and flag intentional wording.</p>
      {issues.map((issue, index) => (
        <div className="grammar-finding" key={index}>
          <q>{issue.excerpt}</q>
          <p>{issue.message}</p>
        </div>
      ))}
      {(stats.grammar_issues_count || 0) > issues.length && <p>Showing the first {issues.length} issues.</p>}
    </>}
  </section>;
}

function durations(seconds: number) {
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

export function QualityPanel({ result, check, loading }: {
  result: RewriteResponse | null; check: TextStats | null; loading: boolean;
}) {
  const stats = result?.analysis?.after ?? result?.rewritten_stats ?? check;
  const before = result?.analysis?.before ?? result?.original_stats;
  const report = result?.ai_check;
  const metrics = result?.similarity_metrics;
  const semanticSim = result?.analysis?.semantic_similarity ?? metrics?.semantic_similarity ?? null;
  const paraphrasingDepth = result?.analysis?.paraphrasing_depth ?? metrics?.paraphrasing_depth ?? null;
  const factualPreservation = result?.analysis?.factual_preservation ?? metrics?.factual_preservation ?? null;
  const contentType = result?.analysis?.content_type ?? null;
  const changedSentences = result?.analysis?.changed_sentences;
  const preservedEntities = result?.analysis?.preserved_entities ?? [];
  const warnings = result?.analysis?.warnings ?? [];
  const language = result?.detected_language ?? stats?.detected_language;

  const items: [string, (stats: TextStats) => string | number][] = [
    ['Words', s => s.word_count],
    ['Reading time', s => durations(s.reading_time_seconds)],
    ['Reading ease', s => s.readability_score],
    ['Grammar flags', s => s.grammar_issues_count ?? '—'],
    ['Vocabulary diversity', s => Math.round(s.vocabulary_diversity * 100) + '%'],
    ['MTLD', s => s.mtld != null && s.mtld > 0 ? s.mtld : '—'],
    ['MATTR', s => s.mattr != null && s.mattr > 0 ? Math.round(s.mattr * 100) + '%' : '—'],
    ['Lexical density', s => s.lexical_density != null && s.lexical_density > 0 ? Math.round(s.lexical_density * 100) + '%' : '—'],
    ['Passive sentences', s => s.passive_sentence_percent == null ? '—' : s.passive_sentence_percent + '%'],
    ['Words / sentence', s => s.avg_sentence_length],
  ];

  const delta = stats && before ? stats.word_count - before.word_count : 0;
  const lengths = stats?.sentence_lengths ?? [];
  const buckets = [lengths.filter(n => n <= 8).length, lengths.filter(n => n > 8 && n <= 20).length, lengths.filter(n => n > 20).length];

  return <aside className="card analysis-sidebar-card quality-panel" aria-label="Quality analysis">
    <h3>Quality analysis</h3>
    {!stats ? <p>{loading ? 'Reviewing your text…' : 'Your report will appear here. Rewrites include a before-and-after comparison.'}</p> :
      <>
        {report && <div className="signal-summary">
          <div className="signal-ring" style={{background: `conic-gradient(var(--accent-blue) ${100 * report.overall_score / report.max_score}%, var(--border-subtle) 0)`}}>
            <strong>{report.overall_score}/{report.max_score}</strong>
          </div>
          <div><strong>{report.verdict}</strong><p>AI writing signals</p></div>
        </div>}
        {report && <p>Higher scores indicate more AI-like patterns. This check can’t determine authorship.</p>}
        {language && language !== 'und' && <p>Detected language · {language.toUpperCase()}{language !== 'en' && ' · English writing checks may be inaccurate.'}</p>}
        <table>
          <thead><tr><th>Measure</th>{before && <th>Before</th>}<th>{before ? 'After' : 'Draft'}</th></tr></thead>
          <tbody>
            {items.map(([label, read]) => <tr key={label}><td>{label}</td>{before && <td>{read(before)}</td>}<td>{read(stats)}</td></tr>)}
          </tbody>
        </table>
        {before && <div className="quality-line"><span>Word count change</span><strong>{delta > 0 ? '+' : ''}{delta}</strong></div>}
        {changedSentences != null && <div className="quality-line"><span>Changed sentences</span><strong>{changedSentences} / {stats.sentence_count}</strong></div>}
        {contentType && <div className="quality-line"><span>Content type</span><strong>{contentType.replaceAll('_', ' ')}</strong></div>}
        {paraphrasingDepth != null && <div className="quality-line"><span>Paraphrasing depth</span><strong>{paraphrasingDepth}%</strong></div>}
        {factualPreservation != null && <div className="quality-line"><span>Factual preservation</span><strong>{factualPreservation}%</strong></div>}
        {metrics && <>
          <div className="quality-line"><span>Semantic similarity</span><strong>{semanticSim == null ? 'Unavailable' : semanticSim + '%'}</strong></div>
          {metrics.word_overlap != null && <div className="quality-line"><span>Word overlap</span><strong>{metrics.word_overlap}%</strong></div>}
          <p>{semanticSim == null ? 'Only wording was compared. ' : ''}Check names, numbers and claims before using the draft.</p>
        </>}
        {preservedEntities.length > 0 && <div>
          <h4>Preserved entities</h4>
          <div className="entity-chip-list">
            {preservedEntities.slice(0, 10).map((ent) => <span key={ent} className="chip">{ent}</span>)}
          </div>
        </div>}
        {warnings.length > 0 && <div className="quality-warnings">
          <h4>Notes &amp; warnings</h4>
          {warnings.map((w, idx) => <p key={idx} className="quality-warning-item">{w}</p>)}
        </div>}
        {result?.style_comparison && <table>
          <thead><tr><th>Writing style</th><th>Profile</th><th>After</th></tr></thead>
          <tbody>
            {Object.entries({
              average_sentence_words: 'Words / sentence', average_paragraph_words: 'Words / paragraph',
              short_sentence_percent: 'Short sentences', contractions_per_100_words: 'Contractions / 100 words',
            }).map(([key, label]) => {
              const pair = result.style_comparison?.[key];
              const unit = key === 'short_sentence_percent' ? '%' : '';
              return pair && <tr key={key}><td>{label}</td><td>{pair.profile}{unit}</td><td>{pair.output}{unit}</td></tr>;
            })}
          </tbody>
        </table>}
        {result?.keyword_counts?.map(k => <div className="quality-line" key={k.keyword}>
          <span>{k.keyword}</span><strong>{k.after}/{k.before} kept</strong>
        </div>)}
        {lengths.length > 0 && <div>
          <h4>Sentence lengths</h4>
          {['1–8 words', '9–20 words', '21+ words'].map((label,i) =>
            <div className="length-row" key={label}><span>{label}</span><progress value={buckets[i]} max={lengths.length}/><span>{buckets[i]}</span></div>)}
        </div>}
        <div><h4>Repeated phrases</h4>
          {stats.repeated_phrases.length ? stats.repeated_phrases.map(item =>
            <div key={item.phrase} className="quality-line"><span>{item.phrase}</span><strong>×{item.count}</strong></div>
          ) : <p>None found.</p>}
        </div>
      </>}
  </aside>;
}
