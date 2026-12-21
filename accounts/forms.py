from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.db.models import Q

from ministries.models import Ministry
from core.image_processing import ImageProcessingError, optimize_image_upload, validate_image_upload

from .models import ChurchMember, MinistryAccessRequest, User


class RegistrationForm(UserCreationForm):
    """Public sign-up. New accounts are members; the Pastor promotes leaders."""

    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=30, required=False)
    purpose = forms.ChoiceField(
        choices=(("member", "Church member"), ("leader", "Ministry leader access request")),
        widget=forms.RadioSelect,
        initial="member",
        required=False,
    )
    requested_ministries = forms.ModelMultipleChoiceField(
        queryset=Ministry.objects.none(), required=False, widget=forms.CheckboxSelectMultiple,
        help_text="Select the ministry or ministries you help lead. An administrator must approve access.",
    )
    access_reason = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 3}),
        label="Tell us about your ministry role",
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("first_name", "last_name", "username", "email", "phone")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["requested_ministries"].queryset = Ministry.objects.filter(is_public=True)

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("purpose") == "leader" and not cleaned.get("requested_ministries"):
            self.add_error("requested_ministries", "Choose at least one ministry for an access request.")
        return cleaned

    def save_access_request(self, user):
        if self.cleaned_data.get("purpose") != "leader":
            return None
        access_request = MinistryAccessRequest.objects.create(
            user=user, reason=self.cleaned_data.get("access_reason", "")
        )
        access_request.ministries.set(self.cleaned_data["requested_ministries"])
        return access_request


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone")


class TeamMemberForm(forms.ModelForm):
    """Used by the Pastor to create or edit a login and assign ministries."""

    ministries = forms.ModelMultipleChoiceField(
        queryset=Ministry.objects.all(), required=False, widget=forms.CheckboxSelectMultiple,
        help_text="Ministry leaders can only open the portals ticked here.",
    )
    password = forms.CharField(
        widget=forms.PasswordInput(render_value=False), required=False,
        help_text="Optional when sending a setup link. Leave blank when editing to keep the current password.",
    )
    send_invitation = forms.BooleanField(
        required=False,
        initial=True,
        label="Email a secure password setup link after saving",
        help_text="The person chooses their own password from a private, one-time link sent by the church portal.",
    )
    leadership_photo = forms.FileField(
        required=False, label="Public elder portrait",
        help_text="Optional JPG, PNG, or WebP. Used only when this account is an active Elder and automatically optimized below 1 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )
    remove_leadership_photo = forms.BooleanField(required=False, label="Remove public elder portrait and use the placeholder")

    class Meta:
        model = User
        fields = (
            "first_name", "last_name", "username", "email", "phone", "role", "title",
            "leadership_message", "is_active",
        )
        widgets = {"leadership_message": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["ministries"].initial = self.instance.led_ministries.all()
            self.fields["send_invitation"].initial = False
        else:
            self.fields["password"].help_text = (
                "Optional. Leave blank when emailing a secure setup link so the person can choose their own password."
            )

    def clean(self):
        cleaned = super().clean()
        if not self.instance.pk and not cleaned.get("password") and not cleaned.get("send_invitation"):
            self.add_error(
                "password",
                "Enter a temporary password or choose to email a secure password setup link.",
            )
        if cleaned.get("send_invitation") and not cleaned.get("email"):
            self.add_error("email", "Add an email address before sending a password setup link.")
        return cleaned

    def clean_password(self):
        pw = self.cleaned_data.get("password")
        if pw:
            from django.contrib.auth.password_validation import validate_password

            validate_password(pw, self.instance)
        return pw

    def clean_leadership_photo(self):
        upload = self.cleaned_data.get("leadership_photo")
        if not upload:
            return upload
        try:
            validate_image_upload(upload)
            self.optimized_leadership_photo = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return upload

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        elif not user.pk:
            user.set_unusable_password()
        if self.cleaned_data.get("remove_leadership_photo"):
            user.leadership_photo_blob = b""
            user.leadership_photo_content_type = ""
            user.leadership_photo_filename = ""
        elif self.cleaned_data.get("leadership_photo"):
            data, filename, content_type = self.optimized_leadership_photo
            user.leadership_photo_blob = data
            user.leadership_photo_filename = filename
            user.leadership_photo_content_type = content_type
        if commit:
            user.save()
            user.led_ministries.set(self.cleaned_data["ministries"])
        return user


class ChurchMemberForm(forms.ModelForm):
    photo = forms.FileField(
        required=False, label="Member photo",
        help_text="Optional JPG, PNG, or WebP. The portal securely resizes it below 1 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )
    remove_photo = forms.BooleanField(required=False, label="Remove current photo")

    class Meta:
        model = ChurchMember
        fields = (
            "user", "first_name", "last_name", "preferred_name", "email", "phone", "address",
            "date_of_birth", "member_since", "status", "notes",
        )
        widgets = {
            "date_of_birth": forms.DateInput(attrs={"type": "date"}),
            "member_since": forms.DateInput(attrs={"type": "date"}),
            "address": forms.Textarea(attrs={"rows": 3}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        linked_id = self.instance.user_id if self.instance and self.instance.pk else None
        self.fields["user"].queryset = User.objects.filter(
            Q(membership__isnull=True) | Q(pk=linked_id)
        ).order_by("first_name", "last_name")

    def clean_photo(self):
        from core.image_processing import ImageProcessingError, validate_image_upload

        upload = self.cleaned_data.get("photo")
        if upload:
            try:
                validate_image_upload(upload)
            except ImageProcessingError as exc:
                raise forms.ValidationError(str(exc)) from exc
        return upload
