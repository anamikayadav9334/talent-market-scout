"""Python templates: how numbers are written, and the brief as JSON and Markdown.

write_brief and the Markdown brief both format numbers here, so a figure reads the same
everywhere it appears, and the check that the model copied every number exactly can compare
strings.
"""

from scout.schemas import MarketBrief, Posting

DECIMALS_BELOW = 10  # rates under 10 keep one decimal place ("4.5 a week"), larger ones none


# --- Numbers --------------------------------------------------------------------------------


def money(value: float | None, currency: str) -> str:
    """'INR 1,525,000'; 'not available' when there is no figure."""
    return f"{currency} {value:,.0f}" if value is not None else "not available"


def percent(share: float) -> str:
    """0.39 -> '39%'."""
    return f"{share:.0%}"


def count(value: int) -> str:
    """1234 -> '1,234'."""
    return f"{value:,}"


def rate(value: float) -> str:
    """4.53 -> '4.5', 47.35 -> '47'."""
    return f"{value:.1f}" if value < DECIMALS_BELOW else f"{value:,.0f}"


def short_number(value: float) -> str:
    """128950 -> '129k', 1250000 -> '1.25M': a figure short enough for a KPI tile. The tile's
    tooltip and the rest of the brief give the exact amount."""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}".rstrip("0").rstrip(".") + "M"
    if value >= 10_000:
        return f"{value / 1_000:.0f}k"
    if value >= 1_000:
        return f"{value / 1_000:.1f}".rstrip("0").rstrip(".") + "k"
    return f"{value:.0f}"


# --- Files ----------------------------------------------------------------------------------


def brief_json(brief: MarketBrief) -> str:
    """The brief exactly as the schema defines it."""
    return brief.model_dump_json(indent=2)


def brief_markdown(brief: MarketBrief, postings: dict[str, Posting], trail: list[str]) -> str:
    """A readable brief: summary, insights with example postings, recommendations, notes."""
    lines = [f"# Hiring brief: {brief.role}, {brief.location}", ""]
    lines += [f"_Generated {brief.generated_at:%Y-%m-%d %H:%M} UTC_", "", brief.summary, ""]
    lines += ["## Hiring outlook", "", f"**{brief.outlook.label}**: {brief.outlook.reason}", ""]
    lines += recommendation_lines(brief)
    lines += insight_lines(brief, postings)
    lines += run_note_lines(brief)
    lines += ["## Decision trail", "", *(f"1. {note}" for note in trail), ""]
    return "\n".join(lines)


def recommendation_lines(brief: MarketBrief) -> list[str]:
    """Job title, salary band and lead skills."""
    advice = brief.recommendations
    band = advice.salary_band
    if band.low is None or band.high is None:
        pay = "not enough postings state pay to recommend a band"
    else:
        low, high = money(band.low, band.currency), money(band.high, band.currency)
        pay = f"{low} to {high} a year (middle half of stated salaries)"
    return [
        "## Recommendations",
        "",
        f"- **Job title:** {advice.job_title}",
        f"- **Salary band:** {pay}",
        skill_line(brief),
        "",
    ]


def skill_line(brief: MarketBrief) -> str:
    """'Lead with' when postings back the skills; otherwise only a starting point."""
    advice = brief.recommendations
    if not advice.lead_skills:
        return "- **Lead with:** none stood out"
    skills = ", ".join(advice.lead_skills)
    if advice.lead_skills_confidence == "Low":
        return (
            f"- **Skills to consider:** {skills} _(low confidence: too few postings mention "
            "them to call them requirements)_"
        )
    return f"- **Lead with:** {skills}"


def insight_lines(brief: MarketBrief, postings: dict[str, Posting]) -> list[str]:
    """Each insight with its confidence and links to the postings behind it."""
    lines = ["## Insights", ""]
    for insight in brief.insights:
        lines.append(
            f"- {insight.text} _(confidence: {insight.confidence}, "
            f"based on {count(insight.n_postings)} postings)_"
        )
        for posting_id in insight.evidence_ids:
            posting = postings.get(posting_id)
            if posting is not None:
                company = f", {posting.company}" if posting.company else ""
                lines.append(f"  - [{posting.title}{company}]({posting.url})")
    return [*lines, ""]


def run_note_lines(brief: MarketBrief) -> list[str]:
    """What the run did: counts, questions asked, assumptions, what was left out, errors."""
    notes = brief.run_notes
    lines = [
        "## Run notes",
        "",
        f"- Postings fetched: {count(notes.postings_fetched)}; candidates after cleaning: "
        f"{count(notes.candidates)}; analysed: {count(notes.analysed)}; relevant: "
        f"{count(notes.relevant)}; search widened {notes.retries_used} time(s).",
    ]
    for qa in notes.questions_and_answers:
        lines.append(f"- Asked: {qa.question} Answer: {qa.answer or '(no answer)'}")
    lines += [f"- Assumption: {assumption}" for assumption in notes.assumptions]
    lines += [f"- Left out ({reason}): {count(number)}" for reason, number in notes.dropped.items()]
    lines += [f"- Error: {error}" for error in notes.errors]
    return [*lines, ""]
