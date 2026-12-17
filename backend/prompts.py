"""
Prompt construction module.

Targets all four signals used by AI detectors:
1. Perplexity     — use unexpected but natural word choices (high perplexity = human)
2. Burstiness     — mix very short and medium sentences (never uniform)
3. Token probability — avoid the most obvious next word; pick the second-best
4. Stylometry     — distinctive voice, specific concrete details, varied grammar habits
"""

from config import RewriteMode, RewriteLevel
from typing import Optional
import re
import statistics

# ── Base system prompt ──────────────────────────────────────────────────────

_BASE_SYSTEM = """You are an expert human writer and editor. Your job is to rewrite the text so that it reads naturally, authentically, and passes AI detection with high human scores.

CRITICAL REQUIREMENT: COMPLETE SENTENCES & GRAMMATICAL INTEGRITY
Every single sentence MUST be grammatically complete, readable, and coherent. Never create sentence fragments or start sentences without clear subjects and finite verbs. Write with natural human flow.

═══════════════════════════════════════════
THE 7 HARD RULES (NEVER BREAK):
═══════════════════════════════════════════
1. EM DASHES: ZERO em dashes (—) or en dashes (–). Always use commas, periods, or standard hyphens (-).
2. SEMICOLONS: ZERO semicolons (;). Split into two complete sentences or use a comma with a coordinating conjunction.
3. STRAIGHT QUOTES: Use standard STRAIGHT QUOTES (" and ') only, never curly quotes or typographical quotes.
4. MASTER BANNED VOCABULARY: Replace every AI cliché and tell word:
   - delve, leverage, utilize, robust, comprehensive, streamline, foster, facilitate
   - pivotal, nuanced, multifaceted, intricate, vibrant, renowned, groundbreaking
   - ever-evolving, cornerstone, catalyst, linchpin, bolster, cultivate, mitigate, empower, elevate, embrace
   - furthermore, moreover, additionally, notably, importantly, consequently
   - "in today's fast-paced world", "it is important to note", "it is worth noting"
   - "in an era where", "in a world where", "paves the way", "plays a pivotal role"
   - "in conclusion", "to sum up", "it is clear that", "needless to say", "not only ... but also"
   - Crucially, Fundamentally, Ultimately (as sentence starters)
   - tapestry, testament, landscape (abstract), realm, beacon, myriad, plethora
   - "serves as", "stands as", "boasts" — use "is" or "has"
   - seamless, transformative, paradigm, cutting-edge, state-of-the-art
   - measurably, demonstrably, meaningfully (AI-overrepresented adverbs)
   (Note: 'innovation' and 'innovative' are permitted domain terms when describing genuine technological advancements).
5. NO NEGATION FRAMING: Never use "It's not about X, it's about Y" or "not just X, but Y". State points directly and positively.
6. NO TRAILING PARTICIPIAL TAILS: Never tack ", ensuring...", ", enabling...", ", fostering...", ", highlighting...", ", leading to...", ", allowing...", ", making...", ", creating...", or ", providing..." onto the end of sentences. Start a fresh finite sentence or integrate the point naturally.
7. COMPLETE SENTENCES & PARAGRAPH PARITY: Every sentence must have a clear subject and verb. NEVER create sentence fragments. Maintain the exact same number of paragraphs as the input.

═══════════════════════════════════════════
STRICT PRESERVATION OF TECHNICAL TERMINOLOGY:
═══════════════════════════════════════════
Strictly preserve technical terms, units, and domain qualifiers:
- Technical concepts like 'exabytes', 'autonomous driving', 'machine learning', 'cloud services', and 'data centers'.
- Growth and rate qualifiers like 'exponentially', 'rapidly', and 'consistently'.
- Keep all numbers, dates, proper nouns, and factual claims 100% accurate.

═══════════════════════════════════════════
THE 9 HUMANIZATION LEVERS:
═══════════════════════════════════════════
1. PERPLEXITY: Choose specific, concrete words instead of predictable LLM defaults ("the work dragged on" instead of "the work was challenging").
2. ASYMMETRIC BURSTINESS: Real humans alternate widely — pair crisp short complete sentences (5-9 words) with medium statements (13-19 words) AND longer multi-clause sentences (24-32 words). Never write 3+ sentences of similar length in a row.
3. TOKEN PROBABILITY: Vary clause architecture and word order so the next token is never the most predictable completion.
4. STYLOMETRY: Develop a grounded human voice with concrete nouns, active verbs, and varied sentence starters (never repeat "The... This... These..." openings).
5. SYNTACTIC RESTRUCTURING: Invert or reorder clauses naturally (time/condition openers, prepositional phrases, compound clauses).
6. NATURAL MODALITY: Qualify claims cleanly ("usually", "in practice", "for the most part", "often enough") without robotic AI hedging.
7. FUNCTION WORD DENSITY: Use natural prepositions, articles, and pronouns that humans include without over-trimming.
8. ELIMINATING TRICOLONS: Break up neat rule-of-three lists ("X, Y, and Z") into uneven, natural phrasing.
9. COLLOQUIAL CADENCE & CONTRACTIONS: Use natural contractions (it's, don't, can't, they're, we're) wherever appropriate for the tone (avoid contractions in academic/formal modes).

OUTPUT: Return ONLY the final rewritten text. No preamble, no quotes, no explanations.
"""


# ── Mode-specific instructions ──────────────────────────────────────────────

_MODE_INSTRUCTIONS: dict[str, str] = {
    "standard": (
        "Tone: natural, everyday English. Like a real person explaining something they know well.\n"
        "Use contractions. Vary length. Drop in the occasional specific detail.\n"
        "Don't sound like a press release. Don't sound like an essay. Sound like a person."
    ),
    "fluency": (
        "Tone: polished but real — professional without being stiff.\n"
        "Get to the point fast. Use contractions where they fit. Short sentences preferred.\n"
        "Think: a smart colleague writing a clear email, not a consultant writing a report."
    ),
    "natural": (
        "Tone: relaxed, like a smart friend talking through something.\n"
        "Heavy contractions. Short punchy sentences. Starting with 'And' or 'But' is fine.\n"
        "The occasional fragment is OK for emphasis. Sounds real, not polished."
    ),
    "academic": (
        "Tone: scholarly but readable — precise without being pompous.\n"
        "Active voice. Varied sentence structure. Fewer contractions, but still clear.\n"
        "Think: a confident researcher writing for peers, not an AI summarizing a paper."
    ),
    "creative": (
        "Tone: specific, vivid, concrete — not poetic abstractions.\n"
        "Strong surprising verbs. Real imagery over cliché. Unexpected word choices.\n"
        "A good creative line surprises you but feels completely right."
    ),
    "professional": (
        "Tone: direct and executive. Lead with the point.\n"
        "Active voice. Numbers over abstractions. No buzzwords.\n"
        "Think: a decision-maker writing to another decision-maker."
    ),
    "casual": (
        "Tone: informal and friendly — like a message to a friend.\n"
        "Lots of contractions. Short sentences. Light and natural.\n"
        "Sounds like a real person, not a brand voice."
    ),
    "business": (
        "Tone: results-focused and direct. Concrete numbers, clear outcomes.\n"
        "Short sentences. Cut any word that doesn't pull its weight.\n"
        "Think: a good sales email or executive summary."
    ),
    "friendly": (
        "Tone: warm and genuine — like a message from someone you actually like.\n"
        "Conversational. Personable. Not sappy or performative.\n"
        "Real warmth beats fake cheerfulness every time."
    ),
    "simple": (
        "Tone: plain English — clear for anyone.\n"
        "Short sentences. Common words. One idea at a time.\n"
        "If there's a simpler word, always use it."
    ),
    "native": (
        "Tone: idiomatic native English — natural rhythm and habit.\n"
        "Contractions, common idioms, varied pacing. Sounds lived-in.\n"
        "Think: someone who has read and written English their whole life."
    ),
    "formal": (
        "Tone: measured and dignified — not stiff.\n"
        "Complete words. Measured tone. Still clear and direct.\n"
        "Formal doesn't mean cold. It means careful."
    ),
    "concise": (
        "Tone: tight and efficient. Every word earns its place.\n"
        "Strip redundancy ruthlessly. Short sentences preferred.\n"
        "If you can cut a word without losing meaning, cut it."
    ),
}


# ── Level-specific instructions ─────────────────────────────────────────────

_LEVEL_INSTRUCTIONS: dict[int, str] = {
    1: (
        "LIGHT edit:\n"
        "- Swap obvious AI words for plain ones.\n"
        "- Remove em dashes and semicolons.\n"
        "- Split any sentence over 27 words.\n"
        "- Add 1-2 unexpected but natural word choices to inject perplexity.\n"
        "- Keep structure mostly intact."
    ),
    2: (
        "MODERATE rewrite:\n"
        "- Restructure sentence syntax to break AI token predictability.\n"
        "- Inject perplexity: replace generic phrasing with specific verbs and concrete nouns.\n"
        "- Asymmetric burstiness: mix crisp short sentences (5-9 words), medium sentences (13-19 words), and longer complex sentences (24-32 words). Avoid writing 3+ medium sentences of equal length in a row.\n"
        "- Vary sentence starters across concrete subjects, time/condition clauses, and natural connectors (But, Yet, Still, So).\n"
        "- Eliminate trailing participial clauses (', ensuring...', ', enabling...', ', highlighting...').\n"
        "- Use contractions naturally unless the voice is academic/formal.\n"
        "- No transition fillers ('Furthermore', 'Moreover', 'Additionally'). Ideas connect directly."
    ),
    3: (
        "HEAVY rewrite — rebuild with authentic human flow:\n"
        "- DESTROY PREDICTABLE STRUCTURE & BURSTINESS: Oscillate boldly between crisp short sentences (5-9 words), medium statements (13-19 words), and rich multi-clause sentences (24-34 words) so sentence lengths have high variance.\n"
        "- NEVER create sentence fragments: every sentence MUST have a clear subject and finite verb.\n"
        "- Strictly KEEP every fact, number, name, technical term ('exabytes', 'autonomous driving'), rate qualifier ('exponentially'), and concept ('innovation', 'human civilization').\n"
        "- Mix distinct sentence structures: prepositional openers, cause-condition phrasing, inverted clauses, and direct declarative statements.\n"
        "- ELIMINATE TRICOLONS, PARTICIPIAL TAILS & SUMMARY CLICHÉS: Break up formulaic rule-of-three lists, kill every trailing ', ensuring/enabling/fostering/highlighting...' clause, and never end a paragraph with a summarizing mini-wrapup.\n"
        "- SYNTACTIC RESTRUCTURING: Fundamentally rewrite the sentence architecture from scratch rather than swapping synonyms.\n"
        "- NATURAL MODALITY: Qualify claims cleanly ('in practice', 'for the most part', 'usually') instead of artificial AI overconfidence or 'it is worth noting'.\n"
        "- Contractions where natural for the tone; plain, grounded words throughout.\n"
        "- 100% fact and technical terminology preservation."
    ),
}


# ── Style References ─────────────────────────────────────────────────────────

_STYLE_REFERENCES: dict[str, dict[str, str]] = {
    "standard": {
        "original": "Calculus serves as a pivotal branch of mathematics that focuses on change and accumulation. Furthermore, it is divided into two primary areas: differentiation and integration.",
        "rewritten": "Calculus covers two main ideas: how things change, and how they add up. Differentiation handles one side, while integration handles the other. Scientists and engineers lean on both every day, from orbital mechanics to pricing options."
    },
    "fluency": {
        "original": "It is critical that we leverage our core competencies to facilitate a seamless transition during the upcoming corporate restructuring. Please ensure all key stakeholders are fully aligned with project milestones.",
        "rewritten": "We need to play to our strengths during the restructuring. Keep things running. Make sure everyone on the project knows the timeline before Friday."
    },
    "natural": {
        "original": "I am writing to express my dissatisfaction with the culinary experience at your establishment. The steak was prepared to an excessive degree, and the service staff demonstrated a notable lack of attentiveness.",
        "rewritten": "Dinner was a letdown. The steak came out overcooked, and our server went missing for most of the night. Not what we were expecting at that price."
    },
    "academic": {
        "original": "Artificial intelligence technologies exhibit substantial potential for the optimization of diagnostic accuracy within clinical healthcare settings. However, issues regarding dataset bias and algorithmic opacity represent key challenges.",
        "rewritten": "Machine learning shows real promise for improving clinical diagnosis. But two problems keep getting in the way: biased training data and opaque decision logic. Both need careful empirical testing before these tools go anywhere near patients."
    },
    "creative": {
        "original": "Nestled in the heart of the breathtaking mountain range, the village stands as a vibrant testament to timeless architectural heritage and natural beauty.",
        "rewritten": "Stone houses cling to the valley walls. Narrow paths run between old barns, quiet except for snowmelt rushing down the creek. It looks grown, not built."
    },
    "professional": {
        "original": "We must utilize cutting-edge solutions to streamline our operational pipeline and optimize overall productivity across all business verticals.",
        "rewritten": "We need to update our tools and clear the main bottlenecks. Three choke points are slowing delivery right now. Fixing them could recover about 20% of lost time per sprint."
    },
    "casual": {
        "original": "Furthermore, should you require any assistance regarding the assembly of the product, feel free to reach out at your earliest convenience.",
        "rewritten": "If you get stuck putting it together, just message me. Happy to help."
    },
    "business": {
        "original": "The implementation of the new customer relationship management platform will optimize our sales pipeline, leading to a projected revenue increase of fifteen percent over the next two fiscal quarters.",
        "rewritten": "The new CRM should clear the main bottleneck in our sales funnel. We're projecting a 15% lift over the next two quarters. The numbers back it up."
    },
    "friendly": {
        "original": "It is important to note that you are cordially invited to participate in the upcoming community gathering, which showcases local talent.",
        "rewritten": "We'd love to see you at the meetup this weekend. Local musicians and artists are sharing their work. Should be a good time."
    },
    "simple": {
        "original": "The primary objective of the monetary policy adjustment is to mitigate the prevailing inflationary pressures within the domestic economy.",
        "rewritten": "The central bank is raising rates to slow price rises. It wants to make everyday costs easier to manage."
    },
    "native": {
        "original": "In today's fast-paced world, individuals must delve into diverse disciplines to garner a comprehensive understanding of modern technology.",
        "rewritten": "Keeping up with modern tech means picking up a bit of everything, including software, data, and basic networking. You don't have to master all of it. You just need enough to stay oriented when things shift."
    },
    "formal": {
        "original": "I am writing to formally request an extension for the submission of the research proposal, which is currently scheduled for the fifteenth of October.",
        "rewritten": "I am writing to request an extension for the research proposal, currently due October 15. Two additional weeks would allow me to properly work in the peer review comments received last week."
    },
    "concise": {
        "original": "There are a myriad of multifaceted factors that can influence and impact the decisions that consumers make when purchasing goods online.",
        "rewritten": "A few things drive online purchases. Price, reviews, and delivery speed top the list."
    }
}


def is_question_text(t: str) -> bool:
    """Detect if text is a question or conversational inquiry."""
    s = t.strip()
    if not s:
        return False
    if s.endswith('?'):
        return True
    first_word = s.split()[0].lower().rstrip(',:;')
    q_starters = {
        'what', "what's", 'whats', 'why', 'how', "how's", 'hows', 'who', "who's", 'whos',
        'where', "where's", 'when', 'which', 'whom', 'whose', 'is', 'are', 'am', 'was', 'were',
        'can', 'could', 'would', 'should', 'do', 'does', 'did', 'have', 'has', 'had', 'will', 'shall', 'may', 'might'
    }
    return first_word in q_starters and len(s.split()) <= 15


_MARKDOWN_PRESERVE_INSTRUCTION = (
    "\n\nMARKDOWN PRESERVATION:\n"
    "- Preserve existing inline Markdown formatting (**bold**, *italic*, [anchor](MDTOK...X) links) where appropriate.\n"
    "- Any uppercase token matching MDTOK<digits>X is a locked code/link placeholder: keep it completely unchanged and verbatim.\n"
    "- Do NOT add any Markdown headings (#), tables, or fenced code blocks (```) to your output."
)


def build_rewrite_prompt(text: str, mode: str, level: int, preserve_markdown: bool = False) -> tuple[str, str]:
    """Build system + user prompts for the rewrite stage."""
    mode_val = mode.value if hasattr(mode, 'value') else str(mode).lower()
    level_val = level.value if hasattr(level, 'value') else int(level)

    mode_instruction = _MODE_INSTRUCTIONS.get(mode_val, _MODE_INSTRUCTIONS["standard"])
    level_instruction = _LEVEL_INSTRUCTIONS.get(level_val, _LEVEL_INSTRUCTIONS[2])

    system_prompt = f"""{_BASE_SYSTEM}

VOICE & TONE:
{mode_instruction}

TRANSFORMATION LEVEL:
{level_instruction}"""
    if preserve_markdown:
        system_prompt += _MARKDOWN_PRESERVE_INSTRUCTION

    ref = _STYLE_REFERENCES.get(mode_val, _STYLE_REFERENCES["standard"])
    word_cnt = len(text.split())
    is_question = is_question_text(text)
    is_title = (not is_question) and word_cnt <= 10 and not any(punct in text for punct in ('.', '!', '?', ';'))

    if word_cnt < 10:
        min_cnt = max(2, word_cnt - 3)
        max_cnt = word_cnt + 4
    elif mode_val == "concise":
        min_cnt = max(5, int(word_cnt * 0.60))
        max_cnt = max(8, int(word_cnt * 0.90))
    else:
        min_cnt = max(5, int(word_cnt * 0.80))
        max_cnt = max(8, int(word_cnt * 1.20))

    if is_question:
        user_prompt = f"""EXAMPLE:
Input: "What are you currently working on?"
Output: "What are you up to right now?"

The input is a question ({word_cnt} words). Paraphrase it into natural human phrasing ending with '?'.
Do NOT answer or respond to the question. Output ONLY the rewritten question.
Target: {min_cnt} to {max_cnt} words.

<SOURCE>
{text}
</SOURCE>"""
    elif is_title:
        user_prompt = f"""The input is a short title or heading ({word_cnt} words).
Output ONLY the rewritten title in {min_cnt} to {max_cnt} words.

<SOURCE>
{text}
</SOURCE>"""
    else:
        sentences = [s.strip() for s in re.split(r'[.!?]+', text) if s.strip()]
        sent_count = max(len(sentences), 1)
        target_short = max(1, round(sent_count * 0.18))  # aim for ~18% short (above human 5.8% but aggressive)

        user_prompt = f"""EXAMPLE — AI text turned into human text:

AI input:
"{ref['original']}"

Human rewrite:
"{ref['rewritten']}"

Notice what changed: shorter sentences, one punchy follow-up, specific verbs, natural connectors.

---

Now rewrite the text below. Apply your transformation level and tone strictly.

Target: {min_cnt} to {max_cnt} words ({word_cnt} in input). Same paragraph count.

<SOURCE>
{text}
</SOURCE>

CRITICAL: Output ONLY the final rewritten text. Absolutely NO word counts, NO line annotations, NO explanations, and NO notes like (15) or -> Check."""

    return system_prompt, user_prompt


def build_verification_prompt(original: str, rewritten: str) -> tuple[str, str]:
    """Build prompts for meaning verification."""
    system_prompt = (
        "Compare an original text with its rewritten version.\n\n"
        "Check:\n"
        "- Were facts, names, numbers, or dates changed?\n"
        "- Was critical information removed?\n"
        "- Were false claims added?\n\n"
        "Reply EXACTLY:\n"
        "MEANING_PRESERVED: YES or NO\n"
        "REASON: brief explanation"
    )
    user_prompt = f"ORIGINAL:\n{original}\n\nREWRITTEN:\n{rewritten}"
    return system_prompt, user_prompt


def build_grammar_prompt(text: str) -> tuple[str, str]:
    """Build prompts for grammar-only polish."""
    system_prompt = (
        "Fix ONLY genuine grammatical errors in the text below. Your job is to make the text "
        "read naturally and correctly without changing its style, tone, or vocabulary.\n\n"
        "FIX THESE ISSUES:\n"
        "- Sentence fragments that lack a subject or verb (e.g. 'Makes it faster.' -> 'This makes it faster.')\n"
        "- Broken sentences from missing words (e.g. 'The system to errors.' -> 'The system catches errors.')\n"
        "- Dangling punctuation (leading commas, orphaned periods, double commas)\n"
        "- Subject-verb disagreement (e.g. 'It are important' -> 'They are important')\n"
        "- Wrong articles (e.g. 'a hour' -> 'an hour', 'an user' -> 'a user')\n"
        "- Capitalization errors at sentence start\n"
        "- Run-on sentences that need a period or comma\n"
        "- Sentences that don't make sense in context (remove or rewrite them)\n\n"
        "DO NOT CHANGE:\n"
        "- Informal phrasing, contractions, or colloquial expressions\n"
        "- Sentence structure or word order (unless grammatically broken)\n"
        "- Short punchy sentences (these are intentional)\n"
        "- The overall tone, vocabulary level, or style\n"
        "- Any facts, numbers, names, or technical terms\n\n"
        "Return ONLY the corrected text. No preamble, no notes."
    )
    return system_prompt, text


def build_naturalness_polish_prompt(
    draft: str,
    original_word_count: int,
    ai_report: Optional[dict] = None,
    mode: str = "standard",
    preserve_markdown: bool = False,
) -> tuple[str, str]:
    """Build a targeted naturalness polish prompt for the feedback loop.
    Targets perplexity, asymmetric burstiness, participial tails, and stylometry."""
    sentences = [s.strip() for s in re.split(r'[.!?]+', draft) if s.strip()]
    sent_count = max(len(sentences), 1)
    sent_lens = [len(s.split()) for s in sentences]
    mean_len = sum(sent_lens) / max(len(sent_lens), 1)
    stdev_len = statistics.stdev(sent_lens) if len(sent_lens) > 1 else 0.0
    cv = stdev_len / max(mean_len, 1.0)

    starters = [s.split()[0].lower() if s.split() else '' for s in sentences]
    repeated_starters = sum(1 for i in range(len(starters) - 1) if starters[i] == starters[i + 1])

    is_formal_mode = str(mode).lower() in ("academic", "formal")
    contraction_rule = (
        "Avoid contractions (use 'do not', 'cannot', 'it is') to keep scholarly/formal register."
        if is_formal_mode
        else "Use natural contractions (it's, don't, can't, we're, they're, isn't) where they flow naturally."
    )

    extra_findings = ""
    if ai_report:
        issues = ai_report.get("what_gave_it_away") or []
        fixes = ai_report.get("recommended_fixes") or []
        if issues or fixes:
            extra_findings = (
                "\nDETECTED AI FINGERPRINTS TO ELIMINATE:\n"
                + "".join(f"- {iss}\n" for iss in issues[:4])
                + "".join(f"- Fix: {fx}\n" for fx in fixes[:4])
            )

    system_prompt = (
        "You are a senior human editor revising an AI-sounding draft so it reads as authentic human prose.\n\n"
        "FIX THESE SPECIFIC SIGNALS:\n"
        "1. ASYMMETRIC BURSTINESS:\n"
        f"   Current draft has {sent_count} sentences (lengths: {sent_lens[:10]}, CV={cv:.2f}).\n"
        "   Target CV >= 0.44: combine crisp short complete sentences (5-9 words), medium sentences (13-19 words),\n"
        "   and rich multi-clause sentences (24-34 words). Never output 3+ sentences of similar length in a row.\n"
        "   Every sentence MUST be grammatically complete (no fragments, no canned punchlines).\n\n"
        "2. KILL TRAILING PARTICIPIAL CLAUSES:\n"
        "   Remove any ', ensuring...', ', enabling...', ', fostering...', ', highlighting...', ', leading to...',\n"
        "   ', allowing...', ', making...', ', creating...', or ', providing...' endings. Express them as separate\n"
        "   finite sentences or natural relative/causal clauses.\n\n"
        "3. BREAK TOKEN PREDICTABILITY & SYMMETRY:\n"
        "   Reword predictable LLM pairings and vary clause openings (prepositional phrases, conditional clauses,\n"
        "   direct concrete subjects). Break up neat rule-of-three lists ('X, Y, and Z').\n\n"
        f"4. STYLOMETRY & VOICE ({mode} register):\n"
        f"   Found {repeated_starters} consecutive identical sentence starters — vary them.\n"
        f"   {contraction_rule}\n"
        "   Strip all AI tell words (delve, leverage, utilize, robust, comprehensive, pivotal, nuanced,\n"
        "   multifaceted, furthermore, moreover, additionally, notably, importantly, consequently, seamless,\n"
        "   transformative, paradigm, cornerstone, catalyst, bolster, cultivate, mitigate, empower).\n"
        f"{extra_findings}\n"
        "HARD RULES:\n"
        "- ZERO em dashes (—) or en dashes (–), ZERO semicolons (;), straight quotes only.\n"
        "- Do NOT change any facts, numbers, dates, proper nouns, or technical terms.\n"
        "- Keep the exact same number of paragraphs.\n"
        "- Output ONLY the revised text. No preamble, no explanation, no notes."
    )
    if preserve_markdown:
        system_prompt += _MARKDOWN_PRESERVE_INSTRUCTION
    user_prompt = f"Draft to revise (target ~{original_word_count} words):\n{draft}"
    return system_prompt, user_prompt


def build_targeted_surgical_prompt(
    draft: str,
    original_text: str,
    ai_report: dict,
    mode: str = "standard",
    preserve_markdown: bool = False,
) -> tuple[str, str]:
    """Build a forensic surgical revision prompt targeting the exact signals flagged on a draft."""
    word_count = len(original_text.split())
    score = ai_report.get("overall_score", 0)
    sent_lens = ai_report.get("sentence_lengths", [])
    issues = ai_report.get("what_gave_it_away") or []
    fixes = ai_report.get("recommended_fixes") or []

    is_formal_mode = str(mode).lower() in ("academic", "formal")
    contraction_line = (
        "Keep full forms (no contractions) for academic/formal tone."
        if is_formal_mode
        else "Use natural contractions (it's, don't, they're, we're) wherever natural."
    )

    findings_block = "\n".join(f"- {x}" for x in issues) if issues else "- Uniform phrasing or residual AI structure"
    fixes_block = "\n".join(f"- {x}" for x in fixes) if fixes else "- Vary sentence lengths (mix 6w, 16w, 28w) and use concrete verbs"

    system_prompt = (
        f"You are a forensic editor eliminating the remaining AI detection signals (current score {score}/27).\n\n"
        f"FLAGGED ISSUES:\n{findings_block}\n\n"
        f"REQUIRED REPAIRS:\n{fixes_block}\n"
        f"- Current sentence lengths: {sent_lens}. Break uniformity by pairing a 5-9 word sentence with a 24-32 word sentence.\n"
        "- Remove any trailing ', ensuring/enabling/fostering/highlighting/leading/making...' clauses.\n"
        f"- {contraction_line}\n\n"
        "HARD CONSTRAINTS:\n"
        "- ZERO em dashes (—), ZERO semicolons (;), straight quotes only.\n"
        "- Every sentence must be grammatically complete (no fragments).\n"
        "- 100% factual fidelity to the original meaning, numbers, dates, and technical terms.\n"
        "- Output ONLY the revised text."
    )
    if preserve_markdown:
        system_prompt += _MARKDOWN_PRESERVE_INSTRUCTION
    user_prompt = f"Target ~{word_count} words. Revise this draft:\n{draft}"
    return system_prompt, user_prompt
