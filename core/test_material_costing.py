"""Tes angka tangan untuk biaya stok bahan (post_stock_change)."""
from decimal import Decimal
import unittest

from core.material_costing import post_stock_change


class MaterialCostingCoreTests(unittest.TestCase):
    def test_inbound_from_empty_stock_uses_actual_unit_cost(self):
        # Masuk 100 @ 1.000 dari stok nol: nilai 100.000, rata-rata 1.000.
        qty, value, average, snapshot = post_stock_change(0, 0, 100, Decimal("1000"))
        self.assertEqual(qty, Decimal("100"))
        self.assertEqual(value, Decimal("100000.00000000"))
        self.assertEqual(average, Decimal("1000"))
        self.assertEqual(snapshot, Decimal("1000"))

    def test_inbound_mixed_prices_recomputes_weighted_average(self):
        # 100 @ 1.000 lalu masuk 50 @ 2.000: nilai 200.000, rata-rata
        # tertimbang 200.000/150 = 1.333,33333333; snapshot biaya mutasi
        # tetap harga masuk aktual (2.000), bukan rata-rata baru.
        qty, value, average, snapshot = post_stock_change(
            100, Decimal("100000"), 50, Decimal("2000"),
        )
        self.assertEqual(qty, Decimal("150"))
        self.assertEqual(value, Decimal("200000.00000000"))
        self.assertEqual(average.quantize(Decimal("0.00000001")), Decimal("1333.33333333"))
        self.assertEqual(snapshot, Decimal("2000"))

    def test_outbound_uses_running_average_before_mutation(self):
        # Keluar 30 dari 100 @ 1.000: snapshot 1.000, sisa 70 bernilai 70.000.
        qty, value, average, snapshot = post_stock_change(100, Decimal("100000"), -30)
        self.assertEqual(qty, Decimal("70"))
        self.assertEqual(value, Decimal("70000.00000000"))
        self.assertEqual(average, Decimal("1000"))
        self.assertEqual(snapshot, Decimal("1000"))

    def test_outbound_average_is_quantized_to_eight_places(self):
        # 7 unit bernilai 10: rata-rata 10/7 = 1,428571428571...
        # snapshot dibulatkan ke 8 desimal (1,42857143) dan nilai sisa
        # dihitung dari snapshot tersebut.
        qty, value, average, snapshot = post_stock_change(7, Decimal("10"), -1)
        self.assertEqual(snapshot, Decimal("1.42857143"))
        self.assertEqual(qty, Decimal("6"))
        self.assertEqual(value, Decimal("8.57142857"))
        self.assertEqual(average.quantize(Decimal("0.00000001")), Decimal("1.42857143"))

    def test_stock_drained_exactly_leaves_zero_value_without_residue(self):
        # 5 unit bernilai 12,5 keluar semua: nilai harus nol persis,
        # tanpa residu pembulatan yang hilang.
        qty, value, average, snapshot = post_stock_change(5, Decimal("12.5"), -5)
        self.assertEqual(qty, Decimal("0"))
        self.assertEqual(value, Decimal("0"))
        self.assertEqual(average, Decimal("0"))
        self.assertEqual(snapshot, Decimal("2.5"))

    def test_fractional_quantity_and_cost(self):
        # Masuk 1,5 @ 333,33: nilai 499,995 dan rata-rata kembali ke 333,33.
        qty, value, average, snapshot = post_stock_change(0, 0, Decimal("1.5"), Decimal("333.33"))
        self.assertEqual(qty, Decimal("1.5"))
        self.assertEqual(value, Decimal("499.99500000"))
        self.assertEqual(average.quantize(Decimal("0.00000001")), Decimal("333.33000000"))
        self.assertEqual(snapshot, Decimal("333.33"))

    def test_outbound_beyond_stock_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Stok tidak cukup"):
            post_stock_change(2, Decimal("2000"), -3)

    def test_outbound_from_empty_stock_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Stok tidak cukup"):
            post_stock_change(0, 0, -1)

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "tidak boleh negatif"):
            post_stock_change(-1, 0, 5)
        with self.assertRaisesRegex(ValueError, "tidak boleh negatif"):
            post_stock_change(1, -1, 5)
        with self.assertRaisesRegex(ValueError, "lebih besar dari nol"):
            post_stock_change(1, 0, 0)
        with self.assertRaisesRegex(ValueError, "tidak boleh negatif"):
            post_stock_change(0, 0, 5, Decimal("-1"))

    def test_inputs_may_be_plain_numbers(self):
        # Pemanggil boleh mengirim int/str; fungsi mengonversi ke Decimal.
        qty, value, average, snapshot = post_stock_change("10", "10000", "-4", "250")
        self.assertEqual(qty, Decimal("6"))
        self.assertEqual(value, Decimal("6000.00000000"))
        self.assertEqual(snapshot, Decimal("1000"))


if __name__ == "__main__":
    unittest.main()