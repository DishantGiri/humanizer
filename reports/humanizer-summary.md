# CloakWriter Humanizer Audit & 720-Case Evaluation Summary

- **Generated at**: `2026-12-20T07:43:02.678963+00:00`
- **Total matrix cases**: `720` (30 docs × 6 modes × 4 levels)
- **Local PASS / WARN_LIMIT / FAIL**: `672` / `48` / `0`
- **Live paid LLM API cases executed**: `0` (skipped to avoid unapproved API spend)
- **Estimated live 720-call token usage**: `1,781,561` input + `324,552` output (~`$1.3776` at `$0.5/1M input, $1.5/1M output`)
- **External detectors (GPTZero/QuillBot/ZeroGPT)**: `not_run_manual_csv_json_import_supported`

> Scores below reflect deterministic local editing rules and NLP metrics only — NOT live LLM quality or AI/human authorship probability.

## Confirmed Audit Findings

| ID | Severity | Location | Finding |
|---|---|---|---|
| AUD-001 | CRITICAL | `backend/config.py:56, backend/routes/rewrite.py:274, frontend/src/components/TextInput.tsx:22` | MAX_INPUT_LENGTH (10,000 chars) blocks Enterprise 5,000-word & 2,000-word inputs |
| AUD-002 | HIGH | `backend/rewriter.py:310-319` | Groq 8,000 TPM cap leaves insufficient completion budget for long Academic/V5 documents |
| AUD-003 | HIGH | `backend/routes/rewrite.py:324, backend/cache_limiter.py:38-42` | Cache keys exclude prompt content hash and active model name |
| AUD-004 | MEDIUM | `backend/config.py:55, frontend/src/app/dashboard/page.tsx:473` | MIN_INPUT_WORDS=40 blocks short-sentence / 10-word test inputs |
| AUD-005 | MEDIUM | `backend/services/humanizer.py:278,292` | Stage 7 per-paragraph repair omits format_override flag |
| AUD-006 | MEDIUM | `frontend/src/app/dashboard/page.tsx:621,632` | Accept/Reject sentence & paragraph toggle replaces first substring match |
| AUD-007 | MEDIUM | `backend/services/humanizer.py:301-306` | Silent original fallback when both model edit and local edit make zero changes |
| AUD-008 | LOW | `backend/app.py:163, backend/routes/rewrite.py:241,415` | Deprecated FastAPI on_event and datetime.utcnow() warnings |
| AUD-009 | LOW | `frontend/src/app/dashboard/page.tsx:1342` | Top .txt Download button exports raw Markdown syntax in WYSIWYG view |

## Summary by Mode (Local Validation)

| Mode | Cases | Pass | Warn | Fail | Avg Editorial (/100) | Avg Depth (%) | Avg Facts (%) | Avg ms |
|---|---|---|---|---|---|---|---|---|
| standard | 120 | 112 | 8 | 0 | 90.6 | 0.08 | 100.0 | 24.14 |
| fluency | 120 | 112 | 8 | 0 | 90.6 | 0.08 | 100.0 | 21.05 |
| natural | 120 | 112 | 8 | 0 | 90.67 | 0.24 | 100.0 | 28.91 |
| professional | 120 | 112 | 8 | 0 | 90.6 | 0.08 | 100.0 | 21.67 |
| academic | 120 | 112 | 8 | 0 | 90.6 | 0.08 | 100.0 | 21.05 |
| creative | 120 | 112 | 8 | 0 | 90.67 | 0.24 | 100.0 | 26.74 |

## Summary by Intensity Level (Local Validation)

| Level | Cases | Pass | Warn | Fail | Avg Editorial (/100) | Avg Depth (%) | Avg Facts (%) | Avg ms |
|---|---|---|---|---|---|---|---|---|
| light | 180 | 168 | 12 | 0 | 90.62 | 0.14 | 100.0 | 26.01 |
| moderate | 180 | 168 | 12 | 0 | 90.62 | 0.14 | 100.0 | 22.4 |
| heavy | 180 | 168 | 12 | 0 | 90.62 | 0.14 | 100.0 | 22.97 |
| ultra | 180 | 168 | 12 | 0 | 90.62 | 0.14 | 100.0 | 24.32 |

## Best Configurations (Local Evaluation Only)

- **Best Overall Mode Combo**: `natural+light`
- **Best Natural Writing Mode**: `natural (verified via prompt specialization; live LLM comparison skipped)`
- **Best Academic Mode**: `academic (dedicated ACADEMIC_SYSTEM_PROMPT; live LLM comparison skipped)`
- **Best Meaning Preservation**: `standard+light`
- **Best Paraphrasing Depth**: `natural+light`
- **Fastest Configuration**: `standard+moderate`
- **Most Cost Effective Configuration**: `standard+light`
