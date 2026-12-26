from io import BytesIO
from datetime import date, timedelta

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import MinistryAccessRequest, User
from core.models import HeroImage
from resources.models import Resource

from .models import Activity, BirthdayCelebration, BirthdayReaction, BirthdayWish, ChildProfile, GalleryAlbum, GalleryPhoto, InquiryBlockRule, Ministry, MinistryAnnouncement, MinistryInquiry, MinistryInquiryResponse, MinistryMemberSpotlight, PromotionRecognition, StudentAchievement, StockIdentificationForm, StockIdentificationItem


def test_jpeg(name="IMG_1234.jpg", size=(3000, 2200)):
    from PIL import Image

    output = BytesIO()
    Image.new("RGB", size, (48, 92, 138)).save(output, format="JPEG", quality=98)
    return SimpleUploadedFile(name, output.getvalue(), content_type="image/jpeg")


class PublicMinistryTests(TestCase):
    def setUp(self):
        self.ministry = Ministry.objects.create(
            name="Youth & Kids Ministry", slug="youth-kids-ministry", description="Faith and discipleship."
        )

    def test_public_pages_do_not_require_login(self):
        for url in (
            reverse("public_ministries:list"),
            reverse("public_ministries:detail", args=[self.ministry.slug]),
            reverse("public_ministries:contact", args=[self.ministry.slug]),
            reverse("public_ministries:join", args=[self.ministry.slug]),
            reverse("core:public_activities"),
            reverse("public_resources:list"),
        ):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_farm_day_story_is_published_in_activities(self):
        album = GalleryAlbum.objects.create(
            ministry=self.ministry, title="Farm Day at Pettit Creek Farms",
            slug="farm-day-at-pettit-creek-farms", event_date="2026-10-24",
            location="Pettit Creek Farms", description="Animals, games, and fellowship.",
        )
        GalleryPhoto.objects.create(
            ministry=self.ministry, album=album, caption="Farm Day welcome", occasion="outdoor",
            year=2026, static_path="activity-images/farm-day/farm-day-01.webp",
            content_type="image/webp", filename="farm-day-01.webp",
        )
        response = self.client.get(reverse("core:public_activities"))
        self.assertContains(response, "Farm Day at Pettit Creek Farms")
        self.assertContains(response, "October 24, 2026")
        self.assertContains(response, "farm-day-01.webp")
        self.assertContains(response, "View all 1 photos")
        self.assertContains(response, reverse("core:public_activity_album", args=[album.slug]))

    def test_activity_gallery_filters_event_albums(self):
        choir = Ministry.objects.create(name="Choir Ministry", slug="choir-ministry")
        farm = GalleryAlbum.objects.create(
            ministry=self.ministry, title="Farm Day", event_date=date(2026, 10, 24), location="Pettit Creek",
        )
        worship = GalleryAlbum.objects.create(
            ministry=choir, title="Christmas Worship", event_date=date(2025, 12, 21),
        )
        GalleryPhoto.objects.create(ministry=self.ministry, album=farm, caption="At the farm", occasion="outdoor", year=2026)
        GalleryPhoto.objects.create(ministry=choir, album=worship, caption="Choir worship", occasion="worship", year=2025)

        response = self.client.get(reverse("core:public_activities"), {
            "ministry": self.ministry.slug, "occasion": "outdoor", "year": "2026",
        })
        self.assertContains(response, "Farm Day")
        self.assertNotContains(response, "Christmas Worship")
        self.assertContains(response, "<strong>1</strong><span>event</span>", html=True)
        self.assertContains(response, "<strong>1</strong><span>photo</span>", html=True)

    def test_public_activity_album_opens_only_public_photos(self):
        album = GalleryAlbum.objects.create(ministry=self.ministry, title="Church Picnic", event_date=date(2026, 6, 6))
        GalleryPhoto.objects.create(ministry=self.ministry, album=album, caption="Public picnic", occasion="fellowship", year=2026)
        GalleryPhoto.objects.create(ministry=self.ministry, album=album, caption="Private picnic", occasion="fellowship", year=2026, is_public=False)

        response = self.client.get(reverse("core:public_activity_album", args=[album.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Public picnic")
        self.assertNotContains(response, "Private picnic")
        self.assertContains(response, "Activities &amp; galleries")

    def test_public_album_and_individual_photo_are_shareable(self):
        album = GalleryAlbum.objects.create(
            ministry=self.ministry, title="Church Picnic", event_date=date(2026, 6, 6),
            description="A joyful day together.",
        )
        photo = GalleryPhoto.objects.create(
            ministry=self.ministry, album=album, caption="Families enjoying the picnic",
            occasion="fellowship", year=2026, image_blob=b"photo", content_type="image/jpeg",
            filename="picnic.jpg",
        )
        album_page = self.client.get(reverse("core:public_activity_album", args=[album.slug]))
        self.assertContains(album_page, photo.get_public_url())
        self.assertContains(album_page, "Share this photo")
        self.assertContains(album_page, "Donate to Bethel")
        photo_page = self.client.get(photo.get_public_url())
        self.assertEqual(photo_page.status_code, 200)
        self.assertContains(photo_page, "Families enjoying the picnic")
        self.assertContains(photo_page, 'property="og:image"')
        self.assertContains(photo_page, photo.get_image_url())

    def test_photo_in_private_album_cannot_be_shared_or_fetched_publicly(self):
        album = GalleryAlbum.objects.create(ministry=self.ministry, title="Private album", is_public=False)
        photo = GalleryPhoto.objects.create(
            ministry=self.ministry, album=album, caption="Private photo", occasion="fellowship",
            year=2026, image_blob=b"private", content_type="image/jpeg", filename="private.jpg",
        )
        self.assertEqual(self.client.get(photo.get_public_url()).status_code, 404)
        self.assertEqual(self.client.get(photo.get_image_url()).status_code, 404)

    def test_photo_in_private_activity_cannot_be_shared_or_fetched_publicly(self):
        activity = Activity.objects.create(
            ministry=self.ministry,
            title="Private gathering",
            date=date.today(),
            is_public=False,
        )
        photo = GalleryPhoto.objects.create(
            ministry=self.ministry,
            activity=activity,
            image_blob=b"private",
            content_type="image/jpeg",
            filename="private-activity.jpg",
            occasion="fellowship",
            year=2026,
            is_public=True,
        )
        self.assertEqual(self.client.get(photo.get_public_url()).status_code, 404)
        self.assertEqual(self.client.get(photo.get_image_url()).status_code, 404)

    def test_choir_and_youth_photos_appear_on_public_pages(self):
        choir = Ministry.objects.create(name="Choir Ministry", slug="choir-ministry")
        women = Ministry.objects.create(name="Women Service", slug="women-service")
        listing = self.client.get(reverse("public_ministries:list"))
        self.assertContains(listing, "KidsYouth4.jpg")
        self.assertContains(listing, "choir4.jpg")
        youth_detail = self.client.get(self.ministry.get_public_url())
        self.assertContains(youth_detail, "kidsYouth1.jpg")
        self.assertContains(youth_detail, "KidsYouth2.jpg")
        choir_detail = self.client.get(choir.get_public_url())
        self.assertContains(choir_detail, "choir1.jpg")
        self.assertContains(choir_detail, "choir3.jpg")
        self.assertContains(self.client.get(women.get_public_url()), "women1.jpg")

    def test_managed_directory_and_story_images_replace_static_fallbacks(self):
        card = HeroImage.objects.create(
            placement=f"ministry-card:{self.ministry.slug}", image_blob=b"card",
            content_type="image/jpeg", filename="youth-card.jpg", alt_text="Youth ministry gathering",
        )
        story = HeroImage.objects.create(
            placement=f"ministry-story:{self.ministry.slug}", image_blob=b"story",
            content_type="image/jpeg", filename="youth-story.jpg", alt_text="Children learning together",
        )
        listing = self.client.get(reverse("public_ministries:list"))
        self.assertContains(listing, card.image_url)
        self.assertContains(listing, "Youth ministry gathering")
        detail = self.client.get(self.ministry.get_public_url())
        self.assertContains(detail, story.image_url)
        self.assertContains(detail, "Children learning together")
        self.assertNotContains(detail, "KidsYouth2.jpg")

    def test_public_ministry_page_has_member_placeholders(self):
        response = self.client.get(self.ministry.get_public_url())
        self.assertContains(response, "Meet the ministry")
        self.assertContains(response, "Our ministry family", count=2)

    def test_ministry_page_uses_compact_event_album_previews(self):
        album = GalleryAlbum.objects.create(
            ministry=self.ministry, title="Youth Fellowship", event_date=date(2026, 9, 12),
            description="A joyful ministry gathering.",
        )
        GalleryPhoto.objects.create(
            ministry=self.ministry, album=album, caption="Friends gathering", occasion="youth", year=2026,
        )
        GalleryPhoto.objects.create(
            ministry=self.ministry, album=album, caption="Worship together", occasion="youth", year=2026,
        )

        response = self.client.get(self.ministry.get_public_url())
        self.assertContains(response, "Stories, organized by event.")
        self.assertContains(response, "Youth Fellowship")
        self.assertContains(response, "2 photos")
        self.assertContains(response, reverse("core:public_activity_album", args=[album.slug]))
        self.assertNotContains(response, "Worship together")

    def test_leader_publishes_guardian_approved_student_recognition(self):
        leader = User.objects.create_user("achievementlead", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.client.force_login(leader)
        response = self.client.post(reverse("ministries:achievement_new", args=[self.ministry.slug]), {
            "student_name": "Sara T.", "kind": "academic",
            "recognition_title": "Principal’s List", "recognition_date": "2026-11-05",
            "academic_year": "2026–2027", "message": "We celebrate your faithful work and perseverance.",
            "visibility": "public", "consent_confirmed": "on", "is_active": "on",
            "image": test_jpeg("student-recognition.jpg"),
        })
        achievement = StudentAchievement.objects.get(student_name="Sara T.")
        self.assertRedirects(response, reverse("ministries:achievement_list"))
        self.assertTrue(achievement.image_blob)
        self.assertLess(len(achievement.image_blob), 1024 * 1024)

        public = self.client.get(reverse("public_ministries:achievement_list"))
        self.assertContains(public, "Sara T.")
        self.assertContains(public, "Principal’s List")
        self.assertNotContains(public, "school name: ")
        self.assertContains(self.client.get(reverse("core:home")), "Kids Achievement Corner")
        image = self.client.get(achievement.get_public_image_url())
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image["Content-Type"], "image/jpeg")

    def test_student_recognition_requires_consent_and_respects_members_only_visibility(self):
        leader = User.objects.create_user("privateachievementlead", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.client.force_login(leader)
        url = reverse("ministries:achievement_new", args=[self.ministry.slug])
        base = {
            "student_name": "Noah B.", "kind": "character", "recognition_title": "Kindness Award",
            "recognition_date": "2026-11-04", "visibility": "members", "is_active": "on",
        }
        rejected = self.client.post(url, base)
        self.assertEqual(rejected.status_code, 200)
        self.assertContains(rejected, "Parent or legal guardian consent is required")
        self.assertFalse(StudentAchievement.objects.exists())

        self.client.post(url, {**base, "consent_confirmed": "on", "image": test_jpeg("private.jpg")})
        achievement = StudentAchievement.objects.get()
        portal = self.client.get(reverse("ministries:achievement_list"))
        self.assertContains(portal, "Noah B.")
        self.client.logout()
        public = self.client.get(reverse("public_ministries:achievement_list"))
        self.assertNotContains(public, "Noah B.")
        self.assertEqual(self.client.get(achievement.get_public_image_url()).status_code, 404)

    def test_leader_creates_public_member_spotlight_with_optional_photo(self):
        leader = User.objects.create_user("spotlightlead", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.client.force_login(leader)
        response = self.client.post(reverse("ministries:member_spotlight_new", args=[self.ministry.slug]), {
            "display_name": "Sara T.", "role": "Youth volunteer",
            "short_message": "Serving together has helped my faith grow.",
            "sort_order": "1", "is_public": "on", "consent_confirmed": "on",
            "image": test_jpeg("sara-portrait.jpg"),
        })
        spotlight = MinistryMemberSpotlight.objects.get(display_name="Sara T.")
        self.assertRedirects(response, f"{self.ministry.get_absolute_url()}#member-spotlights")
        self.assertTrue(spotlight.image_blob)
        self.assertLess(len(spotlight.image_blob), 1024 * 1024)
        public = self.client.get(self.ministry.get_public_url())
        self.assertContains(public, "Sara T.")
        self.assertContains(public, "Serving together has helped my faith grow.")
        image = self.client.get(spotlight.get_image_url())
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image["Content-Type"], "image/jpeg")

    def test_draft_member_spotlight_and_image_are_not_public(self):
        spotlight = MinistryMemberSpotlight.objects.create(
            ministry=self.ministry, display_name="Draft Member", short_message="Not approved yet.",
            image_blob=b"private-image", image_content_type="image/jpeg", is_public=False,
        )
        public = self.client.get(self.ministry.get_public_url())
        self.assertNotContains(public, "Draft Member")
        self.assertEqual(self.client.get(spotlight.get_image_url()).status_code, 404)

    def test_public_member_profile_requires_photo_and_message_permission(self):
        leader = User.objects.create_user("consentlead", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.client.force_login(leader)
        response = self.client.post(reverse("ministries:member_spotlight_new", args=[self.ministry.slug]), {
            "display_name": "Permission Needed", "role": "Volunteer",
            "short_message": "My personal ministry message.", "sort_order": "1", "is_public": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Confirm permission before publishing")
        self.assertFalse(MinistryMemberSpotlight.objects.filter(display_name="Permission Needed").exists())

    def test_leader_uploads_captioned_grouped_gallery_photo(self):
        leader = User.objects.create_user("gallerylead", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.client.force_login(leader)
        photo_file = test_jpeg("conference.jpg")
        response = self.client.post(reverse("ministries:gallery", args=[self.ministry.slug]), {
            "caption": "Youth conference worship", "occasion": "conference", "year": "2026",
            "is_public": "on", "image": photo_file,
        })
        self.assertRedirects(response, reverse("ministries:gallery", args=[self.ministry.slug]))
        photo = GalleryPhoto.objects.get(caption="Youth conference worship")
        management = self.client.get(reverse("ministries:gallery", args=[self.ministry.slug]))
        self.assertContains(
            management,
            reverse("ministries:gallery_photo_edit", args=[self.ministry.slug, photo.pk]),
        )
        self.assertContains(management, "Edit photo")
        public = self.client.get(reverse("core:public_activities"))
        self.assertContains(public, "Conference")
        self.assertContains(public, "2026")
        self.assertContains(public, "Youth conference worship")
        image = self.client.get(photo.get_image_url())
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image["Content-Type"], "image/jpeg")
        other = Ministry.objects.create(name="Other Ministry")
        self.assertEqual(self.client.get(reverse("ministries:gallery", args=[other.slug])).status_code, 403)

    def test_photo_gallery_is_available_from_activity_portal(self):
        leader = User.objects.create_user("hublead", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.client.force_login(leader)
        portal = self.client.get(reverse("core:portal"))
        self.assertContains(portal, "Photo gallery")
        self.assertEqual(self.client.get(reverse("ministries:gallery_hub")).status_code, 200)
        photo_file = test_jpeg("outdoor.jpg")
        response = self.client.post(reverse("ministries:gallery_hub"), {
            "ministry": self.ministry.pk, "caption": "Children outdoors", "occasion": "outdoor",
            "year": "2026", "is_public": "on", "image": photo_file,
        })
        self.assertRedirects(response, reverse("ministries:gallery_hub"))
        self.assertTrue(GalleryPhoto.objects.filter(caption="Children outdoors", ministry=self.ministry).exists())

    def test_leader_can_create_edit_and_delete_gallery_album(self):
        leader = User.objects.create_user("albumlead", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.client.force_login(leader)
        response = self.client.post(reverse("ministries:gallery_album_new"), {
            "ministry": self.ministry.pk, "title": "Autumn Fellowship", "event_date": "2026-10-24",
            "location": "Pettit Creek Farms", "description": "A joyful day.", "is_public": "on",
        })
        self.assertRedirects(response, reverse("ministries:gallery_hub"))
        album = GalleryAlbum.objects.get(title="Autumn Fellowship")
        self.assertEqual(album.ministry, self.ministry)
        response = self.client.post(reverse("ministries:gallery_album_edit", args=[album.pk]), {
            "ministry": self.ministry.pk, "title": "Farm Fellowship", "event_date": "2026-10-24",
            "location": "Pettit Creek Farms", "description": "Updated.", "is_public": "on",
        })
        self.assertRedirects(response, reverse("ministries:gallery_hub"))
        album.refresh_from_db()
        self.assertEqual(album.title, "Farm Fellowship")
        self.assertRedirects(
            self.client.post(reverse("ministries:gallery_album_delete", args=[album.pk])),
            reverse("ministries:gallery_hub"),
        )
        self.assertFalse(GalleryAlbum.objects.filter(pk=album.pk).exists())

    def test_batch_upload_optimizes_and_adds_photo_to_album(self):
        leader = User.objects.create_user("batchlead", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        album = GalleryAlbum.objects.create(
            ministry=self.ministry, title="Autumn Fellowship", event_date="2026-10-24",
            is_public=True, created_by=leader,
        )
        self.client.force_login(leader)
        response = self.client.post(reverse("ministries:gallery_batch_upload"), {
            "ministry": self.ministry.pk, "album": album.pk, "occasion": "outdoor",
            "year": "2026", "is_public": "on", "caption": "Autumn Fellowship — Photo 1",
            "image": test_jpeg(),
        })
        self.assertEqual(response.status_code, 201)
        photo = album.photos.get()
        self.assertEqual(photo.caption, "Autumn Fellowship — Photo 1")
        self.assertEqual(photo.content_type, "image/jpeg")
        self.assertLess(len(photo.image_blob), 1024 * 1024)
        self.assertTrue(photo.is_public)

    def test_batch_upload_cannot_use_another_ministry_album(self):
        leader = User.objects.create_user("restrictedbatch", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        other = Ministry.objects.create(name="Other Ministry")
        album = GalleryAlbum.objects.create(ministry=other, title="Private team album", is_public=True)
        self.client.force_login(leader)
        response = self.client.post(reverse("ministries:gallery_batch_upload"), {
            "ministry": self.ministry.pk, "album": album.pk, "occasion": "outdoor", "year": "2026",
            "image": test_jpeg(),
        })
        self.assertEqual(response.status_code, 404)
        self.assertFalse(GalleryPhoto.objects.filter(album=album).exists())

    def test_ministry_leader_can_attach_photo_to_activity(self):
        leader = User.objects.create_user("activityphoto", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.client.force_login(leader)
        photo_file = test_jpeg("bible-study.jpg")
        response = self.client.post(reverse("ministries:activity_new", args=[self.ministry.slug]), {
            "title": "Youth Bible study", "kind": "class", "date": "2026-10-25",
            "attendance": "18", "volunteer_hours": "2", "summary": "Studied together.",
            "is_public": "on", "image": photo_file, "image_caption": "Youth studying the Bible",
        })
        self.assertRedirects(response, self.ministry.get_absolute_url())
        activity = Activity.objects.get(title="Youth Bible study")
        photo = activity.gallery_photos.get()
        self.assertEqual(photo.ministry, self.ministry)
        self.assertTrue(photo.is_public)
        self.assertContains(self.client.get(reverse("core:public_activities")), "Youth studying the Bible")

    def test_contact_and_join_requests_are_saved_without_privileges(self):
        for kind in ("contact", "join"):
            response = self.client.post(
                reverse(f"public_ministries:{kind}", args=[self.ministry.slug]),
                {"name": "Visitor", "email": "visitor@example.com", "area_interest": "Community service",
                 "message": "Please contact me."},
            )
            self.assertRedirects(response, self.ministry.get_public_url())
        self.assertEqual(MinistryInquiry.objects.filter(ministry=self.ministry).count(), 2)
        self.assertEqual(set(MinistryInquiry.objects.values_list("status", flat=True)), {"pending"})
        self.assertEqual(MinistryInquiry.objects.get(kind="join").area_interest, "Community service")

    def test_promotional_link_spam_is_quarantined(self):
        response = self.client.post(
            reverse("public_ministries:contact", args=[self.ministry.slug]),
            {"name": "Promoter", "email": "sales@example.com", "message": "Buy now from our shop. We restock after payment. Visit https://spam-shop.example"},
        )
        self.assertRedirects(response, self.ministry.get_public_url())
        inquiry = MinistryInquiry.objects.get(email="sales@example.com")
        self.assertEqual(inquiry.status, MinistryInquiry.Status.SPAM)
        self.assertGreaterEqual(inquiry.spam_score, 6)


class BirthdayWallTests(TestCase):
    def setUp(self):
        self.ministry = Ministry.objects.create(name="Youth & Kids Ministry", slug="youth-kids-ministry")
        self.other_ministry = Ministry.objects.create(name="Choir Ministry", slug="choir-ministry")
        self.leader = User.objects.create_user("youthleader", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        self.leader.led_ministries.add(self.ministry)
        self.member = User.objects.create_user("churchmember", password="Valid-Test-Pass-42", role=User.Role.MEMBER)
        self.other_leader = User.objects.create_user("choirleader", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        self.other_leader.led_ministries.add(self.other_ministry)
        self.celebration = BirthdayCelebration.objects.create(
            ministry=self.ministry, member_name="Miriam T.", celebration_date="2026-11-08",
            message="May God bless your new year of life.", consent_confirmed=True, created_by=self.leader,
        )

    def test_birthday_wall_requires_membership_login(self):
        for url in (
            reverse("ministries:birthday_list"),
            reverse("ministries:birthday_detail", args=[self.celebration.pk]),
            reverse("ministries:birthday_image", args=[self.celebration.pk]),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response.url)

    def test_member_can_wish_react_and_share_but_cannot_manage(self):
        self.client.force_login(self.member)
        detail = self.client.get(self.celebration.get_absolute_url())
        self.assertContains(detail, "Happy Birthday")
        self.assertContains(detail, "Share on WhatsApp")
        self.assertContains(detail, "Share on Facebook")
        self.assertEqual(
            self.client.get(reverse("ministries:birthday_edit", args=[self.ministry.slug, self.celebration.pk])).status_code,
            403,
        )
        self.client.post(reverse("ministries:birthday_wish", args=[self.celebration.pk]), {"message": "Wishing you joy and blessings!"})
        self.assertTrue(BirthdayWish.objects.filter(celebration=self.celebration, author=self.member).exists())
        self.client.post(reverse("ministries:birthday_react", args=[self.celebration.pk]), {"kind": "celebrate"})
        self.assertEqual(BirthdayReaction.objects.get(user=self.member, celebration=self.celebration).kind, "celebrate")
        self.client.post(reverse("ministries:birthday_react", args=[self.celebration.pk]), {"kind": "love"})
        self.assertEqual(BirthdayReaction.objects.get(user=self.member, celebration=self.celebration).kind, "love")

    def test_ministry_leader_can_publish_optimized_photo_only_for_own_ministry(self):
        self.client.force_login(self.leader)
        response = self.client.post(reverse("ministries:birthday_new", args=[self.ministry.slug]), {
            "member_name": "Samuel B.", "celebration_date": "2026-11-12",
            "message": "We celebrate you!", "visibility": "members", "consent_confirmed": "on", "is_active": "on",
            "image": test_jpeg("samuel-birthday.jpg"),
        })
        created = BirthdayCelebration.objects.get(member_name="Samuel B.")
        self.assertRedirects(response, created.get_absolute_url())
        self.assertLess(len(created.image_blob), 1024 * 1024)
        self.assertEqual(created.image_content_type, "image/jpeg")
        self.assertEqual(self.client.get(created.get_image_url()).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("ministries:birthday_new", args=[self.other_ministry.slug])).status_code,
            403,
        )

    def test_consent_is_required_and_photo_is_private(self):
        self.client.force_login(self.leader)
        response = self.client.post(reverse("ministries:birthday_new", args=[self.ministry.slug]), {
            "member_name": "No Consent", "celebration_date": "2026-11-12", "visibility": "public", "is_active": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Consent is required")
        self.assertFalse(BirthdayCelebration.objects.filter(member_name="No Consent").exists())
        self.client.logout()
        self.assertEqual(self.client.get(self.celebration.get_image_url()).status_code, 302)

    def test_only_author_or_ministry_manager_can_remove_wish(self):
        wish = BirthdayWish.objects.create(celebration=self.celebration, author=self.member, message="Happy birthday!")
        self.client.force_login(self.other_leader)
        self.assertEqual(
            self.client.post(reverse("ministries:birthday_wish_delete", args=[self.celebration.pk, wish.pk])).status_code,
            403,
        )
        self.client.force_login(self.leader)
        self.client.post(reverse("ministries:birthday_wish_delete", args=[self.celebration.pk, wish.pk]))
        self.assertFalse(BirthdayWish.objects.filter(pk=wish.pk).exists())

    def test_unpublished_celebration_is_hidden_from_members_but_visible_to_manager(self):
        self.celebration.is_active = False
        self.celebration.save(update_fields=["is_active"])
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(self.celebration.get_absolute_url()).status_code, 404)
        self.client.force_login(self.leader)
        self.assertEqual(self.client.get(self.celebration.get_absolute_url()).status_code, 200)

    def test_members_only_celebration_never_appears_publicly(self):
        self.assertEqual(self.celebration.visibility, BirthdayCelebration.Visibility.MEMBERS)
        self.assertEqual(self.client.get(self.celebration.get_public_url()).status_code, 404)
        self.assertNotContains(self.client.get(reverse("core:home")), self.celebration.member_name)

    def test_consented_public_celebration_appears_on_homepage_and_share_page(self):
        self.celebration.visibility = BirthdayCelebration.Visibility.PUBLIC
        self.celebration.celebration_date = date.today() + timedelta(days=2)
        upload = test_jpeg("miriam-birthday.jpg")
        from core.image_processing import optimize_image_upload
        self.celebration.image_blob, self.celebration.image_filename, self.celebration.image_content_type = optimize_image_upload(upload)
        self.celebration.save()
        BirthdayWish.objects.create(celebration=self.celebration, author=self.member, message="A private member wish")
        homepage = self.client.get(reverse("core:home"))
        self.assertContains(homepage, self.celebration.member_name)
        self.assertContains(homepage, self.celebration.get_public_url())
        public = self.client.get(self.celebration.get_public_url())
        self.assertContains(public, "Sign in to celebrate")
        self.assertContains(public, "Share on WhatsApp")
        self.assertNotContains(public, "A private member wish")
        image = self.client.get(self.celebration.get_public_image_url())
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image["Cache-Control"], "public, max-age=3600")

    def test_public_celebration_leaves_homepage_after_short_window(self):
        self.celebration.visibility = BirthdayCelebration.Visibility.PUBLIC
        self.celebration.celebration_date = date.today() - timedelta(days=4)
        self.celebration.save(update_fields=["visibility", "celebration_date"])
        self.assertNotContains(self.client.get(reverse("core:home")), self.celebration.member_name)
        self.assertEqual(self.client.get(self.celebration.get_public_url()).status_code, 200)


class PublicMinistryWorkflowTests(TestCase):
    def setUp(self):
        self.ministry = Ministry.objects.create(
            name="Youth & Kids Ministry", slug="youth-kids-ministry", description="Faith and discipleship."
        )

    def test_only_published_announcements_are_public(self):
        MinistryAnnouncement.objects.create(
            ministry=self.ministry, title="Draft private", body="Not ready", status="draft"
        )
        MinistryAnnouncement.objects.create(
            ministry=self.ministry, title="Published notice", body="Ready", status="published"
        )
        response = self.client.get(self.ministry.get_public_url())
        self.assertContains(response, "Published notice")
        self.assertNotContains(response, "Draft private")

    def test_registration_access_request_never_elevates_user(self):
        response = self.client.post(reverse("accounts:register"), {
            "first_name": "New", "last_name": "Leader", "username": "newleader",
            "email": "newleader@example.com", "purpose": "leader",
            "requested_ministries": [self.ministry.pk], "access_reason": "I volunteer.",
            "password1": "Long-Enough-Pass-42", "password2": "Long-Enough-Pass-42",
        })
        self.assertRedirects(response, reverse("core:portal"))
        user = User.objects.get(username="newleader")
        self.assertEqual(user.role, User.Role.MEMBER)
        self.assertFalse(user.is_staff)
        request = MinistryAccessRequest.objects.get(user=user)
        self.assertEqual(request.status, MinistryAccessRequest.Status.PENDING)
        self.assertEqual(list(request.ministries.all()), [self.ministry])
        self.assertEqual(user.led_ministries.count(), 0)

    def test_public_resource_is_explicit_opt_in(self):
        private = Resource.objects.create(
            title="Private", category="teaching", url="https://example.com/private", is_public=False
        )
        public = Resource.objects.create(
            title="Public", category="teaching", url="https://example.com/public", is_public=True
        )
        response = self.client.get(reverse("public_resources:list"))
        self.assertContains(response, public.title)
        self.assertNotContains(response, private.title)
        self.assertEqual(self.client.get(reverse("public_resources:open", args=[private.pk])).status_code, 404)

    def test_administrator_approval_assigns_only_requested_ministry(self):
        admin = User.objects.create_user("admin", password="Valid-Test-Pass-42", role=User.Role.ADMIN)
        member = User.objects.create_user("member", password="Valid-Test-Pass-42")
        other = Ministry.objects.create(name="Choir Ministry")
        access_request = MinistryAccessRequest.objects.create(user=member)
        access_request.ministries.add(self.ministry)
        self.client.force_login(admin)
        response = self.client.post(
            reverse("accounts:access_request_review", args=[access_request.pk]), {"decision": "approve"}
        )
        self.assertRedirects(response, reverse("accounts:access_requests"))
        member.refresh_from_db()
        access_request.refresh_from_db()
        self.assertEqual(member.role, User.Role.LEADER)
        self.assertTrue(member.led_ministries.filter(pk=self.ministry.pk).exists())
        self.assertFalse(member.led_ministries.filter(pk=other.pk).exists())
        self.assertFalse(member.is_staff)
        self.assertEqual(access_request.status, MinistryAccessRequest.Status.APPROVED)

    def test_leader_profile_and_inquiry_actions_are_ministry_scoped(self):
        leader = User.objects.create_user("leader", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        other = Ministry.objects.create(name="Media Ministry")
        inquiry = MinistryInquiry.objects.create(
            ministry=self.ministry, kind="join", name="Visitor", email="v@example.com", message="Interested"
        )
        self.client.force_login(leader)
        response = self.client.post(reverse("ministries:profile_edit", args=[self.ministry.slug]), {
            "description": "Updated public description", "mission": "Mission", "serves": "Families",
            "regular_activities": "Confirmed activities", "participation": "Contact us",
            "cash_app": "BethelYouth", "zelle": "youth@example.com",
        })
        self.assertRedirects(response, self.ministry.get_absolute_url())
        self.ministry.refresh_from_db()
        self.assertEqual(self.ministry.description, "Updated public description")
        self.assertEqual(self.ministry.cash_app, "$BethelYouth")
        self.assertEqual(self.ministry.zelle, "youth@example.com")
        self.assertEqual(
            self.client.post(reverse("ministries:profile_edit", args=[other.slug]), {}).status_code, 403
        )
        self.client.post(
            reverse("ministries:inquiry_status", args=[self.ministry.slug, inquiry.pk]), {"status": "contacted"}
        )
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.status, "contacted")

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="Bethel <hello@bethel.test>",
    )
    def test_ministry_leader_can_email_inquiry_and_response_is_recorded(self):
        leader = User.objects.create_user(
            "replyleader", password="Valid-Test-Pass-42", role=User.Role.LEADER,
            email="leader@example.com", first_name="Ministry", last_name="Leader",
        )
        leader.led_ministries.add(self.ministry)
        inquiry = MinistryInquiry.objects.create(
            ministry=self.ministry, kind="contact", name="Bible Student",
            email="student@example.com", phone="404-555-0101",
            message="Please tell me how to join Bible study.",
        )
        self.client.force_login(leader)
        hub = self.client.get(reverse("ministries:inquiry_hub"))
        self.assertContains(hub, "Bible Student")
        self.assertContains(hub, "Youth &amp; Kids Ministry")
        inbox = self.client.get(reverse("ministries:inquiry_list", args=[self.ministry.slug]))
        self.assertContains(inbox, "Bible Student")
        response = self.client.post(
            reverse("ministries:inquiry_respond", args=[self.ministry.slug, inquiry.pk]),
            {"subject": "Bible study information", "message": "We would be glad to welcome you this Wednesday."},
        )
        self.assertRedirects(
            response, reverse("ministries:inquiry_respond", args=[self.ministry.slug, inquiry.pk])
        )
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.status, MinistryInquiry.Status.CONTACTED)
        saved = MinistryInquiryResponse.objects.get(inquiry=inquiry)
        self.assertEqual(saved.sent_by, leader)
        self.assertEqual(saved.sent_to, "student@example.com")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["student@example.com"])
        self.assertEqual(mail.outbox[0].reply_to, ["leader@example.com"])

    def test_leader_can_mark_spam_and_future_matching_messages_are_rejected(self):
        leader = User.objects.create_user("spamleader", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        inquiry = MinistryInquiry.objects.create(
            ministry=self.ministry, kind="contact", name="Spammer", email="spam@example.com",
            message="Visit https://bad.example today", source_ip_hash="fingerprint",
        )
        self.client.force_login(leader)
        response = self.client.post(reverse("ministries:inquiry_mark_spam", args=[self.ministry.slug, inquiry.pk]))
        self.assertRedirects(response, reverse("ministries:inquiry_hub"))
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.status, MinistryInquiry.Status.SPAM)
        self.assertTrue(InquiryBlockRule.objects.filter(kind="email", value="spam@example.com", is_active=True).exists())
        self.assertTrue(InquiryBlockRule.objects.filter(kind="link_domain", value="bad.example", is_active=True).exists())
        self.client.logout()
        self.client.post(
            reverse("public_ministries:contact", args=[self.ministry.slug]),
            {"name": "Again", "email": "spam@example.com", "message": "A normal-looking follow-up"},
        )
        self.assertEqual(MinistryInquiry.objects.filter(email="spam@example.com").count(), 1)

    def test_inquiry_inbox_is_limited_to_authorized_ministry_leaders(self):
        leader = User.objects.create_user("scopedleader", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        other = Ministry.objects.create(name="Other Ministry")
        leader.led_ministries.add(other)
        inquiry = MinistryInquiry.objects.create(
            ministry=self.ministry, kind="contact", name="Private Visitor",
            email="private@example.com", message="Private inquiry",
        )
        self.client.force_login(leader)
        self.assertEqual(
            self.client.get(reverse("ministries:inquiry_list", args=[self.ministry.slug])).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("ministries:inquiry_respond", args=[self.ministry.slug, inquiry.pk])).status_code,
            403,
        )

    def test_leader_can_prepare_editable_inquiry_draft_without_sending(self):
        leader = User.objects.create_user("draftleader", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        leader.led_ministries.add(self.ministry)
        self.ministry.regular_activities = "Adult Bible study meets weekly."
        self.ministry.participation = "Visitors are welcome to contact the ministry team."
        self.ministry.save(update_fields=["regular_activities", "participation"])
        inquiry = MinistryInquiry.objects.create(
            ministry=self.ministry, kind="contact", name="Meri Habtom",
            email="meri@example.com", message="When do you meet for Bible study and how can I join?",
        )
        self.client.force_login(leader)
        response = self.client.post(
            reverse("ministries:inquiry_respond", args=[self.ministry.slug, inquiry.pk]),
            {"action": "prepare_draft"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Draft ready for review")
        self.assertContains(response, "Adult Bible study meets weekly.")
        self.assertContains(response, "View the church calendar")
        self.assertContains(response, "Nothing has been sent")
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.status, MinistryInquiry.Status.PENDING)
        self.assertFalse(MinistryInquiryResponse.objects.filter(inquiry=inquiry).exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_only_opted_in_activities_are_public(self):
        from datetime import date
        from .models import Activity

        Activity.objects.create(ministry=self.ministry, title="Private notes", date=date.today(), is_public=False)
        Activity.objects.create(
            ministry=self.ministry, title="Community gathering", date=date.today(), summary="A public recap.",
            is_public=True,
        )
        response = self.client.get(reverse("core:public_activities"))
        self.assertContains(response, "Community gathering")
        self.assertNotContains(response, "Private notes")


class ChildYouthRecordsTests(TestCase):
    def setUp(self):
        self.ministry = Ministry.objects.create(name="Youth & Kids Ministry", slug="youth-kids-ministry")
        self.leader = User.objects.create_user("kidsadmin", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        self.leader.led_ministries.add(self.ministry)
        self.member = User.objects.create_user("regularmember", password="Valid-Test-Pass-42", role=User.Role.MEMBER)

    def child_data(self, **overrides):
        data = {
            "first_name": "Miriam", "middle_name": "", "last_name": "Tesfay",
            "birth_date": "2018-06-03", "gender": "female", "grade": "2",
            "mother_name": "Sara Tesfay", "father_or_guardian_name": "Dawit Tesfay",
            "primary_phone": "+14045550123", "secondary_phone": "", "parent_email": "parent@example.com",
            "address_line": "", "city": "", "state": "GA", "postal_code": "",
            "allergy_notes": "Peanut allergy", "emergency_contact": "", "emergency_phone": "",
            "email_consent": "on", "photo_consent": "on",
            "consent_recorded_on": "2026-01-10", "is_active": "on", "notes": "",
        }
        data.update(overrides)
        return data

    def test_records_are_hidden_from_ordinary_members(self):
        self.client.force_login(self.member)
        response = self.client.get(reverse("ministries:child_list", args=[self.ministry.slug]))
        self.assertEqual(response.status_code, 403)

    def test_ministry_leader_can_create_private_child_profile(self):
        self.client.force_login(self.leader)
        response = self.client.post(reverse("ministries:child_new", args=[self.ministry.slug]), self.child_data())
        self.assertRedirects(response, reverse("ministries:child_list", args=[self.ministry.slug]))
        child = ChildProfile.objects.get()
        self.assertEqual(child.full_name, "Miriam Tesfay")
        self.assertEqual(child.ministry_group, "K–2nd grade")
        self.assertTrue(child.photo_consent)

    def test_ministry_leader_imports_roster_with_full_and_partial_birthdays(self):
        self.client.force_login(self.leader)
        roster = "No\tFull Name\tDOB\n1\tExample Youth\t04/26/2009\n2\tFuture Member\tApril 7"
        response = self.client.post(
            reverse("ministries:child_roster_import", args=[self.ministry.slug]),
            {"roster": roster, "default_grade": ChildProfile.Grade.YOUTH},
        )
        self.assertRedirects(response, reverse("ministries:child_list", args=[self.ministry.slug]))
        full = ChildProfile.objects.get(first_name="Example")
        self.assertEqual(full.birth_date, date(2009, 4, 26))
        self.assertEqual(full.grade, ChildProfile.Grade.YOUTH)
        self.assertEqual(full.ministry_group, "Youth Ministry — high school & above")
        self.assertEqual(full.birthday_label, "April 26, 2009")
        partial = ChildProfile.objects.get(first_name="Future")
        self.assertIsNone(partial.birth_date)
        self.assertEqual((partial.birth_month, partial.birth_day), (4, 7))
        self.assertEqual(partial.birthday_label, "April 7")
        self.assertEqual(partial.photo_blob, b"")

    def test_roster_import_is_idempotent_and_accepts_common_month_typo(self):
        self.client.force_login(self.leader)
        url = reverse("ministries:child_roster_import", args=[self.ministry.slug])
        roster = "1\tLeap Member\tFebuary 29"
        self.client.post(url, {"roster": roster, "default_grade": ChildProfile.Grade.G6})
        self.client.post(url, {
            "roster": roster, "default_grade": ChildProfile.Grade.YOUTH,
            "update_existing_grade": "on",
        })
        self.assertEqual(ChildProfile.objects.count(), 1)
        profile = ChildProfile.objects.get()
        self.assertEqual(profile.birthday_label, "February 29")
        self.assertEqual(profile.grade, ChildProfile.Grade.YOUTH)

    def test_invalid_child_profile_shows_actionable_errors(self):
        self.client.force_login(self.leader)
        response = self.client.post(
            reverse("ministries:child_new", args=[self.ministry.slug]),
            self.child_data(first_name="", consent_recorded_on=""),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The profile could not be saved")
        self.assertContains(response, "This field is required")

    def test_duplicate_child_profile_explains_how_to_continue(self):
        ChildProfile.objects.create(
            ministry=self.ministry, first_name="Miriam", last_name="Tesfay",
            birth_date=date(2018, 6, 3), gender="female", grade="2",
            primary_phone="+14045550123",
        )
        self.client.force_login(self.leader)
        response = self.client.post(
            reverse("ministries:child_new", args=[self.ministry.slug]), self.child_data()
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already exists")

    def test_roster_can_be_filtered_by_school_group(self):
        profiles = [
            ("Prek", ChildProfile.Grade.PREK),
            ("Primary", ChildProfile.Grade.G2),
            ("Elementary", ChildProfile.Grade.G4),
            ("Middle", ChildProfile.Grade.G7),
            ("High", ChildProfile.Grade.G11),
            ("YoungAdult", ChildProfile.Grade.YOUTH),
            ("Unassigned", ""),
        ]
        for first_name, grade in profiles:
            ChildProfile.objects.create(
                ministry=self.ministry, first_name=first_name, last_name="Student", grade=grade,
            )
        self.client.force_login(self.leader)
        url = reverse("ministries:child_list", args=[self.ministry.slug])

        response = self.client.get(url, {"group": "middle"})
        self.assertContains(response, "Middle Student")
        self.assertNotContains(response, "Primary Student")
        self.assertContains(response, "Middle school")

        response = self.client.get(url, {"group": "high"})
        self.assertContains(response, "High Student")
        self.assertContains(response, "YoungAdult Student")
        self.assertNotContains(response, "Elementary Student")

        response = self.client.get(url, {"group": "unassigned"})
        self.assertContains(response, "Unassigned Student")
        self.assertContains(response, "Grade needed")
        self.assertNotContains(response, "Prek Student")

    def test_roster_flags_possible_duplicate_names(self):
        ChildProfile.objects.create(
            ministry=self.ministry, first_name="Miriam", last_name="Tesfay",
            birth_month=6, birth_day=3, grade=ChildProfile.Grade.G2,
        )
        ChildProfile.objects.create(
            ministry=self.ministry, first_name="  MIRIAM ", last_name="TESFAY",
            birth_month=7, birth_day=9, grade=ChildProfile.Grade.G3,
        )
        self.client.force_login(self.leader)
        response = self.client.get(reverse("ministries:child_list", args=[self.ministry.slug]))
        self.assertContains(response, "Review possible duplicates")
        self.assertContains(response, "Possible duplicate", count=3)
        self.assertContains(response, "June 3")
        self.assertContains(response, "July 9")

    def test_annual_transfer_references_private_profile(self):
        child = ChildProfile.objects.create(
            ministry=self.ministry, first_name="Miriam", last_name="Tesfay", birth_date=date(2018, 6, 3),
            gender="female", grade="2", primary_phone="+14045550123",
        )
        self.client.force_login(self.leader)
        response = self.client.post(reverse("ministries:promotion_new", args=[self.ministry.slug]), {
            "child": child.pk, "ceremony_date": "2027-06-06", "academic_year": "2026–2027",
            "from_group": "K–2nd grade", "to_group": "3rd–5th grade", "certificate_prepared": "on",
        })
        self.assertRedirects(response, reverse("ministries:promotion_list", args=[self.ministry.slug]))
        record = PromotionRecognition.objects.get()
        self.assertEqual(record.child, child)
        self.assertTrue(record.certificate_prepared)


class StockIdentificationWorkflowTests(TestCase):
    def setUp(self):
        self.ministry = Ministry.objects.create(name="Choir Ministry", slug="choir-ministry", leader_display="Meron Tesfay")
        self.other_ministry = Ministry.objects.create(name="Media Ministry", slug="media-ministry")
        self.leader = User.objects.create_user("choirleader", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        self.other_leader = User.objects.create_user("medialeader", password="Valid-Test-Pass-42", role=User.Role.LEADER)
        self.elder = User.objects.create_user("elderinventory", password="Valid-Test-Pass-42", role=User.Role.ELDER)
        self.admin = User.objects.create_user("admininventory", password="Valid-Test-Pass-42", role=User.Role.ADMIN)
        self.ministry.leaders.add(self.leader)
        self.other_ministry.leaders.add(self.other_leader)

    def create_form(self, ministry=None, status=StockIdentificationForm.Status.DRAFT):
        return StockIdentificationForm.objects.create(
            ministry=ministry or self.ministry, inventory_year=2027,
            head_ministry="Meron Tesfay", inspection_date=date(2027, 1, 14),
            created_by=self.leader, status=status,
        )

    def test_ministry_leader_creates_one_annual_form_and_adds_items(self):
        self.client.force_login(self.leader)
        create_url = reverse("ministries:stock_inventory_new", args=[self.ministry.slug])
        response = self.client.post(create_url, {
            "inventory_year": "2027", "head_ministry": "Meron Tesfay", "inspection_date": "2027-01-14",
        })
        record = StockIdentificationForm.objects.get()
        self.assertRedirects(response, reverse("ministries:stock_inventory_detail", args=[self.ministry.slug, record.pk]))
        response = self.client.post(reverse("ministries:stock_inventory_item_new", args=[self.ministry.slug, record.pk]), {
            "item_name": "Wireless microphone", "quantity": "3", "unit_price": "125.50",
            "purchase_year": "2025", "remark": "All tested and working", "sort_order": "1",
        })
        self.assertRedirects(response, reverse("ministries:stock_inventory_detail", args=[self.ministry.slug, record.pk]))
        item = StockIdentificationItem.objects.get()
        self.assertEqual(item.known_value, 376.50)
        detail = self.client.get(reverse("ministries:stock_inventory_detail", args=[self.ministry.slug, record.pk]))
        self.assertContains(detail, "Wireless microphone")
        self.assertContains(detail, "$376.50")

        duplicate = self.client.post(create_url, {
            "inventory_year": "2027", "head_ministry": "Meron Tesfay", "inspection_date": "2027-02-01",
        })
        self.assertEqual(duplicate.status_code, 200)
        self.assertContains(duplicate, "already has a Stock Identification Form")
        self.assertEqual(StockIdentificationForm.objects.count(), 1)

    def test_signing_locks_form_and_records_account(self):
        record = self.create_form()
        StockIdentificationItem.objects.create(stock_form=record, item_name="Keyboard", quantity=1)
        self.client.force_login(self.leader)
        response = self.client.post(reverse("ministries:stock_inventory_sign", args=[self.ministry.slug, record.pk]), {
            "leader_signature": "Meron Tesfay", "certify": "on",
        })
        self.assertRedirects(response, reverse("ministries:stock_inventory_detail", args=[self.ministry.slug, record.pk]))
        record.refresh_from_db()
        self.assertTrue(record.is_completed)
        self.assertEqual(record.signed_by, self.leader)
        self.assertIsNotNone(record.signed_at)
        blocked = self.client.post(reverse("ministries:stock_inventory_item_new", args=[self.ministry.slug, record.pk]), {
            "item_name": "Should not save", "quantity": 1, "sort_order": 2,
        })
        self.assertRedirects(blocked, reverse("ministries:stock_inventory_detail", args=[self.ministry.slug, record.pk]))
        self.assertEqual(record.items.count(), 1)

    def test_permissions_allow_elders_to_review_but_only_assigned_leaders_to_edit(self):
        record = self.create_form()
        detail_url = reverse("ministries:stock_inventory_detail", args=[self.ministry.slug, record.pk])
        edit_url = reverse("ministries:stock_inventory_edit", args=[self.ministry.slug, record.pk])
        self.client.force_login(self.elder)
        self.assertEqual(self.client.get(detail_url).status_code, 200)
        self.assertEqual(self.client.get(edit_url).status_code, 403)
        self.client.force_login(self.other_leader)
        self.assertEqual(self.client.get(detail_url).status_code, 403)

    def test_only_admin_can_reopen_signed_form(self):
        record = self.create_form(status=StockIdentificationForm.Status.COMPLETED)
        record.leader_signature = "Meron Tesfay"
        record.signed_by = self.leader
        record.signed_at = timezone.now()
        record.save()
        reopen_url = reverse("ministries:stock_inventory_reopen", args=[self.ministry.slug, record.pk])
        self.client.force_login(self.leader)
        self.assertEqual(self.client.post(reopen_url).status_code, 403)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reopen_url), reverse("ministries:stock_inventory_detail", args=[self.ministry.slug, record.pk]))
        record.refresh_from_db()
        self.assertFalse(record.is_completed)
        self.assertEqual(record.leader_signature, "")
