from datetime import date, timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .models import AnnouncementSubmission, Event, SundayAnnouncementDigest


def next_sunday(day=None):
    day = day or date.today()
    return day + timedelta(days=(6 - day.weekday()) % 7)


def announcement_occurrences(sunday):
    """Calendar items elders should consider for this Sunday and the following 13 days."""
    candidates = Event.objects.filter(include_in_announcements=True)
    occurrences = Event.occurrences_between(sunday, sunday + timedelta(days=13), candidates)
    return [occurrence for occurrence in occurrences if occurrence.event.should_announce_on(sunday)]


def digest_email_body(digest, occurrences, absolute_url=""):
    lines = [
        f"Sunday announcement sheet — {digest.sunday_date:%B %d, %Y}",
        f"Status: {digest.get_status_display()}", "",
    ]
    if digest.church_updates.strip():
        lines.extend(["CHURCH UPDATES", digest.church_updates.strip(), ""])
    lines.append("UPCOMING FROM THE CALENDAR")
    if occurrences:
        for occurrence in occurrences:
            event = occurrence.event
            when = occurrence.start.strftime("%A, %B %d at %I:%M %p") if not event.all_day else occurrence.start.strftime("%A, %B %d (all day)")
            lines.append(f"• {event.title} — {when}")
            if event.location:
                lines.append(f"  {event.location}")
            if event.announcement_summary:
                lines.append(f"  {event.announcement_summary}")
    else:
        lines.append("No calendar announcements are currently selected.")
    submissions = AnnouncementSubmission.objects.filter(
        target_sunday=digest.sunday_date, status=AnnouncementSubmission.Status.APPROVED,
    ).select_related("ministry").order_by("display_order", "created_at", "pk")
    if submissions:
        lines.extend(["", "APPROVED MINISTRY SUBMISSIONS"])
        for submission in submissions:
            lines.append(f"• {submission.title} — {submission.ministry.name} [{submission.get_priority_display()}]")
            lines.append(f"  {submission.message}")
    if absolute_url:
        lines.extend(["", f"Review, edit, and print: {absolute_url}"])
    return "\n".join(lines)


def email_digest(digest, absolute_url=""):
    recipients = list(User.objects.filter(
        is_active=True, role__in=[User.Role.ADMIN, User.Role.ELDER], email__gt="",
    ).values_list("email", flat=True).distinct())
    if not recipients:
        return 0
    occurrences = announcement_occurrences(digest.sunday_date)
    sent = send_mail(
        f"Sunday announcements — {digest.sunday_date:%B %d}",
        digest_email_body(digest, occurrences, absolute_url),
        settings.DEFAULT_FROM_EMAIL,
        recipients,
        fail_silently=False,
    )
    return sent


def email_submission_reminders(digest, ministries, changes, absolute_url=""):
    """Send each ministry leader a private summary of what still needs attention."""
    leaders = {}
    for ministry in ministries:
        for leader in ministry.leaders.filter(is_active=True).exclude(email=""):
            leaders.setdefault(leader.pk, {"user": leader, "missing": [], "changes": []})["missing"].append(ministry)
    for submission in changes:
        for leader in submission.ministry.leaders.filter(is_active=True).exclude(email=""):
            leaders.setdefault(leader.pk, {"user": leader, "missing": [], "changes": []})["changes"].append(submission)
    sent = 0
    for item in leaders.values():
        lines = [
            f"Sunday announcement reminder — {digest.sunday_date:%B %d, %Y}",
            f"Submission deadline: {timezone.localtime(digest.effective_submission_deadline):%A, %B %d at %I:%M %p}", "",
        ]
        if item["missing"]:
            lines.append("NO SUBMISSION RECEIVED")
            lines.extend(f"• {ministry.name}" for ministry in item["missing"])
            lines.append("")
        if item["changes"]:
            lines.append("CHANGES REQUESTED")
            for submission in item["changes"]:
                lines.append(f"• {submission.title} — {submission.reviewer_note or 'Please review the elder feedback.'}")
            lines.append("")
        if absolute_url:
            lines.append(f"Open ministry submissions: {absolute_url}")
        sent += send_mail(
            f"Action needed: Sunday announcements for {digest.sunday_date:%B %d}",
            "\n".join(lines), settings.DEFAULT_FROM_EMAIL, [item["user"].email], fail_silently=False,
        )
    return sent


def digest_path(digest):
    return reverse("events:announcements_date", args=[digest.sunday_date.isoformat()])
