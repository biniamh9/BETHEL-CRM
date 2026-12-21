from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from fundraising.models import Donation

from .decorators import admin_required
from .forms import ChurchMemberForm, ProfileForm, RegistrationForm, TeamMemberForm
from .invitations import send_account_setup_email
from .models import ChurchMember, MinistryAccessRequest, User
from .wallet import WalletConfigurationError, build_member_pass, wallet_is_configured
from core.image_processing import ImageProcessingError, optimize_image_upload


def register(request):
    if request.user.is_authenticated:
        return redirect("core:portal")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.phone = form.cleaned_data.get("phone", "")
        user.save()
        access_request = form.save_access_request(user)
        login(request, user)
        if access_request:
            messages.success(
                request,
                "Your account has been created. Ministry management access requires administrator approval.",
            )
        else:
            messages.success(request, "Welcome! Your member account is ready.")
        return redirect("core:portal")
    return render(request, "accounts/register.html", {"form": form})


@login_required
def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("accounts:profile")
    my_gifts = (
        Donation.objects.filter(donor__user=request.user, status=Donation.Status.SUCCEEDED)
        .select_related("campaign")
        .order_by("-received_on")
    )
    return render(request, "accounts/profile.html", {"form": form, "my_gifts": my_gifts})


@admin_required
def team_list(request):
    users = User.objects.prefetch_related("led_ministries").order_by("role", "first_name")
    return render(request, "accounts/team_list.html", {"users": users})


@admin_required
def team_edit(request, pk=None):
    member = get_object_or_404(User, pk=pk) if pk else None
    form = TeamMemberForm(request.POST or None, request.FILES or None, instance=member)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        if form.cleaned_data.get("send_invitation"):
            try:
                send_account_setup_email(request, saved)
            except (ValueError, RuntimeError) as exc:
                messages.warning(request, f"Saved login for {saved}, but the setup email was not sent: {exc}")
            except Exception:
                messages.warning(
                    request,
                    f"Saved login for {saved}, but email delivery failed. Check the church email settings and resend the setup link.",
                )
            else:
                messages.success(request, f"Saved login for {saved} and emailed a secure password setup link to {saved.email}.")
        else:
            messages.success(request, f"Saved login for {saved}.")
        return redirect("accounts:team")
    return render(request, "accounts/team_form.html", {"form": form, "member": member})


@admin_required
def team_invite(request, pk):
    member = get_object_or_404(User, pk=pk)
    if request.method != "POST":
        return redirect("accounts:team")
    try:
        send_account_setup_email(request, member)
    except (ValueError, RuntimeError) as exc:
        messages.error(request, f"Setup email not sent: {exc}")
    except Exception:
        messages.error(request, "Email delivery failed. Check the church email settings and try again.")
    else:
        messages.success(request, f"A new secure password setup link was emailed to {member.email}.")
    return redirect("accounts:team")


def leadership_photo(request, pk):
    elder = get_object_or_404(User, pk=pk, is_active=True, role=User.Role.ELDER)
    if not elder.leadership_photo_blob or elder.leadership_photo_content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise Http404
    response = HttpResponse(bytes(elder.leadership_photo_blob), content_type=elder.leadership_photo_content_type)
    response["Content-Disposition"] = f'inline; filename="{elder.leadership_photo_filename.replace(chr(34), "")}"'
    # The account URL is stable when an administrator replaces the portrait,
    # so require revalidation to avoid displaying a stale elder photo.
    response["Cache-Control"] = "public, max-age=0, must-revalidate"
    return response


@admin_required
def access_requests(request):
    requests = MinistryAccessRequest.objects.select_related("user", "reviewed_by").prefetch_related("ministries")
    return render(request, "accounts/access_requests.html", {"access_requests": requests})


@admin_required
def access_request_review(request, pk):
    access_request = get_object_or_404(
        MinistryAccessRequest.objects.select_related("user").prefetch_related("ministries"), pk=pk
    )
    if request.method == "POST" and access_request.status == MinistryAccessRequest.Status.PENDING:
        decision = request.POST.get("decision")
        if decision == "approve":
            access_request.approve(request.user)
            messages.success(request, "Ministry access approved.")
        elif decision == "reject":
            access_request.reject(request.user)
            messages.success(request, "Ministry access request rejected.")
    return redirect("accounts:access_requests")


@admin_required
def member_list(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    members = ChurchMember.objects.select_related("user")
    if query:
        members = members.filter(
            Q(first_name__icontains=query) | Q(last_name__icontains=query)
            | Q(preferred_name__icontains=query) | Q(member_number__icontains=query)
            | Q(email__icontains=query) | Q(phone__icontains=query)
        )
    if status in {value for value, _ in ChurchMember.Status.choices}:
        members = members.filter(status=status)
    else:
        status = ""
    return render(request, "accounts/member_list.html", {
        "members": members, "query": query, "current_status": status, "statuses": ChurchMember.Status.choices,
    })


@admin_required
def member_edit(request, pk=None):
    member = get_object_or_404(ChurchMember, pk=pk) if pk else ChurchMember()
    form = ChurchMemberForm(request.POST or None, request.FILES or None, instance=member)
    if request.method == "POST" and form.is_valid():
        saved = form.save(commit=False)
        upload = form.cleaned_data.get("photo")
        if form.cleaned_data.get("remove_photo"):
            saved.photo_blob, saved.photo_content_type, saved.photo_filename = b"", "", ""
        elif upload:
            try:
                data, filename, content_type = optimize_image_upload(upload)
            except ImageProcessingError as exc:
                form.add_error("photo", str(exc))
            else:
                saved.photo_blob, saved.photo_filename, saved.photo_content_type = data, filename, content_type
        if not form.errors:
            saved.save()
            messages.success(request, f"Saved member record for {saved.display_name}.")
            return redirect("accounts:member_card", pk=saved.pk)
    return render(request, "accounts/member_form.html", {"form": form, "member": member if member.pk else None})


@admin_required
def member_delete(request, pk):
    member = get_object_or_404(ChurchMember.objects.select_related("user"), pk=pk)
    if request.method == "POST":
        display_name = member.display_name
        linked_login = member.user_id is not None
        member.delete()
        message = f"Removed the membership record for {display_name}."
        if linked_login:
            message += " Their portal login was preserved."
        messages.success(request, message)
        return redirect("accounts:member_list")
    return render(request, "accounts/member_confirm_delete.html", {"member": member})


def _authorized_member(request, pk):
    member = get_object_or_404(ChurchMember.objects.select_related("user"), pk=pk)
    if not request.user.can_manage_users and member.user_id != request.user.pk:
        raise PermissionDenied
    return member


@login_required
def my_member_card(request):
    try:
        member = request.user.membership
    except ChurchMember.DoesNotExist:
        return render(request, "accounts/member_card_missing.html")
    return redirect("accounts:member_card", pk=member.pk)


@login_required
def member_card(request, pk):
    member = _authorized_member(request, pk)
    return render(request, "accounts/member_card.html", {
        "member": member, "wallet_configured": wallet_is_configured(),
    })


@login_required
def member_photo(request, pk):
    member = _authorized_member(request, pk)
    if not member.photo_blob:
        raise Http404
    return HttpResponse(bytes(member.photo_blob), content_type=member.photo_content_type or "image/jpeg")


@login_required
def member_wallet_pass(request, pk):
    member = _authorized_member(request, pk)
    if member.status != ChurchMember.Status.ACTIVE:
        messages.error(request, "Only active membership cards can be added to Apple Wallet.")
        return redirect("accounts:member_card", pk=member.pk)
    try:
        pass_bytes = build_member_pass(request, member)
    except (WalletConfigurationError, ValueError, TypeError):
        messages.error(request, "Apple Wallet is not configured yet. Ask an administrator to finish the signing setup.")
        return redirect("accounts:member_card", pk=member.pk)
    response = HttpResponse(pass_bytes, content_type="application/vnd.apple.pkpass")
    response["Content-Disposition"] = f'attachment; filename="bethel-{member.member_number}.pkpass"'
    return response
