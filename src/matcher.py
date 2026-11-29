"""MusicBrainz-to-Discogs release matching, search scoring, and track alignment."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from .extractor import clean_discogs_name, normalize_position

_DISCOGS_RELEASE_URL_RE = re.compile(
    r"discogs\.com/(?:[^?#]*/)?release/(\d+)",
    re.IGNORECASE,
)
_DISCOGS_MASTER_URL_RE = re.compile(
    r"discogs\.com/(?:[^?#]*/)?master/(?:view/)?(\d+)",
    re.IGNORECASE,
)
_ALNUM_RE = re.compile(r"[^0-9a-z]+")
_NON_ALNUM_COMPACT_RE = re.compile(r"[^0-9a-z]")

_VARIOUS_ARTISTS_NAMES = frozenset({"various artists", "various"})


@dataclass(frozen=True, slots=True)
class DiscogsRef:
    """Reference to a Discogs Release or Master entity."""

    entity_type: str  # "release" or "master"
    discogs_id: int
    match_method: str  # "mb_release_url", "mb_master_url", "search"


def parse_discogs_url(url: str) -> tuple[str, int] | None:
    """Parse a Discogs release or master URL into `('release' | 'master', id)`."""
    if not url:
        return None
    m_rel = _DISCOGS_RELEASE_URL_RE.search(url)
    if m_rel:
        return ("release", int(m_rel.group(1)))
    m_mst = _DISCOGS_MASTER_URL_RE.search(url)
    if m_mst:
        return ("master", int(m_mst.group(1)))
    return None


def extract_discogs_ref_from_mb(release_node: Mapping[str, Any] | None) -> DiscogsRef | None:
    """Extract a Discogs release or master reference from a MusicBrainz `release_node`."""
    if not isinstance(release_node, Mapping):
        return None

    master_fallback: int | None = None

    relations = release_node.get("relations")
    if isinstance(relations, list):
        for rel in relations:
            if not isinstance(rel, Mapping):
                continue
            if rel.get("target-type") != "url" or rel.get("type") != "discogs":
                continue
            url_obj = rel.get("url")
            resource = url_obj.get("resource", "") if isinstance(url_obj, Mapping) else ""
            parsed = parse_discogs_url(str(resource))
            if parsed is None:
                continue
            etype, did = parsed
            if etype == "release":
                return DiscogsRef("release", did, "mb_release_url")
            if master_fallback is None:
                master_fallback = did

    rg = release_node.get("release-group")
    if isinstance(rg, Mapping):
        rg_relations = rg.get("relations")
        if isinstance(rg_relations, list):
            for rel in rg_relations:
                if not isinstance(rel, Mapping):
                    continue
                if rel.get("target-type") != "url" or rel.get("type") != "discogs":
                    continue
                url_obj = rel.get("url")
                resource = url_obj.get("resource", "") if isinstance(url_obj, Mapping) else ""
                parsed = parse_discogs_url(str(resource))
                if parsed is None:
                    continue
                etype, did = parsed
                if etype == "release":
                    return DiscogsRef("release", did, "mb_release_url")
                if master_fallback is None:
                    master_fallback = did

    if master_fallback is not None:
        return DiscogsRef("master", master_fallback, "mb_master_url")
    return None


def _meta_get_all(metadata: Any, key: str) -> list[str]:
    """Read multi-value strings from either Picard `Metadata` or a plain `dict`."""
    if hasattr(metadata, "getall"):
        vals = metadata.getall(key)
        return [str(v).strip() for v in vals if str(v).strip()]
    if isinstance(metadata, Mapping):
        raw = metadata.get(key)
        if raw is None:
            return []
        if isinstance(raw, list):
            return [str(v).strip() for v in raw if str(v).strip()]
        text = str(raw).strip()
        return [text] if text else []
    return []


def _meta_get_first(metadata: Any, key: str) -> str:
    vals = _meta_get_all(metadata, key)
    return vals[0] if vals else ""


def _norm_text(text: str) -> str:
    return _ALNUM_RE.sub(" ", text.casefold()).strip()


def _norm_compact(text: str) -> str:
    return _NON_ALNUM_COMPACT_RE.sub("", text.casefold())


def _similarity(a: str, b: str) -> float:
    na, nb = _norm_text(a), _norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def build_search_queries(metadata: Any) -> list[dict[str, str]]:
    """Build ordered `/database/search` query parameter dicts from album metadata."""
    queries: list[dict[str, str]] = []
    artist = _meta_get_first(metadata, "albumartist") or _meta_get_first(metadata, "artist")
    album = _meta_get_first(metadata, "album")
    is_va = artist.casefold() in _VARIOUS_ARTISTS_NAMES

    # 1. Barcode lookup
    for raw_bc in _meta_get_all(metadata, "barcode"):
        clean_bc = _norm_compact(raw_bc)
        if len(clean_bc) >= 8:
            queries.append({"type": "release", "barcode": clean_bc})
            break

    # 2. Catalog number lookup
    for raw_cat in _meta_get_all(metadata, "catalognumber"):
        cat = raw_cat.strip()
        if not cat or cat.casefold() in {"none", "[none]"}:
            continue
        q_cat: dict[str, str] = {"type": "release", "catno": cat}
        if len(_norm_compact(cat)) <= 4 and artist and not is_va:
            q_cat["artist"] = artist
        queries.append(q_cat)
        break

    # 3. Artist + Release title lookup
    if album:
        if artist and not is_va:
            queries.append({"type": "release", "artist": artist, "release_title": album})
        else:
            queries.append({"type": "release", "release_title": album})

    return queries


def score_search_candidate(candidate: Mapping[str, Any], metadata: Any) -> float:
    """Compute a `[0.0, 1.0]` confidence score for a Discogs search result item."""
    if candidate.get("type") not in {None, "release"}:
        return 0.0

    raw_title = str(candidate.get("title", ""))
    if " - " in raw_title:
        cand_artist_raw, cand_album = raw_title.split(" - ", 1)
    else:
        cand_artist_raw, cand_album = "", raw_title
    cand_artist = clean_discogs_name(cand_artist_raw)

    mb_artist = _meta_get_first(metadata, "albumartist") or _meta_get_first(metadata, "artist")
    mb_album = _meta_get_first(metadata, "album")

    if (
        mb_artist.casefold() in _VARIOUS_ARTISTS_NAMES
        and cand_artist.casefold() in _VARIOUS_ARTISTS_NAMES
    ):
        artist_sim = 1.0
    elif mb_artist and cand_artist:
        artist_sim = _similarity(mb_artist, cand_artist)
    else:
        artist_sim = 0.5

    album_sim = _similarity(mb_album, cand_album) if mb_album else 0.5
    text_score = 0.30 * artist_sim + 0.35 * album_sim

    # Reject candidates whose artist + album title are clearly unrelated
    if mb_album and album_sim < 0.30 and artist_sim < 0.40:
        return round(text_score, 4)

    bonus = 0.0

    # Barcode exactness
    mb_barcodes = {_norm_compact(b) for b in _meta_get_all(metadata, "barcode") if _norm_compact(b)}
    cand_barcodes_raw = candidate.get("barcode")
    if mb_barcodes and isinstance(cand_barcodes_raw, list):
        cand_barcodes = {_norm_compact(str(b)) for b in cand_barcodes_raw if _norm_compact(str(b))}
        if mb_barcodes.intersection(cand_barcodes):
            bonus += 0.30

    # Catalog number exactness
    mb_catnos = {
        _norm_compact(c)
        for c in _meta_get_all(metadata, "catalognumber")
        if _norm_compact(c) and c.strip().casefold() not in {"none", "[none]"}
    }
    cand_catno = _norm_compact(str(candidate.get("catno", "")))
    if mb_catnos and cand_catno and cand_catno in mb_catnos:
        bonus += 0.20

    # Release year proximity
    mb_date = _meta_get_first(metadata, "date") or _meta_get_first(metadata, "originaldate")
    cand_year_str = str(candidate.get("year", "")).strip()
    if len(mb_date) >= 4 and mb_date[:4].isdigit() and cand_year_str.isdigit():
        diff = abs(int(mb_date[:4]) - int(cand_year_str))
        if diff == 0:
            bonus += 0.08
        elif diff == 1:
            bonus += 0.04

    # Country match
    mb_country = _meta_get_first(metadata, "releasecountry").upper()
    cand_country = str(candidate.get("country", "")).strip().upper()
    if mb_country and cand_country:
        if (
            mb_country == cand_country
            or (mb_country == "GB" and cand_country == "UK")
            or (mb_country == "XE" and cand_country == "EUROPE")
            or (mb_country == "XW" and cand_country == "WORLDWIDE")
        ):
            bonus += 0.07

    # Penalize video-only releases when matching audio releases
    cand_formats = candidate.get("format")
    mb_media = _meta_get_first(metadata, "media").upper()
    if isinstance(cand_formats, list) and "DVD" in {str(f).upper() for f in cand_formats}:
        if "DVD" not in mb_media and "VIDEO" not in mb_media:
            bonus -= 0.25

    return round(max(0.0, min(1.0, text_score + bonus)), 4)


def _coerce_release_id(raw_id: Any) -> int | None:
    """Normalize Discogs search `id` fields that may be JSON numbers or numeric strings."""
    # bool subclasses int in Python; exclude it so `True` is not treated as release id 1.
    if isinstance(raw_id, int) and not isinstance(raw_id, bool):
        return raw_id
    if isinstance(raw_id, str):
        stripped = raw_id.strip()
        if stripped.isdigit():
            return int(stripped)
    return None


def pick_best_search_result(
    results: Sequence[Mapping[str, Any]],
    metadata: Any,
    min_score: float = 0.65,
) -> tuple[int, float] | None:
    """Return `(release_id, score)` for the highest-scoring candidate >= `min_score`."""
    best_id: int | None = None
    best_score = -1.0

    for item in results:
        if not isinstance(item, Mapping):
            continue
        release_id = _coerce_release_id(item.get("id"))
        if release_id is None:
            continue
        score = score_search_candidate(item, metadata)
        if score > best_score:
            best_score = score
            best_id = release_id

    if best_id is not None and best_score >= min_score:
        return (best_id, best_score)
    return None


def flatten_discogs_tracklist(
    release: Mapping[str, Any],
) -> list[tuple[int, dict[str, Any]]]:
    """Flatten a Discogs `tracklist` into `[(1_based_index, track_dict), ...]`.

    Skips `heading` items and expands `index` items containing `sub_tracks`
    while inheriting parent `extraartists` credits onto sub-tracks.
    """
    raw_list = release.get("tracklist")
    if not isinstance(raw_list, list):
        return []

    flat: list[tuple[int, dict[str, Any]]] = []
    idx = 0

    for entry in raw_list:
        if not isinstance(entry, Mapping):
            continue
        entry_type = str(entry.get("type_", "track")).casefold()
        if entry_type == "heading":
            continue

        sub_tracks = entry.get("sub_tracks")
        if entry_type == "index" and isinstance(sub_tracks, list) and sub_tracks:
            parent_credits = entry.get("extraartists")
            parent_list = parent_credits if isinstance(parent_credits, list) else []
            for sub in sub_tracks:
                if not isinstance(sub, Mapping):
                    continue
                if str(sub.get("type_", "track")).casefold() == "heading":
                    continue
                merged = dict(sub)
                sub_credits = sub.get("extraartists")
                sub_list = sub_credits if isinstance(sub_credits, list) else []
                if parent_list:
                    merged["extraartists"] = [*parent_list, *sub_list]
                idx += 1
                flat.append((idx, merged))
            continue

        idx += 1
        flat.append((idx, dict(entry)))

    return flat


def _parse_duration_ms(duration_str: str) -> int | None:
    """Parse Discogs `'MM:SS'` or `'HH:MM:SS'` duration string into milliseconds."""
    parts = duration_str.strip().split(":")
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return (int(parts[0]) * 60 + int(parts[1])) * 1000
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return (int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])) * 1000
    return None


def align_track(
    track_node: Mapping[str, Any] | None,
    track_metadata: Any,
    flat_tracks: Sequence[tuple[int, Mapping[str, Any]]],
    total_mb_tracks: int | None = None,
) -> tuple[int, Mapping[str, Any]] | None:
    """Match a MusicBrainz track to its corresponding Discogs `(index, track_dict)`."""
    if not flat_tracks:
        return None

    node = track_node if isinstance(track_node, Mapping) else {}
    mb_number = str(node.get("number", "")).strip() or _meta_get_first(
        track_metadata, "tracknumber"
    )
    disc_str = _meta_get_first(track_metadata, "discnumber")
    total_discs_str = _meta_get_first(track_metadata, "totaldiscs")
    total_discs = int(total_discs_str) if total_discs_str.isdigit() else 1
    abs_track_str = _meta_get_first(track_metadata, "~absolutetracknumber")
    abs_track = int(abs_track_str) if abs_track_str.isdigit() else None

    pos_lookup: dict[str, tuple[int, Mapping[str, Any]]] = {}
    for idx, dtrack in flat_tracks:
        p = normalize_position(str(dtrack.get("position", "")))
        if p and p not in pos_lookup:
            pos_lookup[p] = (idx, dtrack)

    # 1. Position-based alignment
    candidate_positions: list[str] = []
    if total_discs > 1 and disc_str.isdigit() and mb_number:
        d_num = int(disc_str)
        norm_mb = normalize_position(mb_number)
        candidate_positions.extend(
            [
                f"{d_num}-{norm_mb}",
                f"CD{d_num}-{norm_mb}",
                f"{d_num}.{norm_mb}",
            ]
        )
        # Vinyl multi-LP in MusicBrainz often already stores "A1", "C1" in mb_number
        if not norm_mb.isdigit():
            candidate_positions.append(norm_mb)
    elif mb_number:
        norm_mb = normalize_position(mb_number)
        candidate_positions.extend(
            [
                norm_mb,
                f"1-{norm_mb}",
            ]
        )

    mb_title = _meta_get_first(track_metadata, "title") or str(node.get("title", "")).strip()

    effective_total = total_mb_tracks
    if effective_total is None:
        tot_str = _meta_get_first(track_metadata, "~totalalbumtracks") or _meta_get_first(
            track_metadata, "totaltracks"
        )
        if tot_str.isdigit():
            effective_total = int(tot_str)

    counts_differ = effective_total is not None and effective_total != len(flat_tracks)

    def _title_plausible(dtrack: Mapping[str, Any]) -> bool:
        if not mb_title:
            return True
        d_title = str(dtrack.get("title", "")).strip()
        if not d_title:
            return True
        sim = _similarity(mb_title, d_title)
        if counts_differ:
            return sim >= 0.50
        # Even when counts match, guard against reordered tracklists (e.g. LP vs CD order)
        if sim < 0.25:
            return not any(
                _similarity(mb_title, str(other.get("title", ""))) >= 0.85
                for _, other in flat_tracks
            )
        return True

    for cand_pos in candidate_positions:
        if cand_pos in pos_lookup:
            cand_match = pos_lookup[cand_pos]
            if _title_plausible(cand_match[1]):
                return cand_match

    # 2. Sequential 1-based index alignment when playable track counts match
    seq_index = abs_track
    if seq_index is None and total_discs <= 1 and mb_number.isdigit():
        seq_index = int(mb_number)

    if seq_index is not None and 1 <= seq_index <= len(flat_tracks):
        if effective_total == len(flat_tracks):
            seq_match = flat_tracks[seq_index - 1]
            if _title_plausible(seq_match[1]):
                return seq_match

    # 3. Title + duration similarity fallback (handles bonus tracks / edition differences)
    if not mb_title:
        return None

    mb_length_ms: int | None = None
    raw_len = node.get("length")
    if isinstance(raw_len, int) and raw_len > 0:
        mb_length_ms = raw_len

    best_match: tuple[int, Mapping[str, Any]] | None = None
    best_score = 0.0

    for idx, dtrack in flat_tracks:
        d_title = str(dtrack.get("title", "")).strip()
        if not d_title:
            continue
        sim = _similarity(mb_title, d_title)
        if sim < 0.75:
            continue
        score = sim
        if mb_length_ms is not None:
            d_ms = _parse_duration_ms(str(dtrack.get("duration", "")))
            if d_ms is not None and abs(mb_length_ms - d_ms) <= 5000:
                score += 0.05
        if score > best_score:
            best_score = score
            best_match = (idx, dtrack)

    return best_match
