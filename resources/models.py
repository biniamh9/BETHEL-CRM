import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

ALLOWED_EXTENSIONS = [
    "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "csv", "rtf", "odt",
    "jpg", "jpeg", "png", "gif", "webp", "heic", "mp3", "m4a", "wav", "mp4", "mov", "zip",
]

MARKETPLACE_IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "webp"]


def validate_marketplace_image_size(f):
    if f.size > 950 * 1024:
        raise ValidationError("Product photos must be 950 KB or smaller. Resize or optimize the photo before uploading.")


def validate_size(f):
    limit = getattr(settings, "MAX_UPLOAD_MB", 25)
    if f.size > limit * 1024 * 1024:
        raise ValidationError(f"Files must be {limit} MB or smaller. For larger files, upload to Google Drive or YouTube and add the link instead.")


class Resource(models.Model):
    class Category(models.TextChoices):
        TEACHING = "teaching", "Teaching"
        FAITH = "faith", "Our faith"
        ARCHIVE = "archive", "Archive"
        DOCUMENT = "document", "Document"
        FORM = "form", "Form / template"
        CURRICULUM = "curriculum", "Lesson / curriculum"
        SERMON = "sermon", "Sermon / teaching"
        SONG = "song", "Song / lyrics / sheet music"
        POLICY = "policy", "Policy / governance"
        MEDIA = "media", "Photos / video"
        LINK = "link", "Website / link"
        OTHER = "other", "Other"

    class Audience(models.TextChoices):
        MEMBERS = "members", "Everyone with a login"
        LEADERS = "leaders", "Leadership only (pastor, elders, finance, ministry leaders)"
        MINISTRY = "ministry", "Only this ministry's leaders (plus pastor and elders)"

    title = models.CharField(max_length=150)
    category = models.CharField(max_length=12, choices=Category.choices, default=Category.DOCUMENT)
    ministry = models.ForeignKey("ministries.Ministry", null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="resources", help_text="Leave empty for church-wide resources.")
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.MEMBERS)
    description = models.TextField(blank=True)
    file = models.FileField(upload_to="resources/%Y/%m/", blank=True,
                            validators=[FileExtensionValidator(ALLOWED_EXTENSIONS), validate_size])
    url = models.URLField(blank=True, verbose_name="Link", help_text="Google Drive, YouTube, website, etc.")
    pinned = models.BooleanField(default=False, help_text="Keep at the top of the list.")
    is_public = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Publish this resource on the public website. Only use for material approved for everyone.",
    )
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-pinned", "-created_at"]

    def __str__(self):
        return self.title

    def clean(self):
        if not self.file and not self.url:
            raise ValidationError("Attach a file or add a link.")
        if self.audience == self.Audience.MINISTRY and not self.ministry:
            raise ValidationError({"audience": "Choose a ministry for 'Only this ministry' resources."})

    @property
    def filename(self):
        return os.path.basename(self.file.name) if self.file else ""

    @property
    def extension(self):
        return os.path.splitext(self.file.name)[1].lstrip(".").upper() if self.file else ""

    @classmethod
    def visible_to(cls, user):
        qs = cls.objects.select_related("ministry", "uploaded_by")
        if user.can_see_all_ministries:
            return qs
        allowed = Q(audience=cls.Audience.MEMBERS) | Q(uploaded_by=user)
        if user.is_leadership:
            allowed |= Q(audience=cls.Audience.LEADERS)
            allowed |= Q(audience=cls.Audience.MINISTRY, ministry__leaders=user)
        return qs.filter(allowed).distinct()

    def can_edit(self, user):
        if user.is_church_admin or self.uploaded_by_id == user.pk:
            return True
        return bool(self.ministry_id) and user.can_edit_ministry(self.ministry)


class MarketplaceListing(models.Model):
    """A church-community notice for items people may want to buy or exchange."""

    class Kind(models.TextChoices):
        BOOK = "book", "Book"
        MUSIC = "music", "Music"
        APPAREL = "apparel", "T-shirts & apparel"
        OTHER = "other", "Other church merch"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        SOLD = "sold", "Sold / no longer available"
        CLOSED = "closed", "Closed"

    title = models.CharField(max_length=150)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.OTHER)
    description = models.TextField()
    image = models.FileField(upload_to="marketplace/%Y/%m/", blank=True,
                             validators=[FileExtensionValidator(MARKETPLACE_IMAGE_EXTENSIONS), validate_marketplace_image_size],
                             help_text="Optional product photo (JPG, PNG, or WebP; max 950 KB).")
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    price_note = models.CharField(max_length=120, blank=True, help_text="For example: free, make an offer, or per copy.")
    contact_name = models.CharField(max_length=120)
    contact_phone = models.CharField(max_length=40, blank=True)
    contact_email = models.EmailField(blank=True)
    meeting_details = models.CharField(max_length=240, blank=True, help_text="Safe public instructions for arranging a handoff.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    expires_on = models.DateField(null=True, blank=True, help_text="Leave empty until the item is sold or closed.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="marketplace_listings")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def is_current(self):
        today = timezone.localdate()
        return self.status == self.Status.PUBLISHED and (not self.expires_on or self.expires_on >= today)

    def clean(self):
        if not (self.contact_phone or self.contact_email):
            raise ValidationError({"contact_phone": "Add a phone number or email so interested people can contact you."})
