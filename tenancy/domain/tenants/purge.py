"""Ekspor dan ringkasan data yang akan ikut terhapus bersama tenant."""

from django.db import models


def _cascade_relations(model):
    """Relasi balik yang benar-benar ikut terhapus saat tenant dihapus."""
    for relation in model._meta.related_objects:
        if not (relation.one_to_many or relation.one_to_one):
            continue
        if relation.field.remote_field.on_delete is not models.CASCADE:
            continue
        yield relation


def tenant_cascade_counts(tenant):
    """Jumlah baris langsung per model yang terhubung ke tenant."""
    counts = {}
    for relation in _cascade_relations(type(tenant)):
        model = relation.related_model
        count = model._default_manager.filter(**{relation.field.name: tenant}).count()
        if count:
            counts[model._meta.label_lower] = count
    counts["tenancy.tenant"] = 1
    return dict(sorted(counts.items()))


def collect_tenant_object_pks(tenant):
    """Kumpulkan PK seluruh objek tenant lewat relasi CASCADE.

    Penelusuran dilakukan per model/PK agar tidak menahan seluruh objek di
    memori. Hasilnya dipakai untuk ekspor JSON sebelum penghapusan permanen.
    """
    grouped = {"tenancy.tenant": {tenant.pk}}
    queue = [(type(tenant), tenant.pk)]
    while queue:
        model, pk = queue.pop()
        for relation in _cascade_relations(model):
            related_model = relation.related_model
            field_name = relation.field.name
            pks = related_model._default_manager.filter(
                **{f"{field_name}__pk": pk},
            ).values_list("pk", flat=True)
            known = grouped.setdefault(related_model._meta.label_lower, set())
            for related_pk in pks.iterator():
                if related_pk not in known:
                    known.add(related_pk)
                    queue.append((related_model, related_pk))
    return grouped


def tenant_export_payload(tenant):
    """Payload JSON berisi seluruh objek tenant dan ringkasan jumlahnya."""
    from django.core import serializers

    grouped = collect_tenant_object_pks(tenant)
    objects = []
    for label in sorted(grouped):
        model = tenant._meta.apps.get_model(label)
        pks = grouped[label]
        if not pks:
            continue
        objects.extend(serializers.serialize("python", model._default_manager.filter(pk__in=pks)))
    return {
        "tenant": {"id": tenant.pk, "name": tenant.name, "slug": tenant.slug, "status": tenant.status},
        "counts": {label: len(pks) for label, pks in sorted(grouped.items()) if pks},
        "objects": objects,
    }


class TenantPurgeBlocked(Exception):
    """Penghapusan tidak aman karena relasi PROTECT membentuk siklus."""


def _deletion_order(grouped):
    """Urutkan model agar penghapus PROTECT berjalan sebelum targetnya."""
    edges = {}
    for label in grouped:
        model = _apps_get_model(label)
        if model is None:
            continue
        targets = set()
        for field in model._meta.concrete_fields:
            if not field.is_relation or not field.remote_field:
                continue
            if field.remote_field.on_delete is not models.PROTECT:
                continue
            target = field.related_model._meta.label_lower
            if target != label and target in grouped:
                targets.add(target)
        edges[label] = targets

    order = []
    state = {}

    def visit(label, path):
        current = state.get(label, 0)
        if current == 1:
            raise TenantPurgeBlocked("Relasi PROTECT membentuk siklus: " + " -> ".join(path + [label]) + ".")
        if current == 2:
            return
        state[label] = 1
        for target in sorted(edges.get(label, ())):
            visit(target, path + [label])
        state[label] = 2
        order.append(label)

    for label in sorted(grouped):
        visit(label, [])
    order.reverse()
    order = [label for label in order if label != "tenancy.tenant"]
    order.append("tenancy.tenant")
    return order


def _apps_get_model(label):
    from django.apps import apps

    return apps.get_model(label)


def _break_self_protect_links(grouped):
    """Kosongkan relasi PROTECT yang menunjuk ke objek dalam tenant sendiri.

    Contohnya `Account.parent`; tanpa ini, akun induk akan tertahan oleh
    anaknya sendiri saat tenant dihapus.
    """
    for label, pks in grouped.items():
        model = _apps_get_model(label)
        if model is None or not pks:
            continue
        for field in model._meta.concrete_fields:
            if not field.is_relation or not field.remote_field:
                continue
            if not field.null or field.many_to_many or field.one_to_one:
                continue
            if field.remote_field.on_delete is not models.PROTECT:
                continue
            if field.related_model is not model:
                continue
            model._default_manager.filter(pk__in=pks).update(**{field.name: None})


def purge_tenant_graph(tenant):
    """Hapus seluruh objek tenant dengan urutan yang menghormati PROTECT."""
    grouped = collect_tenant_object_pks(tenant)
    _break_self_protect_links(grouped)
    for label in _deletion_order(grouped):
        pks = grouped[label]
        if not pks:
            continue
        model = _apps_get_model(label)
        model._default_manager.filter(pk__in=pks).delete()
