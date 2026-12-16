"""Jalur impor lama; gunakan ``tenancy.domain.production.logging`` untuk kode baru."""

from .production.logging import (
    MONEY_PLACES,
    create_baglog_logging,
)

__all__ = ['MONEY_PLACES', 'create_baglog_logging']
