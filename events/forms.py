from datetime import datetime, time, timedelta
from pathlib import Path

from django import forms
from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone

from core.image_processing import ImageProcessingError, optimize_image_upload, validate_image_upload
from accounts.models import User
from ministries.models import Ministry

from .announcements import next_sunday
from .models import AnnouncementSubmission, DirectiveAcknowledgement, Event, EventRSVP, LeadershipDirective


class ChildEventRegistrationForm(forms.Form):
    parent_name = forms.CharField(max_length=160, label="Parent or guardian name")
    email = forms.EmailField(label="Parent or guardian email")
    phone = forms.CharField(max_length=30, label="Parent or guardian phone")
    children = forms.CharField(
        label="Children attending",
        help_text="List each child’s first name and age (for example: Sara, age 8; Noah, age 11).",
        widget=forms.Textarea(attrs={"rows": 4}),
    )
    notes = forms.CharField(
        required=False, label="Anything the ministry team should know?",
        help_text="Optional. Do not include medical records or other sensitive information.",
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    consent = forms.BooleanField(
        label="I am the parent or legal guardian and may register these children for this event."
    )
    website = forms.CharField(required=False, widget=forms.HiddenInput, label="Leave blank")

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Unable to submit this form.")
        return ""


class EventRSVPForm(forms.ModelForm):
    website = forms.CharField(required=False, widget=forms.HiddenInput, label="Leave blank")

    class Meta:
        model = EventRSVP
        fields = ("name", "email", "phone", "attendance", "party_size", "note")
        widgets = {
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "phone": forms.TextInput(attrs={"autocomplete": "tel"}),
            "note": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Unable to submit this form.")
        return ""

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class EventForm(forms.ModelForm):
    """Date and times are separate inputs (easier on phones); combined into start/end on save."""

    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    start_time = forms.TimeField(required=False, widget=forms.TimeInput(attrs={"type": "time"}))
    end_time = forms.TimeField(required=False, widget=forms.TimeInput(attrs={"type": "time"}))
    end_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}),
                               help_text="Only for events that run over several days (e.g. a retreat).")
    flyer_upload = forms.FileField(
        required=False,
        label="Flyer or banner image",
        help_text="JPG, PNG, or WebP; maximum 3 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )

    class Meta:
        model = Event
        fields = ("title", "kind", "ministry", "all_day", "location", "description", "program_schedule", "livestream_url", "meeting_url", "banner", "banner_url", "repeat", "repeat_weekday", "repeat_monthly_week", "repeat_until", "is_public", "rsvp_enabled", "rsvp_deadline", "include_in_announcements", "announcement_text", "announcement_start", "announcement_end")
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "program_schedule": forms.Textarea(attrs={
                "rows": 8,
                "placeholder": "6:00 – 6:10 PM | Opening Prayer | Pastor",
            }),
            "announcement_text": forms.Textarea(attrs={"rows": 3}),
            "announcement_start": forms.DateInput(attrs={"type": "date"}),
            "announcement_end": forms.DateInput(attrs={"type": "date"}),
            "repeat_until": forms.DateInput(attrs={"type": "date"}),
            "rsvp_deadline": forms.DateInput(attrs={"type": "date"}),
        }

    field_order = ("title", "kind", "ministry", "date", "start_time", "end_time", "end_date", "all_day",
                   "location", "description", "program_schedule", "livestream_url", "meeting_url", "banner", "flyer_upload", "banner_url", "repeat", "repeat_weekday", "repeat_monthly_week", "repeat_until", "is_public", "rsvp_enabled", "rsvp_deadline", "include_in_announcements", "announcement_text", "announcement_start", "announcement_end")

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if not settings.UPLOADS_ENABLED:
            self.fields.pop("banner")
            self.fields["flyer_upload"].help_text = "Stored securely with the event in the church database. JPG, PNG, or WebP; maximum 3 MB."
        else:
            self.fields.pop("flyer_upload")
            self.fields["banner"].widget.attrs.update({
                "accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1",
            })
        self.fields["ministry"].queryset = user.editable_ministries()
        if user.can_create_churchwide_events:
            self.fields["ministry"].required = False
            self.fields["ministry"].empty_label = "Church-wide (all ministries)"
            self.fields["ministry"].help_text = (
                "Choose Church-wide for services, holidays, and events intended for the whole congregation."
            )
        else:
            self.fields["ministry"].required = True
            self.fields["ministry"].empty_label = None
            self.fields["ministry"].help_text = ""
        if self.instance.pk:
            s = timezone.localtime(self.instance.start)
            self.initial.update(date=s.date(), start_time=None if self.instance.all_day else s.time())
            if self.instance.end:
                e = timezone.localtime(self.instance.end)
                self.initial["end_time"] = None if self.instance.all_day else e.time()
                if e.date() != s.date():
                    self.initial["end_date"] = e.date()

    def clean_flyer_upload(self):
        upload = self.cleaned_data.get("flyer_upload")
        if not upload:
            return upload
        try:
            upload = validate_image_upload(upload)
            self.optimized_flyer = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return upload

    def clean_banner(self):
        upload = self.cleaned_data.get("banner")
        if not upload or not hasattr(upload, "content_type"):
            return upload
        try:
            validate_image_upload(upload)
            data, filename, content_type = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        optimized = ContentFile(data, name=filename)
        optimized.content_type = content_type
        return optimized

    def save(self, commit=True):
        event = super().save(commit=False)
        upload = self.cleaned_data.get("flyer_upload")
        if upload:
            event.banner_blob, event.banner_filename, event.banner_content_type = self.optimized_flyer
        if commit:
            event.save()
            self.save_m2m()
        return event

    def clean(self):
        data = super().clean()
        d = data.get("date")
        if not d:
            return data
        if not data.get("all_day") and not data.get("start_time"):
            self.add_error("start_time", "Add a start time, or tick 'All day'.")
            return data
        tz = timezone.get_current_timezone()
        start = timezone.make_aware(datetime.combine(d, time(0, 0) if data.get("all_day") else data["start_time"]), tz)
        end = None
        end_d = data.get("end_date") or d
        if data.get("all_day"):
            if data.get("end_date"):
                end = timezone.make_aware(datetime.combine(end_d, time(23, 59)), tz)
        elif data.get("end_time"):
            end = timezone.make_aware(datetime.combine(end_d, data["end_time"]), tz)
            if end <= start:
                self.add_error("end_time", "The end must be after the start.")
                end = None
        if data.get("repeat") != Event.Repeat.NONE and data.get("end_date") and end_d - d > timedelta(days=6):
            self.add_error("end_date", "Repeating events can't run longer than a week.")
        if data.get("repeat") in (Event.Repeat.WEEKLY, Event.Repeat.BIWEEKLY):
            if data.get("repeat_weekday") is None:
                self.add_error("repeat_weekday", "Choose the day of the week for this repeating event.")
            elif d.weekday() != data["repeat_weekday"]:
                self.add_error("date", f"The first date must be a {Event.Weekday(data['repeat_weekday']).label}.")
        if data.get("repeat") == Event.Repeat.MONTHLY_WEEKDAY:
            if data.get("repeat_weekday") is None:
                self.add_error("repeat_weekday", "Choose the day of the week for this monthly event.")
            if not data.get("repeat_monthly_week"):
                self.add_error("repeat_monthly_week", "Choose which week of the month this event occurs.")
            if data.get("repeat_weekday") is not None and data.get("repeat_monthly_week"):
                month_start = d.replace(day=1)
                first_match = month_start + timedelta(days=(data["repeat_weekday"] - month_start.weekday()) % 7)
                if data["repeat_monthly_week"] == Event.MonthlyWeek.LAST:
                    following_month = month_start + timedelta(days=32)
                    month_end = following_month.replace(day=1) - timedelta(days=1)
                    expected = month_end - timedelta(days=(month_end.weekday() - data["repeat_weekday"]) % 7)
                else:
                    offset = {
                        Event.MonthlyWeek.FIRST: 0, Event.MonthlyWeek.SECOND: 1,
                        Event.MonthlyWeek.THIRD: 2, Event.MonthlyWeek.FOURTH: 3,
                    }[data["repeat_monthly_week"]]
                    expected = first_match + timedelta(weeks=offset)
                if d != expected:
                    self.add_error("date", f"The first date for this pattern is {expected:%B %-d, %Y}.")
        saturday_repeats = {
            Event.Repeat.FIRST_SATURDAY: ("first", 0),
            Event.Repeat.SECOND_SATURDAY: ("second", 1),
            Event.Repeat.THIRD_SATURDAY: ("third", 2),
        }
        if data.get("repeat") in saturday_repeats:
            month_start = d.replace(day=1)
            first_saturday = month_start + timedelta(days=(5 - month_start.weekday()) % 7)
            ordinal, weeks = saturday_repeats[data["repeat"]]
            expected_saturday = first_saturday + timedelta(weeks=weeks)
            if d != expected_saturday:
                self.add_error(
                    "date",
                    f"Choose the {ordinal} Saturday of the starting month ({expected_saturday:%B %-d, %Y}).",
                )
        elif data.get("repeat") == Event.Repeat.LAST_SATURDAY:
            month_end = d.replace(day=1) + timedelta(days=32)
            month_end = month_end.replace(day=1) - timedelta(days=1)
            last_saturday = month_end - timedelta(days=(month_end.weekday() - 5) % 7)
            if d != last_saturday:
                self.add_error(
                    "date",
                    f"Choose the last Saturday of the starting month ({last_saturday:%B %-d, %Y}).",
                )
        if data.get("repeat_until") and data["repeat_until"] < d:
            self.add_error("repeat_until", "Must be on or after the first date.")
        if data.get("rsvp_enabled") and not data.get("is_public"):
            self.add_error("is_public", "Make this event public before enabling public RSVPs.")
        if data.get("rsvp_enabled") and data.get("repeat") != Event.Repeat.NONE:
            self.add_error("rsvp_enabled", "RSVPs are available for one-time events only.")
        if data.get("rsvp_deadline") and data["rsvp_deadline"] > d:
            self.add_error("rsvp_deadline", "The RSVP deadline cannot be after the event date.")
        if data.get("announcement_start") and data.get("announcement_end") and data["announcement_end"] < data["announcement_start"]:
            self.add_error("announcement_end", "The announcement end date must be on or after its start date.")
        self.instance.start, self.instance.end = start, end
        return data


class AnnouncementSubmissionForm(forms.ModelForm):
    class Meta:
        model = AnnouncementSubmission
        fields = ("ministry", "target_sunday", "title", "message", "priority")
        widgets = {
            "target_sunday": forms.DateInput(attrs={"type": "date"}),
            "message": forms.Textarea(attrs={"rows": 5}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["ministry"].queryset = (
            Ministry.objects.all() if user.can_manage_announcements else user.editable_ministries()
        )
        if not self.instance.pk:
            self.initial.setdefault("target_sunday", next_sunday())

    def clean_target_sunday(self):
        target = self.cleaned_data["target_sunday"]
        if target.weekday() != 6:
            raise forms.ValidationError("Choose a Sunday.")
        return target


class LeadershipDirectiveForm(forms.ModelForm):
    class Meta:
        model = LeadershipDirective
        fields = (
            "title", "kind", "priority", "summary", "required_action", "affected_ministries",
            "owner", "effective_date", "due_date", "acknowledgement_required",
        )
        widgets = {
            "summary": forms.Textarea(attrs={"rows": 5}),
            "required_action": forms.Textarea(attrs={"rows": 4}),
            "affected_ministries": forms.CheckboxSelectMultiple,
            "effective_date": forms.DateInput(attrs={"type": "date"}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["affected_ministries"].queryset = Ministry.objects.order_by("sort_order", "name")
        self.fields["owner"].queryset = User.objects.filter(is_active=True).exclude(
            role=User.Role.MEMBER, led_ministries__isnull=True
        ).distinct().order_by("first_name", "last_name", "username")

    def clean(self):
        cleaned = super().clean()
        effective = cleaned.get("effective_date")
        due = cleaned.get("due_date")
        if effective and due and due < effective:
            self.add_error("due_date", "The due date must be on or after the effective date.")
        return cleaned


class DirectiveAcknowledgementForm(forms.ModelForm):
    class Meta:
        model = DirectiveAcknowledgement
        fields = ("status", "note")
        widgets = {"note": forms.Textarea(attrs={"rows": 3, "placeholder": "Optional progress note or question"})}

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("status") in {
            DirectiveAcknowledgement.Status.CLARIFICATION,
            DirectiveAcknowledgement.Status.UNABLE,
        } and not (cleaned.get("note") or "").strip():
            self.add_error("note", "Explain what clarification or support is needed.")
        return cleaned
