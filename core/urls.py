from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("visit/", views.visit, name="visit"),
    path("activities/", views.public_activities, name="public_activities"),
    path("activities/albums/<slug:slug>/", views.public_activity_album, name="public_activity_album"),
    path("activities/collections/", views.public_activity_collection, name="public_activity_collection"),
    path("activities/photos/<int:pk>/", views.public_gallery_photo, name="public_gallery_photo"),
    path("activities/photos/<int:pk>/image/", views.gallery_image, name="gallery_image"),
    path("site/hero-images/<int:pk>/", views.hero_image, name="hero_image"),
    path("portal/", views.portal, name="portal"),
    path("portal/site/hero-images/", views.hero_manager, name="hero_manager"),
    path("portal/site/hero-images/<path:placement>/", views.hero_edit, name="hero_edit"),
    path("portal/site/pages/", views.page_manager, name="page_manager"),
    path("portal/site/pages/<slug:slug>/", views.page_edit, name="page_edit"),
    path("portal/site/daily-verses/", views.daily_verse_list, name="daily_verse_list"),
    path("portal/site/daily-verses/new/", views.daily_verse_edit, name="daily_verse_new"),
    path("portal/site/daily-verses/<int:pk>/edit/", views.daily_verse_edit, name="daily_verse_edit"),
    path("portal/site/daily-verses/<int:pk>/delete/", views.daily_verse_delete, name="daily_verse_delete"),
]
