import requests
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST

from market.catalog import find_by_name, get_catalog
from sources.models import SourceBalance
from wfmarket.utils import InvalidInput, request_data, whole_number

from .models import Item, make_slug

CATEGORIES = ["mod", "arcane", "part", "misc"]


def _item_dict(item):
    return {
        "id": item.id,
        "name": item.name,
        "slug": item.slug or "",
        "category": item.category,
        "quantity": item.quantity,
        "price": item.price,
        "sources": sorted(source.id for source in item.sources.all()),
    }


def _error(message, status=400):
    return JsonResponse({"success": False, "error": message}, status=status)


@require_GET
def index(request):
    items = Item.objects.prefetch_related("sources").order_by("name")
    sources = SourceBalance.objects.order_by("source_name")
    return render(request, "inventory/index.html", {
        "categories": CATEGORIES,
        "sources": sources,
        "data": {
            "items": [_item_dict(item) for item in items],
            "sources": [{"id": s.id, "name": s.source_name, "balance": s.balance} for s in sources],
        },
    })


def _save_item(item, data):
    """Apply the submitted fields to a new or existing item and save it."""
    name = " ".join(str(data.get("name") or "").split())
    if not name:
        raise InvalidInput("Enter the item's name.")
    if len(name) > 100:
        raise InvalidInput("The name can't be longer than 100 characters.")
    if Item.objects.filter(name__iexact=name).exclude(pk=item.pk).exists():
        raise InvalidInput(f"{name} is already in your inventory.")

    category = str(data.get("category") or item.category or "").strip()
    if not category or len(category) > 50:
        raise InvalidInput("Choose a category.")
    quantity = whole_number(data.get("quantity"), "Quantity")
    source_ids = data.getlist("source_ids") if hasattr(data, "getlist") else data.get("source_ids")
    if source_ids is not None:
        if not isinstance(source_ids, list):
            source_ids = [source_ids]
        source_ids = [whole_number(source_id, "Source") for source_id in source_ids]

    if name != item.name or not item.slug:
        match = find_by_name(name)
        item.slug = match["slug"] if match else make_slug(name)
    item.name = name
    item.category = category
    item.quantity = quantity if quantity is not None else (item.quantity if item.pk else 1)
    item.price = whole_number(data.get("price"), "Cost")
    item.save()
    if source_ids is not None:
        item.sources.set(SourceBalance.objects.filter(id__in=source_ids))


@require_POST
def add_item(request):
    item = Item()
    try:
        _save_item(item, request_data(request))
    except InvalidInput as exc:
        return _error(str(exc))
    return JsonResponse({"success": True, "id": item.id, "item": _item_dict(item)})


@require_POST
def edit_item(request, item_id):
    item = get_object_or_404(Item, pk=item_id)
    try:
        _save_item(item, request_data(request))
    except InvalidInput as exc:
        return _error(str(exc))
    return JsonResponse({"success": True, "item": _item_dict(item)})


@require_POST
def set_quantity(request, item_id):
    item = get_object_or_404(Item, pk=item_id)
    try:
        quantity = whole_number(request_data(request).get("quantity"), "Quantity")
        if quantity is None:
            raise InvalidInput("Enter a quantity.")
    except InvalidInput as exc:
        return _error(str(exc))
    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])
    return JsonResponse({"success": True, "item": _item_dict(item)})


@require_POST
def delete_item(request, item_id):
    get_object_or_404(Item, pk=item_id).delete()
    return JsonResponse({"success": True})


@require_POST
def match_names(request):
    """Bring every item's name and market id in line with warframe.market."""
    try:
        catalog = get_catalog(force=True)
    except (requests.RequestException, ValueError, KeyError, OSError):
        return _error("Couldn't download the item list from warframe.market. Try again in a minute.", 502)
    by_slug = {entry["slug"]: entry for entry in catalog}
    by_name = {entry["name"].lower(): entry for entry in catalog}

    updated, unknown = [], []
    items = list(Item.objects.prefetch_related("sources").order_by("name"))
    taken = {item.name.lower(): item.id for item in items}
    for item in items:
        entry = by_name.get(item.name.lower()) or by_slug.get(item.slug)
        if not entry:
            unknown.append(item.name)
            continue
        if (item.name, item.slug) == (entry["name"], entry["slug"]):
            continue
        if taken.get(entry["name"].lower(), item.id) != item.id:
            unknown.append(item.name)  # another item already has the right name
            continue
        taken.pop(item.name.lower(), None)
        taken[entry["name"].lower()] = item.id
        updated.append(item.name)
        item.name, item.slug = entry["name"], entry["slug"]
        item.save()
    return JsonResponse({
        "success": True,
        "updated": updated,
        "unknown": unknown,
        "items": [_item_dict(item) for item in items],
    })
