import calendar as pycal
import hmac
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ministries.models import Activity, Ministry, MinistryInquiry

from accounts.models import User
from .announcements import (
    announcement_occurrences, digest_path, email_digest, email_submission_reminders, next_sunday,
)
from .calendar_exports import calendar_ics, calendar_pdf
from .forms import (
    AnnouncementSubmissionForm, ChildEventRegistrationForm, DirectiveAcknowledgementForm,
    EventForm, EventRSVPForm, LeadershipDirectiveForm,
)
from .models import (
    AnnouncementSubmission, DigestAcknowledgement, DirectiveAcknowledgement, Event, EventRSVP,
    EventConflictResolution, LeadershipDirective, SundayAnnouncementDigest,
)


def _ministry_filter(request):
    slug = request.GET.get("ministry", "")
    if slug == "church":
        return slug, None
    return slug, Ministry.objects.filter(slug=slug).first() if slug else None


def _events_for(request):
    slug, ministry = _ministry_filter(request)
    qs = Event.objects.all()
    if slug == "church":
        qs = qs.filter(ministry=None)
    elif ministry:
        qs = qs.filter(ministry=ministry)
    return qs, slug, ministry


def _calendar_conflicts(occurrences):
    """Return actual time overlaps between different ministry scopes."""
    grouped = defaultdict(list)
    for occurrence in occurrences:
        grouped[occurrence.date].append(occurrence)
    conflicts = []
    for occurrence_date, day_occurrences in grouped.items():
        for index, first in enumerate(day_occurrences):
            for second in day_occurrences[index + 1:]:
                if first.event.pk == second.event.pk or first.event.ministry_id == second.event.ministry_id:
                    continue
                first_end = first.end or first.start + timedelta(hours=1)
                second_end = second.end or second.start + timedelta(hours=1)
                if first.event.all_day:
                    first_start = timezone.make_aware(datetime.combine(occurrence_date, time.min))
                    first_end = timezone.make_aware(datetime.combine(occurrence_date, time.max))
                else:
                    first_start = first.start
                if second.event.all_day:
                    second_start = timezone.make_aware(datetime.combine(occurrence_date, time.min))
                    second_end = timezone.make_aware(datetime.combine(occurrence_date, time.max))
                else:
                    second_start = second.start
                if first_start < second_end and second_start < first_end:
                    event_a, event_b = sorted((first.event, second.event), key=lambda event: event.pk)
                    conflicts.append({
                        "date": occurrence_date, "first": first, "second": second,
                        "event_a": event_a, "event_b": event_b,
                    })
    conflict_dates = {conflict["date"] for conflict in conflicts}
    conflict_event_ids = {
        event.pk for conflict in conflicts for event in (conflict["event_a"], conflict["event_b"])
    }
    resolution_qs = EventConflictResolution.objects.filter(
        Q(occurrence_date__in=conflict_dates) | Q(applies_to_series=True),
        event_a_id__in=conflict_event_ids,
        event_b_id__in=conflict_event_ids,
    ).select_related("resolved_by")
    resolutions = {
        (resolution.event_a_id, resolution.event_b_id, resolution.occurrence_date): resolution
        for resolution in resolution_qs if not resolution.applies_to_series
    }
    series_resolutions = {
        (resolution.event_a_id, resolution.event_b_id): resolution
        for resolution in resolution_qs if resolution.applies_to_series
    }
    for conflict in conflicts:
        pair = (conflict["event_a"].pk, conflict["event_b"].pk)
        conflict["resolution"] = resolutions.get((*pair, conflict["date"])) or series_resolutions.get(pair)
        conflict["resolution_is_series"] = bool(
            conflict["resolution"] and conflict["resolution"].applies_to_series
        )
        conflict["has_recurring_event"] = (
            conflict["event_a"].repeat != Event.Repeat.NONE
            or conflict["event_b"].repeat != Event.Repeat.NONE
        )
    return conflicts


def _calendar_feed_token(user):
    return signing.dumps(
        {"user": user.pk, "credential": user.password[-16:]}, salt="events.calendar-feed", compress=True
    )


@login_required
def month(request, year=None, month=None):
    today = date.today()
    year, month = year or today.year, month or today.month
    if not 1 <= month <= 12:
        return redirect("events:calendar")
    focus = None
    try:
        focus = date.fromisoformat(request.GET.get("focus", ""))
    except ValueError:
        pass
    weeks = pycal.Calendar(firstweekday=6).monthdatescalendar(year, month)  # weeks start on Sunday
    first, last = weeks[0][0], weeks[-1][-1]
    qs, slug, ministry = _events_for(request)

    occurrences = Event.occurrences_between(first, last, qs)
    all_occurrences = Event.occurrences_between(first, last)
    conflicts = _calendar_conflicts(all_occurrences)
    displayed_ids = {occ.event.pk for occ in occurrences}
    conflicts = [
        conflict for conflict in conflicts
        if not slug or conflict["event_a"].pk in displayed_ids or conflict["event_b"].pk in displayed_ids
    ]
    for conflict in conflicts:
        conflict["can_edit_a"] = request.user.can_edit_event(conflict["event_a"])
        conflict["can_edit_b"] = request.user.can_edit_event(conflict["event_b"])
        conflict["can_manage"] = (
            conflict["can_edit_a"] or conflict["can_edit_b"] or request.user.can_manage_announcements
        )
    conflict_keys = {
        (event.pk, conflict["date"])
        for conflict in conflicts if not conflict["resolution"]
        for event in (conflict["event_a"], conflict["event_b"])
    }
    handled_keys = {
        (event.pk, conflict["date"])
        for conflict in conflicts if conflict["resolution"]
        for event in (conflict["event_a"], conflict["event_b"])
    }

    by_day = defaultdict(list)
    for occ in occurrences:
        item = {"type": "event", "occ": occ}
        item["conflict"] = (occ.event.pk, occ.date) in conflict_keys
        item["conflict_handled"] = (occ.event.pk, occ.date) in handled_keys
        by_day[occ.date].append(item)
        # A retreat or conference should occupy every day it runs, not only its
        # first date. Repeating events keep their existing single-day behavior.
        if occ.event.repeat == Event.Repeat.NONE and occ.event.all_day and occ.end:
            current = occ.date + timedelta(days=1)
            final_day = min(occ.end.date(), last)
            while current <= final_day:
                if current >= first:
                    by_day[current].append(item)
                current += timedelta(days=1)

    show_activities = request.GET.get("activities") == "1"
    if show_activities:
        acts = Activity.objects.filter(ministry__in=request.user.visible_ministries(), date__range=(first, last))
        if ministry:
            acts = acts.filter(ministry=ministry)
        elif slug == "church":
            acts = acts.none()
        for a in acts.select_related("ministry"):
            by_day[a.date].append({"type": "activity", "a": a})

    prev_m = date(year, month, 1) - timedelta(days=1)
    next_m = date(year, month, 28) + timedelta(days=7)
    navigation_params = {}
    if slug:
        navigation_params["ministry"] = slug
    if show_activities:
        navigation_params["activities"] = "1"
    keep = urlencode(navigation_params)
    feed_token = _calendar_feed_token(request.user)
    feed_url = request.build_absolute_uri(reverse("events:calendar_feed", args=[feed_token]))
    return render(request, "events/calendar.html", {
        "weeks": [[{"date": d, "items": by_day.get(d, []), "other": d.month != month, "today": d == today,
                    "focused": d == focus}
                   for d in week] for week in weeks],
        "month_start": date(year, month, 1),
        "prev_url": reverse("events:calendar_month", args=[prev_m.year, prev_m.month]) + (f"?{keep}" if keep else ""),
        "next_url": reverse("events:calendar_month", args=[next_m.year, next_m.month]) + (f"?{keep}" if keep else ""),
        "today_url": reverse("events:calendar") + (f"?{keep}" if keep else ""),
        "ministries": Ministry.objects.all(), "slug": slug, "show_activities": show_activities,
        "weekdays": ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
        "kids_2027_url": reverse("events:calendar_month", args=[2027, 1]) + "?ministry=youth-kids-ministry",
        "navigation_params": navigation_params,
        "ics_url": reverse("events:calendar_ics", args=[year, month]) + (f"?{keep}" if keep else ""),
        "pdf_url": reverse("events:calendar_pdf", args=[year, month]) + (f"?{keep}" if keep else ""),
        "calendar_feed_url": feed_url,
        "calendar_webcal_url": feed_url.replace("https://", "webcal://", 1).replace("http://", "webcal://", 1),
        "conflicts": conflicts,
    })


def _calendar_export_data(request, year, month):
    if not 1 <= month <= 12:
        raise Http404
    first = date(year, month, 1)
    last = date(year, month, pycal.monthrange(year, month)[1])
    qs, slug, ministry = _events_for(request)
    occurrences = Event.occurrences_between(first, last, qs)
    scope = ministry.name if ministry else ("Church-wide" if slug == "church" else "All ministries")
    return occurrences, f"Bethel Church Calendar · {scope}"


@login_required
def calendar_download_ics(request, year, month):
    occurrences, title = _calendar_export_data(request, year, month)
    response = HttpResponse(calendar_ics(occurrences, title), content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="bethel-calendar-{year}-{month:02d}.ics"'
    return response


@login_required
def calendar_download_pdf(request, year, month):
    occurrences, title = _calendar_export_data(request, year, month)
    response = HttpResponse(calendar_pdf(year, month, occurrences, title), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="bethel-calendar-{year}-{month:02d}.pdf"'
    return response


def calendar_feed(request, token):
    try:
        payload = signing.loads(token, salt="events.calendar-feed")
        user = get_user_model().objects.get(pk=payload["user"], is_active=True)
    except (signing.BadSignature, KeyError, get_user_model().DoesNotExist):
        raise Http404
    if payload.get("credential") != user.password[-16:]:
        raise Http404
    today = timezone.localdate()
    occurrences = Event.occurrences_between(today - timedelta(days=30), today + timedelta(days=730))
    response = HttpResponse(
        calendar_ics(occurrences, "Bethel Church Calendar"), content_type="text/calendar; charset=utf-8"
    )
    response["Content-Disposition"] = 'inline; filename="bethel-calendar.ics"'
    response["Cache-Control"] = "private, max-age=900"
    return response


@login_required
@require_POST
def calendar_conflict_action(request, year, month, event_a, event_b, occurrence_date):
    first = get_object_or_404(Event, pk=min(event_a, event_b))
    second = get_object_or_404(Event, pk=max(event_a, event_b))
    if not (request.user.can_edit_event(first) or request.user.can_edit_event(second) or request.user.can_manage_announcements):
        raise PermissionDenied
    try:
        conflict_date = date.fromisoformat(occurrence_date)
    except ValueError:
        raise Http404
    action = request.POST.get("action")
    if action == "reopen_series":
        EventConflictResolution.objects.filter(
            event_a=first, event_b=second, applies_to_series=True,
        ).delete()
        messages.info(request, "The recurring-series overlap is active again for review.")
    elif action == "reopen":
        EventConflictResolution.objects.filter(event_a=first, event_b=second, occurrence_date=conflict_date).delete()
        messages.info(request, "The overlap is active again for review.")
    elif action == "allowed_series":
        if first.repeat == Event.Repeat.NONE and second.repeat == Event.Repeat.NONE:
            messages.error(request, "A series approval requires at least one recurring event.")
        else:
            EventConflictResolution.objects.filter(
                event_a=first, event_b=second, applies_to_series=True,
            ).exclude(occurrence_date=conflict_date).delete()
            EventConflictResolution.objects.update_or_create(
                event_a=first, event_b=second, occurrence_date=conflict_date,
                defaults={
                    "status": EventConflictResolution.Status.ALLOWED,
                    "applies_to_series": True,
                    "note": request.POST.get("note", "")[:300],
                    "resolved_by": request.user,
                },
            )
            messages.success(request, "The overlap was approved for the entire recurring series.")
    elif action in {EventConflictResolution.Status.HANDLED, EventConflictResolution.Status.ALLOWED}:
        EventConflictResolution.objects.update_or_create(
            event_a=first, event_b=second, occurrence_date=conflict_date,
            defaults={
                "status": action, "applies_to_series": False,
                "note": request.POST.get("note", "")[:300], "resolved_by": request.user,
            },
        )
        messages.success(request, "The scheduling conflict was updated.")
    params = {key: request.POST[key] for key in ("ministry", "activities") if request.POST.get(key)}
    url = reverse("events:calendar_month", args=[year, month])
    return redirect(url + (f"?{urlencode(params)}" if params else "") + "#calendar-conflicts")


@login_required
def calendar_jump(request):
    raw_date = request.GET.get("date_target", "").strip()
    raw_month = request.GET.get("month_target", "").strip()
    target = None
    try:
        if raw_date:
            target = date.fromisoformat(raw_date)
        elif raw_month:
            target = date.fromisoformat(f"{raw_month}-01")
    except ValueError:
        target = None
    if not target:
        messages.warning(request, "Choose a valid date or month.")
        return redirect("events:calendar")
    params = {}
    if request.GET.get("ministry"):
        params["ministry"] = request.GET["ministry"]
    if request.GET.get("activities") == "1":
        params["activities"] = "1"
    if raw_date:
        params["focus"] = target.isoformat()
    url = reverse("events:calendar_month", args=[target.year, target.month])
    return redirect(url + (f"?{urlencode(params)}" if params else ""))


@login_required
def upcoming(request):
    qs, slug, ministry = _events_for(request)
    days = 30 if request.GET.get("range") == "30" else 90
    today = date.today()
    grouped = defaultdict(list)
    for occ in Event.occurrences_between(today, today + timedelta(days=days), qs):
        occ.can_edit = request.user.can_edit_event(occ.event)
        grouped[occ.date].append(occ)
    return render(request, "events/upcoming.html", {
        "groups": sorted(grouped.items()), "ministries": Ministry.objects.all(), "slug": slug, "days": days,
    })


@login_required
def detail(request, pk):
    event = get_object_or_404(Event.objects.select_related("ministry", "created_by"), pk=pk)
    today = date.today()
    upcoming_dates = event.occurrences(today, today + timedelta(days=120))[:8]
    return render(request, "events/detail.html", {
        "event": event, "upcoming_dates": upcoming_dates, "can_edit": request.user.can_edit_event(event),
        "gcal": event.google_calendar_url(upcoming_dates[0] if upcoming_dates else None),
        "rsvp_count": event.rsvps.exclude(attendance=EventRSVP.Attendance.NOT_GOING).count(),
    })


@login_required
def edit(request, pk=None):
    event = get_object_or_404(Event, pk=pk) if pk else None
    if event and not request.user.can_edit_event(event):
        raise PermissionDenied
    if not event and not request.user.can_create_events:
        raise PermissionDenied
    initial = {}
    if not event:
        if request.GET.get("date"):
            initial["date"] = request.GET["date"]
        if request.GET.get("ministry"):
            initial["ministry"] = Ministry.objects.filter(slug=request.GET["ministry"]).first()
    form = EventForm(request.POST or None, request.FILES or None, instance=event, user=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.save()
        messages.success(request, f"Saved “{obj.title}”.")
        return redirect(obj)
    return render(request, "events/form.html", {"form": form, "event": event})


@login_required
def delete(request, pk):
    event = get_object_or_404(Event, pk=pk)
    if not request.user.can_edit_event(event):
        raise PermissionDenied
    if request.method == "POST":
        event.delete()
        messages.success(request, "Event deleted.")
        return redirect("events:upcoming")
    return redirect(event)


def _require_announcement_manager(request):
    if not request.user.can_manage_announcements:
        raise PermissionDenied


def _can_use_submission_workflow(user):
    return user.can_manage_announcements or user.editable_ministries().exists()


def _missing_submission_ministries(sunday_date):
    return Ministry.objects.filter(is_public=True, leaders__isnull=False).exclude(
        announcement_submissions__target_sunday=sunday_date,
    ).prefetch_related("leaders").distinct()


def _reorder_approved_submission(sunday_date, submission_id, direction):
    approved = list(AnnouncementSubmission.objects.filter(
        target_sunday=sunday_date, status=AnnouncementSubmission.Status.APPROVED,
    ).order_by("display_order", "created_at", "pk"))
    for index, item in enumerate(approved, start=1):
        if item.display_order != index:
            AnnouncementSubmission.objects.filter(pk=item.pk).update(display_order=index)
            item.display_order = index
    current = next((index for index, item in enumerate(approved) if item.pk == submission_id), None)
    offset = -1 if direction == "up" else 1
    if current is None or not 0 <= current + offset < len(approved):
        return False
    neighbor = approved[current + offset]
    item = approved[current]
    item.display_order, neighbor.display_order = neighbor.display_order, item.display_order
    AnnouncementSubmission.objects.filter(pk=item.pk).update(display_order=item.display_order)
    AnnouncementSubmission.objects.filter(pk=neighbor.pk).update(display_order=neighbor.display_order)
    return True


@login_required
def submission_list(request):
    if not _can_use_submission_workflow(request.user):
        raise PermissionDenied
    submissions = AnnouncementSubmission.objects.select_related("ministry", "submitted_by", "reviewed_by")
    if not request.user.can_manage_announcements:
        submissions = submissions.filter(ministry__in=request.user.editable_ministries())
    status = request.GET.get("status", "")
    if status in AnnouncementSubmission.Status.values:
        submissions = submissions.filter(status=status)
    return render(request, "events/submission_list.html", {
        "submissions": submissions[:100], "status_filter": status,
        "pending_count": submissions.filter(status=AnnouncementSubmission.Status.PENDING).count(),
        "can_submit": request.user.editable_ministries().exists(),
    })


@login_required
def submission_edit(request, pk=None):
    submission = get_object_or_404(AnnouncementSubmission.objects.select_related("ministry"), pk=pk) if pk else None
    if submission:
        owns_submission = submission.submitted_by_id == request.user.pk and request.user.can_edit_ministry(submission.ministry)
        if not request.user.can_manage_announcements and not owns_submission:
            raise PermissionDenied
        if submission.status not in [AnnouncementSubmission.Status.PENDING, AnnouncementSubmission.Status.CHANGES]:
            messages.warning(request, "Approved or closed submissions cannot be edited. Create a new submission if something changed.")
            return redirect("events:submission_list")
    elif not request.user.editable_ministries().exists():
        raise PermissionDenied
    form = AnnouncementSubmissionForm(request.POST or None, instance=submission, user=request.user)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not obj.pk:
            obj.submitted_by = request.user
        obj.status = AnnouncementSubmission.Status.PENDING
        obj.reviewer_note = ""
        obj.reviewed_by = None
        obj.reviewed_at = None
        obj.save()
        messages.success(request, "Announcement submitted to the elders for review.")
        return redirect("events:submission_list")
    return render(request, "events/submission_form.html", {"form": form, "submission": submission})


@login_required
@require_POST
def submission_review(request, pk):
    _require_announcement_manager(request)
    submission = get_object_or_404(AnnouncementSubmission, pk=pk)
    decision = request.POST.get("decision")
    statuses = {
        "approve": AnnouncementSubmission.Status.APPROVED,
        "changes": AnnouncementSubmission.Status.CHANGES,
        "reject": AnnouncementSubmission.Status.REJECTED,
    }
    if decision not in statuses:
        raise Http404
    reviewer_note = request.POST.get("reviewer_note", "").strip()
    if decision == "changes" and not reviewer_note:
        messages.warning(request, "Add a note explaining what the ministry leader should change.")
        return redirect("events:submission_list")
    submission.status = statuses[decision]
    submission.reviewer_note = reviewer_note
    submission.reviewed_by = request.user
    submission.reviewed_at = timezone.now()
    submission.save(update_fields=["status", "reviewer_note", "reviewed_by", "reviewed_at", "updated_at"])
    messages.success(request, f"Submission marked {submission.get_status_display().lower()}.")
    return redirect("events:submission_list")


@login_required
def announcements(request, sunday=None):
    _require_announcement_manager(request)
    try:
        sunday_date = date.fromisoformat(sunday) if sunday else next_sunday()
    except ValueError as exc:
        raise Http404 from exc
    if sunday_date.weekday() != 6:
        raise Http404
    digest, _ = SundayAnnouncementDigest.objects.get_or_create(sunday_date=sunday_date)
    if request.method == "POST":
        action = request.POST.get("action", "save")
        if request.POST.get("move_up"):
            action, submission_id = "order_up", request.POST["move_up"]
        elif request.POST.get("move_down"):
            action, submission_id = "order_down", request.POST["move_down"]
        else:
            submission_id = request.POST.get("submission_id", "")
        if action == "deadline":
            raw_deadline = request.POST.get("submission_deadline", "").strip()
            try:
                deadline = datetime.fromisoformat(raw_deadline)
                if timezone.is_naive(deadline):
                    deadline = timezone.make_aware(deadline, timezone.get_current_timezone())
                sunday_start = timezone.make_aware(datetime.combine(sunday_date, time.min), timezone.get_current_timezone())
                if deadline >= sunday_start:
                    raise ValueError
            except (TypeError, ValueError):
                messages.warning(request, "Choose a valid deadline before Sunday.")
            else:
                digest.submission_deadline = deadline
                digest.save(update_fields=["submission_deadline", "updated_at"])
                messages.success(request, "The ministry submission deadline was updated.")
            return redirect(digest_path(digest))
        if action in {"order_up", "order_down"}:
            try:
                submission_id = int(submission_id)
            except ValueError:
                raise Http404
            _reorder_approved_submission(sunday_date, submission_id, action.removeprefix("order_"))
            if digest.status == SundayAnnouncementDigest.Status.READY:
                digest.status = SundayAnnouncementDigest.Status.DRAFT
                digest.reviewed_by = None
                digest.reviewed_at = None
                digest.save(update_fields=["status", "reviewed_by", "reviewed_at", "updated_at"])
                digest.acknowledgements.all().delete()
                messages.warning(request, "The order changed, so the sheet returned to draft for review.")
            return redirect(digest_path(digest))
        if action == "remind":
            missing = _missing_submission_ministries(sunday_date)
            changes = AnnouncementSubmission.objects.filter(
                target_sunday=sunday_date, status=AnnouncementSubmission.Status.CHANGES,
            ).select_related("ministry").prefetch_related("ministry__leaders")
            try:
                sent = email_submission_reminders(
                    digest, missing, changes,
                    request.build_absolute_uri(reverse("events:submission_list")),
                )
            except Exception:
                messages.error(request, "Reminders could not be sent. Check the portal email settings and try again.")
            else:
                messages.success(request, f"Reminder email sent to {sent} ministry leader account{'' if sent == 1 else 's'}.") if sent else messages.warning(request, "No leader with an email address currently needs a reminder.")
            return redirect(digest_path(digest))
        if action == "acknowledge":
            if digest.status != SundayAnnouncementDigest.Status.READY:
                messages.warning(request, "The sheet must be marked ready before elders acknowledge it.")
            else:
                DigestAcknowledgement.objects.get_or_create(digest=digest, elder=request.user)
                messages.success(request, "Your review acknowledgement was recorded.")
            return redirect(digest_path(digest))
        digest.church_updates = request.POST.get("church_updates", "").strip()
        update_fields = ["church_updates", "updated_at"]
        if action == "ready":
            digest.status = SundayAnnouncementDigest.Status.READY
            digest.reviewed_by = request.user
            digest.reviewed_at = timezone.now()
            update_fields += ["status", "reviewed_by", "reviewed_at"]
            digest.acknowledgements.all().delete()
            messages.success(request, "The announcement sheet is ready for Sunday.")
        elif action == "draft":
            digest.status = SundayAnnouncementDigest.Status.DRAFT
            digest.reviewed_by = None
            digest.reviewed_at = None
            update_fields += ["status", "reviewed_by", "reviewed_at"]
            digest.acknowledgements.all().delete()
            messages.success(request, "The announcement sheet is back in draft.")
        elif action == "email":
            digest.save(update_fields=update_fields)
            try:
                sent = email_digest(digest, request.build_absolute_uri(digest_path(digest)))
            except Exception:
                messages.error(request, "Email could not be sent. Check the portal email settings and try again.")
            else:
                if sent:
                    digest.emailed_at = timezone.now()
                    digest.save(update_fields=["emailed_at", "updated_at"])
                    messages.success(request, "The announcement sheet was emailed to active elders and administrators.")
                else:
                    messages.warning(request, "No active elder or administrator has an email address on their account.")
            return redirect(digest_path(digest))
        else:
            if digest.status == SundayAnnouncementDigest.Status.READY:
                digest.status = SundayAnnouncementDigest.Status.DRAFT
                digest.reviewed_by = None
                digest.reviewed_at = None
                digest.acknowledgements.all().delete()
                update_fields += ["status", "reviewed_by", "reviewed_at"]
                messages.warning(request, "Updates were saved and the sheet returned to draft for another review.")
            else:
                messages.success(request, "Church updates saved.")
        digest.save(update_fields=update_fields)
        return redirect(digest_path(digest))
    history = SundayAnnouncementDigest.objects.exclude(pk=digest.pk)[:8]
    all_submissions = list(AnnouncementSubmission.objects.filter(
        target_sunday=sunday_date,
    ).select_related("ministry", "submitted_by", "reviewed_by").order_by("status", "display_order", "created_at"))
    for item in all_submissions:
        item.late_for_digest = item.created_at > digest.effective_submission_deadline
    approved_submissions = AnnouncementSubmission.objects.filter(
        target_sunday=sunday_date, status=AnnouncementSubmission.Status.APPROVED,
    ).select_related("ministry", "submitted_by").order_by("display_order", "created_at", "pk")
    missing_ministries = _missing_submission_ministries(sunday_date)
    elders = User.objects.filter(is_active=True, role__in=[User.Role.ADMIN, User.Role.ELDER]).order_by("first_name", "last_name")
    acknowledgements = {item.elder_id: item for item in digest.acknowledgements.select_related("elder")}
    for elder in elders:
        elder.digest_acknowledgement = acknowledgements.get(elder.pk)
    return render(request, "events/announcements.html", {
        "digest": digest,
        "occurrences": announcement_occurrences(sunday_date),
        "previous_sunday": sunday_date - timedelta(days=7),
        "next_sunday": sunday_date + timedelta(days=7),
        "history": history,
        "approved_submissions": approved_submissions,
        "all_submissions": all_submissions,
        "missing_ministries": missing_ministries,
        "deadline_passed": timezone.now() > digest.effective_submission_deadline,
        "changes_requested_count": sum(item.status == AnnouncementSubmission.Status.CHANGES for item in all_submissions),
        "approved_count": sum(item.status == AnnouncementSubmission.Status.APPROVED for item in all_submissions),
        "elders": elders,
        "has_acknowledged": request.user.pk in acknowledgements,
        "pending_submission_count": AnnouncementSubmission.objects.filter(
            target_sunday=sunday_date, status=AnnouncementSubmission.Status.PENDING,
        ).count(),
    })


def announcement_cron(request):
    secret = settings.CRON_SECRET
    supplied = request.headers.get("Authorization", "").removeprefix("Bearer ")
    if not secret:
        return HttpResponse("CRON_SECRET is not configured", status=503)
    if not supplied or not hmac.compare_digest(secret, supplied):
        return HttpResponse("Unauthorized", status=401)
    sunday_date = next_sunday()
    digest, created = SundayAnnouncementDigest.objects.get_or_create(sunday_date=sunday_date)
    if digest.emailed_at:
        return HttpResponse("Digest already emailed")
    absolute_url = request.build_absolute_uri(digest_path(digest))
    sent = email_digest(digest, absolute_url)
    if sent:
        digest.emailed_at = timezone.now()
        digest.save(update_fields=["emailed_at", "updated_at"])
    return HttpResponse(f"Digest {'created' if created else 'updated'}; email deliveries: {sent}")


def _can_access_leadership_center(user):
    return bool(
        user.can_manage_announcements
        or user.editable_ministries().exists()
        or LeadershipDirective.objects.filter(owner=user).exists()
    )


def _visible_directives(user):
    directives = LeadershipDirective.objects.select_related(
        "owner", "created_by", "published_by"
    ).prefetch_related("affected_ministries", "acknowledgements")
    if user.can_manage_announcements:
        return directives
    return directives.filter(
        Q(status__in=[LeadershipDirective.Status.PUBLISHED, LeadershipDirective.Status.COMPLETED])
        & (
            Q(owner=user) | Q(affected_ministries__leaders=user)
            | Q(affected_ministries__isnull=True)
        )
    ).distinct()


def _is_directive_recipient(user, directive):
    if directive.owner_id == user.pk:
        return True
    ministries = directive.affected_ministries.all()
    if ministries.exists():
        return ministries.filter(leaders=user).exists()
    return user.editable_ministries().exists()


def _directive_recipients(directive):
    ministries = directive.affected_ministries.all()
    recipients = User.objects.filter(is_active=True, led_ministries__isnull=False)
    if ministries.exists():
        recipients = recipients.filter(led_ministries__in=ministries)
    if directive.owner_id:
        recipients = User.objects.filter(Q(pk=directive.owner_id) | Q(pk__in=recipients.values("pk")))
    return recipients.distinct().order_by("first_name", "last_name", "username")


@login_required
def leadership_center(request):
    if not _can_access_leadership_center(request.user):
        raise PermissionDenied
    directives = _visible_directives(request.user)
    status = request.GET.get("status", "")
    kind = request.GET.get("kind", "")
    if status in LeadershipDirective.Status.values:
        directives = directives.filter(status=status)
    else:
        status = ""
    if kind in LeadershipDirective.Kind.values:
        directives = directives.filter(kind=kind)
    else:
        kind = ""
    today = timezone.localdate()
    visible = _visible_directives(request.user)
    if request.user.can_manage_announcements:
        needs_response_count = sum(
            _directive_recipients(item).exclude(
                directive_acknowledgements__directive=item,
            ).count()
            for item in visible.filter(
                status=LeadershipDirective.Status.PUBLISHED, acknowledgement_required=True,
            )
        )
    else:
        needs_response_count = visible.filter(
            status=LeadershipDirective.Status.PUBLISHED, acknowledgement_required=True,
        ).exclude(acknowledgements__user=request.user).count()
    return render(request, "events/leadership_center.html", {
        "directives": directives[:100], "status_filter": status, "kind_filter": kind,
        "statuses": LeadershipDirective.Status.choices, "kinds": LeadershipDirective.Kind.choices,
        "active_count": visible.filter(status=LeadershipDirective.Status.PUBLISHED).count(),
        "draft_count": visible.filter(status=LeadershipDirective.Status.DRAFT).count(),
        "overdue_count": visible.filter(
            status=LeadershipDirective.Status.PUBLISHED, due_date__lt=today,
        ).count(),
        "needs_response_count": needs_response_count,
    })


@login_required
def leadership_directive_edit(request, pk=None):
    _require_announcement_manager(request)
    directive = get_object_or_404(LeadershipDirective, pk=pk) if pk else None
    form = LeadershipDirectiveForm(request.POST or None, instance=directive)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        if not item.pk:
            item.created_by = request.user
        action = request.POST.get("action", "draft")
        if action == "publish":
            item.status = LeadershipDirective.Status.PUBLISHED
            item.published_by = request.user
            item.published_at = timezone.now()
            item.completed_at = None
        else:
            item.status = LeadershipDirective.Status.DRAFT
            item.published_by = None
            item.published_at = None
            item.completed_at = None
        item.save()
        form.save_m2m()
        item.acknowledgements.all().delete()
        if action == "publish":
            messages.success(request, "The leadership item is now active and visible to its recipients.")
        else:
            messages.success(request, "Leadership draft saved. It is not visible to ministry recipients yet.")
        return redirect("events:leadership_detail", pk=item.pk)
    return render(request, "events/leadership_form.html", {"form": form, "directive": directive})


@login_required
def leadership_directive_detail(request, pk):
    if not _can_access_leadership_center(request.user):
        raise PermissionDenied
    directive = get_object_or_404(_visible_directives(request.user), pk=pk)
    acknowledgement = directive.acknowledgements.filter(user=request.user).first()
    can_acknowledge = bool(
        directive.status == LeadershipDirective.Status.PUBLISHED
        and directive.acknowledgement_required
        and _is_directive_recipient(request.user, directive)
    )
    acknowledgement_form = DirectiveAcknowledgementForm(instance=acknowledgement)
    recipients = _directive_recipients(directive)
    acknowledgements = {
        item.user_id: item for item in directive.acknowledgements.select_related("user")
    }
    for recipient in recipients:
        recipient.directive_acknowledgement = acknowledgements.get(recipient.pk)
    return render(request, "events/leadership_detail.html", {
        "directive": directive, "acknowledgement": acknowledgement,
        "acknowledgement_form": acknowledgement_form, "can_acknowledge": can_acknowledge,
        "recipients": recipients, "acknowledgement_count": len(acknowledgements),
    })


@login_required
@require_POST
def leadership_directive_acknowledge(request, pk):
    directive = get_object_or_404(_visible_directives(request.user), pk=pk)
    if (
        directive.status != LeadershipDirective.Status.PUBLISHED
        or not directive.acknowledgement_required
        or not _is_directive_recipient(request.user, directive)
    ):
        raise PermissionDenied
    acknowledgement = directive.acknowledgements.filter(user=request.user).first()
    form = DirectiveAcknowledgementForm(request.POST, instance=acknowledgement)
    if form.is_valid():
        item = form.save(commit=False)
        item.directive = directive
        item.user = request.user
        item.save()
        messages.success(request, "Your response was recorded for leadership.")
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return redirect("events:leadership_detail", pk=directive.pk)


@login_required
@require_POST
def leadership_directive_status(request, pk):
    _require_announcement_manager(request)
    directive = get_object_or_404(LeadershipDirective, pk=pk)
    action = request.POST.get("action")
    if action == "complete":
        directive.status = LeadershipDirective.Status.COMPLETED
        directive.completed_at = timezone.now()
        directive.save(update_fields=["status", "completed_at", "updated_at"])
        messages.success(request, "The leadership item was marked completed.")
    elif action == "archive":
        directive.status = LeadershipDirective.Status.ARCHIVED
        directive.save(update_fields=["status", "updated_at"])
        messages.success(request, "The leadership item was archived.")
    elif action == "reactivate":
        directive.status = LeadershipDirective.Status.PUBLISHED
        directive.completed_at = None
        directive.published_by = request.user
        directive.published_at = timezone.now()
        directive.save(update_fields=[
            "status", "completed_at", "published_by", "published_at", "updated_at",
        ])
        messages.success(request, "The leadership item is active again.")
    return redirect("events:leadership_detail", pk=directive.pk)


def public_events(request):
    today = date.today()
    grouped = defaultdict(list)
    for occ in Event.occurrences_between(today, today + timedelta(days=180), Event.objects.filter(is_public=True)):
        grouped[occ.date].append(occ)
    return render(request, "events/public.html", {"groups": sorted(grouped.items())})


def public_event_detail(request, pk):
    event = get_object_or_404(Event.objects.select_related("ministry"), pk=pk, is_public=True)
    today = date.today()
    occurrences = event.occurrences(today, today + timedelta(days=365))
    occurrence = occurrences[0] if occurrences else None
    banner_url = event.banner_image_url
    return render(request, "events/public_detail.html", {
        "event": event,
        "occurrence": occurrence,
        "gcal": event.google_calendar_url(occurrence),
        "today": today,
        "social_image": request.build_absolute_uri(banner_url) if banner_url else "",
    })


def public_event_registration(request, pk):
    event = get_object_or_404(
        Event.objects.select_related("ministry"), pk=pk, is_public=True,
        repeat=Event.Repeat.NONE, kind=Event.Kind.YOUTH,
    )
    ministry = event.ministry or Ministry.objects.filter(slug="youth-kids-ministry").first()
    if not ministry:
        ministry = Ministry.objects.filter(name__icontains="youth").first()
    if not ministry:
        raise Http404
    form = ChildEventRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
        client = forwarded or request.META.get("REMOTE_ADDR", "unknown")
        throttle_key = f"event-registration:{client}:{event.pk}"
        attempts = cache.get(throttle_key, 0)
        if attempts >= 5:
            form.add_error(None, "Too many submissions. Please wait a few minutes and try again.")
        else:
            cache.set(throttle_key, attempts + 1, 600)
            details = [
                f"Event registration: {event.title}",
                f"Children attending: {form.cleaned_data['children']}",
            ]
            if form.cleaned_data.get("notes"):
                details.append(f"Parent notes: {form.cleaned_data['notes']}")
            MinistryInquiry.objects.create(
                ministry=ministry,
                kind=MinistryInquiry.Kind.JOIN,
                name=form.cleaned_data["parent_name"],
                email=form.cleaned_data["email"],
                phone=form.cleaned_data["phone"],
                area_interest=f"Event registration · {event.title}"[:160],
                message="\n\n".join(details),
            )
            messages.success(request, "Registration received. The Youth & Kids ministry team will follow up with you.")
            return redirect("events:public_detail", pk=event.pk)
    return render(request, "events/public_registration.html", {
        "event": event, "form": form, "ministry": ministry,
    })


def public_event_rsvp(request, pk):
    event = get_object_or_404(
        Event.objects.select_related("ministry"), pk=pk, is_public=True,
        rsvp_enabled=True, repeat=Event.Repeat.NONE,
    )
    if not event.accepting_rsvps:
        messages.info(request, "RSVPs for this event are now closed.")
        return redirect("events:public_detail", pk=event.pk)

    form = EventRSVPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
        client = forwarded or request.META.get("REMOTE_ADDR", "unknown")
        throttle_key = f"event-rsvp:{client}:{event.pk}"
        attempts = cache.get(throttle_key, 0)
        if attempts >= 8:
            form.add_error(None, "Too many submissions. Please wait a few minutes and try again.")
        else:
            cache.set(throttle_key, attempts + 1, 600)
            cleaned = form.cleaned_data
            rsvp, created = EventRSVP.objects.update_or_create(
                event=event, email=cleaned["email"],
                defaults={
                    "name": cleaned["name"].strip(),
                    "phone": cleaned.get("phone", "").strip(),
                    "attendance": cleaned["attendance"],
                    "party_size": cleaned["party_size"],
                    "note": cleaned.get("note", "").strip(),
                },
            )
            if rsvp.attendance == EventRSVP.Attendance.NOT_GOING:
                message = "Your RSVP has been updated. We are sorry you cannot join us."
            else:
                message = "RSVP received. We look forward to welcoming you!" if created else "Your RSVP has been updated."
            messages.success(request, message)
            return redirect("events:public_detail", pk=event.pk)
    return render(request, "events/public_rsvp.html", {"event": event, "form": form})


@login_required
def rsvp_list(request, pk):
    event = get_object_or_404(Event.objects.select_related("ministry"), pk=pk)
    if not request.user.can_edit_event(event):
        raise PermissionDenied
    rsvps = event.rsvps.all()
    going = rsvps.filter(attendance=EventRSVP.Attendance.GOING)
    totals = going.aggregate(people=Sum("party_size"))
    return render(request, "events/rsvp_list.html", {
        "event": event,
        "rsvps": rsvps,
        "going_count": going.count(),
        "maybe_count": rsvps.filter(attendance=EventRSVP.Attendance.MAYBE).count(),
        "people_count": totals["people"] or 0,
    })


def public_event_banner(request, pk):
    event = get_object_or_404(Event.objects.only(
        "banner_blob", "banner_content_type", "banner_filename", "is_public"
    ), pk=pk, is_public=True)
    if not event.banner_blob or event.banner_content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise Http404
    response = HttpResponse(bytes(event.banner_blob), content_type=event.banner_content_type)
    filename = (event.banner_filename or "event-flyer").replace('"', "")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    response["Cache-Control"] = "public, max-age=86400"
    return response
