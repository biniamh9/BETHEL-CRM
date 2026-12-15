from django import forms

from .page_content import PAGE_DEFINITIONS, page_defaults
from .models import DailyBibleVerse


class HeroImageForm(forms.Form):
    POSITION_CHOICES = (
        ("center center", "Center"),
        ("center top", "Top"),
        ("center 35%", "Upper center"),
        ("center bottom", "Bottom"),
        ("left center", "Left"),
        ("right center", "Right"),
    )

    image = forms.ImageField(
        required=False,
        help_text="JPG, PNG, or WebP. The portal automatically resizes and compresses it below 1 MB.",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-optimize-image": ""}),
    )
    alt_text = forms.CharField(
        max_length=220, required=False,
        help_text="Briefly describe the image for visitors who use a screen reader.",
    )
    position = forms.ChoiceField(
        choices=POSITION_CHOICES,
        help_text="Choose which part of the photo remains visible on different screen sizes.",
    )
    remove_image = forms.BooleanField(
        required=False,
        label="Remove the uploaded image and restore the original design",
    )


class SitePageContentForm(forms.Form):
    def __init__(self, *args, page_slug, stored=None, **kwargs):
        initial = page_defaults(page_slug)
        initial.update(stored or {})
        kwargs.setdefault("initial", initial)
        super().__init__(*args, **kwargs)
        for key, (label, _default, kind) in PAGE_DEFINITIONS[page_slug]["fields"].items():
            widget = forms.Textarea(attrs={"rows": 5}) if kind == "textarea" else forms.TextInput()
            self.fields[key] = forms.CharField(label=label, required=True, widget=widget)


class DailyBibleVerseForm(forms.ModelForm):
    class Meta:
        model = DailyBibleVerse
        fields = (
            "display_date", "reference", "verse_text", "english_reference",
            "english_verse_text", "reflection", "is_active",
        )
        labels = {
            "reference": "Tigrigna reference",
            "verse_text": "Tigrigna Bible verse",
            "english_reference": "English reference",
            "english_verse_text": "English Bible verse",
        }
        widgets = {
            "display_date": forms.DateInput(attrs={"type": "date"}),
            "verse_text": forms.Textarea(attrs={"rows": 4}),
            "english_verse_text": forms.Textarea(attrs={"rows": 4}),
            "reflection": forms.Textarea(attrs={"rows": 4}),
        }
