from django.urls import path

from . import views


app_name = "market"

urlpatterns = [
    path("market/", views.index, name="index"),
    path("market/settings/", views.settings_json, name="settings_json"),
    path("market/settings/update/", views.update_settings, name="settings_update"),
    path("market/settings/page/", views.settings_page, name="settings_page"),
    path("api/fetch", views.start_fetch, name="fetch"),
    path("api/fetch/status", views.fetch_status, name="fetch_status"),
    path("api/market/orders", views.orders, name="orders"),
    path("api/catalog", views.catalog, name="catalog"),
]
