from django import forms
from django.conf import settings

from .models import MarketplaceListing, Resource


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
        fields = ("title", "kind", "description", "price", "price_note", "contact_name", "contact_phone", "contact_email", "meeting_details", "status", "expires_on")
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "expires_on": forms.DateInput(attrs={"type": "date"}),
        }
