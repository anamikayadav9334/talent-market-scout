"""The brief view (section 17 screen flow 5) and the error card.

Every number is formatted by scout.render, so the page, brief.md and brief.json agree.
Text from the model or from job ads is escaped before it goes into HTML.
"""

import html
from itertools import groupby

import altair as alt
import streamlit as st

from scout.render import brief_json, brief_markdown, count, money, percent, short_number
from scout.schemas import Insight, MarketBrief, MarketStats, Posting, SkillShare
from scout.stats import volume_is_estimated
from ui.inputs import start_over
from ui.run import FinishedRun

WHITE = "#FAFAFA"  # bars and labels: the theme's text colour (section 17)
MUTED = "#A3A3A3"  # secondary labels
TRACK = "#262626"  # the empty part of each skill bar: the theme's border colour
CHART_ROW_PX = 34  # height of one skill bar row
BAR_PX = 10  # thickness of a skill bar
LABEL_ROOM = 1.3  # the x axis runs past 100% so each bar's label fits on its right
SKILL_LABEL_PX = 220  # skill names longer than this end in "..."
ALL_POSTINGS = -1  # evidence filter value meaning "every analysed posting"
FILTER_LABEL_CHARS = 70  # insight text shown in the evidence filter before it is cut


def show_brief(result: FinishedRun, path: list[str]) -> None:
    """Draw the whole brief, top to bottom."""
    brief, stats = result.brief, result.stats
    actions(result)
    st.markdown(title_html(brief, stats), unsafe_allow_html=True, anchors=False)
    if stats is not None:
        st.markdown(outlook_html(brief), unsafe_allow_html=True)
        kpi_grid(stats)
        skills_and_employers(stats)
    else:  # the unservable path: no search ran, so no figures and no advice, only the reason
        st.markdown(f'<p class="scout-summary">{escape(brief.summary)}</p>', unsafe_allow_html=True)
    insights(brief.insights)
    if stats is not None:
        st.markdown(recommendations_html(brief, stats), unsafe_allow_html=True, anchors=False)
    run_notes_panel(brief)
    decision_trail(path, result.trail)
    if result.relevance:
        evidence_table(result)


def escape(text: str) -> str:
    """HTML-escape text and stop '$' being read as maths by the Markdown renderer."""
    return html.escape(text).replace("$", "&#36;")


# --- Headline -------------------------------------------------------------------------------


def actions(result: FinishedRun) -> None:
    """Download JSON, Download Markdown and New brief. On a wide screen the stylesheet lifts
    this row into the header bar."""
    markdown = brief_markdown(result.brief, result.postings, result.trail)
    with st.container(horizontal=True, horizontal_alignment="right", key="brief_actions"):
        st.download_button(
            "Download JSON",
            brief_json(result.brief),
            file_name="brief.json",
            mime="application/json",
            type="primary",
            key="download_json",
            on_click="ignore",
        )
        st.download_button(
            "Download Markdown",
            markdown,
            file_name="brief.md",
            mime="text/markdown",
            key="download_markdown",
            on_click="ignore",
        )
        st.button("New brief", key="new_brief", on_click=start_over)


def title_html(brief: MarketBrief, stats: MarketStats | None) -> str:
    """'12 Dec 2026 · 186 relevant postings · last 30 days' over 'Software Engineer · Austin'."""
    facts = [f"{brief.generated_at:%d %b %Y}"]
    if stats is not None:
        facts.append(f"{count(stats.relevant)} {postings_label(stats).lower()}")
        facts.append(f"last {stats.demand.window_days} days")
    heading = " · ".join(part for part in (brief.role, brief.location) if part)
    return (
        f'<div class="scout-hero is-brief"><p class="scout-eyebrow">{" · ".join(facts)}</p>'
        f"<h1>{escape(heading)}</h1></div>"
    )


def outlook_html(brief: MarketBrief) -> str:
    """The inverted outlook panel: the label large, the summary and the reason beside it."""
    return (
        '<div class="scout-outlook scout-fade"><div class="scout-outlook-head">'
        '<span class="scout-outlook-kicker">Hiring outlook</span>'
        f'<span class="scout-outlook-label">{escape(brief.outlook.label)}</span></div>'
        f'<div class="scout-outlook-body"><p>{escape(brief.summary)}</p>'
        f'<p class="scout-outlook-reason">{escape(brief.outlook.reason)}</p></div></div>'
    )


def kpi_grid(stats: MarketStats) -> None:
    """Relevant postings, median salary, middle 50% and pay disclosure, in one row of four.
    Salaries are shortened to fit a tile ('1.25M'); each tooltip gives the exact amount."""
    salary = stats.salary
    period = f"{salary.currency} a year"
    has_pay = salary.sufficient and salary.median is not None
    no_data, too_few = "n/a", "Not enough stated salaries to report this."
    if has_pay and salary.median is not None and salary.p25 is not None and salary.p75 is not None:
        median = (short_number(salary.median), f"{money(salary.median, salary.currency)} a year.")
        band = (
            f"{short_number(salary.p25)}\u2013{short_number(salary.p75)}",  # en dash
            f"Half of stated salaries fall between {money(salary.p25, salary.currency)} and "
            f"{money(salary.p75, salary.currency)} a year.",
        )
    else:
        median = band = (no_data, too_few)
    tiles = [
        postings_tile(stats),
        (f"Median salary ({period})", *median),
        (f"Middle 50% ({period})", *band),
        ("Pay disclosed", percent(salary.disclosure_share), "Share of postings stating pay."),
    ]
    for column, (label, value, help_text) in zip(st.columns(4), tiles, strict=True):
        column.metric(label, value, help=help_text, border=True)


def postings_tile(stats: MarketStats) -> tuple[str, str, str]:
    """The relevant count. When Adzuna had more matches than were downloaded, the count is
    only the newest ads analysed, so the label says so; the summary gives the estimate."""
    judged = "Postings the model judged to be this role"
    if volume_is_estimated(stats):
        help_text = (
            f"{judged}, among the newest ads downloaded. The summary estimates the full count."
        )
    else:
        help_text = f"{judged}."
    return (postings_label(stats), count(stats.relevant), help_text)


def postings_label(stats: MarketStats) -> str:
    """'Relevant postings', or 'Relevant postings analysed' when the count is a sample."""
    return "Relevant postings analysed" if volume_is_estimated(stats) else "Relevant postings"


# --- Skills and employers -------------------------------------------------------------------


def section_title(title: str, note: str = "") -> None:
    """A section heading, with an optional muted note after it."""
    extra = f' <span class="scout-section-note">· {note}</span>' if note else ""
    st.markdown(
        f'<h2 class="scout-section-title">{title}{extra}</h2>',
        unsafe_allow_html=True,
        anchors=False,
    )


def skills_and_employers(stats: MarketStats) -> None:
    """Top skills and top employers side by side; one under the other on a phone."""
    skills_column, employers_column = st.columns([3, 2], gap="medium")
    with skills_column, st.container(border=True, key="skills_card"):
        section_title("Top skills", "share of relevant postings")
        if stats.skills:
            skills_chart(stats.skills)
        else:
            st.markdown("No skill was mentioned often enough to rank.")
    with employers_column, st.container(border=True, key="employers_card"):
        section_title("Top employers")
        employers(stats)


def skills_chart(skills: list[SkillShare]) -> None:
    """A white bar on a dark track for each skill, labelled with its share and count."""
    rows = [
        {
            "skill": skill.name,
            "share": skill.share,
            "whole": 1.0,
            "label": f"{percent(skill.share)} · {count(skill.count)}",
        }
        for skill in skills
    ]
    order = [skill.name for skill in skills]  # already ranked, highest share first
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("skill:N", sort=order, title=None),
    )
    scale = alt.Scale(domain=[0, LABEL_ROOM])
    track = base.mark_bar(color=TRACK, size=BAR_PX, cornerRadius=BAR_PX / 2).encode(
        x=alt.X("whole:Q", axis=None, scale=scale)
    )
    bars = base.mark_bar(color=WHITE, size=BAR_PX, cornerRadius=BAR_PX / 2).encode(
        x=alt.X("share:Q", axis=None, scale=scale)
    )
    labels = base.mark_text(align="left", dx=10, color=MUTED, font="JetBrains Mono").encode(
        x=alt.X("whole:Q", axis=None, scale=scale), text="label:N"
    )
    chart = (
        (track + bars + labels)
        .properties(height=CHART_ROW_PX * len(rows))
        .configure_view(stroke=None)
        .configure_axis(
            domain=False,
            ticks=False,
            labelColor=WHITE,
            labelFontSize=14,
            labelPadding=12,
            labelLimit=SKILL_LABEL_PX,
        )
    )
    top = skills[0]
    st.altair_chart(
        chart,
        width="stretch",
        alt=f"Top skills; {top.name} is mentioned in {percent(top.share)} of relevant postings",
    )


def employers(stats: MarketStats) -> None:
    """The employers with the most relevant postings."""
    top = stats.demand.top_employers
    if not top:
        st.markdown("The relevant postings do not name their employers.")
        return
    items = "".join(
        f"<li><span>{escape(employer.name)}</span>"
        f'<span class="scout-mono">{count(employer.count)}</span></li>'
        for employer in top
    )
    st.markdown(f'<ul class="scout-rank">{items}</ul>', unsafe_allow_html=True)


# --- Insights and recommendations -----------------------------------------------------------


def insights(items: list[Insight]) -> None:
    """Each insight with its confidence chip and how many postings back it."""
    if not items:
        return
    section_title("Insights")
    st.markdown("".join(insight_html(insight) for insight in items), unsafe_allow_html=True)


def insight_html(insight: Insight) -> str:
    """One insight row; the chip spells out the level, so it is not shown by fill alone."""
    level = insight.confidence.lower()
    return (
        f'<div class="scout-insight scout-fade"><p>{escape(insight.text)}</p>'
        f'<span class="scout-insight-meta"><span class="scout-n">n = {count(insight.n_postings)}'
        f'</span><span class="scout-chip is-{level}">{insight.confidence}'
        '<span class="scout-hidden"> confidence</span></span></span></div>'
    )


def recommendations_html(brief: MarketBrief, stats: MarketStats) -> str:
    """Job title, salary band and the skills to lead with, each with where it comes from."""
    advice = brief.recommendations
    band = advice.salary_band
    if band.low is None or band.high is None:
        pay, pay_note = "Not enough stated salaries", ""
    else:
        pay = f"{money(band.low, band.currency)} to {money(band.high, band.currency)} a year"
        pay_note = "middle 50% of stated pay"
    thin = bool(advice.lead_skills) and advice.lead_skills_confidence == "Low"
    items = [
        ("Job title", advice.job_title, title_note(advice.job_title, stats)),
        ("Salary band", pay, pay_note),
        (
            "Skills to consider" if thin else "Lead skills",
            ", ".join(advice.lead_skills) or "No skill stood out",
            "low confidence · few postings mention them" if thin else "",
        ),
    ]
    cells = "".join(
        f'<div><span class="scout-recs-label">{label}</span>'
        f'<span class="scout-recs-value">{escape(value)}</span>'
        + (f'<span class="scout-recs-note">{escape(note)}</span>' if note else "")
        + "</div>"
        for label, value, note in items
    )
    return (
        '<div class="scout-recs scout-fade"><h2 class="scout-section-title">Recommendations</h2>'
        f'<div class="scout-recs-grid">{cells}</div></div>'
    )


def title_note(job_title: str, stats: MarketStats) -> str:
    """'most common title · 61 postings' when the recommended title is the most common one."""
    if not stats.top_titles:
        return ""
    top = stats.top_titles[0]
    if top.name.casefold() != job_title.casefold():
        return ""
    return f"most common title · {count(top.count)} postings"


# --- Panels ---------------------------------------------------------------------------------


def run_notes_panel(brief: MarketBrief) -> None:
    """Questions asked, counts, retries, dropped postings, assumptions and errors."""
    notes = brief.run_notes
    with st.expander("Run notes", expanded=True):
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
    with st.expander("Decision trail"):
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
    with st.expander(f"Evidence · {count(len(result.relevance))} postings"):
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


# --- Errors ---------------------------------------------------------------------------------


def error_card(message: str, notes: list[str]) -> None:
    """A calm monochrome card instead of a traceback (section 17 wiring rules)."""
    with st.container(border=True, key="error_card"):
        st.markdown("**The run stopped before the brief was ready**")
        st.markdown(f"<p>{escape(message)}</p>", unsafe_allow_html=True)
        if notes:
            note_section("What happened before it stopped", notes)
        st.caption("Nothing was lost on your side. Try again, or try another role or place.")
