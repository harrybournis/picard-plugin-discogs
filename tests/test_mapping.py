"""Unit and integration tests for mapping rules, script variables, and processor flow."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from src.config import DEFAULT_MAPPINGS, MappingRule, PluginConfig, Scope, WriteMode
from src.processor import (
    DiscogsMetadataProcessor,
    apply_mapping_rules,
    apply_values_to_metadata,
    populate_album_script_variables,
    populate_track_script_variables,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "discogs_release.json"


@pytest.fixture()
def sample_release() -> dict[str, Any]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_write_modes_and_hidden_target_normalization() -> None:
    meta: dict[str, Any] = {"producer": "Existing Producer", "comment": "Keep Me"}

    # APPEND preserves existing and avoids duplicates
    apply_values_to_metadata(
        meta, "producer", ["Existing Producer", "New Producer"], WriteMode.APPEND
    )
    assert meta["producer"] == ["Existing Producer", "New Producer"]

    # IF_EMPTY does not overwrite non-empty tag
    apply_values_to_metadata(meta, "comment", ["Discogs Note"], WriteMode.IF_EMPTY)
    assert meta["comment"] == "Keep Me"

    # IF_EMPTY fills empty tag
    apply_values_to_metadata(meta, "genre", ["Synth-pop"], WriteMode.IF_EMPTY)
    assert meta["genre"] == "Synth-pop"

    # OVERWRITE replaces existing tag
    apply_values_to_metadata(meta, "comment", ["Replaced Note"], WriteMode.OVERWRITE)
    assert meta["comment"] == "Replaced Note"

    # Leading underscore normalizes to Picard's `~` hidden metadata prefix
    apply_values_to_metadata(meta, "_custom_discogs", ["val"], WriteMode.OVERWRITE)
    assert meta["~custom_discogs"] == "val"


def test_script_variables_and_default_producer_mapping(sample_release: dict[str, Any]) -> None:
    album_meta: dict[str, Any] = {}
    populate_album_script_variables(album_meta, sample_release, "mb_release_url")

    assert album_meta["~discogs_release_id"] == "249504"
    assert album_meta["~discogs_master_id"] == "96559"
    assert album_meta["~discogs_match_method"] == "mb_release_url"
    assert album_meta["~discogs_styles"] == ["Synth-pop", "Instrumental"]
    assert album_meta["~discogs_labels"] == ["Warp Records", "Sub Label"]
    assert album_meta["~discogs_catnos"] == "WARP-321"
    assert album_meta["~discogs_rating"] == "4.56"

    # Simulate Picard copying album_meta to track_meta, then running track rules
    track1_meta = dict(album_meta)
    track1 = sample_release["tracklist"][1]
    populate_track_script_variables(track1_meta, sample_release, track1, 1)
    apply_mapping_rules(
        list(DEFAULT_MAPPINGS),
        track1_meta,
        sample_release,
        is_track=True,
        track=track1,
        track_index=1,
    )

    assert track1_meta["~discogs_position"] == "1"
    assert track1_meta["producer"] == ["Metro Boomin", "Kaytranada", "Floating Points"]
    assert track1_meta["~discogs_producers"] == [
        "Metro Boomin",
        "Kaytranada",
        "Floating Points",
    ]


class _DummyConfigSection(dict):
    def register_option(self, name: str, default: Any, **_kwargs: Any) -> None:
        self.setdefault(name, default)


class _DummyAlbum:
    def __init__(self, album_id: str = "mb-rel-1") -> None:
        self.id = album_id


class _DummyTrack:
    def __init__(self, album: _DummyAlbum) -> None:
        self.album = album


class _DummyApi:
    def __init__(self) -> None:
        self.plugin_config = _DummyConfigSection()
        self.logger = logging.getLogger("test_discogs_plugin")
        self.active_tasks: dict[str, str] = {}
        self.completed_tasks: list[str] = []
        self.registered_vars: list[str] = []

    def tr(self, _key: str, text: str | None = None, **_kwargs: Any) -> str:
        return text or _key

    def unregister_all_script_variables(self) -> None:
        self.registered_vars.clear()

    def register_script_variable(self, name: str, **_kwargs: Any) -> None:
        self.registered_vars.append(name)

    def add_album_task(
        self,
        _album: Any,
        task_id: str,
        description: str,
        timeout: float | None = None,
        request_factory: Any = None,
        blocking: bool = False,
    ) -> None:
        assert blocking is True
        assert timeout is not None
        self.active_tasks[task_id] = description
        if request_factory is not None:
            request_factory()

    def complete_album_task(self, _album: Any, task_id: str) -> None:
        self.active_tasks.pop(task_id, None)
        self.completed_tasks.append(task_id)


class _FakeDiscogsClient:
    def __init__(self, release_payload: dict[str, Any]) -> None:
        self.release_payload = release_payload
        self.cache: dict[tuple[str, int], dict[str, Any]] = {}
        self.calls: list[tuple[str, Any]] = []

    def get_cached(self, entity_type: str, discogs_id: int) -> dict[str, Any] | None:
        return self.cache.get((entity_type, discogs_id))

    def fetch_release(self, release_id: int, callback: Any) -> object:
        self.calls.append(("release", release_id))
        self.cache[("release", release_id)] = self.release_payload
        callback(self.release_payload, None)
        return object()

    def fetch_master(self, master_id: int, callback: Any) -> object:
        self.calls.append(("master", master_id))
        master_data = {"id": master_id, "main_release": 249504}
        self.cache[("master", master_id)] = master_data
        callback(master_data, None)
        return object()

    def search_releases(self, query: dict[str, str], callback: Any) -> object:
        self.calls.append(("search", query))
        if "barcode" in query:
            # Simulate empty barcode search -> falls through to next tier!
            callback({"results": []}, None)
        else:
            callback(
                {
                    "results": [
                        {
                            "id": 249504,
                            "type": "release",
                            "title": "Aurora Pulse (2) - Midnight Signals",
                            "year": "2021",
                            "catno": "WARP-321",
                        }
                    ]
                },
                None,
            )
        return object()


def test_processor_end_to_end_search_fallback_and_track_enrichment(
    sample_release: dict[str, Any],
) -> None:
    api = _DummyApi()
    PluginConfig.register_with(api)  # type: ignore[arg-type]
    assert "_discogs_producers" in api.registered_vars

    client = _FakeDiscogsClient(sample_release)
    proc = DiscogsMetadataProcessor(api, client)  # type: ignore[arg-type]

    album = _DummyAlbum("mb-123")
    album_meta: dict[str, Any] = {
        "albumartist": "Aurora Pulse",
        "album": "Midnight Signals",
        "barcode": "0801061032128",
        "catalognumber": "WARP-321",
    }
    mb_release_node = {
        "relations": [],
        "media": [
            {
                "position": 1,
                "tracks": [
                    {"number": "1", "title": "Neon Horizon"},
                    {"number": "2", "title": "Static Rain"},
                    {"number": "3", "title": "Glass Transit"},
                ],
            }
        ],
    }

    # Add an extra custom rule: role:Mixed By -> mixer
    cfg = PluginConfig(api)  # type: ignore[arg-type]
    rules = cfg.mappings
    rules.append(
        MappingRule(
            enabled=True,
            source="role:Mixed By",
            target="mixer",
            scope=Scope.TRACK,
            mode=WriteMode.APPEND,
        )
    )
    cfg.mappings = rules

    proc.process_album(api, album, album_meta, mb_release_node)  # type: ignore[arg-type]

    # Blocking tasks completed cleanly: tier 0 missed -> tier 1 matched -> fetched release 249504
    assert api.active_tasks == {}
    assert [c[0] for c in client.calls] == ["search", "search", "release"]
    assert album_meta["~discogs_match_method"] == "search"

    # Now process Track 2 ("Static Rain")
    track2_obj = _DummyTrack(album)
    track2_meta = dict(album_meta)
    track2_meta["title"] = "Static Rain"
    proc.process_track(
        api,  # type: ignore[arg-type]
        track2_obj,  # type: ignore[arg-type]
        track2_meta,  # type: ignore[arg-type]
        {"number": "2", "title": "Static Rain"},
        mb_release_node,
    )

    assert track2_meta["producer"] == ["Metro Boomin", "Kaytranada"]
    assert track2_meta["mixer"] == "Four Tet"
