"""Generic Discogs field, dot-path, and credit-role extraction utilities."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

_DISAMBIGUATION_RE = re.compile(r"\s+\(\d+\)$")
_ROLE_BRACKET_RE = re.compile(r"^([^\[\]]*?)(?:\s*\[(.*)\])?$")
_POS_SPLIT_RE = re.compile(r"^([A-Za-z]*[\-./]?\d*?[A-Za-z\-./]*)(\d+)$")
_SIMPLE_LETTER_NUM_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
_PREFIX_SEP_NUM_RE = re.compile(r"^([A-Za-z0-9]+[\-._/])(\d+)$")
_HYPHEN_RANGE_RE = re.compile(r"^(\d+)\s*[–-]\s*(\d+)$")
_EXECUTIVE_WORD_RE = re.compile(r"\bexecutive\b", re.IGNORECASE)

_NAME_BEARING_PARENTS = frozenset({"labels", "artists", "extraartists", "companies", "series"})


def clean_discogs_name(name: str, anv: str = "", *, use_anv: bool = False) -> str:
    """Normalize a Discogs artist, label, or company name.

    Strips Discogs' numeric disambiguation suffix ` (2)` from canonical names.
    Optionally prefers `anv` (Artist Name Variation) when non-empty.
    """
    if use_anv:
        cleaned_anv = anv.strip().rstrip("*").strip()
        if cleaned_anv:
            return cleaned_anv
    cleaned = _DISAMBIGUATION_RE.sub("", name.strip())
    return cleaned


def split_outside_brackets(text: str, sep: str = ",") -> list[str]:
    """Split `text` by `sep` while ignoring separators inside `[...]` brackets."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch == "[":
            depth += 1
            buf.append(ch)
        elif ch == "]" and depth > 0:
            depth -= 1
            buf.append(ch)
        elif ch == sep and depth == 0:
            segment = "".join(buf).strip()
            if segment:
                parts.append(segment)
            buf.clear()
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _normalize_role_name(role: str) -> str:
    return " ".join(role.strip().split()).casefold()


def parse_credit_roles(role_field: str) -> list[tuple[str, str]]:
    """Parse a Discogs `role` string into `(normalized_base_role, bracket_detail)` pairs."""
    parsed: list[tuple[str, str]] = []
    for segment in split_outside_brackets(role_field, ","):
        match = _ROLE_BRACKET_RE.match(segment.strip())
        if match:
            base = _normalize_role_name(match.group(1) or "")
            detail = (match.group(2) or "").strip()
        else:
            # Handle multiple bracket blocks like "Producer [Co-producer] [Uncredited]"
            bracket_idx = segment.find("[")
            if bracket_idx >= 0:
                base = _normalize_role_name(segment[:bracket_idx])
                detail = segment[bracket_idx:].strip("[] ")
            else:
                base = _normalize_role_name(segment)
                detail = ""
        if base:
            parsed.append((base, detail))
    return parsed


def credit_matches_roles(role_field: str, target_roles: set[str]) -> bool:
    """Return True if `role_field` matches any role in `target_roles` (casefolded).

    Avoids matching `"Producer [Executive Producer]"` as `"producer"` unless
    `"executive-producer"` (or `"executive producer"`) was also requested.
    """
    if not role_field or not target_roles:
        return False

    wants_executive = bool(target_roles.intersection({"executive-producer", "executive producer"}))

    for base, detail in parse_credit_roles(role_field):
        if base not in target_roles:
            continue
        if base == "producer" and not wants_executive and detail:
            if _EXECUTIVE_WORD_RE.search(detail):
                continue
        return True
    return False


def normalize_position(pos: str) -> str:
    """Normalize a Discogs/MB track position (e.g. `'01'` -> `'1'`, `'a02'` -> `'A2'`)."""
    raw = pos.strip().upper()
    if not raw:
        return ""
    if raw.isdigit():
        return str(int(raw))
    m_let = _SIMPLE_LETTER_NUM_RE.match(raw)
    if m_let:
        return f"{m_let.group(1)}{int(m_let.group(2))}"
    m_pref = _PREFIX_SEP_NUM_RE.match(raw)
    if m_pref:
        prefix = m_pref.group(1)
        # Normalize leading zeros in numeric prefix too (e.g. "01-02" -> "1-2")
        sep = prefix[-1]
        head = prefix[:-1]
        if head.isdigit():
            head = str(int(head))
        return f"{head}{sep}{int(m_pref.group(2))}"
    return raw


def _expand_range(start_raw: str, end_raw: str) -> set[str]:
    """Expand a Discogs range like `('1', '4')`, `('A1', 'A4')`, or `('1-1', '1-4')`."""
    s = normalize_position(start_raw)
    e = normalize_position(end_raw)
    if not s or not e:
        return set()

    if s.isdigit() and e.isdigit():
        lo, hi = int(s), int(e)
        if lo <= hi and (hi - lo) <= 500:
            return {str(i) for i in range(lo, hi + 1)}
        return {s, e}

    ms_let = _SIMPLE_LETTER_NUM_RE.match(s)
    me_let = _SIMPLE_LETTER_NUM_RE.match(e)
    if ms_let and me_let and ms_let.group(1) == me_let.group(1):
        prefix = ms_let.group(1)
        lo, hi = int(ms_let.group(2)), int(me_let.group(2))
        if lo <= hi and (hi - lo) <= 500:
            return {f"{prefix}{i}" for i in range(lo, hi + 1)}

    ms_pref = _PREFIX_SEP_NUM_RE.match(s)
    me_pref = _PREFIX_SEP_NUM_RE.match(e)
    if ms_pref and me_pref and ms_pref.group(1) == me_pref.group(1):
        prefix = ms_pref.group(1)
        lo, hi = int(ms_pref.group(2)), int(me_pref.group(2))
        if lo <= hi and (hi - lo) <= 500:
            return {f"{prefix}{i}" for i in range(lo, hi + 1)}

    if len(s) == 1 and len(e) == 1 and s.isalpha() and e.isalpha() and ord(s) <= ord(e):
        return {chr(c) for c in range(ord(s), ord(e) + 1)}

    return {s, e}


def track_matches_spec(
    tracks_spec: str,
    track_position: str,
    track_index: int | None = None,
) -> bool:
    """Check whether a release-level `extraartists` `tracks` spec applies to a track.

    An empty `tracks_spec` applies to every track on the release.
    """
    spec = tracks_spec.strip()
    if not spec:
        return True

    norm_pos = normalize_position(track_position)
    pos_has_hyphen = "-" in norm_pos
    idx_str = str(track_index) if track_index is not None else ""

    # Replace semicolons/ampersands with commas for uniform tokenization
    normalized_spec = re.sub(r"\s*(?:;|&)\s*", ",", spec)
    tokens = [tok.strip() for tok in normalized_spec.split(",") if tok.strip()]

    for token in tokens:
        # Remove leading "Track " / "Tracks " / "Side " qualifiers if present
        cleaned_tok = re.sub(r"^(?:tracks?|sides?)\s+", "", token, flags=re.IGNORECASE).strip()

        to_parts = re.split(r"\s+to\s+", cleaned_tok, maxsplit=1, flags=re.IGNORECASE)
        if len(to_parts) == 2:
            expanded = _expand_range(to_parts[0], to_parts[1])
            if _matches_expanded_set(expanded, norm_pos, idx_str):
                return True
            continue

        m_hyph = _HYPHEN_RANGE_RE.match(cleaned_tok)
        if m_hyph and not pos_has_hyphen:
            expanded = _expand_range(m_hyph.group(1), m_hyph.group(2))
            if _matches_expanded_set(expanded, norm_pos, idx_str):
                return True
            continue

        tok_norm = normalize_position(cleaned_tok)
        if _matches_expanded_set({tok_norm}, norm_pos, idx_str):
            return True

    return False


def _matches_expanded_set(candidates: set[str], norm_pos: str, idx_str: str) -> bool:
    if norm_pos and norm_pos in candidates:
        return True
    # Only fall back to 1-based track_index when norm_pos is purely numeric or absent
    if idx_str and (not norm_pos or norm_pos.isdigit()) and idx_str in candidates:
        return True
    # Side-letter match: e.g. candidate "A" matches vinyl track "A1", "A2"
    if norm_pos:
        m_let = _SIMPLE_LETTER_NUM_RE.match(norm_pos)
        if m_let and m_let.group(1) in candidates:
            return True
    return False


def _dedupe_preserve_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for val in values:
        cleaned = val.strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    return result


def extract_credits_by_roles(
    target_roles: set[str],
    release: Mapping[str, Any],
    track: Mapping[str, Any] | None = None,
    track_index: int | None = None,
    *,
    use_anv: bool = False,
) -> list[str]:
    """Extract artist names matching `target_roles` from release and/or track `extraartists`.

    When `track` is None (album-level), only release-level credits with an empty
    `tracks` field (release-wide credits) are returned so track-specific credits
    do not leak across the whole album.
    """
    names: list[str] = []

    release_credits = release.get("extraartists")
    if isinstance(release_credits, list):
        for credit in release_credits:
            if not isinstance(credit, Mapping):
                continue
            role_str = str(credit.get("role", ""))
            if not credit_matches_roles(role_str, target_roles):
                continue
            tracks_spec = str(credit.get("tracks", "")).strip()
            if track is None:
                if tracks_spec:
                    continue
            else:
                pos = str(track.get("position", ""))
                if not track_matches_spec(tracks_spec, pos, track_index):
                    continue
            artist_name = clean_discogs_name(
                str(credit.get("name", "")),
                str(credit.get("anv", "")),
                use_anv=use_anv,
            )
            if artist_name:
                names.append(artist_name)

    if track is not None:
        track_credits = track.get("extraartists")
        if isinstance(track_credits, list):
            pos = str(track.get("position", ""))
            for credit in track_credits:
                if not isinstance(credit, Mapping):
                    continue
                role_str = str(credit.get("role", ""))
                if not credit_matches_roles(role_str, target_roles):
                    continue
                tracks_spec = str(credit.get("tracks", "")).strip()
                if tracks_spec and not track_matches_spec(tracks_spec, pos, track_index):
                    continue
                artist_name = clean_discogs_name(
                    str(credit.get("name", "")),
                    str(credit.get("anv", "")),
                    use_anv=use_anv,
                )
                if artist_name:
                    names.append(artist_name)

    return _dedupe_preserve_order(names)


def _walk_dot_path(
    obj: Any,
    parts: list[str],
    *,
    parent_key: str = "",
    use_anv: bool = False,
) -> list[str]:
    """Traverse nested dicts/lists along `parts` and collect stringified leaf values."""
    if obj is None:
        return []

    if not parts:
        if isinstance(obj, bool):
            return []
        if isinstance(obj, (int, float)):
            if isinstance(obj, int) and obj == 0 and parent_key == "year":
                return []
            return [str(obj)]
        if isinstance(obj, str):
            val = obj.strip()
            if not val:
                return []
            if parent_key == "catno" and val.casefold() == "none":
                return []
            return [val]
        if isinstance(obj, list):
            out: list[str] = []
            for item in obj:
                out.extend(_walk_dot_path(item, [], parent_key=parent_key, use_anv=use_anv))
            return out
        return []

    head = parts[0]
    rest = parts[1:]

    if isinstance(obj, Mapping):
        if not rest and head == "name" and parent_key in _NAME_BEARING_PARENTS:
            raw_name = str(obj.get("name", ""))
            raw_anv = str(obj.get("anv", ""))
            cleaned = clean_discogs_name(raw_name, raw_anv, use_anv=use_anv)
            return [cleaned] if cleaned else []
        if head not in obj:
            return []
        return _walk_dot_path(obj[head], rest, parent_key=head, use_anv=use_anv)

    if isinstance(obj, list):
        out = []
        for item in obj:
            out.extend(_walk_dot_path(item, parts, parent_key=parent_key, use_anv=use_anv))
        return out

    return []


def extract_values(
    selector: str,
    release: Mapping[str, Any],
    track: Mapping[str, Any] | None = None,
    track_index: int | None = None,
    *,
    use_anv: bool = False,
) -> list[str]:
    """Extract metadata values from Discogs `release` / `track` JSON for `selector`.

    Supported selector forms:
    - `role:Producer, Co-producer`
    - `companies:Mastered At`
    - `identifiers:Barcode`
    - `track.<dot.path>` (e.g. `track.position`, `track.duration`)
    - `<dot.path>` on the release object (e.g. `styles`, `labels.catno`, `community.rating.average`)
    """
    sel = selector.strip()
    if not sel:
        return []

    prefix_lower = sel.casefold()

    if prefix_lower.startswith("role:"):
        raw_roles = sel[5:]
        target_roles = {_normalize_role_name(r) for r in raw_roles.split(",") if r.strip()}
        return extract_credits_by_roles(
            target_roles,
            release,
            track=track,
            track_index=track_index,
            use_anv=use_anv,
        )

    if prefix_lower.startswith("companies:"):
        target_type = _normalize_role_name(sel[10:])
        if not target_type:
            return []
        results: list[str] = []
        companies = release.get("companies")
        if isinstance(companies, list):
            for comp in companies:
                if not isinstance(comp, Mapping):
                    continue
                etype = _normalize_role_name(str(comp.get("entity_type_name", "")))
                if etype == target_type:
                    name = clean_discogs_name(str(comp.get("name", "")))
                    if name:
                        results.append(name)
        return _dedupe_preserve_order(results)

    if prefix_lower.startswith("identifiers:"):
        target_id_type = _normalize_role_name(sel[12:])
        if not target_id_type:
            return []
        results = []
        identifiers = release.get("identifiers")
        if isinstance(identifiers, list):
            for ident in identifiers:
                if not isinstance(ident, Mapping):
                    continue
                itype = _normalize_role_name(str(ident.get("type", "")))
                if itype == target_id_type:
                    val = str(ident.get("value", "")).strip()
                    if val:
                        results.append(val)
        return _dedupe_preserve_order(results)

    if prefix_lower.startswith("track."):
        if track is None:
            return []
        parts = [p for p in sel[6:].split(".") if p]
        return _dedupe_preserve_order(
            _walk_dot_path(track, parts, parent_key="track", use_anv=use_anv)
        )

    parts = [p for p in sel.split(".") if p]
    return _dedupe_preserve_order(_walk_dot_path(release, parts, use_anv=use_anv))
