"""HTTP client for the menu endpoint: one request at a time, with retries."""

import json
import logging
import random
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from config import ScrapeConfig

log = logging.getLogger(__name__)

# 4xx errors other than these won't fix themselves, so don't retry them.
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class FetchError(RuntimeError):
    """A store's menu couldn't be downloaded."""


class MenuClient:
    def __init__(
        self,
        cfg: ScrapeConfig,
        opener: Callable[..., Any] = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.cfg = cfg
        self._open = opener
        self._sleep = sleep
        self._rng = rng or random.Random()

    def _request(self, store_code: str) -> urllib.request.Request:
        return urllib.request.Request(
            self.cfg.url.format(store_code=store_code),
            headers={
                "User-Agent": self.cfg.user_agent,
                "Accept": "application/json",
                "Referer": self.cfg.referer.format(store_code=store_code),
            },
        )

    def fetch_menu(self, store_code: str) -> dict[str, Any]:
        """Return the parsed JSON for one store, retrying with backoff on errors."""
        last_error: Exception | None = None
        for attempt in range(1, self.cfg.max_attempts + 1):
            try:
                with self._open(self._request(store_code), timeout=self.cfg.timeout_seconds) as r:
                    body = r.read()
                data = json.loads(body)
                if not isinstance(data, dict):
                    raise FetchError(f"store {store_code}: response is not a JSON object")
                return data
            except urllib.error.HTTPError as e:
                last_error = e
                if e.code not in RETRYABLE_STATUS:
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError,
                    json.JSONDecodeError) as e:
                last_error = e

            if attempt < self.cfg.max_attempts:
                wait = self.cfg.backoff_seconds * 2 ** (attempt - 1) + self._rng.uniform(0, 1)
                log.warning("store %s attempt %d failed (%s); retrying in %.1fs",
                            store_code, attempt, last_error, wait)
                self._sleep(wait)

        raise FetchError(f"store {store_code}: {last_error}") from last_error

    def polite_pause(self) -> None:
        """Random wait between stores so we never hammer the server."""
        self._sleep(self._rng.uniform(*self.cfg.delay_seconds))
