"""Album and track metadata processors, write-mode application, and script variables."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary

from .client import DiscogsClient
from .config import MappingRule, PluginConfig, Scope, WriteMode
from .extractor import clean_discogs_name, extract_values
from .matcher import (
    DiscogsRef,
    align_track,
    build_search_queries,
    extract_discogs_ref_from_mb,
    flatten_discogs_tracklist,
    pick_best_search_result,
)

if TYPE_CHECKING:
    from picard.plugin3.api import Album, Metadata, PluginApi, Track

TASK_TIMEOUT_SECONDS = 15.0


@dataclass(slots=True)
class AlbumDiscogsState:
    """Cached Discogs release payload and flattened tracklist for a loaded Picard Album."""

    release: dict[str, Any]
    match_method: str
    flat_tracks: list[tuple[int, dict[str, Any]]]
    total_mb_tracks: int | None


def normalize_target_tag(target: str) -> str:
    """Normalize a target tag name, converting leading `_` script notation to Picard's `~`."""
    cleaned = target.strip()
    if cleaned.startswith("_") and len(cleaned) > 1:
        return f"~{cleaned[1:]}"
    return cleaned


def _metadata_has_value(metadata: Any, key: str) -> bool:
    if hasattr(metadata, "getall"):
        return any(str(v).strip() for v in metadata.getall(key))
    if isinstance(metadata, Mapping):
        val = metadata.get(key)
        if val is None:
            return False
        if isinstance(val, list):
            return any(str(v).strip() for v in val)
        return bool(str(val).strip())
    return False


def _set_metadata_values(metadata: Any, key: str, values: Sequence[str]) -> None:
    clean_vals = [str(v).strip() for v in values if str(v).strip()]
    if not clean_vals:
        return
    if len(clean_vals) == 1:
        metadata[key] = clean_vals[0]
    else:
        metadata[key] = clean_vals


def apply_values_to_metadata(
    metadata: Any,
    target: str,
    values: Sequence[str],
    mode: WriteMode,
) -> None:
    """Write `values` into `metadata[target]` respecting `mode`."""
    tag = normalize_target_tag(target)
    clean_vals = [str(v).strip() for v in values if str(v).strip()]
    if not tag or not clean_vals:
        return

    if mode == WriteMode.OVERWRITE:
        _set_metadata_values(metadata, tag, clean_vals)
        return

    if mode == WriteMode.IF_EMPTY:
        if not _metadata_has_value(metadata, tag):
            _set_metadata_values(metadata, tag, clean_vals)
        return

    # WriteMode.APPEND
    if hasattr(metadata, "add_unique"):
        for val in clean_vals:
            metadata.add_unique(tag, val)
    elif isinstance(metadata, dict):
        existing_raw = metadata.get(tag)
        if existing_raw is None:
            existing: list[str] = []
        elif isinstance(existing_raw, list):
            existing = [str(v) for v in existing_raw if str(v).strip()]
        else:
            existing = [str(existing_raw)] if str(existing_raw).strip() else []

        for val in clean_vals:
            if val not in existing:
                existing.append(val)
        _set_metadata_values(metadata, tag, existing)


def apply_mapping_rules(
    rules: Sequence[MappingRule],
    metadata: Any,
    release: Mapping[str, Any],
    *,
    is_track: bool,
    track: Mapping[str, Any] | None = None,
    track_index: int | None = None,
    use_anv: bool = False,
) -> None:
    """Evaluate and apply active `MappingRule` entries for album or track scope."""
    allowed_scopes = {Scope.TRACK, Scope.BOTH} if is_track else {Scope.ALBUM, Scope.BOTH}

    for rule in rules:
        if not rule.enabled or rule.scope not in allowed_scopes:
            continue
        if not rule.source.strip() or not rule.target.strip():
            continue
        values = extract_values(
            rule.source,
            release,
            track=track if is_track else None,
            track_index=track_index if is_track else None,
            use_anv=use_anv,
        )
        if values:
            apply_values_to_metadata(metadata, rule.target, values, rule.mode)


def populate_album_script_variables(
    metadata: Any,
    release: Mapping[str, Any],
    match_method: str,
    *,
    use_anv: bool = False,
) -> None:
    """Populate `~discogs_*` hidden variables on album metadata (inherited by tracks)."""
    rel_id = release.get("id")
    if isinstance(rel_id, int):
        metadata["~discogs_release_id"] = str(rel_id)

    master_id = release.get("master_id")
    if isinstance(master_id, int) and master_id > 0:
        metadata["~discogs_master_id"] = str(master_id)

    uri = str(release.get("uri", "")).strip()
    if uri:
        metadata["~discogs_url"] = uri

    if match_method:
        metadata["~discogs_match_method"] = match_method

    genres = extract_values("genres", release, use_anv=use_anv)
    if genres:
        _set_metadata_values(metadata, "~discogs_genres", genres)

    styles = extract_values("styles", release, use_anv=use_anv)
    if styles:
        _set_metadata_values(metadata, "~discogs_styles", styles)

    country = str(release.get("country", "")).strip()
    if country:
        metadata["~discogs_country"] = country

    released = str(release.get("released", "")).strip()
    if released:
        metadata["~discogs_released"] = released

    year = release.get("year")
    if isinstance(year, int) and year > 0:
        metadata["~discogs_year"] = str(year)

    notes = str(release.get("notes", "")).strip()
    if notes:
        metadata["~discogs_notes"] = notes

    labels = extract_values("labels.name", release, use_anv=use_anv)
    if labels:
        _set_metadata_values(metadata, "~discogs_labels", labels)

    catnos = extract_values("labels.catno", release, use_anv=use_anv)
    if catnos:
        _set_metadata_values(metadata, "~discogs_catnos", catnos)

    formats: list[str] = []
    raw_formats = release.get("formats")
    if isinstance(raw_formats, list):
        for fmt in raw_formats:
            if not isinstance(fmt, Mapping):
                continue
            fname = clean_discogs_name(str(fmt.get("name", "")))
            if fname and fname not in formats:
                formats.append(fname)
            descs = fmt.get("descriptions")
            if isinstance(descs, list):
                for desc in descs:
                    d_str = str(desc).strip()
                    if d_str and d_str not in formats:
                        formats.append(d_str)
    if formats:
        _set_metadata_values(metadata, "~discogs_formats", formats)

    rating = extract_values("community.rating.average", release)
    if rating:
        metadata["~discogs_rating"] = rating[0]

    votes = extract_values("community.rating.count", release)
    if votes:
        metadata["~discogs_votes"] = votes[0]


def populate_track_script_variables(
    metadata: Any,
    release: Mapping[str, Any],
    track: Mapping[str, Any],
    track_index: int,
    *,
    use_anv: bool = False,
) -> None:
    """Populate track-specific `~discogs_*` hidden variables."""
    pos = str(track.get("position", "")).strip()
    if pos:
        metadata["~discogs_position"] = pos

    producers = extract_values(
        "role:Producer, Co-producer",
        release,
        track=track,
        track_index=track_index,
        use_anv=use_anv,
    )
    if producers:
        _set_metadata_values(metadata, "~discogs_producers", producers)


def _count_mb_playable_tracks(release_node: Mapping[str, Any] | None) -> int | None:
    if not isinstance(release_node, Mapping):
        return None
    media = release_node.get("media")
    if not isinstance(media, list):
        return None
    total = 0
    for medium in media:
        if not isinstance(medium, Mapping):
            continue
        if medium.get("pregap"):
            total += 1
        tracks = medium.get("tracks")
        if isinstance(tracks, list):
            total += len(tracks)
    return total if total > 0 else None


class DiscogsMetadataProcessor:
    """Coordinates Discogs lookups, caching, and metadata enrichment across albums and tracks."""

    def __init__(self, api: PluginApi, client: DiscogsClient) -> None:
        self.api = api
        self.client = client
        self.config = PluginConfig(api)
        self._album_states: WeakKeyDictionary[Any, AlbumDiscogsState] = WeakKeyDictionary()

    def clear(self) -> None:
        self._album_states.clear()

    def on_album_removed(self, _api: PluginApi, album: Album) -> None:
        self._album_states.pop(album, None)

    def _has_active_work(self) -> bool:
        if self.config.expose_script_vars:
            return True
        return any(
            r.enabled and r.source.strip() and r.target.strip() for r in self.config.mappings
        )

    def _finalize_release_for_album(
        self,
        album: Album,
        metadata: Metadata,
        release_data: dict[str, Any],
        match_method: str,
        total_mb_tracks: int | None,
    ) -> None:
        state = AlbumDiscogsState(
            release=release_data,
            match_method=match_method,
            flat_tracks=flatten_discogs_tracklist(release_data),
            total_mb_tracks=total_mb_tracks,
        )
        self._album_states[album] = state

        use_anv = self.config.use_anv
        if self.config.expose_script_vars:
            populate_album_script_variables(
                metadata,
                release_data,
                match_method,
                use_anv=use_anv,
            )

        apply_mapping_rules(
            self.config.mappings,
            metadata,
            release_data,
            is_track=False,
            use_anv=use_anv,
        )

    def process_album(
        self,
        _api: PluginApi,
        album: Album,
        metadata: Metadata,
        release_node: dict[str, Any],
    ) -> None:
        """Album metadata processor invoked before Picard builds tracks."""
        self._album_states.pop(album, None)
        if not self._has_active_work():
            return

        total_mb_tracks = _count_mb_playable_tracks(release_node)
        ref: DiscogsRef | None = None
        if self.config.use_mb_urls:
            ref = extract_discogs_ref_from_mb(release_node)

        if ref is not None:
            if ref.entity_type == "release":
                cached = self.client.get_cached("release", ref.discogs_id)
                if cached is not None:
                    self._finalize_release_for_album(
                        album, metadata, cached, ref.match_method, total_mb_tracks
                    )
                    return
                self._schedule_release_fetch(
                    album,
                    metadata,
                    ref.discogs_id,
                    ref.match_method,
                    total_mb_tracks,
                    allow_search_fallback=self.config.enable_search,
                )
                return

            if ref.entity_type == "master":
                self._handle_master_ref(
                    album,
                    metadata,
                    ref.discogs_id,
                    ref.match_method,
                    total_mb_tracks,
                )
                return

        if self.config.enable_search:
            self._start_search_pipeline(album, metadata, total_mb_tracks)

    def _schedule_release_fetch(
        self,
        album: Album,
        metadata: Metadata,
        release_id: int,
        match_method: str,
        total_mb_tracks: int | None,
        *,
        allow_search_fallback: bool = False,
        fallback_release_data: dict[str, Any] | None = None,
    ) -> None:
        cached = self.client.get_cached("release", release_id)
        if cached is not None:
            self._finalize_release_for_album(album, metadata, cached, match_method, total_mb_tracks)
            return

        task_id = f"rel_{album.id}_{release_id}"

        def _on_release(data: dict[str, Any] | None, error: Any) -> None:
            try:
                if data is not None and not error:
                    self._finalize_release_for_album(
                        album, metadata, data, match_method, total_mb_tracks
                    )
                elif fallback_release_data is not None:
                    self.api.logger.warning(
                        "Discogs release %s failed (%s); falling back to master data",
                        release_id,
                        error,
                    )
                    self._finalize_release_for_album(
                        album, metadata, fallback_release_data, match_method, total_mb_tracks
                    )
                elif allow_search_fallback:
                    self.api.logger.warning(
                        "Discogs release %s lookup failed (%s); attempting search fallback",
                        release_id,
                        error,
                    )
                    self._start_search_pipeline(album, metadata, total_mb_tracks)
                else:
                    self.api.logger.warning(
                        "Failed to fetch Discogs release %s: %s", release_id, error
                    )
            finally:
                self.api.complete_album_task(album, task_id)

        self.api.add_album_task(
            album,
            task_id,
            f"Fetching Discogs release {release_id}",
            timeout=TASK_TIMEOUT_SECONDS,
            request_factory=lambda: self.client.fetch_release(release_id, _on_release),
            blocking=True,
        )

    def _handle_master_ref(
        self,
        album: Album,
        metadata: Metadata,
        master_id: int,
        match_method: str,
        total_mb_tracks: int | None,
    ) -> None:
        cached_master = self.client.get_cached("master", master_id)
        if cached_master is not None:
            main_rel_id = cached_master.get("main_release")
            if isinstance(main_rel_id, int):
                self._schedule_release_fetch(
                    album,
                    metadata,
                    main_rel_id,
                    match_method,
                    total_mb_tracks,
                    fallback_release_data=cached_master,
                )
            else:
                self._finalize_release_for_album(
                    album, metadata, cached_master, match_method, total_mb_tracks
                )
            return

        task_id = f"mst_{album.id}_{master_id}"

        def _on_master(master_data: dict[str, Any] | None, error: Any) -> None:
            try:
                if master_data is not None and not error:
                    master_copy = dict(master_data)
                    master_copy.setdefault("master_id", master_id)
                    main_rel_id = master_copy.get("main_release")
                    if isinstance(main_rel_id, int):
                        self._schedule_release_fetch(
                            album,
                            metadata,
                            main_rel_id,
                            match_method,
                            total_mb_tracks,
                            fallback_release_data=master_copy,
                        )
                    else:
                        self._finalize_release_for_album(
                            album, metadata, master_copy, match_method, total_mb_tracks
                        )
                elif self.config.enable_search:
                    self.api.logger.warning(
                        "Discogs master %s lookup failed (%s); attempting search fallback",
                        master_id,
                        error,
                    )
                    self._start_search_pipeline(album, metadata, total_mb_tracks)
                else:
                    self.api.logger.warning(
                        "Failed to fetch Discogs master %s: %s", master_id, error
                    )
            finally:
                self.api.complete_album_task(album, task_id)

        self.api.add_album_task(
            album,
            task_id,
            f"Fetching Discogs master {master_id}",
            timeout=TASK_TIMEOUT_SECONDS,
            request_factory=lambda: self.client.fetch_master(master_id, _on_master),
            blocking=True,
        )

    def _start_search_pipeline(
        self,
        album: Album,
        metadata: Metadata,
        total_mb_tracks: int | None,
    ) -> None:
        queries = build_search_queries(metadata)
        if not queries:
            return
        self._run_search_step(album, metadata, queries, 0, total_mb_tracks)

    def _run_search_step(
        self,
        album: Album,
        metadata: Metadata,
        queries: list[dict[str, str]],
        step_index: int,
        total_mb_tracks: int | None,
    ) -> None:
        query = queries[step_index]
        task_id = f"search_{album.id}_{step_index}"
        min_score = self.config.min_search_score

        def _on_search(data: dict[str, Any] | None, error: Any) -> None:
            try:
                if data is not None and not error:
                    raw_results = data.get("results")
                    if isinstance(raw_results, list):
                        best = pick_best_search_result(raw_results, metadata, min_score=min_score)
                        if best is not None:
                            rel_id, score = best
                            self.api.logger.debug(
                                "Matched Discogs release %d (score=%.2f) via search %r",
                                rel_id,
                                score,
                                query,
                            )
                            self._schedule_release_fetch(
                                album,
                                metadata,
                                rel_id,
                                "search",
                                total_mb_tracks,
                            )
                            return

                if step_index + 1 < len(queries):
                    self._run_search_step(album, metadata, queries, step_index + 1, total_mb_tracks)
            finally:
                self.api.complete_album_task(album, task_id)

        self.api.add_album_task(
            album,
            task_id,
            f"Searching Discogs ({step_index + 1}/{len(queries)})",
            timeout=TASK_TIMEOUT_SECONDS,
            request_factory=lambda: self.client.search_releases(query, _on_search),
            blocking=True,
        )

    def process_track(
        self,
        _api: PluginApi,
        track: Track,
        metadata: Metadata,
        track_node: dict[str, Any],
        _release_node: dict[str, Any] | None = None,
    ) -> None:
        """Track metadata processor invoked synchronously during `Album._load_tracks()`."""
        album = getattr(track, "album", None)
        if album is None:
            return
        state = self._album_states.get(album)
        if state is None:
            return

        aligned = align_track(
            track_node,
            metadata,
            state.flat_tracks,
            total_mb_tracks=state.total_mb_tracks,
        )
        if aligned is None:
            return

        track_index, discogs_track = aligned
        use_anv = self.config.use_anv

        if self.config.expose_script_vars:
            populate_track_script_variables(
                metadata,
                state.release,
                discogs_track,
                track_index,
                use_anv=use_anv,
            )

        apply_mapping_rules(
            self.config.mappings,
            metadata,
            state.release,
            is_track=True,
            track=discogs_track,
            track_index=track_index,
            use_anv=use_anv,
        )
