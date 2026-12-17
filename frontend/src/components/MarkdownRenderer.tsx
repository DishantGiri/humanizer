'use client';

import React, { useMemo } from 'react';
import './markdown.css';

type TableAlign = 'left' | 'center' | 'right';

type MarkdownBlock =
  | { type: 'heading'; level: 1 | 2 | 3 | 4 | 5 | 6; text: string }
  | { type: 'paragraph'; text: string }
  | { type: 'code'; lang: string; code: string }
  | { type: 'blockquote'; lines: string[] }
  | { type: 'list'; ordered: boolean; items: string[] }
  | { type: 'hr' }
  | { type: 'table'; headers: string[]; alignments: TableAlign[]; rows: string[][] };

interface MarkdownRendererProps {
  content: string;
  className?: string;
}

const TABLE_DELIMITER_RE = /^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?\s*$/;
const CODE_FENCE_RE = /^\s{0,3}(`{3,}|~{3,})(.*)$/;
const ATX_HEADING_RE = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const SETEXT_RE = /^\s{0,3}(={3,}|-{3,})\s*$/;
const HR_RE = /^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$/;
const BLOCKQUOTE_RE = /^\s{0,3}>\s?(.*)$/;
const UNORDERED_LIST_RE = /^\s{0,3}[-*+]\s+(.*)$/;
const ORDERED_LIST_RE = /^\s{0,3}\d+[.)]\s+(.*)$/;

function splitTableRow(line: string): string[] {
  let trimmed = line.trim();
  if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
  if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);

  const cells: string[] = [];
  let current = '';
  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i];
    if (ch === '\\' && trimmed[i + 1] === '|') {
      current += '|';
      i += 1;
    } else if (ch === '|') {
      cells.push(current.trim());
      current = '';
    } else {
      current += ch;
    }
  }
  cells.push(current.trim());
  return cells;
}

function parseAlignments(delimiterLine: string, colCount: number): TableAlign[] {
  const raw = splitTableRow(delimiterLine);
  const aligns: TableAlign[] = [];
  for (let i = 0; i < colCount; i += 1) {
    const cell = (raw[i] || '').trim();
    const startsColon = cell.startsWith(':');
    const endsColon = cell.endsWith(':');
    if (startsColon && endsColon) aligns.push('center');
    else if (endsColon) aligns.push('right');
    else aligns.push('left');
  }
  return aligns;
}

function isTableStart(lines: string[], idx: number): boolean {
  if (idx + 1 >= lines.length) return false;
  const header = lines[idx];
  const delim = lines[idx + 1];
  return (
    Boolean(header.trim()) &&
    header.includes('|') &&
    delim.includes('|') &&
    delim.includes('-') &&
    TABLE_DELIMITER_RE.test(delim)
  );
}

function sanitizeUrl(url: string): string | null {
  const trimmed = url.trim();
  if (!trimmed) return null;
  if (trimmed.startsWith('#') || (trimmed.startsWith('/') && !trimmed.startsWith('//'))) {
    return trimmed;
  }
  const lower = trimmed.toLowerCase();
  if (lower.startsWith('http://') || lower.startsWith('https://') || lower.startsWith('mailto:')) {
    return trimmed;
  }
  return null;
}

const INLINE_TOKEN_RE =
  /(`[^`\n]+`|!\[[^\]\n]*\]\([^)\n]+\)|\[[^\]\n]+\]\([^)\n]+\)|\*\*\*[^*\n]+?\*\*\*|\*\*[^*\n]+?\*\*|__[^_\n]+?__|~~[^~\n]+?~~|\*[^*\n]+?\*|_[^_\n]+?_)/g;

function renderInline(text: string, keyPrefix: string): React.ReactNode[] {
  if (!text) return [];
  const nodes: React.ReactNode[] = [];
  let lastIndex = 0;
  let tokenIdx = 0;
  INLINE_TOKEN_RE.lastIndex = 0;

  let match: RegExpExecArray | null;
  while ((match = INLINE_TOKEN_RE.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    const key = `${keyPrefix}-${tokenIdx}`;
    tokenIdx += 1;

    if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(<code key={key}>{token.slice(1, -1)}</code>);
    } else if (token.startsWith('![')) {
      const imgMatch = token.match(/^!\[([^\]\n]*)\]\(([^)\n]+)\)$/);
      const safeSrc = imgMatch ? sanitizeUrl(imgMatch[2]) : null;
      if (imgMatch && safeSrc) {
        // eslint-disable-next-line @next/next/no-img-element
        nodes.push(<img key={key} src={safeSrc} alt={imgMatch[1]} />);
      } else {
        nodes.push(token);
      }
    } else if (token.startsWith('[')) {
      const linkMatch = token.match(/^\[([^\]\n]+)\]\(([^)\n]+)\)$/);
      const safeHref = linkMatch ? sanitizeUrl(linkMatch[2]) : null;
      if (linkMatch && safeHref) {
        nodes.push(
          <a key={key} href={safeHref} target="_blank" rel="noopener noreferrer">
            {renderInline(linkMatch[1], `${key}-a`)}
          </a>,
        );
      } else {
        nodes.push(linkMatch ? linkMatch[1] : token);
      }
    } else if (token.startsWith('***') && token.endsWith('***') && token.length > 6) {
      nodes.push(
        <strong key={key}>
          <em>{renderInline(token.slice(3, -3), `${key}-bi`)}</em>
        </strong>,
      );
    } else if (
      ((token.startsWith('**') && token.endsWith('**')) ||
        (token.startsWith('__') && token.endsWith('__'))) &&
      token.length > 4
    ) {
      nodes.push(<strong key={key}>{renderInline(token.slice(2, -2), `${key}-b`)}</strong>);
    } else if (token.startsWith('~~') && token.endsWith('~~') && token.length > 4) {
      nodes.push(<del key={key}>{renderInline(token.slice(2, -2), `${key}-s`)}</del>);
    } else if (
      ((token.startsWith('*') && token.endsWith('*')) ||
        (token.startsWith('_') && token.endsWith('_'))) &&
      token.length > 2
    ) {
      nodes.push(<em key={key}>{renderInline(token.slice(1, -1), `${key}-i`)}</em>);
    } else {
      nodes.push(token);
    }

    lastIndex = INLINE_TOKEN_RE.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function parseMarkdown(source: string): MarkdownBlock[] {
  const normalized = source.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const lines = normalized.split('\n');
  const n = lines.length;
  const blocks: MarkdownBlock[] = [];
  let i = 0;

  while (i < n) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }

    // 1. Fenced code block
    const fenceMatch = line.match(CODE_FENCE_RE);
    if (fenceMatch) {
      const fence = fenceMatch[1];
      const fenceChar = fence[0];
      const fenceLen = fence.length;
      const lang = (fenceMatch[2] || '').trim();
      const closeRe = new RegExp(`^\\s{0,3}${fenceChar === '`' ? '`' : '~'}{${fenceLen},}\\s*$`);
      i += 1;
      const codeLines: string[] = [];
      while (i < n) {
        if (closeRe.test(lines[i])) {
          i += 1;
          break;
        }
        codeLines.push(lines[i]);
        i += 1;
      }
      blocks.push({ type: 'code', lang, code: codeLines.join('\n') });
      continue;
    }

    // 2. ATX Heading
    const headingMatch = line.match(ATX_HEADING_RE);
    if (headingMatch) {
      const level = Math.min(6, Math.max(1, headingMatch[1].length)) as 1 | 2 | 3 | 4 | 5 | 6;
      blocks.push({ type: 'heading', level, text: headingMatch[2].trim() });
      i += 1;
      continue;
    }

    // 3. Setext Heading
    if (i + 1 < n && SETEXT_RE.test(lines[i + 1])) {
      const level = lines[i + 1].trim().startsWith('=') ? 1 : 2;
      blocks.push({ type: 'heading', level, text: line.trim() });
      i += 2;
      continue;
    }

    // 4. GFM Pipe Table
    if (isTableStart(lines, i)) {
      const headers = splitTableRow(lines[i]);
      const alignments = parseAlignments(lines[i + 1], headers.length);
      i += 2;
      const rows: string[][] = [];
      while (i < n && lines[i].trim() && lines[i].includes('|')) {
        const parsedRow = splitTableRow(lines[i]);
        while (parsedRow.length < headers.length) parsedRow.push('');
        rows.push(parsedRow.slice(0, headers.length));
        i += 1;
      }
      blocks.push({ type: 'table', headers, alignments, rows });
      continue;
    }

    // 5. Horizontal Rule
    if (HR_RE.test(line)) {
      blocks.push({ type: 'hr' });
      i += 1;
      continue;
    }

    // 6. Blockquote
    if (BLOCKQUOTE_RE.test(line)) {
      const quoteLines: string[] = [];
      while (i < n) {
        const bq = lines[i].match(BLOCKQUOTE_RE);
        if (!bq) break;
        quoteLines.push(bq[1]);
        i += 1;
      }
      blocks.push({ type: 'blockquote', lines: quoteLines });
      continue;
    }

    // 7. Unordered list
    if (UNORDERED_LIST_RE.test(line)) {
      const items: string[] = [];
      while (i < n) {
        const ul = lines[i].match(UNORDERED_LIST_RE);
        if (!ul) break;
        items.push(ul[1]);
        i += 1;
      }
      blocks.push({ type: 'list', ordered: false, items });
      continue;
    }

    // 8. Ordered list
    if (ORDERED_LIST_RE.test(line)) {
      const items: string[] = [];
      while (i < n) {
        const ol = lines[i].match(ORDERED_LIST_RE);
        if (!ol) break;
        items.push(ol[1]);
        i += 1;
      }
      blocks.push({ type: 'list', ordered: true, items });
      continue;
    }

    // 9. Paragraph
    const paraLines: string[] = [line.trim()];
    i += 1;
    while (i < n) {
      const nxt = lines[i];
      if (!nxt.trim()) break;
      if (
        CODE_FENCE_RE.test(nxt) ||
        ATX_HEADING_RE.test(nxt) ||
        isTableStart(lines, i) ||
        HR_RE.test(nxt) ||
        BLOCKQUOTE_RE.test(nxt) ||
        UNORDERED_LIST_RE.test(nxt) ||
        ORDERED_LIST_RE.test(nxt) ||
        (i + 1 < n && SETEXT_RE.test(lines[i + 1]))
      ) {
        break;
      }
      paraLines.push(nxt.trim());
      i += 1;
    }
    blocks.push({ type: 'paragraph', text: paraLines.join(' ') });
  }

  return blocks;
}

export default function MarkdownRenderer({ content, className = '' }: MarkdownRendererProps) {
  const blocks = useMemo(() => parseMarkdown(content || ''), [content]);

  return (
    <div className={`md-wysiwyg ${className}`.trim()}>
      {blocks.map((block, idx) => {
        const key = `md-block-${idx}`;
        switch (block.type) {
          case 'heading': {
            const inner = renderInline(block.text, key);
            if (block.level === 1) return <h1 key={key}>{inner}</h1>;
            if (block.level === 2) return <h2 key={key}>{inner}</h2>;
            if (block.level === 3) return <h3 key={key}>{inner}</h3>;
            if (block.level === 4) return <h4 key={key}>{inner}</h4>;
            if (block.level === 5) return <h5 key={key}>{inner}</h5>;
            return <h6 key={key}>{inner}</h6>;
          }
          case 'paragraph':
            return <p key={key}>{renderInline(block.text, key)}</p>;
          case 'hr':
            return <hr key={key} />;
          case 'code':
            return (
              <div key={key} className="md-code-block">
                {block.lang && <div className="md-code-lang">{block.lang}</div>}
                <pre>
                  <code>{block.code}</code>
                </pre>
              </div>
            );
          case 'blockquote':
            return (
              <blockquote key={key}>
                {block.lines.map((ln, lIdx) => (
                  <p key={`${key}-q-${lIdx}`}>{renderInline(ln, `${key}-q-${lIdx}`)}</p>
                ))}
              </blockquote>
            );
          case 'list': {
            const ListTag = block.ordered ? 'ol' : 'ul';
            return (
              <ListTag key={key}>
                {block.items.map((item, iIdx) => (
                  <li key={`${key}-li-${iIdx}`}>{renderInline(item, `${key}-li-${iIdx}`)}</li>
                ))}
              </ListTag>
            );
          }
          case 'table':
            return (
              <div key={key} className="md-table-wrap">
                <table>
                  <thead>
                    <tr>
                      {block.headers.map((header, hIdx) => (
                        <th key={`${key}-th-${hIdx}`} style={{ textAlign: block.alignments[hIdx] || 'left' }}>
                          {renderInline(header, `${key}-th-${hIdx}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, rIdx) => (
                      <tr key={`${key}-tr-${rIdx}`}>
                        {row.map((cell, cIdx) => (
                          <td
                            key={`${key}-td-${rIdx}-${cIdx}`}
                            style={{ textAlign: block.alignments[cIdx] || 'left' }}
                          >
                            {renderInline(cell, `${key}-td-${rIdx}-${cIdx}`)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          default:
            return null;
        }
      })}
    </div>
  );
}
