"""Jalur impor lama; gunakan ``tenancy.domain.inventory.material_stock`` untuk kode baru."""

from .inventory.material_stock import (
    INBOUND_KINDS,
    OUTBOUND_KINDS,
    post_material_movement,
)

__all__ = ['INBOUND_KINDS', 'OUTBOUND_KINDS', 'post_material_movement']
