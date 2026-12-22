"""The list of every item on warframe.market, used to name and identify items."""

import json
import logging
import os
import time
from threading import Lock

import requests
from django.conf import settings

from .fetcher import API_ROOT, USER_AGENT

logger = logging.getLogger(__name__)

MAX_AGE = 24 * 60 * 60
RETRY_AFTER = 60

_lock = Lock()
_items = []
_loaded_at = 0.0
_tried_at = 0.0


def _category(tags):
    if "mod" in tags:
        return "mod"
    if "arcane_enhancement" in tags:
        return "arcane"
    if {"component", "blueprint", "set", "prime"} & set(tags):
        return "part"
    return "misc"


def _cache_file():
    return settings.CACHE_DIR / "catalog.json"


def _download():
    response = requests.get(f"{API_ROOT}/items", headers={"User-Agent": USER_AGENT}, timeout=(5, 30))
    response.raise_for_status()
    items = []
    for entry in response.json()["data"]:
        name = entry.get("i18n", {}).get("en", {}).get("name")
        if name and entry.get("slug"):
            items.append({
                "name": name,
                "slug": entry["slug"],
                "category": _category(entry.get("tags") or []),
            })
    if not items:
        raise ValueError("empty item list")
    return sorted(items, key=lambda item: item["name"])


def get_catalog(force=False):
    """Return the item list, downloading it at most once a day unless forced."""
    global _items, _loaded_at, _tried_at
    with _lock:
        path = _cache_file()
        if not _items and path.exists():
            try:
                _items = json.loads(path.read_text(encoding="utf-8"))
                _loaded_at = path.stat().st_mtime
            except (OSError, ValueError):
                _items = []
        now = time.time()
        stale = now - _loaded_at > MAX_AGE and now - _tried_at > RETRY_AFTER
        if force or stale:
            _tried_at = now
            try:
                _items = _download()
                _loaded_at = now
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix(".tmp")
                temporary.write_text(json.dumps(_items), encoding="utf-8")
                os.replace(temporary, path)
            except (requests.RequestException, ValueError, KeyError, OSError):
                logger.warning("Couldn't refresh the item list", exc_info=True)
                if force:
                    raise
        return _items


def find_by_name(name):
    """Look a name up in the list already in memory; never touches the network."""
    wanted = name.strip().lower()
    return next((item for item in _items if item["name"].lower() == wanted), None)
