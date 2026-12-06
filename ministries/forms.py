from django import forms

from pathlib import Path
from datetime import date

from core.image_processing import ImageProcessingError, optimize_image_upload, validate_image_upload
from .models import Activity, BirthdayCelebration, BirthdayWish, ChildProfile, GalleryAlbum, GalleryPhoto, Ministry, MinistryInquiry, MinistryMemberSpotlight, Participant, PromotionRecognition, StudentAchievement, StockIdentificationForm, StockIdentificationItem


class DateInput(forms.DateInput):
    input_type = "date"


class TimeInput(forms.TimeInput):
    input_type = "time"


class ActivityForm(forms.ModelForm):
    image = forms.FileField(
        required=False, label="Activity photo",
        help_text="Optional JPG, PNG, or WebP; maximum 4 MB. You can add another photo each time you edit.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )
    image_caption = forms.CharField(
        required=False, max_length=220, label="Photo caption",
        help_text="Describe who or what is shown. Required when uploading a photo.",
    )
    class Meta:
        model = Activity
        fields = (
            "title", "kind", "date", "start_time", "location", "attendance",
            "attendees", "volunteer_hours", "summary", "follow_up", "is_public",
        )
        widgets = {
            "date": DateInput(),
            "start_time": TimeInput(),
            "attendees": forms.CheckboxSelectMultiple,
            "summary": forms.Textarea(attrs={"rows": 4}),
            "follow_up": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, ministry=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = ministry.participants.filter(is_active=True) if ministry else Participant.objects.none()
        self.fields["attendees"].queryset = qs
        self.fields["attendees"].required = False
        if not qs.exists():
            self.fields.pop("attendees")

    def clean_image(self):
        upload = self.cleaned_data.get("image")
        if not upload:
            return upload
        upload = validate_gallery_image(upload)
        try:
            self.optimized_image = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return upload

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("image") and not cleaned.get("image_caption", "").strip():
            self.add_error("image_caption", "Add a caption for this photo.")
        return cleaned


class ParticipantForm(forms.ModelForm):
    class Meta:
        model = Participant
        fields = (
            "first_name", "last_name", "kind", "phone", "email", "guardian_name",
            "guardian_phone", "birth_year", "joined_on", "is_active", "notes",
        )
        widgets = {"joined_on": DateInput(), "notes": forms.Textarea(attrs={"rows": 3})}


class StockIdentificationFormForm(forms.ModelForm):
    class Meta:
        model = StockIdentificationForm
        fields = ("inventory_year", "head_ministry", "inspection_date")
        widgets = {"inspection_date": DateInput()}

    def clean_inventory_year(self):
        year = self.cleaned_data["inventory_year"]
        if year < 1900 or year > date.today().year + 1:
            raise forms.ValidationError("Enter a year between 1900 and next year.")
        return year


class StockIdentificationItemForm(forms.ModelForm):
    class Meta:
        model = StockIdentificationItem
        fields = ("item_name", "quantity", "unit_price", "purchase_year", "remark", "sort_order")
        widgets = {"remark": forms.Textarea(attrs={"rows": 3})}

    def clean_purchase_year(self):
        year = self.cleaned_data.get("purchase_year")
        if year and (year < 1800 or year > date.today().year + 1):
            raise forms.ValidationError("Enter a valid purchase year, or leave it blank.")
        return year


class StockIdentificationSignForm(forms.Form):
    leader_signature = forms.CharField(
        max_length=160, label="Ministry leader signature",
        help_text="Type your full name. The system records your account and signing time.",
    )
    certify = forms.BooleanField(
        label="I certify that this inventory was checked and the information is accurate to the best of my knowledge."
    )


class MinistryMemberSpotlightForm(forms.ModelForm):
    image = forms.FileField(
        required=False, label="Member photo",
        help_text="Optional JPG, PNG, or WebP. It will be resized below 1 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )
    remove_image = forms.BooleanField(required=False, label="Remove the current photo and use the placeholder")
    consent_confirmed = forms.BooleanField(
        required=False,
        label="The member (or parent/guardian for a child) approved this photo and message",
        help_text="Required before publishing the profile on the public ministry page.",
    )

    class Meta:
        model = MinistryMemberSpotlight
        fields = ("display_name", "role", "short_message", "is_public", "sort_order")
        widgets = {"short_message": forms.Textarea(attrs={"rows": 4, "maxlength": 500})}

    def clean(self):
        data = super().clean()
        if data.get("is_public") and not data.get("consent_confirmed"):
            self.add_error("consent_confirmed", "Confirm permission before publishing this member profile.")
        return data

    def clean_image(self):
        upload = self.cleaned_data.get("image")
        if not upload:
            return upload
        upload = validate_gallery_image(upload)
        try:
            self.optimized_image = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return upload

    def save(self, commit=True):
        spotlight = super().save(commit=False)
        if self.cleaned_data.get("remove_image"):
            spotlight.image_blob = b""
            spotlight.image_content_type = ""
            spotlight.image_filename = ""
        upload = self.cleaned_data.get("image")
        if upload:
            data, filename, content_type = self.optimized_image
            spotlight.image_blob = data
            spotlight.image_content_type = content_type
            spotlight.image_filename = filename
        if commit:
            spotlight.save()
        return spotlight


class BirthdayCelebrationForm(forms.ModelForm):
    image = forms.FileField(
        required=False, label="Birthday photo",
        help_text="Optional JPG, PNG, or WebP. It will be automatically resized below 1 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )
    remove_image = forms.BooleanField(required=False, label="Remove the current photo and use the birthday placeholder")

    class Meta:
        model = BirthdayCelebration
        fields = ("child_profile", "member_name", "celebration_date", "message", "visibility", "consent_confirmed", "is_active")
        widgets = {
            "celebration_date": DateInput(),
            "message": forms.Textarea(attrs={"rows": 5, "maxlength": 800}),
        }
        labels = {"message": "Birthday message from the ministry", "visibility": "Who can see the celebration?"}
        help_texts = {
            "child_profile": "Optional. Select a protected Kids & Youth profile to reuse the approved name and photo.",
            "visibility": "Public celebrations may appear on the homepage and can be opened from shared links. Wishes and reactions still require sign-in.",
        }

    def __init__(self, *args, ministry=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["child_profile"].queryset = ministry.child_profiles.filter(is_active=True) if ministry else ChildProfile.objects.none()

    def clean_consent_confirmed(self):
        if not self.cleaned_data.get("consent_confirmed"):
            raise forms.ValidationError("Consent is required for the selected visibility and social sharing.")
        return True

    def clean_image(self):
        upload = self.cleaned_data.get("image")
        if not upload:
            return upload
        upload = validate_gallery_image(upload)
        try:
            self.optimized_image = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return upload

    def save(self, commit=True):
        celebration = super().save(commit=False)
        child = self.cleaned_data.get("child_profile")
        if child:
            celebration.member_name = child.full_name
            if not self.cleaned_data.get("image") and not celebration.image_blob and child.photo_blob and child.photo_consent:
                celebration.image_blob = child.photo_blob
                celebration.image_content_type = child.photo_content_type
                celebration.image_filename = child.photo_filename
        if self.cleaned_data.get("remove_image"):
            celebration.image_blob = b""
            celebration.image_content_type = ""
            celebration.image_filename = ""
        if self.cleaned_data.get("image"):
            celebration.image_blob, celebration.image_filename, celebration.image_content_type = self.optimized_image
        if commit:
            celebration.save()
        return celebration


class BirthdayWishForm(forms.ModelForm):
    class Meta:
        model = BirthdayWish
        fields = ("message",)
        labels = {"message": "Write a warm birthday wish"}
        widgets = {"message": forms.Textarea(attrs={"rows": 3, "maxlength": 600, "placeholder": "Share a kind message…"})}


class StudentAchievementForm(forms.ModelForm):
    image = forms.FileField(
        required=False, label="Student recognition photo",
        help_text="Optional JPG, PNG, or WebP. It will be automatically resized below 1 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )
    remove_image = forms.BooleanField(required=False, label="Remove the current photo and use the achievement placeholder")

    class Meta:
        model = StudentAchievement
        fields = (
            "child_profile", "student_name", "kind", "recognition_title", "recognition_date",
            "academic_year", "message", "visibility", "consent_confirmed", "is_active",
        )
        widgets = {
            "recognition_date": DateInput(),
            "message": forms.Textarea(attrs={"rows": 5, "maxlength": 1000}),
        }
        labels = {
            "student_name": "Student display name",
            "kind": "Recognition type",
            "recognition_title": "Award or recognition",
            "visibility": "Who can see this recognition?",
        }
        help_texts = {
            "child_profile": "Optional. Select a protected Kids & Youth profile to reuse the approved name and photo.",
            "visibility": "Public recognitions may appear on the homepage and Achievement Corner. Members-only recognitions stay inside the portal.",
        }

    def __init__(self, *args, ministry=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["child_profile"].queryset = ministry.child_profiles.filter(is_active=True) if ministry else ChildProfile.objects.none()

    def clean_consent_confirmed(self):
        if not self.cleaned_data.get("consent_confirmed"):
            raise forms.ValidationError("Parent or legal guardian consent is required before saving this recognition.")
        return True

    def clean_image(self):
        upload = self.cleaned_data.get("image")
        if not upload:
            return upload
        upload = validate_gallery_image(upload)
        try:
            self.optimized_image = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return upload

    def save(self, commit=True):
        achievement = super().save(commit=False)
        child = self.cleaned_data.get("child_profile")
        if child:
            achievement.student_name = child.full_name
            if not self.cleaned_data.get("image") and not achievement.image_blob and child.photo_blob and child.photo_consent:
                achievement.image_blob = child.photo_blob
                achievement.image_content_type = child.photo_content_type
                achievement.image_filename = child.photo_filename
        if self.cleaned_data.get("remove_image"):
            achievement.image_blob = b""
            achievement.image_content_type = ""
            achievement.image_filename = ""
        if self.cleaned_data.get("image"):
            achievement.image_blob, achievement.image_filename, achievement.image_content_type = self.optimized_image
        if commit:
            achievement.save()
        return achievement


class ChildProfileForm(forms.ModelForm):
    photo = forms.FileField(
        required=False, label="Private profile photo",
        help_text="Stored privately and resized below 1 MB. It is never published automatically.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )
    remove_photo = forms.BooleanField(required=False, label="Remove current photo")

    class Meta:
        model = ChildProfile
        fields = (
            "first_name", "middle_name", "last_name", "birth_date", "birth_month", "birth_day", "gender", "grade",
            "mother_name", "father_or_guardian_name", "primary_phone", "secondary_phone", "parent_email",
            "address_line", "city", "state", "postal_code", "allergy_notes", "emergency_contact",
            "emergency_phone", "email_consent", "photo_consent", "consent_recorded_on",
            "is_active", "notes",
        )
        widgets = {
            "birth_date": DateInput(), "consent_recorded_on": DateInput(),
            "allergy_notes": forms.Textarea(attrs={"rows": 3}), "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["birth_date"].label = "Complete birth date (if year is known)"
        self.fields["birth_month"].label = "Birth month"
        self.fields["birth_day"].label = "Birth day"
        self.fields["birth_month"].help_text = "Use month and day when the birth year is not known."

    def clean(self):
        cleaned = super().clean()
        birth_date = cleaned.get("birth_date")
        if birth_date:
            cleaned["birth_month"], cleaned["birth_day"] = birth_date.month, birth_date.day
        month, day = cleaned.get("birth_month"), cleaned.get("birth_day")
        if bool(month) != bool(day):
            self.add_error("birth_day" if month else "birth_month", "Enter both the birth month and day.")
        elif month and day:
            try:
                date(2000, month, day)
            except ValueError:
                self.add_error("birth_day", "Enter a valid birthday.")
        if any(cleaned.get(name) for name in ("email_consent", "photo_consent")) and not cleaned.get("consent_recorded_on"):
            self.add_error("consent_recorded_on", "Record the date when the parent or guardian gave consent.")
        return cleaned

    def validate_unique(self):
        try:
            super().validate_unique()
        except forms.ValidationError as exc:
            if "__all__" in exc.error_dict:
                self.add_error(
                    None,
                    "A child or youth with this name and birth date already exists. "
                    "Return to the roster and edit the existing profile instead.",
                )
            for field, errors in exc.error_dict.items():
                if field != "__all__":
                    self.add_error(field, errors)

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        if not upload:
            return upload
        upload = validate_gallery_image(upload)
        try:
            self.optimized_photo = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return upload

    def save(self, commit=True):
        child = super().save(commit=False)
        if self.cleaned_data.get("remove_photo"):
            child.photo_blob = b""
            child.photo_content_type = ""
            child.photo_filename = ""
        if self.cleaned_data.get("photo"):
            child.photo_blob, child.photo_filename, child.photo_content_type = self.optimized_photo
        if commit:
            child.save()
        return child


class YouthRosterImportForm(forms.Form):
    default_grade = forms.ChoiceField(
        label="Classification for this import",
        choices=ChildProfile.Grade.choices,
        initial=ChildProfile.Grade.YOUTH,
        help_text="Applied to every new profile in this import. Choose Youth — high school and above for this roster.",
    )
    update_existing_grade = forms.BooleanField(
        required=False,
        label="Also replace the grade/classification on matching existing profiles",
        help_text="Select this when correcting a roster that was imported with the wrong grade.",
    )
    roster = forms.CharField(
        label="Youth roster",
        widget=forms.Textarea(attrs={"rows": 18, "placeholder": "No\tFull Name\tDOB\n1\tExample Name\tApril 7"}),
        help_text="Paste tab-separated rows from a spreadsheet, or CSV rows with Full Name and DOB. Unknown birth years are preserved as month and day only.",
    )


class PromotionRecognitionForm(forms.ModelForm):
    class Meta:
        model = PromotionRecognition
        fields = (
            "child", "ceremony_date", "academic_year", "from_group", "to_group",
            "certificate_prepared", "gift_prepared", "presented", "notes",
        )
        widgets = {"ceremony_date": DateInput(), "notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, ministry=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["child"].queryset = ministry.child_profiles.filter(is_active=True) if ministry else ChildProfile.objects.none()


class MinistryContactForm(forms.ModelForm):
    website = forms.CharField(required=False, widget=forms.HiddenInput, label="Leave blank")

    class Meta:
        model = MinistryInquiry
        fields = ("name", "email", "phone", "message")
        widgets = {"message": forms.Textarea(attrs={"rows": 5})}

    def clean_website(self):
        value = self.cleaned_data.get("website")
        if value:
            raise forms.ValidationError("Unable to submit this form.")
        return value


class MinistryJoinForm(MinistryContactForm):
    class Meta(MinistryContactForm.Meta):
        fields = ("name", "email", "phone", "area_interest", "message")
        labels = {"area_interest": "Area of interest", "message": "Additional message"}


class MinistryInquiryResponseForm(forms.Form):
    subject = forms.CharField(max_length=200)
    message = forms.CharField(
        label="Your response",
        max_length=5000,
        widget=forms.Textarea(attrs={"rows": 10, "placeholder": "Write a warm, helpful response…"}),
    )


class MinistryProfileForm(forms.ModelForm):
    class Meta:
        model = Ministry
        fields = (
            "description", "mission", "serves", "regular_activities", "participation",
            "cash_app", "zelle",
        )
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "mission": forms.Textarea(attrs={"rows": 4}),
            "serves": forms.Textarea(attrs={"rows": 3}),
            "regular_activities": forms.Textarea(attrs={"rows": 4}),
            "participation": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_cash_app(self):
        value = self.cleaned_data.get("cash_app", "").strip()
        if value and not value.startswith("$"):
            value = f"${value}"
        if value and (" " in value or len(value) < 2):
            raise forms.ValidationError("Enter a valid public $Cashtag, such as $BethelYouth.")
        return value


class GalleryPhotoForm(forms.ModelForm):
    image = forms.FileField(
        label="Photo", help_text="JPG, PNG, or WebP; maximum 4 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": "1"}),
    )

    class Meta:
        model = GalleryPhoto
        fields = ("caption", "occasion", "year", "is_public")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["year"].initial = date.today().year

    def clean_year(self):
        year = self.cleaned_data["year"]
        if not 2000 <= year <= date.today().year + 1:
            raise forms.ValidationError("Enter a year between 2000 and next year.")
        return year

    def clean_image(self):
        upload = validate_gallery_image(self.cleaned_data["image"])
        try:
            self.optimized_image = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return upload

    def save(self, commit=True):
        photo = super().save(commit=False)
        upload = self.cleaned_data["image"]
        photo.image_blob, photo.filename, photo.content_type = self.optimized_image
        if commit:
            photo.save()
        return photo


class PortalGalleryPhotoForm(GalleryPhotoForm):
    ministry = forms.ModelChoiceField(queryset=Ministry.objects.none())
    album = forms.ModelChoiceField(queryset=GalleryAlbum.objects.none(), required=False, help_text="Optional photo album.")

    field_order = ("ministry", "album", "image", "caption", "occasion", "year", "is_public")

    def __init__(self, *args, ministries=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ministry"].queryset = ministries if ministries is not None else Ministry.objects.none()
        self.fields["album"].queryset = GalleryAlbum.objects.filter(ministry__in=self.fields["ministry"].queryset)

    def clean(self):
        cleaned = super().clean()
        album, ministry = cleaned.get("album"), cleaned.get("ministry")
        if album and ministry and album.ministry_id != ministry.pk:
            self.add_error("album", "Choose an album belonging to the selected ministry.")
        return cleaned


class GalleryAlbumForm(forms.ModelForm):
    ministry = forms.ModelChoiceField(queryset=Ministry.objects.none())

    class Meta:
        model = GalleryAlbum
        fields = ("ministry", "title", "event_date", "location", "description", "is_public")
        widgets = {"event_date": DateInput(), "description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, ministries=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ministry"].queryset = ministries if ministries is not None else Ministry.objects.none()


class GalleryPhotoMetadataForm(forms.ModelForm):
    class Meta:
        model = GalleryPhoto
        fields = ("album", "caption", "occasion", "year", "is_public")

    def __init__(self, *args, ministry=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["album"].queryset = ministry.gallery_albums.all() if ministry else GalleryAlbum.objects.none()


def validate_gallery_image(upload):
    try:
        return validate_image_upload(upload)
    except ImageProcessingError as exc:
        raise forms.ValidationError(str(exc)) from exc
