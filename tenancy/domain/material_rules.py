"""Jalur impor lama; gunakan ``tenancy.domain.inventory.material_rules`` untuk kode baru."""

from .inventory.material_rules import (
    QUANTITY_PLACES,
    baglog_quantity_for_material,
)

__all__ = ['QUANTITY_PLACES', 'baglog_quantity_for_material']
