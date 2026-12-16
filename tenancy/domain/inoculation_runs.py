"""Jalur impor lama; gunakan ``tenancy.domain.production.inoculation`` untuk kode baru."""

from .production.inoculation import (
    MONEY_PLACES,
    create_inoculation_run,
)

__all__ = ['MONEY_PLACES', 'create_inoculation_run']
