# Discogs Metadata Plugin for MusicBrainz Picard (v3)

A MusicBrainz Picard v3 plugin (`api = ["3.0"]`) that enriches releases and tracks with metadata from the **Discogs Database API**.

Out of the box, it extracts track-level and release-level **Producer** and **Co-producer** credits (including Discogs track range specifications like `1 to 4, 7` or `A1, B2`) into Picard's standard `producer` tag, while providing a generic configurable mapping engine to import **any** Discogs credit role, company, identifier, or JSON field into any Picard tag.

---

## Features

- **Automatic Track Producer Tagging**: Resolves both track-level `extraartists` and release-level `extraartists` (respecting `tracks` ranges and excluding `Executive-Producer` unless explicitly mapped) into Picard's `producer` tag (`TIPL:producer` in ID3v2.4, `IPLS` in ID3v2.3, `PRODUCER` in Vorbis/FLAC/Opus, `----:com.apple.iTunes:PRODUCER` in MP4, `IPRO` in WAV).
- **Two-Stage Release Matching**:
  1. **Direct MusicBrainz URL Relations**: Uses `discogs` URL relationships on the MusicBrainz Release (`/release/{id}`) or Release Group (`/master/{id}` -> `main_release`).
  2. **Automatic Search Fallback**: Queries `/database/search` sequentially by barcode, catalog number, or artist + album title and scores candidates before accepting a match.
- **Generic Metadata Mapping Table**: Map any Discogs field or credit role to any Picard tag in **Options -> Plugins -> Discogs** with per-rule **Scope** (`Track`, `Album`, `Both`) and **Write Mode** (`Append Unique`, `Only If Empty`, `Overwrite`).
- **Tagger Script Variables (`%_discogs_*%`)**: Populates hidden variables before Picard's Tagger Scripts execute.
- **Picard-Native Networking**: Uses `api.web_service` with `blocking=True` album tasks, Discogs rate-limit throttling, plaintext BBCode stripping (`application/vnd.discogs.v2.plaintext+json`), and session LRU caching.

---

## Installation

Install from the git repository (Picard 3.0+):

```bash
picard-cli plugins install https://github.com/harrybournis/picard-plugin-discogs
picard-cli plugins enable c0e2e70a-71e3-4585-81d4-9ccd9282c2f2
```

Once the plugin is accepted into the Picard plugin registry, it can also be installed from **Options -> Plugins**.

For local development, install from a checkout instead:

```bash
picard-cli plugins install /path/to/picard-plugin-discogs
```

### Recommended Picard Settings

1. In Picard, enable **Options -> Metadata -> Use release relationships** so MusicBrainz responses include Discogs URL relations (`url-rels`).
2. Under **Options -> Plugins -> Discogs**, paste a free Discogs **Personal Access Token** (generated at [discogs.com/settings/developers](https://www.discogs.com/settings/developers)) to raise the Discogs API rate limit from 25 to 60 requests/minute.

---

## Mapping Source Selector Syntax

In the **Metadata Field & Credit Role Mappings** table, the **Discogs Source** column accepts:

- **Credit roles (`role:<Role1[, Role2]>`)**:
  - `role:Producer, Co-producer` *(enabled by default -> `producer`)*
  - `role:Executive-Producer`
  - `role:Mixed By`
  - `role:Mastered By`
  - `role:Written-By`
  - `role:Remix`
- **Company roles (`companies:<EntityTypeName>`)**:
  - `companies:Mastered At`
  - `companies:Recorded At`
  - `companies:Phonographic Copyright (p)`
- **Identifiers (`identifiers:<Type>`)**:
  - `identifiers:Barcode`
- **Track fields (`track.<path>`)**:
  - `track.position`, `track.duration`, `track.title`
- **Release JSON dot-paths (`<path>`)**:
  - `styles`, `genres`, `notes`, `country`, `released`, `year`, `uri`, `id`, `master_id`
  - `labels.name`, `labels.catno`
  - `formats.name`, `formats.descriptions`
  - `community.rating.average`, `community.rating.count`, `community.have`, `community.want`

---

## Exposed Tagger Script Variables

When **Expose `%_discogs_*%` hidden variables for Tagger Scripts** is enabled, the following variables are available in Picard Tagger Scripts:

- `%_discogs_release_id%` — Matched Discogs release ID
- `%_discogs_master_id%` — Associated Discogs master ID
- `%_discogs_url%` — Discogs release web URL
- `%_discogs_match_method%` — `mb_release_url`, `mb_master_url`, or `search`
- `%_discogs_genres%` — Multi-value Discogs genres
- `%_discogs_styles%` — Multi-value Discogs styles
- `%_discogs_country%` — Discogs release country
- `%_discogs_released%` — Discogs release date string
- `%_discogs_year%` — Discogs release year
- `%_discogs_notes%` — Release notes (plain text)
- `%_discogs_labels%` — Multi-value Discogs label names
- `%_discogs_catnos%` — Multi-value catalog numbers
- `%_discogs_formats%` — Multi-value format names and descriptions
- `%_discogs_rating%` — Community average rating (`1`–`5`)
- `%_discogs_votes%` — Community rating count
- `%_discogs_position%` — Track position on Discogs (e.g. `1`, `A1`, `1-1`)
- `%_discogs_producers%` — Multi-value resolved track producers

---

## Development & Testing

Run unit tests and linting with `uv`:

```bash
uv run pytest
uv run ruff check .
```

### Local install while developing

`picard-cli plugins install /path/to/picard-plugin-discogs --reinstall` copies the plugin from **the last git commit**, not uncommitted files. After local edits, commit (or stash and commit) before reinstalling, then restart Picard:

```bash
picard-cli --yes plugins install /path/to/picard-plugin-discogs --reinstall
```

`picard --debug-opts=plugin_development` loads plugins from their source directory when you want to iterate without reinstalling each time (see `AGENTS.md`).
