from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from inventory.models import Item
from wfmarket.utils import InvalidInput, request_data, whole_number

from .catalog import get_catalog
from .fetcher import MIN_INTERVAL
from .services import get_market_settings, manager, market_rows


@require_GET
def index(request):
    current = get_market_settings()
    return render(request, "market/index.html", {
        "config": {
            "alert": current.alert_threshold,
            "high": current.high_alert_threshold,
            "itemCount": Item.objects.count(),
        },
    })


# ── Fetching ─────────────────────────────────────────────────

@require_POST
def start_fetch(request):
    """Manual fetch: cancels the running one and starts over."""
    try:
        data = request_data(request)
        item_ids = data.get("item_ids")
        if item_ids is not None:
            if not isinstance(item_ids, list) or not item_ids:
                raise InvalidInput("item_ids must be a list of item ids.")
            item_ids = [whole_number(item_id, "Item id", 1) for item_id in item_ids]
    except InvalidInput as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse(manager.request_manual(item_ids, clear=data.get("clear") is True), status=202)


@require_GET
def fetch_status(request):
    return JsonResponse(manager.status())


@require_GET
def orders(request):
    return JsonResponse(market_rows())


@require_GET
def catalog(request):
    return JsonResponse({"items": get_catalog()})


# ── Settings ─────────────────────────────────────────────────

FIELDS = ("auto_refresh_interval", "rate_limit", "max_orders", "alert_threshold", "high_alert_threshold")


def _settings_dict(current):
    return {field: getattr(current, field) for field in FIELDS}


@require_GET
def settings_json(request):
    return JsonResponse(_settings_dict(get_market_settings()))


@require_POST
def update_settings(request):
    current = get_market_settings()
    try:
        data = request_data(request)
        values = {
            "auto_refresh_interval": whole_number(data.get("auto_refresh_interval"), "Refresh interval", 0, 86400),
            "rate_limit": whole_number(data.get("rate_limit"), "Requests per second", 1, 10),
            "max_orders": whole_number(data.get("max_orders"), "Orders per item", 1, 500),
            "alert_threshold": whole_number(data.get("alert_threshold"), "Good price", 0),
            "high_alert_threshold": whole_number(data.get("high_alert_threshold"), "Great price", 0),
        }
        for field, value in values.items():
            # Blank clears max_orders (no limit); any other field keeps its value.
            if field in data and (value is not None or field == "max_orders"):
                setattr(current, field, value)
        if 0 < current.auto_refresh_interval < MIN_INTERVAL:
            raise InvalidInput(f"Refresh interval must be at least {MIN_INTERVAL} seconds, or 0 to turn it off.")
        if current.high_alert_threshold < current.alert_threshold:
            raise InvalidInput("Great price can't be lower than good price.")
    except InvalidInput as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    current.save()
    manager.settings_changed()
    return JsonResponse(_settings_dict(current))


@require_GET
def settings_page(request):
    return render(request, "market/settings.html", {
        "settings": get_market_settings(),
        "item_count": Item.objects.count(),
    })
