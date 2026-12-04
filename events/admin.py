from django.contrib import admin

from .models import AnnouncementSubmission, DigestAcknowledgement, Event, EventRSVP, SundayAnnouncementDigest


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("title", "start", "ministry", "kind", "repeat", "is_public", "rsvp_enabled", "include_in_announcements")
    list_filter = ("kind", "repeat", "is_public", "rsvp_enabled", "include_in_announcements", "ministry")
    search_fields = ("title", "location", "description")


@admin.register(EventRSVP)
class EventRSVPAdmin(admin.ModelAdmin):
    list_display = ("name", "event", "attendance", "party_size", "email", "updated_at")
    list_filter = ("attendance", "event")
    search_fields = ("name", "email", "phone", "event__title")


@admin.register(SundayAnnouncementDigest)
class SundayAnnouncementDigestAdmin(admin.ModelAdmin):
    list_display = ("sunday_date", "status", "submission_deadline", "reviewed_by", "emailed_at", "updated_at")
    list_filter = ("status",)


@admin.register(AnnouncementSubmission)
class AnnouncementSubmissionAdmin(admin.ModelAdmin):
    list_display = ("title", "ministry", "target_sunday", "priority", "display_order", "status", "submitted_by", "reviewed_by")
    list_filter = ("status", "priority", "target_sunday", "ministry")
    search_fields = ("title", "message", "reviewer_note")


@admin.register(DigestAcknowledgement)
class DigestAcknowledgementAdmin(admin.ModelAdmin):
    list_display = ("digest", "elder", "acknowledged_at")
