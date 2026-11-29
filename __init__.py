"""MusicBrainz Picard v3 plugin to fetch metadata and producer credits from Discogs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from picard.plugin3.api import PluginApi

_client: Any = None
_processor: Any = None


def enable(api: PluginApi) -> None:
    """Called when the Discogs Metadata plugin is enabled."""
    global _client, _processor

    if __package__:
        from .src.client import DiscogsClient
        from .src.config import PluginConfig
        from .src.options_page import DiscogsOptionsPage
        from .src.processor import DiscogsMetadataProcessor
    else:
        from src.client import DiscogsClient
        from src.config import PluginConfig
        from src.options_page import DiscogsOptionsPage
        from src.processor import DiscogsMetadataProcessor

    PluginConfig.register_with(api)

    _client = DiscogsClient(api)
    _processor = DiscogsMetadataProcessor(api, _client)

    api.register_album_metadata_processor(_processor.process_album)
    api.register_track_metadata_processor(_processor.process_track)
    api.register_album_post_removal_processor(_processor.on_album_removed)
    api.register_options_page(DiscogsOptionsPage)


def disable() -> None:
    """Clean up cached session state when the plugin is disabled."""
    global _client, _processor

    if _processor is not None:
        _processor.clear()
        _processor = None
    if _client is not None:
        _client.clear_cache()
        _client = None
