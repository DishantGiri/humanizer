/**
 * Markdown detection, plain-text conversion, consistent prose word counting, and filename utilities.
 */

const ATX_HEADING_RE = /^\s{0,3}#{1,6}\s+\S/m;
const SETEXT_UNDERLINE_RE = /^\s{0,3}(={3,}|-{3,})\s*$/;
const TABLE_DELIMITER_RE = /^\s*\|?(?:\s*:?-{3,}:?\s*\|){1,40}\s*(?::?-{3,}:?\s*\|?)?\s*$/;
const CODE_FENCE_RE = /^\s{0,3}(`{3,}|~{3,})/m;
const BLOCKQUOTE_RE = /^\s{0,3}>\s+\S/m;
const HR_RE = /^\s{0,3}(?:-{3,}|\*{3,}|_{3,})(?:[ \t]+[-*_]+)*\s*$/m;
const LINK_OR_IMG_RE = /!?\[[^\]\n]{1,300}\]\([^)\n]{1,500}\)/;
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
 * Converts Markdown syntax down to clean plain text while preserving code content and table cells.
 */
export function stripMarkdown(text: string): string {
  if (!text) return '';
  return text
    .replace(/\r\n/g, '\n')
    .replace(/\r/g, '\n')
    .replace(/^\s{0,3}(`{3,}|~{3,})[^\n]*$/gm, '')
    .replace(/^\s*\|?(?:\s*:?-{3,}:?\s*\|){1,40}\s*(?::?-{3,}:?\s*\|?)?\s*$/gm, '')
    .replace(/^\s{0,3}(?:-{3,}|\*{3,}|_{3,})(?:[ \t]+[-*_]+)*\s*$/gm, '')
    .replace(/!\[([^\]\n]{0,300})\]\([^)\n]{1,500}\)/g, '$1')
    .replace(/\[([^\]\n]{1,300})\]\([^)\n]{1,500}\)/g, '$1')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s{0,3}(?:>\s*)+/gm, '')
    .replace(/^\s*[-*+•]\s+/gm, '')
    .replace(/^\s*\d+[.)]\s+/gm, '')
    .replace(/\|/g, ' ')
    .replace(/(\*\*\*|\*\*|__|~~|`)/g, '')
    .replace(/(^|\s)[*_]([^\s*_])/g, '$1$2')
    .replace(/([^\s*_])[*_](?=\s|$|[.,!?;:])/g, '$1')
    .replace(/[ \t]{2,}/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

/**
 * Counts prose words consistently with the backend `count_prose_words` and external editors.
 */
export function countProseWords(text: string, isMarkdown?: boolean): number {
  if (!text || !text.trim()) return 0;
  const md = isMarkdown ?? detectMarkdown(text);
  const source = md ? stripMarkdown(text) : text;
  const matches = source.match(/\S*[\p{L}\p{N}]\S*/gu);
  return matches ? matches.length : 0;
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
