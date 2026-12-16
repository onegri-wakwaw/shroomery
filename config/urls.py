from django.contrib import admin
from django.urls import include, path, reverse_lazy
from django.contrib.auth import views as auth_views
from tenancy.auth_views import (
    AuditedPasswordResetConfirmView,
    ExpiringObtainAuthToken,
    ThrottledPasswordResetView,
    TokenRevokeView,
)
from tenancy.forms import TenantLoginForm, TenantPasswordChangeForm, TenantSetPasswordForm

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(template_name="tenancy/auth/login.html", authentication_form=TenantLoginForm), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password-reset/", ThrottledPasswordResetView.as_view(), name="password-reset"),
    path("accounts/password-reset/done/", auth_views.PasswordResetDoneView.as_view(template_name="tenancy/auth/password_reset_done.html"), name="password-reset-done"),
    path("accounts/password-reset/<uidb64>/<token>/", AuditedPasswordResetConfirmView.as_view(template_name="tenancy/auth/password_reset_confirm.html", form_class=TenantSetPasswordForm, success_url=reverse_lazy("password-reset-complete")), name="password-reset-confirm"),
    path("accounts/password-reset/complete/", auth_views.PasswordResetCompleteView.as_view(template_name="tenancy/auth/password_reset_complete.html"), name="password-reset-complete"),
    path("accounts/password-change/", auth_views.PasswordChangeView.as_view(template_name="tenancy/auth/password_change_form.html", form_class=TenantPasswordChangeForm, success_url=reverse_lazy("password-change-done")), name="password-change"),
    path("accounts/password-change/done/", auth_views.PasswordChangeDoneView.as_view(template_name="tenancy/auth/password_change_done.html"), name="password-change-done"),
    path("api/auth/token/", ExpiringObtainAuthToken.as_view(), name="api-token"),
    path("api/auth/token/revoke/", TokenRevokeView.as_view(), name="api-token-revoke"),
    path("api/", include("tenancy.api_urls")),
    path("finance/", include("finance.urls")),
    path("", include("tenancy.urls")),
]

# Catatan: MEDIA_ROOT tidak dilayani Django. Berkas bukti transfer portal
# hanya dibaca lewat view terlindungi (`/portal/bukti/<id>/` dan
# `/portal-pelanggan/bukti/<id>/`) supaya URL mentah tidak bisa dipakai
# pelanggan lain. Produksi perlu reverse proxy atau object storage.
