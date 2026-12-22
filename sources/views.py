from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from wfmarket.utils import InvalidInput, request_data, whole_number

from .models import SourceBalance


def _source_dict(source):
    prices = [item.price or 0 for item in source.items.all()]
    return {
        "id": source.id,
        "source_name": source.source_name,
        "balance": source.balance,
        "items": len(prices),
        "affordable": sum(price <= source.balance for price in prices),
    }


@require_GET
def index(request):
    sources = SourceBalance.objects.prefetch_related("items").order_by("source_name")
    return render(request, "sources/index.html", {"data": [_source_dict(source) for source in sources]})


def _save_source(source, data):
    name = " ".join(str(data.get("source_name", data.get("source", source.source_name)) or "").split())
    if not name:
        raise InvalidInput("Enter the source's name.")
    if len(name) > 100:
        raise InvalidInput("The name can't be longer than 100 characters.")
    if SourceBalance.objects.filter(source_name__iexact=name).exclude(pk=source.pk).exists():
        raise InvalidInput(f"You already have a source called {name}.")
    balance = whole_number(data.get("balance"), "Balance")
    source.source_name = name
    if balance is not None:
        source.balance = balance
    source.save()


@require_POST
def add_source(request):
    source = SourceBalance()
    try:
        _save_source(source, request_data(request))
    except InvalidInput as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse(_source_dict(source))


@require_POST
def edit_source(request, source_id):
    source = get_object_or_404(SourceBalance, pk=source_id)
    try:
        _save_source(source, request_data(request))
    except InvalidInput as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse(_source_dict(source))


@require_http_methods(["DELETE"])
def delete_source(request, source_id):
    get_object_or_404(SourceBalance, pk=source_id).delete()
    return JsonResponse({"success": True})
