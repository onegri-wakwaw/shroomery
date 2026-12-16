"""View registrasi dan administrasi platform."""

from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.db.models.deletion import ProtectedError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..auth_events import record_auth_event
from ..audit_trail import suspend_audit
from ..domain.tenants.purge import TenantPurgeBlocked, purge_tenant_graph, tenant_cascade_counts, tenant_export_payload
from ..forms import FeatureForm, PlanForm, RegistrationForm, TenantForm, TenantPurgeForm, TenantReviewForm
from ..models import Feature, Membership, Plan, Subscription, Tenant, TenantAuditLog, TenantFeatureAddon, TenantPurgeLog
from ..security import hit_rate_limit, rate_limit_entries
from ..services import invalidate_tenant_nav_cache, models_q_addon_expiry
from .common import initialize_material_phases, initialize_material_uses, initialize_tenant_units, paginate


def _active_addons(queryset):
    now = timezone.now()
    return queryset.filter(is_enabled=True, starts_at__lte=now).filter(models_q_addon_expiry(now))

def _tenant_admin_context(request, *, edit_forms=None, review_forms=None, purge_forms=None, open_modal="", edit_tenant_id=None, review_tenant_id=None, purge_tenant_id=None):
    edit_forms = edit_forms or {}
    review_forms = review_forms or {}
    purge_forms = purge_forms or {}
    queryset = Tenant.objects.annotate(member_count=Count("memberships", distinct=True)).prefetch_related("subscriptions__plan", "feature_addons", "memberships__user")
    status = request.GET.get("status", "")
    search = request.GET.get("q", "").strip()
    if status:
        queryset = queryset.filter(status=status)
    if search:
        queryset = queryset.filter(name__icontains=search) | queryset.filter(slug__icontains=search)
    queryset = queryset.order_by("name")
    page_obj = paginate(queryset, request)
    tenants = list(page_obj.object_list)
    for tenant in tenants:
        subscription = tenant.current_subscription
        tenant.active_subscription = subscription
        tenant.current_plan = subscription.plan if subscription else None
        tenant.owner_membership = next((membership for membership in tenant.memberships.all() if membership.role == Membership.Role.OWNER), None)
        tenant.edit_form = edit_forms.get(tenant.pk) or TenantForm(
            instance=tenant, auto_id=f"id_tenant_{tenant.pk}_%s",
        )
        initial_status = tenant.status if tenant.status != Tenant.Status.PENDING else Tenant.Status.ACTIVE
        tenant.review_form = review_forms.get(tenant.pk) or TenantReviewForm(
            auto_id=f"id_review_{tenant.pk}_%s",
            initial={
                "status": initial_status,
                "plan": tenant.current_plan.pk if tenant.current_plan else None,
                "review_note": tenant.review_note,
            },
        )
        tenant.purge_form = None
        if tenant.status == Tenant.Status.ARCHIVED:
            tenant.purge_form = purge_forms.get(tenant.pk) or TenantPurgeForm(
                tenant=tenant, auto_id=f"id_purge_{tenant.pk}_%s",
            )
    return {
        "page_title": "Admin Tenant", "breadcrumbs": ["Platform", "Admin Tenant"],
        "tenants": tenants, "page_obj": page_obj,
        "metrics": {
            "total": Tenant.objects.count(),
            "active": Tenant.objects.filter(status=Tenant.Status.ACTIVE).count(),
            "pending": Tenant.objects.filter(status=Tenant.Status.PENDING).count(),
            "addons": _active_addons(TenantFeatureAddon.objects.all()).count(),
        },
        "status_choices": Tenant.Status.choices, "selected_status": status, "search_query": search,
        "plans": Plan.objects.filter(is_active=True), "subscription_status_choices": Subscription.Status.choices,
        "open_modal": open_modal, "edit_tenant_id": edit_tenant_id, "review_tenant_id": review_tenant_id,
        "purge_tenant_id": purge_tenant_id,
    }

@login_required
@user_passes_test(lambda user: user.is_staff)
def tenant_admin(request):
    return render(request, "tenancy/platform/tenants.html", _tenant_admin_context(request))

def _send_registration_verification(request, tenant, owner):
    token = signing.TimestampSigner(salt="tenancy.email-verification").sign_object({
        "user_id": owner.pk, "tenant_id": tenant.pk, "email": owner.email,
    })
    verify_url = request.build_absolute_uri(f"/register/verify/?{urlencode({'token': token})}")
    send_mail(
        subject="Verifikasi email akun Miselium",
        message=f"Halo {owner.username}, buka tautan ini untuk memverifikasi email Anda. Tautan berlaku selama {settings.REGISTRATION_EMAIL_VERIFICATION_MAX_AGE // 3600} jam:\n\n{verify_url}\n\nJika Anda tidak mendaftar, abaikan pesan ini.",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[owner.email],
        fail_silently=False,
    )


def register_tenant(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        entries = rate_limit_entries(
            request,
            scope="registration",
            identifier="register",
            limit=settings.REGISTRATION_RATE_MAX_ATTEMPTS,
            window=settings.REGISTRATION_RATE_WINDOW_SECONDS,
        )
        if not hit_rate_limit(entries):
            record_auth_event(
                "registration-locked", request=request,
                detail="Batas percobaan registrasi tercapai.",
            )
            return render(request, "tenancy/auth/register.html", {
                "form": RegistrationForm(request.POST),
                "page_title": "Daftar Tenant",
                "registration_throttled": True,
            }, status=429)
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        username = form.cleaned_data["username"].strip()
        email = form.cleaned_data["email"]
        slug = form.cleaned_data["tenant_slug"]
        try:
            with transaction.atomic():
                owner = form.save(commit=False)
                owner.email = email
                owner.save()
                tenant = Tenant.objects.create(
                    name=form.cleaned_data["tenant_name"], slug=slug,
                    email=email, phone=form.cleaned_data["phone"],
                    address=form.cleaned_data["address"], status=Tenant.Status.PENDING,
                )
                Membership.objects.create(user=owner, tenant=tenant, role=Membership.Role.OWNER)
                initialize_tenant_units(tenant)
                initialize_material_uses(tenant)
                initialize_material_phases(tenant)
        except IntegrityError:
            # Dua pendaftar dapat lolos validasi form pada saat yang sama.
            # Setelah rollback, periksa data pemenang dan tampilkan tooltip field.
            User = get_user_model()
            if User.objects.filter(username__iexact=username).exists():
                form.add_error("username", "Username ini baru saja dipakai pendaftar lain. Pilih username lain.")
            if User.objects.filter(email__iexact=email).exists():
                form.add_error("email", "Email ini baru saja terdaftar. Silakan masuk atau gunakan email lain.")
            if Tenant.objects.filter(slug=slug).exists():
                form.add_error("tenant_slug", "Alamat tenant ini baru saja dipakai. Pilih alamat lain.")
            if not form.errors:
                form.add_error(None, "Registrasi tidak dapat diselesaikan karena data berubah bersamaan. Silakan coba lagi.")
            record_auth_event(
                "registration-failed", request=request, username=username,
                detail="Bentrok data saat pendaftaran.",
            )
        else:
            if settings.REGISTRATION_EMAIL_VERIFICATION_REQUIRED:
                try:
                    _send_registration_verification(request, tenant, owner)
                    messages.success(request, "Registrasi diterima. Periksa email pemilik untuk verifikasi sebelum proses persetujuan admin.")
                except Exception:
                    messages.error(request, "Registrasi tersimpan, tetapi email verifikasi gagal dikirim. Hubungi dukungan untuk mengirim ulang.")
            else:
                messages.success(request, "Registrasi diterima dan menunggu tinjauan Admin Platform.")
            record_auth_event(
                "tenant-registered", request=request, user=owner, username=username,
                tenant=tenant, detail="Tenant baru mendaftar dan menunggu tinjauan.",
            )
            login(request, owner)
            return redirect("registration-status")
    return render(request, "tenancy/auth/register.html", {"form": form, "page_title": "Daftar Tenant"})


def verify_registration_email(request):
    token = request.GET.get("token", "")
    try:
        payload = signing.TimestampSigner(salt="tenancy.email-verification").unsign_object(
            token, max_age=settings.REGISTRATION_EMAIL_VERIFICATION_MAX_AGE,
        )
        tenant = Tenant.objects.get(
            pk=payload["tenant_id"], status=Tenant.Status.PENDING, email_verified_at__isnull=True,
        )
        owner = get_user_model().objects.get(pk=payload["user_id"], email__iexact=payload["email"])
        if not Membership.objects.filter(user=owner, tenant=tenant, role=Membership.Role.OWNER, is_active=True).exists():
            raise signing.BadSignature("Membership pemilik tidak aktif.")
        # Klaim verifikasi secara atomik agar tautan yang sama tidak bisa dipakai dua kali.
        claimed = Tenant.objects.filter(pk=tenant.pk, email_verified_at__isnull=True).update(
            email_verified_at=timezone.now(), updated_at=timezone.now(),
        )
        if not claimed:
            raise signing.BadSignature("Email sudah diverifikasi.")
        record_auth_event(
            "email-verified", request=request, user=owner, username=owner.username,
            tenant=tenant, detail="Email pemilik berhasil diverifikasi.",
        )
        messages.success(request, "Email berhasil diverifikasi. Registrasi menunggu tinjauan Admin Platform.")
        if request.user.is_authenticated and request.user.pk == owner.pk:
            return redirect("registration-status")
        return redirect(f"{settings.LOGIN_URL}?{urlencode({'next': '/registration/status/'})}")
    except (signing.BadSignature, signing.SignatureExpired, Tenant.DoesNotExist, get_user_model().DoesNotExist, KeyError, TypeError):
        return render(request, "tenancy/auth/registration_status.html", {
            "page_title": "Verifikasi Email", "verification_error": True,
        }, status=400)


@login_required
@require_POST
def resend_registration_verification(request):
    membership = Membership.objects.filter(user=request.user, role=Membership.Role.OWNER, tenant__status=Tenant.Status.PENDING).select_related("tenant").order_by("-joined_at").first()
    if not membership:
        return redirect("registration-status")
    if membership.tenant.email_verified_at:
        messages.info(request, "Email pemilik sudah diverifikasi.")
    else:
        entries = rate_limit_entries(
            request,
            scope="verification-resend",
            identifier=request.user.pk,
            limit=settings.VERIFICATION_RESEND_MAX_ATTEMPTS,
            window=settings.VERIFICATION_RESEND_WINDOW_SECONDS,
        )
        if not hit_rate_limit(entries):
            record_auth_event(
                "verification-resend-locked", request=request, user=request.user,
                username=request.user.username, tenant=membership.tenant,
                detail="Batas kirim ulang verifikasi tercapai.",
            )
            messages.error(request, "Terlalu banyak permintaan verifikasi. Coba lagi beberapa menit lagi.")
            return redirect("registration-status")
        try:
            _send_registration_verification(request, membership.tenant, request.user)
            record_auth_event(
                "verification-resend", request=request, user=request.user,
                username=request.user.username, tenant=membership.tenant,
                detail="Tautan verifikasi dikirim ulang.",
            )
            messages.success(request, "Tautan verifikasi dikirim ulang. Periksa email Anda.")
        except Exception:
            messages.error(request, "Email verifikasi belum dapat dikirim. Hubungi dukungan.")
    return redirect("registration-status")


@login_required
def registration_status(request):
    membership = Membership.objects.filter(user=request.user, role=Membership.Role.OWNER).select_related("tenant").order_by("-joined_at").first()
    if not membership:
        return redirect("dashboard")
    return render(request, "tenancy/auth/registration_status.html", {
        "page_title": "Status Registrasi", "tenant": membership.tenant,
        "email_verification_required": settings.REGISTRATION_EMAIL_VERIFICATION_REQUIRED,
    })


@login_required
@user_passes_test(lambda user: user.is_staff)
@require_POST
def tenant_review(request, tenant_id):
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    if request.method != "POST":
        return redirect("tenant-admin")
    form = TenantReviewForm(request.POST, auto_id=f"id_review_{tenant.pk}_%s")
    if not form.is_valid():
        messages.error(request, "Keputusan tidak valid. Periksa kembali status dan paket yang dipilih.")
        return render(request, "tenancy/platform/tenants.html", _tenant_admin_context(
            request, review_forms={tenant.pk: form}, open_modal="review", review_tenant_id=tenant.pk,
        ))
    decision = form.cleaned_data["status"]
    if decision == Tenant.Status.ACTIVE and settings.REGISTRATION_EMAIL_VERIFICATION_REQUIRED and not tenant.email_verified_at:
        form.add_error("status", "Email pemilik belum diverifikasi. Tenant tidak dapat disetujui.")
        messages.error(request, "Email pemilik belum diverifikasi. Tenant tidak dapat disetujui.")
        return render(request, "tenancy/platform/tenants.html", _tenant_admin_context(
            request, review_forms={tenant.pk: form}, open_modal="review", review_tenant_id=tenant.pk,
        ))
    with transaction.atomic():
        tenant.status = decision
        tenant.review_note = form.cleaned_data["review_note"]
        tenant.reviewed_at = timezone.now()
        tenant.reviewed_by = request.user
        tenant.save(update_fields=["status", "review_note", "reviewed_at", "reviewed_by", "updated_at"])
        if decision == Tenant.Status.ACTIVE:
            plan = form.cleaned_data["plan"]
            subscription = tenant.current_subscription
            if subscription:
                subscription.plan = plan
                subscription.save(update_fields=["plan", "updated_at"])
            else:
                Subscription.objects.create(tenant=tenant, plan=plan, status=Subscription.Status.TRIALING)
    messages.success(request, f"Keputusan tenant {tenant.name} diperbarui: {tenant.get_status_display()}.")
    return redirect("tenant-admin")


@login_required
@user_passes_test(lambda user: user.is_staff)
def tenant_edit(request, tenant_id):
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    form = TenantForm(
        request.POST or None, instance=tenant, auto_id=f"id_tenant_{tenant.pk}_%s",
    )
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"Perubahan tenant {saved.name} disimpan.")
        return redirect("tenant-admin")
    if request.method != "POST":
        return redirect("tenant-admin")
    return render(request, "tenancy/platform/tenants.html", _tenant_admin_context(
        request, edit_forms={tenant.pk: form}, open_modal="edit-tenant", edit_tenant_id=tenant.pk,
    ))


def _purge_confirmation_error(request, tenant, form):
    messages.error(request, "Konfirmasi tidak cocok. Ketik persis nama tenant sebelum menghapus permanen.")
    return render(request, "tenancy/platform/tenants.html", _tenant_admin_context(
        request, purge_forms={tenant.pk: form}, open_modal="purge", purge_tenant_id=tenant.pk,
    ))


@login_required
@user_passes_test(lambda user: user.is_staff)
def tenant_export(request, tenant_id):
    """Unduh seluruh data tenant dalam JSON sebelum dihapus permanen.

    Hanya superuser: ekspor berisi data pribadi seluruh pelanggan tenant,
    setara sensitivitasnya dengan purge.
    """
    if not request.user.is_superuser:
        raise PermissionDenied
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    TenantAuditLog.objects.create(
        tenant_key=tenant.pk,
        tenant_name=tenant.name[:120],
        actor_key=request.user.pk,
        actor_label=request.user.get_username()[:150],
        action=TenantAuditLog.Action.READ,
        object_type="tenancy.tenant",
        object_id=str(tenant.pk),
        object_label=str(tenant)[:255],
        after={"scope": "tenant_export"},
        source=TenantAuditLog.Source.WEB,
        request_path=request.path[:255],
    )
    payload = tenant_export_payload(tenant)
    response = JsonResponse(payload, json_dumps_params={"ensure_ascii": False, "indent": 2})
    response["Content-Disposition"] = f'attachment; filename="tenant-{tenant.slug}-{tenant.pk}.json"'
    return response


@login_required
@require_POST
def tenant_purge(request, tenant_id):
    """Hapus permanen tenant beserta seluruh datanya (hanya status arsip)."""
    if not request.user.is_superuser:
        raise PermissionDenied
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    form = TenantPurgeForm(request.POST, tenant=tenant, auto_id=f"id_purge_{tenant.pk}_%s")
    if tenant.status != Tenant.Status.ARCHIVED:
        messages.error(request, "Arsipkan tenant terlebih dahulu sebelum menghapus permanen.")
        return redirect("tenant-admin")
    if not form.is_valid():
        return _purge_confirmation_error(request, tenant, form)
    tenant_label = f"{tenant.name} ({tenant.slug})"
    try:
        with transaction.atomic():
            member_ids = list(Membership.objects.filter(tenant=tenant).values_list("user_id", flat=True))
            summary = tenant_cascade_counts(tenant)
            TenantPurgeLog.objects.create(
                tenant_id=tenant_id, tenant_name=tenant.name, tenant_slug=tenant.slug,
                purged_by=request.user, summary=summary,
            )
            with suspend_audit():
                purge_tenant_graph(tenant)
            # Akun anggota yang tidak lagi punya tenant lain ikut dibersihkan agar
            # username/email pemilik lama dapat dipakai saat mendaftar kembali.
            # Akun staf platform selalu dipertahankan.
            get_user_model().objects.filter(
                pk__in=member_ids, is_staff=False, is_superuser=False,
                tenant_memberships__isnull=True,
            ).delete()
    except (ProtectedError, TenantPurgeBlocked):
        messages.error(request, "Tenant belum dapat dihapus karena masih ada data terkait yang terkunci. Hapus data tersebut lebih dulu.")
        return redirect("tenant-admin")
    messages.success(request, f"Tenant {tenant_label} beserta seluruh datanya dihapus permanen.")
    return redirect("tenant-admin")


def _feature_list_context(request, *, add_form=None, edit_forms=None, open_modal="", edit_feature_id=None):
    edit_forms = edit_forms or {}
    features_qs = Feature.objects.select_related("parent").prefetch_related("plans").order_by("sort_order", "name")
    search = request.GET.get("q", "").strip()
    if search:
        features_qs = features_qs.filter(name__icontains=search)
    page_obj = paginate(features_qs, request)
    features = list(page_obj.object_list)
    for feature in features:
        feature.edit_form = edit_forms.get(feature.pk) or FeatureForm(
            instance=feature, auto_id=f"id_feature_{feature.pk}_%s",
        )
    all_features = Feature.objects.all()
    return {
        "page_title": "Katalog Fitur", "breadcrumbs": ["Platform", "Katalog Fitur"],
        "features": features, "page_obj": page_obj, "search_query": search,
        "metrics": {"total": all_features.count(), "modules": all_features.filter(parent__isnull=True).count(), "subfeatures": all_features.filter(parent__isnull=False).count(), "addons": all_features.filter(is_addon=True).count()},
        "add_form": add_form or FeatureForm(),
        "open_modal": open_modal, "edit_feature_id": edit_feature_id,
    }

@login_required
@user_passes_test(lambda user: user.is_staff)
def feature_list(request):
    return render(request, "tenancy/platform/features.html", _feature_list_context(request))

@login_required
@user_passes_test(lambda user: user.is_staff)
def feature_create(request):
    if request.method != "POST":
        return redirect("feature-list")
    form = FeatureForm(request.POST)
    if form.is_valid():
        feature = form.save()
        messages.success(request, f"Fitur {feature.name} ditambahkan ke katalog.")
        return redirect("feature-list")
    return render(request, "tenancy/platform/features.html", _feature_list_context(
        request, add_form=form, open_modal="create",
    ))

@login_required
@user_passes_test(lambda user: user.is_staff)
def feature_edit(request, feature_id):
    feature = get_object_or_404(Feature, pk=feature_id)
    form = FeatureForm(
        request.POST or None, instance=feature, auto_id=f"id_feature_{feature.pk}_%s",
    )
    if request.method == "GET":
        return redirect("feature-list")
    if form.is_valid():
        saved = form.save()
        messages.success(request, f"Fitur {saved.name} diperbarui.")
        return redirect("feature-list")
    return render(request, "tenancy/platform/features.html", _feature_list_context(
        request, edit_forms={feature.pk: form}, open_modal="edit", edit_feature_id=feature.pk,
    ))

def _plan_list_context(request, *, add_form=None, edit_forms=None, open_modal="", edit_plan_id=None):
    edit_forms = edit_forms or {}
    all_plans = Plan.objects.order_by("sort_order", "monthly_price")
    search = request.GET.get("q", "").strip()
    plans = all_plans
    if search:
        plans = plans.filter(name__icontains=search)
    page_obj = paginate(plans.prefetch_related("features"), request, page_size=10)
    plan_rows = list(page_obj.object_list)
    for plan in plan_rows:
        plan.edit_form = edit_forms.get(plan.pk) or PlanForm(
            instance=plan, auto_id=f"id_plan_{plan.pk}_%s",
        )
    return {
        "page_title": "Paket Langganan", "breadcrumbs": ["Platform", "Paket"],
        "plans": plan_rows, "page_obj": page_obj, "search_query": search,
        "metrics": {"total": all_plans.count(), "active": all_plans.filter(is_active=True).count(), "features": Feature.objects.filter(is_active=True).count()},
        "add_form": add_form or PlanForm(),
        "open_modal": open_modal, "edit_plan_id": edit_plan_id,
    }

@login_required
@user_passes_test(lambda user: user.is_staff)
def plan_list(request):
    return render(request, "tenancy/platform/plans.html", _plan_list_context(request))

@login_required
@user_passes_test(lambda user: user.is_staff)
def plan_create(request):
    if request.method != "POST":
        return redirect("plan-list")
    form = PlanForm(request.POST)
    if form.is_valid():
        plan = form.save()
        messages.success(request, f"Paket {plan.name} berhasil dibuat.")
        return redirect("plan-list")
    return render(request, "tenancy/platform/plans.html", _plan_list_context(
        request, add_form=form, open_modal="create",
    ))

@login_required
@user_passes_test(lambda user: user.is_staff)
def plan_edit(request, plan_id):
    plan = get_object_or_404(Plan, pk=plan_id)
    form = PlanForm(
        request.POST or None, instance=plan, auto_id=f"id_plan_{plan.pk}_%s",
    )
    if request.method == "GET":
        return redirect("plan-list")
    if form.is_valid():
        saved = form.save()
        messages.success(request, f"Paket {saved.name} diperbarui.")
        return redirect("plan-list")
    return render(request, "tenancy/platform/plans.html", _plan_list_context(
        request, edit_forms={plan.pk: form}, open_modal="edit", edit_plan_id=plan.pk,
    ))

@login_required
@user_passes_test(lambda user: user.is_staff)
def tenant_features(request, tenant_id):
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    if request.method == "POST":
        feature = get_object_or_404(Feature, pk=request.POST.get("feature_id"), is_addon=True, is_active=True)
        enabled = request.POST.get("is_enabled") == "1"
        TenantFeatureAddon.objects.update_or_create(
            tenant=tenant, feature=feature,
            defaults={"is_enabled": enabled, "starts_at": timezone.now()},
        )
        invalidate_tenant_nav_cache(tenant)
        messages.success(request, f"Add-on {feature.name} {'diaktifkan' if enabled else 'dinonaktifkan'} untuk {tenant.name}.")
        return redirect("tenant-features", tenant_id=tenant.id)
    subscription = tenant.current_subscription
    plan_feature_ids = set(subscription.plan.features.values_list("id", flat=True)) if subscription else set()
    grants = {grant.feature_id: grant for grant in TenantFeatureAddon.objects.filter(tenant=tenant)}
    feature_query = Feature.objects.filter(is_active=True, is_addon=True).select_related("parent")
    search = request.GET.get("q", "").strip()
    if search:
        feature_query = feature_query.filter(name__icontains=search)
    catalog = [{"feature": feature, "included": feature.id in plan_feature_ids, "grant": grants.get(feature.id)} for feature in feature_query]
    page_obj = paginate(catalog, request, page_size=10)
    return render(request, "tenancy/platform/tenant_features.html", {
        "tenant_item": tenant, "page_title": "Add-on Tenant", "breadcrumbs": ["Admin Tenant", tenant.name, "Add-on"],
        "catalog": page_obj.object_list, "page_obj": page_obj, "search_query": search,
        "metrics": {"total": Feature.objects.filter(is_active=True, is_addon=True).count(), "active": _active_addons(TenantFeatureAddon.objects.filter(tenant=tenant)).count()},
    })


@login_required
@user_passes_test(lambda user: user.is_staff)
def subscription_update(request, tenant_id):
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    if request.method != "POST":
        return redirect("tenant-admin")
    plan = get_object_or_404(Plan, pk=request.POST.get("plan"), is_active=True)
    status = request.POST.get("subscription_status", Subscription.Status.ACTIVE)
    if status not in Subscription.Status.values:
        messages.error(request, "Status langganan tidak valid.")
        return redirect("tenant-admin")
    Subscription.objects.filter(tenant=tenant, status__in=[Subscription.Status.ACTIVE, Subscription.Status.TRIALING, Subscription.Status.PAST_DUE]).update(status=Subscription.Status.CANCELLED)
    Subscription.objects.create(tenant=tenant, plan=plan, status=status)
    invalidate_tenant_nav_cache(tenant)
    messages.success(request, f"Paket {tenant.name} diperbarui ke {plan.name}.")
    return redirect("tenant-admin")
