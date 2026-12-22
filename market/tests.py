import tempfile
import time
from pathlib import Path
from threading import Lock
from unittest import mock

from django.test import SimpleTestCase, TestCase

from inventory.models import Item
from sources.models import SourceBalance

from . import services
from .fetcher import FetchError, FetchManager


def wait_until(condition, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.005)
    raise AssertionError("Timed out")


class FakeMarket:
    """Stands in for warframe.market and records what overlapped."""

    def __init__(self, delay=0.02):
        self.delay = delay
        self.calls = []
        self.errors = {}  # slug -> list of errors to raise, in order
        self.lock = Lock()
        self.manager = None
        self.jobs_seen = []

    def __call__(self, slug, max_orders=None):
        with self.lock:
            self.calls.append(slug)
            self.jobs_seen.append(self.manager._running.id)
            error = self.errors.get(slug) and self.errors[slug].pop(0)
        time.sleep(self.delay)
        if error:
            raise error
        return [{"id": f"{slug}-1", "platinum": 10}]


class QueueTests(SimpleTestCase):
    def build(self, items=20, delay=0.02, interval=0, cache_file=None, start=True):
        market = FakeMarket(delay)
        rows = [{"id": n, "name": f"Item {n}", "slug": f"item_{n}"} for n in range(items)]
        manager = FetchManager(
            lambda ids: [r for r in rows if ids is None or r["id"] in ids],
            lambda: {"interval": interval, "rate": 100, "max_orders": 5},
            market, cache_file=cache_file, retry_delay=0.01,
        )
        market.manager = manager
        # Keep the startup fetch out of the way; each test asks for its own.
        manager._full_at = time.time()
        if start:
            manager.start()
            self.addCleanup(manager.stop)
        return manager, market

    def idle(self, manager):
        def is_idle():
            status = manager.status()  # one read, so a job can't slip from queued to running in between
            return not status["running"] and not status["queued"]
        wait_until(is_idle)

    def test_auto_fetch_waits_and_only_one_queues(self):
        manager, market = self.build()
        first = manager.request_auto()
        wait_until(lambda: manager.status()["running"])
        second = manager.request_auto()
        self.assertIsNotNone(second)
        self.assertIsNone(manager.request_auto())
        self.assertIsNone(manager.request_auto())
        status = manager.status()
        self.assertEqual(status["running"]["id"], first["id"])
        self.assertEqual(status["queued"]["id"], second["id"])
        self.idle(manager)
        self.assertEqual(len(market.calls), 40)
        # Never interleaved: all of the first, then all of the second.
        self.assertEqual(market.jobs_seen, [first["id"]] * 20 + [second["id"]] * 20)

    def test_manual_fetch_cancels_running_and_replaces_queued(self):
        manager, market = self.build(items=100)
        first = manager.request_auto()
        wait_until(lambda: len(market.calls) > 5)
        queued = manager.request_auto()
        manual = manager.request_manual()
        self.assertEqual(manager.status()["running"]["state"], "cancelling")
        wait_until(lambda: (manager.status()["running"] or {}).get("id") == manual["id"])
        self.assertEqual(manager.status()["last"]["state"], "cancelled")
        self.idle(manager)
        self.assertNotIn(queued["id"], market.jobs_seen)
        self.assertLess(market.jobs_seen.count(first["id"]), 100)
        self.assertEqual(market.jobs_seen.count(manual["id"]), 100)
        self.assertEqual(manager.status()["last"]["state"], "complete")

    def test_cancelled_fetch_does_not_use_up_the_rate_limit(self):
        manager, market = self.build(items=200, delay=0)
        manager._load_config = lambda: {"interval": 0, "rate": 10, "max_orders": 5}
        manager.request_auto()
        wait_until(lambda: len(market.calls) >= 2)
        manual = manager.request_manual()
        # 198 leftover turns at 10 per second would take 20 seconds.
        wait_until(lambda: market.jobs_seen.count(manual["id"]) >= 2, timeout=3)

    def test_clearing_starts_from_an_empty_table(self):
        manager, _market = self.build(items=50, delay=0.05)
        manager.request_manual()
        self.idle(manager)
        manager.request_auto()
        wait_until(lambda: (manager.status()["running"] or {}).get("done", 0) > 5)
        manual = manager.request_manual(clear=True)
        self.assertEqual(manager.snapshot()["orders"], {})
        # Replies to the cancelled fetch are still arriving; none may be stored.
        wait_until(lambda: (manager.status()["running"] or {}).get("id") == manual["id"])
        self.assertLessEqual(len(manager.snapshot()["orders"]), 1)
        self.idle(manager)
        self.assertEqual(len(manager.snapshot()["orders"]), 50)

    def test_repeated_manual_fetches_run_only_the_last(self):
        manager, market = self.build(items=30)
        jobs = [manager.request_manual() for _ in range(5)]
        self.idle(manager)
        self.assertEqual(manager.status()["last"]["id"], jobs[-1]["id"])
        self.assertEqual(market.jobs_seen.count(jobs[-1]["id"]), 30)

    def test_manual_fetch_cancels_during_retry(self):
        manager, market = self.build(items=1)
        manager._retry_delay = 30
        market.errors["item_0"] = [FetchError("busy", attempts=5)]
        manager.request_auto()
        wait_until(lambda: (manager.status()["running"] or {}).get("state") == "retrying")
        manager._limiter._next = 0
        manual = manager.request_manual()
        self.idle(manager)
        self.assertEqual(manager.status()["last"]["id"], manual["id"])
        self.assertEqual(manager.status()["last"]["state"], "complete")

    def test_reading_state_does_not_disturb_a_fetch(self):
        manager, market = self.build()
        job = manager.request_auto()
        while True:
            status = manager.status()
            manager.snapshot()
            if not status["running"] and not status["queued"]:
                break
        self.assertEqual(manager.status()["last"]["id"], job["id"])
        self.assertEqual(len(market.calls), 20)

    def test_failures_keep_old_orders_and_clear_on_success(self):
        manager, market = self.build(items=2)
        manager.request_manual()
        self.idle(manager)
        market.errors["item_1"] = [FetchError("gone")]
        manager.request_manual()
        self.idle(manager)
        self.assertEqual(manager.status()["last"]["failed"], 1)
        snapshot = manager.snapshot()
        self.assertEqual(snapshot["failures"], {1: "gone"})
        self.assertIn(1, snapshot["orders"])
        manager.request_manual([1])
        self.idle(manager)
        self.assertEqual(manager.snapshot()["failures"], {})
        self.assertEqual(market.calls.count("item_0"), 2)

    def test_rate_limited_items_are_retried(self):
        manager, market = self.build(items=3)
        market.errors["item_2"] = [FetchError("slow down", attempts=5)] * 3
        manager.request_manual()
        self.idle(manager)
        self.assertEqual(market.calls.count("item_2"), 4)
        self.assertEqual((manager.status()["last"]["done"], manager.status()["last"]["failed"]), (3, 0))

    def test_worker_survives_a_crash(self):
        manager, _market = self.build(items=2)
        with mock.patch.object(manager, "_load_items", side_effect=RuntimeError), self.assertLogs("market.fetcher", "ERROR"):
            manager.request_manual()
            self.idle(manager)
        self.assertEqual(manager.status()["last"]["state"], "failed")
        manager.request_manual()
        self.idle(manager)
        self.assertEqual(manager.status()["last"]["state"], "complete")

    def test_timer_queues_fetches(self):
        with mock.patch("market.fetcher.MIN_INTERVAL", 0.2):
            manager, market = self.build(items=1, interval=0.1, start=False)
            manager._interval = lambda: 0.2
            manager.start()
            self.addCleanup(manager.stop)
            wait_until(lambda: len(market.calls) >= 2)

    def test_restart_restores_orders(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "orders.json"
            manager, _market = self.build(items=2, cache_file=path)
            manager.request_manual()
            wait_until(path.exists)
            self.idle(manager)
            manager.stop()
            again, market = self.build(items=2, cache_file=path)
            self.assertEqual(set(again.snapshot()["orders"]), {0, 1})
            self.assertEqual(market.calls, [])
            again.stop()


class MarketViewTests(TestCase):
    def setUp(self):
        self.manager = FetchManager(lambda ids: [], lambda: {})
        patches = [mock.patch.object(services, "manager", self.manager), mock.patch("market.views.manager", self.manager)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def post(self, url, data):
        return self.client.post(url, data, content_type="application/json")

    def test_affordability_uses_current_balance_of_a_single_source(self):
        veil = SourceBalance.objects.create(source_name="red veil", balance=15000)
        steel = SourceBalance.objects.create(source_name="steel meridian", balance=15000)
        item = Item.objects.create(name="Blood Forge", category="mod", price=25000)
        item.sources.set([veil, steel])
        self.manager._orders = {item.id: {"at": 1, "orders": [{"id": "a", "platinum": 12}]}}
        self.assertFalse(self.client.get("/api/market/orders").json()["rows"][0]["affordable"])
        self.post(f"/sources/edit/{steel.id}/", {"balance": 25000})
        self.assertTrue(self.client.get("/api/market/orders").json()["rows"][0]["affordable"])

    def test_settings(self):
        url = "/market/settings/update/"
        good = {"auto_refresh_interval": "60", "rate_limit": "2", "max_orders": "", "alert_threshold": "5", "high_alert_threshold": "9"}
        self.assertEqual(self.post(url, good).json()["max_orders"], None)
        self.assertEqual(self.post(url, {**good, "auto_refresh_interval": "0"}).json()["auto_refresh_interval"], 0)
        for bad in ({"auto_refresh_interval": "5"}, {"rate_limit": "0"}, {"alert_threshold": "50"}, {"max_orders": "x"}):
            self.assertEqual(self.post(url, {**good, **bad}).status_code, 400, bad)

    def test_fetch_endpoint(self):
        first = self.post("/api/fetch", {}).json()
        self.assertEqual(self.client.get("/api/fetch/status").json()["queued"]["id"], first["id"])
        self.manager._orders = {1: {"at": 1, "orders": []}}
        self.post("/api/fetch", {})
        self.assertTrue(self.manager.snapshot()["orders"])
        self.post("/api/fetch", {"clear": True})
        self.assertFalse(self.manager.snapshot()["orders"])
        self.assertEqual(self.post("/api/fetch", {"item_ids": "all"}).status_code, 400)
        self.assertEqual(self.client.get("/api/fetch").status_code, 405)

    def test_pages_render(self):
        for url in ("/", "/market/", "/sources/", "/market/settings/page/"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertIn("csrftoken", response.cookies)  # needed for the first save
