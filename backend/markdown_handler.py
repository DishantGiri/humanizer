"""
Lossless Markdown Parser, Protector & Humanization Orchestrator.

Preserves structural Markdown (H1-H6 headings, GFM pipe tables, fenced code blocks,
horizontal rules, blank lines, list markers, blockquote prefixes, inline code,
images, and link URLs) verbatim while delegating only prose blocks to the
humanizer pipeline.
"""

from __future__ import annotations

import re
from typing import Callable, Dict, List, Tuple


_ATX_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}(?:\s+\S.*|\s*)$")
_ATX_HEADING_DETECT_RE = re.compile(r"^\s{0,3}#{1,6}\s+\S", re.MULTILINE)
_SETEXT_UNDERLINE_RE = re.compile(r"^\s{0,3}(={3,}|-{3,})\s*$")
_TABLE_DELIMITER_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?\s*$")
_CODE_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
_HR_RE = re.compile(r"^\s{0,3}(?:-{3,}|\*{3,}|_{3,})(?:[ \t]+[-*_]+)*\s*$")
_BLOCKQUOTE_RE = re.compile(r"^(\s{0,3}(?:>\s*)+)(.*)$")
_LIST_ITEM_RE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)(.*)$")
_LIST_KEY_COLON_BEFORE_RE = re.compile(r"^(\*\*[^*\n]+?:\*\*\s+)(.+)$")
_LIST_KEY_COLON_AFTER_RE = re.compile(r"^(\*\*[^*\n]+\*\*:\s+)(.+)$")


def _is_table_delimiter(line: str) -> bool:
    return "|" in line and "-" in line and bool(_TABLE_DELIMITER_RE.match(line))


def _is_table_start(lines: List[str], idx: int) -> bool:
    if idx + 1 >= len(lines):
        return False
    header = lines[idx]
    delim = lines[idx + 1]
    return "|" in header and bool(header.strip()) and _is_table_delimiter(delim)


def has_markdown_syntax(text: str) -> bool:
    """Return True if *text* contains meaningful Markdown structure or formatting."""
    if not text or not text.strip():
        return False

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")

    if _ATX_HEADING_DETECT_RE.search(normalized):
        return True

    lines = normalized.split("\n")
    for idx in range(len(lines) - 1):
        if lines[idx].strip() and _SETEXT_UNDERLINE_RE.match(lines[idx + 1]):
            return True
        if _is_table_start(lines, idx):
            return True

    if re.search(r"^\s{0,3}(`{3,}|~{3,})", normalized, re.MULTILINE):
        return True
    if re.search(r"^\s{0,3}>\s+\S", normalized, re.MULTILINE):
        return True
    if re.search(r"^\s{0,3}(?:-{3,}|\*{3,}|_{3,})(?:[ \t]+[-*_]+)*\s*$", normalized, re.MULTILINE):
        return True
    if re.search(r"!?\[[^\]\n]+\]\([^)\n]+\)", normalized):
        return True
    if re.search(r"\*\*[^\s*][^*\n]*?\*\*|`[^`\n]+`", normalized):
        return True

    list_lines = re.findall(r"^\s*(?:[-*+]|\d+[.)])\s+\S", normalized, re.MULTILINE)
    if len(list_lines) >= 2:
        return True

    return False


def parse_markdown_blocks(text: str) -> List[Dict]:
    """
    Split a Markdown document into an ordered list of blocks such that joining
    each block's `raw` field with `'\\n'` reconstructs the normalized input losslessly.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    n = len(lines)
    i = 0
    blocks: List[Dict] = []

    while i < n:
        line = lines[i]

        # 1. Blank line (preserved verbatim)
        if not line.strip():
            blocks.append({"type": "blank", "protected": True, "raw": line})
            i += 1
            continue

        # 2. Fenced code block (preserved verbatim)
        fence_match = _CODE_FENCE_RE.match(line)
        if fence_match:
            fence = fence_match.group(1)
            fence_char = fence[0]
            fence_len = len(fence)
            close_re = re.compile(rf"^\s{{0,3}}{re.escape(fence_char)}{{{fence_len},}}\s*$")
            start = i
            i += 1
            while i < n:
                if close_re.match(lines[i]):
                    i += 1
                    break
                i += 1
            blocks.append({
                "type": "code_block",
                "protected": True,
                "raw": "\n".join(lines[start:i]),
            })
            continue

        # 3. ATX Heading (# .. ######) — preserved verbatim
        if _ATX_HEADING_RE.match(line):
            blocks.append({"type": "heading", "protected": True, "raw": line})
            i += 1
            continue

        # 4. Setext Heading (Title\n=== or Title\n---) — preserved verbatim
        if i + 1 < n and _SETEXT_UNDERLINE_RE.match(lines[i + 1]):
            blocks.append({
                "type": "heading",
                "protected": True,
                "raw": "\n".join(lines[i : i + 2]),
            })
            i += 2
            continue

        # 5. GFM Pipe Table — preserved verbatim
        if _is_table_start(lines, i):
            start = i
            i += 2  # header + delimiter row
            while i < n and lines[i].strip() and "|" in lines[i]:
                i += 1
            blocks.append({
                "type": "table",
                "protected": True,
                "raw": "\n".join(lines[start:i]),
            })
            continue

        # 6. Horizontal rule — preserved verbatim
        if _HR_RE.match(line):
            blocks.append({"type": "hr", "protected": True, "raw": line})
            i += 1
            continue

        # 7. Blockquote (contiguous `> ` lines)
        bq_match = _BLOCKQUOTE_RE.match(line)
        if bq_match:
            start = i
            bq_lines: List[Tuple[str, str]] = []
            while i < n:
                m = _BLOCKQUOTE_RE.match(lines[i])
                if not m:
                    break
                bq_lines.append((m.group(1), m.group(2)))
                i += 1
            blocks.append({
                "type": "blockquote",
                "protected": False,
                "raw": "\n".join(lines[start:i]),
                "lines": bq_lines,
            })
            continue

        # 8. List item
        list_match = _LIST_ITEM_RE.match(line)
        if list_match:
            prefix, content = list_match.group(1), list_match.group(2)
            # Keep optional bold key label verbatim (`- **Key:** value`)
            key_match = _LIST_KEY_COLON_BEFORE_RE.match(content) or _LIST_KEY_COLON_AFTER_RE.match(content)
            if key_match:
                prefix = prefix + key_match.group(1)
                content = key_match.group(2)
            blocks.append({
                "type": "list_item",
                "protected": False,
                "raw": line,
                "prefix": prefix,
                "content": content,
            })
            i += 1
            continue

        # 9. Prose paragraph (stop before blank lines or any structural block start)
        start = i
        i += 1
        while i < n:
            nxt = lines[i]
            if not nxt.strip():
                break
            if (
                _CODE_FENCE_RE.match(nxt)
                or _ATX_HEADING_RE.match(nxt)
                or _is_table_start(lines, i)
                or _HR_RE.match(nxt)
                or _BLOCKQUOTE_RE.match(nxt)
                or _LIST_ITEM_RE.match(nxt)
                or (i + 1 < n and _SETEXT_UNDERLINE_RE.match(lines[i + 1]))
            ):
                break
            i += 1
        blocks.append({
            "type": "paragraph",
            "protected": False,
            "raw": "\n".join(lines[start:i]),
        })

    return blocks


def protect_inline_markdown(text: str) -> Tuple[str, Dict[str, str]]:
    """
    Replace inline code spans, Markdown images, and Markdown link URLs with
    immutable alphanumeric tokens (`MDTOK0X`, `MDTOK1X`, ...) so LLMs and cleanup
    passes never corrupt code snippets or URLs.
    """
    placeholders: Dict[str, str] = {}
    counter = 0

    def _alloc(original: str) -> str:
        nonlocal counter
        token = f"MDTOK{counter}X"
        counter += 1
        placeholders[token] = original
        return token

    # 1. Inline code spans
    protected = re.sub(r"`[^`\n]+`", lambda m: _alloc(m.group(0)), text)

    # 2. Markdown images ![alt](url)
    protected = re.sub(r"!\[[^\]\n]*\]\([^)\n]+\)", lambda m: _alloc(m.group(0)), protected)

    # 3. Markdown link targets [label](url) -> keep [label] editable, freeze URL
    protected = re.sub(
        r"(\[[^\]\n]+\]\()([^)\n]+)(\))",
        lambda m: f"{m.group(1)}{_alloc(m.group(2))}{m.group(3)}",
        protected,
    )

    return protected, placeholders


def restore_inline_markdown(text: str, placeholders: Dict[str, str]) -> str:
    """Restore `MDTOK...X` placeholders back to their original code/image/URL strings."""
    if not placeholders or not text:
        return text
    restored = text
    for token, original in placeholders.items():
        restored = re.sub(re.escape(token), lambda _m, orig=original: orig, restored, flags=re.IGNORECASE)
    return restored


def _strip_accidental_wrappers(text: str) -> str:
    """Remove stray fenced code blocks or ATX heading prefixes added by an LLM."""
    cleaned = text.strip()
    fence_wrap = re.match(r"^```[a-zA-Z0-9_-]*\n([\s\S]*?)\n```$", cleaned)
    if fence_wrap:
        cleaned = fence_wrap.group(1).strip()
    cleaned = re.sub(r"^\s{0,3}#{1,6}\s+", "", cleaned)
    return cleaned.strip()


def _humanize_prose_chunk(prose: str, humanize_fn: Callable[[str], str]) -> str:
    if len(prose.split()) < 3:
        return prose
    protected, placeholders = protect_inline_markdown(prose)
    rewritten = humanize_fn(protected)
    if not rewritten or not rewritten.strip():
        return prose
    cleaned = _strip_accidental_wrappers(rewritten)
    tokens = re.findall(r"MDTOK\d+X", cleaned, re.I)
    if not cleaned or [t.upper() for t in tokens] != re.findall(r"MDTOK\d+X", protected):
        return prose
    return restore_inline_markdown(cleaned, placeholders)


def humanize_markdown_document(text: str, humanize_fn: Callable[[str], str]) -> str:
    """
    Humanize a Markdown document while preserving headings (H1-H6), tables,
    fenced code blocks, horizontal rules, blank lines, list markers,
    blockquote prefixes, inline code, images, and link URLs verbatim.
    """
    if not text or not text.strip():
        return text

    blocks = parse_markdown_blocks(text)
    rendered_blocks: List[str] = []

    for block in blocks:
        if block.get("protected"):
            rendered_blocks.append(block["raw"])
            continue

        btype = block["type"]
        if btype == "list_item":
            content = block["content"]
            if len(content.split()) < 3:
                rendered_blocks.append(block["raw"])
            else:
                rewritten = _humanize_prose_chunk(content, humanize_fn)
                rendered_blocks.append(f"{block['prefix']}{rewritten}")
        elif btype == "blockquote":
            bq_lines: List[Tuple[str, str]] = block["lines"]
            # If any blockquote line is itself a heading/table-like structural line or tiny, keep line-by-line safety
            has_inner_heading = any(_ATX_HEADING_RE.match(inner) for _, inner in bq_lines)
            if has_inner_heading:
                out_bq: List[str] = []
                for prefix, inner in bq_lines:
                    if _ATX_HEADING_RE.match(inner) or len(inner.split()) < 3:
                        out_bq.append(f"{prefix}{inner}")
                    else:
                        out_bq.append(f"{prefix}{_humanize_prose_chunk(inner, humanize_fn)}")
                rendered_blocks.append("\n".join(out_bq))
            else:
                first_prefix = bq_lines[0][0]
                joined_inner = " ".join(inner.strip() for _, inner in bq_lines if inner.strip())
                if len(joined_inner.split()) < 3:
                    rendered_blocks.append(block["raw"])
                else:
                    rewritten = _humanize_prose_chunk(joined_inner, humanize_fn)
                    rendered_blocks.append(f"{first_prefix}{rewritten}")
        else:
            # Prose paragraph
            raw = block["raw"]
            joined = " ".join(part.strip() for part in raw.split("\n") if part.strip())
            if len(joined.split()) < 3:
                rendered_blocks.append(raw)
            else:
                rendered_blocks.append(_humanize_prose_chunk(joined, humanize_fn))

    return "\n".join(rendered_blocks)
