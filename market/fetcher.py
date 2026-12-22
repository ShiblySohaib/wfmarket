"""The market fetch queue.

Everything lives in one process (the ``runserver`` one). The rules:

* Only one fetch runs at a time.
* At most one fetch waits behind it.
* An automatic fetch joins the queue; if one is already waiting it is dropped.
* A manual fetch cancels the running fetch, replaces the waiting one, and starts
  as soon as the requests already on the wire have returned.
* Browsers only read state, so reloading or closing a page changes nothing.

Orders are kept per item. Each item's orders are replaced when that item has been
fetched, so a running, cancelled or partly failed fetch never empties the table.
"""

import json
import logging
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Condition, Event, Lock, Thread

import requests

logger = logging.getLogger(__name__)

API_ROOT = "https://api.warframe.market/v2"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
)
MIN_INTERVAL = 30


class FetchError(Exception):
    def __init__(self, message, attempts=1):
        super().__init__(message)
        self.attempts = attempts  # how many tries this kind of failure deserves


class RateLimiter:
    """Spaces requests evenly. Shared by all fetches, so a restart can't burst."""

    def __init__(self):
        self._lock = Lock()
        self._next = 0.0

    def wait(self, per_second, cancel):
        """Wait for a turn. Returns False if cancelled first."""
        with self._lock:
            # A cancelled fetch must not reserve turns, or the next one waits for them.
            if cancel.is_set():
                return False
            slot = max(time.monotonic(), self._next)
            self._next = slot + 1.0 / per_second
        return not cancel.wait(max(0.0, slot - time.monotonic()))

    def back_off(self, seconds):
        with self._lock:
            self._next = max(self._next, time.monotonic() + seconds)


class Job:
    def __init__(self, kind, item_ids=None):
        self.id = uuid.uuid4().hex
        self.kind = kind  # "manual" or "auto"
        self.item_ids = item_ids
        self.cancel = Event()
        self.state = "queued"
        self.total = 0
        self.done = 0
        self.failed = 0
        self.started_at = None
        self.finished_at = None
        self.error = None

    def as_dict(self):
        return {
            "id": self.id,
            "kind": self.kind,
            "partial": self.item_ids is not None,
            "state": "cancelling" if self.cancel.is_set() and not self.finished_at else self.state,
            "total": self.total,
            "done": self.done,
            "failed": self.failed,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
        }


_session = requests.Session()


def fetch_buy_orders(slug, max_orders=None):
    """Return the best buy orders from players who are in game right now."""
    try:
        response = _session.get(
            f"{API_ROOT}/orders/item/{slug}",
            headers={"User-Agent": USER_AGENT},
            timeout=(5, 10),
        )
    except requests.Timeout:
        raise FetchError("Timed out", attempts=2)
    except requests.RequestException:
        raise FetchError("Couldn't reach warframe.market", attempts=2)

    if response.status_code == 429:
        raise FetchError("Rate limited by warframe.market", attempts=5)
    if response.status_code == 404:
        raise FetchError("Not found on warframe.market")
    if response.status_code >= 500:
        raise FetchError(f"warframe.market error ({response.status_code})", attempts=3)
    if response.status_code != 200:
        raise FetchError(f"Refused by warframe.market ({response.status_code})")

    try:
        orders = response.json().get("data") or []
    except (ValueError, AttributeError):
        raise FetchError("Unreadable reply from warframe.market", attempts=2)

    result = []
    for order in orders:
        user = order.get("user") or {}
        if order.get("type") != "buy" or user.get("status") != "ingame":
            continue
        result.append({
            "id": order.get("id"),
            "buyer": user.get("ingameName") or "Unknown",
            "buyer_slug": user.get("slug") or "",
            "reputation": user.get("reputation") or 0,
            "platinum": order.get("platinum") or 0,
            "quantity": order.get("quantity") or 1,
            "rank": order.get("rank"),
            "subtype": order.get("subtype"),
        })
    result.sort(key=lambda order: order["platinum"], reverse=True)
    return result[:max_orders] if max_orders else result


class FetchManager:
    """Owns the queue, the worker thread, the timer and the stored orders.

    ``load_items(item_ids)`` returns ``[{"id", "name", "slug"}]``.
    ``load_config()`` returns ``{"interval", "rate", "max_orders"}``.
    """

    def __init__(self, load_items, load_config, fetch_orders=fetch_buy_orders,
                 cache_file=None, retry_delay=2.0):
        self._load_items = load_items
        self._load_config = load_config
        self._fetch_orders = fetch_orders
        self._cache_file = Path(cache_file) if cache_file else None
        self._retry_delay = retry_delay
        self._limiter = RateLimiter()

        self._cond = Condition()
        self._running = None
        self._queued = None
        self._last = None
        self._next_at = None
        self._wait = None  # seconds from scheduling to _next_at
        self._timer_reset = False
        self._stopped = False

        self._orders = {}    # item id -> {"at": timestamp, "orders": [...]}
        self._failures = {}  # item id -> message
        self._full_at = None  # when the last complete fetch of everything ended
        self._boot = uuid.uuid4().hex[:8]
        self._version = 0
        self._threads = []

    # ── Public API ───────────────────────────────────────────

    def start(self):
        self._load_cache()
        for target in (self._work, self._schedule):
            thread = Thread(target=target, daemon=True, name=f"fetch-{target.__name__}")
            thread.start()
            self._threads.append(thread)

    def stop(self):
        with self._cond:
            self._stopped = True
            if self._running:
                self._running.cancel.set()
            self._cond.notify_all()
        for thread in self._threads:
            thread.join(timeout=15)

    def request_auto(self):
        """Queue an automatic fetch. Returns None if one is already waiting."""
        with self._cond:
            if self._queued:
                return None
            self._queued = Job("auto")
            self._cond.notify_all()
            return self._queued.as_dict()

    def request_manual(self, item_ids=None, clear=False):
        """Cancel whatever is running or waiting and fetch now.

        ``clear`` empties the stored orders first instead of replacing them item by item.
        """
        with self._cond:
            if clear:
                self._orders, self._failures = {}, {}
                self._version += 1
            if self._running:
                self._running.cancel.set()
            self._queued = Job("manual", item_ids)
            self._timer_reset = True
            self._cond.notify_all()
            return self._queued.as_dict()

    def settings_changed(self):
        with self._cond:
            self._timer_reset = True
            self._cond.notify_all()

    def status(self):
        with self._cond:
            return {
                "running": self._running.as_dict() if self._running else None,
                "queued": self._queued.as_dict() if self._queued else None,
                "last": self._last.as_dict() if self._last else None,
                "updated_at": self._full_at,
                "next_at": self._next_at,
                "wait": self._wait,
                "now": time.time(),
                "version": f"{self._boot}-{self._version}",
            }

    def snapshot(self):
        with self._cond:
            return {
                "version": f"{self._boot}-{self._version}",
                "orders": dict(self._orders),
                "failures": dict(self._failures),
            }

    # ── Timer ────────────────────────────────────────────────

    def _interval(self):
        seconds = int(self._load_config()["interval"] or 0)
        return max(seconds, MIN_INTERVAL) if seconds > 0 else 0

    def _schedule(self):
        # After a quick restart the stored orders may still be fresh enough.
        first = True
        while True:
            # Clear this before reading, so a change made meanwhile isn't missed.
            with self._cond:
                self._timer_reset = False
            try:
                interval = self._interval()
            except Exception:
                logger.exception("Couldn't read the refresh interval")
                interval = 120
            now = time.time()
            if first and self._full_at is None:
                due = now
            elif first and interval:
                due = max(now, min(self._full_at, now) + interval)
            else:
                due = now + interval if interval else None
            first = False

            with self._cond:
                self._next_at = due
                self._wait = due - now if due else None
                while not self._stopped and not self._timer_reset:
                    if due is None:
                        self._cond.wait()
                        continue
                    remaining = due - time.time()
                    if remaining <= 0:
                        break
                    self._cond.wait(remaining)
                if self._stopped:
                    return
                if self._timer_reset:
                    continue
            self.request_auto()

    # ── Worker ───────────────────────────────────────────────

    def _work(self):
        while True:
            with self._cond:
                while not self._queued and not self._stopped:
                    self._cond.wait()
                if self._stopped:
                    return
                job, self._queued = self._queued, None
                job.state = "running"
                job.started_at = time.time()
                self._running = job
            try:
                self._run(job)
                state = "cancelled" if job.cancel.is_set() else "complete"
            except Exception:
                logger.exception("Fetch failed")
                state, job.error = "failed", "The fetch stopped unexpectedly. See the server log."
            with self._cond:
                job.state = state
                job.finished_at = time.time()
                all_failed = job.total and job.failed == job.total
                if state == "complete" and job.item_ids is None and not all_failed:
                    self._full_at = job.finished_at
                self._running = None
                self._last = job
                self._version += 1
                self._cond.notify_all()
            self._save_cache()
            logger.info("Fetch %s: %d/%d done, %d failed", state, job.done, job.total, job.failed)

    def _run(self, job):
        config = self._load_config()
        rate = max(int(config["rate"] or 1), 1)
        items = self._load_items(job.item_ids)
        with self._cond:
            job.total = len(items)
            if job.item_ids is None:
                known = {item["id"] for item in items}
                self._orders = {k: v for k, v in self._orders.items() if k in known}
                self._failures = {k: v for k, v in self._failures.items() if k in known}

        attempt = 1
        while items and not job.cancel.is_set():
            retry = []
            with ThreadPoolExecutor(max_workers=rate) as pool:
                futures = {
                    pool.submit(self._fetch_one, job, item, rate, config["max_orders"]): item
                    for item in items
                }
                for future in as_completed(futures):
                    item = futures[future]
                    try:
                        orders = future.result()
                    except FetchError as exc:
                        if attempt < exc.attempts:
                            retry.append(item)
                        else:
                            self._record_failure(job, item, str(exc))
                    except Exception:
                        logger.exception("Couldn't fetch %s", item["name"])
                        self._record_failure(job, item, "Unexpected error")
                    else:
                        if orders is not None:
                            self._record_orders(job, item, orders)
            items = retry
            if items:
                with self._cond:
                    job.state = "retrying"
                job.cancel.wait(self._retry_delay * attempt)
                attempt += 1

    def _fetch_one(self, job, item, rate, max_orders):
        if not self._limiter.wait(rate, job.cancel):
            return None
        try:
            return self._fetch_orders(item["slug"], max_orders)
        except FetchError as exc:
            if exc.attempts >= 5:
                self._limiter.back_off(self._retry_delay)
            raise

    def _record_orders(self, job, item, orders):
        with self._cond:
            if job.cancel.is_set():
                return  # its late replies must not land in a table that was just cleared
            self._orders[item["id"]] = {"at": time.time(), "orders": orders}
            self._failures.pop(item["id"], None)
            job.done += 1
            self._version += 1

    def _record_failure(self, job, item, message):
        with self._cond:
            if job.cancel.is_set():
                return
            self._failures[item["id"]] = message
            job.done += 1
            job.failed += 1
            self._version += 1

    # ── Cache: lets a server restart show the last orders ────

    def _load_cache(self):
        if not self._cache_file or not self._cache_file.exists():
            return
        try:
            data = json.loads(self._cache_file.read_text(encoding="utf-8"))
            orders = {int(k): v for k, v in data["orders"].items()}
            failures = {int(k): v for k, v in data["failures"].items()}
            full_at = data["full_at"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            logger.warning("Ignoring an unreadable orders cache")
            return
        with self._cond:
            self._orders, self._failures, self._full_at = orders, failures, full_at

    def _save_cache(self):
        if not self._cache_file:
            return
        with self._cond:
            data = {"orders": self._orders, "failures": self._failures, "full_at": self._full_at}
            text = json.dumps(data)
        try:
            self._cache_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._cache_file.with_suffix(".tmp")
            temporary.write_text(text, encoding="utf-8")
            os.replace(temporary, self._cache_file)
        except OSError:
            logger.warning("Couldn't save the orders cache", exc_info=True)
