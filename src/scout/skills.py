"""Skill normalisation (section 6 aggregate): alias table, fuzzy merge, once-per-posting counts.

Pure functions, no LLM. The model already returns standard names, but spellings still differ
("Postgres", "PostgreSQL", "postgresql"). An exact alias table handles known variants and all
short names; a fuzzy merge then joins near-identical spellings of longer names only, so
C, C# and C++ (or R and Go) can never be merged by accident.
"""

from collections import Counter

from rapidfuzz import fuzz

from scout.config import (
    EVIDENCE_IDS_PER_INSIGHT,
    SKILL_FUZZY_MIN_LENGTH,
    SKILL_FUZZY_MIN_SCORE,
    TOP_SKILLS,
)
from scout.schemas import Posting, PostingExtraction, SkillShare

# Lowercased spelling -> the name shown in the brief.
ALIASES: dict[str, str] = {
    "postgres": "PostgreSQL", "postgresql": "PostgreSQL", "postgre sql": "PostgreSQL",
    "mysql": "MySQL", "ms sql": "SQL Server", "mssql": "SQL Server",
    "sql server": "SQL Server", "microsoft sql server": "SQL Server", "sql": "SQL",
    "excel": "Excel", "ms excel": "Excel", "microsoft excel": "Excel",
    "advanced excel": "Excel",
    "power bi": "Power BI", "powerbi": "Power BI", "microsoft power bi": "Power BI",
    "tableau": "Tableau", "looker": "Looker",
    "python": "Python", "python3": "Python", "r": "R", "go": "Go", "golang": "Go",
    "c": "C", "c#": "C#", "c sharp": "C#", "c++": "C++", "cpp": "C++",
    ".net": ".NET", "dotnet": ".NET", "java": "Java",
    "javascript": "JavaScript", "js": "JavaScript", "typescript": "TypeScript",
    "ts": "TypeScript", "node": "Node.js", "nodejs": "Node.js", "node.js": "Node.js",
    "react": "React", "reactjs": "React", "react.js": "React",
    "aws": "AWS", "amazon web services": "AWS",
    "gcp": "GCP", "google cloud": "GCP", "google cloud platform": "GCP",
    "azure": "Azure", "microsoft azure": "Azure",
    "k8s": "Kubernetes", "kubernetes": "Kubernetes", "docker": "Docker",
    "ci/cd": "CI/CD", "cicd": "CI/CD", "git": "Git",
    "ml": "Machine Learning", "machine learning": "Machine Learning",
    "nlp": "NLP", "natural language processing": "NLP",
    "genai": "Generative AI", "gen ai": "Generative AI", "generative ai": "Generative AI",
    "llm": "LLMs", "llms": "LLMs", "large language models": "LLMs",
    "rest": "REST APIs", "rest api": "REST APIs", "rest apis": "REST APIs",
    "restful apis": "REST APIs",
}  # fmt: skip


def skill_shares(
    relevant: list[Posting], extractions: dict[str, PostingExtraction]
) -> tuple[list[SkillShare], dict[str, list[str]]]:
    """Top skills by share of relevant postings, plus example posting ids for each."""
    per_posting = {
        posting.id: {canonical(name) for name in extractions[posting.id].skills} - {""}
        for posting in relevant
    }
    merged = fuzzy_merge(Counter(name for names in per_posting.values() for name in names))
    counts: Counter[str] = Counter()
    examples: dict[str, list[str]] = {}
    for posting in sorted(relevant, key=lambda posting: posting.created, reverse=True):
        for name in {merged[name] for name in per_posting[posting.id]}:  # once per posting
            counts[name] += 1
            examples.setdefault(name, []).append(posting.id)
    shares = [
        SkillShare(name=name, count=count, share=count / len(relevant))
        for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ][:TOP_SKILLS]
    evidence = {skill.name: examples[skill.name][:EVIDENCE_IDS_PER_INSIGHT] for skill in shares}
    return shares, evidence


def canonical(name: str) -> str:
    """Trim and tidy a skill name, then map known spellings to one name."""
    tidy = " ".join(name.strip().split())
    return ALIASES.get(tidy.lower(), tidy)


def fuzzy_merge(counts: Counter[str]) -> dict[str, str]:
    """Map each name to the most common near-identical spelling (long names only)."""
    merged: dict[str, str] = {}
    kept: list[str] = []
    by_key: dict[str, str] = {}
    for name, _count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        key = name.lower()
        if key in by_key:  # same name, different capitals
            merged[name] = by_key[key]
            continue
        target = similar_long_name(name, kept)
        merged[name] = target or name
        by_key[key] = merged[name]
        if target is None:
            kept.append(name)
    return merged


def similar_long_name(name: str, kept: list[str]) -> str | None:
    """A kept name that is a near-identical spelling, if both names are long enough."""
    if len(name) < SKILL_FUZZY_MIN_LENGTH:
        return None
    for other in kept:
        if len(other) < SKILL_FUZZY_MIN_LENGTH:
            continue
        if fuzz.ratio(name.lower(), other.lower()) >= SKILL_FUZZY_MIN_SCORE:
            return other
    return None
