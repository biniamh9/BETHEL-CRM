import calendar as pycal
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone


@dataclass
class Occurrence:
    """One date on which an event happens (repeating events have many)."""

    event: "Event"
    start: datetime
    end: datetime | None

    @property
    def date(self):
        return self.start.date()

    @property
    def google_url(self):
        return self.event.google_calendar_url(self)


class Event(models.Model):
    URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
    class Kind(models.TextChoices):
        SERVICE = "service", "Worship service"
        PRAYER = "prayer", "Prayer"
        BIBLE = "bible", "Bible study"
        REHEARSAL = "rehearsal", "Rehearsal"
        YOUTH = "youth", "Youth & kids"
        MEETING = "meeting", "Meeting"
        FELLOWSHIP = "fellowship", "Fellowship"
        OUTREACH = "outreach", "Outreach"
        CONFERENCE = "conference", "Conference / retreat"
        FUNDRAISER = "fundraiser", "Fundraiser"
        HOLIDAY = "holiday", "Holiday / special day"
        OTHER = "other", "Other"

    class Repeat(models.TextChoices):
        NONE = "none", "Does not repeat"
        WEEKLY = "weekly", "Every week"
        BIWEEKLY = "biweekly", "Every 2 weeks"
        MONTHLY = "monthly", "Every month (same date)"
        FIRST_SATURDAY = "first_sat", "First Saturday of every month"
        SECOND_SATURDAY = "second_sat", "Second Saturday of every month"
        THIRD_SATURDAY = "third_sat", "Third Saturday of every month"
        LAST_SATURDAY = "last_sat", "Last Saturday of every month"
        MONTHLY_WEEKDAY = "month_day", "Every month (chosen weekday)"

    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    class MonthlyWeek(models.TextChoices):
        FIRST = "first", "First"
        SECOND = "second", "Second"
        THIRD = "third", "Third"
        FOURTH = "fourth", "Fourth"
        LAST = "last", "Last"

    title = models.CharField(max_length=150)
    kind = models.CharField("Type", max_length=12, choices=Kind.choices, default=Kind.MEETING)
    ministry = models.ForeignKey(
        "ministries.Ministry", null=True, blank=True, on_delete=models.CASCADE, related_name="events",
        help_text="Leave empty for a church-wide event.",
    )
    start = models.DateTimeField()
    end = models.DateTimeField(null=True, blank=True)
    all_day = models.BooleanField(default=False)
    location = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    program_schedule = models.TextField(
        "Program itinerary", blank=True,
        help_text="One item per line: time | program | responsible team or person.",
    )
    livestream_url = models.URLField(
        "YouTube or livestream link",
        blank=True,
        help_text="Paste the full YouTube Live or other livestream URL. Visitors will see a Watch livestream button.",
    )
    meeting_url = models.URLField(
        "Zoom or online meeting link",
        blank=True,
        help_text="Paste the full Zoom or online meeting URL. Visitors will see a Join online button.",
    )
    banner = models.FileField(
        upload_to="events/%Y/%m/", blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
        help_text="Event flyer or landscape banner (JPG, PNG, or WebP).",
    )
    banner_url = models.URLField(
        blank=True, help_text="Alternatively, link to an approved externally hosted flyer image.",
    )
    banner_blob = models.BinaryField(blank=True, null=True, editable=False)
    banner_content_type = models.CharField(max_length=30, blank=True, editable=False)
    banner_filename = models.CharField(max_length=180, blank=True, editable=False)
    repeat = models.CharField(max_length=10, choices=Repeat.choices, default=Repeat.NONE)
    repeat_weekday = models.PositiveSmallIntegerField(
        "Day of week", choices=Weekday.choices, null=True, blank=True,
        help_text="Choose a day for weekly or monthly-by-weekday schedules.",
    )
    repeat_monthly_week = models.CharField(
        "Week of month", max_length=6, choices=MonthlyWeek.choices, blank=True,
        help_text="For monthly-by-weekday schedules, choose first, second, third, fourth, or last.",
    )
    repeat_until = models.DateField(null=True, blank=True, help_text="Last date it repeats. Leave empty to repeat indefinitely.")
    is_public = models.BooleanField("Show on the public website", default=False, help_text="Visitors will see it on the Events page and home page.")
    rsvp_enabled = models.BooleanField(
        "Accept public RSVPs", default=False,
        help_text="Adds an RSVP button to this event. Best for one-time events such as Christmas Night.",
    )
    rsvp_deadline = models.DateField(
        null=True, blank=True,
        help_text="Optional. RSVPs close after this date. Leave empty to close when the event begins.",
    )
    include_in_announcements = models.BooleanField(
        "Include in Sunday announcements", default=True,
        help_text="Adds this event to the elders’ weekly announcement sheet while it is upcoming.",
    )
    announcement_text = models.TextField(
        blank=True, help_text="Optional short wording for the elder to read. The event description is used when blank.",
    )
    announcement_start = models.DateField(
        null=True, blank=True,
        help_text="Optional. Do not show this event on announcement sheets before this date.",
    )
    announcement_end = models.DateField(
        null=True, blank=True,
        help_text="Optional. Stop including this event after this date.",
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start"]

    def __str__(self):
        return self.title

    def _description_urls(self):
        """Return clean HTTP(S) links pasted into legacy event descriptions."""
        return [url.rstrip(".,;)") for url in self.URL_PATTERN.findall(self.description or "")]

    @property
    def meeting_link(self):
        if self.meeting_url:
            return self.meeting_url
        meeting_hosts = ("zoom.us/", "meet.google.com/", "teams.microsoft.com/", "teams.live.com/")
        return next((url for url in self._description_urls() if any(host in url.lower() for host in meeting_hosts)), "")

    @property
    def livestream_link(self):
        if self.livestream_url:
            return self.livestream_url
        video_hosts = ("youtube.com/", "youtu.be/", "vimeo.com/")
        return next((url for url in self._description_urls() if any(host in url.lower() for host in video_hosts)), "")

    @property
    def public_summary(self):
        """Description copy without long URLs that are presented as buttons."""
        summary = self.URL_PATTERN.sub("", self.description or "")
        return " ".join(summary.split())

    @property
    def announcement_summary(self):
        return " ".join((self.announcement_text or self.public_summary or self.title).split())

    @property
    def program_items(self):
        items = []
        for line in (self.program_schedule or "").splitlines():
            columns = [column.strip().strip("*") for column in re.split(r"\t|\s*\|\s*", line) if column.strip()]
            if len(columns) >= 2:
                items.append({
                    "time": columns[0],
                    "program": columns[1],
                    "responsible": " | ".join(columns[2:]) if len(columns) > 2 else "",
                })
        return items

    def should_announce_on(self, sunday):
        if not self.include_in_announcements:
            return False
        if self.announcement_start and sunday < self.announcement_start:
            return False
        if self.announcement_end and sunday > self.announcement_end:
            return False
        # The normal weekly service is understood and should not crowd the sheet.
        return not (self.kind == self.Kind.SERVICE and self.repeat != self.Repeat.NONE)

    def get_absolute_url(self):
        return reverse("events:detail", args=[self.pk])

    def clean(self):
        if self.end and self.start and self.end < self.start:
            raise ValidationError("The end must be after the start.")
        if self.banner and self.banner.size > 4 * 1024 * 1024:
            raise ValidationError({"banner": "Event images must be 4 MB or smaller."})

    @property
    def accepting_rsvps(self):
        today = timezone.localdate()
        return (
            self.is_public and self.rsvp_enabled and self.repeat == self.Repeat.NONE
            and self.start.date() >= today
            and (not self.rsvp_deadline or self.rsvp_deadline >= today)
        )

    @property
    def banner_image_url(self):
        if self.banner:
            try:
                return self.banner.url
            except (NotImplementedError, ValueError):
                pass
        if self.banner_blob and self.pk:
            return reverse("events:public_banner", args=[self.pk])
        return self.banner_url

    @property
    def color(self):
        return self.ministry.color if self.ministry else "maroon"

    @property
    def duration(self):
        return (self.end - self.start) if self.end else None

    @property
    def repeat_summary(self):
        label = self.get_repeat_display()
        if self.repeat in (self.Repeat.WEEKLY, self.Repeat.BIWEEKLY) and self.repeat_weekday is not None:
            return f"{label} on {self.get_repeat_weekday_display()}"
        if self.repeat == self.Repeat.MONTHLY_WEEKDAY and self.repeat_weekday is not None and self.repeat_monthly_week:
            return f"Every month on the {self.get_repeat_monthly_week_display().lower()} {self.get_repeat_weekday_display()}"
        return label

    def occurrences(self, first: date, last: date):
        """Every occurrence with a start date between `first` and `last` (inclusive)."""
        start = timezone.localtime(self.start)
        out = []
        if self.repeat == self.Repeat.NONE:
            if first <= start.date() <= last:
                out.append(Occurrence(self, start, timezone.localtime(self.end) if self.end else None))
            return out
        stop = min(last, self.repeat_until) if self.repeat_until else last
        dur = self.duration
        current = start
        if self.repeat in (self.Repeat.WEEKLY, self.Repeat.BIWEEKLY):
            step = timedelta(weeks=1 if self.repeat == self.Repeat.WEEKLY else 2)
            if current.date() < first:  # jump close to the window instead of looping from the beginning
                skips = (first - current.date()).days // step.days
                current = current + step * skips
            while current.date() <= stop:
                if current.date() >= first:
                    out.append(Occurrence(self, current, current + dur if dur else None))
                current += step
        elif self.repeat in (
            self.Repeat.FIRST_SATURDAY,
            self.Repeat.SECOND_SATURDAY,
            self.Repeat.THIRD_SATURDAY,
            self.Repeat.LAST_SATURDAY,
        ):
            y, m = start.year, start.month
            if date(y, m, 1) < date(first.year, first.month, 1):
                y, m = first.year, first.month
            while date(y, m, 1) <= stop:
                month_start = date(y, m, 1)
                first_saturday = month_start + timedelta(days=(5 - month_start.weekday()) % 7)
                if self.repeat == self.Repeat.FIRST_SATURDAY:
                    saturday = first_saturday
                elif self.repeat == self.Repeat.SECOND_SATURDAY:
                    saturday = first_saturday + timedelta(weeks=1)
                elif self.repeat == self.Repeat.THIRD_SATURDAY:
                    saturday = first_saturday + timedelta(weeks=2)
                else:
                    month_end = date(y, m, pycal.monthrange(y, m)[1])
                    saturday = month_end - timedelta(days=(month_end.weekday() - 5) % 7)
                occ = start.replace(year=y, month=m, day=saturday.day)
                if first <= occ.date() <= stop and occ >= start:
                    out.append(Occurrence(self, occ, occ + dur if dur else None))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        elif self.repeat == self.Repeat.MONTHLY_WEEKDAY:
            y, m = start.year, start.month
            if date(y, m, 1) < date(first.year, first.month, 1):
                y, m = first.year, first.month
            weekday = self.repeat_weekday if self.repeat_weekday is not None else start.weekday()
            while date(y, m, 1) <= stop:
                month_start = date(y, m, 1)
                first_match = month_start + timedelta(days=(weekday - month_start.weekday()) % 7)
                if self.repeat_monthly_week == self.MonthlyWeek.LAST:
                    month_end = date(y, m, pycal.monthrange(y, m)[1])
                    chosen = month_end - timedelta(days=(month_end.weekday() - weekday) % 7)
                else:
                    offsets = {
                        self.MonthlyWeek.FIRST: 0,
                        self.MonthlyWeek.SECOND: 1,
                        self.MonthlyWeek.THIRD: 2,
                        self.MonthlyWeek.FOURTH: 3,
                    }
                    chosen = first_match + timedelta(weeks=offsets.get(self.repeat_monthly_week, 0))
                occ = start.replace(year=y, month=m, day=chosen.day)
                if first <= occ.date() <= stop and occ >= start:
                    out.append(Occurrence(self, occ, occ + dur if dur else None))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        else:  # monthly on the same day number
            y, m = start.year, start.month
            if date(y, m, 1) < date(first.year, first.month, 1):
                y, m = first.year, first.month
            while date(y, m, 1) <= stop:
                if start.day <= pycal.monthrange(y, m)[1]:
                    occ = start.replace(year=y, month=m)
                    if first <= occ.date() <= stop and occ >= start:
                        out.append(Occurrence(self, occ, occ + dur if dur else None))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return out


    @classmethod
    def occurrences_between(cls, first: date, last: date, queryset=None):
        qs = (queryset if queryset is not None else cls.objects.all()).select_related("ministry")
        tz = timezone.get_current_timezone()
        last_dt = timezone.make_aware(datetime.combine(last, datetime.max.time()), tz)
        first_d = first
        qs = qs.filter(start__lte=last_dt).filter(
            models.Q(repeat=cls.Repeat.NONE, start__gte=timezone.make_aware(datetime.combine(first_d, datetime.min.time()), tz))
            | (~models.Q(repeat=cls.Repeat.NONE) & (models.Q(repeat_until__isnull=True) | models.Q(repeat_until__gte=first_d)))
        )
        occ = [o for e in qs for o in e.occurrences(first, last)]
        return sorted(occ, key=lambda o: o.start)

    def google_calendar_url(self, occurrence=None):
        from urllib.parse import urlencode

        s = occurrence.start if occurrence else timezone.localtime(self.start)
        e = (occurrence.end if occurrence else (timezone.localtime(self.end) if self.end else None)) or s + timedelta(hours=1)
        fmt = "%Y%m%d" if self.all_day else "%Y%m%dT%H%M%S"
        params = {
            "action": "TEMPLATE", "text": self.title,
            "dates": f"{s:{fmt}}/{(e + timedelta(days=1) if self.all_day else e):{fmt}}",
            "details": self.description, "location": self.location, "ctz": settings.TIME_ZONE,
        }
        return "https://calendar.google.com/calendar/render?" + urlencode(params)


class EventConflictResolution(models.Model):
    class Status(models.TextChoices):
        HANDLED = "handled", "Handled by leadership"
        ALLOWED = "allowed", "Overlap approved"

    event_a = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="conflict_resolutions_as_a")
    event_b = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="conflict_resolutions_as_b")
    occurrence_date = models.DateField()
    applies_to_series = models.BooleanField(
        default=False,
        help_text="Apply this decision to every overlapping occurrence of these two recurring events.",
    )
    status = models.CharField(max_length=10, choices=Status.choices)
    note = models.CharField(max_length=300, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    resolved_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["occurrence_date", "event_a_id", "event_b_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["event_a", "event_b", "occurrence_date"], name="unique_event_occurrence_conflict"
            )
        ]

    def __str__(self):
        return f"{self.event_a} / {self.event_b} on {self.occurrence_date}"


class EventRSVP(models.Model):
    class Attendance(models.TextChoices):
        GOING = "going", "Yes, we plan to attend"
        MAYBE = "maybe", "Maybe — please keep us informed"
        NOT_GOING = "not_going", "No longer attending"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="rsvps")
    name = models.CharField("Your name", max_length=160)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    attendance = models.CharField(max_length=12, choices=Attendance.choices, default=Attendance.GOING)
    party_size = models.PositiveSmallIntegerField(
        "Number attending", default=1,
        validators=[MinValueValidator(1), MaxValueValidator(20)],
        help_text="Include yourself and everyone attending with you.",
    )
    note = models.TextField("Message (optional)", blank=True, max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["attendance", "name"]
        constraints = [
            models.UniqueConstraint(fields=["event", "email"], name="unique_event_rsvp_email"),
        ]

    def __str__(self):
        return f"{self.name} — {self.event}"


class SundayAnnouncementDigest(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        READY = "ready", "Ready for Sunday"

    sunday_date = models.DateField(unique=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    church_updates = models.TextField(
        blank=True,
        help_text="Pastoral notes, prayer reminders, and updates that are not calendar events.",
    )
    submission_deadline = models.DateTimeField(
        null=True, blank=True,
        help_text="Deadline for ministry submissions. If empty, Friday at 6:00 PM is used.",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_sunday_digests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    emailed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-sunday_date"]

    def __str__(self):
        return f"Sunday announcements — {self.sunday_date:%B %-d, %Y}"

    @property
    def effective_submission_deadline(self):
        if self.submission_deadline:
            return self.submission_deadline
        deadline = datetime.combine(self.sunday_date - timedelta(days=2), time(18, 0))
        return timezone.make_aware(deadline, timezone.get_current_timezone())


class AnnouncementSubmission(models.Model):
    class Priority(models.TextChoices):
        NORMAL = "normal", "Normal"
        IMPORTANT = "important", "Important"
        URGENT = "urgent", "Urgent"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending elder review"
        APPROVED = "approved", "Approved"
        CHANGES = "changes", "Changes requested"
        REJECTED = "rejected", "Not included"

    ministry = models.ForeignKey("ministries.Ministry", on_delete=models.CASCADE, related_name="announcement_submissions")
    target_sunday = models.DateField(help_text="The Sunday when this should be announced.")
    title = models.CharField(max_length=150)
    message = models.TextField(help_text="Write the short message an elder can read to the congregation.")
    priority = models.CharField(max_length=12, choices=Priority.choices, default=Priority.NORMAL)
    display_order = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewer_note = models.TextField(blank=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="announcement_submissions")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="reviewed_announcement_submissions",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["target_sunday", "priority", "ministry__name", "created_at"]

    def __str__(self):
        return f"{self.ministry}: {self.title}"

    def clean(self):
        if self.target_sunday and self.target_sunday.weekday() != 6:
            raise ValidationError({"target_sunday": "Choose a Sunday."})

    @property
    def is_late(self):
        deadline = datetime.combine(self.target_sunday - timedelta(days=2), time(18, 0))
        deadline = timezone.make_aware(deadline, timezone.get_current_timezone())
        return bool(self.created_at and self.created_at > deadline)


class DigestAcknowledgement(models.Model):
    digest = models.ForeignKey(SundayAnnouncementDigest, on_delete=models.CASCADE, related_name="acknowledgements")
    elder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="digest_acknowledgements")
    acknowledged_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acknowledged_at"]
        constraints = [models.UniqueConstraint(fields=["digest", "elder"], name="unique_digest_elder_ack")]

    def __str__(self):
        return f"{self.elder} reviewed {self.digest.sunday_date}"


class LeadershipDirective(models.Model):
    """An authoritative, traceable instruction issued by the pastor or elders."""

    class Kind(models.TextChoices):
        DIRECTIVE = "directive", "Leadership directive"
        POLICY = "policy", "Policy"
        ACTION = "action", "Action item"
        ANNOUNCEMENT = "announcement", "Information / announcement"
        DISCUSSION = "discussion", "Discussion item — not yet a decision"
        URGENT = "urgent", "Urgent notice"

    class Priority(models.TextChoices):
        NORMAL = "normal", "Normal"
        IMPORTANT = "important", "Important"
        URGENT = "urgent", "Urgent"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Active"
        COMPLETED = "completed", "Completed"
        ARCHIVED = "archived", "Archived"

    title = models.CharField(max_length=180)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.DIRECTIVE)
    priority = models.CharField(max_length=12, choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    summary = models.TextField(help_text="State the approved decision or information clearly.")
    required_action = models.TextField(
        blank=True, help_text="What recipients must do. Leave blank when no action is required."
    )
    affected_ministries = models.ManyToManyField(
        "ministries.Ministry", blank=True, related_name="leadership_directives",
        help_text="Leave empty when this applies to every ministry.",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="owned_leadership_directives", help_text="One person accountable for coordinating completion.",
    )
    effective_date = models.DateField(default=date.today)
    due_date = models.DateField(null=True, blank=True)
    acknowledgement_required = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="created_leadership_directives"
    )
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="published_leadership_directives",
    )
    published_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-priority", "due_date", "-created_at"]

    def __str__(self):
        return self.title

    @property
    def is_overdue(self):
        return bool(
            self.due_date and self.due_date < timezone.localdate()
            and self.status == self.Status.PUBLISHED
        )

    @property
    def scope_label(self):
        names = list(self.affected_ministries.values_list("name", flat=True))
        return ", ".join(names) if names else "All ministries"


class DirectiveAcknowledgement(models.Model):
    class Status(models.TextChoices):
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        STARTED = "started", "Implementation started"
        COMPLETED = "completed", "Completed"
        CLARIFICATION = "clarification", "Need clarification"
        UNABLE = "unable", "Unable to implement"

    directive = models.ForeignKey(
        LeadershipDirective, on_delete=models.CASCADE, related_name="acknowledgements"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="directive_acknowledgements"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACKNOWLEDGED)
    note = models.TextField(blank=True, help_text="Add context when asking for clarification or reporting a blocker.")
    acknowledged_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["updated_at"]
        constraints = [
            models.UniqueConstraint(fields=["directive", "user"], name="unique_directive_user_ack")
        ]

    def __str__(self):
        return f"{self.user} — {self.directive}: {self.get_status_display()}"
