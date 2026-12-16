from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from core.angka import parse_angka
from tenancy.models import Membership
from tenancy.services import feature_enabled
from tenancy.view_modules.access import tenant_required, tenant_role_required

from .forms import AccountForm, JournalForm, OpeningForm, ReverseForm
from .models import (
    Account,
    FinanceAuditLog,
    JournalEntry,
    JournalLine,
    OpeningBalanceBatch,
)
from .reports import account_balances, balance_sheet, income_statement, ledger, trial_balance
from .services import (
    _log,
    approve_opening_batch,
    create_journal,
    create_opening_batch,
    delete_opening_batch,
    ledger_setup_status,
    lock_opening_batch,
    mapping_account,
    post_journal,
    post_opening_batch,
    reverse_journal,
)


def finance_required(view_func):
    """Login, tenant, entitlement finance, dan auto-siap buku besar."""
    @wraps(view_func)
    @login_required
    @tenant_required
    def wrapped(request, *args, **kwargs):
        if not feature_enabled(request.tenant, "finance"):
            return HttpResponseForbidden("Modul Keuangan tidak aktif untuk tenant ini.")
        from .services import ensure_ledger

        try:
            # COA/mapping/periode disiapkan otomatis saat modul pertama dibuka;
            # bila tetap belum siap, halaman menampilkan komponen yang kurang.
            ensure_ledger(request.tenant, user=request.user)
        except ValueError:
            pass
        return view_func(request, *args, **kwargs)
    return wrapped


def _parse_date(value, default):
    return parse_date(value or "") or default


def _role(request):
    return Membership.objects.filter(
        user=request.user, tenant=request.tenant, is_active=True,
    ).values_list("role", flat=True).first()


def _is_owner(request):
    return request.user.is_superuser or _role(request) == Membership.Role.OWNER


def _can_manage(request):
    return request.user.is_superuser or _role(request) in {
        Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER,
    }


def _error_text(error):
    if hasattr(error, "messages"):
        return " ".join(error.messages)
    return str(error)


def _display_rows(post=None, *, count=8):
    rows = []
    for index in range(1, count + 1):
        rows.append({
            "index": index,
            "account": (post or {}).get(f"account_{index}", ""),
            "debit": (post or {}).get(f"debit_{index}", ""),
            "credit": (post or {}).get(f"credit_{index}", ""),
            "memo": (post or {}).get(f"memo_{index}", ""),
            "cost_center": (post or {}).get(f"cost_center_{index}", ""),
            "support_reference": (post or {}).get(f"support_reference_{index}", ""),
        })
    return rows


def _parse_lines(post, tenant, *, opening=False, count=8):
    rows = []
    errors = []
    balance_types = {Account.Type.ASSET, Account.Type.LIABILITY, Account.Type.EQUITY}
    for index in range(1, count + 1):
        account_id = (post.get(f"account_{index}") or "").strip()
        debit_raw = (post.get(f"debit_{index}") or "").strip()
        credit_raw = (post.get(f"credit_{index}") or "").strip()
        support = (post.get(f"support_reference_{index}") or "").strip()
        if not account_id and not debit_raw and not credit_raw and not support:
            continue
        account = Account.objects.filter(tenant=tenant, pk=account_id).first() if account_id.isdigit() else None
        if account is None:
            errors.append(f"Baris {index}: akun tidak ditemukan.")
            continue
        if not account.is_postable or not account.is_active:
            errors.append(f"Baris {index}: akun harus aktif dan bukan header.")
            continue
        if opening and account.account_type not in balance_types:
            errors.append(f"Baris {index}: saldo awal hanya untuk akun neraca.")
            continue
        try:
            debit = parse_angka(debit_raw) if debit_raw else Decimal("0")
            credit = parse_angka(credit_raw) if credit_raw else Decimal("0")
        except ValueError:
            errors.append(f"Baris {index}: format angka tidak valid.")
            continue
        if debit < 0 or credit < 0:
            errors.append(f"Baris {index}: nilai tidak boleh negatif.")
            continue
        if (debit > 0) == (credit > 0):
            errors.append(f"Baris {index}: isi tepat satu sisi debit atau kredit.")
            continue
        row = {
            "account": account,
            "debit": debit,
            "credit": credit,
            "memo": (post.get(f"memo_{index}") or "").strip(),
        }
        if opening:
            if not support:
                errors.append(f"Baris {index}: referensi pendukung wajib diisi.")
                continue
            row["support_reference"] = support
        else:
            row["cost_center"] = (post.get(f"cost_center_{index}") or "").strip()
        rows.append(row)
    if len(rows) < 2:
        errors.append("Minimal isi dua baris jurnal.")
    return rows, errors


@finance_required
def dashboard(request):
    as_of = _parse_date(request.GET.get("as_of"), timezone.localdate())
    accounts = Account.objects.filter(tenant=request.tenant)
    setup_status = ledger_setup_status(request.tenant, on_date=as_of)
    batch = OpeningBalanceBatch.objects.filter(tenant=request.tenant).first()
    context = {
        "as_of": as_of,
        "report_start": as_of.replace(day=1),
        "has_accounts": accounts.exists(),
        "setup_ready": setup_status["ready"],
        "setup_missing": setup_status["missing"],
        "batch": batch,
        "can_manage": _can_manage(request),
        "can_setup": _is_owner(request),
    }
    if not context["setup_ready"]:
        return render(request, "finance/dashboard.html", context)
    rows = account_balances(request.tenant, None, as_of)
    cash = sum((row.closing for row in rows if row.account.is_cash_account), Decimal("0"))
    ar = _mapped_balance(request.tenant, rows, "AR", as_of)
    ap = _mapped_balance(request.tenant, rows, "AP", as_of)
    income = income_statement(request.tenant, as_of.replace(day=1), as_of)
    context.update({
        "cash_total": cash,
        "ar_total": ar,
        "ap_total": -ap,
        "income": income,
        "journal_count": JournalEntry.objects.filter(tenant=request.tenant, status=JournalEntry.Status.POSTED).count(),
        "draft_count": JournalEntry.objects.filter(tenant=request.tenant, status=JournalEntry.Status.DRAFT).count(),
    })
    return render(request, "finance/dashboard.html", context)


def _mapped_balance(tenant, rows, key, as_of):
    try:
        account = mapping_account(tenant, key, as_of)
    except ValidationError:
        return Decimal("0")
    row = next((item for item in rows if item.account.pk == account.pk), None)
    return row.closing if row else Decimal("0")


@finance_required
def accounts(request):
    query = (request.GET.get("q") or "").strip()
    rows = Account.objects.filter(tenant=request.tenant).select_related("parent").order_by("code")
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(code__icontains=query))
    return render(request, "finance/accounts.html", {"accounts": rows, "query": query, "is_owner": _is_owner(request)})


@finance_required
@tenant_role_required(Membership.Role.OWNER)
def account_edit(request, account_id):
    account = get_object_or_404(Account, tenant=request.tenant, pk=account_id)
    if not account.is_postable:
        messages.error(request, "Akun header tidak dapat diubah dari layar ini.")
        return redirect("finance-accounts")
    # Snapshot sebelum form dibuat: validasi ModelForm (_post_clean) dapat
    # memodifikasi instance, jadi nilai lama harus diambil lebih dulu.
    before = {
        "name": account.name,
        "report_group": account.report_group,
        "is_active": account.is_active,
    }
    form = AccountForm(request.POST or None, instance=account)
    if request.method == "POST" and form.is_valid():
        form.save()
        account.refresh_from_db()
        # Setiap perubahan COA wajib terekam (DESAIN-KEUANGAN 2.10); perubahan
        # report_group bisa memindahkan baris laporan historis.
        _log(
            request.tenant, request.user, FinanceAuditLog.Action.UPDATE, account,
            before=before,
            after={
                "name": account.name,
                "report_group": account.report_group,
                "is_active": account.is_active,
            },
        )
        messages.success(request, f"Akun {account.code} diperbarui.")
        return redirect("finance-accounts")
    return render(request, "tenancy/form_page.html", {
        "page_title": f"Ubah akun {account.code}",
        "breadcrumbs": ["Keuangan", "COA", account.code],
        "form": form,
        "submit_label": "Simpan akun",
    })


@finance_required
def journal_list(request):
    rows = JournalEntry.objects.filter(tenant=request.tenant).select_related("period").prefetch_related("lines").order_by("-date", "-number")
    status = request.GET.get("status", "")
    if status in JournalEntry.Status.values:
        rows = rows.filter(status=status)
    start = _parse_date(request.GET.get("start"), None)
    end = _parse_date(request.GET.get("end"), None)
    if start:
        rows = rows.filter(date__gte=start)
    if end:
        rows = rows.filter(date__lte=end)
    page = Paginator(rows, 20).get_page(request.GET.get("page"))
    return render(request, "finance/journal_list.html", {
        "page_obj": page,
        "status_filter": status,
        "start": request.GET.get("start", ""),
        "end": request.GET.get("end", ""),
        "statuses": JournalEntry.Status.choices,
        "can_manage": _can_manage(request),
    })


@finance_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
def journal_create(request):
    form = JournalForm(request.POST or None)
    accounts = Account.objects.filter(
        tenant=request.tenant, is_postable=True, is_active=True,
    ).order_by("code")
    setup_status = ledger_setup_status(request.tenant)
    context = {
        "form": form,
        "accounts": accounts,
        "has_accounts": accounts.exists(),
        "setup_ready": setup_status["ready"],
        "setup_missing": setup_status["missing"],
        "rows": _display_rows(request.POST if request.method == "POST" else None),
        "cost_centers": JournalLine.CostCenter.choices,
    }
    if request.method == "POST":
        if not setup_status["ready"]:
            messages.error(request, "Jurnal belum dapat dibuat karena buku besar tenant belum siap.")
            return render(request, "finance/journal_form.html", context)
        rows, errors = _parse_lines(request.POST, request.tenant)
        for error in errors:
            messages.error(request, error)
        if form.is_valid() and not errors:
            try:
                entry = create_journal(
                    tenant=request.tenant,
                    date_value=form.cleaned_data["date"],
                    description=form.cleaned_data["description"],
                    lines=rows,
                    user=request.user,
                    status=JournalEntry.Status.DRAFT,
                )
            except ValidationError as error:
                messages.error(request, _error_text(error))
            else:
                messages.success(request, f"Jurnal {entry.number} dibuat sebagai draft.")
                return redirect("finance-journal-detail", entry_id=entry.pk)
    return render(request, "finance/journal_form.html", context)


@finance_required
def journal_detail(request, entry_id):
    entry = get_object_or_404(
        JournalEntry.objects.select_related("period", "posted_by").prefetch_related("lines__account"),
        tenant=request.tenant,
        pk=entry_id,
    )
    return render(request, "finance/journal_detail.html", {
        "entry": entry,
        "reverse_form": ReverseForm(),
        "is_owner": _is_owner(request),
    })


@finance_required
@tenant_role_required(Membership.Role.OWNER)
@require_POST
def journal_post(request, entry_id):
    entry = get_object_or_404(JournalEntry, tenant=request.tenant, pk=entry_id)
    try:
        post_journal(entry, user=request.user)
    except (ValidationError, PermissionError) as error:
        messages.error(request, _error_text(error))
    else:
        messages.success(request, f"Jurnal {entry.number} diposting.")
    return redirect("finance-journal-detail", entry_id=entry.pk)


@finance_required
@tenant_role_required(Membership.Role.OWNER)
@require_POST
def journal_reverse(request, entry_id):
    entry = get_object_or_404(JournalEntry, tenant=request.tenant, pk=entry_id)
    form = ReverseForm(request.POST)
    if form.is_valid():
        try:
            reverse_journal(
                entry,
                user=request.user,
                reason=form.cleaned_data["reason"],
                date_value=form.cleaned_data["date"],
            )
        except (ValidationError, PermissionError) as error:
            messages.error(request, _error_text(error))
        else:
            messages.success(request, "Jurnal pembalik dibuat.")
    else:
        messages.error(request, "Tanggal dan alasan pembalik wajib diisi.")
    return redirect("finance-journal-detail", entry_id=entry.pk)


@finance_required
def opening(request):
    batch = OpeningBalanceBatch.objects.filter(tenant=request.tenant).prefetch_related("lines__account").first()
    if batch is None:
        return render(request, "finance/opening_form.html", _opening_context(request))
    return render(request, "finance/opening_detail.html", {"batch": batch, "can_manage": _is_owner(request)})


def _opening_context(request):
    accounts = Account.objects.filter(
        tenant=request.tenant,
        is_postable=True,
        is_active=True,
        account_type__in=[Account.Type.ASSET, Account.Type.LIABILITY, Account.Type.EQUITY],
    ).order_by("code")
    setup_status = ledger_setup_status(request.tenant)
    return {
        "form": OpeningForm(request.POST or None),
        "accounts": accounts,
        "has_accounts": accounts.exists(),
        "setup_ready": setup_status["ready"],
        "setup_missing": setup_status["missing"],
        "rows": _display_rows(request.POST if request.method == "POST" else None),
        "can_manage": _is_owner(request),
    }


@finance_required
@tenant_role_required(Membership.Role.OWNER)
@require_POST
def opening_create(request):
    if not ledger_setup_status(request.tenant)["ready"]:
        messages.error(request, "Saldo awal belum dapat dibuat karena buku besar tenant belum siap.")
        return redirect("finance-opening")
    if OpeningBalanceBatch.objects.filter(tenant=request.tenant).exists():
        messages.error(request, "Batch saldo awal sudah ada.")
        return redirect("finance-opening")
    form = OpeningForm(request.POST)
    rows, errors = _parse_lines(request.POST, request.tenant, opening=True)
    for error in errors:
        messages.error(request, error)
    if form.is_valid() and not errors:
        try:
            batch = create_opening_batch(
                request.tenant,
                cutover_date=form.cleaned_data["cutover_date"],
                lines=rows,
                notes=form.cleaned_data["notes"],
                user=request.user,
            )
        except ValidationError as error:
            messages.error(request, _error_text(error))
        else:
            messages.success(request, "Draft saldo awal dibuat.")
            return redirect("finance-opening")
    context = _opening_context(request)
    context["form"] = form
    return render(request, "finance/opening_form.html", context)


def _opening_action(request, entry_id, action, success):
    batch = get_object_or_404(OpeningBalanceBatch, tenant=request.tenant, pk=entry_id)
    try:
        action(batch, user=request.user)
    except (ValidationError, PermissionError) as error:
        messages.error(request, _error_text(error))
    else:
        messages.success(request, success)
    return redirect("finance-opening")


@finance_required
@tenant_role_required(Membership.Role.OWNER)
@require_POST
def opening_approve(request, entry_id):
    return _opening_action(request, entry_id, approve_opening_batch, "Saldo awal disetujui.")


@finance_required
@tenant_role_required(Membership.Role.OWNER)
@require_POST
def opening_post(request, entry_id):
    return _opening_action(request, entry_id, post_opening_batch, "Saldo awal diposting dan dikunci.")


@finance_required
@tenant_role_required(Membership.Role.OWNER)
@require_POST
def opening_lock(request, entry_id):
    return _opening_action(request, entry_id, lock_opening_batch, "Saldo awal dikunci.")


@finance_required
@tenant_role_required(Membership.Role.OWNER)
@require_POST
def opening_delete(request, entry_id):
    return _opening_action(request, entry_id, delete_opening_batch, "Draft saldo awal dihapus.")


@finance_required
def report_trial_balance(request):
    as_of = _parse_date(request.GET.get("as_of"), timezone.localdate())
    return render(request, "finance/reports/trial_balance.html", {"report": trial_balance(request.tenant, as_of), "as_of": as_of})


@finance_required
def report_income(request):
    end = _parse_date(request.GET.get("end"), timezone.localdate())
    start = _parse_date(request.GET.get("start"), end.replace(day=1))
    if start > end:
        start, end = end, start
    return render(request, "finance/reports/income_statement.html", {"report": income_statement(request.tenant, start, end), "start": start, "end": end})


@finance_required
def report_balance_sheet(request):
    as_of = _parse_date(request.GET.get("as_of"), timezone.localdate())
    return render(request, "finance/reports/balance_sheet.html", {"report": balance_sheet(request.tenant, as_of), "as_of": as_of})


@finance_required
def report_ledger(request):
    end = _parse_date(request.GET.get("end"), timezone.localdate())
    start = _parse_date(request.GET.get("start"), end.replace(day=1))
    if start > end:
        start, end = end, start
    accounts = Account.objects.filter(tenant=request.tenant, is_postable=True).order_by("code")
    account_id = request.GET.get("account", "")
    account = accounts.filter(pk=account_id).first() if account_id.isdigit() else None
    account = account or accounts.filter(is_cash_account=True).first() or accounts.first()
    report = ledger(request.tenant, account, start, end) if account else None
    return render(request, "finance/reports/ledger.html", {
        "report": report,
        "accounts": accounts,
        "selected_account": account,
        "start": start,
        "end": end,
    })

