"""Discogs Database API HTTP client built on Picard's `WebService`."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from .config import PluginConfig

if TYPE_CHECKING:
    from picard.plugin3.api import PluginApi
    from picard.webservice import PendingRequest

DISCOGS_API_BASE = "https://api.discogs.com"
DISCOGS_HOSTKEY = ("api.discogs.com", 443)
DISCOGS_ACCEPT_HEADER = "application/vnd.discogs.v2.plaintext+json"

AUTH_MIN_DELAY_MS = 1050
UNAUTH_MIN_DELAY_MS = 2500
THROTTLED_MIN_DELAY_MS = 4000

JsonCallback = Callable[[dict[str, Any] | None, Any], None]


def configure_discogs_rate_limit(has_token: bool, delay_override_ms: int | None = None) -> None:
    """Configure Picard `ratecontrol` minimum delay for `api.discogs.com`."""
    try:
        from picard.webservice import ratecontrol
    except ImportError:
        return

    if delay_override_ms is not None:
        delay = delay_override_ms
    else:
        delay = AUTH_MIN_DELAY_MS if has_token else UNAUTH_MIN_DELAY_MS
    ratecontrol.set_minimum_delay(DISCOGS_HOSTKEY, delay)


class _LRUCache:
    """Bounded in-memory LRU cache for Discogs JSON responses."""

    def __init__(self, maxsize: int = 256) -> None:
        self._maxsize = maxsize
        self._data: OrderedDict[tuple[str, int], dict[str, Any]] = OrderedDict()

    def get(self, key: tuple[str, int]) -> dict[str, Any] | None:
        val = self._data.get(key)
        if val is not None:
            self._data.move_to_end(key)
        return val

    def put(self, key: tuple[str, int], value: dict[str, Any]) -> None:
        self._data[key] = value
        self._data.move_to_end(key)
        while len(self._data) > self._maxsize:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()


class DiscogsClient:
    """Asynchronous Discogs API v2 client using Picard's `api.web_service`."""

    def __init__(self, api: PluginApi, max_cache_entries: int = 256) -> None:
        self.api = api
        self.config = PluginConfig(api)
        self._cache = _LRUCache(maxsize=max_cache_entries)
        self.refresh_rate_limit()

    def refresh_rate_limit(self) -> None:
        configure_discogs_rate_limit(has_token=bool(self.config.api_token))

    def clear_cache(self) -> None:
        self._cache.clear()

    def get_cached(self, entity_type: str, discogs_id: int) -> dict[str, Any] | None:
        return self._cache.get((entity_type, discogs_id))

    def _build_headers(self) -> dict[str, str]:
        version = self.api.get_plugin_version()
        if not version or version == "Unknown":
            version = "1.0.0"
        headers = {
            "Accept": DISCOGS_ACCEPT_HEADER,
            "User-Agent": f"MusicBrainzPicardDiscogsPlugin/{version}",
        }
        token = self.config.api_token
        if token:
            headers["Authorization"] = f"Discogs token={token}"
        return headers

    def _inspect_rate_headers(self, reply: Any) -> None:
        if reply is None or not hasattr(reply, "rawHeader"):
            return
        try:
            raw_rem = (
                bytes(reply.rawHeader(b"X-Discogs-Ratelimit-Remaining"))
                .decode("ascii", errors="ignore")
                .strip()
            )
            if raw_rem.isdigit():
                remaining = int(raw_rem)
                if remaining <= 3:
                    configure_discogs_rate_limit(
                        has_token=bool(self.config.api_token),
                        delay_override_ms=THROTTLED_MIN_DELAY_MS,
                    )
                elif remaining >= 10:
                    self.refresh_rate_limit()
        except Exception:
            pass

    def _request_json(
        self,
        path: str,
        params: Mapping[str, Any] | None,
        callback: JsonCallback,
    ) -> PendingRequest:
        url = f"{DISCOGS_API_BASE}{path}"
        if params:
            clean_params = {k: str(v) for k, v in params.items() if v is not None and str(v) != ""}
            if clean_params:
                url = f"{url}?{urlencode(clean_params)}"

        def _handler(data: Any, reply: Any, error: Any) -> None:
            self._inspect_rate_headers(reply)
            if error:
                callback(None, error)
                return
            if not isinstance(data, dict):
                err = ValueError(f"Unexpected Discogs payload type: {type(data).__name__}")
                callback(None, err)
                return
            callback(data, None)

        return self.api.web_service.get_url(
            url=url,
            headers=self._build_headers(),
            parse_response_type="json",
            handler=_handler,
        )

    def fetch_release(self, release_id: int, callback: JsonCallback) -> PendingRequest:
        """Fetch `/releases/{release_id}` and store in LRU cache on success."""

        def _on_done(data: dict[str, Any] | None, error: Any) -> None:
            if data is not None and not error:
                self._cache.put(("release", release_id), data)
            callback(data, error)

        return self._request_json(f"/releases/{release_id}", None, _on_done)

    def fetch_master(self, master_id: int, callback: JsonCallback) -> PendingRequest:
        """Fetch `/masters/{master_id}` and store in LRU cache on success."""

        def _on_done(data: dict[str, Any] | None, error: Any) -> None:
            if data is not None and not error:
                self._cache.put(("master", master_id), data)
            callback(data, error)

        return self._request_json(f"/masters/{master_id}", None, _on_done)

    def search_releases(
        self,
        query_params: Mapping[str, str],
        callback: JsonCallback,
        per_page: int = 10,
    ) -> PendingRequest:
        """Query `/database/search` with `per_page` results."""
        params = dict(query_params)
        params.setdefault("type", "release")
        params.setdefault("per_page", str(per_page))
        return self._request_json("/database/search", params, callback)
