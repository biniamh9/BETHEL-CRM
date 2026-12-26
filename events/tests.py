import shutil
import tempfile
from datetime import date, datetime, time, timedelta
from io import BytesIO

from django.core.cache import cache
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from events.models import (
    AnnouncementSubmission, DigestAcknowledgement, DirectiveAcknowledgement, Event, EventRSVP,
    EventConflictResolution, LeadershipDirective, SundayAnnouncementDigest,
)
from fundraising.tests import SeededTestCase
from ministries.models import GalleryAlbum, GalleryPhoto, Ministry
from resources.models import Resource


def aware(d, h=10):
    return timezone.make_aware(datetime.combine(d, time(h)), timezone.get_current_timezone())


def test_image(name="event-flyer.jpg", size=(2200, 1500)):
    from PIL import Image

    output = BytesIO()
    Image.new("RGB", size, (150, 82, 54)).save(output, format="JPEG", quality=96)
    return SimpleUploadedFile(name, output.getvalue(), content_type="image/jpeg")


class RepeatTest(SeededTestCase):
    def test_weekly_repeat_expands_and_stops(self):
        start = date(2026, 1, 4)  # a Sunday
        e = Event.objects.create(title="W", start=aware(start), repeat="weekly", repeat_until=date(2026, 2, 1))
        dates = [o.date for o in e.occurrences(date(2026, 1, 1), date(2026, 3, 1))]
        self.assertEqual(dates, [date(2026, 1, 4), date(2026, 1, 11), date(2026, 1, 18), date(2026, 1, 25), date(2026, 2, 1)])

    def test_biweekly_and_monthly(self):
        e = Event.objects.create(title="B", start=aware(date(2026, 1, 1)), repeat="biweekly")
        self.assertEqual([o.date for o in e.occurrences(date(2026, 1, 10), date(2026, 2, 1))], [date(2026, 1, 15), date(2026, 1, 29)])
        m = Event.objects.create(title="M", start=aware(date(2026, 1, 31)), repeat="monthly")
        # months without a 31st are skipped
        self.assertEqual([o.date for o in m.occurrences(date(2026, 1, 1), date(2026, 5, 31))],
                         [date(2026, 1, 31), date(2026, 3, 31), date(2026, 5, 31)])

    def test_first_saturday_of_every_month(self):
        event = Event.objects.create(
            title="Monthly prayer gathering",
            start=aware(date(2027, 1, 2)),
            repeat=Event.Repeat.FIRST_SATURDAY,
        )
        self.assertEqual(
            [occurrence.date for occurrence in event.occurrences(date(2027, 1, 1), date(2027, 6, 30))],
            [
                date(2027, 1, 2), date(2027, 2, 6), date(2027, 3, 6),
                date(2027, 4, 3), date(2027, 5, 1), date(2027, 6, 5),
            ],
        )

    def test_second_third_and_last_saturday_of_every_month(self):
        cases = (
            (Event.Repeat.SECOND_SATURDAY, date(2027, 1, 9), [date(2027, 1, 9), date(2027, 2, 13), date(2027, 3, 13)]),
            (Event.Repeat.THIRD_SATURDAY, date(2027, 1, 16), [date(2027, 1, 16), date(2027, 2, 20), date(2027, 3, 20)]),
            (Event.Repeat.LAST_SATURDAY, date(2027, 1, 30), [date(2027, 1, 30), date(2027, 2, 27), date(2027, 3, 27)]),
        )
        for repeat, start, expected in cases:
            with self.subTest(repeat=repeat):
                event = Event.objects.create(title=repeat, start=aware(start), repeat=repeat)
                actual = [occurrence.date for occurrence in event.occurrences(date(2027, 1, 1), date(2027, 3, 31))]
                self.assertEqual(actual, expected)

    def test_monthly_chosen_weekday_patterns(self):
        second_wednesday = Event.objects.create(
            title="Second Wednesday", start=aware(date(2027, 1, 13)),
            repeat=Event.Repeat.MONTHLY_WEEKDAY, repeat_weekday=Event.Weekday.WEDNESDAY,
            repeat_monthly_week=Event.MonthlyWeek.SECOND,
        )
        last_friday = Event.objects.create(
            title="Last Friday", start=aware(date(2027, 1, 29)),
            repeat=Event.Repeat.MONTHLY_WEEKDAY, repeat_weekday=Event.Weekday.FRIDAY,
            repeat_monthly_week=Event.MonthlyWeek.LAST,
        )
        self.assertEqual(
            [o.date for o in second_wednesday.occurrences(date(2027, 1, 1), date(2027, 3, 31))],
            [date(2027, 1, 13), date(2027, 2, 10), date(2027, 3, 10)],
        )
        self.assertEqual(
            [o.date for o in last_friday.occurrences(date(2027, 1, 1), date(2027, 3, 31))],
            [date(2027, 1, 29), date(2027, 2, 26), date(2027, 3, 26)],
        )

    def test_occurrences_between_includes_old_repeating_events(self):
        today = date.today()
        old = Event.objects.create(title="Old weekly", start=aware(today - timedelta(days=400)), repeat="weekly")
        found = [o.event for o in Event.occurrences_between(today, today + timedelta(days=7))]
        self.assertIn(old, found)


class EventPagesTest(SeededTestCase):
    def test_subscribed_calendar_feed_updates_and_conflicts_can_be_allowed(self):
        self.login("abraham")
        ministries = list(Ministry.objects.order_by("pk")[:2])
        first = Event.objects.create(
            title="Choir rehearsal", start=aware(date(2027, 2, 6), 10),
            end=aware(date(2027, 2, 6), 12), ministry=ministries[0],
        )
        second = Event.objects.create(
            title="Youth program", start=aware(date(2027, 2, 6), 11),
            end=aware(date(2027, 2, 6), 13), ministry=ministries[1],
        )
        page = self.client.get(reverse("events:calendar_month", args=[2027, 2]))
        self.assertContains(page, "Scheduling conflict")
        self.assertContains(page, "Subscribe to calendar")
        feed_url = page.context["calendar_feed_url"]
        feed = self.client.get(feed_url)
        self.assertEqual(feed.status_code, 200)
        self.assertContains(feed, "Choir rehearsal")
        first.title = "Updated choir rehearsal"
        first.save(update_fields=["title"])
        refreshed_feed = self.client.get(feed_url)
        self.assertContains(refreshed_feed, "Updated choir rehearsal")
        action = reverse("events:calendar_conflict_action", args=[2027, 2, first.pk, second.pk, "2027-02-06"])
        response = self.client.post(action, {"action": "allowed", "note": "Rooms are separate."})
        self.assertRedirects(response, reverse("events:calendar_month", args=[2027, 2]) + "#calendar-conflicts")
        resolution = EventConflictResolution.objects.get()
        self.assertEqual(resolution.status, EventConflictResolution.Status.ALLOWED)
        self.assertEqual(resolution.note, "Rooms are separate.")
        self.assertFalse(resolution.applies_to_series)

    def test_recurring_conflict_can_be_allowed_and_reopened_for_entire_series(self):
        self.login("abraham")
        ministries = list(Ministry.objects.order_by("pk")[:2])
        first = Event.objects.create(
            title="Weekly youth study", start=aware(date(2027, 2, 6), 10),
            end=aware(date(2027, 2, 6), 12), ministry=ministries[0],
            repeat=Event.Repeat.WEEKLY, repeat_until=date(2027, 4, 30),
        )
        second = Event.objects.create(
            title="Weekly leadership meeting", start=aware(date(2027, 2, 6), 11),
            end=aware(date(2027, 2, 6), 13), ministry=ministries[1],
            repeat=Event.Repeat.WEEKLY, repeat_until=date(2027, 4, 30),
        )
        action = reverse(
            "events:calendar_conflict_action", args=[2027, 2, first.pk, second.pk, "2027-02-06"]
        )
        response = self.client.post(action, {"action": "allowed_series", "note": "Separate rooms every week."})
        self.assertRedirects(response, reverse("events:calendar_month", args=[2027, 2]) + "#calendar-conflicts")
        resolution = EventConflictResolution.objects.get()
        self.assertTrue(resolution.applies_to_series)
        self.assertEqual(resolution.status, EventConflictResolution.Status.ALLOWED)

        march = self.client.get(reverse("events:calendar_month", args=[2027, 3]))
        series_conflicts = [
            conflict for conflict in march.context["conflicts"]
            if {conflict["event_a"].pk, conflict["event_b"].pk} == {first.pk, second.pk}
        ]
        self.assertGreater(len(series_conflicts), 1)
        self.assertTrue(all(conflict["resolution_is_series"] for conflict in series_conflicts))
        self.assertContains(march, "Entire recurring series")
        self.assertContains(march, "Reopen entire series")

        reopen = reverse(
            "events:calendar_conflict_action", args=[2027, 3, first.pk, second.pk, "2027-03-06"]
        )
        response = self.client.post(reopen, {"action": "reopen_series"})
        self.assertRedirects(response, reverse("events:calendar_month", args=[2027, 3]) + "#calendar-conflicts")
        self.assertFalse(EventConflictResolution.objects.exists())
        reopened_page = self.client.get(reverse("events:calendar_month", args=[2027, 3]))
        reopened_conflicts = [
            conflict for conflict in reopened_page.context["conflicts"]
            if {conflict["event_a"].pk, conflict["event_b"].pk} == {first.pk, second.pk}
        ]
        self.assertTrue(all(conflict["resolution"] is None for conflict in reopened_conflicts))
        self.assertContains(reopened_page, "Allow entire series")

    def test_calendar_downloads_ics_and_pdf(self):
        self.login("abraham")
        Event.objects.create(title="Exported gathering", start=aware(date(2027, 1, 8), 18), location="Sanctuary")
        ics = self.client.get(reverse("events:calendar_ics", args=[2027, 1]))
        self.assertEqual(ics.status_code, 200)
        self.assertEqual(ics["Content-Type"], "text/calendar; charset=utf-8")
        self.assertIn(b"BEGIN:VCALENDAR", ics.content)
        self.assertIn(b"Exported gathering", ics.content)
        pdf = self.client.get(reverse("events:calendar_pdf", args=[2027, 1]))
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF-1.4"))
        self.assertIn(b"Exported gathering", pdf.content)

    def test_elders_prepare_weekly_sunday_announcement_digest(self):
        from accounts.models import User

        elder = User.objects.create_user(
            "announcement-elder", "elder-announcements@example.org", "Bethel-Test-2026",
            role=User.Role.ELDER,
        )
        sunday = date.today() + timedelta(days=(6 - date.today().weekday()) % 7)
        included = Event.objects.create(
            title="Community fellowship", start=aware(sunday + timedelta(days=3), 18),
            description="Please invite families and friends.", include_in_announcements=True,
        )
        conference = Event.objects.create(
            title="Private planning", start=aware(sunday + timedelta(days=4), 18),
            include_in_announcements=False,
        )
        self.client.force_login(elder)
        page = self.client.get(reverse("events:announcements"))
        self.assertContains(page, "Sunday announcements")
        self.assertContains(page, included.title)
        self.assertNotContains(page, "Private planning")
        saved = self.client.post(reverse("events:announcements"), {
            "church_updates": "Please remember the building fund.", "action": "ready",
        })
        digest = SundayAnnouncementDigest.objects.get(sunday_date=sunday)
        self.assertRedirects(saved, reverse("events:announcements_date", args=[sunday.isoformat()]))
        self.assertEqual(digest.status, SundayAnnouncementDigest.Status.READY)
        self.assertEqual(digest.reviewed_by, elder)

    def test_member_cannot_manage_sunday_announcements(self):
        from accounts.models import User

        member = User.objects.create_user("announcement-member", password="Bethel-Test-2026")
        self.client.force_login(member)
        self.assertEqual(self.client.get(reverse("events:announcements")).status_code, 403)

    @override_settings(CRON_SECRET="test-cron-secret", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_protected_cron_creates_and_emails_digest(self):
        from accounts.models import User
        from django.core import mail

        User.objects.create_user(
            "cron-elder", "cron-elder@example.org", "Bethel-Test-2026", role=User.Role.ELDER,
        )
        endpoint = reverse("events:announcement_cron")
        self.assertEqual(self.client.get(endpoint).status_code, 401)
        response = self.client.get(endpoint, HTTP_AUTHORIZATION="Bearer test-cron-secret")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(SundayAnnouncementDigest.objects.filter(sunday_date__gte=date.today()).exists())
        self.assertEqual(len(mail.outbox), 1)

    def test_2027_kids_program_calendar_shortcut_and_admin_management(self):
        self.login("abraham")
        response = self.client.get(reverse("events:calendar_month", args=[2027, 1]), {
            "ministry": "youth-kids-ministry",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "2027 Kids &amp; Youth program")

    def test_calendar_shows_an_all_day_conference_on_each_day(self):
        ministry = Ministry.objects.get(slug="youth-kids-ministry")
        conference = Event.objects.create(
            title="Three-day youth conference",
            ministry=ministry,
            start=aware(date(2027, 7, 2), 0),
            end=aware(date(2027, 7, 4), 0),
            all_day=True,
        )
        self.login("abraham")
        response = self.client.get(reverse("events:calendar_month", args=[2027, 7]), {
            "ministry": ministry.slug,
        })
        self.assertEqual(
            response.content.decode().count(f'href="{reverse("events:detail", args=[conference.pk])}"'),
            3,
        )

    def test_portal_filters_have_accessible_names(self):
        self.login("abraham")
        upcoming = self.client.get(reverse("events:upcoming"))
        self.assertContains(upcoming, 'aria-label="Filter events by ministry"')
        self.assertContains(upcoming, 'aria-label="Filter events by date range"')
        calendar = self.client.get(reverse("events:calendar"))
        self.assertContains(calendar, 'aria-label="Filter calendar by ministry"')
        self.assertContains(calendar, 'type="month"')
        self.assertContains(calendar, 'type="date"')

    def test_calendar_can_jump_directly_to_month_or_exact_date(self):
        self.login("abraham")
        jump = reverse("events:calendar_jump")
        month_response = self.client.get(jump, {
            "month_target": "2027-09", "ministry": "youth-kids-ministry", "activities": "1",
        })
        self.assertRedirects(
            month_response,
            reverse("events:calendar_month", args=[2027, 9]) + "?ministry=youth-kids-ministry&activities=1",
            fetch_redirect_response=False,
        )
        date_response = self.client.get(jump, {"date_target": "2027-06-06"})
        destination = reverse("events:calendar_month", args=[2027, 6]) + "?focus=2027-06-06"
        self.assertRedirects(date_response, destination, fetch_redirect_response=False)
        focused = self.client.get(destination)
        self.assertContains(focused, 'id="day-2027-06-06" class="cal-day focused"')

    def test_pages_render_for_each_role(self):
        e = Event.objects.first()
        urls = [reverse("events:calendar"), reverse("events:calendar") + "?activities=1",
                reverse("events:calendar_month", args=[2026, 12]), reverse("events:upcoming"),
                reverse("events:upcoming") + "?ministry=church", e.get_absolute_url(),
                reverse("activities"), reverse("activities") + "?period=all&followups=1",
                reverse("resources:list"), reverse("core:portal")]
        for u in ("abraham", "nahom", "dawit", "kibrom"):
            self.login(u)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 200, f"{u} {url}")
        self.client.logout()
        r = self.client.get(reverse("events:public"))
        self.assertContains(r, "Sunday Worship Service")
        self.assertNotContains(r, "Choir Rehearsal")  # not public
        self.assertContains(self.client.get(reverse("core:home")), "Upcoming events")

    def test_leader_creates_event_only_for_own_ministry(self):
        self.login("kibrom")
        choir = Ministry.objects.get(name="Choir Ministry")
        media = Ministry.objects.get(name="Media Ministry")
        d = (date.today() + timedelta(days=3)).isoformat()
        base = {"title": "Extra rehearsal", "kind": "rehearsal", "date": d, "start_time": "17:00",
                "end_time": "19:00", "repeat": "none"}
        r = self.client.post(reverse("events:new"), {**base, "ministry": media.pk})
        self.assertEqual(r.status_code, 200)  # rejected: not their ministry
        self.assertFalse(Event.objects.filter(title="Extra rehearsal").exists())
        r = self.client.post(reverse("events:new"), {**base, "ministry": choir.pk})
        ev = Event.objects.get(title="Extra rehearsal")
        self.assertRedirects(r, ev.get_absolute_url())
        self.assertEqual(timezone.localtime(ev.start).hour, 17)
        # can't edit a church-wide event
        sunday = Event.objects.get(title="Sunday Worship Service")
        self.assertEqual(self.client.get(reverse("events:edit", args=[sunday.pk])).status_code, 403)

    def test_elder_can_explicitly_create_a_churchwide_event(self):
        self.login("dawit")
        form_response = self.client.get(reverse("events:new"))
        self.assertContains(form_response, "Church-wide (all ministries)")
        self.assertContains(
            form_response,
            "Choose Church-wide for services, holidays, and events intended for the whole congregation.",
        )

        event_date = (date.today() + timedelta(days=10)).isoformat()
        response = self.client.post(reverse("events:new"), {
            "title": "New Year Eve",
            "kind": "holiday",
            "ministry": "",
            "date": event_date,
            "start_time": "18:00",
            "end_time": "23:59",
            "repeat": "none",
            "is_public": "on",
        })
        event = Event.objects.get(title="New Year Eve")
        self.assertRedirects(response, event.get_absolute_url())
        self.assertIsNone(event.ministry)

    def test_ministry_leader_cannot_choose_churchwide_scope(self):
        self.login("kibrom")
        response = self.client.get(reverse("events:new"))
        self.assertNotContains(response, "Church-wide (all ministries)")

    def test_member_cannot_create_events(self):
        from accounts.models import User

        User.objects.create_user("plain", "p@example.com", "Bethel-Test-2026")
        self.login("plain")
        self.assertEqual(self.client.get(reverse("events:new")).status_code, 403)
        self.assertEqual(self.client.get(reverse("events:calendar")).status_code, 200)

    def test_event_validation(self):
        self.login("abraham")
        r = self.client.post(reverse("events:new"), {"title": "Bad", "kind": "meeting", "date": "2026-11-01",
                                                      "start_time": "18:00", "end_time": "17:00", "repeat": "none"})
        self.assertContains(r, "end must be after")

    def test_public_event_banner_appears_on_home_and_detail_page(self):
        event = Event.objects.create(
            title="Kids Outdoor Activity",
            kind=Event.Kind.YOUTH,
            start=aware(date.today() + timedelta(days=5), 14),
            location="To be confirmed",
            description="A family outdoor gathering.",
            banner_url="https://images.example.org/kids-outdoor-flyer.jpg",
            is_public=True,
        )
        home = self.client.get(reverse("core:home"))
        self.assertContains(home, "Kids Outdoor Activity")
        self.assertContains(home, event.banner_url)
        detail_url = reverse("events:public_detail", args=[event.pk])
        detail = self.client.get(detail_url)
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Add to calendar")
        self.assertContains(detail, 'property="og:title"')
        self.assertContains(detail, event.banner_url)
        self.assertContains(detail, "Donate to Bethel")

    def test_livestream_and_zoom_links_render_as_clickable_buttons(self):
        event = Event.objects.create(
            title="Online Bible Study",
            start=aware(date.today() + timedelta(days=3), 19),
            description="Older details remain clickable: https://example.com/notes",
            livestream_url="https://www.youtube.com/watch?v=example123",
            meeting_url="https://zoom.us/j/123456789",
            is_public=True,
        )
        detail = self.client.get(reverse("events:public_detail", args=[event.pk]))
        self.assertContains(detail, 'href="https://www.youtube.com/watch?v=example123"')
        self.assertContains(detail, "Watch livestream")
        self.assertContains(detail, 'href="https://zoom.us/j/123456789"')
        self.assertContains(detail, "Join on Zoom")
        self.assertContains(detail, 'href="https://example.com/notes"')

        self.login("abraham")
        portal_detail = self.client.get(event.get_absolute_url())
        self.assertContains(portal_detail, "Watch livestream")
        self.assertContains(portal_detail, "Join on Zoom")

    def test_legacy_zoom_link_in_description_becomes_join_button(self):
        youth = Ministry.objects.get(slug="youth-kids-ministry")
        zoom_url = "https://us02web.zoom.us/j/83558411473?pwd=ExampleToken"
        event = Event.objects.create(
            title="Bible Study via Zoom",
            ministry=youth,
            start=aware(date.today() + timedelta(days=4), 19),
            description=zoom_url,
            repeat=Event.Repeat.WEEKLY,
            is_public=True,
        )
        self.assertEqual(event.meeting_link, zoom_url)
        self.assertEqual(event.public_summary, "")

        ministry_page = self.client.get(youth.get_public_url())
        self.assertContains(ministry_page, "Join on Zoom")
        self.assertContains(ministry_page, reverse("events:public_detail", args=[event.pk]))
        self.assertContains(ministry_page, "https://us02web.zoom.us/j/83558411473?pwd=ExampleToken")
        self.assertNotContains(ministry_page, f"<p>{zoom_url}</p>", html=True)

        event_page = self.client.get(reverse("events:public_detail", args=[event.pk]))
        self.assertContains(event_page, "Join on Zoom")

    def test_one_time_event_is_promoted_above_recurring_events(self):
        today = date.today()
        Event.objects.create(
            title="Weekly gathering", start=aware(today + timedelta(days=1)),
            repeat=Event.Repeat.WEEKLY, is_public=True,
        )
        field_day = Event.objects.create(
            title="Field Day", kind=Event.Kind.YOUTH,
            start=aware(today + timedelta(days=8)), repeat=Event.Repeat.NONE,
            description="Outdoor fun for children and families.", is_public=True,
        )
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.context["featured_event"].event, field_day)
        self.assertNotIn(field_day, [occurrence.event for occurrence in response.context["events"]])
        self.assertContains(response, "Featured upcoming event")
        self.assertContains(response, "View event details")

    def test_event_manager_has_direct_edit_action_and_image_preview(self):
        event = Event.objects.create(
            title="Christmas Skit",
            kind=Event.Kind.HOLIDAY,
            start=aware(date.today() + timedelta(days=50), 18),
            banner_url="https://images.example.org/christmas-skit.jpg",
            is_public=True,
        )
        self.login("abraham")

        upcoming = self.client.get(reverse("events:upcoming"))
        self.assertContains(upcoming, reverse("events:edit", args=[event.pk]))
        self.assertContains(upcoming, "Edit event")

        edit = self.client.get(reverse("events:edit", args=[event.pk]))
        self.assertContains(edit, "Current flyer or banner")
        self.assertContains(edit, event.banner_url)
        self.assertContains(edit, "Choose a new image below to replace this one")

    def test_public_christmas_event_is_visible_more_than_45_days_ahead(self):
        christmas_skit = Event.objects.create(
            title="Kids Christmas Skit",
            kind=Event.Kind.HOLIDAY,
            start=aware(date.today() + timedelta(days=50), 18),
            repeat=Event.Repeat.NONE,
            banner_url="https://images.example.org/christmas-skit.jpg",
            is_public=True,
        )

        home = self.client.get(reverse("core:home"))
        self.assertEqual(home.context["featured_event"].event, christmas_skit)
        self.assertContains(home, christmas_skit.title)

        public_events = self.client.get(reverse("events:public"))
        self.assertContains(public_events, christmas_skit.title)

    def test_parent_registration_notifies_youth_ministry_portal(self):
        cache.clear()
        youth = Ministry.objects.get(slug="youth-kids-ministry")
        youth.cash_app = "$BethelYouth"
        youth.zelle = "youth@example.com"
        youth.save(update_fields=["cash_app", "zelle"])
        event = Event.objects.create(
            title="Kids Field Day", kind=Event.Kind.YOUTH, ministry=youth,
            start=aware(date.today() + timedelta(days=8)), repeat=Event.Repeat.NONE,
            is_public=True,
        )
        registration_url = reverse("events:public_register", args=[event.pk])
        registration_page = self.client.get(registration_url)
        self.assertContains(registration_page, "Register for")
        self.assertContains(registration_page, "$BethelYouth")
        self.assertContains(registration_page, "youth@example.com")
        self.assertContains(registration_page, "does not collect or process the payment")
        response = self.client.post(registration_url, {
            "parent_name": "Parent Example", "email": "parent@example.com",
            "phone": "404-555-0101", "children": "Sara, age 8; Noah, age 11",
            "notes": "First time attending.", "consent": "on", "website": "",
        })
        self.assertRedirects(response, reverse("events:public_detail", args=[event.pk]))
        inquiry = youth.inquiries.get(name="Parent Example")
        self.assertEqual(inquiry.status, "pending")
        self.assertIn("Kids Field Day", inquiry.area_interest)
        self.assertIn("Sara, age 8", inquiry.message)
        self.login("biniam")
        portal = self.client.get(reverse("core:portal"))
        self.assertContains(portal, "New ministry requests")
        self.assertContains(portal, "Parent Example")

    def test_registration_is_not_available_for_non_youth_event(self):
        event = Event.objects.create(
            title="General Meeting", kind=Event.Kind.MEETING,
            start=aware(date.today() + timedelta(days=3)), repeat=Event.Repeat.NONE,
            is_public=True,
        )
        self.assertEqual(self.client.get(reverse("events:public_register", args=[event.pk])).status_code, 404)

    def test_private_event_has_no_public_detail(self):
        event = Event.objects.create(
            title="Private planning meeting", start=aware(date.today() + timedelta(days=4)), is_public=False
        )
        self.assertEqual(self.client.get(reverse("events:public_detail", args=[event.pk])).status_code, 404)

    def test_completed_public_events_move_to_resource_archive(self):
        youth = Ministry.objects.get(slug="youth-kids-ministry")
        event_date = date.today() - timedelta(days=3)
        past = Event.objects.create(
            title="Kids Farm Day Reflection", kind=Event.Kind.YOUTH,
            ministry=youth, start=aware(event_date), repeat=Event.Repeat.NONE,
            description="Animals, a corn maze, and joyful fellowship.",
            banner_url="https://images.example.org/farm-day-flyer.jpg", is_public=True,
        )
        album = GalleryAlbum.objects.create(
            ministry=youth, title="Kids Farm Day", event_date=event_date,
            description="A joyful day at the farm.", is_public=True,
        )
        GalleryPhoto.objects.create(
            ministry=youth, album=album, caption="Friends in the corn maze",
            occasion=GalleryPhoto.Occasion.YOUTH, year=event_date.year,
            static_path="images/farm-day-test.webp", is_public=True,
        )
        Event.objects.create(
            title="Old weekly service", start=aware(date.today() - timedelta(days=30)),
            repeat=Event.Repeat.WEEKLY, is_public=True,
        )
        archive = self.client.get(reverse("public_resources:archive"))
        self.assertContains(archive, past.title)
        self.assertContains(archive, past.banner_url)
        self.assertContains(archive, "Animals, a corn maze")
        self.assertContains(archive, "View photo gallery")
        self.assertContains(archive, reverse("public_resources:album_detail", args=[album.slug]))
        self.assertNotContains(archive, "Old weekly service")
        self.assertRedirects(
            self.client.get(reverse("public_resources:list") + "?category=archive"),
            reverse("public_resources:archive"),
        )
        detail = self.client.get(reverse("events:public_detail", args=[past.pk]))
        self.assertContains(detail, "Looking back")
        self.assertNotContains(detail, "Register your children")
        album_page = self.client.get(reverse("public_resources:album_detail", args=[album.slug]))
        self.assertContains(album_page, album.title)
        self.assertContains(album_page, "Friends in the corn maze")

    def test_private_gallery_album_is_not_public(self):
        youth = Ministry.objects.get(slug="youth-kids-ministry")
        album = GalleryAlbum.objects.create(
            ministry=youth, title="Private album", event_date=date.today() - timedelta(days=1),
            is_public=False,
        )
        self.assertEqual(
            self.client.get(reverse("public_resources:album_detail", args=[album.slug])).status_code,
            404,
        )

    @override_settings(UPLOADS_ENABLED=False)
    def test_event_flyer_upload_is_persisted_and_served_from_database(self):
        self.login("abraham")
        flyer = test_image("kids-outdoor.jpg")
        response = self.client.post(reverse("events:new"), {
            "title": "Kids Outdoor Day", "kind": "youth",
            "date": (date.today() + timedelta(days=10)).isoformat(), "start_time": "13:00",
            "repeat": "none", "description": "Outdoor activities for children and families.",
            "is_public": "on", "flyer_upload": flyer,
        })
        event = Event.objects.get(title="Kids Outdoor Day")
        self.assertRedirects(response, event.get_absolute_url())
        self.assertEqual(event.banner_content_type, "image/jpeg")
        self.assertTrue(event.banner_blob)
        banner = self.client.get(reverse("events:public_banner", args=[event.pk]))
        self.assertEqual(banner.status_code, 200)
        self.assertEqual(banner["Content-Type"], "image/jpeg")
        self.assertTrue(banner.content.startswith(b"\xff\xd8\xff"))

    @override_settings(UPLOADS_ENABLED=False)
    def test_event_flyer_rejects_disguised_non_image(self):
        self.login("abraham")
        fake = SimpleUploadedFile("flyer.png", b"not really an image", content_type="image/png")
        response = self.client.post(reverse("events:new"), {
            "title": "Unsafe upload", "kind": "youth",
            "date": (date.today() + timedelta(days=10)).isoformat(), "start_time": "13:00",
            "repeat": "none", "is_public": "on", "flyer_upload": fake,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Upload a valid JPG, PNG, or WebP image")
        self.assertFalse(Event.objects.filter(title="Unsafe upload").exists())


class AnnouncementSubmissionWorkflowTest(SeededTestCase):
    def sunday(self):
        today = date.today()
        return today + timedelta(days=(6 - today.weekday()) % 7)

    def test_ministry_leader_submits_and_elder_approves(self):
        choir = Ministry.objects.get(name="Choir Ministry")
        sunday = self.sunday()
        self.login("kibrom")
        response = self.client.post(reverse("events:submission_new"), {
            "ministry": choir.pk,
            "target_sunday": sunday.isoformat(),
            "title": "Choir rehearsal reminder",
            "message": "Choir members should arrive at 9:30 AM.",
            "priority": AnnouncementSubmission.Priority.IMPORTANT,
        })
        self.assertRedirects(response, reverse("events:submission_list"))
        submission = AnnouncementSubmission.objects.get(title="Choir rehearsal reminder")
        self.assertEqual(submission.status, AnnouncementSubmission.Status.PENDING)
        self.assertEqual(submission.submitted_by.username, "kibrom")

        self.login("dawit")
        response = self.client.post(reverse("events:submission_review", args=[submission.pk]), {
            "decision": "approve", "reviewer_note": "Clear and ready.",
        })
        self.assertRedirects(response, reverse("events:submission_list"))
        submission.refresh_from_db()
        self.assertEqual(submission.status, AnnouncementSubmission.Status.APPROVED)
        self.assertEqual(submission.reviewed_by.username, "dawit")
        digest = self.client.get(reverse("events:announcements_date", args=[sunday.isoformat()]))
        self.assertContains(digest, "Choir rehearsal reminder")
        self.assertContains(digest, "Choir members should arrive")

    def test_changes_require_a_note_and_leader_can_resubmit(self):
        choir = Ministry.objects.get(name="Choir Ministry")
        submission = AnnouncementSubmission.objects.create(
            ministry=choir, target_sunday=self.sunday(), title="Choir update",
            message="Original wording", submitted_by=choir.leaders.first(),
        )
        self.login("dawit")
        self.client.post(reverse("events:submission_review", args=[submission.pk]), {"decision": "changes"})
        submission.refresh_from_db()
        self.assertEqual(submission.status, AnnouncementSubmission.Status.PENDING)
        self.client.post(reverse("events:submission_review", args=[submission.pk]), {
            "decision": "changes", "reviewer_note": "Please include the arrival time.",
        })
        submission.refresh_from_db()
        self.assertEqual(submission.status, AnnouncementSubmission.Status.CHANGES)

        self.login("kibrom")
        self.client.post(reverse("events:submission_edit", args=[submission.pk]), {
            "ministry": choir.pk, "target_sunday": self.sunday().isoformat(),
            "title": "Choir update", "message": "Please arrive at 9:30 AM.", "priority": "normal",
        })
        submission.refresh_from_db()
        self.assertEqual(submission.status, AnnouncementSubmission.Status.PENDING)
        self.assertEqual(submission.reviewer_note, "")

    def test_member_cannot_open_submission_workflow(self):
        from accounts.models import User

        User.objects.create_user("workflow-member", "workflow-member@example.org", "Bethel-Test-2026")
        self.login("workflow-member")
        self.assertEqual(self.client.get(reverse("events:submission_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("events:submission_new")).status_code, 403)

    def test_ready_digest_records_each_elder_acknowledgement(self):
        sunday = self.sunday()
        digest = SundayAnnouncementDigest.objects.create(
            sunday_date=sunday, status=SundayAnnouncementDigest.Status.READY,
        )
        self.login("dawit")
        response = self.client.post(
            reverse("events:announcements_date", args=[sunday.isoformat()]), {"action": "acknowledge"},
        )
        self.assertRedirects(response, reverse("events:announcements_date", args=[sunday.isoformat()]))
        acknowledgement = DigestAcknowledgement.objects.get(digest=digest)
        self.assertEqual(acknowledgement.elder.username, "dawit")
        self.client.post(
            reverse("events:announcements_date", args=[sunday.isoformat()]), {"action": "acknowledge"},
        )
        self.assertEqual(DigestAcknowledgement.objects.filter(digest=digest, elder=acknowledgement.elder).count(), 1)

    def test_elder_can_set_deadline_and_email_missing_ministries(self):
        from accounts.models import User

        sunday = self.sunday()
        User.objects.filter(username="kibrom").update(email="choir-leader@example.org")
        custom_deadline = datetime.combine(sunday - timedelta(days=3), time(19, 30))
        self.login("dawit")
        response = self.client.post(reverse("events:announcements_date", args=[sunday.isoformat()]), {
            "action": "deadline", "submission_deadline": custom_deadline.strftime("%Y-%m-%dT%H:%M"),
        })
        self.assertRedirects(response, reverse("events:announcements_date", args=[sunday.isoformat()]))
        digest = SundayAnnouncementDigest.objects.get(sunday_date=sunday)
        self.assertEqual(timezone.localtime(digest.submission_deadline).replace(tzinfo=None), custom_deadline)

        page = self.client.get(reverse("events:announcements_date", args=[sunday.isoformat()]))
        self.assertGreater(len(page.context["missing_ministries"]), 0)
        self.client.post(reverse("events:announcements_date", args=[sunday.isoformat()]), {"action": "remind"})
        self.assertGreater(len(mail.outbox), 0)
        self.assertIn("Action needed: Sunday announcements", mail.outbox[0].subject)

    def test_elder_can_reorder_approved_announcements(self):
        from accounts.models import User

        sunday = self.sunday()
        choir = Ministry.objects.get(name="Choir Ministry")
        submitter = User.objects.get(username="kibrom")
        first = AnnouncementSubmission.objects.create(
            ministry=choir, target_sunday=sunday, title="First", message="First message",
            submitted_by=submitter, status=AnnouncementSubmission.Status.APPROVED, display_order=1,
        )
        second = AnnouncementSubmission.objects.create(
            ministry=choir, target_sunday=sunday, title="Second", message="Second message",
            submitted_by=submitter, status=AnnouncementSubmission.Status.APPROVED, display_order=2,
        )
        self.login("dawit")
        self.client.post(reverse("events:announcements_date", args=[sunday.isoformat()]), {"move_down": first.pk})
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.display_order, second.display_order), (2, 1))
        page = self.client.get(reverse("events:announcements_date", args=[sunday.isoformat()]))
        self.assertEqual(list(page.context["approved_submissions"]), [second, first])


class ActivitiesPageTest(SeededTestCase):
    def test_leader_sees_only_own_ministry_activities(self):
        self.login("kibrom")
        r = self.client.get(reverse("activities") + "?period=all")
        names = {a.ministry.name for a in r.context["activities"]}
        self.assertEqual(names, {"Choir Ministry"})
        self.login("dawit")
        r = self.client.get(reverse("activities") + "?period=all")
        self.assertGreater(len({a.ministry.name for a in r.context["activities"]}), 1)

    def test_csv(self):
        self.login("abraham")
        r = self.client.get(reverse("activities") + "?export=csv")
        self.assertIn(b"Date,Ministry,Title", r.content)


class ResourceTest(SeededTestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media)
        self.override.enable()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def titles(self, username):
        self.login(username)
        return {r.title for r in self.client.get(reverse("resources:list")).context["resources"]}

    def test_audience_rules(self):
        from accounts.models import User

        User.objects.create_user("plain", "p@example.com", "Bethel-Test-2026")
        member = self.titles("plain")
        self.assertIn("Building fund one-page summary", member)
        self.assertNotIn("Elders' meeting minutes folder", member)
        choir_leader = self.titles("kibrom")
        self.assertIn("Elders' meeting minutes folder", choir_leader)  # leadership-wide
        self.assertNotIn("Sunday school lesson plans — Fall", choir_leader)  # youth ministry only
        self.assertIn("Sunday school lesson plans — Fall", self.titles("biniam"))
        self.assertIn("Sunday school lesson plans — Fall", self.titles("dawit"))  # elders see all

    def test_upload_and_protected_download(self):
        self.login("biniam")
        youth = Ministry.objects.get(name="Youth & Kids Ministry")
        f = SimpleUploadedFile("permission-slip.pdf", b"%PDF-1.4 test", content_type="application/pdf")
        r = self.client.post(reverse("resources:new"), {"title": "Retreat permission slip", "category": "form",
                                                         "ministry": youth.pk, "audience": "ministry", "file": f})
        self.assertRedirects(r, reverse("resources:list"))
        res = Resource.objects.get(title="Retreat permission slip")
        r = self.client.get(reverse("resources:download", args=[res.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 test")
        self.login("kibrom")  # different ministry: cannot download
        self.assertEqual(self.client.get(reverse("resources:download", args=[res.pk])).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("resources:download", args=[res.pk])).status_code, 302)  # to login

    def test_rejects_bad_files_and_empty(self):
        self.login("abraham")
        r = self.client.post(reverse("resources:new"), {"title": "Nothing", "category": "document", "audience": "members"})
        self.assertContains(r, "Attach a file or add a link")
        f = SimpleUploadedFile("evil.exe", b"MZ", content_type="application/octet-stream")
        r = self.client.post(reverse("resources:new"), {"title": "Exe", "category": "document", "audience": "members", "file": f})
        self.assertContains(r, "not allowed")

    def test_member_cannot_add(self):
        from accounts.models import User

        User.objects.create_user("plain", "p@example.com", "Bethel-Test-2026")
        self.login("plain")
        self.assertEqual(self.client.get(reverse("resources:new")).status_code, 403)


class LeadershipDecisionCenterTest(SeededTestCase):
    def directive_data(self, ministry=None, **overrides):
        data = {
            "title": "Coordinate the annual family conference",
            "kind": LeadershipDirective.Kind.DIRECTIVE,
            "priority": LeadershipDirective.Priority.IMPORTANT,
            "summary": "All participating ministries will use one approved schedule and communication plan.",
            "required_action": "Confirm a ministry representative and submit the program by the due date.",
            "effective_date": date.today().isoformat(),
            "due_date": (date.today() + timedelta(days=14)).isoformat(),
            "acknowledgement_required": "on",
            "action": "publish",
        }
        if ministry:
            data["affected_ministries"] = [ministry.pk]
        data.update(overrides)
        return data

    def test_elder_publishes_to_affected_ministry_and_leader_acknowledges(self):
        choir = Ministry.objects.get(name="Choir Ministry")
        self.login("dawit")
        response = self.client.post(
            reverse("events:leadership_new"), self.directive_data(choir)
        )
        directive = LeadershipDirective.objects.get(title__startswith="Coordinate")
        self.assertRedirects(response, reverse("events:leadership_detail", args=[directive.pk]))
        self.assertEqual(directive.status, LeadershipDirective.Status.PUBLISHED)
        self.assertEqual(directive.published_by.username, "dawit")
        self.assertEqual(list(directive.affected_ministries.all()), [choir])

        self.login("kibrom")
        center = self.client.get(reverse("events:leadership_center"))
        self.assertContains(center, directive.title)
        detail = self.client.get(reverse("events:leadership_detail", args=[directive.pk]))
        self.assertContains(detail, "Your acknowledgement")
        acknowledged = self.client.post(
            reverse("events:leadership_acknowledge", args=[directive.pk]),
            {"status": DirectiveAcknowledgement.Status.STARTED, "note": "Choir representative assigned."},
        )
        self.assertRedirects(acknowledged, reverse("events:leadership_detail", args=[directive.pk]))
        record = directive.acknowledgements.get(user__username="kibrom")
        self.assertEqual(record.status, DirectiveAcknowledgement.Status.STARTED)

        self.login("biniam")
        self.assertNotContains(self.client.get(reverse("events:leadership_center")), directive.title)
        self.assertEqual(
            self.client.get(reverse("events:leadership_detail", args=[directive.pk])).status_code, 404
        )

    def test_drafts_are_leadership_only_and_leaders_cannot_issue_directives(self):
        choir = Ministry.objects.get(name="Choir Ministry")
        self.login("girmay")
        self.client.post(
            reverse("events:leadership_new"),
            self.directive_data(choir, title="Private council draft", action="draft"),
        )
        draft = LeadershipDirective.objects.get(title="Private council draft")
        self.assertEqual(draft.status, LeadershipDirective.Status.DRAFT)

        self.login("kibrom")
        self.assertNotContains(self.client.get(reverse("events:leadership_center")), draft.title)
        self.assertEqual(self.client.get(reverse("events:leadership_new")).status_code, 403)

    def test_clarification_requires_note_and_plain_member_has_no_access(self):
        from accounts.models import User

        choir = Ministry.objects.get(name="Choir Ministry")
        directive = LeadershipDirective.objects.create(
            title="Confirm rehearsal access", summary="Use the approved facility schedule.",
            status=LeadershipDirective.Status.PUBLISHED, effective_date=date.today(),
            acknowledgement_required=True,
        )
        directive.affected_ministries.add(choir)
        self.login("kibrom")
        response = self.client.post(
            reverse("events:leadership_acknowledge", args=[directive.pk]),
            {"status": DirectiveAcknowledgement.Status.CLARIFICATION, "note": ""},
            follow=True,
        )
        self.assertContains(response, "Explain what clarification or support is needed")
        self.assertFalse(directive.acknowledgements.exists())

        User.objects.create_user("leadership-plain", password="Bethel-Test-2026")
        self.login("leadership-plain")
        self.assertEqual(self.client.get(reverse("events:leadership_center")).status_code, 403)


class EventRSVPTest(SeededTestCase):
    def setUp(self):
        cache.clear()
        self.event = Event.objects.create(
            title="Christmas Night",
            start=aware(date.today() + timedelta(days=20), 18),
            location="Church sanctuary",
            is_public=True,
            rsvp_enabled=True,
            rsvp_deadline=date.today() + timedelta(days=18),
        )

    def rsvp_data(self, **overrides):
        data = {
            "name": "Meri Habtom",
            "email": "MERI@example.com",
            "phone": "404-555-0100",
            "attendance": EventRSVP.Attendance.GOING,
            "party_size": "3",
            "note": "We look forward to joining.",
            "website": "",
        }
        data.update(overrides)
        return data

    def test_public_event_shows_rsvp_and_submission_creates_response(self):
        detail = self.client.get(reverse("events:public_detail", args=[self.event.pk]))
        self.assertContains(detail, "Reserve your place")
        self.assertContains(detail, "Yes, I’ll be there")
        response = self.client.post(
            reverse("events:public_rsvp", args=[self.event.pk]), self.rsvp_data()
        )
        self.assertRedirects(response, reverse("events:public_detail", args=[self.event.pk]))
        rsvp = EventRSVP.objects.get(event=self.event)
        self.assertEqual(rsvp.email, "meri@example.com")
        self.assertEqual(rsvp.party_size, 3)

    def test_public_event_renders_structured_program_itinerary(self):
        self.event.program_schedule = (
            "6:00 – 6:10 PM | Opening Prayer & Christmas Blessing | Pastor\n"
            "6:10 – 6:15 PM | Welcoming Guests & Introduction | MC"
        )
        self.event.save(update_fields=["program_schedule"])
        detail = self.client.get(reverse("events:public_detail", args=[self.event.pk]))
        self.assertContains(detail, "Event itinerary")
        self.assertContains(detail, "Opening Prayer &amp; Christmas Blessing")
        self.assertContains(detail, "6:00 – 6:10 PM")
        self.assertContains(detail, "Pastor")

    def test_same_email_updates_instead_of_duplicating(self):
        url = reverse("events:public_rsvp", args=[self.event.pk])
        self.client.post(url, self.rsvp_data())
        self.client.post(url, self.rsvp_data(
            email="meri@example.com", attendance=EventRSVP.Attendance.MAYBE,
            party_size="2", note="We will confirm soon.",
        ))
        self.assertEqual(EventRSVP.objects.filter(event=self.event).count(), 1)
        rsvp = EventRSVP.objects.get(event=self.event)
        self.assertEqual(rsvp.attendance, EventRSVP.Attendance.MAYBE)
        self.assertEqual(rsvp.party_size, 2)

    def test_closed_or_disabled_event_does_not_accept_rsvp(self):
        self.event.rsvp_deadline = date.today() - timedelta(days=1)
        self.event.save(update_fields=["rsvp_deadline"])
        response = self.client.get(reverse("events:public_rsvp", args=[self.event.pk]))
        self.assertRedirects(response, reverse("events:public_detail", args=[self.event.pk]))
        self.assertFalse(EventRSVP.objects.exists())

    def test_authorized_manager_sees_private_attendee_totals(self):
        from accounts.models import User

        admin = User.objects.get(username="abraham")
        self.event.created_by = admin
        self.event.save(update_fields=["created_by"])
        EventRSVP.objects.create(
            event=self.event, name="Family One", email="one@example.com", party_size=4,
        )
        EventRSVP.objects.create(
            event=self.event, name="Family Two", email="two@example.com", party_size=2,
            attendance=EventRSVP.Attendance.MAYBE,
        )
        self.login("abraham")
        page = self.client.get(reverse("events:rsvp_list", args=[self.event.pk]))
        self.assertContains(page, "4")
        self.assertContains(page, "one@example.com")
        self.assertContains(page, "Family Two")

        self.login("biniam")
        self.assertEqual(
            self.client.get(reverse("events:rsvp_list", args=[self.event.pk])).status_code, 403
        )
