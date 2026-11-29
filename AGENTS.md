# AGENTS.md

Guidance for AI coding agents working on `picard-plugin-discogs` (a MusicBrainz Picard v3 metadata plugin).

## Commands

```bash
# Run unit & integration tests (isolated .venv, no Qt/Picard required)
uv run pytest -v

# Lint & format (line-length = 100, target Python 3.10+)
uv run ruff check .
uv run ruff format .

# Headless smoke test against system Picard 3 + PyQt6 (when installed at /usr/bin/python3)
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -c '
import tempfile
from pathlib import Path
from PyQt6.QtWidgets import QApplication
from picard.config import setup_config
from picard.tagger import Tagger
from picard.plugin3.plugin import Plugin
from picard.plugin3.api import PluginApi

app = QApplication([])
with tempfile.TemporaryDirectory() as tmp:
    setup_config(app, f"{tmp}/picard.ini")
    root = Path(".").resolve()
    plugin = Plugin(root.parent, "picard-plugin-discogs")
    plugin.local_path = root
    plugin.read_manifest()
    mod = plugin.load_module()
    tagger = type("DummyTagger", (), {"get_plugin_manager": lambda self: None})()
    Tagger._Tagger__instance = tagger
    api = PluginApi(plugin.manifest, tagger, mod, root)
    PluginApi._instances[mod.__name__] = api
    mod.enable(api)
    mod.disable()
'

# Local Picard v3 CLI plugin management (requires a git repo; note plural `plugins`)
picard-cli plugins install /path/to/picard-plugin-discogs
picard-cli plugins update c0e2e70a-71e3-4585-81d4-9ccd9282c2f2
picard --debug-opts=plugin_development
```

## Module Map & Import Boundaries

- `MANIFEST.toml` — Picard v3 plugin manifest (`uuid` must **never** change).
- `__init__.py` — Plugin entry point (`enable(api)`, `disable()`).
- `src/config.py` — Option keys, `MappingRule`, `DEFAULT_MAPPINGS`, `SCRIPT_VARIABLES`, `PluginConfig`.
- `src/extractor.py` — Discogs selector evaluator (`role:...`, `companies:...`, `identifiers:...`, `track.*`, dot-paths), bracket-aware role parser, `tracks` range matcher, and name cleaner.
- `src/matcher.py` — MusicBrainz `release_node` Discogs URL parser, `/database/search` query builder/scorer, tracklist flattener, and MB-to-Discogs track aligner.
- `src/client.py` — `DiscogsClient` wrapping `api.web_service.get_url`, rate limiting (`picard.webservice.ratecontrol`), and bounded LRU cache.
- `src/processor.py` — `DiscogsMetadataProcessor` (`process_album`, `process_track`, `on_album_removed`) plus pure write-mode and script-variable functions.
- `src/options_page.py` — PyQt6 `DiscogsOptionsPage(OptionsPage)`.

### Strict Import Rules

1. **Keep core logic Qt/Picard-free at runtime**: `src/config.py`, `src/extractor.py`, `src/matcher.py`, `src/client.py` (except lazy `ratecontrol` import), and pure helpers in `src/processor.py` must guard `picard.*` imports behind `if TYPE_CHECKING:`. This keeps `uv run pytest` fast and independent of system PyQt6/Picard packages.
2. **Defer relative imports inside `__init__.py:enable()`**:
   - Pytest's root collector imports root `__init__.py` with `__package__ == ""`, which breaks top-level `from .src...` imports.
   - Picard loads `__init__.py` via `importlib.util.spec_from_file_location("picard.plugins.<id>", ...)`. Importing `.src.*` inside `enable(api)` keeps all submodules under `picard.plugins.<id>.src.*`, which is **required** for `PluginApi.get_api()` call-stack inspection inside `OptionsPage` subclasses.

## Picard v3 Lifecycle & API Gotchas

These behaviors were verified directly against Picard 3.0.5's source code (where upstream docs occasionally differ):

1. **Album-to-Track Execution Order & Task Chaining**:
   - `album_metadata_processor` runs **before** `Album._load_tracks()` and **before** Tagger Scripts.
   - `api.add_album_task(..., blocking=True, timeout=15.0)` registers a `TaskType.CRITICAL` task that holds back `_load_tracks()` until `api.complete_album_task(album, task_id)` runs.
   - **Chaining rule**: When one async callback schedules another request (e.g. `fetch_master` -> `fetch_release`, or `search_0` -> `search_1` -> `fetch_release`), you **must** call `api.add_album_task(..., blocking=True)` for the next step **before** `finally: api.complete_album_task(...)` completes the current step. Otherwise `album.try_finalize_loading()` sees zero pending critical tasks and finalizes the album early.
2. **Album Metadata Copies to Tracks**:
   - During `_load_tracks()`, Picard copies `album._new_metadata` onto every track's `Metadata`.
   - Never write track-specific credits to album `Metadata`. Rules with `Scope.TRACK` apply only in `process_track`; album-level `role:...` extraction (`track=None`) must filter to `tracks == ""` (release-wide credits only).
3. **`api.web_service.get_url` Handler Signature**:
   - Always takes **3 arguments**: `handler(data, reply, error)` (some Picard migration docs erroneously show 2).
   - `get_url` defaults to `parse_response_type="json"`, so `data` is already a parsed `dict` (unless an error occurred).
   - Passing `headers={"Accept": "application/vnd.discogs.v2.plaintext+json", ...}` overrides `Accept` while keeping Picard's JSON response parser active.
4. **`api.plugin_config` (`ProfileConfigSection`)**:
   - Does **not** implement `.get(key, default)` in Picard 3.0.5. Always register defaults via `api.plugin_config.register_option(key, default, ...)` and read via `api.plugin_config[key]`.
5. **Protecting Credentials from "Restore Defaults"**:
   - On `DiscogsOptionsPage.OPTIONS`, adding `"restore": True` to any entry switches Picard into explicit-restore mode so only flagged options are reset. Keep `OPT_API_TOKEN` **out** of `OPTIONS` (or `"restore": False`) so clicking *Restore Defaults* never wipes the user's API token.
6. **Hidden Variables (`_` vs `~`)**:
   - Register script variables with a leading underscore: `api.register_script_variable("_discogs_foo", ...)`.
   - Write them to `Metadata` with a leading tilde: `metadata["~discogs_foo"] = ...` (Picard maps `%_foo%` in Tagger Scripts to `~foo` in `Metadata` and omits `~` tags when saving audio files).
7. **`MANIFEST.toml` Markdown Validation**:
   - Picard's `validator.py` rejects any `<...>` substring (`r'<[^>]+>'`) in `long_description` as forbidden HTML—even inside backticks. Never use angle-bracket placeholders like `<Role>` in `MANIFEST.toml`.

## Discogs Data & Domain Conventions

- **Headers & Rate Limits**: Discogs requires a non-empty `User-Agent`. Authenticated requests (`Authorization: Discogs token=<token>`) allow 60 req/min (`1050ms` delay in `ratecontrol`); unauthenticated requests allow 25 req/min (`2500ms` delay). Monitor `X-Discogs-Ratelimit-Remaining` to back off when `<= 3`.
- **Plaintext Media Type**: Request `application/vnd.discogs.v2.plaintext+json` so Discogs strips BBCode links (`[a=...]`, `[l=...]`, `[url=...]`) from `notes`.
- **Name Sanitization**: Strip Discogs homonym suffixes `\s+\(\d+\)$` (e.g. `"Metro Boomin (2)"` -> `"Metro Boomin"`) from canonical `name` fields on artists, labels, and companies, but **never** strip them from `anv` (Artist Name Variation). Filter out literal `"none"` values on `labels.catno`.
- **Role & Track Range Parsing**:
  - Split `extraartists[i]["role"]` on commas **outside** `[...]` brackets (`"Producer [Tracks 1, 2], Written-By"` -> `"Producer"` + `"Written-By"`).
  - Do **not** match `"Executive-Producer"` or `"Producer [Executive...]"` against `role:Producer` unless `"executive-producer"` is explicitly requested.
  - On multi-disc releases where track positions contain hyphens (`"1-1"`, `"1-3"`), treat `"1-3"` in `tracks` as Disc 1 Track 3—only treat `N-M` as a numeric range when track positions do not use `disc-track` hyphens (Discogs ranges use `"to"`, e.g. `"1-1 to 1-3"`).
- **Adding New Script Variables**: Add the `ScriptVariableSpec` in `src/config.py:SCRIPT_VARIABLES`, populate the corresponding `~discogs_*` key in `src/processor.py` (`populate_album_script_variables` or `populate_track_script_variables`), document it in `README.md`, and cover it in `tests/test_mapping.py`.
