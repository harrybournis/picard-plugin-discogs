"""Unit tests for `src.extractor`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.extractor import (
    clean_discogs_name,
    credit_matches_roles,
    extract_values,
    parse_credit_roles,
    split_outside_brackets,
    track_matches_spec,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "discogs_release.json"


@pytest.fixture()
def sample_release() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_clean_discogs_name_strips_numeric_suffix() -> None:
    assert clean_discogs_name("Metro Boomin (2)") == "Metro Boomin"
    assert clean_discogs_name("Blink (182)") == "Blink"
    assert clean_discogs_name("Sunn O)))") == "Sunn O)))"
    assert clean_discogs_name("Metro Boomin (2)", "Young Metro", use_anv=False) == "Metro Boomin"
    assert clean_discogs_name("Metro Boomin (2)", "Young Metro*", use_anv=True) == "Young Metro"
    assert clean_discogs_name("Metro Boomin (2)", "", use_anv=True) == "Metro Boomin"


def test_split_outside_brackets_preserves_bracket_commas() -> None:
    raw = "Producer [Tracks 1, 2, Additional], Mixed By [Assisted By, Track 3], Written-By"
    assert split_outside_brackets(raw) == [
        "Producer [Tracks 1, 2, Additional]",
        "Mixed By [Assisted By, Track 3]",
        "Written-By",
    ]


def test_parse_and_match_credit_roles_excludes_executive_producer() -> None:
    roles = parse_credit_roles("Producer [Tracks 1, 2], Written-By")
    assert roles == [("producer", "Tracks 1, 2"), ("written-by", "")]

    targets = {"producer", "co-producer"}
    assert credit_matches_roles("Producer [Tracks 1, 2], Written-By", targets)
    assert credit_matches_roles("Co-Producer", targets)
    assert not credit_matches_roles("Executive-Producer", targets)
    assert not credit_matches_roles("Producer [Executive Producer]", targets)
    assert not credit_matches_roles("Producer [Executive]", targets)

    # Explicitly asking for Executive-Producer matches it
    assert credit_matches_roles("Executive-Producer", {"executive-producer"})
    assert credit_matches_roles("Producer [Executive Producer]", {"producer", "executive-producer"})


@pytest.mark.parametrize(
    ("spec", "pos", "idx", "expected"),
    [
        ("", "1", 1, True),
        ("", "B4", 8, True),
        ("1 to 3, 5", "2", 2, True),
        ("1 to 3, 5", "4", 4, False),
        ("1 to 3, 5", "5", 5, True),
        ("1-3", "2", 2, True),
        # On multi-disc releases where positions use hyphens, "1-3" is Disc 1 Track 3, not a range!
        ("1-3", "1-2", 2, False),
        ("1-3", "1-3", 3, True),
        ("1-1 to 1-3", "1-2", 2, True),
        ("1-1 to 1-3", "2-1", 5, False),
        ("A1 to A3, B2", "A2", 2, True),
        ("A1 to A3, B2", "A4", 4, False),
        ("A1 to A3, B2", "B2", 6, True),
        ("Side A", "A3", 3, True),
        ("Side A", "B1", 5, False),
    ],
)
def test_track_matches_spec(spec: str, pos: str, idx: int, expected: bool) -> None:
    assert track_matches_spec(spec, pos, idx) is expected


def test_extract_producers_merges_release_range_and_track_credits(sample_release: dict) -> None:
    track1 = sample_release["tracklist"][1]  # Neon Horizon, pos "1"
    track3 = sample_release["tracklist"][3]  # Glass Transit, pos "3"

    # Track 1 gets album-wide Metro Boomin + range Kaytranada + track Co-producer Floating Points
    # Executive-Producer and Producer [Executive Producer] are excluded
    p1 = extract_values("role:Producer, Co-producer", sample_release, track=track1, track_index=1)
    assert p1 == ["Metro Boomin", "Kaytranada", "Floating Points"]

    # With use_anv=True
    p1_anv = extract_values(
        "role:Producer, Co-producer",
        sample_release,
        track=track1,
        track_index=1,
        use_anv=True,
    )
    assert p1_anv == ["Young Metro", "Kaytranada", "Sam Shepherd"]

    # Track 3 only gets album-wide Metro Boomin (Kaytranada is "1 to 2")
    p3 = extract_values("role:Producer, Co-producer", sample_release, track=track3, track_index=3)
    assert p3 == ["Metro Boomin"]

    # Album-level extraction only includes release-wide credits (tracks == "")
    p_album = extract_values("role:Producer, Co-producer", sample_release, track=None)
    assert p_album == ["Metro Boomin"]


def test_extract_dot_paths_companies_and_identifiers(sample_release: dict) -> None:
    assert extract_values("styles", sample_release) == ["Synth-pop", "Instrumental"]
    assert extract_values("genres", sample_release) == ["Electronic", "Hip Hop"]
    assert extract_values("labels.name", sample_release) == ["Warp Records", "Sub Label"]
    # "none" catalog numbers on Discogs are filtered out
    assert extract_values("labels.catno", sample_release) == ["WARP-321"]
    assert extract_values("companies:Mastered At", sample_release) == ["Metropolis Mastering"]
    assert extract_values("identifiers:Barcode", sample_release) == ["0801061032128"]
    assert extract_values("community.rating.average", sample_release) == ["4.56"]
    assert extract_values("formats.descriptions", sample_release) == ["LP", "Album"]

    track2 = sample_release["tracklist"][2]
    assert extract_values("track.duration", sample_release, track=track2, track_index=2) == ["4:12"]
