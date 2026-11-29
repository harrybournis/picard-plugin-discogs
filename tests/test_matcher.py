"""Unit tests for `src.matcher`."""

from __future__ import annotations

from src.matcher import (
    DiscogsRef,
    align_track,
    build_search_queries,
    extract_discogs_ref_from_mb,
    flatten_discogs_tracklist,
    parse_discogs_url,
    pick_best_search_result,
)


def test_parse_discogs_urls() -> None:
    assert parse_discogs_url("https://www.discogs.com/release/249504") == ("release", 249504)
    assert parse_discogs_url(
        "https://www.discogs.com/fr/release/249504-Rick-Astley-Never-Gonna-Give-You-Up"
    ) == ("release", 249504)
    assert parse_discogs_url("https://www.discogs.com/master/96559") == ("master", 96559)
    assert parse_discogs_url("https://www.discogs.com/master/view/96559") == ("master", 96559)
    assert parse_discogs_url("https://www.discogs.com/artist/72872") is None


def test_extract_discogs_ref_prefers_release_over_master() -> None:
    mb_node = {
        "relations": [
            {
                "target-type": "url",
                "type": "discogs",
                "url": {"resource": "https://www.discogs.com/release/111"},
            }
        ],
        "release-group": {
            "relations": [
                {
                    "target-type": "url",
                    "type": "discogs",
                    "url": {"resource": "https://www.discogs.com/master/222"},
                }
            ]
        },
    }
    assert extract_discogs_ref_from_mb(mb_node) == DiscogsRef("release", 111, "mb_release_url")

    mb_master_only = {
        "relations": [],
        "release-group": mb_node["release-group"],
    }
    assert extract_discogs_ref_from_mb(mb_master_only) == DiscogsRef("master", 222, "mb_master_url")


def test_build_search_queries_tiers() -> None:
    meta = {
        "albumartist": "Aurora Pulse",
        "album": "Midnight Signals",
        "barcode": "0801061032128",
        "catalognumber": "WARP-321",
    }
    queries = build_search_queries(meta)
    assert queries == [
        {"type": "release", "barcode": "0801061032128"},
        {"type": "release", "catno": "WARP-321"},
        {"type": "release", "artist": "Aurora Pulse", "release_title": "Midnight Signals"},
    ]

    # Short catno adds artist to avoid overly broad results
    short_cat_meta = {
        "albumartist": "Burial",
        "album": "Untrue",
        "catalognumber": "002",
    }
    assert build_search_queries(short_cat_meta)[0] == {
        "type": "release",
        "catno": "002",
        "artist": "Burial",
    }


def test_pick_best_search_result_scores_and_penalizes_dvd() -> None:
    meta = {
        "albumartist": "Nirvana",
        "album": "Nevermind",
        "date": "1991-09-24",
        "releasecountry": "US",
        "catalognumber": "DGCD-24425",
        "media": "CD",
    }
    candidates = [
        {
            "id": 100,
            "type": "release",
            "title": "Nirvana - Nevermind",
            "year": "2005",
            "country": "Australia",
            "format": ["DVD", "PAL"],
            "catno": "RV0296",
        },
        {
            "id": 200,
            "type": "release",
            "title": "Nirvana (2) - Nevermind",
            "year": "1991",
            "country": "US",
            "format": ["CD", "Album"],
            "catno": "DGCD-24425",
        },
        {
            "id": 300,
            "type": "release",
            "title": "Completely Different Band - Something Else",
            "year": "1991",
            "catno": "DGCD-24425",
        },
    ]

    best = pick_best_search_result(candidates, meta, min_score=0.65)
    assert best is not None
    assert best[0] == 200
    assert best[1] > 0.90

    # Unrelated candidate alone is rejected even if catno happens to match
    assert pick_best_search_result([candidates[2]], meta, min_score=0.65) is None


def test_pick_best_search_result_accepts_string_release_id() -> None:
    meta = {
        "albumartist": "Nirvana",
        "album": "Nevermind",
        "date": "1991-09-24",
        "releasecountry": "US",
        "catalognumber": "DGCD-24425",
        "media": "CD",
    }
    candidate = {
        "id": "200",
        "type": "release",
        "title": "Nirvana (2) - Nevermind",
        "year": "1991",
        "country": "US",
        "format": ["CD", "Album"],
        "catno": "DGCD-24425",
    }
    best = pick_best_search_result([candidate], meta, min_score=0.65)
    assert best is not None
    assert best[0] == 200


def test_flatten_tracklist_and_align_vinyl_multidisc_and_title_fallback() -> None:
    release = {
        "tracklist": [
            {"type_": "heading", "title": "Disc 1"},
            {"position": "1-1", "type_": "track", "title": "Intro", "duration": "1:30"},
            {
                "position": "1-2",
                "type_": "index",
                "title": "Suite",
                "extraartists": [{"name": "Suite Producer", "role": "Producer"}],
                "sub_tracks": [
                    {
                        "position": "1-2a",
                        "type_": "track",
                        "title": "Suite Pt. 1",
                        "duration": "2:00",
                    },
                    {
                        "position": "1-2b",
                        "type_": "track",
                        "title": "Suite Pt. 2",
                        "duration": "2:30",
                    },
                ],
            },
            {"type_": "heading", "title": "Disc 2"},
            {"position": "2-1", "type_": "track", "title": "Second Opener", "duration": "4:00"},
        ]
    }
    flat = flatten_discogs_tracklist(release)
    assert len(flat) == 4
    assert flat[1][1]["title"] == "Suite Pt. 1"
    # Inherited index credit
    assert flat[1][1]["extraartists"] == [{"name": "Suite Producer", "role": "Producer"}]

    # Disc 2, Track 1 must align to "2-1" (index 4), NOT Disc 1's track 1!
    aligned_d2 = align_track(
        {"number": "1"},
        {"discnumber": "2", "totaldiscs": "2", "title": "Second Opener"},
        flat,
        total_mb_tracks=4,
    )
    assert aligned_d2 is not None
    assert aligned_d2[0] == 4
    assert aligned_d2[1]["position"] == "2-1"

    # Vinyl position alignment ("B2")
    vinyl_flat = flatten_discogs_tracklist(
        {
            "tracklist": [
                {"position": "A1", "type_": "track", "title": "Alpha"},
                {"position": "B2", "type_": "track", "title": "Omega"},
            ]
        }
    )
    aligned_vinyl = align_track({"number": "B2"}, {"title": "Omega"}, vinyl_flat)
    assert aligned_vinyl is not None
    assert aligned_vinyl[1]["title"] == "Omega"

    # Title + duration fallback when track numbers shift due to bonus track
    bonus_flat = flatten_discogs_tracklist(
        {
            "tracklist": [
                {"position": "1", "type_": "track", "title": "Bonus Intro", "duration": "0:45"},
                {"position": "2", "type_": "track", "title": "Main Theme", "duration": "3:32"},
            ]
        }
    )
    aligned_fallback = align_track(
        {"number": "1", "length": 212000},
        {"tracknumber": "9", "totaltracks": "1", "title": "Main Theme"},
        bonus_flat,
        total_mb_tracks=1,
    )
    assert aligned_fallback is not None
    assert aligned_fallback[1]["position"] == "2"
