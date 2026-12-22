from django.conf import settings
from django.db import close_old_connections

from inventory.models import Item

from .fetcher import FetchManager
from .models import MarketSettings


def get_market_settings():
    settings_obj, _created = MarketSettings.objects.get_or_create(pk=1)
    return settings_obj


def _load_items(item_ids=None):
    close_old_connections()
    items = Item.objects.order_by("name")
    if item_ids is not None:
        items = items.filter(id__in=item_ids)
    return [{"id": item.id, "name": item.name, "slug": item.slug} for item in items if item.slug]


def _load_config():
    close_old_connections()
    current = get_market_settings()
    return {
        "interval": current.auto_refresh_interval,
        "rate": current.rate_limit,
        "max_orders": current.max_orders,
    }


manager = FetchManager(
    _load_items,
    _load_config,
    cache_file=settings.CACHE_DIR / "orders.json",
)


def can_afford(price, balances):
    """True if any single source covers the price.

    Standing can't be pooled across syndicates, so balances are never summed.
    Items without a price or without sources are treated as affordable.
    """
    return not price or not balances or max(balances) >= price


def market_rows():
    """Join the stored orders with the current inventory and balances."""
    snapshot = manager.snapshot()
    rows, failures = [], []
    for item in Item.objects.prefetch_related("sources").order_by("name"):
        sources = sorted(item.sources.all(), key=lambda source: source.source_name.lower())
        if item.id in snapshot["failures"]:
            failures.append({
                "item_id": item.id,
                "item": item.name,
                "slug": item.slug,
                "error": snapshot["failures"][item.id],
            })
        stored = snapshot["orders"].get(item.id)
        if not stored:
            continue
        shared = {
            "item_id": item.id,
            "item": item.name,
            "slug": item.slug,
            "category": item.category,
            "owned": item.quantity,
            "price": item.price,
            "sources": [{"name": s.source_name, "balance": s.balance} for s in sources],
            "affordable": can_afford(item.price, [s.balance for s in sources]),
            "fetched_at": stored["at"],
        }
        rows.extend({**order, **shared} for order in stored["orders"])
    return {"version": snapshot["version"], "rows": rows, "failures": failures}
