"""The brief view (section 17 screen flow 5) and the error card.

Every number is formatted by scout.render, so the page, brief.md and brief.json agree.
Text from the model or from job ads is escaped before it goes into HTML.
"""

import html
from itertools import groupby

import altair as alt
import streamlit as st

from scout.render import brief_json, brief_markdown, count, money, percent
from scout.schemas import Insight, MarketBrief, MarketStats, Posting, SkillShare
from ui.run import FinishedRun

WHITE = "#FAFAFA"  # bars and labels: the theme's text colour (section 17)
MUTED = "#A3A3A3"  # secondary labels
CHART_ROW_PX = 30  # height of one skill bar row
CHART_HEADROOM = 1.4  # room to the right of the longest bar for its label
ALL_POSTINGS = -1  # evidence filter value meaning "every analysed posting"
FILTER_LABEL_CHARS = 70  # insight text shown in the evidence filter before it is cut


def show_brief(result: FinishedRun, path: list[str]) -> None:
    """Draw the whole brief, top to bottom."""
    brief, stats = result.brief, result.stats
    if stats is not None:
        st.markdown(outlook_html(brief), unsafe_allow_html=True)
    st.markdown(f'<p class="scout-summary">{escape(brief.summary)}</p>', unsafe_allow_html=True)
    if stats is not None:
        kpi_grid(stats)
        if stats.skills:
            skills_chart(stats.skills)
        employers(stats)
    insights(brief.insights)
    st.markdown(recommendations_html(brief), unsafe_allow_html=True)
    run_notes_panel(brief)
    decision_trail(path, result.trail)
    if result.relevance:
        evidence_table(result)
    downloads(result)


def escape(text: str) -> str:
    """HTML-escape text and stop '$' being read as maths by the Markdown renderer."""
    return html.escape(text).replace("$", "&#36;")


# --- Headline -------------------------------------------------------------------------------


def outlook_html(brief: MarketBrief) -> str:
    """The large inverted outlook pill with its reason underneath."""
    return (
        '<div class="scout-outlook scout-fade">'
        f'<span class="scout-outlook-label">Hiring outlook: {escape(brief.outlook.label)}</span>'
        f'<p class="scout-outlook-reason">{escape(brief.outlook.reason)}</p></div>'
    )


def kpi_grid(stats: MarketStats) -> None:
    """Relevant postings, median salary, middle 50% and pay disclosure, in two rows of two."""
    salary = stats.salary
    period = f"{salary.currency} a year"
    has_pay = salary.sufficient and salary.median is not None
    no_data = "Not enough data"
    band = f"{whole(salary.p25)}\u2013{whole(salary.p75)}" if has_pay else no_data  # en dash
    tiles = [
        ("Relevant postings", count(stats.relevant), "Postings the model judged to be this role."),
        (f"Median salary ({period})", whole(salary.median) if has_pay else no_data, None),
        (f"Middle 50% ({period})", band, "Half of stated salaries fall in this range."),
        ("Pay disclosed", percent(salary.disclosure_share), "Share of postings stating pay."),
    ]
    for row in (tiles[:2], tiles[2:]):
        columns = st.columns(2)
        for column, (label, value, help_text) in zip(columns, row, strict=True):
            column.metric(label, value, help=help_text, border=True)


def whole(value: float | None) -> str:
    """1525000.4 -> '1,525,000'; the same digits money() prints, without the currency."""
    return count(round(value)) if value is not None else "n/a"


# --- Skills and employers -------------------------------------------------------------------


def skills_chart(skills: list[SkillShare]) -> None:
    """Horizontal white bars on black, each labelled with its share and count."""
    rows = [
        {
            "skill": skill.name,
            "share": skill.share,
            "label": f"{percent(skill.share)} · {count(skill.count)}",
        }
        for skill in skills
    ]
    widest = max(skill.share for skill in skills) * CHART_HEADROOM
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("skill:N", sort="-x", title=None),
        x=alt.X("share:Q", axis=None, scale=alt.Scale(domain=[0, widest])),
    )
    bars = base.mark_bar(color=WHITE, cornerRadiusEnd=3)
    labels = base.mark_text(align="left", dx=6, color=MUTED, font="JetBrains Mono").encode(
        text="label:N"
    )
    chart = (
        (bars + labels)
        .properties(height=CHART_ROW_PX * len(rows))
        .configure_view(stroke=None)
        .configure_axis(domain=False, ticks=False, labelColor=WHITE, labelFontSize=13)
    )
    top = skills[0]
    st.markdown("**Top skills** · share of relevant postings that mention each")
    st.altair_chart(
        chart,
        width="stretch",
        alt=f"Top skills; {top.name} is mentioned in {percent(top.share)} of relevant postings",
    )


def employers(stats: MarketStats) -> None:
    """The employers with the most relevant postings."""
    top = stats.demand.top_employers
    if not top:
        return
    items = "".join(
        f"<li><span>{escape(employer.name)}</span>"
        f'<span class="scout-mono">{count(employer.count)}</span></li>'
        for employer in top
    )
    st.markdown("**Top employers** · relevant postings")
    st.markdown(f'<ul class="scout-rank">{items}</ul>', unsafe_allow_html=True)


# --- Insights and recommendations -----------------------------------------------------------


def insights(items: list[Insight]) -> None:
    """Each insight with its confidence chip and how many postings back it."""
    if not items:
        return
    st.markdown("**Insights**")
    for insight in items:
        st.markdown(insight_html(insight), unsafe_allow_html=True)


def insight_html(insight: Insight) -> str:
    """One insight card; the chip spells out the level, so it is not shown by fill alone."""
    level = insight.confidence.lower()
    return (
        '<div class="scout-insight scout-fade">'
        f'<span class="scout-chip is-{level}">{insight.confidence} confidence</span>'
        f"<p>{escape(insight.text)}</p>"
        f'<span class="scout-n">n = {count(insight.n_postings)} postings</span></div>'
    )


def recommendations_html(brief: MarketBrief) -> str:
    """Job title, salary band and the skills to lead with."""
    advice = brief.recommendations
    band = advice.salary_band
    if band.low is None or band.high is None:
        pay = "Not enough stated salaries to recommend a band"
    else:
        pay = f"{money(band.low, band.currency)} to {money(band.high, band.currency)} a year"
    skills = "".join(
        f'<span class="scout-chip is-medium">{escape(skill)}</span>' for skill in advice.lead_skills
    )
    return (
        '<div class="scout-card scout-fade"><p class="scout-card-title">Recommendations</p>'
        f"<dl><dt>Job title</dt><dd>{escape(advice.job_title)}</dd>"
        f'<dt>Salary band</dt><dd class="scout-mono">{escape(pay)}</dd>'
        f"<dt>Lead with</dt><dd>{skills or 'No skill stood out'}</dd></dl></div>"
    )


# --- Panels ---------------------------------------------------------------------------------


def run_notes_panel(brief: MarketBrief) -> None:
    """Questions asked, counts, retries, dropped postings, assumptions and errors."""
    notes = brief.run_notes
    with st.expander("Run notes", icon=":material/notes:"):
        asked = [
            f"{qa.question} → {qa.answer or '(no answer)'}" for qa in notes.questions_and_answers
        ]
        counts = [
            f"{count(notes.postings_fetched)} fetched, {count(notes.candidates)} candidates, "
            f"{count(notes.analysed)} analysed, {count(notes.relevant)} relevant",
            f"{notes.retries_used} broaden retries used",
            *(f"{reason}: {count(number)} left out" for reason, number in notes.dropped.items()),
        ]
        note_section("Questions asked", asked or ["None: the request was clear enough."])
        note_section("Postings", counts)
        note_section("Assumptions", notes.assumptions or ["None."])
        note_section("Errors", notes.errors or ["None."])


def note_section(title: str, lines: list[str]) -> None:
    """A small heading and its lines in the mono font."""
    items = "".join(f"<li>{escape(line)}</li>" for line in lines)
    st.markdown(
        f'<p class="scout-label">{title}</p><ul class="scout-notes">{items}</ul>',
        unsafe_allow_html=True,
    )


def decision_trail(path: list[str], trail: list[str]) -> None:
    """The nodes the run passed through (from the stream) and each node's reason (section 25 #2)."""
    with st.expander("Decision trail", icon=":material/route:"):
        steps = []
        for node, repeats in groupby(path):  # "analyse_batch x8", not eight entries
            times = len(list(repeats))
            steps.append(f"{node} \u00d7{times}" if times > 1 else node)
        st.markdown(
            f'<p class="scout-path">{escape(" → ".join(steps))}</p>', unsafe_allow_html=True
        )
        items = "".join(f"<li>{escape(note)}</li>" for note in trail)
        st.markdown(f'<ol class="scout-notes">{items}</ol>', unsafe_allow_html=True)


def evidence_table(result: FinishedRun) -> None:
    """The analysed postings, or only the examples behind one insight (section 25 #4)."""
    insights_list = result.brief.insights
    with st.expander("Evidence", icon=":material/table_rows:"):
        choice = st.selectbox(
            "Show postings behind",
            [ALL_POSTINGS, *range(len(insights_list))],
            format_func=lambda index: filter_label(insights_list, index),
            key="evidence_filter",
        )
        if choice == ALL_POSTINGS:  # relevant postings first, each group in analysis order
            ids = sorted(result.relevance, key=lambda posting_id: not result.relevance[posting_id])
        else:
            ids = insights_list[choice].evidence_ids
        rows = [
            evidence_row(result.postings[posting_id], result)
            for posting_id in ids
            if posting_id in result.postings
        ]
        st.dataframe(
            rows,
            hide_index=True,
            width="stretch",
            column_config={"Link": st.column_config.LinkColumn("Link", display_text="Open")},
            alt=f"{len(rows)} job postings with title, company, salary and link",
        )


def filter_label(insights_list: list[Insight], index: int) -> str:
    """'All analysed postings', or 'Insight 2: Median pay is ...' cut to a readable length."""
    if index == ALL_POSTINGS:
        return "All analysed postings"
    text = insights_list[index].text
    short = text if len(text) <= FILTER_LABEL_CHARS else f"{text[:FILTER_LABEL_CHARS]}…"
    return f"Insight {index + 1}: {short}"


def evidence_row(posting: Posting, result: FinishedRun) -> dict[str, str]:
    """One table row: what the posting says, and whether the model judged it relevant."""
    return {
        "Title": posting.title,
        "Company": posting.company or "",
        "Salary as stated": stated_salary(posting, result.local_currency),
        "Relevant": "Yes" if result.relevance.get(posting.id) else "No",
        "Posted": f"{posting.created:%Y-%m-%d}",
        "Location": posting.location or "",
        "Link": posting.url,
    }


def stated_salary(posting: Posting, currency: str) -> str:
    """The posting's own range; Adzuna's estimates are marked because the brief leaves them out."""
    if posting.salary_min is None and posting.salary_max is None:
        return ""
    if posting.salary_is_predicted:
        return "Adzuna estimate, not used"
    low = money(posting.salary_min or posting.salary_max, currency)
    high = money(posting.salary_max or posting.salary_min, currency)
    return low if low == high else f"{low} to {high}"


def downloads(result: FinishedRun) -> None:
    """brief.json and brief.md, the same files the run wrote to disk."""
    markdown = brief_markdown(result.brief, result.postings, result.trail)
    with st.container(horizontal=True, wrap=True):
        st.download_button(
            "Download brief.json",
            brief_json(result.brief),
            file_name="brief.json",
            mime="application/json",
            icon=":material/download:",
            on_click="ignore",
        )
        st.download_button(
            "Download brief.md",
            markdown,
            file_name="brief.md",
            mime="text/markdown",
            icon=":material/download:",
            on_click="ignore",
        )


# --- Errors ---------------------------------------------------------------------------------


def error_card(message: str, notes: list[str]) -> None:
    """A calm monochrome card instead of a traceback (section 17 wiring rules)."""
    with st.container(border=True, key="error_card"):
        st.markdown("**The run stopped before the brief was ready**")
        st.markdown(f"<p>{escape(message)}</p>", unsafe_allow_html=True)
        if notes:
            note_section("What happened before it stopped", notes)
        st.caption("Nothing was lost on your side. Try again, or try another role or place.")
