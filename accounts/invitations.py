from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode


def email_delivery_configured():
    return not settings.EMAIL_BACKEND.endswith("console.EmailBackend")


def send_account_setup_email(request, user):
    """Send a private password-setup link. Setting a password invalidates the link."""
    if not user.email:
        raise ValueError("This account does not have an email address.")
    if not email_delivery_configured():
        raise RuntimeError("Portal email delivery is not configured.")

    setup_path = reverse("accounts:password_reset_confirm", kwargs={
        "uidb64": urlsafe_base64_encode(force_bytes(user.pk)),
        "token": default_token_generator.make_token(user),
    })
    setup_url = request.build_absolute_uri(setup_path)
    body = render_to_string("accounts/account_invitation_email.txt", {
        "user": user,
        "setup_url": setup_url,
        "login_url": request.build_absolute_uri(reverse("accounts:login")),
    })
    return send_mail(
        "Your Bethel Church Portal account is ready",
        body,
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )
