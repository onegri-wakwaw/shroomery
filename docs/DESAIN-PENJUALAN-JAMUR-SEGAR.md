# Desain Panen dan Penjualan Jamur Segar — Miselium / Shroomery

Status: **DISETUJUI OWNER 2026-12-16.** Q1 (mekanisme A), Q2 (ber-flush,
diafkir bertahap), Q3 (M1 biaya produk), dan Q9 (tagihan langsung)
dikonfirmasi owner. Q4–Q8 dan Q10 memakai rekomendasi default dokumen dan
dapat ditolak saat review implementasi. Implementasi: PR-1 s.d. PR-3 (§10).

Dokumen terkait:

- [DESAIN-BIAYA-PRODUKSI.md](DESAIN-BIAYA-PRODUKSI.md) §8 (Fruiting dan
  Panen), §12 (Overhead fruiting), §13 (Late cost).
- [DESAIN-KEUANGAN.md](DESAIN-KEUANGAN.md) §5 (COA), §6 (aturan posting per
  sumber), §8 (tutup buku dan late cost).
- [CATATAN-INDUK.md](CATATAN-INDUK.md) — istilah domain (kumbung, lot, HPP).
- [ATURAN-UI-GLOBAL.md](ATURAN-UI-GLOBAL.md) — kerangka halaman, modal, toast.

## 0. Ringkasan keputusan

| Topik | Status | Keputusan |
|---|---|---|
| Mekanisme biaya baglog per panen | [KEPUTUSAN] Q1 | Opsi A — basis afkir (sesuai rumus §8.3) |
| Satu baglog boleh panen berulang (flush)? | [KEPUTUSAN] Q2 | Ya, ber-flush; afkir dicatat bertahap saat baglog pensiun |
| GL biaya fruiting per kg | [KEPUTUSAN] Q3 | M1 — biaya produk (kapitalisasi ke 1330) |
| Alur penjualan jamur v1 | [KEPUTUSAN] Q9 | Tagihan langsung (tanpa pesanan/reservasi) |
| Sumber harga jual | [DEFAULT] Q4 | Daftar harga per jenis (+opsional per pelanggan), override di tagihan |
| Akun persediaan jamur | [DEFAULT] Q5 | Pakai 1330 (rename + backfill) |
| Write-off busuk/afkir | [DEFAULT] Q7 | 6180 Beban Lain-lain |
| Paket fitur | [DEFAULT] Q6 | BASIC + PRO (grup `mushroom-sales` dengan anak `mushroom-harvest` dan `mushroom-invoice`) |
| Jurnal late cost (baglog & jamur) | Di luar cakupan | Mengikuti keputusan terpisah DESAIN-KEUANGAN §8 |

## 1. Tujuan dan ruang lingkup

### 1.1 Tujuan

Menutup gap "produksi berhenti di stok baglog/Kumbung" (DESAIN-BIAYA-
PRODUKSI §1.3): tenant dapat mencatat **panen jamur segar** dari rak kumbung,
menghitung **HPP panen per kg**, menjualnya dengan **COGS dan jurnal yang
benar**, serta melihat **margin per panen/lot/bulan**.

### 1.2 Di dalam ruang lingkup

1. Pool **overhead fruiting** bulanan (input, tutup bulan, tarif per kg).
2. Model **panen** (Harvest) + ledgeser rak untuk baglog yang diafkir saat
   panen.
3. **Penjualan jamur segar**: daftar harga, tagihan (invoice), pembayaran,
   snapshot COGS, jurnal piutang/pendapatan/HPP/kas.
4. Write-off jamur busuk dan afkir baglog akhir siklus.
5. Halaman + laporan margin; fitur katalog `mushroom-sales`.

### 1.3 Di luar ruang lingkup (follow-up eksplisit)

- **Jurnal late cost** (baglog maupun jamur) — menunggu keputusan sumber
  bill/cut-off di DESAIN-KEUANGAN §8; yang ada sekarang hanya subledger.
- **Laporan penilaian persediaan/WIP** umum (neraca persediaan per akun).
- **Portal pelanggan** (Fase 6) — tagihan jamur v1 tidak punya alur
  pesanan/reservasi; portal nanti bisa membangun di atas model ini.
- **Tenaga kerja fruiting otomatis dari HR** (Fase 5) — v1 input manual di
  pool.
- **Dokumen pembelian bahan fruiting** — §12.3 menginginkan bahan fruiting
  tercatat sebagai dokumen pembelian tapi langsung dibebankan; v1 cukup
  item pool manual. Butuh `Material.Kind` fruiting + post expense saat
  penerimaan (follow-up).
- Retur, diskon, dan void penjualan jamur (konsisten dengan penjualan baglog
  v1: tidak ada).

## 2. Kondisi saat ini dan gap

Sudah ada (terverifikasi di kode 2026-12-16):

- Ledger append-only stok per lot di rak: `BaglogRackStockMovement` (lokasi +
  rak, delta kuantitas, guard negatif/kapasitas di `BaglogRack.save`).
- Transfer Inkubasi → Kumbung (`move_baglog_to_rack`, `transfer_baglog_to_kumbung`)
  dengan jurnal WIP 1310 → 1320.
- Penjualan baglog lengkap: harga (`BaglogSalePrice`), pesanan
  (`BaglogOrder`/`OrderLine`), reservasi, tagihan (`BaglogInvoice`/`Line`
  dengan snapshot `unit_cost` + `cost_status`), late cost subledger
  (`BaglogLateCost`), pembayaran (`BaglogPayment`), jurnal
  piutang/pendapatan/HPP + kas via `finance/baglog_sales.py`.
- COA `4200 Penjualan Jamur Segar` dan `5200 HPP Jamur Segar` sudah ada di
  template; akun `1330 WIP Kumbung` dan `1340 Kendali Overhead Produksi`
  ter-mapping tapi **belum dipakai alur mana pun**.
- Modul overhead produksi: `ProductionOverheadPeriod` (draft/final),
  `ProductionOverheadItem` (kategori: sewa, utilitas, penyusutan, tenaga
  kerja, administrasi, lain-lain), alokasi ke Logging + tutup bulan dengan
  provisional/true-up.
- Kategori mesin `SPRAYER` sudah ada (`ProductionMachine.Category`).

Gap:

1. Tidak ada model panen sama sekali; tidak ada konsep kg jamur.
2. Overhead tidak punya cakupan (pool) fruiting.
3. Tidak ada mapping key jurnal untuk 4200/5200/1330.
4. Tidak ada alur penjualan jamur.

## 3. Konsep domain

- **Panen (Harvest)**: pencatatan hasil kumbung pada satu tanggal — kg jamur
  segar yang dipetik dari satu lot pada satu/beberapa rak, disertai jumlah
  **baglog yang diafkir** pada panen itu (lihat Q1/Q2).
- **Baglog diafkir**: baglog dikeluarkan dari rak (pensiun/kontres). Nilai
  bukunya keluar dari persediaan 1320.
- **Pool overhead fruiting**: biaya fruiting satu bulan (bahan fruiting,
  energi pompa/sprayer, sewa kumbung, tenaga kerja fruiting) yang dialokasikan
  **per kg panen** bulan itu (§8.2, §12.2 [KEPUTUSAN]).
- **HPP panen per kg**: biaya baglog terkonversi + porsi overhead fruiting
  (§8.3; dirapikan di §4.3 dokumen ini).
- **Persediaan jamur segar (1330)**: nilai panen yang sudah dipetik tapi
  belum terjual/busuk. Umurnya pendek (jamur segar); akun ini sekaligus
  menjawab sisa Fase 3 "penilaian persediaan/WIP kumbung" untuk konteks
  jamur.
- **COGS jamur**: diakui saat tagihan terbit (pola §8.5 penjualan baglog),
  snapshot per baris tagihan, tidak ditimpa.

## 4. Mekanisme biaya panen [inti]

### 4.1 Dari mana biaya baglog per panen — [KEPUTUSAN] Q1: opsi A

Tiga opsi konsisten dengan data yang ada:

| Opsi | Mekanisme | Plus | Minus |
|---|---|---|---|
| **A. Basis afkir [SARAN]** | Setiap panen mencatat `baglog_diafkir`. Biaya baglog yang dikonversi = `baglog_diafkir × HPP penuh per baglog` (snapshot `cost_per_baglog` alokasi lot). Panen berikutnya untuk baglog yang masih hidup tidak membawa biaya baglog lagi. | Persis rumus §8.3; tanpa estimasi; total biaya lot terkunci benar (tiap baglog costs-nya counted tepat sekali, saat pensiun); memakai ledger rak yang sudah ada. | Panen awal siklus terlihat "murah" (hanya overhead fruiting); margin per panen terdistorsi dalam siklus sampai baglog mulai diafkir. |
| B. Yield harapan per jenis | Parameter `expected_kg_per_baglog` per varietas; biaya baglog per kg = `HPP per baglog / expected_kg`; tiap panen mengonversi `kg × tarif` dan mengafkir baglog hanya saat habis tercapai. | Margin per panen lebih halus. | Butuh estimasi per varietas (beban owner); estimasi salah = biaya menyimpang; lebih banyak parameter. |
| C. Write-off akhir siklus | Biaya baglog tidak dialokasikan per panen; seluruh nilai buku lot dibebankan saat lot diakhiri (afkir massal) atau prorata ke panen bulan penutupan. | Paling sederhana secara eksekusi. | Margin per panen/mesin tidak bermakna selama siklus; lonjakan COGS di akhir. |

**Keputusan owner 2026-12-16: A untuk v1** (Q2 dikonfirmasi: satu baglog
ber-flush dan diafkir bertahap). Catatan distorsi diterima karena tujuan v1
adalah buku yang benar totalnya (total COGS = total nilai baglog yang pensiun
+ overhead fruiting), bukan margin mulus per panen. Migrasi ke B nanti mungkin
tanpa mengubah data (B memakai snapshot yang sama + parameter tambahan).

Apa pun opsi yang dipilih, **kg panen selalu dicatat per panen** (untuk
tarif overhead per kg §12.2 dan laporan yield).

### 4.2 Pool overhead fruiting

Perluasan modul overhead yang ada (DRY — aturan keras #9), bukan model baru:

1. `ProductionOverheadItem` mendapat kolom `scope`:
   - `baglog` (default; perilaku sekarang, alokasi ke Logging),
   - `fruiting` (pool baru).
2. Kategori baru untuk item fruiting: `FRUITING_MATERIAL` ("Bahan fruiting" —
   insektisida/pestisida/pupuk sesuai §8.1). Kategori yang ada (sewa,
   utilitas, tenaga kerja, lain-lain) tetap bisa dipakai untuk item fruiting
   (sewa kumbung, tenaga kerja fruiting, listrik pompa/sprayer).
3. Energi pompa/sprayer v1 = item manual di pool (tagihan listrik bagian
   fruiting diinput sebagai item). [SARAN] Pelacakan `MachineUsage` pompa/
   sprayer per jam fruiting adalah follow-up (butuh alur fruiting di ledger
   rak dulu).
4. Tutup bulan fruiting (memakai mekanisme periode draft/final yang ada):
   - `tarif fruiting per kg = total pool fruiting bulan itu / total kg panen
     bulan itu` (§8.2 [KEPUTUSAN]);
   - panen bulan itu menerima snapshot tarif; saat tarif final diketahui,
     selisih terhadap snapshot dicatat sebagai **baris true-up subledger**
     bertanda per panen (`HarvestCostAdjustment`, pola `BaglogLateCost`),
     snapshot `oh_per_kg` panen tidak ditimpa; jurnal GL untuk true-up
     mengikuti keputusan late cost terpisah (di luar cakupan).
5. Bulan tanpa panen: pool fruiting tetap dicatat; tarif tidak dihitung
   (pembagi nol) — item tetap siap untuk true-up bulan berikutnya [SARAN,
   konsisten §11.7].

### 4.3 Rumus HPP panen (penajaman §8.3)

```text
biaya_baglog_panen   = baglog_diafkir × HPP penuh per baglog (snapshot alokasi)
biaya_fruiting_panen = kg_panen × tarif_fruiting_per_kg (snapshot tutup bulan)
HPP panen total      = biaya_baglog_panen + biaya_fruiting_panen
HPP per kg           = HPP panen total / kg_panen
```

- `HPP penuh per baglog` = `cost_per_baglog` pada `InoculationAllocation`
  (sudah mencakup seed, source cost, shared material, machine overhead; true-up
  overhead mengikuti status finality logging sumber seperti mekanisme baglog).
- Panen tanpa baglog diafkir (Q2: baglog masih produktif) sah:
  `biaya_baglog_panen = 0`; HPP per kg hanya porsi fruiting.
- Pembagian 0 dikunci guard domain (aturan division guard yang baru
  dipasang): `kg_panen > 0` adalah constraint.

### 4.4 Dasar COGS tagihan jamur

[SARAN] **Rata-rata berjalan per lot** (filosofi yang sama dengan rata-rata
tertimbang material dan sterilisasi):

```text
avg_cost_per_kg lot = Σ HPP panen total lot / Σ kg panen lot   (setiap panen)
```

- Baris tagihan membekukan `unit_cost` = rata-rata berjalan saat tagihan
  terbit (snapshot, tidak ditimpa; pola `BaglogInvoiceLine.unit_cost`).
- Basis snapshot disimpan eksplisit pada baris: `cost_basis_kg` (Σ kg panen
  yang jadi dasar) dan `cost_basis_total` (Σ biaya efektif panen, termasuk
  true-up `HarvestCostAdjustment`). `unit_cost` divalidasi =
  `cost_basis_total / cost_basis_kg` (8 desimal); `cost_basis_kg > 0`.
- Basis yang dihitung saat tagihan terbit adalah panen lot yang **sudah
  tercatat** saat itu (`Harvest.created_at ≤ MushroomInvoice.created_at`).
  `create_mushroom_invoice` dan `create_harvest` sama-sama mengunci baris
  `Tenant`, jadi tidak ada celah race antara panen baru dan tagihan baru.
- True-up tarif fruiting berikutnya tidak mengubah snapshot: dihitung ulang
  dari basis yang sama dan dicatat sebagai `MushroomLateCost` bertanda
  (lihat §5.5; jurnal late cost belum ada, lihat §1.3).
- Alternatif per-panen (baris tagihan menaut `Harvest` spesifik) ditolak
  untuk v1: jamur dari satu lot tercampur di pasaran; penautan menambah
  kompleksitas tanpa manfaat nyata. [TERBUKA minor — bandingkan jika owner
  mau pelacakan per panen.]

### 4.5 Sumber harga jual — [TERBUKA] Q4 (§8.4 masih terbuka)

[SARAN] Cermin `BaglogSalePrice`: model `MushroomSalePrice`
(tenant + jenis jamur + pelanggan opsional + `price_per_kg` +
`effective_from`; riwayat immutable). Tagihan boleh meng-override harga per
baris (snapshot harga di baris). Panen menyimpan `harga_snapshot` opsional
untuk laporan margin sebelum ada penjualan.

## 5. Model data (usulan)

Semua model: `tenant` FK, immutable setelah dibuat (pola proyek), audit
middleware otomatis mencatat, `Decimal` untuk semua uang/berat.

### 5.1 `Harvest` (panen)

| Kolom | Tipe | Catatan |
|---|---|---|
| `allocation` | FK `InoculationAllocation` PROTECT | lot |
| `rack` | FK `BaglogRack` null | rak asal; null = panen dari lokasi kumbung tanpa rak spesifik [SARAN: wajib isi rak agar ledger konsisten] |
| `harvest_date` | Date | default hari ini |
| `quantity_kg` | Decimal(15,4) > 0 | kg panen |
| `baglogs_retired` | PositiveInteger ≥ 0 | baglog diafkir panen ini; ≤ saldo lot di rak tsb (cek ledger + `select_for_update`) |
| `baglog_cost_converted` | Decimal(19,4) | `baglogs_retired × cost_per_baglog` snapshot |
| `oh_per_kg` | Decimal(27,8) | snapshot tarif fruiting bulan panen |
| `harvest_cost_total` | Decimal(19,4) | baglog + fruiting |
| `cost_per_kg` | Decimal(27,8) | total / kg |
| `price_per_kg` | Decimal(15,2) null | snapshot harga (opsional, §4.5) |
| `note` | Char(240) | |
| `created_by/at` | | |

Efek samping atomik (satu `transaction.atomic`):

1. Kurangi saldo baglog di rak: `BaglogRackStockMovement` negatif sebesar
   `baglogs_retired` (append-only, guard negatif existing tetap berlaku);
   saldo lot rak harus mencukupi → jika tidak, tolak ("afkir melebihi saldo
   lot pada rak").
2. Perbarui rata-rata berjalan lot (`avg_cost_per_kg`, `total_cost_kg`,
   `total_kg`) — disimpan di model cache/ agregat lot [SARAN: tabel ringkas
   `LotHarvestSummary` agar query laporan murah; atau hitung agregat dari
   `Harvest` — pilih saat implementasi, keduanya benar].
3. Jurnal GL (tabel §6).

### 5.2 `MushroomSalePrice` — cermin `BaglogSalePrice` (§4.5).

### 5.3 `MushroomInvoice` + `MushroomInvoiceLine`

- `MushroomInvoice`: `customer` FK `TenantCustomer` (pembeli aktif, pola
  baglog), `invoice_number` `INV-JS-{tenant}-{yymmdd}-{seq:04d}`,
  `invoice_date`, `total`, immutable.
- `MushroomInvoiceLine`: `allocation` (lot, untuk jejak COGS), `variety`,
  `quantity_kg` Decimal(15,4) > 0, `unit_price` Decimal(15,2),
  `line_total`, `unit_cost` Decimal(27,8) (snapshot rata-rata berjalan lot),
  `cost_basis_kg` + `cost_basis_total` (basis panen yang dihitung saat
  tagihan terbit), `cost_total` Decimal(19,4) = `unit_cost × kg`
  (konsistensi divalidasi di `save()`, pola `BaglogInvoiceLine`), immutable.
- `cost_status` provisional/final ditambahkan (pola `BaglogInvoiceLine`):
  baris berstatus provisional selama ada panen pada basis snapshot yang bulan
  fruiting-nya belum final. Basis snapshot = panen lot yang sudah tercatat
  saat tagihan terbit (`Harvest.created_at ≤ MushroomInvoice.created_at`),
  sehingga true-up berikutnya dapat dihitung tanpa mengubah snapshot baris.
  Keputusan owner Q4/Q9 tetap berlaku; `cost_status` hanya selaras dengan
  penjualan baglog agar late cost punya status yang sama.

### 5.4 `MushroomPayment` — cermin `BaglogPayment` (tanggal, jumlah,
referensi, catatan; immutable).

### 5.5 `MushroomLateCost` — cermin `BaglogLateCost` (per baris tagihan,
jumlah bertanda non-nol, `unit_cost_before/after`, periode overhead fruiting;
immutable). Dipakai true-up tarif fruiting pada baris tagihan yang terbit
sebelum tarif final (§4.2). **Fase PR2 — sudah diimplementasikan.** True-up
pada level panen sendiri sudah ditangani `HarvestCostAdjustment` (PR-1).
Perhitungan: `harga_final = (Σ biaya basis + Σ true-up) / Σ kg basis`;
selisih terhadap snapshot baris dicatat per baris sebagai late cost bertanda
(positif/negatif) tanpa mengubah snapshot.

### 5.6 Write-off

`MushroomWriteOff` [SARAN]: tanggal, lot, `rack` (untuk afkir baglog),
`quantity_kg` (jamur busuk) atau `quantity_baglog` (afkir akhir siklus),
kategori (`spoiled` | `baglog_retired`), nilai buku yang dikeluarkan
(snapshot rata-rata berjalan), created_by. Immutable.
Efek: kurangi 1330 (jamur) atau kurangi ledger rak + 1320 (afkir baglog
akhir siklus tanpa panen) + jurnal §6.

### 5.7 Finance

- Mapping key baru (pola `MAPPING_TEMPLATE` + migrasi backfill seperti
  `finance/0006`):
  - `SALES_REVENUE_MUSHROOM` → 4200
  - `COGS_MUSHROOM` → 5200
  - `MUSHROOM_INVENTORY` → 1330
  - `OVERHEAD_CONTROL` → 1340 (sudah ada; dipakai alur fruiting)
  - `WRITE_OFF_EXPENSE` → 6180 (baru di PR-2; backfill tenant lama lewat
    migrasi `finance/0008`)
- `COA_TEMPLATE`/nama akun 1330: [TERBUKA] Q5 — rename "WIP Kumbung" →
  "Persediaan Jamur Segar" + backfill nama untuk tenant lama (rename tidak
  mengubah kode/saldo; aman). Rekomendasi: ya, karena 1330 sekarang
  specifically persediaan jamur.
- Fitur katalog (`seed_catalog`): `("mushroom-sales", "Jamur Segar", False,
  False, 41, None)`, `("mushroom-harvest", "Panen", False, False, 42,
  "mushroom-sales")`, dan `("mushroom-invoice", "Penjualan Jamur Segar",
  False, False, 43, "mushroom-sales")`; paket BASIC + PRO (Premium otomatis
  semua). Catatan implementasi: sidebar hanya mendukung dua tingkat (fitur
  induk + anak), sehingga `mushroom-sales` menjadi modul induk "Jamur Segar"
  dan `mushroom-harvest` + `mushroom-invoice` anaknya — bukan anak dari
  `sales`. `mushroom-sales` tidak punya `route_map` sendiri (induk hanya
  grup). Menu tetap dibangun dari tabel `Feature` + `route_map`, tanpa menu
  hardcoded.

## 6. Posting dan akun (GL opsi M1 — [KEPUTUSAN] Q3)

| Peristiwa | Debit | Kredit | Catatan |
|---|---|---|---|
| Panen (baglog diafkir B, kg H, oh/kg O) | 1330 sebesar `B×hpp + H×O` | 1320 sebesar `B×hpp`; 1340 sebesar `H×O` | `source_key=mushroom_harvest:{id}`; HPP per baglog snapshot alokasi |
| Tagihan jamur terbit | 1200 Piutang (atau 1100 bila tunai [SARAN: selalu 1200; kas via pembayaran]) | 4200 sebesar total | `source_key=mushroom_invoice:{id}` |
| COGS tagihan | 5200 sebesar Σ `cost_total` baris | 1330 | satu jurnal dengan pendapatan (pola tagihan baglog) |
| Pembayaran | 1100 Kas | 1200 Piutang | `source_key=mushroom_payment:{id}` |
| Write-off jamur busuk | 6180 Beban Lain-lain | 1330 | nilai buku snapshot |
| Afkir baglog akhir siklus (tanpa panen) | 6180 Beban Lain-lain | 1320 | nilai buku = saldo ledger × `cost_per_baglog` |

Status jurnal mengikuti aturan umum: dibuat owner → POSTED; peran lain →
DRAFT menunggu owner (`_is_owner` + `require_owner` yang sudah disatukan).

Ledger tetap benar tanpa write-off khusus: saldo 1330 = nilai panen belum
terjual; saldo 1340 = overhead fruiting terkapitalisasi belum terjual;
saldo 1320 = baglog siap jual/inkubasi-kumbung yang belum afkir/terjual.

**Mengapa M1 (biaya produk) dan bukan M2 (overhead fruiting sebagai beban
periode)?** §8.3 menghitung HPP panen **termasuk** overhead fruiting, dan
§12.2 mengalokasikannya per kg panen — itu definisi biaya produk. M2
(overhead fruiting langsung beban; COGS hanya porsi baglog) lebih sempit
maknanya dengan §12.3 "bahan fruiting langsung beban", tetapi membuat margin
GL tidak sama dengan margin manajerial (§8.4) dan membiarkan 1340 menganggur.
Ketegangan §12.3 dibaca sebagai: bahan fruiting **tidak menambah stok bahan**
(tetap benar di M1 — pembelian tidak masuk persediaan material; nilai fruiting
baru masuk pembukuan lewat alokasi panen ke kg yang sudah dipetik).
**Keputusan owner 2026-12-16: M1** (Q3).

**Catatan arus kas pool (dependensi jujur):** item pool (sewa, listrik, upah
fruiting) hari ini belum memiliki jurnal pengakuan beban kas di GL — pool
baglog pun baru mengalir ke P&L lewat COGS saat stok terjual. Untuk jamur
(M1) biaya fruiting mengalir 1340 → 1330 → 5200 saat terjual, konsisten
dengan pola baglog. Pengakuan beban kas pool (Dr beban / Cr kas-utang) adalah
keputusan keuangan umum terpisah (kandidat follow-up setelah modul kas/pembelian
umum ada) dan **tidak** dibalik-didiamkan oleh dokumen ini.

## 7. UI dan navigasi (patuh ATURAN-UI-GLOBAL)

- **Menu**: grup "Jamur Segar" (fitur `mushroom-sales`) berisi item **Panen**
  (`mushroom-harvest`) dan **Penjualan Jamur Segar** (`mushroom-invoice`);
  keduanya anak dari `mushroom-sales` karena sidebar hanya mendukung dua
  tingkat. Menu tetap dibangun dari tabel `Feature` + `route_map`, tanpa menu
  hardcoded.
- **Halaman Panen** (kerangka tiga baris):
  1. Metrik: kg panen bulan ini, baglog diafkir, tarif fruiting per kg
     (snapshot bulan berjalan), rata-rata HPP/kg.
  2. Aksi/filter: tombol "Catat Panen" (modal form 900px), filter bulan/lot/
     rak (GET).
  3. Data: tabel panen (tanggal, lot+jenis, rak, kg, baglog diafkir, HPP/kg,
     harga snapshot, margin estimasi).
- **Form panen (modal)**: pemilih lot (dropdown rak kumbung berisi lot +
  saldo, `select_for_update` saat simpan), rak, tanggal, kg (`AngkaInput`
  4 desimal), baglog diafkir (integer, guard ≤ saldo), catatan. Error
  validasi = tooltip persisten dekat field; hasil = toast global.
- **Halaman Penjualan Jamur** (cermin halaman penjualan baglog) di
  `/production/mushroom/sales/`: metrik (stok, nilai persediaan, piutang,
  pendapatan/HPP/margin/write-off bulan terpilih), tabel stok per lot,
  tabel tagihan (total, HPP awal, late cost, margin, dibayar, sisa),
  daftar harga, write-off, dan rekap bulanan. Data halaman dikelompokkan
  ke tab aksesibel (Tagihan, Stok per Lot, Harga, Write-off, Rekap Bulanan)
  sesuai ATURAN-UI-GLOBAL §4; semua aksi memakai modal 900 px.
- **Filter bulan (GET)** di halaman penjualan: `?month=YYYY-MM` memilih
  bulan untuk kartu ringkasan dan menyorot baris rekap; tombol "Bulan
  berjalan" mengembalikan ke bulan sekarang.
- **Dashboard**: kartu "Jamur Segar" (kg panen bulan ini, stok jamur,
  pendapatan bulan ini) + tautan Panen/Penjualan, hanya saat fitur
  `mushroom-sales` aktif.
- **Overhead**: halaman `/production/overhead/` mendapat **tab** "Pool
  Baglog" / "Pool Fruiting" (tabel terkait dalam satu halaman → tab, §4
  ATURAN-UI-GLOBAL); form item + tutup bulan mengikuti mekanisme yang ada.
- Semua form POST pasca-login di modal; tidak ada `alert/confirm/prompt`;
  angka lewat `data-angka` + `window.Angka`.

## 8. Laporan

- **Margin per panen** (kolom di halaman panen): harga snapshot − HPP/kg.
- **Margin per tagihan**: pendapatan − COGS baris (kolom di halaman
  penjualan, cermin halaman baglog).
- **Rekap bulanan**: kg panen, tarif fruiting, HPP/kg rata-rata, kg terjual,
  pendapatan, COGS, margin, dan write-off — tab "Rekap Bulanan" di halaman
  penjualan (bukan halaman baru), 12 bulan terakhir, bulan tanpa aktivitas
  dilewati. [SUDAH — PR-3]
- Neraca/laba rugi GL memakai jurnal yang ada (tidak ada laporan khusus).

## 9. Rencana tes (angka tangan — aturan keras #3)

1. Panen: lot 100 baglog `cost_per_baglog` 1.000; panen 50 kg, afkir 10
   baglog, oh/kg 500 → `biaya_baglog` 10.000; `biaya_fruiting` 25.000;
   HPP/kg 700; avg lot 700; ledger rak turun 10; jurnal Dr 1330 35.000 /
   Cr 1320 10.000 / Cr 1340 25.000.
2. Panen kedua tanpa afkir: HPP/kg hanya fruiting; avg lot tercampur benar.
3. Tutup pool fruiting: pool 1.000.000, kg panen bulan itu 2.000 → tarif
   500; true-up saat pool final berubah → baris `MushroomLateCost` bertanda
   benar (positif/negatif), snapshot awal tidak berubah.
4. Tagihan: 12 kg × 25.000/kg = 300.000; `unit_cost` snapshot avg lot
   (700/kg); `cost_total` = 12 × 700 = 8.400; jurnal `Dr 1200 300.000 /
   Cr 4200 300.000 / Dr 5200 8.400 / Cr 1330 8.400` seimbang; pembayaran
   100.000 → `Dr 1100 / Cr 1200`, sisa tagihan 200.000.
5. Write-off busuk 3 kg: nilai buku 3 × 700 = 2.100; jurnal `Dr 6180 /
   Cr 1330`; saldo 1330 turun tepat (35.000 − 8.400 − 2.100 = 24.500).
6. Afkir baglog akhir siklus: 20 baglog × 1.000 = 20.000 keluar dari 1320 →
   `Dr 6180 / Cr 1320`; saldo rak lot turun 20.
7. Guard: afkir > saldo rak ditolak; kg ≤ 0 ditolak; harga negatif ditolak;
   edit/hapus panen-tagihan-pembayaran ditolak (immutable).
8. Lintas tenant: lot/rak/harga/tagihan tenant B tidak terlihat/dipakai
   tenant A (tes per endpoint + layanan).
9. Idempotensi jurnal: retry posting dokumen yang sama tidak menduplikasi
   (`source_key`).
10. Integrasi auto-ledger: tenant dengan finance aktif tapi belum pernah
    buka halaman keuangan → panen/tagihan tetap menjurnal (ensure_ledger).
11. Konsistensi neraca: setelah serangkaian operasi, Σ1330 = nilai panen
    belum terjual; Σ1340 = fruiting terkapitalisasi belum terjual. Catatan:
    jurnal true-up/late cost belum ada (di luar cakupan §1.3), jadi saldo GL
    1330 mencerminkan biaya panen provisional; nilai manajerial memakai biaya
    efektif.
12. Rekap bulanan (PR-3): bulan panen 50 kg → tarif fruiting 500/kg,
    HPP/kg 700, kg terjual 12, pendapatan 300.000, HPP 8.400, margin
    291.600; setelah pool final (700/kg) HPP/kg 900 dan late cost 2.400
    sehingga HPP 10.800 dan margin 289.200. Bulan tanpa aktivitas
    dilewati; rekap tenant lain tidak muncul di tenant A.

## 10. Rencana implementasi bertahap

| PR | Isi | Keluaran |
|---|---|---|
| PR-1 | Scope pool fruiting (model+input+tutup bulan+tarif/kg+true-up subledger), model `Harvest` + ledgeser afkir + jurnal panen, guard & tes 1–3, 7–8 | Panen tercatat benar di GL & laporan |
| PR-2 | `MushroomSalePrice`, tagihan+pembayaran+write-off+jurnal COGS, `MushroomLateCost`, halaman penjualan, tes 4–6, 9–11 | Penjualan jamur end-to-end |
| PR-3 | Katalog fitur + menu + halaman panen/penjualan + tab overhead + rekap bulanan + dokumen (STATUS/CATATAN/ROADMAP) | Fitur ter-gating & ter-navigasi |

Setiap PR: suite hijau (PostgreSQL lokal + PostgreSQL CI), STATUS.md
diperbarui.

Status: PR-1 selesai (PR #18), PR-2 selesai (harga, tagihan, pembayaran,
write-off, late cost, jurnal, halaman penjualan + 39 tes), PR-3 selesai
(rekap bulanan sebagai tab, filter bulan, kartu Jamur Segar di dashboard,
katalog fitur final + 7 tes). Sisa yang sengaja ditunda: jurnal late
cost/true-up fruiting (§1.3).

## 11. Keputusan owner (2026-12-16)

Dikonfirmasi owner: Q1, Q2, Q3, Q9. Sisanya memakai rekomendasi default dan
dapat ditolak saat review implementasi.

| # | Pertanyaan | Status |
|---|---|---|
| Q1 | Mekanisme biaya baglog per panen: A (basis afkir), B (yield harapan per jenis), atau C (write-off akhir siklus)? | **A [KEPUTUSAN]** (§4.1) |
| Q2 | Satu baglog memanen berulang (ber-flush) lalu diafkir, atau satu baglog = satu kali panen? | **Ber-flush, diafkir bertahap [KEPUTUSAN]** |
| Q3 | GL: M1 (overhead fruiting = biaya produk, via 1340→1330→5200) atau M2 (beban periode)? | **M1 [KEPUTUSAN]** (§6) |
| Q4 | Sumber harga jual: daftar harga per jenis (+per pelanggan) + override tagihan? | **Ya [DEFAULT]** (§4.5) |
| Q5 | Rename akun 1330 "WIP Kumbung" → "Persediaan Jamur Segar" + backfill nama? | **Ya [DEFAULT]** (§5.7) |
| Q6 | Paket: `mushroom-sales` di BASIC + PRO? | **Ya [DEFAULT]** (§5.7); grup "Jamur Segar" dengan anak Panen + Penjualan |
| Q7 | Write-off memakai 6180 Beban Lain-lain (tanpa akun baru)? | **Ya [DEFAULT]** (§6) |
| Q8 | Panen wajib menaut rak (ledger konsisten) atau boleh kosong? | **Wajib rak [DEFAULT]** (§5.1) |
| Q9 | Tagihan jamur v1 tanpa alur pesanan/reservasi (tagihan langsung)? | **Ya [KEPUTUSAN]** (§1.2) |
| Q10 | Presisi kg: 4 desimal (gram) mengikuti material? | **Ya [DEFAULT]** |

## 12. Referensi kode

- `tenancy/models.py`: `InoculationAllocation` (1349), `BaglogRack` (1434),
  `BaglogRackStockMovement` (1493), `BaglogSalePrice` (1555),
  `BaglogInvoice`/`Line` (1728/1754), `BaglogLateCost` (1798),
  `BaglogPayment` (1834), `ProductionOverheadPeriod`/`Item` (2012/2061),
  `ProductionMachine.Category` (993).
- `tenancy/domain/inventory/baglog.py`: `move_baglog_to_rack`,
  `transfer_baglog_to_kumbung`, `baglog_readiness`.
- `tenancy/domain/production/overhead.py`: tutup bulan + alokasi (pola true-up).
- `tenancy/domain/sales/baglog_orders.py` + `baglog_costs.py`: alur tagihan/
  pembayaran/late cost + metrik.
- `finance/api.py` + `finance/baglog_sales.py`: pola posting dokumen sumber
  (`_ledger_gate`, `_ledger_date_with_note`, `source_key` idempoten).
- `finance/services.py`: `MAPPING_TEMPLATE`, `COA_TEMPLATE`, `initialize_tenant`.
- PR-2: `tenancy/domain/sales/mushroom_sales.py` (harga, basis biaya lot,
  stok, tagihan, pembayaran, write-off, late cost),
  `tenancy/forms/sales/mushroom.py`, `tenancy/view_modules/mushroom_sales.py`,
  `tenancy/templates/tenancy/mushroom/sales.html`,
  `finance/mushroom_sales.py` (jurnal tagihan/pembayaran/write-off),
  `tenancy/tests/test_mushroom_sales.py` (39 tes), migrasi `tenancy/0059` +
  `finance/0008`.