"""Tes helper validasi kontekstual yang digunakan bersama form tenant."""

from django import forms
from django.test import SimpleTestCase

from ..forms.validation import ContextualValidationMixin, validation_message


class ContextualValidationTests(SimpleTestCase):
    def test_validation_message_formats_operational_context(self):
        self.assertEqual(
            validation_message(
                "quantity.exceeds_capacity", total=450,
                equipment="Steamer", capacity=400, unit="baglog",
            ),
            "Total muatan 450 melebihi kapasitas Steamer 400 baglog.",
        )

    def test_unknown_message_or_missing_context_fails_fast(self):
        with self.assertRaisesMessage(ValueError, "Kode pesan validasi tidak dikenal"):
            validation_message("unknown.code")
        with self.assertRaisesMessage(ValueError, "Konteks pesan validasi"):
            validation_message("quantity.exceeds_available", available=10)

    def test_mixin_adds_contextual_message_to_field_or_form_errors(self):
        class ExampleForm(ContextualValidationMixin, forms.Form):
            quantity = forms.IntegerField()

            def clean(self):
                cleaned = super().clean()
                self.add_context_error(
                    "quantity", "quantity.exceeds_available", available=3, unit="baglog",
                )
                self.add_context_error(
                    None, "rows.minimum", item="satu bahan", context="untuk batch",
                )
                return cleaned

        form = ExampleForm(data={"quantity": "4"})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["quantity"], ["Jumlah melebihi sisa 3 baglog."])
        self.assertEqual(form.non_field_errors(), ["Tambahkan minimal satu bahan untuk batch."])
