from io import BytesIO

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import ChurchMember
from .wallet import build_member_pass


User = get_user_model()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class TeamInvitationTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            "portaladmin", password="Valid-Test-Pass-42", role=User.Role.ADMIN,
        )
        self.client.force_login(self.admin)

    def test_admin_can_create_elder_and_email_one_time_setup_link(self):
        response = self.client.post(reverse("accounts:team_new"), {
            "first_name": "Daniel",
            "last_name": "Tesfay",
            "username": "daniel.elder",
            "email": "daniel@example.com",
            "phone": "",
            "role": User.Role.ELDER,
            "title": "Elder",
            "leadership_message": "",
            "is_active": "on",
            "send_invitation": "on",
        })
        self.assertRedirects(response, reverse("accounts:team"))
        elder = User.objects.get(username="daniel.elder")
        self.assertFalse(elder.has_usable_password())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [elder.email])
        self.assertIn("Username: daniel.elder", mail.outbox[0].body)
        self.assertIn("/accounts/password/reset/", mail.outbox[0].body)

    def test_admin_can_resend_setup_link(self):
        elder = User.objects.create_user(
            "existing.elder", "existing@example.com", "Valid-Test-Pass-42", role=User.Role.ELDER,
        )
        response = self.client.post(reverse("accounts:team_invite", args=[elder.pk]))
        self.assertRedirects(response, reverse("accounts:team"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("existing.elder", mail.outbox[0].body)

    def test_non_admin_cannot_send_setup_link(self):
        elder = User.objects.create_user(
            "ordinary.elder", "ordinary@example.com", "Valid-Test-Pass-42", role=User.Role.ELDER,
        )
        self.client.force_login(elder)
        self.assertEqual(
            self.client.post(reverse("accounts:team_invite", args=[elder.pk])).status_code,
            403,
        )
        self.assertEqual(len(mail.outbox), 0)


class ChurchMemberCardTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            "memberadmin", password="Valid-Test-Pass-42", role=User.Role.ADMIN,
        )
        self.member_user = User.objects.create_user(
            "churchmember", password="Valid-Test-Pass-42", first_name="Meri", last_name="Habtom",
        )
        self.other_user = User.objects.create_user("othermember", password="Valid-Test-Pass-42")
        self.member = ChurchMember.objects.create(
            user=self.member_user, first_name="Meri", last_name="Habtom", email="meri@example.com",
        )

    def test_admin_can_create_and_manage_member_record(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("accounts:member_new"), {
            "first_name": "Daniel", "last_name": "Tesfay", "email": "daniel@example.com",
            "status": ChurchMember.Status.ACTIVE,
        })
        created = ChurchMember.objects.get(email="daniel@example.com")
        self.assertRedirects(response, reverse("accounts:member_card", args=[created.pk]))
        self.assertTrue(created.member_number.startswith("BET-"))

    def test_linked_member_can_view_only_their_own_card(self):
        self.client.force_login(self.member_user)
        self.assertEqual(self.client.get(reverse("accounts:my_member_card")).status_code, 302)
        self.assertContains(self.client.get(reverse("accounts:member_card", args=[self.member.pk])), "Meri Habtom")
        other = ChurchMember.objects.create(first_name="Private", last_name="Person")
        self.assertEqual(self.client.get(reverse("accounts:member_card", args=[other.pk])).status_code, 403)

    def test_admin_can_remove_member_record_without_deleting_linked_login(self):
        self.client.force_login(self.admin)
        confirm_url = reverse("accounts:member_delete", args=[self.member.pk])
        self.assertContains(self.client.get(confirm_url), "Remove membership record")
        response = self.client.post(confirm_url)
        self.assertRedirects(response, reverse("accounts:member_list"))
        self.assertFalse(ChurchMember.objects.filter(pk=self.member.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.member_user.pk).exists())

    def test_non_admin_cannot_remove_member_record(self):
        self.client.force_login(self.member_user)
        delete_url = reverse("accounts:member_delete", args=[self.member.pk])
        self.assertEqual(self.client.get(delete_url).status_code, 403)
        self.assertEqual(self.client.post(delete_url).status_code, 403)
        self.assertTrue(ChurchMember.objects.filter(pk=self.member.pk).exists())

    def test_wallet_download_is_graceful_until_apple_signing_is_configured(self):
        self.client.force_login(self.member_user)
        response = self.client.get(reverse("accounts:member_wallet_pass", args=[self.member.pk]))
        self.assertRedirects(response, reverse("accounts:member_card", args=[self.member.pk]))
        messages = [str(message) for message in response.wsgi_request._messages]
        self.assertTrue(any("not configured" in message for message in messages))

    def test_unlinked_member_sees_setup_guidance(self):
        self.client.force_login(self.other_user)
        response = self.client.get(reverse("accounts:my_member_card"))
        self.assertContains(response, "not linked to a member record")

    def test_about_page_shows_elder_placeholder_and_admin_can_upload_portrait(self):
        elder = User.objects.create_user(
            "elderprofile", password="Valid-Test-Pass-42", role=User.Role.ELDER,
            first_name="Example", last_name="Elder", title="Elder / Secretary",
        )
        about = self.client.get(reverse("core:about"))
        self.assertContains(about, "Meet our elders")
        self.assertContains(about, "Example Elder")
        self.assertContains(about, "elder-photo-placeholder")

        output = BytesIO()
        Image.new("RGB", (1200, 1500), "#31504c").save(output, "JPEG")
        portrait = SimpleUploadedFile("elder.jpg", output.getvalue(), content_type="image/jpeg")
        self.client.force_login(self.admin)
        response = self.client.post(reverse("accounts:team_edit", args=[elder.pk]), {
            "first_name": elder.first_name, "last_name": elder.last_name,
            "username": elder.username, "email": "", "phone": "",
            "role": User.Role.ELDER, "title": elder.title, "is_active": "on",
            "leadership_message": "Serving through prayer and faithful care.",
            "leadership_photo": portrait,
        })
        self.assertRedirects(response, reverse("accounts:team"))
        elder.refresh_from_db()
        self.assertTrue(elder.leadership_photo_blob)
        self.assertLess(len(elder.leadership_photo_blob), 1024 * 1024)
        about = self.client.get(reverse("core:about"))
        self.assertContains(about, elder.leadership_photo_url)
        self.assertContains(about, "Serving through prayer and faithful care.")
        image = self.client.get(elder.leadership_photo_url)
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image["Content-Type"], "image/jpeg")

    def test_wallet_builder_creates_signed_pkpass_bundle(self):
        import base64
        from datetime import datetime, timedelta, timezone
        from io import BytesIO
        from zipfile import ZipFile

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Pass Signer")])
        cert = (
            x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30)).sign(key, hashes.SHA256())
        )
        cert_b64 = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
        key_b64 = base64.b64encode(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )).decode()
        self.client.force_login(self.member_user)
        request = self.client.get(reverse("accounts:member_card", args=[self.member.pk])).wsgi_request
        with override_settings(
            APPLE_WALLET_PASS_TYPE_ID="pass.org.example.membership", APPLE_WALLET_TEAM_ID="TESTTEAM01",
            APPLE_WALLET_CERTIFICATE_BASE64=cert_b64, APPLE_WALLET_PRIVATE_KEY_BASE64=key_b64,
            APPLE_WALLET_PRIVATE_KEY_PASSWORD="", APPLE_WALLET_WWDR_CERTIFICATE_BASE64=cert_b64,
        ):
            bundle = build_member_pass(request, self.member)
        with ZipFile(BytesIO(bundle)) as archive:
            self.assertTrue({"pass.json", "manifest.json", "signature", "icon.png", "logo.png"}.issubset(archive.namelist()))
