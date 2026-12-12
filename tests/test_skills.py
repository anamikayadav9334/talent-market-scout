"""Skill normalisation: aliases, the fuzzy merge for long names only, once per posting."""

import pytest

from scout.schemas import Posting, PostingExtraction
from scout.skills import canonical, fuzzy_merge, skill_shares
from tests.factories import make_posting


def postings_with(*skill_lists: list[str]) -> tuple[list[Posting], dict[str, PostingExtraction]]:
    """One relevant posting per skill list; posting-0 is the newest."""
    postings = [make_posting(number, days_old=number) for number in range(len(skill_lists))]
    rows = {
        posting.id: PostingExtraction(
            posting_id=posting.id, relevant=True, seniority="mid", skills=skills
        )
        for posting, skills in zip(postings, skill_lists, strict=True)
    }
    return postings, rows


def counts(*skill_lists: list[str]) -> dict[str, int]:
    shares, _evidence = skill_shares(*postings_with(*skill_lists))
    return {skill.name: skill.count for skill in shares}


def test_postgres_spellings_become_postgresql() -> None:
    assert counts(["Postgres"], ["PostgreSQL"], ["postgresql"], ["Postgre SQL"]) == {
        "PostgreSQL": 4
    }


def test_c_c_sharp_and_c_plus_plus_stay_apart() -> None:
    assert counts(["C"], ["C#"], ["C++"], ["c++"], ["C Sharp"]) == {"C++": 2, "C#": 2, "C": 1}


def test_short_names_are_never_fuzzy_merged() -> None:
    assert counts(["Go"], ["Git"], ["R"], ["Rust"]) == {"Git": 1, "Go": 1, "R": 1, "Rust": 1}
    assert fuzzy_merge({"Java": 3, "JavaScript": 2}) == {"Java": "Java", "JavaScript": "JavaScript"}


def test_long_near_identical_spellings_merge_into_the_most_common() -> None:
    assert counts(["Kubernetes"], ["Kubernetes"], ["Kubernetees"]) == {"Kubernetes": 3}
    assert counts(["Snowflake"], ["snowflake"]) == {"Snowflake": 2}


def test_different_long_skills_do_not_merge() -> None:
    assert counts(["React"], ["React Native"]) == {"React": 1, "React Native": 1}


def test_each_skill_counts_once_per_posting() -> None:
    assert counts(["SQL", "sql", "SQL "], ["Postgres", "PostgreSQL"]) == {
        "SQL": 1,
        "PostgreSQL": 1,
    }


def test_share_is_of_relevant_postings_and_evidence_is_newest_first() -> None:
    shares, evidence = skill_shares(*postings_with(["SQL"], [], ["SQL", "Excel"], ["SQL"]))
    assert [(skill.name, skill.share) for skill in shares] == [
        ("SQL", pytest.approx(0.75)),
        ("Excel", pytest.approx(0.25)),
    ]
    assert evidence["SQL"] == ["posting-0", "posting-2", "posting-3"]


def test_canonical_tidies_spaces_and_keeps_unknown_names() -> None:
    assert canonical("  power   bi ") == "Power BI"
    assert canonical("dbt  Cloud") == "dbt Cloud"
    assert canonical("   ") == ""
