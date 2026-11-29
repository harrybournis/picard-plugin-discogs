"""Configuration schema, mapping rules, and script variable definitions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, final

if TYPE_CHECKING:
    from picard.plugin3.api import PluginApi

OPT_API_TOKEN = "api_token"
OPT_USE_MB_URLS = "use_mb_urls"
OPT_ENABLE_SEARCH = "enable_search"
OPT_MIN_SEARCH_SCORE = "min_search_score"
OPT_USE_ANV = "use_anv"
OPT_EXPOSE_SCRIPT_VARS = "expose_script_vars"
OPT_MAPPINGS = "mappings"


class Scope(str, Enum):
    """Target level at which a mapping rule applies."""

    TRACK = "track"
    ALBUM = "album"
    BOTH = "both"


class WriteMode(str, Enum):
    """How extracted Discogs values are written into Picard Metadata."""

    APPEND = "append"
    IF_EMPTY = "if_empty"
    OVERWRITE = "overwrite"


@dataclass(slots=True)
class MappingRule:
    """Single user-configurable Discogs -> Picard tag mapping rule."""

    enabled: bool = True
    source: str = ""
    target: str = ""
    scope: Scope = Scope.TRACK
    mode: WriteMode = WriteMode.APPEND

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "source": self.source.strip(),
            "target": self.target.strip(),
            "scope": self.scope.value,
            "mode": self.mode.value,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MappingRule:
        raw_scope = str(data.get("scope", Scope.TRACK.value))
        try:
            scope = Scope(raw_scope)
        except ValueError:
            scope = Scope.TRACK

        raw_mode = str(data.get("mode", WriteMode.APPEND.value))
        try:
            mode = WriteMode(raw_mode)
        except ValueError:
            mode = WriteMode.APPEND

        return cls(
            enabled=bool(data.get("enabled", True)),
            source=str(data.get("source", "")).strip(),
            target=str(data.get("target", "")).strip(),
            scope=scope,
            mode=mode,
        )


DEFAULT_MAPPINGS: tuple[MappingRule, ...] = (
    MappingRule(
        enabled=True,
        source="role:Producer, Co-producer",
        target="producer",
        scope=Scope.TRACK,
        mode=WriteMode.APPEND,
    ),
    MappingRule(
        enabled=False,
        source="styles",
        target="genre",
        scope=Scope.BOTH,
        mode=WriteMode.APPEND,
    ),
    MappingRule(
        enabled=False,
        source="genres",
        target="genre",
        scope=Scope.BOTH,
        mode=WriteMode.APPEND,
    ),
    MappingRule(
        enabled=False,
        source="role:Mixed By",
        target="mixer",
        scope=Scope.TRACK,
        mode=WriteMode.APPEND,
    ),
    MappingRule(
        enabled=False,
        source="role:Mastered By",
        target="engineer",
        scope=Scope.TRACK,
        mode=WriteMode.APPEND,
    ),
    MappingRule(
        enabled=False,
        source="notes",
        target="comment",
        scope=Scope.ALBUM,
        mode=WriteMode.IF_EMPTY,
    ),
    MappingRule(
        enabled=False,
        source="uri",
        target="website",
        scope=Scope.ALBUM,
        mode=WriteMode.IF_EMPTY,
    ),
)

SOURCE_PRESETS: tuple[str, ...] = (
    "role:Producer, Co-producer",
    "role:Producer",
    "role:Executive-Producer",
    "role:Mixed By",
    "role:Mastered By",
    "role:Recorded By",
    "role:Engineer",
    "role:Written-By",
    "role:Composed By",
    "role:Arranged By",
    "role:Remix",
    "styles",
    "genres",
    "notes",
    "country",
    "released",
    "year",
    "uri",
    "id",
    "master_id",
    "labels.name",
    "labels.catno",
    "companies:Mastered At",
    "companies:Recorded At",
    "companies:Phonographic Copyright (p)",
    "companies:Copyright (c)",
    "identifiers:Barcode",
    "formats.name",
    "formats.descriptions",
    "community.rating.average",
    "community.have",
    "community.want",
    "track.position",
    "track.duration",
)


def default_mappings_as_dicts() -> list[dict[str, Any]]:
    return [rule.to_dict() for rule in DEFAULT_MAPPINGS]


@dataclass(frozen=True, slots=True)
class ScriptVariableSpec:
    """Specification for a hidden Picard script variable exposed by the plugin."""

    script_name: str
    metadata_key: str
    documentation: str
    is_multi_value: bool = False


SCRIPT_VARIABLES: tuple[ScriptVariableSpec, ...] = (
    ScriptVariableSpec(
        script_name="_discogs_release_id",
        metadata_key="~discogs_release_id",
        documentation="Discogs release ID matched for the album.",
    ),
    ScriptVariableSpec(
        script_name="_discogs_master_id",
        metadata_key="~discogs_master_id",
        documentation="Discogs master release ID associated with the release.",
    ),
    ScriptVariableSpec(
        script_name="_discogs_url",
        metadata_key="~discogs_url",
        documentation="Canonical Discogs web URL for the matched release.",
    ),
    ScriptVariableSpec(
        script_name="_discogs_match_method",
        metadata_key="~discogs_match_method",
        documentation=(
            "How the Discogs release was matched (mb_release_url, mb_master_url, search)."
        ),
    ),
    ScriptVariableSpec(
        script_name="_discogs_genres",
        metadata_key="~discogs_genres",
        documentation="Discogs release genres (multi-value).",
        is_multi_value=True,
    ),
    ScriptVariableSpec(
        script_name="_discogs_styles",
        metadata_key="~discogs_styles",
        documentation="Discogs release styles (multi-value).",
        is_multi_value=True,
    ),
    ScriptVariableSpec(
        script_name="_discogs_country",
        metadata_key="~discogs_country",
        documentation="Discogs release country.",
    ),
    ScriptVariableSpec(
        script_name="_discogs_released",
        metadata_key="~discogs_released",
        documentation="Discogs release date string as formatted on Discogs.",
    ),
    ScriptVariableSpec(
        script_name="_discogs_year",
        metadata_key="~discogs_year",
        documentation="Discogs release year.",
    ),
    ScriptVariableSpec(
        script_name="_discogs_notes",
        metadata_key="~discogs_notes",
        documentation="Discogs release liner/submission notes (plain text).",
    ),
    ScriptVariableSpec(
        script_name="_discogs_labels",
        metadata_key="~discogs_labels",
        documentation="Discogs label names for the release (multi-value).",
        is_multi_value=True,
    ),
    ScriptVariableSpec(
        script_name="_discogs_catnos",
        metadata_key="~discogs_catnos",
        documentation="Discogs catalog numbers for the release (multi-value).",
        is_multi_value=True,
    ),
    ScriptVariableSpec(
        script_name="_discogs_formats",
        metadata_key="~discogs_formats",
        documentation="Discogs format names and descriptions (multi-value).",
        is_multi_value=True,
    ),
    ScriptVariableSpec(
        script_name="_discogs_rating",
        metadata_key="~discogs_rating",
        documentation="Discogs community average rating (1-5 scale).",
    ),
    ScriptVariableSpec(
        script_name="_discogs_votes",
        metadata_key="~discogs_votes",
        documentation="Discogs community rating vote count.",
    ),
    ScriptVariableSpec(
        script_name="_discogs_position",
        metadata_key="~discogs_position",
        documentation="Discogs track position (e.g. '1', 'A1', '1-1').",
    ),
    ScriptVariableSpec(
        script_name="_discogs_producers",
        metadata_key="~discogs_producers",
        documentation=(
            "Resolved Discogs Producer and Co-producer credits for the track (multi-value)."
        ),
        is_multi_value=True,
    ),
)


@final
class PluginConfig:
    """Typed accessor around Picard's `api.plugin_config`."""

    def __init__(self, api: PluginApi) -> None:
        self.api = api

    @classmethod
    def register_with(cls, api: PluginApi) -> None:
        cfg = api.plugin_config
        cfg.register_option(OPT_API_TOKEN, "")
        cfg.register_option(
            OPT_USE_MB_URLS,
            True,
            title=api.tr("config.use_mb_urls", "Use Discogs URL relationships from MusicBrainz"),
            in_profile=True,
        )
        cfg.register_option(
            OPT_ENABLE_SEARCH,
            True,
            title=api.tr("config.enable_search", "Fallback to Discogs API search"),
            in_profile=True,
        )
        cfg.register_option(
            OPT_MIN_SEARCH_SCORE,
            0.65,
            title=api.tr("config.min_search_score", "Minimum Discogs search match score"),
            in_profile=True,
            bounds=(0.0, 1.0),
        )
        cfg.register_option(
            OPT_USE_ANV,
            False,
            title=api.tr("config.use_anv", "Prefer Discogs Artist Name Variation (ANV)"),
            in_profile=True,
        )
        cfg.register_option(
            OPT_EXPOSE_SCRIPT_VARS,
            True,
            title=api.tr("config.expose_script_vars", "Expose %_discogs_*% script variables"),
            in_profile=True,
        )
        cfg.register_option(
            OPT_MAPPINGS,
            default_mappings_as_dicts(),
            title=api.tr("config.mappings", "Discogs metadata tag mappings"),
            in_profile=True,
        )

        cls.sync_script_variables(api)

    @classmethod
    def sync_script_variables(cls, api: PluginApi) -> None:
        api.unregister_all_script_variables()
        if not api.plugin_config[OPT_EXPOSE_SCRIPT_VARS]:
            return
        for spec in SCRIPT_VARIABLES:
            api.register_script_variable(
                spec.script_name,
                documentation=spec.documentation,
                is_multi_value=spec.is_multi_value,
            )

    @property
    def api_token(self) -> str:
        return str(self.api.plugin_config[OPT_API_TOKEN]).strip()

    @api_token.setter
    def api_token(self, value: str) -> None:
        self.api.plugin_config[OPT_API_TOKEN] = value.strip()

    @property
    def use_mb_urls(self) -> bool:
        return bool(self.api.plugin_config[OPT_USE_MB_URLS])

    @use_mb_urls.setter
    def use_mb_urls(self, value: bool) -> None:
        self.api.plugin_config[OPT_USE_MB_URLS] = bool(value)

    @property
    def enable_search(self) -> bool:
        return bool(self.api.plugin_config[OPT_ENABLE_SEARCH])

    @enable_search.setter
    def enable_search(self, value: bool) -> None:
        self.api.plugin_config[OPT_ENABLE_SEARCH] = bool(value)

    @property
    def min_search_score(self) -> float:
        return float(self.api.plugin_config[OPT_MIN_SEARCH_SCORE])

    @min_search_score.setter
    def min_search_score(self, value: float) -> None:
        self.api.plugin_config[OPT_MIN_SEARCH_SCORE] = float(value)

    @property
    def use_anv(self) -> bool:
        return bool(self.api.plugin_config[OPT_USE_ANV])

    @use_anv.setter
    def use_anv(self, value: bool) -> None:
        self.api.plugin_config[OPT_USE_ANV] = bool(value)

    @property
    def expose_script_vars(self) -> bool:
        return bool(self.api.plugin_config[OPT_EXPOSE_SCRIPT_VARS])

    @expose_script_vars.setter
    def expose_script_vars(self, value: bool) -> None:
        self.api.plugin_config[OPT_EXPOSE_SCRIPT_VARS] = bool(value)

    @property
    def mappings(self) -> list[MappingRule]:
        raw = self.api.plugin_config[OPT_MAPPINGS]
        if not isinstance(raw, list):
            return list(DEFAULT_MAPPINGS)
        rules: list[MappingRule] = []
        for item in raw:
            if isinstance(item, Mapping):
                rules.append(MappingRule.from_dict(item))
        return rules

    @mappings.setter
    def mappings(self, rules: list[MappingRule]) -> None:
        self.api.plugin_config[OPT_MAPPINGS] = [r.to_dict() for r in rules]
