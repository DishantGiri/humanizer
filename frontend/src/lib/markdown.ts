/**
 * Markdown detection, plain-text conversion, and filename utilities.
 */

const ATX_HEADING_RE = /^\s{0,3}#{1,6}\s+\S/m;
const SETEXT_UNDERLINE_RE = /^\s{0,3}(={3,}|-{3,})\s*$/;
const TABLE_DELIMITER_RE = /^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?\s*$/;
const CODE_FENCE_RE = /^\s{0,3}(`{3,}|~{3,})/m;
const BLOCKQUOTE_RE = /^\s{0,3}>\s+\S/m;
const HR_RE = /^\s{0,3}(?:[-*_]\s*){3,}$/m;
const LINK_OR_IMG_RE = /!?\[[^\]\n]+\]\([^)\n]+\)/;
const BOLD_OR_CODE_RE = /\*\*[^\s*][^*\n]*?\*\*|`[^`\n]+`/;
const LIST_ITEM_RE = /^\s*(?:[-*+]|\d+[.)])\s+\S/gm;

/**
 * Returns true when text contains Markdown structural syntax or formatting.
 * Tuned to match backend `has_markdown_syntax` without false positives on prose.
 */
export function detectMarkdown(text: string): boolean {
  if (!text || !text.trim()) return false;
  const normalized = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');

  if (ATX_HEADING_RE.test(normalized)) return true;

  const lines = normalized.split('\n');
  for (let i = 0; i < lines.length - 1; i += 1) {
    const line = lines[i];
    const next = lines[i + 1];
    if (line.trim() && SETEXT_UNDERLINE_RE.test(next)) {
      return true;
    }
    if (line.trim() && line.includes('|') && next.includes('|') && next.includes('-') && TABLE_DELIMITER_RE.test(next)) {
      return true;
    }
  }

  if (CODE_FENCE_RE.test(normalized)) return true;
  if (BLOCKQUOTE_RE.test(normalized)) return true;
  if (HR_RE.test(normalized)) return true;
  if (LINK_OR_IMG_RE.test(normalized)) return true;
  if (BOLD_OR_CODE_RE.test(normalized)) return true;

  const listMatches = normalized.match(LIST_ITEM_RE);
  if (listMatches && listMatches.length >= 2) return true;

  return false;
}

/**
 * Strips common Markdown syntax down to plain text (only when user requests it).
 */
export function stripMarkdown(text: string): string {
  if (!text) return '';
  return text
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\*([^*]+)\*/g, '$1')
    .replace(/__([^_]+)__/g, '$1')
    .replace(/_([^_]+)_/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/```[\s\S]*?```/g, '')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/^\s{0,3}>\s?/gm, '')
    .replace(/^\s*[-*+]\s+/gm, '')
    .replace(/^\s*\d+[.)]\s+/gm, '');
}

/**
 * Generates a clean `.md` download filename from the uploaded filename when present.
 */
export function getMarkdownDownloadFilename(uploadedFileName: string | null): string {
  if (!uploadedFileName) return 'humanized_text.md';
  const trimmed = uploadedFileName.trim();
  const match = trimmed.match(/^(.+?)\.(md|markdown)$/i);
  if (match && match[1]) {
    return `${match[1]}-humanized.md`;
  }
  return 'humanized_text.md';
}
