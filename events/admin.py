from django.contrib import admin

from .models import Event, SundayAnnouncementDigest


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("title", "start", "ministry", "kind", "repeat", "is_public", "include_in_announcements")
    list_filter = ("kind", "repeat", "is_public", "include_in_announcements", "ministry")
    search_fields = ("title", "location", "description")


@admin.register(SundayAnnouncementDigest)
class SundayAnnouncementDigestAdmin(admin.ModelAdmin):
    list_display = ("sunday_date", "status", "reviewed_by", "emailed_at", "updated_at")
    list_filter = ("status",)
