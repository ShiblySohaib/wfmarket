from django.urls import path

from . import views


app_name = "inventory"

urlpatterns = [
    path("", views.index, name="index"),
    path("add/", views.add_item, name="add"),
    path("edit/<int:item_id>/", views.edit_item, name="edit"),
    path("quantity/<int:item_id>/", views.set_quantity, name="quantity"),
    path("delete/<int:item_id>/", views.delete_item, name="delete"),
    path("match-names/", views.match_names, name="match_names"),
]
