from django.urls import path

from . import views

app_name = "resources"

urlpatterns = [
    path("", views.resource_list, name="list"),
    path("new/", views.edit, name="new"),
    path("<int:pk>/edit/", views.edit, name="edit"),
    path("<int:pk>/delete/", views.delete, name="delete"),
    path("<int:pk>/download/", views.download, name="download"),
    path("marketplace/", views.marketplace_list, name="marketplace_list"),
    path("marketplace/new/", views.marketplace_edit, name="marketplace_new"),
    path("marketplace/<int:pk>/edit/", views.marketplace_edit, name="marketplace_edit"),
    path("marketplace/<int:pk>/delete/", views.marketplace_delete, name="marketplace_delete"),
]
