"""View stok fisik dan rak Manajemen Baglog."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from ..models import BaglogLocation, BaglogRack, BaglogRackStockMovement, InoculationAllocation, Membership, Tenant, Variety, next_rack_number, rack_code_prefix
from ..services import feature_enabled
from .access import tenant_required


@login_required
@tenant_required
def baglog_stock(request):
    from ..domain.inventory.baglog import baglog_readiness, baglog_stock_rows, move_baglog_to_rack
    from ..models import BaglogRack
    from ..forms.inventory.baglog import BaglogLocationForm, BaglogMoveForm, BaglogRackEntryFormSet

    tenant = request.tenant
    if not feature_enabled(tenant, "baglog-stock"):
        return HttpResponseForbidden("Fitur Manajemen Baglog belum aktif untuk tenant ini.")
    can_manage = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR],
    ).exists()
    section = {
        "baglog-stock": "incubation",
        "baglog-incubation": "incubation",
        "baglog-kumbung": "rooms",
        "baglog-sales": "orders",
    }.get(request.resolver_match.url_name, "incubation")
    default_location_kind = (
        BaglogLocation.Kind.KUMBUNG if section == "rooms"
        else BaglogLocation.Kind.INCUBATION
    )
    location_form = BaglogLocationForm(
        tenant=tenant, initial={"kind": default_location_kind},
    )
    rack_formset = BaglogRackEntryFormSet(
        prefix="racks", location_kind=default_location_kind,
    )
    move_form = BaglogMoveForm(tenant=tenant, initial={"process_date": timezone.localdate()})
    modal_open = ""
    if request.method == "POST":
        if not can_manage:
            return HttpResponseForbidden("Peran Anda tidak dapat mengubah stok baglog.")
        action = request.POST.get("action")
        if action == "create_location_and_racks":
            location_form = BaglogLocationForm(request.POST, tenant=tenant)
            rack_formset = BaglogRackEntryFormSet(
                request.POST, prefix="racks", location_kind=request.POST.get("kind"),
            )
            location_valid = location_form.is_valid()
            racks_valid = rack_formset.is_valid()
            if location_valid and racks_valid:
                try:
                    with transaction.atomic():
                        Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
                        location = BaglogLocation.objects.create(tenant=tenant, **location_form.cleaned_data)
                        prefix = rack_code_prefix(location.kind, location.name)
                        next_number = next_rack_number(tenant.pk, prefix)
                        entries = rack_formset.entries
                        if next_number + len(entries) - 1 > 999:
                            raise ValueError("Nomor rak untuk kombinasi kode ini akan melebihi batas 999.")
                        for offset, entry in enumerate(entries):
                            rack = BaglogRack(
                                tenant=tenant, location=location,
                                name=f"{prefix}{next_number + offset:03d}",
                                code=f"{prefix}{next_number + offset:03d}", capacity=entry["capacity"],
                            )
                            rack.save()
                except (ValueError, IntegrityError) as error:
                    rack_formset._non_form_errors = rack_formset.error_class([str(error)])
                else:
                    messages.success(request, f"Ruang {location.name} dan {len(entries)} rak berhasil dibuat.")
                    return redirect(
                        "baglog-kumbung" if location.kind == BaglogLocation.Kind.KUMBUNG
                        else "baglog-incubation"
                    )
            modal_open = "location"
        elif action == "move_to_incubation":
            unplaced_location = BaglogLocation.objects.filter(
                tenant=tenant, name="Inkubasi — belum ditempatkan",
                kind=BaglogLocation.Kind.INCUBATION,
            ).first()
            unplaced_rows = [
                row for row in baglog_stock_rows(tenant)
                if row["location"] and row["location"].pk == getattr(unplaced_location, "pk", None)
                and row["rack"] is None
            ]
            available_by_allocation = {row["allocation"].pk: row["quantity"] for row in unplaced_rows}
            available_allocations = [row["allocation"] for row in unplaced_rows]
            move_form = BaglogMoveForm(
                request.POST, tenant=tenant, allocations=available_allocations,
                available_by_allocation=available_by_allocation,
            )
            if move_form.is_valid():
                data = move_form.cleaned_data
                try:
                    move_baglog_to_rack(
                        tenant=tenant, user=request.user, allocation_id=data["allocation"].pk,
                        quantity=data["quantity"], target_rack_id=data["target_rack"].pk,
                        source_location_id=unplaced_location.pk if unplaced_location else None,
                        source_kind=BaglogLocation.Kind.INCUBATION,
                        target_kind=BaglogLocation.Kind.INCUBATION,
                        reject_count=data["reject_count"], transfer_date=data["process_date"],
                    )
                except ValueError as error:
                    move_form.add_error(None, str(error))
                else:
                    messages.success(request, "Perpindahan ke ruang inkubasi berhasil dicatat.")
                    return redirect("baglog-incubation")
            modal_open = "incubation"
        else:
            return HttpResponseForbidden("Aksi stok baglog tidak dikenal.")
    rows = baglog_stock_rows(tenant)
    today = timezone.localdate()
    for row in rows:
        row.update(baglog_readiness(row["allocation"], today=today))
    search_query = request.GET.get("q", "").strip()
    unplaced_location = BaglogLocation.objects.filter(
        tenant=tenant, name="Inkubasi — belum ditempatkan",
        kind=BaglogLocation.Kind.INCUBATION,
    ).first()
    unplaced_rows = [
        row for row in rows
        if row["location"] and row["location"].pk == getattr(unplaced_location, "pk", None)
        and row["rack"] is None
    ]
    available_by_allocation = {row["allocation"].pk: row["quantity"] for row in unplaced_rows}
    available_allocation_ids = set(available_by_allocation)
    if not move_form.is_bound:
        move_form = BaglogMoveForm(
            tenant=tenant, allocations=[row["allocation"] for row in unplaced_rows],
            available_by_allocation=available_by_allocation,
            initial={"process_date": timezone.localdate()},
        )
    else:
        move_form.available_by_allocation = available_by_allocation
        move_form.fields["allocation"].widget.available_by_allocation = available_by_allocation
        move_form.fields["allocation"].queryset = move_form.fields["allocation"].queryset.filter(pk__in=available_allocation_ids)
    if "target_rack" in move_form.fields:
        move_form.fields["target_rack"].queryset = move_form.fields["target_rack"].queryset.filter(location__is_active=True)
    can_move_to_incubation = (
        can_manage
        and move_form.fields["allocation"].queryset.exists()
        and move_form.fields["target_rack"].queryset.exists()
    )
    rack_rows = list(BaglogRack.objects.filter(tenant=tenant).select_related("location").order_by("location__name", "code", "name"))
    rack_totals = {}
    for rack_id, delta in BaglogRackStockMovement.objects.filter(
        rack__tenant=tenant,
    ).values_list("rack_id", "quantity_delta"):
        rack_totals[rack_id] = rack_totals.get(rack_id, 0) + delta
    location_racks = {}
    for rack in rack_rows:
        rack.stock_quantity = rack_totals.get(rack.pk, 0)
        rack.remaining_capacity = max(rack.capacity - rack.stock_quantity, 0) if rack.capacity is not None else None
        rack.varieties_present = sorted({
            row["allocation"].variety.name for row in rows
            if row["rack"] and row["rack"].pk == rack.pk
        })
        location_racks.setdefault(rack.location_id, []).append(rack)
    location_rows = list(
        BaglogLocation.objects.filter(tenant=tenant)
        .exclude(name="Inkubasi — belum ditempatkan")
        .order_by("kind", "name")
    )
    for location in location_rows:
        racks = location_racks.get(location.pk, [])
        location.rack_count = len(racks)
        location.rack_stock_quantity = sum(rack.stock_quantity for rack in racks)
        location.rack_capacity = sum(rack.capacity for rack in racks) if racks and all(rack.capacity is not None for rack in racks) else None
        location.rack_remaining_capacity = max(location.rack_capacity - location.rack_stock_quantity, 0) if location.rack_capacity is not None else None
    default_prefix = "IN-XX"
    default_number = 1
    if location_form.is_bound:
        try:
            default_prefix = rack_code_prefix(
                request.POST.get("kind", ""), request.POST.get("name", ""),
            )
            default_number = next_rack_number(tenant.pk, default_prefix)
        except ValueError:
            default_number = next_rack_number(tenant.pk, default_prefix)
    else:
        default_number = next_rack_number(tenant.pk, default_prefix)
    varieties = Variety.objects.filter(tenant=request.tenant, is_active=True).order_by("name")
    incubation_lot_rows = []
    allocations = InoculationAllocation.objects.filter(run__tenant=tenant).select_related(
        "variety", "run",
    ).order_by("-run__process_date", "-id")
    for allocation in allocations:
        allocation_rows = [
            row for row in rows
            if row["allocation"].pk == allocation.pk and row["location"]
            and row["location"].kind == BaglogLocation.Kind.INCUBATION
        ]
        locations = []
        for row in allocation_rows:
            if row["location"].name == "Inkubasi — belum ditempatkan":
                label = "Belum ditempatkan"
            else:
                label = row["location"].name
                if row["rack"]:
                    label += f" · {row['rack'].code or row['rack'].name}"
            locations.append(label)
        readiness = baglog_readiness(allocation, today=today)
        incubation_lot_rows.append({
            "allocation": allocation,
            "quantity": sum(row["quantity"] for row in allocation_rows),
            "locations": locations or ["Tidak ada saldo di Inkubasi"],
            **readiness,
        })
    groups = []
    for variety in varieties:
        variety_rows = [row for row in rows if row["allocation"].variety_id == variety.pk]
        groups.append({
            "variety": variety,
            "quantity": sum(row["quantity"] for row in variety_rows),
            "rows": variety_rows,
        })
    section = {
        "baglog-stock": "incubation",
        "baglog-incubation": "incubation",
        "baglog-kumbung": "rooms",
        "baglog-sales": "orders",
    }.get(request.resolver_match.url_name, "incubation")
    section_titles = {
        "incubation": "Inkubasi",
        "rooms": "Kumbung",
        "orders": "Penjualan Baglog",
        "summary": "Manajemen Baglog",
    }
    return render(request, "tenancy/baglog/stock.html", {
        "page_title": section_titles[section], "breadcrumbs": ["Produksi", "Manajemen Baglog", section_titles[section]],
        "active_baglog_section": section,
        "stock_groups": groups,
        "stock_rows": [
            row for row in rows
            if not search_query or search_query.casefold() in " ".join((
                row["allocation"].lot_number or "",
                row["allocation"].variety.name,
                row["location"].name if row["location"] else "",
                row["rack"].name if row["rack"] else "",
            )).casefold()
        ],
        "incubation_rows": [row for row in rows if row["location"] and row["location"].kind == BaglogLocation.Kind.INCUBATION],
        "incubation_lot_rows": incubation_lot_rows,
        "kumbung_stock_rows": [row for row in rows if row["location"] and row["location"].kind == BaglogLocation.Kind.KUMBUNG],
        "incubation_rack_rows": [rack for rack in rack_rows if rack.location.kind == BaglogLocation.Kind.INCUBATION and rack.stock_quantity > 0],
        "incubation_location_rows": [location for location in location_rows if location.kind == BaglogLocation.Kind.INCUBATION],
        "kumbung_rack_rows": [rack for rack in rack_rows if rack.location.kind == BaglogLocation.Kind.KUMBUNG],
        "kumbung_location_rows": [location for location in location_rows if location.kind == BaglogLocation.Kind.KUMBUNG],
        "baglog_search_query": search_query,
        "stock_total": sum(row["quantity"] for row in rows),
        "ready_stock_total": sum(row["quantity"] for row in rows if row["readiness_status"] == "ready"),
        "soon_stock_total": sum(row["quantity"] for row in rows if row["readiness_status"] == "soon"),
        "unconfigured_stock_total": sum(row["quantity"] for row in rows if row["readiness_status"] == "unconfigured"),
        "stock_variety_count": sum(bool(group["quantity"]) for group in groups),
        "today": today,
        "rack_rows": rack_rows,
        "location_rows": location_rows,
        "kumbung_rack_rows": [rack for rack in rack_rows if rack.location.kind == BaglogLocation.Kind.KUMBUNG],
        "kumbung_location_rows": [location for location in location_rows if location.kind == BaglogLocation.Kind.KUMBUNG],
        "location_form": location_form,
        "rack_formset": rack_formset,
        "rack_code_prefix_default": default_prefix,
        "rack_code_start_number": default_number,
        "rack_formset_empty_form": rack_formset.empty_form,
        "move_form": move_form,
        "modal_open": modal_open,
        "can_manage": can_manage,
        "can_move_to_incubation": can_move_to_incubation,
    })


@login_required
@tenant_required
def baglog_rack_detail(request, token):
    from django.urls import reverse
    from ..domain.inventory.baglog import rack_stock_rows, transfer_baglog_to_kumbung
    from ..forms.inventory.baglog import BaglogMoveToKumbungForm
    from ..qr_codes import rack_qr_data_uri

    if not feature_enabled(request.tenant, "baglog-stock"):
        return HttpResponseForbidden("Fitur Manajemen Baglog belum aktif untuk tenant ini.")
    rack = get_object_or_404(
        BaglogRack.objects.select_related("location"),
        tenant=request.tenant, qr_token=token, is_active=True,
    )
    rows = rack_stock_rows(request.tenant, rack)
    can_manage = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=request.tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR],
    ).exists()
    if request.method == "POST":
        if not can_manage:
            return HttpResponseForbidden("Peran Anda tidak dapat memindahkan stok baglog.")
        move_form = BaglogMoveToKumbungForm(
            request.POST, tenant=request.tenant, source_rack=rack, allocations=rows,
        )
        if move_form.is_valid():
            data = move_form.cleaned_data
            try:
                transfer_baglog_to_kumbung(
                    tenant=request.tenant, user=request.user,
                    allocation_id=data["allocation"].pk, source_rack_id=rack.pk,
                    target_rack_id=data["target_rack"].pk, good_count=data["good_count"],
                    reject_count=data["reject_count"],
                )
            except ValueError as error:
                move_form.add_error(None, str(error))
            else:
                messages.success(request, "Transfer ke Kumbung berhasil dicatat.")
                return redirect("baglog-rack-detail", token=rack.qr_token)
    else:
        move_form = BaglogMoveToKumbungForm(tenant=request.tenant, source_rack=rack, allocations=rows)
    rows = rack_stock_rows(request.tenant, rack)
    stock_total = sum(row["quantity"] for row in rows)
    has_kumbung_destination = move_form.fields["target_rack"].queryset.exists()
    rack_url = request.build_absolute_uri(reverse("baglog-rack-detail", args=[rack.qr_token]))
    return render(request, "tenancy/baglog/rack_detail.html", {
        "page_title": f"Rak {rack.code or rack.name}", "breadcrumbs": ["Produksi", "Manajemen Baglog", rack.code or rack.name],
        "rack": rack, "stock_rows": rows, "stock_total": stock_total,
        "rack_remaining_capacity": max(rack.capacity - stock_total, 0) if rack.capacity is not None else None,
        "can_manage": can_manage,
        "can_transfer_to_kumbung": (
            rack.location.kind == BaglogLocation.Kind.INCUBATION
            and can_manage and bool(rows) and has_kumbung_destination
        ),
        "move_form": move_form,
        "qr_data_uri": rack_qr_data_uri(rack_url),
    })
