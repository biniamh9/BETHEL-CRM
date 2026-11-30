import calendar as pycal
import hmac
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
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
from .forms import AnnouncementSubmissionForm, ChildEventRegistrationForm, EventForm
from .models import AnnouncementSubmission, DigestAcknowledgement, Event, SundayAnnouncementDigest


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

    by_day = defaultdict(list)
    for occ in Event.occurrences_between(first, last, qs):
        by_day[occ.date].append({"type": "event", "occ": occ})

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
    })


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
