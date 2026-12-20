'use client';

import React, { useState } from 'react';
import {
  Columns,
  GitCommit,
  X,
  Plus,
  Minus,
  Copy,
  Check,
  ArrowLeftRight,
  ListChecks,
  AlignJustify,
  Sparkles,
  RotateCcw,
  Loader2,
} from 'lucide-react';
import type { DiffWord, SentenceChange, ParagraphChange } from '@/lib/api';
import { countProseWords } from '@/lib/markdown';

/**
 * Align the backend wordDiff token stream (equal/insert) onto the actual rewritten
 * string so paragraph breaks, line breaks, and spacing stay verbatim while changed
 * phrases are highlighted in green.
 */
export function HighlightedOutputText({
  text,
  wordDiff,
  className,
  style,
}: {
  text: string;
  wordDiff: DiffWord[];
  className?: string;
  style?: React.CSSProperties;
}) {
  if (!text || !wordDiff.length) {
    return (
      <div className={className} style={{ whiteSpace: 'pre-wrap', ...style }}>
        {text}
      </div>
    );
  }

  const rewTokens = wordDiff.filter((d) => d.type !== 'delete');
  const pieces = text.split(/(\s+)/);
  const segments: Array<{ type: 'equal' | 'insert'; text: string }> = [];
  let tokIdx = 0;

  for (const piece of pieces) {
    if (!piece) continue;
    if (/^\s+$/.test(piece)) {
      const hasNewline = piece.includes('\n');
      const last = segments[segments.length - 1];
      if (last && !hasNewline) {
        // Keep consecutive inserted words merged in one clean green pill unless crossing a line break
        const nextWordIdx = tokIdx;
        const nextIsSame = nextWordIdx < rewTokens.length && rewTokens[nextWordIdx].type === last.type;
        if (nextIsSame) {
          last.text += piece;
          continue;
        }
      }
      segments.push({ type: 'equal', text: piece });
      continue;
    }

    const tokenType: 'equal' | 'insert' =
      tokIdx < rewTokens.length && rewTokens[tokIdx].value.toLowerCase() === piece.toLowerCase()
        ? (rewTokens[tokIdx++].type === 'insert' ? 'insert' : 'equal')
        : tokIdx < rewTokens.length
          ? (rewTokens[tokIdx++].type === 'insert' ? 'insert' : 'equal')
          : 'equal';

    const last = segments[segments.length - 1];
    if (last && last.type === tokenType && !last.text.includes('\n')) {
      last.text += piece;
    } else {
      segments.push({ type: tokenType, text: piece });
    }
  }

  return (
    <div className={className} style={{ whiteSpace: 'pre-wrap', ...style }}>
      {segments.map((seg, idx) =>
        seg.type === 'insert' ? (
          <span key={idx} className="diff-word--insert">
            {seg.text}
          </span>
        ) : (
          <React.Fragment key={idx}>{seg.text}</React.Fragment>
        )
      )}
    </div>
  );
}

function renderInlineComparison(original: string, rewritten: string): React.ReactNode {
  if (!rewritten) return '—';
  if (!original || original === rewritten) return rewritten;

  const origWords = original.trim().split(/\s+/);
  const rewWords = rewritten.trim().split(/\s+/);
  const m = origWords.length;
  const n = rewWords.length;

  // Guard against overly large cards
  if (m * n > 40000) return <span className="diff-word--insert">{rewritten}</span>;

  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      if (origWords[i - 1].toLowerCase() === rewWords[j - 1].toLowerCase()) {
        dp[i][j] = dp[i - 1][j - 1] + 1;
      } else {
        dp[i][j] = Math.max(dp[i - 1][j], dp[i][j - 1]);
      }
    }
  }

  const tags: Array<'equal' | 'insert'> = new Array(n).fill('insert');
  let i = m;
  let j = n;
  while (i > 0 && j > 0) {
    if (origWords[i - 1].toLowerCase() === rewWords[j - 1].toLowerCase()) {
      tags[j - 1] = 'equal';
      i--;
      j--;
    } else if (dp[i - 1][j] >= dp[i][j - 1]) {
      i--;
    } else {
      j--;
    }
  }

  const groups: Array<{ type: 'equal' | 'insert'; words: string[] }> = [];
  for (let k = 0; k < n; k++) {
    const t = tags[k];
    const last = groups[groups.length - 1];
    if (last && last.type === t) {
      last.words.push(rewWords[k]);
    } else {
      groups.push({ type: t, words: [rewWords[k]] });
    }
  }

  return groups.map((g, idx) =>
    g.type === 'insert' ? (
      <React.Fragment key={idx}>
        <span className="diff-word--insert">{g.words.join(' ')}</span>
        {idx < groups.length - 1 ? ' ' : ''}
      </React.Fragment>
    ) : (
      <React.Fragment key={idx}>
        {g.words.join(' ')}
        {idx < groups.length - 1 ? ' ' : ''}
      </React.Fragment>
    )
  );
}

interface DiffViewProps {
  wordDiff: DiffWord[];
  original: string;
  rewritten: string;
  isMarkdown?: boolean;
  sentenceChanges?: SentenceChange[];
  paragraphChanges?: ParagraphChange[];
  onToggleSentence?: (index: number, useOriginal: boolean) => void;
  onToggleParagraph?: (index: number, useOriginal: boolean) => void;
  onRequestAlternatives?: (sentence: string) => Promise<string[]>;
  onApplySentenceAlternative?: (index: number, originalSentence: string, currentRewritten: string, alternative: string) => void;
}

export default function DiffView({
  wordDiff,
  original,
  rewritten,
  isMarkdown = false,
  sentenceChanges = [],
  paragraphChanges = [],
  onToggleSentence,
  onToggleParagraph,
  onRequestAlternatives,
  onApplySentenceAlternative,
}: DiffViewProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [viewMode, setViewMode] = useState<'side-by-side' | 'inline' | 'sentences' | 'paragraphs'>('side-by-side');
  const [copiedOriginal, setCopiedOriginal] = useState(false);
  const [copiedRewritten, setCopiedRewritten] = useState(false);
  const [loadingAltIdx, setLoadingAltIdx] = useState<number | null>(null);
  const [alternativesByIdx, setAlternativesByIdx] = useState<Record<number, string[]>>({});
  const [altErrorByIdx, setAltErrorByIdx] = useState<Record<number, string>>({});

  if (!wordDiff.length && !original && !rewritten) return null;

  const handleCopyOriginal = () => {
    navigator.clipboard.writeText(original);
    setCopiedOriginal(true);
    setTimeout(() => setCopiedOriginal(false), 2000);
  };

  const handleCopyRewritten = () => {
    navigator.clipboard.writeText(rewritten);
    setCopiedRewritten(true);
    setTimeout(() => setCopiedRewritten(false), 2000);
  };

  const handleFetchAlternatives = async (idx: number, targetSentence: string) => {
    if (!onRequestAlternatives || !targetSentence.trim()) return;
    setLoadingAltIdx(idx);
    setAltErrorByIdx((prev) => ({ ...prev, [idx]: '' }));
    try {
      const alts = await onRequestAlternatives(targetSentence);
      setAlternativesByIdx((prev) => ({ ...prev, [idx]: alts }));
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not fetch alternatives.';
      setAltErrorByIdx((prev) => ({ ...prev, [idx]: msg }));
    } finally {
      setLoadingAltIdx(null);
    }
  };

  // Group consecutive diff tokens into coherent phrase blocks for clear inline reading
  const groupedDiff: Array<{ type: 'equal' | 'insert' | 'delete'; text: string }> = [];
  let currentGroup: { type: 'equal' | 'insert' | 'delete'; words: string[] } | null = null;

  for (const item of wordDiff) {
    if (!currentGroup) {
      currentGroup = { type: item.type, words: [item.value] };
    } else if (currentGroup.type === item.type) {
      currentGroup.words.push(item.value);
    } else {
      groupedDiff.push({ type: currentGroup.type, text: currentGroup.words.join(' ') });
      currentGroup = { type: item.type, words: [item.value] };
    }
  }
  if (currentGroup) {
    groupedDiff.push({ type: currentGroup.type, text: currentGroup.words.join(' ') });
  }

  const origWordCount = countProseWords(original, isMarkdown);
  const rewWordCount = countProseWords(rewritten, isMarkdown);

  return (
    <div className="diff-section">
      <div className="diff-toggle-bar">
        <button
          type="button"
          id="toggle-diff-view"
          className={`diff-toggle__btn ${isOpen ? 'diff-toggle__btn--active' : ''}`}
          onClick={() => setIsOpen(!isOpen)}
        >
          {isOpen ? <X size={14} /> : <ArrowLeftRight size={14} />}
          <span>{isOpen ? 'Hide Detailed Diff' : 'Show Detailed Diff & Review'}</span>
        </button>

        {isOpen && (
          <div className="diff-mode-switcher">
            <button
              type="button"
              className={`diff-mode-btn ${viewMode === 'side-by-side' ? 'diff-mode-btn--active' : ''}`}
              onClick={() => setViewMode('side-by-side')}
            >
              <Columns size={13} />
              <span>Side-by-Side (Recommended)</span>
            </button>
            <button
              type="button"
              className={`diff-mode-btn ${viewMode === 'inline' ? 'diff-mode-btn--active' : ''}`}
              onClick={() => setViewMode('inline')}
            >
              <GitCommit size={13} />
              <span>Inline Diff</span>
            </button>
            {sentenceChanges.length > 0 && (
              <button
                type="button"
                className={`diff-mode-btn ${viewMode === 'sentences' ? 'diff-mode-btn--active' : ''}`}
                onClick={() => setViewMode('sentences')}
              >
                <ListChecks size={13} />
                <span>Sentences</span>
              </button>
            )}
            {paragraphChanges.length > 0 && (
              <button
                type="button"
                className={`diff-mode-btn ${viewMode === 'paragraphs' ? 'diff-mode-btn--active' : ''}`}
                onClick={() => setViewMode('paragraphs')}
              >
                <AlignJustify size={13} />
                <span>Paragraphs</span>
              </button>
            )}
          </div>
        )}
      </div>

      {isOpen && (
        <div className="diff-container glass-card">
          {viewMode === 'side-by-side' ? (
            <div className="diff-side-by-side">
              <div className="diff-column diff-column--original">
                <div className="diff-column__header">
                  <div className="diff-column__title-group">
                    <span className="diff-badge diff-badge--original">Original Text</span>
                    <span className="diff-chip">{origWordCount} words</span>
                  </div>
                  <button
                    type="button"
                    className="diff-copy-btn"
                    onClick={handleCopyOriginal}
                    title="Copy Original Text"
                  >
                    {copiedOriginal ? <Check size={13} color="#10b981" /> : <Copy size={13} />}
                    <span>{copiedOriginal ? 'Copied' : 'Copy'}</span>
                  </button>
                </div>
                <div className="diff-column__body">
                  {original.split('\n\n').map((para, idx) => (
                    <p key={idx} className="diff-paragraph">{para}</p>
                  ))}
                </div>
              </div>

              <div className="diff-column diff-column--rewritten">
                <div className="diff-column__header">
                  <div className="diff-column__title-group">
                    <span className="diff-badge diff-badge--rewritten">Humanized Text</span>
                    <span className="diff-chip">{rewWordCount} words</span>
                  </div>
                  <button
                    type="button"
                    className="diff-copy-btn"
                    onClick={handleCopyRewritten}
                    title="Copy Humanized Text"
                  >
                    {copiedRewritten ? <Check size={13} color="#10b981" /> : <Copy size={13} />}
                    <span>{copiedRewritten ? 'Copied' : 'Copy'}</span>
                  </button>
                </div>
                <div className="diff-column__body">
                  {wordDiff.length > 0 ? (
                    <HighlightedOutputText text={rewritten} wordDiff={wordDiff} className="diff-paragraph" />
                  ) : (
                    rewritten.split('\n\n').map((para, idx) => (
                      <p key={idx} className="diff-paragraph">{para}</p>
                    ))
                  )}
                </div>
              </div>
            </div>
          ) : viewMode === 'inline' ? (
            <div className="diff-inline-view">
              <div className="diff-text">
                {groupedDiff.map((group, i) => {
                  if (group.type === 'equal') {
                    return <span key={i}>{group.text} </span>;
                  }
                  if (group.type === 'insert') {
                    return (
                      <span key={i} className="diff-word--insert">
                        {group.text}
                      </span>
                    );
                  }
                  if (group.type === 'delete') {
                    return (
                      <span key={i} className="diff-word--delete">
                        {group.text}
                      </span>
                    );
                  }
                  return <span key={i}>{group.text} </span>;
                })}
              </div>

              <div className="diff-legend">
                <span className="diff-legend__item">
                  <Plus size={12} color="var(--accent-emerald)" />
                  <span className="diff-word--insert" style={{ marginRight: 4 }}>added</span>
                  Inserted / transformed words
                </span>
                <span className="diff-legend__item">
                  <Minus size={12} color="var(--accent-red)" />
                  <span className="diff-word--delete" style={{ marginRight: 4 }}>removed</span>
                  Deleted original words
                </span>
              </div>
            </div>
          ) : viewMode === 'sentences' ? (
            <div className="review-changes-list">
              {sentenceChanges.map((item) => {
                const isReverted = item.status === 'unchanged' && item.original && item.rewritten === item.original;
                const activeSentence = item.rewritten || item.original;
                const alts = alternativesByIdx[item.index] || [];
                return (
                  <div key={item.index} className="review-change-card">
                    <div className="review-change-card__header">
                      <span className="diff-chip">Sentence {item.index + 1} · {item.status}</span>
                      <div className="review-change-card__actions">
                        {item.original && item.rewritten && item.original !== item.rewritten && onToggleSentence && (
                          <button
                            type="button"
                            className="diff-copy-btn"
                            onClick={() => onToggleSentence(item.index, true)}
                            title="Reject change and restore original sentence"
                          >
                            <RotateCcw size={12} />
                            <span>Reject / Revert</span>
                          </button>
                        )}
                        {isReverted && onToggleSentence && (
                          <button
                            type="button"
                            className="diff-copy-btn"
                            onClick={() => onToggleSentence(item.index, false)}
                            title="Accept rewritten version"
                          >
                            <Check size={12} />
                            <span>Accept Change</span>
                          </button>
                        )}
                        {onRequestAlternatives && activeSentence && (
                          <button
                            type="button"
                            className="diff-copy-btn"
                            disabled={loadingAltIdx === item.index}
                            onClick={() => handleFetchAlternatives(item.index, item.original || activeSentence)}
                          >
                            {loadingAltIdx === item.index ? (
                              <Loader2 size={12} className="spinner-animate" />
                            ) : (
                              <Sparkles size={12} />
                            )}
                            <span>Alternatives</span>
                          </button>
                        )}
                      </div>
                    </div>
                    <div className="review-change-card__grid">
                      <div>
                        <div className="review-change-label">Original</div>
                        <p className="review-change-text">{item.original || '—'}</p>
                      </div>
                      <div>
                        <div className="review-change-label">Rewritten</div>
                        <p className="review-change-text review-change-text--new">
                          {renderInlineComparison(item.original, item.rewritten)}
                        </p>
                      </div>
                    </div>
                    {altErrorByIdx[item.index] && (
                      <p className="review-alt-error">{altErrorByIdx[item.index]}</p>
                    )}
                    {alts.length > 0 && (
                      <div className="review-alternatives">
                        <div className="review-change-label">Click an alternative to apply:</div>
                        {alts.map((alt, altIdx) => (
                          <button
                            key={altIdx}
                            type="button"
                            className="review-alt-option"
                            onClick={() => {
                              onApplySentenceAlternative?.(item.index, item.original, item.rewritten, alt);
                              setAlternativesByIdx((prev) => {
                                const next = { ...prev };
                                delete next[item.index];
                                return next;
                              });
                            }}
                          >
                            <Check size={12} />
                            <span>{alt}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="review-changes-list">
              {paragraphChanges.map((item) => (
                <div key={item.index} className="review-change-card">
                  <div className="review-change-card__header">
                    <span className="diff-chip">Paragraph {item.index + 1} · {item.status} ({item.similarity}% match)</span>
                    <div className="review-change-card__actions">
                      {item.original && item.rewritten && item.original !== item.rewritten && onToggleParagraph && (
                        <button
                          type="button"
                          className="diff-copy-btn"
                          onClick={() => onToggleParagraph(item.index, true)}
                        >
                          <RotateCcw size={12} />
                          <span>Revert Paragraph</span>
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="review-change-card__grid">
                    <div>
                      <div className="review-change-label">Original</div>
                      <p className="review-change-text">{item.original || '—'}</p>
                    </div>
                    <div>
                      <div className="review-change-label">Rewritten</div>
                      <p className="review-change-text review-change-text--new">
                        {renderInlineComparison(item.original, item.rewritten)}
                      </p>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
