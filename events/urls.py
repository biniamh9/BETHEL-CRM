from django.urls import path

from . import views

app_name = "events"

urlpatterns = [
    path("portal/calendar/", views.month, name="calendar"),
    path("portal/calendar/<int:year>/<int:month>/", views.month, name="calendar_month"),
    path("portal/calendar/jump/", views.calendar_jump, name="calendar_jump"),
    path("portal/calendar/<int:year>/<int:month>/download.ics", views.calendar_download_ics, name="calendar_ics"),
    path("portal/calendar/<int:year>/<int:month>/download.pdf", views.calendar_download_pdf, name="calendar_pdf"),
    path("calendar/feed/<str:token>.ics", views.calendar_feed, name="calendar_feed"),
    path("portal/calendar/<int:year>/<int:month>/conflicts/<int:event_a>/<int:event_b>/<str:occurrence_date>/", views.calendar_conflict_action, name="calendar_conflict_action"),
    path("portal/events/", views.upcoming, name="upcoming"),
    path("portal/events/new/", views.edit, name="new"),
    path("portal/events/<int:pk>/", views.detail, name="detail"),
    path("portal/events/<int:pk>/edit/", views.edit, name="edit"),
    path("portal/events/<int:pk>/rsvps/", views.rsvp_list, name="rsvp_list"),
    path("portal/events/<int:pk>/delete/", views.delete, name="delete"),
    path("portal/announcements/", views.announcements, name="announcements"),
    path("portal/announcements/<str:sunday>/", views.announcements, name="announcements_date"),
    path("portal/announcement-submissions/", views.submission_list, name="submission_list"),
    path("portal/announcement-submissions/new/", views.submission_edit, name="submission_new"),
    path("portal/announcement-submissions/<int:pk>/edit/", views.submission_edit, name="submission_edit"),
    path("portal/announcement-submissions/<int:pk>/review/", views.submission_review, name="submission_review"),
    path("portal/leadership/", views.leadership_center, name="leadership_center"),
    path("portal/leadership/new/", views.leadership_directive_edit, name="leadership_new"),
    path("portal/leadership/<int:pk>/", views.leadership_directive_detail, name="leadership_detail"),
    path("portal/leadership/<int:pk>/edit/", views.leadership_directive_edit, name="leadership_edit"),
    path("portal/leadership/<int:pk>/acknowledge/", views.leadership_directive_acknowledge, name="leadership_acknowledge"),
    path("portal/leadership/<int:pk>/status/", views.leadership_directive_status, name="leadership_status"),
    path("api/cron/sunday-announcements/", views.announcement_cron, name="announcement_cron"),
    path("events/", views.public_events, name="public"),
    path("events/<int:pk>/", views.public_event_detail, name="public_detail"),
    path("events/<int:pk>/register/", views.public_event_registration, name="public_register"),
    path("events/<int:pk>/rsvp/", views.public_event_rsvp, name="public_rsvp"),
    path("events/<int:pk>/banner/", views.public_event_banner, name="public_banner"),
]
