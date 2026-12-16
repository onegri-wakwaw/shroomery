"""Jalur impor lama; gunakan ``tenancy.forms.production.inoculation`` untuk kode baru."""

from .production.inoculation import (
    InoculationPresetForm,
    InoculationRunForm,
)

__all__ = ['InoculationPresetForm', 'InoculationRunForm']
