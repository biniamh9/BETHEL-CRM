import csv
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import EmailMessage
from django.db import transaction
from django.db.models import Count, Prefetch, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    ActivityForm, GalleryAlbumForm, GalleryPhotoForm, GalleryPhotoMetadataForm, MinistryContactForm, MinistryJoinForm,
    BirthdayCelebrationForm, BirthdayWishForm, MinistryMemberSpotlightForm, MinistryProfileForm, ParticipantForm, PortalGalleryPhotoForm,
    ChildProfileForm, MinistryInquiryResponseForm, PromotionRecognitionForm, StudentAchievementForm, YouthRosterImportForm,
    StockIdentificationFormForm, StockIdentificationItemForm, StockIdentificationSignForm,
)
from .models import Activity, BirthdayCelebration, BirthdayReaction, BirthdayWish, ChildProfile, GalleryAlbum, GalleryPhoto, InquiryBlockRule, Ministry, MinistryAnnouncement, MinistryInquiry, MinistryInquiryResponse, MinistryMemberSpotlight, Participant, PromotionRecognition, StudentAchievement, StockIdentificationForm, StockIdentificationItem
from .forms import validate_gallery_image
from core.image_processing import ImageProcessingError, automatic_caption, optimize_image_upload
from .response_drafting import prepare_inquiry_response
from .roster_import import parse_roster
from .spam import assess_inquiry, client_ip_hash, create_block_rules

ACTIVITY_IMAGE_EXTENSIONS = {".gif", ".jpeg", ".jpg", ".png", ".webp"}


def public_ministry_list(request):
    from core.models import HeroImage
    ministries = list(Ministry.objects.filter(is_public=True).prefetch_related("leaders"))
    card_images = {
        image.placement.removeprefix("ministry-card:"): image
        for image in HeroImage.objects.filter(placement__startswith="ministry-card:")
    }
    for ministry in ministries:
        ministry.card_image = card_images.get(ministry.slug)
    return render(request, "ministries/public_list.html", {"ministries": ministries})


def public_ministry_detail(request, slug):
    ministry = get_object_or_404(Ministry.objects.filter(is_public=True), slug=slug)
    from events.models import Event
    from core.models import HeroImage
    public_photos = GalleryPhoto.objects.filter(is_public=True).order_by("created_at")
    gallery_albums = list(ministry.gallery_albums.filter(
        is_public=True, photos__is_public=True,
    ).annotate(
        photo_count=Count("photos", filter=Q(photos__is_public=True), distinct=True),
    ).prefetch_related(Prefetch("photos", queryset=public_photos, to_attr="public_photos")).distinct()[:3])
    for album in gallery_albums:
        album.cover_photo = album.public_photos[0] if album.public_photos else None
    feature_photo = ministry.gallery_photos.filter(
        is_public=True, album__isnull=True,
    ).order_by("-created_at").first()
    return render(request, "ministries/public_detail.html", {
        "ministry": ministry,
        "page_hero": HeroImage.objects.filter(placement=f"ministry:{ministry.slug}").first(),
        "page_story": HeroImage.objects.filter(placement=f"ministry-story:{ministry.slug}").first(),
        "upcoming": Event.occurrences_between(
            date.today(), date.today() + timedelta(days=90), ministry.events.filter(is_public=True)
        )[:6],
        "announcements": ministry.announcements.filter(status=MinistryAnnouncement.Status.PUBLISHED)[:6],
        "gallery_albums": gallery_albums,
        "feature_photo": feature_photo,
        "has_gallery_content": bool(gallery_albums) or feature_photo is not None,
        "member_spotlights": ministry.member_spotlights.filter(is_public=True),
    })


def public_member_spotlight_image(request, slug, pk):
    spotlight = get_object_or_404(MinistryMemberSpotlight.objects.select_related("ministry"), pk=pk, ministry__slug=slug)
    allowed = spotlight.is_public or (
        request.user.is_authenticated and request.user.can_edit_ministry(spotlight.ministry)
    )
    if not allowed or not spotlight.image_blob:
        raise Http404
    return HttpResponse(bytes(spotlight.image_blob), content_type=spotlight.image_content_type or "image/jpeg")


def public_birthday_detail(request, pk):
    celebration = get_object_or_404(
        BirthdayCelebration.objects.select_related("ministry").annotate(
            reaction_count=Count("reactions", distinct=True), wish_count=Count("wishes", distinct=True),
        ),
        pk=pk, is_active=True, visibility=BirthdayCelebration.Visibility.PUBLIC,
    )
    return render(request, "ministries/public_birthday_detail.html", {
        "celebration": celebration,
        "share_url": request.build_absolute_uri(celebration.get_public_url()),
        "share_text": f"Join Bethel Eritrean Church in wishing {celebration.member_name} a happy birthday!",
    })


def public_birthday_image(request, pk):
    celebration = get_object_or_404(
        BirthdayCelebration,
        pk=pk, is_active=True, visibility=BirthdayCelebration.Visibility.PUBLIC,
    )
    if not celebration.image_blob or celebration.image_content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise Http404
    response = HttpResponse(bytes(celebration.image_blob), content_type=celebration.image_content_type)
    response["Content-Disposition"] = f'inline; filename="{celebration.image_filename.replace(chr(34), "")}"'
    response["Cache-Control"] = "public, max-age=3600"
    return response


def public_achievement_list(request):
    achievements = StudentAchievement.objects.filter(
        is_active=True, visibility=StudentAchievement.Visibility.PUBLIC,
    ).select_related("ministry")
    return render(request, "ministries/public_achievement_list.html", {"achievements": achievements})


def public_achievement_image(request, pk):
    achievement = get_object_or_404(
        StudentAchievement,
        pk=pk, is_active=True, visibility=StudentAchievement.Visibility.PUBLIC,
    )
    if not achievement.image_blob or achievement.image_content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise Http404
    response = HttpResponse(bytes(achievement.image_blob), content_type=achievement.image_content_type)
    response["Content-Disposition"] = f'inline; filename="{achievement.image_filename.replace(chr(34), "")}"'
    response["Cache-Control"] = "public, max-age=3600"
    return response


def public_ministry_inquiry(request, slug, kind):
    ministry = get_object_or_404(Ministry.objects.filter(is_public=True), slug=slug)
    if kind not in {MinistryInquiry.Kind.CONTACT, MinistryInquiry.Kind.JOIN}:
        raise PermissionDenied
    form_class = MinistryJoinForm if kind == MinistryInquiry.Kind.JOIN else MinistryContactForm
    form = form_class(request.POST or None)
    if request.method == "POST" and form.is_valid():
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
        client = forwarded or request.META.get("REMOTE_ADDR", "unknown")
        throttle_key = f"ministry-inquiry:{client}:{ministry.pk}"
        attempts = cache.get(throttle_key, 0)
        if attempts >= 5:
            form.add_error(None, "Too many submissions. Please wait a few minutes and try again.")
        else:
            cache.set(throttle_key, attempts + 1, 600)
            inquiry = form.save(commit=False)
            inquiry.ministry = ministry
            inquiry.kind = kind
            inquiry.source_ip_hash = client_ip_hash(request)
            assessment = assess_inquiry(
                email=inquiry.email, message=inquiry.message, ip_hash=inquiry.source_ip_hash,
            )
            if assessment.blocked:
                messages.success(request, "Thank you. Your message was sent securely to the ministry team.")
                return redirect(ministry.get_public_url())
            inquiry.spam_score = assessment.score
            inquiry.spam_reason = assessment.reason
            if assessment.score >= 6:
                inquiry.status = MinistryInquiry.Status.SPAM
            inquiry.save()
            messages.success(request, "Thank you. Your message was sent securely to the ministry team.")
            return redirect(ministry.get_public_url())
    return render(request, "ministries/public_inquiry.html", {
        "form": form, "ministry": ministry, "kind": kind,
    })


def _activity_image_paths():
    """Return web-compatible, optimized photographs from the repository."""
    root = Path(settings.BASE_DIR) / "images"
    if not root.is_dir():
        return []
    return [
        f"activity-images/{path.name}"
        for path in sorted(root.iterdir(), key=lambda item: item.name.lower())
        if path.is_file() and path.suffix.lower() in ACTIVITY_IMAGE_EXTENSIONS
    ]


def _get_ministry(request, slug, edit=False):
    ministry = get_object_or_404(Ministry, slug=slug)
    allowed = request.user.can_edit_ministry(ministry) if edit else request.user.can_view_ministry(ministry)
    if not allowed:
        raise PermissionDenied
    return ministry


@login_required
def ministry_list(request):
    ministries = request.user.visible_ministries().annotate(
        n_activities=Count("activities", distinct=True),
        n_participants=Count("participants", distinct=True),
    ).prefetch_related("leaders")
    return render(request, "ministries/list.html", {"ministries": ministries})


@login_required
def stock_inventory_hub(request):
    visible = request.user.visible_ministries()
    forms = StockIdentificationForm.objects.filter(ministry__in=visible).select_related(
        "ministry", "signed_by", "created_by"
    ).prefetch_related("items")
    year = request.GET.get("year", "").strip()
    if year.isdigit():
        forms = forms.filter(inventory_year=int(year))
    editable_ids = set(request.user.editable_ministries().values_list("pk", flat=True))
    years = StockIdentificationForm.objects.filter(ministry__in=visible).values_list(
        "inventory_year", flat=True
    ).distinct().order_by("-inventory_year")
    return render(request, "ministries/inventory/hub.html", {
        "stock_forms": forms, "ministries": visible, "editable_ids": editable_ids,
        "years": years, "selected_year": year,
    })


def _stock_form_for_request(request, slug, pk, edit=False):
    ministry = _get_ministry(request, slug, edit=edit)
    stock_form = get_object_or_404(
        StockIdentificationForm.objects.select_related("ministry", "signed_by", "created_by").prefetch_related("items"),
        pk=pk, ministry=ministry,
    )
    return ministry, stock_form


@login_required
def stock_inventory_create(request, slug):
    ministry = _get_ministry(request, slug, edit=True)
    initial = {
        "inventory_year": timezone.localdate().year,
        "inspection_date": timezone.localdate(),
        "head_ministry": ministry.leader_display or request.user.get_full_name() or request.user.username,
    }
    form = StockIdentificationFormForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        if StockIdentificationForm.objects.filter(
            ministry=ministry, inventory_year=form.cleaned_data["inventory_year"]
        ).exists():
            form.add_error("inventory_year", "This ministry already has a Stock Identification Form for that year.")
        else:
            stock_form = form.save(commit=False)
            stock_form.ministry = ministry
            stock_form.created_by = request.user
            stock_form.save()
            messages.success(request, "Annual Stock Identification Form created. Add every inventory item, then sign it.")
            return redirect("ministries:stock_inventory_detail", slug=ministry.slug, pk=stock_form.pk)
    return render(request, "ministries/inventory/form.html", {
        "form": form, "ministry": ministry, "stock_form": None,
    })


@login_required
def stock_inventory_edit(request, slug, pk):
    ministry, stock_form = _stock_form_for_request(request, slug, pk, edit=True)
    if stock_form.is_completed:
        messages.error(request, "This signed form is locked. A church administrator must reopen it before changes can be made.")
        return redirect("ministries:stock_inventory_detail", slug=slug, pk=pk)
    form = StockIdentificationFormForm(request.POST or None, instance=stock_form)
    if request.method == "POST" and form.is_valid():
        duplicate = StockIdentificationForm.objects.exclude(pk=stock_form.pk).filter(
            ministry=ministry, inventory_year=form.cleaned_data["inventory_year"]
        ).exists()
        if duplicate:
            form.add_error("inventory_year", "This ministry already has a Stock Identification Form for that year.")
        else:
            form.save()
            messages.success(request, "Inventory form details updated.")
            return redirect("ministries:stock_inventory_detail", slug=slug, pk=pk)
    return render(request, "ministries/inventory/form.html", {
        "form": form, "ministry": ministry, "stock_form": stock_form,
    })


@login_required
def stock_inventory_detail(request, slug, pk):
    ministry, stock_form = _stock_form_for_request(request, slug, pk)
    return render(request, "ministries/inventory/detail.html", {
        "ministry": ministry, "stock_form": stock_form,
        "can_edit": request.user.can_edit_ministry(ministry),
        "sign_form": StockIdentificationSignForm(initial={
            "leader_signature": request.user.get_full_name() or request.user.username,
        }),
    })


@login_required
def stock_inventory_item_edit(request, slug, pk, item_pk=None):
    ministry, stock_form = _stock_form_for_request(request, slug, pk, edit=True)
    if stock_form.is_completed:
        messages.error(request, "Signed inventory forms are locked.")
        return redirect("ministries:stock_inventory_detail", slug=slug, pk=pk)
    item = get_object_or_404(StockIdentificationItem, pk=item_pk, stock_form=stock_form) if item_pk else None
    initial = {"sort_order": stock_form.items.count() + 1} if item is None else None
    form = StockIdentificationItemForm(request.POST or None, instance=item, initial=initial)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.stock_form = stock_form
        item.save()
        messages.success(request, "Inventory item saved.")
        return redirect("ministries:stock_inventory_detail", slug=slug, pk=pk)
    return render(request, "ministries/inventory/item_form.html", {
        "form": form, "ministry": ministry, "stock_form": stock_form, "item": item,
    })


@login_required
@require_POST
def stock_inventory_item_delete(request, slug, pk, item_pk):
    _, stock_form = _stock_form_for_request(request, slug, pk, edit=True)
    if stock_form.is_completed:
        messages.error(request, "Signed inventory forms are locked.")
    else:
        get_object_or_404(StockIdentificationItem, pk=item_pk, stock_form=stock_form).delete()
        messages.success(request, "Inventory item removed.")
    return redirect("ministries:stock_inventory_detail", slug=slug, pk=pk)


@login_required
@require_POST
def stock_inventory_sign(request, slug, pk):
    _, stock_form = _stock_form_for_request(request, slug, pk, edit=True)
    if stock_form.is_completed:
        messages.info(request, "This form is already signed.")
    elif not stock_form.items.exists():
        messages.error(request, "Add at least one inventory item before signing the form.")
    else:
        form = StockIdentificationSignForm(request.POST)
        if form.is_valid():
            stock_form.sign(request.user, form.cleaned_data["leader_signature"])
            stock_form.save(update_fields=("status", "leader_signature", "signed_by", "signed_at", "updated_at"))
            messages.success(request, "Inventory check completed and signed. The form is now locked.")
        else:
            messages.error(request, "Confirm the certification and enter the ministry leader’s full name.")
    return redirect("ministries:stock_inventory_detail", slug=slug, pk=pk)


@login_required
@require_POST
def stock_inventory_reopen(request, slug, pk):
    if not request.user.is_church_admin:
        raise PermissionDenied
    _, stock_form = _stock_form_for_request(request, slug, pk)
    stock_form.status = StockIdentificationForm.Status.DRAFT
    stock_form.leader_signature = ""
    stock_form.signed_by = None
    stock_form.signed_at = None
    stock_form.save(update_fields=("status", "leader_signature", "signed_by", "signed_at", "updated_at"))
    messages.success(request, "The inventory form was reopened for corrections.")
    return redirect("ministries:stock_inventory_detail", slug=slug, pk=pk)


@login_required
def all_activities(request):
    """Every recorded activity across the ministries this person can see."""
    visible = request.user.visible_ministries()
    qs = Activity.objects.filter(ministry__in=visible).select_related("ministry", "created_by").prefetch_related("gallery_photos")
    slug = request.GET.get("ministry")
    if slug:
        qs = qs.filter(ministry__slug=slug)
    if request.GET.get("kind"):
        qs = qs.filter(kind=request.GET["kind"])
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(summary__icontains=q) | Q(follow_up__icontains=q))
    period = request.GET.get("period", "90")
    if period != "all":
        qs = qs.filter(date__gte=date.today() - timedelta(days=int(period) if period.isdigit() else 90))
    if request.GET.get("followups") == "1":
        qs = qs.exclude(follow_up="")
    totals = qs.aggregate(attendance=Sum("attendance"), hours=Sum("volunteer_hours"))
    if request.GET.get("export") == "csv":
        return _activities_csv(qs, "all-activities")
    activities = list(qs[:200])
    editable_ministry_ids = set(request.user.editable_ministries().values_list("pk", flat=True))
    for activity in activities:
        activity.can_manage = activity.ministry_id in editable_ministry_ids
    images = _activity_image_paths()
    if images:
        for activity in activities:
            activity.image_static_path = images[activity.pk % len(images)]
    return render(request, "ministries/activities.html", {
        "activities": activities, "count": qs.count(), "totals": totals,
        "ministries": visible, "editable": request.user.editable_ministries(),
        "kinds": Activity.Kind.choices, "period": period,
        "has_activity_images": bool(images),
    })


def _activities_csv(qs, name):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    writer = csv.writer(response)
    writer.writerow(["Date", "Ministry", "Title", "Type", "Location", "Attendance", "Volunteer hours", "Summary", "Follow-up", "Recorded by"])
    for a in qs:
        writer.writerow([a.date, a.ministry.name, a.title, a.get_kind_display(), a.location, a.attendance,
                         a.volunteer_hours, a.summary, a.follow_up, a.created_by or ""])
    return response


@login_required
def ministry_detail(request, slug):
    ministry = _get_ministry(request, slug)
    activities = ministry.activities.all()
    kind = request.GET.get("kind")
    if kind:
        activities = activities.filter(kind=kind)
    since = date.today() - timedelta(days=90)
    recent = ministry.activities.filter(date__gte=since)
    stats = recent.aggregate(total_attendance=Sum("attendance"), hours=Sum("volunteer_hours"))
    stats["count"] = recent.count()
    from events.models import Event
    from resources.models import Resource

    return render(request, "ministries/detail.html", {
        "upcoming": Event.occurrences_between(date.today(), date.today() + timedelta(days=30), ministry.events.all())[:6],
        "resources": Resource.visible_to(request.user).filter(ministry=ministry)[:6],
        "ministry": ministry,
        "activities": activities.prefetch_related("attendees")[:50],
        "participants": ministry.participants.filter(is_active=True),
        "member_spotlights": ministry.member_spotlights.all(),
        "inactive_count": ministry.participants.filter(is_active=False).count(),
        "stats": stats,
        "kinds": Activity.Kind.choices,
        "current_kind": kind,
        "can_edit": request.user.can_edit_ministry(ministry),
        "pending_inquiries": ministry.inquiries.filter(status=MinistryInquiry.Status.PENDING)[:8],
    })


@login_required
def ministry_profile_edit(request, slug):
    ministry = _get_ministry(request, slug, edit=True)
    form = MinistryProfileForm(request.POST or None, instance=ministry)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Public ministry information updated.")
        return redirect("ministries:detail", slug=ministry.slug)
    return render(request, "ministries/form.html", {
        "form": form, "ministry": ministry, "title": "Edit public ministry information",
    })


@login_required
def gallery_manage(request, slug):
    ministry = _get_ministry(request, slug, edit=True)
    form = GalleryPhotoForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        photo = form.save(commit=False)
        photo.ministry = ministry
        photo.created_by = request.user
        photo.save()
        messages.success(request, "Photo uploaded to the ministry gallery.")
        return redirect("ministries:gallery", slug=ministry.slug)
    return render(request, "ministries/gallery.html", {
        "ministry": ministry, "form": form, "photos": ministry.gallery_photos.all(),
    })


@login_required
def gallery_hub(request):
    """One discoverable gallery workspace for every ministry the user can edit."""
    ministries = request.user.editable_ministries().order_by("name")
    if not ministries.exists():
        raise PermissionDenied
    form = PortalGalleryPhotoForm(request.POST or None, request.FILES or None, ministries=ministries)
    if request.method == "POST" and form.is_valid():
        photo = form.save(commit=False)
        photo.ministry = form.cleaned_data["ministry"]
        photo.album = form.cleaned_data.get("album")
        photo.created_by = request.user
        photo.save()
        messages.success(request, "Photo uploaded and added to the public activity gallery.")
        return redirect("ministries:gallery_hub")
    photos = GalleryPhoto.objects.filter(ministry__in=ministries).select_related("ministry", "album")
    return render(request, "ministries/gallery_hub.html", {
        "form": form, "photos": photos, "ministries": ministries,
        "albums": GalleryAlbum.objects.filter(ministry__in=ministries).select_related("ministry"),
        "occasion_choices": GalleryPhoto.Occasion.choices,
    })


@login_required
@require_POST
def gallery_batch_upload(request):
    """Accept one optimized photo at a time from the portal's sequential batch uploader."""
    ministries = request.user.editable_ministries()
    ministry = get_object_or_404(ministries, pk=request.POST.get("ministry"))
    album = None
    if request.POST.get("album"):
        album = get_object_or_404(GalleryAlbum, pk=request.POST["album"], ministry=ministry)
    occasion = request.POST.get("occasion")
    valid_occasions = {value for value, _label in GalleryPhoto.Occasion.choices}
    if occasion not in valid_occasions:
        return JsonResponse({"error": "Choose a valid occasion."}, status=400)
    try:
        year = int(request.POST.get("year", ""))
    except ValueError:
        year = 0
    if not 2000 <= year <= date.today().year + 1:
        return JsonResponse({"error": "Choose a valid year."}, status=400)
    upload = request.FILES.get("image")
    if not upload:
        return JsonResponse({"error": "Choose a photo."}, status=400)
    try:
        validate_gallery_image(upload)
        data, filename, content_type = optimize_image_upload(upload)
    except (ImageProcessingError, ValidationError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    caption = request.POST.get("caption", "").strip()[:220] or automatic_caption(
        upload.name, album.title if album else ""
    )
    photo = GalleryPhoto.objects.create(
        ministry=ministry, album=album, caption=caption, occasion=occasion, year=year,
        image_blob=data, content_type=content_type, filename=filename,
        is_public=request.POST.get("is_public") == "on", created_by=request.user,
    )
    return JsonResponse({
        "id": photo.pk, "caption": photo.caption, "size": len(data), "image_url": photo.get_image_url(),
    }, status=201)


@login_required
def gallery_album_edit(request, pk=None):
    ministries = request.user.editable_ministries().order_by("name")
    if not ministries.exists():
        raise PermissionDenied
    album = get_object_or_404(GalleryAlbum, pk=pk, ministry__in=ministries) if pk else None
    form = GalleryAlbumForm(request.POST or None, instance=album, ministries=ministries)
    if request.method == "POST" and form.is_valid():
        album = form.save(commit=False)
        if not album.created_by_id:
            album.created_by = request.user
        album.save()
        messages.success(request, "Photo album saved.")
        return redirect("ministries:gallery_hub")
    return render(request, "ministries/form.html", {
        "form": form, "ministry": album.ministry if album else ministries.first(),
        "title": "Edit photo album" if album else "Create photo album",
        "cancel_url": reverse("ministries:gallery_hub"),
    })


@login_required
def gallery_album_delete(request, pk):
    ministries = request.user.editable_ministries()
    album = get_object_or_404(GalleryAlbum, pk=pk, ministry__in=ministries)
    if request.method == "POST":
        album.delete()
        messages.success(request, "Album and its photos removed.")
    return redirect("ministries:gallery_hub")


@login_required
def gallery_delete(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    photo = get_object_or_404(GalleryPhoto, pk=pk, ministry=ministry)
    if request.method == "POST":
        photo.delete()
        messages.success(request, "Photo removed.")
        if request.POST.get("next") == "hub":
            return redirect("ministries:gallery_hub")
    return redirect("ministries:gallery", slug=ministry.slug)


@login_required
def gallery_photo_edit(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    photo = get_object_or_404(GalleryPhoto, pk=pk, ministry=ministry)
    form = GalleryPhotoMetadataForm(request.POST or None, instance=photo, ministry=ministry)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Photo details updated.")
        return redirect("ministries:gallery_hub")
    return render(request, "ministries/form.html", {
        "form": form, "ministry": ministry, "title": "Edit photo details",
        "cancel_url": reverse("ministries:gallery_hub"),
    })


@login_required
def inquiry_status(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    inquiry = get_object_or_404(MinistryInquiry, pk=pk, ministry=ministry)
    if request.method == "POST":
        allowed = {choice for choice, _ in MinistryInquiry.Status.choices}
        status = request.POST.get("status")
        if status in allowed:
            inquiry.status = status
            inquiry.save(update_fields=["status", "updated_at"])
            messages.success(request, "Inquiry status updated.")
    if request.POST.get("return_to") == "inquiry":
        return redirect("ministries:inquiry_respond", slug=ministry.slug, pk=inquiry.pk)
    return redirect("ministries:detail", slug=ministry.slug)


@login_required
def inquiry_hub(request):
    ministries = request.user.editable_ministries()
    if not ministries.exists():
        raise PermissionDenied
    status = request.GET.get("status", "")
    ministry_slug = request.GET.get("ministry", "")
    inquiries = MinistryInquiry.objects.filter(ministry__in=ministries).select_related("ministry").annotate(
        response_count=Count("responses"),
    )
    valid_statuses = {choice for choice, _ in MinistryInquiry.Status.choices}
    if status in valid_statuses:
        inquiries = inquiries.filter(status=status)
    else:
        status = ""
        inquiries = inquiries.exclude(status=MinistryInquiry.Status.SPAM)
    if ministry_slug and ministries.filter(slug=ministry_slug).exists():
        inquiries = inquiries.filter(ministry__slug=ministry_slug)
    else:
        ministry_slug = ""
    return render(request, "ministries/inquiry_hub.html", {
        "ministries": ministries,
        "inquiries": inquiries,
        "current_status": status,
        "current_ministry": ministry_slug,
        "statuses": MinistryInquiry.Status.choices,
    })


@login_required
def inquiry_list(request, slug):
    ministry = _get_ministry(request, slug, edit=True)
    status = request.GET.get("status", "")
    inquiries = ministry.inquiries.annotate(response_count=Count("responses"))
    valid_statuses = {choice for choice, _ in MinistryInquiry.Status.choices}
    if status in valid_statuses:
        inquiries = inquiries.filter(status=status)
    else:
        status = ""
        inquiries = inquiries.exclude(status=MinistryInquiry.Status.SPAM)
    return render(request, "ministries/inquiry_list.html", {
        "ministry": ministry,
        "inquiries": inquiries,
        "current_status": status,
        "statuses": MinistryInquiry.Status.choices,
    })


@login_required
@require_POST
def inquiry_mark_spam(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    inquiry = get_object_or_404(MinistryInquiry, pk=pk, ministry=ministry)
    create_block_rules(inquiry, request.user)
    inquiry.status = MinistryInquiry.Status.SPAM
    inquiry.spam_score = max(inquiry.spam_score, 100)
    inquiry.spam_reason = "Manually marked as spam and blocked"
    inquiry.save(update_fields=["status", "spam_score", "spam_reason", "updated_at"])
    messages.success(request, "Spam blocked. Future messages from this sender, network, or advertised website will be filtered.")
    return redirect("ministries:inquiry_hub")


@login_required
def inquiry_blocklist(request):
    if not request.user.is_church_admin:
        raise PermissionDenied
    rules = InquiryBlockRule.objects.filter(is_active=True).select_related("created_by")
    return render(request, "ministries/inquiry_blocklist.html", {"rules": rules})


@login_required
@require_POST
def inquiry_unblock(request, pk):
    if not request.user.is_church_admin:
        raise PermissionDenied
    rule = get_object_or_404(InquiryBlockRule, pk=pk)
    rule.is_active = False
    rule.save(update_fields=["is_active"])
    messages.success(request, "Block removed.")
    return redirect("ministries:inquiry_blocklist")


@login_required
def inquiry_respond(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    inquiry = get_object_or_404(
        MinistryInquiry.objects.prefetch_related("responses__sent_by"), pk=pk, ministry=ministry,
    )
    initial = {
        "subject": f"Re: Your message to {ministry.name}",
        "message": f"Hello {inquiry.name.split()[0]},\n\n\n\nWith gratitude,\n{ministry.name}\nBethel Eritrean Church",
    }
    draft_prepared = request.method == "POST" and request.POST.get("action") == "prepare_draft"
    if draft_prepared:
        initial = prepare_inquiry_response(request, inquiry)
        form = MinistryInquiryResponseForm(initial=initial)
    else:
        form = MinistryInquiryResponseForm(request.POST or None, initial=initial)
    email_delivery_configured = not settings.EMAIL_BACKEND.endswith("console.EmailBackend")
    if draft_prepared:
        messages.info(request, "A suggested draft was prepared from approved ministry and event information. Review and edit it before sending.")
    elif request.method == "POST" and form.is_valid():
        if not email_delivery_configured:
            form.add_error(None, "Portal email delivery is not configured yet. Use ‘Open in email app’ below, or ask an administrator to configure the email service.")
            return render(request, "ministries/inquiry_respond.html", {
                "ministry": ministry, "inquiry": inquiry, "form": form,
                "mailto_subject": form.cleaned_data["subject"], "mailto_body": form.cleaned_data["message"],
                "email_delivery_configured": False,
            })
        sender = request.user.get_full_name() or request.user.username
        email = EmailMessage(
            subject=form.cleaned_data["subject"],
            body=form.cleaned_data["message"],
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[inquiry.email],
            reply_to=[request.user.email] if request.user.email else None,
            headers={"X-Bethel-Ministry": ministry.slug, "X-Bethel-Responder": sender},
        )
        try:
            delivered = email.send(fail_silently=False)
        except Exception:
            delivered = 0
        if delivered:
            MinistryInquiryResponse.objects.create(
                inquiry=inquiry,
                subject=form.cleaned_data["subject"],
                message=form.cleaned_data["message"],
                sent_to=inquiry.email,
                sent_by=request.user,
            )
            inquiry.status = MinistryInquiry.Status.CONTACTED
            inquiry.save(update_fields=["status", "updated_at"])
            messages.success(request, f"Response emailed to {inquiry.name} and saved in the inquiry history.")
            return redirect("ministries:inquiry_respond", slug=ministry.slug, pk=inquiry.pk)
        form.add_error(None, "The email could not be delivered. Your response was not marked as sent. Use ‘Open in email app’ below or ask an administrator to check the email settings.")
    mailto_subject = initial["subject"] if not form.is_bound else form.data.get("subject", initial["subject"])
    mailto_body = initial["message"] if not form.is_bound else form.data.get("message", initial["message"])
    return render(request, "ministries/inquiry_respond.html", {
        "ministry": ministry,
        "inquiry": inquiry,
        "form": form,
        "mailto_subject": mailto_subject,
        "mailto_body": mailto_body,
        "email_delivery_configured": email_delivery_configured,
        "draft_prepared": draft_prepared,
    })


@login_required
def activity_edit(request, slug, pk=None):
    ministry = _get_ministry(request, slug, edit=True)
    activity = get_object_or_404(Activity, pk=pk, ministry=ministry) if pk else None
    initial = {} if activity else {"date": date.today()}
    form = ActivityForm(
        request.POST or None, request.FILES or None,
        instance=activity, ministry=ministry, initial=initial,
    )
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ministry = ministry
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.save()
        form.save_m2m()
        upload = form.cleaned_data.get("image")
        if upload:
            GalleryPhoto.objects.create(
                ministry=ministry, activity=obj,
                caption=form.cleaned_data["image_caption"].strip(),
                occasion=GalleryPhoto.Occasion.MINISTRY, year=obj.date.year,
                image_blob=form.optimized_image[0], content_type=form.optimized_image[2],
                filename=form.optimized_image[1], is_public=obj.is_public,
                created_by=request.user,
            )
        if obj.attendees.exists() and obj.attendance < obj.attendees.count():
            obj.attendance = obj.attendees.count()
            obj.save(update_fields=["attendance"])
        messages.success(request, "Activity and photo saved." if upload else "Activity saved.")
        return redirect(ministry)
    return render(request, "ministries/form.html", {
        "form": form, "ministry": ministry,
        "title": "Edit activity" if activity else "Record an activity",
        "delete_url": "ministries:activity_delete" if activity else None, "obj": activity,
    })


@login_required
def activity_delete(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    activity = get_object_or_404(Activity, pk=pk, ministry=ministry)
    if request.method == "POST":
        activity.delete()
        messages.success(request, "Activity deleted.")
    return redirect(ministry)


@login_required
def participant_edit(request, slug, pk=None):
    ministry = _get_ministry(request, slug, edit=True)
    person = get_object_or_404(Participant, pk=pk, ministry=ministry) if pk else None
    form = ParticipantForm(request.POST or None, instance=person)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ministry = ministry
        obj.save()
        messages.success(request, f"Saved {obj}.")
        return redirect(f"{ministry.get_absolute_url()}#people")
    return render(request, "ministries/form.html", {
        "form": form, "ministry": ministry,
        "title": f"Edit {person}" if person else "Add a person",
    })


def _get_children_ministry(request, slug, *, edit=True):
    ministry = _get_ministry(request, slug, edit=edit)
    if ministry.slug != "youth-kids-ministry" and not request.user.is_church_admin:
        raise PermissionDenied
    return ministry


@login_required
def child_list(request, slug):
    ministry = _get_children_ministry(request, slug, edit=True)
    children = ministry.child_profiles.all()
    include_inactive = request.GET.get("inactive") == "1"
    if not include_inactive:
        children = children.filter(is_active=True)

    grade_groups = {
        "prek": {
            "label": "Pre-K / nursery",
            "grades": [ChildProfile.Grade.INFANT, ChildProfile.Grade.PREK],
        },
        "k2": {
            "label": "K–2nd grade",
            "grades": [ChildProfile.Grade.K, ChildProfile.Grade.G1, ChildProfile.Grade.G2],
        },
        "g35": {
            "label": "3rd–5th grade",
            "grades": [ChildProfile.Grade.G3, ChildProfile.Grade.G4, ChildProfile.Grade.G5],
        },
        "middle": {
            "label": "Middle school",
            "grades": [ChildProfile.Grade.G6, ChildProfile.Grade.G7, ChildProfile.Grade.G8],
        },
        "high": {
            "label": "High school & above",
            "grades": [
                ChildProfile.Grade.G9, ChildProfile.Grade.G10, ChildProfile.Grade.G11,
                ChildProfile.Grade.G12, ChildProfile.Grade.YOUTH, ChildProfile.Grade.GRADUATED,
            ],
        },
        "unassigned": {"label": "Grade not assigned", "grades": [""]},
    }
    group_counts = {
        key: children.filter(grade__in=definition["grades"]).count()
        for key, definition in grade_groups.items()
    }
    group_filter = request.GET.get("group", "").strip()
    if group_filter in grade_groups:
        children = children.filter(grade__in=grade_groups[group_filter]["grades"])
    else:
        group_filter = ""

    q = request.GET.get("q", "").strip()
    if q:
        children = children.filter(
            Q(first_name__icontains=q) | Q(middle_name__icontains=q) | Q(last_name__icontains=q)
            | Q(mother_name__icontains=q) | Q(father_or_guardian_name__icontains=q)
        )

    visible_children = list(children)
    names = {}
    for child in visible_children:
        normalized_name = " ".join(child.full_name.casefold().split())
        names.setdefault(normalized_name, []).append(child)
    duplicate_groups = [matches for matches in names.values() if len(matches) > 1]
    duplicate_ids = {child.pk for matches in duplicate_groups for child in matches}
    for child in visible_children:
        child.possible_duplicate = child.pk in duplicate_ids

    return render(request, "ministries/children/list.html", {
        "ministry": ministry, "children": visible_children, "q": q,
        "include_inactive": include_inactive,
        "grade_groups": grade_groups,
        "group_counts": group_counts,
        "group_filter": group_filter,
        "roster_total": sum(group_counts.values()),
        "duplicate_groups": duplicate_groups,
        "duplicate_count": len(duplicate_ids),
        "unassigned_count": group_counts["unassigned"],
        "birthdays_this_month": ministry.child_profiles.filter(is_active=True, birth_month=timezone.localdate().month),
    })


@login_required
def child_edit(request, slug, pk=None):
    ministry = _get_children_ministry(request, slug, edit=True)
    child = get_object_or_404(ChildProfile, pk=pk, ministry=ministry) if pk else None
    form = ChildProfileForm(request.POST or None, request.FILES or None, instance=child)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ministry = ministry
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.save()
        messages.success(request, f"Private profile saved for {obj.full_name}.")
        return redirect("ministries:child_list", slug=ministry.slug)
    if request.method == "POST":
        messages.error(request, "The profile was not saved. Please review the highlighted fields below.")
    return render(request, "ministries/children/form.html", {"ministry": ministry, "child": child, "form": form})


@login_required
def child_roster_import(request, slug):
    ministry = _get_children_ministry(request, slug, edit=True)
    form = YouthRosterImportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            rows = parse_roster(form.cleaned_data["roster"])
        except ValueError as exc:
            form.add_error("roster", str(exc))
        else:
            created = updated = 0
            default_grade = form.cleaned_data["default_grade"]
            replace_existing_grade = form.cleaned_data["update_existing_grade"]
            with transaction.atomic():
                for row in rows:
                    existing = ministry.child_profiles.filter(
                        first_name__iexact=row["first_name"], middle_name__iexact=row["middle_name"],
                        last_name__iexact=row["last_name"], birth_month=row["birth_month"],
                        birth_day=row["birth_day"],
                    ).first()
                    if existing:
                        changed_fields = []
                        if row["birth_date"] and not existing.birth_date:
                            existing.birth_date = row["birth_date"]
                            changed_fields.extend(("birth_date", "birth_month", "birth_day"))
                        if replace_existing_grade and existing.grade != default_grade:
                            existing.grade = default_grade
                            changed_fields.append("grade")
                        if changed_fields:
                            existing.save(update_fields=tuple(dict.fromkeys((*changed_fields, "updated_at"))))
                        updated += 1
                    else:
                        ChildProfile.objects.create(
                            ministry=ministry, created_by=request.user, grade=default_grade, **row,
                        )
                        created += 1
            messages.success(request, f"Roster import complete: {created} added and {updated} already present or updated.")
            return redirect("ministries:child_list", slug=ministry.slug)
    return render(request, "ministries/children/import.html", {"ministry": ministry, "form": form})


@login_required
def child_image(request, pk):
    child = get_object_or_404(ChildProfile.objects.select_related("ministry"), pk=pk)
    if not request.user.can_edit_ministry(child.ministry):
        raise PermissionDenied
    if not child.photo_blob or child.photo_content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise Http404
    response = HttpResponse(bytes(child.photo_blob), content_type=child.photo_content_type)
    response["Cache-Control"] = "private, no-store"
    response["Content-Disposition"] = f'inline; filename="{child.photo_filename.replace(chr(34), "")}"'
    return response


@login_required
def promotion_list(request, slug):
    ministry = _get_children_ministry(request, slug)
    recognitions = PromotionRecognition.objects.filter(child__ministry=ministry).select_related("child")
    return render(request, "ministries/children/promotions.html", {"ministry": ministry, "recognitions": recognitions})


@login_required
def promotion_edit(request, slug, pk=None):
    ministry = _get_children_ministry(request, slug)
    recognition = get_object_or_404(PromotionRecognition, pk=pk, child__ministry=ministry) if pk else None
    form = PromotionRecognitionForm(request.POST or None, instance=recognition, ministry=ministry)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.save()
        messages.success(request, f"Transfer recognition saved for {obj.child.full_name}.")
        return redirect("ministries:promotion_list", slug=ministry.slug)
    return render(request, "ministries/children/promotion_form.html", {"ministry": ministry, "recognition": recognition, "form": form})


@login_required
def child_export(request, slug):
    ministry = _get_children_ministry(request, slug)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="kids-youth-private-roster.csv"'
    writer = csv.writer(response)
    writer.writerow(["Full name", "Birthday", "Gender", "Grade", "Group", "Mother", "Father/guardian", "Primary phone", "Email", "Allergies", "Address"])
    for child in ministry.child_profiles.filter(is_active=True):
        writer.writerow([child.full_name, child.birthday_label, child.get_gender_display(), child.get_grade_display(), child.ministry_group, child.mother_name, child.father_or_guardian_name, child.primary_phone, child.parent_email, child.allergy_notes, ", ".join(filter(None, (child.address_line, child.city, child.state, child.postal_code)))])
    return response


@login_required
def member_spotlight_edit(request, slug, pk=None):
    ministry = _get_ministry(request, slug, edit=True)
    spotlight = get_object_or_404(MinistryMemberSpotlight, pk=pk, ministry=ministry) if pk else None
    form = MinistryMemberSpotlightForm(
        request.POST or None, request.FILES or None, instance=spotlight,
        initial={"consent_confirmed": bool(spotlight and spotlight.is_public)},
    )
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ministry = ministry
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.save()
        messages.success(request, f"Saved public member profile for {obj.display_name}.")
        return redirect(f"{ministry.get_absolute_url()}#member-spotlights")
    return render(request, "ministries/member_profile_form.html", {
        "form": form, "ministry": ministry, "spotlight": spotlight,
        "title": f"Edit {spotlight.display_name}" if spotlight else "Add public member profile",
        "cancel_url": f"{ministry.get_absolute_url()}#member-spotlights",
    })


@login_required
def member_spotlight_delete(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    spotlight = get_object_or_404(MinistryMemberSpotlight, pk=pk, ministry=ministry)
    if request.method == "POST":
        name = spotlight.display_name
        spotlight.delete()
        messages.success(request, f"Removed public member profile for {name}.")
    return redirect(f"{ministry.get_absolute_url()}#member-spotlights")


def _birthday_for_member(request, pk, manage=False):
    celebration = get_object_or_404(BirthdayCelebration.objects.select_related("ministry", "created_by"), pk=pk)
    can_manage = request.user.can_edit_ministry(celebration.ministry)
    if manage and not can_manage:
        raise PermissionDenied
    if not celebration.is_active and not can_manage:
        raise Http404
    return celebration, can_manage


@login_required
def birthday_list(request):
    editable = request.user.editable_ministries()
    celebrations = BirthdayCelebration.objects.select_related("ministry").annotate(
        wish_count=Count("wishes", distinct=True), reaction_count=Count("reactions", distinct=True),
    ).filter(Q(is_active=True) | Q(ministry__in=editable)).distinct()
    items = list(celebrations)
    for item in items:
        item.can_manage = request.user.can_edit_ministry(item.ministry)
    return render(request, "ministries/birthday_list.html", {
        "celebrations": items, "editable_ministries": editable,
    })


@login_required
def birthday_detail(request, pk):
    celebration, can_manage = _birthday_for_member(request, pk)
    reactions = {kind: celebration.reactions.filter(kind=kind).count() for kind, _ in BirthdayReaction.Kind.choices}
    mine = celebration.reactions.filter(user=request.user).values_list("kind", flat=True).first()
    emojis = {"love": "♥", "celebrate": "🎉", "blessing": "🙏"}
    share_target = celebration.get_public_url() if celebration.visibility == BirthdayCelebration.Visibility.PUBLIC else celebration.get_absolute_url()
    return render(request, "ministries/birthday_detail.html", {
        "celebration": celebration,
        "wish_form": BirthdayWishForm(),
        "wishes": celebration.wishes.select_related("author"),
        "reaction_buttons": [
            {"kind": kind, "label": label, "emoji": emojis[kind], "count": reactions[kind]}
            for kind, label in BirthdayReaction.Kind.choices
        ],
        "my_reaction": mine,
        "can_manage": can_manage,
        "share_url": request.build_absolute_uri(share_target),
        "share_text": f"Join our Bethel church family in wishing {celebration.member_name} a happy birthday!",
    })


@login_required
def birthday_image(request, pk):
    celebration, _ = _birthday_for_member(request, pk)
    if not celebration.image_blob or celebration.image_content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise Http404
    response = HttpResponse(bytes(celebration.image_blob), content_type=celebration.image_content_type)
    response["Content-Disposition"] = f'inline; filename="{celebration.image_filename.replace(chr(34), "")}"'
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
def birthday_edit(request, slug, pk=None):
    ministry = _get_ministry(request, slug, edit=True)
    celebration = get_object_or_404(BirthdayCelebration, pk=pk, ministry=ministry) if pk else None
    form = BirthdayCelebrationForm(request.POST or None, request.FILES or None, instance=celebration, ministry=ministry)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ministry = ministry
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.save()
        messages.success(request, f"Birthday celebration for {obj.member_name} was saved.")
        return redirect(obj)
    return render(request, "ministries/birthday_form.html", {
        "form": form, "ministry": ministry, "celebration": celebration,
    })


@login_required
@require_POST
def birthday_delete(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    celebration = get_object_or_404(BirthdayCelebration, pk=pk, ministry=ministry)
    celebration.delete()
    messages.success(request, "Birthday celebration removed.")
    return redirect("ministries:birthday_list")


@login_required
@require_POST
def birthday_wish(request, pk):
    celebration, _ = _birthday_for_member(request, pk)
    form = BirthdayWishForm(request.POST)
    if form.is_valid():
        wish = form.save(commit=False)
        wish.celebration = celebration
        wish.author = request.user
        wish.save()
        messages.success(request, "Your birthday wish was added.")
    else:
        messages.error(request, "Please write a birthday wish before posting.")
    return redirect(f"{celebration.get_absolute_url()}#birthday-wishes")


@login_required
@require_POST
def birthday_react(request, pk):
    celebration, _ = _birthday_for_member(request, pk)
    kind = request.POST.get("kind")
    allowed = {value for value, _ in BirthdayReaction.Kind.choices}
    if kind not in allowed:
        raise Http404
    existing = BirthdayReaction.objects.filter(celebration=celebration, user=request.user).first()
    if existing and existing.kind == kind:
        existing.delete()
    else:
        BirthdayReaction.objects.update_or_create(
            celebration=celebration, user=request.user, defaults={"kind": kind},
        )
    return redirect(celebration)


@login_required
@require_POST
def birthday_wish_delete(request, pk, wish_pk):
    celebration, can_manage = _birthday_for_member(request, pk)
    wish = get_object_or_404(BirthdayWish, pk=wish_pk, celebration=celebration)
    if wish.author_id != request.user.pk and not can_manage:
        raise PermissionDenied
    wish.delete()
    messages.success(request, "Birthday wish removed.")
    return redirect(f"{celebration.get_absolute_url()}#birthday-wishes")


def _achievement_for_member(request, pk, manage=False):
    achievement = get_object_or_404(StudentAchievement.objects.select_related("ministry", "created_by"), pk=pk)
    can_manage = request.user.can_edit_ministry(achievement.ministry)
    if manage and not can_manage:
        raise PermissionDenied
    if not achievement.is_active and not can_manage:
        raise Http404
    return achievement, can_manage


@login_required
def achievement_list(request):
    editable = request.user.editable_ministries()
    achievements = StudentAchievement.objects.select_related("ministry").filter(
        Q(is_active=True) | Q(ministry__in=editable)
    ).distinct()
    items = list(achievements)
    for item in items:
        item.can_manage = request.user.can_edit_ministry(item.ministry)
    return render(request, "ministries/achievement_list.html", {
        "achievements": items, "editable_ministries": editable,
    })


@login_required
def achievement_image(request, pk):
    achievement, _ = _achievement_for_member(request, pk)
    if not achievement.image_blob or achievement.image_content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise Http404
    response = HttpResponse(bytes(achievement.image_blob), content_type=achievement.image_content_type)
    response["Content-Disposition"] = f'inline; filename="{achievement.image_filename.replace(chr(34), "")}"'
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
def achievement_edit(request, slug, pk=None):
    ministry = _get_ministry(request, slug, edit=True)
    achievement = get_object_or_404(StudentAchievement, pk=pk, ministry=ministry) if pk else None
    form = StudentAchievementForm(request.POST or None, request.FILES or None, instance=achievement, ministry=ministry)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.ministry = ministry
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.save()
        messages.success(request, f"School recognition for {obj.student_name} was saved.")
        return redirect("ministries:achievement_list")
    return render(request, "ministries/achievement_form.html", {
        "form": form, "ministry": ministry, "achievement": achievement,
    })


@login_required
@require_POST
def achievement_delete(request, slug, pk):
    ministry = _get_ministry(request, slug, edit=True)
    achievement = get_object_or_404(StudentAchievement, pk=pk, ministry=ministry)
    achievement.delete()
    messages.success(request, "Student recognition removed.")
    return redirect("ministries:achievement_list")


@login_required
def activity_export(request, slug):
    ministry = _get_ministry(request, slug)
    return _activities_csv(ministry.activities.select_related("ministry", "created_by"), f"{ministry.slug}-activities")
