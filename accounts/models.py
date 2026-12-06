from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.utils import timezone
import secrets


def new_member_number():
    return f"BET-{secrets.token_hex(4).upper()}"


class User(AbstractUser):
    """A person who can log in. The role decides what they can see.

    - admin:   Pastor / church administrator. Sees and manages everything.
    - finance: CFO / treasurer. Manages the building fund and donor records.
    - elder:   Eldership board. Sees every ministry and fundraising totals.
    - leader:  Ministry leader. Manages only the ministries they are assigned to.
    - member:  Church member. Sees their own profile and giving history.
    """

    class Role(models.TextChoices):
        ADMIN = "admin", "Pastor / Administrator"
        FINANCE = "finance", "Finance (CFO / Treasurer)"
        ELDER = "elder", "Elder"
        LEADER = "leader", "Ministry Leader"
        TEAM = "team", "Ministry Team Member"
        MEMBER = "member", "Member"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.MEMBER)
    title = models.CharField(max_length=80, blank=True, help_text="Shown on the team page, e.g. 'Elder / Secretary'.")
    phone = models.CharField(max_length=30, blank=True)
    leadership_message = models.TextField(
        blank=True, max_length=700,
        help_text="A short public introduction shown on the About page for active elders.",
    )
    leadership_photo_blob = models.BinaryField(blank=True, default=b"", editable=False)
    leadership_photo_content_type = models.CharField(max_length=30, blank=True, editable=False)
    leadership_photo_filename = models.CharField(max_length=180, blank=True, editable=False)

    class Meta:
        ordering = ["first_name", "last_name"]

    def __str__(self):
        return self.get_full_name() or self.username

    @property
    def leadership_photo_url(self):
        if not self.pk or not self.leadership_photo_blob:
            return ""
        from django.urls import reverse
        return reverse("accounts:leadership_photo", args=[self.pk])

    # ---- permission helpers used across the site ----
    @property
    def is_church_admin(self):
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def can_manage_users(self):
        return self.is_church_admin

    @property
    def can_manage_finance(self):
        """Record donations and see individual donor names and amounts."""
        return self.is_church_admin or self.role == self.Role.FINANCE

    @property
    def can_view_fund_totals(self):
        return self.can_manage_finance or self.role == self.Role.ELDER

    @property
    def can_see_all_ministries(self):
        return self.is_church_admin or self.role == self.Role.ELDER

    def can_edit_ministry(self, ministry):
        return self.is_church_admin or ministry.leaders.filter(pk=self.pk).exists()

    def can_view_ministry(self, ministry):
        return self.can_see_all_ministries or self.can_edit_ministry(ministry)

    def visible_ministries(self):
        from ministries.models import Ministry

        if self.can_see_all_ministries:
            return Ministry.objects.all()
        return Ministry.objects.filter(leaders=self)

    def editable_ministries(self):
        """Ministries this person can add activities, events and resources to."""
        from ministries.models import Ministry

        if self.is_church_admin:
            return Ministry.objects.all()
        return Ministry.objects.filter(leaders=self)

    @property
    def is_leadership(self):
        """Anyone serving in leadership: pastor, finance, elders, ministry leaders."""
        return self.is_superuser or self.role != self.Role.MEMBER or self.led_ministries.exists()

    @property
    def can_create_churchwide_events(self):
        return self.is_church_admin or self.role == self.Role.ELDER

    @property
    def can_create_events(self):
        return self.can_create_churchwide_events or self.led_ministries.exists()

    @property
    def can_manage_announcements(self):
        """Review and distribute the elders' weekly Sunday announcement sheet."""
        return self.is_church_admin or self.role == self.Role.ELDER

    def can_edit_event(self, event):
        if self.is_church_admin or event.created_by_id == self.pk:
            return True
        if event.ministry_id is None:
            return self.role == self.Role.ELDER
        return self.can_edit_ministry(event.ministry)

    @property
    def has_membership_record(self):
        try:
            return self.membership_id is not None
        except AttributeError:
            return hasattr(self, "membership")


class MinistryAccessRequest(models.Model):
    """A member's request for portal access; never grants permissions by itself."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="ministry_access_requests")
    ministries = models.ManyToManyField("ministries.Ministry", related_name="access_requests")
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_access_requests")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} — {self.get_status_display()}"

    @transaction.atomic
    def approve(self, reviewer):
        self.user.led_ministries.add(*self.ministries.all())
        if self.user.role == User.Role.MEMBER:
            self.user.role = User.Role.LEADER
            self.user.save(update_fields=["role"])
        self.status = self.Status.APPROVED
        self.reviewed_by = reviewer
        self.reviewed_at = timezone.now()
        self.save(update_fields=["status", "reviewed_by", "reviewed_at"])

    def reject(self, reviewer):
        self.status = self.Status.REJECTED
        self.reviewed_by = reviewer
        self.reviewed_at = timezone.now()
        self.save(update_fields=["status", "reviewed_by", "reviewed_at"])


class ChurchMember(models.Model):
    """Private church membership record, independent from portal access."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        PENDING = "pending", "Pending review"

    user = models.OneToOneField(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="membership",
        help_text="Optional portal login. A member record does not require an account.",
    )
    member_number = models.CharField(max_length=20, unique=True, default=new_member_number, editable=False)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    preferred_name = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    address = models.TextField(blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    member_since = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    photo_blob = models.BinaryField(blank=True, default=b"", editable=False)
    photo_content_type = models.CharField(max_length=30, blank=True, editable=False)
    photo_filename = models.CharField(max_length=180, blank=True, editable=False)
    notes = models.TextField(blank=True, help_text="Private administrative notes. Never shown on the member card.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        return self.preferred_name or f"{self.first_name} {self.last_name}".strip()
