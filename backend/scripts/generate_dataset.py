"""Generate tests/humanizer/test_dataset.json with 30 original categorized test documents
across lengths 10, 50, 100, 250, 500, 1000, and 2000 words, plus genuine human-written
samples from Human-Written.csv kept in a separate provenance section.
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_PATH = ROOT / "tests" / "humanizer" / "test_dataset.json"


def _expand_to_target(seed_paragraphs: list[str], target_words: int) -> str:
    """Expand multi-paragraph prose cleanly to approximate target_words without gibberish."""
    out = list(seed_paragraphs)
    idx = 0
    while len(" ".join(out).split()) < target_words:
        out.append(seed_paragraphs[idx % len(seed_paragraphs)])
        idx += 1
    words = " ".join(out).split()
    if len(words) > target_words + 40:
        # Trim cleanly at the last sentence boundary inside target window
        trimmed = " ".join(words[: target_words + 15])
        last_period = max(trimmed.rfind("."), trimmed.rfind("!"), trimmed.rfind("?"))
        if last_period > len(trimmed) // 2:
            return trimmed[: last_period + 1]
    return "\n\n".join(out)


def build_documents() -> list[dict]:
    docs = [
        {
            "id": "doc_01_general_paragraph",
            "category": "General paragraphs",
            "target_words": 50,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Community libraries often act as quiet anchors in busy neighborhoods. "
                "Visitors borrow books, attend evening workshops, and use reliable internet access without paying a fee. "
                "In recent surveys, librarians noted that teens and older adults frequently share the same reading rooms "
                "during winter afternoons to study, read newspapers, and stay warm."
            ),
            "expected_facts": {"negatives": ["without"]},
        },
        {
            "id": "doc_02_school_essay",
            "category": "School essays",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Bicycle lanes make daily travel safer for students commuting to school. "
                "When painted paths are separated from heavy car traffic by concrete curbs, younger riders feel more "
                "confident turning at busy intersections.\n\n"
                "Cities that added protected routes near elementary schools saw fewer missed morning bells and less "
                "congestion outside drop-off gates. Parents also spent less time idling in parking lines each Tuesday and Thursday. "
                "Over a full school year, small street improvements encourage healthier habits and give families a reliable "
                "alternative whenever fuel prices climb unexpectedly."
            ),
            "expected_facts": {"dates": ["Tuesday", "Thursday"]},
        },
        {
            "id": "doc_03_university_assignment",
            "category": "University assignments",
            "target_words": 250,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": _expand_to_target([
                "Urban heat islands occur when dense asphalt roads and concrete roofs absorb solar radiation during daylight hours and release it slowly after sunset. Consequently, downtown districts can measure 3 to 5°C warmer than shaded residential suburbs.",
                "In comparative fieldwork conducted between June 2022 and August 2023, researchers examined 18 city blocks in Phoenix and Madrid. Blocks with street-tree canopy exceeding 35% lowered afternoon pavement temperatures significantly compared with unshaded arterial roads.",
                "However, planting trees alone does not resolve nighttime heat retention if building ventilation remains restricted. Planners must evaluate albedo coatings, permeable pavements, and corridor airflow together when designing climate-resilient neighborhoods.",
                "These findings suggest that municipal adaptation strategies work best when physical infrastructure upgrades are paired with targeted shade access near transit stops and public clinics."
            ], 250),
            "expected_facts": {"numbers": ["3", "5°C", "18", "35%"], "dates": ["June", "2022", "August", "2023"], "entities": ["Phoenix", "Madrid"], "negatives": ["not"]},
        },
        {
            "id": "doc_04_research_paper",
            "category": "Research papers",
            "target_words": 500,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": _expand_to_target([
                "Abstract: This longitudinal study evaluates whether automated schema validation reduces integration defects across distributed microservices. We analyzed 420 production deployments between January 2023 and December 2024 using fixed-effects regression models (Smith et al., 2024).",
                "Methodology: Engineering teams were divided into a control cohort of 14 services and a treatment cohort of 16 services enforcing strict contract testing prior to merge. Rollback counts, mean time to recovery, and payload deserialization errors were logged continuously via OpenTelemetry collectors.",
                "Results: Teams adopting automated contract checks experienced a 38% reduction in breaking API incidents (p < 0.01). Median recovery time improved from 44 minutes to 19 minutes, although initial pipeline execution latency increased by 11% due to schema compilation overhead.",
                "Limitations: Because all observed services operated inside one cloud provider region, these findings may not generalize to hybrid edge networks with intermittent connectivity. Future experiments should isolate asynchronous event brokers from synchronous HTTP gateways."
            ], 500),
            "expected_facts": {"numbers": ["420", "14", "16", "38%", "44", "19", "11%"], "citations": ["(Smith et al., 2024)"], "entities": ["OpenTelemetry"], "negatives": ["not"]},
        },
        {
            "id": "doc_05_technology_article",
            "category": "Technology articles",
            "target_words": 250,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": _expand_to_target([
                "Edge caching has transformed how modern web applications handle sudden traffic spikes. Instead of routing every static asset or read-only API response back to a central database in Virginia, providers serve copies from points of presence closer to the reader.",
                "Lower network distance trims round-trip latency from roughly 180 ms to under 25 ms for international users. Teams must still manage cache invalidation carefully, because stale product prices or outdated permission flags can break checkout flows.",
                "Hybrid patterns now pair short TTL windows with explicit webhook purges whenever editors publish new content. Monitoring hit ratios alongside origin CPU usage ensures infrastructure savings translate directly into predictable response times."
            ], 250),
            "expected_facts": {"numbers": ["180 ms", "25 ms"], "entities": ["Virginia"]},
        },
        {
            "id": "doc_06_business_report",
            "category": "Business reports",
            "target_words": 250,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": _expand_to_target([
                "Quarterly Revenue Summary: Total operating revenue rose by 14.2% year over year to $8.4 million in Q3 2025. Subscription renewals contributed $6.1 million, while enterprise onboarding services added $2.3 million across 19 new contracts.",
                "Operating expenses increased by 6.5% primarily because cloud storage expenditures climbed following regional redundancy upgrades in Frankfurt and Tokyo. Gross margin held steady at 71.4%, beating the initial forecast of 69.0%.",
                "Management recommends allocating $450,000 toward customer retention tooling in Q4. Without faster onboarding documentation, mid-market churn could climb back toward 4.2% before year-end."
            ], 250),
            "expected_facts": {"numbers": ["14.2%", "$8.4 million", "$6.1 million", "$2.3 million", "19", "6.5%", "71.4%", "69.0%", "$450,000", "4.2%"], "entities": ["Frankfurt", "Tokyo"], "negatives": ["Without"]},
        },
        {
            "id": "doc_07_marketing_content",
            "category": "Marketing content",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "FieldNotes keeps project updates organized in one shared workspace. "
                "Instead of hunting through scattered email threads, your team can pin weekly milestones, link design mockups, "
                "and check outstanding blockers before Monday stand-up.\n\n"
                "Each board exports clean PDF summaries in seconds, so clients always see current delivery dates without "
                "waiting on manual slide decks. Starter plans cover up to 10 active projects at $12 per seat each month, "
                "and teams can upgrade or cancel whenever schedules shift."
            ),
            "expected_facts": {"numbers": ["10", "$12"], "entities": ["FieldNotes"]},
        },
        {
            "id": "doc_08_product_description",
            "category": "Product descriptions",
            "target_words": 50,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "The Northwind 32-oz insulated flask uses double-wall stainless steel to keep water cold for 24 hours "
                "and coffee hot for 12 hours. A leak-resistant spout lid fits standard backpack pockets, "
                "and the matte powder coat resists scratches during daily commutes or weekend trail hikes."
            ),
            "expected_facts": {"numbers": ["32", "24 hours", "12 hours"], "entities": ["Northwind"]},
        },
        {
            "id": "doc_09_professional_email",
            "category": "Professional emails",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Dear Priya,\n\n"
                "Thank you for sending the revised vendor contract on Wednesday. Our legal team reviewed sections 4 and 7 "
                "and requested one clarification regarding the 30-day termination notice window. "
                "Could you confirm whether unused prepaid credits are refundable if we end the pilot early?\n\n"
                "Once that clause is updated, I will circulate the document for final sign-off before Friday at 5:00 PM. "
                "Please let me know if a 15-minute call tomorrow helps resolve the wording quickly.\n\n"
                "Best regards,\nDaniel"
            ),
            "expected_facts": {"numbers": ["4", "7", "30", "5:00", "15"], "dates": ["Wednesday", "Friday"], "entities": ["Priya", "Daniel"]},
        },
        {
            "id": "doc_10_personal_email",
            "category": "Personal emails",
            "target_words": 50,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Hi Sam,\n\n"
                "I finally unpacked the kitchen boxes yesterday and found your blue camping stove underneath the books. "
                "I can drop it off on Sunday afternoon if you are home after 2 PM. "
                "Let me know whether Saturday evening works better instead.\n\n"
                "Talk soon,\nMaya"
            ),
            "expected_facts": {"dates": ["Sunday", "Saturday"], "entities": ["Sam", "Maya"]},
        },
        {
            "id": "doc_11_blog_article",
            "category": "Blog articles",
            "target_words": 500,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": _expand_to_target([
                "Starting a small balcony garden requires less floor space than most beginners assume. Two deep cedar planters, decent potting mix, and six hours of morning sunlight are enough to grow basil, cherry tomatoes, and crisp salad greens from April through September.",
                "Overwatering kills container herbs far more often than dry soil does. Before reaching for the watering can, press a finger two inches beneath the surface to check for lingering moisture. Terracotta pots also breathe naturally, making them forgiving for rosemary and thyme.",
                "Once plants mature, harvesting leaves lightly each week actually encourages fuller branching rather than slowing growth. Keep a brief notebook tracking which varieties thrive near your railing so next spring feels effortless."
            ], 500),
            "expected_facts": {"dates": ["April", "September"]},
        },
        {
            "id": "doc_12_social_media_post",
            "category": "Social media posts",
            "target_words": 50,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "We cut our nightly database backup window from 52 minutes down to 9 minutes by switching to incremental snapshots "
                "and compressing older WAL segments before upload. Simple indexing checks solved half the bottleneck before we even "
                "touched storage hardware. Always inspect slow logs before buying bigger servers."
            ),
            "expected_facts": {"numbers": ["52 minutes", "9 minutes"]},
        },
        {
            "id": "doc_13_historical_content",
            "category": "Historical content",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Completed in 1869, the transcontinental railroad dramatically shortened overland travel across the United States. "
                "Before the golden spike was driven at Promontory Summit in Utah on May 10, 1869, wagon crossings between Missouri "
                "and California frequently required four to six months of harsh weather and unpredictable terrain.\n\n"
                "Once rail lines linked Omaha with Sacramento, freight shipments moved in days rather than seasons. "
                "Postal routes stabilized, regional towns sprang up around water towers, and agricultural markets expanded nationwide "
                "within a single decade."
            ),
            "expected_facts": {"numbers": ["1869", "10"], "dates": ["May"], "entities": ["United States", "Promontory Summit", "Utah", "Missouri", "California", "Omaha", "Sacramento"]},
        },
        {
            "id": "doc_14_scientific_explanation",
            "category": "Scientific explanations",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Photosynthesis converts light energy into chemical energy inside plant chloroplasts. "
                "During light-dependent reactions, chlorophyll absorbs photons that split water molecules into oxygen gas, "
                "protons, and electrons. Those electrons drive the synthesis of ATP and NADPH.\n\n"
                "In the Calvin cycle, enzymes use ATP and NADPH to fix atmospheric carbon dioxide into three-carbon sugars "
                "without requiring direct sunlight. Temperature extremes and limited soil water can restrict enzyme activity, "
                "slowing carbohydrate production even under bright afternoon skies."
            ),
            "expected_facts": {"entities": ["ATP", "NADPH", "Calvin"], "negatives": ["without"]},
        },
        {
            "id": "doc_15_educational_content",
            "category": "Educational content",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Spaced repetition helps learners retain unfamiliar vocabulary far longer than cramming the night before an exam. "
                "Each time you successfully recall a definition after a growing delay—first one day, then three days, then a full week—"
                "your brain strengthens the retrieval pathway.\n\n"
                "If you miss a flashcard, shorten the interval back to tomorrow rather than abandoning the deck. "
                "Pairing brief 15-minute daily sessions with plain example sentences works reliably across languages, "
                "anatomy terms, and historical timelines."
            ),
            "expected_facts": {"numbers": ["15"]},
        },
        {
            "id": "doc_16_financial_explanation",
            "category": "Financial explanations",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Compound interest grows a savings balance faster over long horizons because earnings begin generating their own returns. "
                "For instance, $1,000 deposited at a 5% annual yield compounded yearly reaches $1,050 after 12 months and roughly "
                "$1,628.89 after 10 years, assuming no withdrawals.\n\n"
                "Inflation works in the opposite direction by gradually reducing purchasing power. "
                "When annual inflation averages 3%, nominal gains must exceed that threshold before real wealth increases. "
                "Investors compare after-tax yields carefully before locking cash into multi-year certificates."
            ),
            "expected_facts": {"numbers": ["$1,000", "5%", "$1,050", "12 months", "$1,628.89", "10 years", "3%"], "negatives": ["no"]},
        },
        {
            "id": "doc_17_healthcare_information",
            "category": "Healthcare information",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Adults prescribed oral amoxicillin 500 mg should complete the entire course directed by their clinician, "
                "even if fever and throat discomfort fade after 48 hours. Stopping antibiotics early may allow resilient bacteria "
                "to survive and trigger a recurring infection.\n\n"
                "Mild stomach upset can occur and often improves when doses are taken with food. "
                "However, patients experiencing hives, facial swelling, or difficulty breathing must seek emergency medical evaluation immediately. "
                "This information is educational and does not replace individualized clinical guidance."
            ),
            "expected_facts": {"numbers": ["500 mg", "48 hours"], "negatives": ["not"]},
        },
        {
            "id": "doc_18_technical_documentation",
            "category": "Technical documentation",
            "target_words": 100,
            "is_markdown": True,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "## Worker Configuration\n\n"
                "Set `MAX_CONCURRENCY` to match available CPU cores before starting the ingestion service on port 8080. "
                "Each worker polls Kafka topic `events-v3` with a 30-second heartbeat timeout and retries transient 503 responses "
                "up to 3 times using exponential backoff.\n\n"
                "Verify endpoint readiness via `https://api.example.com/health` prior to shifting production traffic. "
                "Do not enable `SKIP_TLS_VERIFY` outside isolated local development containers."
            ),
            "expected_facts": {"numbers": ["8080", "30", "503", "3"], "urls": ["https://api.example.com/health"], "negatives": ["not"]},
        },
        {
            "id": "doc_19_travel_article",
            "category": "Travel articles",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Butwal sits in Nepal's Lumbini Province where the flat Terai plains meet the forested Chure Hills. "
                "Travelers heading north toward Palpa or Pokhara often stop near Traffic Chowk and Golpark for regional dishes "
                "before tackling the winding highway above the Tinau River.\n\n"
                "Early mornings offer the clearest air along Hill Park trails and near Siddhababa Temple. "
                "During monsoon season between June and August, afternoon showers cool the valley quickly, "
                "so packing a lightweight rain jacket helps keep short walks comfortable."
            ),
            "expected_facts": {"dates": ["June", "August"], "entities": ["Butwal", "Nepal", "Lumbini Province", "Palpa", "Pokhara", "Tinau River"]},
        },
        {
            "id": "doc_20_creative_story",
            "category": "Creative stories",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Rain tapped steadily against the narrow window above Jonas's repair bench while brass watch gears caught the yellow lamp glow. "
                "He lifted the cracked heirloom with tweezers, noting the engraved initials inside its tarnished lid.\n\n"
                "Three hours later, the balance wheel finally ticked back into motion. "
                "Jonas wiped oil from his knuckles, brewed fresh black tea, and waited quietly for the bakery bell across the alley "
                "to signal dawn over Harbor Street."
            ),
            "expected_facts": {"entities": ["Jonas", "Harbor Street"]},
        },
        {
            "id": "doc_21_landing_page",
            "category": "Website landing pages",
            "target_words": 50,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Write clearer documents without losing your original voice. "
                "CloakWriter helps editors check grammar, compare sentence-level edits side by side, and protect critical terms "
                "such as product names, dates, and citations across essays, reports, and technical specs."
            ),
            "expected_facts": {"entities": ["CloakWriter"], "negatives": ["without"]},
        },
        {
            "id": "doc_22_news_style",
            "category": "News-style content",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "GENEVA — Regional aviation authorities announced on Thursday that passenger screening wait times fell 18% "
                "during the first quarter of 2026 across 12 European airports. Officials credited upgraded lane scanners and "
                "flexible shift scheduling during peak Friday departures.\n\n"
                "Airline trade groups welcomed the report but cautioned that summer holiday volumes could exceed 2025 totals by 7%. "
                "Additional staffing contracts remain under review before May 15."
            ),
            "expected_facts": {"numbers": ["18%", "2026", "12", "2025", "7%", "15"], "dates": ["Thursday", "Friday", "May"], "entities": ["GENEVA", "European"]},
        },
        {
            "id": "doc_23_resume",
            "category": "Resumes",
            "target_words": 50,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Backend Software Engineer with 6 years building Python and PostgreSQL services for fintech teams. "
                "Reduced checkout API P95 latency from 410 ms to 95 ms in 2024 by introducing Redis read-through caching. "
                "Led migration of 14 legacy batch scripts into containerized FastAPI microservices with zero downtime."
            ),
            "expected_facts": {"numbers": ["6 years", "410 ms", "95 ms", "2024", "14"], "entities": ["Python", "PostgreSQL", "Redis", "FastAPI"]},
        },
        {
            "id": "doc_24_cover_letter",
            "category": "Cover letters",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Dear Hiring Committee,\n\n"
                "I am applying for the Senior Data Analyst role at Meridian Health. Over the past five years at CivicCare, "
                "I built automated SQL reporting pipelines tracking appointment turnaround times across 9 outpatient clinics. "
                "Those dashboards helped administrators reduce scheduling backlogs by 23% within two quarters.\n\n"
                "I would welcome the opportunity to discuss how my background in reproducible Python analytics and clear stakeholder "
                "communication aligns with your team's goals for 2026.\n\n"
                "Sincerely,\nAarav Sharma"
            ),
            "expected_facts": {"numbers": ["9", "23%", "2026"], "entities": ["Meridian Health", "CivicCare", "Aarav Sharma"]},
        },
        {
            "id": "doc_25_short_sentence",
            "category": "Short sentences",
            "target_words": 10,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": "The automated backup finished safely before midnight without any errors.",
            "expected_facts": {"negatives": ["without"]},
        },
        {
            "id": "doc_26_long_paragraph",
            "category": "Long paragraphs",
            "target_words": 1000,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": " ".join([
                "Public transit modernization demands coordinated investment in signaling software, substation capacity, station accessibility, and fare-collection hardware over multi-year capital cycles.",
                "When municipalities replace isolated legacy equipment piecemeal without unified telemetry standards, maintenance teams struggle to diagnose intermittent faults during peak rush-hour operations.",
                "Experience from Zurich, Osaka, and Toronto demonstrates that consistent preventive maintenance schedules paired with transparent rider communication often outperform flashy rolling-stock upgrades alone.",
            ] * 17),
            "expected_facts": {"entities": ["Zurich", "Osaka", "Toronto"]},
        },
        {
            "id": "doc_27_markdown_document",
            "category": "Markdown documents",
            "target_words": 100,
            "is_markdown": True,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "# Release Readiness Checklist\n\n"
                "The **Gateway Service** passed load testing at 9,500 requests per second on March 12, 2026 without exceeding error budgets.\n\n"
                "| Metric | Target | Measured |\n"
                "| :--- | :---: | ---: |\n"
                "| P95 Latency | 120 ms | 88 ms |\n"
                "| Error Rate | 0.10% | 0.02% |\n\n"
                "- Confirm migrations on staging before deploying tag `v2.4.1`.\n"
                "- Review the [rollback guide](https://docs.example.com/ops/rollback) with the on-call engineer."
            ),
            "expected_facts": {"numbers": ["9,500", "12", "2026", "120 ms", "88 ms", "0.10%", "0.02%"], "urls": ["https://docs.example.com/ops/rollback"]},
        },
        {
            "id": "doc_28_statistics_document",
            "category": "Documents containing statistics",
            "target_words": 2000,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": _expand_to_target([
                "A national survey of 12,400 households conducted in 2025 reported that 64.3% of respondents prioritized energy-efficient appliances when replacing older kitchen units. Median annual utility savings reached $318 per home, while regional variance ranged from $210 in mild coastal zones to $485 in colder northern states.",
                "Among households earning under $55,000, rebate participation increased by 27% whenever municipal forms dropped below two pages. However, 19% of eligible renters stated they lacked landlord approval to modify fixed heating equipment.",
                "Analysts calculated a 95% confidence interval of ±1.4 percentage points for the primary adoption metric. These findings do not prove rebates independently cause full replacement cycles, because rising electricity tariffs occurred concurrently."
            ], 2000),
            "expected_facts": {"numbers": ["12,400", "2025", "64.3%", "$318", "$210", "$485", "$55,000", "27%", "19%", "95%"], "negatives": ["not"]},
        },
        {
            "id": "doc_29_citations_document",
            "category": "Documents containing citations",
            "target_words": 100,
            "is_markdown": False,
            "language": "en",
            "provenance": "original_test_fixture",
            "text": (
                "Early evaluations of collaborative code review found that structured checklists reduced defect escape rates by 29% "
                "(Bacchelli & Bird, 2013). Subsequent industrial analyses confirmed that small pull requests under 200 lines received "
                "faster feedback than large multi-feature patches [14].\n\n"
                "Nevertheless, excessive approval gates may slow incident hotfixes unless teams preserve an expedited rollback path "
                "(Rigby et al., 2014). Reviewers should prioritize correctness, security boundaries, and maintainability over personal style preferences."
            ),
            "expected_facts": {"numbers": ["29%", "200"], "citations": ["(Bacchelli & Bird, 2013)", "[14]", "(Rigby et al., 2014)"]},
        },
        {
            "id": "doc_30_multilingual_content",
            "category": "Multilingual content",
            "target_words": 50,
            "is_markdown": False,
            "language": "es",
            "provenance": "original_test_fixture",
            "text": (
                "Los estudiantes salieron de la biblioteca pública a las 6:30 de la tarde después de terminar su informe anual. "
                "Durante tres semanas, el equipo revisó 140 registros históricos en Madrid y compartió los resultados principales "
                "con la profesora García antes del cierre del semestre."
            ),
            "expected_facts": {"numbers": ["6:30", "140"], "entities": ["Madrid", "García"]},
        },
    ]
    return docs


def load_human_samples(limit: int = 5) -> list[dict]:
    csv_path = ROOT / "Human-Written.csv"
    samples: list[dict] = []
    if not csv_path.exists():
        return samples
    with csv_path.open(encoding="utf-8") as fh:
        for i, row in enumerate(csv.DictReader(fh)):
            if i >= limit:
                break
            text = (row.get("Text") or "").strip()
            if not text:
                continue
            samples.append({
                "id": f"human_csv_{i+1:02d}",
                "provenance": "genuine_human_csv",
                "topic": row.get("Topic", ""),
                "source": row.get("Source", ""),
                "type": row.get("Type", ""),
                "year": row.get("Year", ""),
                "authors": row.get("Authors", ""),
                "word_count": len(text.split()),
                "text": text,
            })
    return samples


def main() -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    docs = build_documents()
    humans = load_human_samples(limit=5)
    payload = {
        "schema_version": "1.0",
        "description": "30 original categorized test documents across lengths 10-2000 words plus separate genuine human-written provenance samples.",
        "documents": docs,
        "human_written_samples": humans,
        "provenance_note": "documents are original test fixtures; human_written_samples are loaded verbatim from Human-Written.csv.",
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(docs)} test docs and {len(humans)} human samples to {OUT_PATH}")
    lengths = [len(d["text"].split()) for d in docs]
    print(f"Word count range: min={min(lengths)}, max={max(lengths)}")


if __name__ == "__main__":
    main()
