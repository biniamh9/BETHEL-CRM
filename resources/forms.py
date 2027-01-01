from django import forms
from django.conf import settings
from django.core.files.base import ContentFile

from .models import MarketplaceListing, Resource
from core.image_processing import ImageProcessingError, optimize_image_upload, validate_image_upload


class ResourceForm(forms.ModelForm):
    class Meta:
        model = Resource
        fields = ("title", "category", "ministry", "audience", "file", "url", "description", "pinned", "is_public")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ministry"].queryset = user.editable_ministries()
        if not user.is_church_admin:
            self.fields.pop("pinned")
            self.fields.pop("is_public")
        if not settings.UPLOADS_ENABLED:
            # e.g. on Vercel before Supabase Storage is configured: links only
            self.fields.pop("file")
            self.fields["url"].required = True
            self.fields["url"].help_text = "Paste a Google Drive, Dropbox, YouTube or website link. (File uploads aren't set up on this server yet.)"
        else:
            self.fields["file"].help_text = f"Up to {settings.MAX_UPLOAD_MB} MB."
        if not user.is_leadership:  # members can't post; view guards this too
            self.fields["audience"].choices = [c for c in Resource.Audience.choices if c[0] == "members"]


class MarketplaceListingForm(forms.ModelForm):
    class Meta:
        model = MarketplaceListing
        fields = ("title", "kind", "image", "description", "price", "price_note", "contact_name", "contact_phone", "contact_email", "meeting_details", "status", "expires_on")
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "expires_on": forms.DateInput(attrs={"type": "date"}),
            "image": forms.ClearableFileInput(attrs={"accept": ".jpg,.jpeg,.png,.webp", "data-optimize-image": "1"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not settings.UPLOADS_ENABLED:
            # Keep the control visible so leaders can see the merch-photo workflow.
            # Vercel requires Supabase Storage credentials before the upload can be saved.
            self.fields["image"].disabled = True
            self.fields["image"].help_text = (
                "Product photos are temporarily unavailable because Supabase Storage is not configured. "
                "Add the SUPABASE_S3_* variables in Vercel, then redeploy."
            )

    def clean_image(self):
        upload = self.cleaned_data.get("image")
        if not upload:
            return upload
        try:
            validate_image_upload(upload)
            data, filename, content_type = optimize_image_upload(upload)
        except ImageProcessingError as exc:
            raise forms.ValidationError(str(exc)) from exc
        optimized = ContentFile(data, name=filename)
        optimized.content_type = content_type
        return optimized
