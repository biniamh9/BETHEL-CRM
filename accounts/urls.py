from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(template_name="accounts/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("profile/", views.profile, name="profile"),
    path(
        "password/",
        auth_views.PasswordChangeView.as_view(
            template_name="accounts/simple_form.html",
            success_url=reverse_lazy("accounts:profile"),
            extra_context={"title": "Change password"},
        ),
        name="password_change",
    ),
    path(
        "password/reset/",
        auth_views.PasswordResetView.as_view(
            template_name="accounts/simple_form.html",
            email_template_name="accounts/password_reset_email.txt",
            success_url=reverse_lazy("accounts:password_reset_done"),
            extra_context={"title": "Reset your password"},
        ),
        name="password_reset",
    ),
    path(
        "password/reset/sent/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="accounts/message.html",
            extra_context={"title": "Check your email", "body": "If that address has an account, a reset link is on its way."},
        ),
        name="password_reset_done",
    ),
    path(
        "password/reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="accounts/simple_form.html",
            success_url=reverse_lazy("accounts:login"),
            extra_context={"title": "Choose a new password"},
        ),
        name="password_reset_confirm",
    ),
    path("team/", views.team_list, name="team"),
    path("team/new/", views.team_edit, name="team_new"),
    path("team/<int:pk>/", views.team_edit, name="team_edit"),
    path("team/<int:pk>/send-setup-link/", views.team_invite, name="team_invite"),
    path("leadership/<int:pk>/photo/", views.leadership_photo, name="leadership_photo"),
    path("access-requests/", views.access_requests, name="access_requests"),
    path("access-requests/<int:pk>/review/", views.access_request_review, name="access_request_review"),
    path("members/", views.member_list, name="member_list"),
    path("members/new/", views.member_edit, name="member_new"),
    path("members/<int:pk>/edit/", views.member_edit, name="member_edit"),
    path("members/<int:pk>/remove/", views.member_delete, name="member_delete"),
    path("members/<int:pk>/card/", views.member_card, name="member_card"),
    path("members/<int:pk>/photo/", views.member_photo, name="member_photo"),
    path("members/<int:pk>/wallet/", views.member_wallet_pass, name="member_wallet_pass"),
    path("membership-card/", views.my_member_card, name="my_member_card"),
]
