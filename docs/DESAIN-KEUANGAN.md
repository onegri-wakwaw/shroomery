# Desain Modul Keuangan — Miselium / Shroomery

> **Status: fondasi, UI inti, integrasi pembelian bahan, saldo awal bahan,
> pemakaian bahan, transfer baglog ke persediaan siap jual, jurnal penjualan
> dan pembayaran baglog, pelunasan utang pembelian bahan, serta perolehan
> mesin sebagai aset tetap sudah diimplementasikan; register/kartu aset,
> penyusutan otomatis, jurnal late cost, dan dokumen sumber lain belum.**
> Dokumen ini mengunci arah arsitektur keuangan. Kode dan tes tetap menjadi
> acuan.

Dibuat: **2026-12-02**
Diperbarui: **2026-12-04**
Status: **COA, jurnal, saldo awal, laporan inti, integrasi pembelian tunai/kredit, saldo awal bahan, pelunasan utang pembelian, pemakaian bahan ke WIP, transfer baglog ke persediaan siap jual, jurnal penjualan dan pembayaran baglog, serta perolehan mesin sebagai aset tetap sudah ada. Dashboard laporan disederhanakan menjadi tiga laporan utama dan buku besar sebagai rincian. Register/kartu aset, penyusutan otomatis, jurnal late cost, overhead, upah, dan bulan/tahun cutover per tenant belum**
Dokumen acuan: `docs/CATATAN-INDUK.md`, `docs/DESAIN-BIAYA-PRODUKSI.md`

Label yang dipakai:

- **[KEPUTUSAN]** — sudah disetujui pemilik.
- **[SARAN]** — usulan teknis, perlu konfirmasi sebelum dijadikan kode.
- **[TERBUKA]** — masih menunggu keputusan atau perlu diputuskan saat implementasi.
- **[ILUSTRASI]** — angka contoh, bukan data nyata.

---

## 0. Ringkasan keputusan

| No | Area | Arah | Status |
|---|---|---|---|
| 1 | Dasar pencatatan | Double-entry: setiap jurnal seimbang debit dan kredit | [KEPUTUSAN] |
| 2 | Pusat transaksi | Modul keuangan menjadi pusat jurnal dan laporan formal | [KEPUTUSAN] |
| 3 | Sumber data | Modul lain mengirim event/dokumen sumber, bukan menulis jurnal langsung | [KEPUTUSAN] |
| 4 | Akuntansi biaya | HPP per lot dan alokasi overhead tetap menjadi subledger biaya | [SARAN] |
| 5 | Overhead produksi | Input biaya pindah ke keuangan; periode overhead menjadi alokasi | [KEPUTUSAN] |
| 6 | Jurnal posted | Tidak dapat diedit/dihapus; koreksi memakai jurnal pembalik | [SARAN] |
| 7 | Periode | Tutup buku mengunci periode; jurnal terlambat masuk periode terbuka | [SARAN] |
| 8 | COA | Template COA per tenant, dapat disesuaikan sebelum dipakai | [SARAN] |
| 9 | Aset | Register aset dan penyusutan bulanan menghasilkan jurnal | [SARAN] |
| 10 | Batas aplikasi | App `finance/` terpisah dari `tenancy/` | [KEPUTUSAN] |
| 11 | Basis akuntansi | Akrual; pendapatan/beban diakui saat dokumen, bukan saat kas | [SARAN] |
| 12 | Tahun fiskal | Januari–Desember, dengan tutup tahun dan laba ditahan | [KEPUTUSAN] |
| 13 | Penyerapan overhead | Full absorption: overhead produksi masuk persediaan/COGS | [KEPUTUSAN] |
| 14 | Cost center | Ditentukan per baris bill, bukan per tenant | [KEPUTUSAN] |
| 15 | Penyusutan | Garis lurus, mulai bulan berikutnya setelah perolehan | [KEPUTUSAN] |
| 16 | COGS penjualan PR #7 | Snapshot HPP sudah masuk `master`; jurnal penjualan menyusul setelah fondasi finance | [KEPUTUSAN] |
| 17 | Cutover | Sekali pada akhir bulan yang dipilih; bukan setiap akhir bulan | [KEPUTUSAN] |
| 18 | Bulan/tahun cutover | Belum ditetapkan per tenant | [TERBUKA] |
| 19 | Jurnal late cost baglog | Arah akun pada §6.2 masih skenario; basis tagihan, nilai negatif, alokasi stok belum terjual, periode akuntansi, dan transisi tenant belum disetujui | [TERBUKA] |

Double-entry, finance sebagai pusat, app `finance/` terpisah, full absorption,
cost center per baris, penyusutan bulan berikutnya, urutan PR #7, tahun
fiskal Januari–Desember, dan cutover sekali di akhir bulan sudah disetujui.
Basis akrual dan rincian fondasi lain masih rancangan sampai dikonfirmasi saat
implementasi; bulan/tahun cutover per tenant belum ditetapkan.

---

## 1. Tujuan dan ruang lingkup

### 1.1 Tujuan

1. Menyediakan satu sumber kebenaran untuk transaksi keuangan tenant.
2. Menghubungkan pembelian bahan, biaya overhead, penjualan baglog, aset,
   dan nanti payroll ke jurnal yang seimbang.
3. Menghasilkan buku besar, neraca saldo, laba rugi, dan neraca dari jurnal
   yang sama, bukan angka rekap terpisah.
4. Menjaga jejak audit: dokumen sumber, jurnal, pengguna, waktu, dan periode.
5. Menjaga agar HPP per lot dan laporan keuangan dapat direkonsiliasi.

### 1.2 Inti v1 yang disederhanakan

Tujuan v1 adalah buku besar yang dapat dipercaya dengan UI laporan ringkas,
bukan menyalin seluruh cakupan ERP akuntansi umum.

- Fondasi tetap wajib: COA per tenant, jurnal double-entry, periode,
  idempotensi sumber, audit, isolasi tenant, dan jurnal posted yang tidak diedit.
- Laporan yang ditonjolkan: **Laba Rugi**, **Neraca**, dan **Neraca Saldo**.
- **Buku Besar** tetap tersedia untuk menelusuri saldo ke baris jurnal dan
  dokumen sumber, tetapi ditempatkan sebagai rincian.
- Saldo awal cutover, jurnal umum, dan integrasi dokumen sumber yang sudah
  berjalan tetap dipertahankan; penyederhanaan tidak menghapus data atau alur.
- HPP per lot tetap laporan operasional terpisah. Laporan keuangan hanya
  mencerminkan jurnal yang sudah diposting dan integrasi yang telah tersedia.

### 1.3 Ditunda dari cakupan awal

Bangun kemampuan ini hanya setelah sumber data dan kebijakan postingnya siap:

- Laporan arus kas.
- Aging/piutang dan utang berbasis invoice serta alokasi pembayaran yang
  menyeluruh; saldo akun kontrol bukan pengganti laporan aging.
- Input bill/biaya overhead terpadu dan jurnal overhead produksi.
- Jurnal late cost setelah kebijakan stok terjual/belum terjual dan periode
  disepakati.
- Register/kartu aset serta penyusutan otomatis.
- Payroll, pajak, multi-currency, budgeting, rekonsiliasi bank otomatis,
  approval berjenjang, dan portal laporan pelanggan.

Fitur atau integrasi parsial yang telah ada tidak perlu dihapus; cukup jangan
menampilkan/mengklaim laporan lanjutan sampai cakupan datanya benar-benar
lengkap.

### 1.4 Kondisi saat ini dan gap

| Area | Kondisi saat ini | Gap |
|---|---|---|
| Pembelian bahan | Purchase, penerimaan, stok rata-rata bergerak, pilihan tunai/kredit, dan pelunasan utang sudah ada | Retur dan backfill pembelian lama belum |
| Saldo awal bahan | Input material manual, impor Excel, dan formulir mutasi `opening` membuat jurnal persediaan lawan ekuitas saldo awal bila keuangan sudah siap | Backfill stok lama yang dibuat sebelum `FinanceSetting` belum otomatis |
| Pemakaian bahan | Mutasi stok, biaya per lot, dan jurnal WIP/persediaan sudah ada | Pemakaian otomatis mengikuti biaya rata-rata; penyesuaian keluar bukan pemakaian produksi |
| Transfer baglog | WIP lot dipindah ke persediaan siap jual saat transfer ke Kumbung; jurnal `1320`/`1310` sudah ada | Baru biaya bahan; mesin, tenaga kerja, dan overhead umum belum masuk WIP |
| Overhead produksi | `ProductionOverheadPeriod` dan item masih diinput manual | Biaya tidak berasal dari transaksi keuangan; rawan input ganda |
| Penjualan baglog | Invoice, pembayaran, snapshot HPP, serta jurnal piutang/pendapatan/COGS dan kas sudah ada | Jurnal late cost dan alokasi pembayaran ke beberapa tagihan belum |
| HR/payroll | Belum ada model HR di kode saat ini | Sumber upah belum ada; integrasi menyusul |
| Aset | Master mesin punya tanggal/harga perolehan, umur ekonomis, dan pilihan tunai/kredit; perolehan mesin otomatis menjadi jurnal aset tetap lawan kas/utang usaha | Belum ada register/kartu aset dan jurnal penyusutan otomatis |
| Laporan | Laporan HPP per lot sudah ada; buku besar, neraca saldo, laba rugi, dan neraca finance sudah ada | Arus kas, aging, dan kartu aset belum |
| COA | 38 akun, mapping, tahun fiskal, periode, jurnal, saldo awal, dan laporan inti sudah ada di `finance/` | Integrasi dokumen sumber lain, register aset, dan penyusutan belum |

Catatan: snapshot HPP penjualan (PR #7) sudah masuk `master`, menyusul jurnal
piutang/pendapatan/COGS yang dibuat saat tagihan terbit.

Implementasi fondasi backend dimulai 2026-12-02 (migrasi
`finance/0001_initial`): COA, mapping, jurnal double-entry, pembalik, kunci
periode, nomor dokumen, dan audit append-only. Langkah berikutnya menambahkan
`finance/0002` untuk saldo awal, laporan buku besar/neraca saldo/laba rugi/neraca,
dan UI COA/jurnal/saldo awal/laporan di `/finance/`. Migrasi `tenancy/0048`
menambah pilihan tunai/kredit pembelian dan `finance/0003` menambah tipe jurnal
`material_usage`. Migrasi `tenancy/0055` dan `finance/0006` menambah pilihan
pembayaran perolehan mesin serta mapping aset tetap dan ekuitas saldo awal.
Integrasi pembelian, saldo awal bahan, pemakaian bahan, transfer baglog,
jurnal penjualan/pembayaran baglog, dan perolehan mesin sudah jalan; register
aset, penyusutan otomatis, dan jurnal late cost masih terbuka.

---

## 2. Prinsip arsitektur

### 2.1 Finance adalah buku besar, bukan tempat menghitung HPP

Modul keuangan menyimpan transaksi finansial dan menghasilkan laporan formal.
Perhitungan HPP per lot, alokasi overhead per baglog, dan nilai persediaan
tetap menjadi **subledger biaya**. Setiap posting subledger menghasilkan jurnal
ke buku besar, sehingga angka HPP dan laporan keuangan dapat direkonsiliasi.

| Lapisan | Menjawab pertanyaan | Sumber kebenaran |
|---|---|---|
| Buku besar (GL) | Berapa saldo kas, utang, pendapatan, beban? | Saldo akun dari jurnal posted |
| Subledger biaya | Berapa HPP lot ini, berapa nilai persediaan baglog? | Kuantitas dan biaya per lot |
| Rekonsiliasi | Apakah nilai subledger sama dengan akun kontrol? | Selisih harus nol atau dijelaskan |

### 2.2 Arah dependensi

```text
modul sumber (material, produksi, penjualan, HR)
        |
        | event/dokumen sumber
        v
finance.api  ->  jurnal, buku besar, laporan
        ^
        |
finance hanya bergantung pada tenant/user inti
```

- Modul sumber tidak menulis tabel jurnal langsung.
- Finance tidak mengimpor modul sumber; finance menerima snapshot nilai dan
  metadata dokumen sumber.
- Gunakan pemanggilan eksplisit dari service/transaksi, bukan signal Django.
  Signal mudah terpicu berkali-kali dan sulit dilacak.
- Jika fitur finance belum aktif, modul sumber berjalan seperti sekarang.
  Jika fitur aktif, posting jurnal wajib dan kegagalan jurnal membatalkan
  transaksi sumber.

### 2.3 Jurnal harus seimbang

Setiap `JournalEntry` minimal memiliki dua `JournalLine`, total debit sama
dengan total kredit, dan setiap baris hanya boleh memiliki debit atau kredit
(tidak keduanya). Aturan ini divalidasi di service dan diuji dengan angka
yang bisa dihitung tangan.

### 2.4 Posted bersifat final

- Draft boleh diubah.
- Posted tidak boleh diubah atau dihapus.
- Koreksi memakai jurnal pembalik yang posted di periode terbuka.
- Dokumen sumber yang sudah menghasilkan jurnal tidak boleh diedit diam-diam;
  koreksi harus melalui pembalik atau dokumen koreksi.

### 2.5 Periode dan keterlambatan

- Jurnal hanya boleh masuk periode berstatus `open`.
- Tutup periode mengunci semua tanggal dalam periode itu.
- Biaya yang ditemukan setelah periode ditutup dicatat di periode terbuka
  dengan referensi periode sumber. Laporan manajemen tetap bisa melihat
  periode asal, sedangkan buku besar melihat tanggal posting.

### 2.6 Multi-tenant

- Setiap model induk finance memiliki `tenant`; model anak seperti
  `JournalLine` dan `DepreciationEntry` divalidasi lewat induknya.
- Semua query memakai `tenant=request.tenant` atau `tenant_id` eksplisit.
- Unique constraint selalu menyertakan tenant.
- Akun, jurnal, dan mapping tenant A tidak boleh dipakai tenant B.
- Setiap view baru wajib punya tes isolasi lintas tenant.

### 2.7 Uang dan pembulatan

- Semua nilai uang memakai `Decimal`, bukan float.
- Debit/kredit disimpan dengan presisi yang cukup, misalnya
  `DecimalField(max_digits=19, decimal_places=4)`.
- Pembulatan dilakukan di service dengan aturan yang sama untuk semua modul.
- Selisih pembulatan tidak boleh dibuang; catat sebagai baris penyeimbang
  atau selisih yang terlihat di rekonsiliasi.

### 2.8 Basis akrual dan kebijakan pengakuan

Finance memakai **basis akrual**, bukan basis kas:

- Pendapatan diakui saat invoice/penyerahan barang, bukan saat uang diterima.
- Beban diakui saat bill diterima, bukan saat dibayar.
- Piutang dan utang muncul di neraca sampai dibayar.
- Uang muka dicatat sebagai aset/liabilitas, bukan pendapatan/beban.

Tanggal pengakuan mengikuti tanggal dokumen sumber. Jika tanggal dokumen
berbeda dengan tanggal posting, jurnal tetap memakai tanggal dokumen dan
periode yang sesuai. Backdate hanya boleh ke periode terbuka.

Kebijakan ini disimpan di `FinanceSetting` tenant, bukan di kode, agar tidak
berubah diam-diam di tengah tahun. Perubahan kebijakan dicatat di audit log.

### 2.9 Tahun fiskal dan tutup tahun

- Tahun fiskal **Januari–Desember** (disetujui), disimpan sebagai konfigurasi
  tenant.
- Setiap tahun fiskal memiliki 12 periode bulanan; periode tidak boleh
  tumpang tindih.
- Tutup tahun hanya boleh setelah semua periode bulanan ditutup.
- Saldo laba tahun berjalan dipindahkan ke laba ditahan melalui jurnal
  penutup; jangan mengubah saldo akun pendapatan/beban secara langsung.
- Tahun fiskal yang sudah ditutup tidak dibuka kembali; koreksi masuk tahun
  berjalan.

### 2.10 Peran, persetujuan, dan audit

- Pisahkan hak **melihat**, **membuat draft**, **posting**, **reversal**,
  **tutup periode**, dan **mengubah COA/mapping**.
- **Posting, reversal, tutup periode/tahun, perubahan COA/mapping, dan saldo
  awal hanya owner.** Admin/manager boleh membuat draft dan melihat; operator
  hanya membaca.
- Jurnal manual dan saldo awal melewati draft → review → posting oleh owner.
- Setiap perubahan COA, mapping, saldo awal, posting, reversal, dan tutup
  periode dicatat di audit log.
- Audit log tidak boleh dihapus melalui UI.

Matriks awal:

| Aksi | Owner | Admin/manager | Operator |
|---|---|---|---|
| Lihat jurnal/laporan | Ya | Ya | Ya |
| Buat draft bill/jurnal | Ya | Ya | Tidak |
| Posting | Ya | Tidak | Tidak |
| Reversal | Ya | Tidak | Tidak |
| Tutup periode/tahun | Ya | Tidak | Tidak |
| Ubah COA/mapping/saldo awal | Ya | Tidak | Tidak |
| Lihat audit log | Ya | Ya | Tidak |

Matriks ini dapat dipersempit per tenant, tetapi operator tidak boleh mendapat
hak posting tanpa keputusan owner tertulis.

---

## 3. Batas modul dan kontrak integrasi

### 3.1 Pilihan batas aplikasi

**[KEPUTUSAN] App Django baru `finance/`.** Alasannya: model dan laporan
keuangan cukup besar, dan `tenancy/models.py` sudah sangat panjang. `finance`
memakai foreign key string ke `tenancy.Tenant` agar tidak mengimpor model
tenant secara langsung.

Alternatif paket `tenancy/finance/` tidak dipakai. Data model dan kontrak API
tetap sama, tetapi lokasi kode dan migrasi berada di app terpisah.

### 3.2 API posting

Nama fungsi yang diusulkan:

```text
finance.api.post_material_receipt(...)
finance.api.post_material_issue(...)
finance.api.post_overhead_expense(...)
finance.api.post_overhead_allocation(...)
finance.api.post_sales_invoice(...)
finance.api.post_sales_payment(...)
finance.api.post_late_cost(...)
finance.api.post_depreciation(...)
finance.api.post_opening_balance(...)
```

Setiap fungsi menerima minimal:

- `tenant_id`
- `event_key` unik, misalnya `sales.invoice:123`
- `date` dan `period`
- `source_module`, `source_type`, `source_id`
- nilai snapshot yang sudah dihitung modul sumber
- `user` yang memicu

`event_key` mencegah jurnal ganda saat tombol diklik dua kali atau retry.
Jika event yang sama dikirim ulang, fungsi mengembalikan jurnal yang sudah
ada; payload yang berbeda untuk event key yang sama harus ditolak.

### 3.3 Event sumber

| Event | Modul sumber | Dokumen sumber |
|---|---|---|
| Penerimaan bahan | Stok Material | `MaterialPurchase`, `MaterialPurchaseLine` |
| Pemakaian bahan | Produksi/Stok | `MaterialMovement` kind `consumption`; source key `material_usage:{id}` |
| Transfer baglog ke Kumbung | Produksi | `BaglogRackStockMovement` baglog baik keluar inkubasi; source key `baglog_transfer:{id}` |
| Beban overhead | Keuangan | `FinanceBill` dengan cost center produksi |
| Alokasi overhead | Produksi | `ProductionOverheadPeriod` final |
| Penjualan baglog | Manajemen Baglog | `BaglogInvoice`, `BaglogInvoiceLine` |
| Pembayaran penjualan | Manajemen Baglog | `BaglogPayment` |
| Late cost | Produksi/Keuangan | `BaglogLateCost` + periode overhead |
| Penyusutan | Keuangan | `DepreciationEntry` |

### 3.4 Checklist fondasi operasional

Dua belas hal berikut wajib ada sebelum finance dipakai untuk data produksi.
Rinciannya ada di §2–§12.

| No | Fondasi | Ringkasan |
|---|---|---|
| 1 | Kebijakan akuntansi | Akrual, tanggal pengakuan, pembulatan |
| 2 | Tahun fiskal | 12 periode, tutup tahun, laba ditahan |
| 3 | COA dan grup laporan | Akun + `report_group` untuk neraca/laba rugi |
| 4 | Mapping berversi | `effective_from`/`effective_to` dan audit |
| 5 | Saldo awal | Batch, daftar pendukung, lock setelah posting |
| 6 | Piutang/utang | Subledger pihak dan aging |
| 7 | Alokasi pembayaran | Sebagian, beberapa bill, kelebihan bayar |
| 8 | Kas/bank | Master rekening, transfer, status rekonsiliasi |
| 9 | Hak akses dan audit | Create/post/reverse/close terpisah; audit log |
| 10 | Constraint | Debit/kredit, unique, PROTECT, index, lock |
| 11 | Onboarding | Feature, seed COA/mapping, checklist aktivasi |
| 12 | Integrasi | Event key, status dokumen sumber, rollback atomik |

---

## 4. Model data inti

### 4.1 `Account` (COA)

| Field | Aturan |
|---|---|
| `tenant` | Wajib; akun tidak boleh dipakai tenant lain |
| `code` | Unik per tenant; misalnya `1100` |
| `name` | Nama akun dalam Bahasa Indonesia |
| `account_type` | `asset`, `liability`, `equity`, `revenue`, `cogs`, `expense` |
| `normal_balance` | `debit` atau `credit`; diturunkan dari tipe tetapi disimpan untuk audit |
| `report_group` | Grup penyajian: `current_asset`, `fixed_asset`, `other_asset`, `current_liability`, `long_term_liability`, `equity`, `revenue`, `cogs`, `operating_expense`, `other_income`, `other_expense` |
| `parent` | Header COA; parent harus tenant yang sama |
| `is_postable` | Header tidak boleh diposting; akun detail boleh |
| `is_cash_account` | Penanda cepat untuk kas/bank; detail rekening ada di `CashAccount` |
| `is_active` | Akun lama dinonaktifkan, tidak dihapus jika sudah dipakai |

Akun dengan anak tidak boleh `is_postable=True`. Kode dan tipe akun tidak
boleh diubah setelah ada jurnal yang memakainya. `report_group` wajib untuk
akun postable; tanpa grup, akun tidak akan muncul di baris laporan yang benar.

### 4.2 `AccountingPeriod`

| Field | Aturan |
|---|---|
| `tenant`, `fiscal_year`, `period` | `period` selalu tanggal 1 bulan terkait; unik per tenant |
| `status` | `open`, `closed` |
| `closed_by`, `closed_at` | Jejak audit tutup buku |
| `reconciled_by`, `reconciled_at` | Opsional; bukti rekonsiliasi sebelum tutup |

Periode yang sudah `closed` tidak boleh dibuka kembali. Koreksi masuk periode
terbuka berikutnya. Tutup tahun hanya boleh dilakukan setelah semua periode
bulan terkait ditutup.

### 4.3 `JournalEntry`

| Field | Aturan |
|---|---|
| `tenant`, `number` | Nomor urut per tenant dan tahun; dibuat dengan lock sequence |
| `date` | Tanggal transaksi; harus dalam periode yang sama |
| `period` | FK ke `AccountingPeriod` |
| `description` | Keterangan jurnal |
| `entry_type` | `manual`, `opening`, `sales`, `purchase`, `expense`, `payroll`, `depreciation`, `allocation`, `closing`, `reversal` |
| `source_module`, `source_type`, `source_id` | Metadata dokumen sumber |
| `source_key` | Idempotency; unik per tenant bila tidak kosong |
| `source_period` | Opsional; periode asal untuk koreksi/late cost |
| `party_type`, `party_id`, `party_name` | Opsional; snapshot pelanggan/pemasok, bukan FK yang bisa berubah |
| `status` | `draft`, `posted`, `reversed` |
| `reversal_of` | Menunjuk jurnal yang dibalik |
| `posted_by`, `posted_at` | Jejak audit |

Jurnal posted tidak boleh diubah. Jurnal pembalik membuat jurnal baru dengan
debit/kredit terbalik dan `reversal_of` terisi.

### 4.4 `JournalLine`

| Field | Aturan |
|---|---|
| `entry` | Wajib; hapus mengikuti entry draft |
| `account` | Harus tenant yang sama, aktif, dan `is_postable` |
| `debit`, `credit` | Tidak negatif; tepat satu sisi lebih dari nol |
| `memo` | Keterangan baris |
| `cost_center` | Opsional: `production`, `fruiting`, `admin`, `sales` |

Total debit dan kredit divalidasi di service, bukan hanya di form.

### 4.5 `AccountMapping`

Mapping akun kontrol per tenant, misalnya:

| Key | Akun contoh |
|---|---|
| `CASH` | 1100 Kas |
| `BANK` | 1110 Bank |
| `AR` | 1200 Piutang Usaha |
| `AP` | 2100 Utang Usaha |
| `RAW_MATERIAL_INVENTORY` | 1300 Persediaan Bahan Baku |
| `WIP_BAGLOG` | 1310 WIP Baglog |
| `FINISHED_BAGLOG` | 1320 Persediaan Baglog Siap Jual |
| `WIP_KUMBUNG` | 1330 WIP Kumbung |
| `OVERHEAD_CONTROL` | 1340 Kendali Overhead Produksi |
| `SALES_REVENUE_BAGLOG` | 4100 Penjualan Baglog |
| `COGS_BAGLOG` | 5100 HPP Baglog |
| `PAYROLL_EXPENSE` | 6140 Tenaga Kerja Produksi |
| `PAYROLL_PAYABLE` | 2120 Utang Upah |
| `DEPRECIATION_EXPENSE` | 6160 Penyusutan |
| `ACCUMULATED_DEPRECIATION` | 1510 Akumulasi Penyusutan |
| `RETAINED_EARNINGS` | 3200 Laba Ditahan |
| `CURRENT_YEAR_EARNINGS` | 3300 Laba Tahun Berjalan |

Mapping memiliki `effective_from` dan `effective_to` (nullable). Satu tenant
hanya boleh punya satu mapping aktif per key pada satu tanggal. Perubahan
mapping menutup baris lama dan membuat baris baru; jurnal lama tetap memakai
akun yang tersimpan di `JournalLine`.

Mapping divalidasi terhadap tipe akun dan `report_group`. Mapping tidak boleh
menunjuk akun header, akun nonaktif, atau akun tenant lain. Setiap perubahan
mapping dicatat di `FinanceAuditLog`.

### 4.6 Dokumen biaya, pembayaran, dan alokasi

Untuk biaya yang tidak berasal dari modul lain, misalnya sewa, listrik, air,
internet, dan administrasi:

- `FinanceBill`: tenant, nomor, tanggal, jatuh tempo, pihak, status
  `draft`/`posted`/`partially_paid`/`paid`/`void`, `amount_total`,
  `amount_paid`, keterangan, dan jurnal.
- `FinanceBillLine`: akun beban/aset, jumlah, `cost_center`, keterangan.
- `FinancePayment`: tenant, nomor, tanggal, pihak, jumlah, akun kas/bank,
  status `draft`/`posted`/`void`, referensi, dan jurnal. Pembayaran tidak lagi
  terikat ke satu bill.
- `FinancePaymentAllocation`: pembayaran, bill (opsional), `source_type`,
  `source_id`, jumlah. Satu pembayaran boleh dialokasikan ke beberapa bill;
  satu bill boleh dibayar beberapa kali.

Total alokasi tidak boleh melebihi jumlah pembayaran. Jika belum seluruh
pembayaran dialokasikan, sisa dicatat sebagai uang muka; total alokasi +
uang muka = jumlah pembayaran. Pembayaran sebagian mengubah status bill
menjadi `partially_paid`; pelunasan menjadi `paid`.

Biaya produksi memakai `cost_center=production` dan akun pool overhead; biaya
administrasi memakai akun beban langsung. Satu bill boleh memiliki beberapa
baris dengan cost center berbeda. Untuk sementara, lampiran bukti dan
approval berjenjang tidak wajib; keduanya dapat ditambahkan tanpa mengubah
jurnal.

### 4.7 `Asset` dan `DepreciationEntry`

| Model | Field penting |
|---|---|
| `Asset` | tenant, kode, nama, kategori, tanggal perolehan, harga perolehan, nilai residu, umur bulan, metode, akumulasi penyusutan, status |
| `DepreciationEntry` | aset, periode, jumlah, status, jurnal; unik per aset dan periode |

`Asset` boleh terhubung ke `ProductionMachine` sebagai sumber, tetapi nilai
akuntansi tetap disimpan di register aset agar laporan tidak bergantung pada
data operasional mesin.

### 4.8 Saldo awal

Saldo awal memakai `OpeningBalanceBatch` dan `OpeningBalanceLine`, lalu
menghasilkan `JournalEntry` dengan `entry_type=opening`.

| Model | Field penting |
|---|---|
| `OpeningBalanceBatch` | tenant, tanggal cutover, status `draft`/`posted`/`locked`, `prepared_by`, `approved_by`, `locked_at`, catatan, jurnal |
| `OpeningBalanceLine` | batch, akun, debit, kredit, memo, `party_type`/`party_id` opsional |

Aturan:

- Hanya akun neraca yang boleh dipakai; akun pendapatan/beban ditolak.
- Total debit harus sama dengan total kredit.
- Baris boleh diinput manual atau diimpor; setiap baris wajib punya referensi
  daftar pendukung.
- Piutang, utang, persediaan, dan aset tetap punya daftar pendukung per akun.
- Batch harus disetujui sebelum `posted`; setelah `posted`, batch `locked`.
- Setelah ada jurnal operasional, saldo awal tidak boleh diubah; koreksi
  memakai jurnal penyesuaian di periode terbuka.
- Hanya satu batch aktif per tenant; batch nol opsional untuk tenant baru.

### 4.9 Nomor dokumen

Semua dokumen memakai `DocumentSequence`: tenant, `doc_type`, tahun,
`last_number`, dan `updated_at`; unik per tenant, tipe, dan tahun. Nomor
jurnal, bill, payment, transfer, dan saldo awal memakai sequence yang sama
polanya, dengan prefix berbeda.

```text
JU-2026-000001
BIL-2026-000001
PAY-2026-000001
TRF-2026-000001
```

Sequence diambil dengan `select_for_update()` agar dua pengguna tidak
mendapat nomor sama. Nomor tidak boleh dipakai ulang meskipun draft dihapus.

### 4.10 `FiscalYear`

| Field | Aturan |
|---|---|
| `tenant`, `year` | Unik per tenant |
| `start_date`, `end_date` | Default 1 Januari–31 Desember; tidak boleh tumpang tindih |
| `status` | `open`, `closed` |
| `closed_by`, `closed_at` | Jejak audit tutup tahun |

Membuat tahun fiskal juga membuat 12 `AccountingPeriod`. Tutup tahun dilakukan
setelah semua periode bulan ditutup, lalu laba tahun berjalan dipindahkan ke
laba ditahan melalui jurnal penutup.

### 4.11 `CashAccount` dan `CashTransfer`

`Account` hanya menandai akun kas/bank. Detail operasional rekening disimpan
di model terpisah:

| Model | Field penting |
|---|---|
| `CashAccount` | tenant, akun COA (one-to-one), jenis `cash`/`bank`, nama bank, nomor rekening, pemilik rekening, aktif |
| `CashTransfer` | tenant, nomor, tanggal, rekening asal, rekening tujuan, jumlah, biaya transfer, status `posted`/`void`, jurnal |

Aturan:

- Rekening asal dan tujuan harus berbeda serta berada di tenant yang sama.
- Transfer bukan pendapatan/beban; hanya perpindahan aset.
- Biaya transfer, jika ada, dicatat sebagai beban terpisah.
- Saldo awal rekening masuk melalui batch saldo awal, bukan diedit langsung.
- Status rekonsiliasi bank disimpan per rekening dan per periode; rekonsiliasi
  otomatis menyusul.

### 4.12 `FinanceAuditLog`

| Field | Aturan |
|---|---|
| `tenant`, `user` | Pelaku; user boleh null untuk proses sistem |
| `action` | `create`, `update`, `post`, `reverse`, `close`, `lock`, `void` |
| `object_type`, `object_id` | Objek yang berubah |
| `before`, `after` | Snapshot JSON; jangan simpan rahasia |
| `reason` | Alasan, wajib untuk reversal/koreksi |
| `created_at` | Waktu |

Audit log bersifat append-only dan tidak bisa dihapus dari UI. Perubahan COA,
mapping, saldo awal, jurnal, bill, payment, dan tutup periode wajib tercatat.

### 4.13 Subledger pihak (piutang/utang)

Tidak membuat master pelanggan/pemasok baru. Gunakan `TenantCustomer` yang
sudah ada; finance menyimpan `party_id` dan snapshot nama agar riwayat tidak
berubah saat master diganti nama.

- Kartu pihak dan aging dihitung dari jurnal ber-party + dokumen sumber +
alokasi pembayaran.
- `FinanceBill` menyediakan jatuh tempo untuk utang.
- Invoice penjualan perlu `due_date` saat integrasi agar aging piutang benar.
- Pembayaran pelanggan nantinya memakai `FinancePaymentAllocation` yang sama;
  `BaglogPayment` yang sekarang terikat satu invoice menjadi sumber dokumen,
  bukan satu-satunya tempat alokasi.
- Aging memakai bucket 0–30, 31–60, 61–90, dan >90 hari; tanggal acuan adalah
  tanggal laporan, bukan tanggal posting.

### 4.14 `FinanceSetting`

Satu baris per tenant:

| Field | Aturan |
|---|---|
| `tenant` | One-to-one |
| `accounting_basis` | Default `accrual`; jangan diubah setelah jurnal pertama |
| `fiscal_year_start_month` | Default 1 (Januari); v1 hanya mendukung 1, nilai lain ditolak |
| `rounding` | Default 0 untuk rupiah; disimpan agar laporan konsisten |
| `finance_start_date` | Tanggal cutover/aktivasi finance |
| `updated_by`, `updated_at` | Jejak audit |

Perubahan `FinanceSetting` hanya untuk owner dan wajib masuk `FinanceAuditLog`.

---

## 5. COA dan akun kontrol

### 5.1 Template COA awal

| Kode | Nama | Tipe | Saldo normal |
|---|---|---|---|
| 1000 | Aset | asset | debit |
| 1100 | Kas | asset | debit |
| 1110 | Bank | asset | debit |
| 1200 | Piutang Usaha | asset | debit |
| 1300 | Persediaan Bahan Baku | asset | debit |
| 1310 | WIP Baglog | asset | debit |
| 1320 | Persediaan Baglog Siap Jual | asset | debit |
| 1330 | WIP Kumbung | asset | debit |
| 1340 | Kendali Overhead Produksi | asset | debit |
| 1400 | Beban Dibayar Dimuka | asset | debit |
| 1500 | Aset Tetap | asset | debit |
| 1510 | Akumulasi Penyusutan | asset | kredit |
| 2000 | Liabilitas | liability | kredit |
| 2100 | Utang Usaha | liability | kredit |
| 2110 | Beban Masih Harus Dibayar | liability | kredit |
| 2120 | Utang Upah | liability | kredit |
| 2130 | Utang Pajak | liability | kredit |
| 3000 | Ekuitas | equity | kredit |
| 3100 | Modal Pemilik | equity | kredit |
| 3200 | Laba Ditahan | equity | kredit |
| 3290 | Selisih Saldo Awal | equity | kredit |
| 3300 | Laba Tahun Berjalan | equity | kredit |
| 4000 | Pendapatan | revenue | kredit |
| 4100 | Penjualan Baglog | revenue | kredit |
| 4200 | Penjualan Jamur Segar | revenue | kredit |
| 5000 | Harga Pokok Penjualan | cogs | debit |
| 5100 | HPP Baglog | cogs | debit |
| 5200 | HPP Jamur Segar | cogs | debit |
| 6000 | Beban Usaha | expense | debit |
| 6100 | Sewa | expense | debit |
| 6110 | Listrik | expense | debit |
| 6120 | Air | expense | debit |
| 6130 | Internet | expense | debit |
| 6140 | Tenaga Kerja Produksi | expense | debit |
| 6150 | Gaji Administrasi | expense | debit |
| 6160 | Penyusutan | expense | debit |
| 6170 | Perlengkapan | expense | debit |
| 6180 | Beban Lain-lain | expense | debit |

`1340 Kendali Overhead Produksi` adalah akun kliring, bukan beban periode.
Biaya produksi masuk ke akun ini, lalu dialokasikan ke WIP/persediaan/COGS.
Saldo yang tersisa menunjukkan overhead belum terserap atau lebih terserap.

Pemetaan `report_group` default:

| Tipe akun | `report_group` | Contoh |
|---|---|---|
| `asset` | `current_asset` atau `fixed_asset` | 1100–1400 current; 1500 fixed; 1510 contra fixed |
| `liability` | `current_liability` | 2100–2130 |
| `equity` | `equity` | 3100–3300 |
| `revenue` | `revenue` | 4100–4200 |
| `cogs` | `cogs` | 5100–5200 |
| `expense` | `operating_expense` | 6100–6180 |

Akun header (`1000`, `2000`, dan seterusnya) tidak wajib punya grup karena
tidak diposting. Akun contra seperti `1510` tetap `fixed_asset`; tanda minus
diterapkan saat menyusun neraca, bukan dengan mengubah tipe akun.

### 5.2 Aturan COA

- Template disalin per tenant; tenant tidak memakai baris akun global.
- Tenant boleh mengganti nama/kode sebelum jurnal pertama.
- Akun yang sudah dipakai tidak boleh dihapus; nonaktifkan.
- Akun kontrol tidak boleh dipakai untuk jurnal manual biasa.
- Mapping akun wajib lengkap sebelum fitur finance diaktifkan.
- Setiap akun postable wajib punya `report_group`; akun header boleh kosong.
- `report_group` menentukan baris neraca/laba rugi, bukan hanya parent COA.
- Mapping memakai rentang tanggal; jangan menimpa mapping lama.

### 5.3 Constraint, indeks, dan konkurensi

Constraint wajib di database, bukan hanya di form:

- `Account`: unik `(tenant, code)`; `parent` harus tenant sama; akun yang sudah
  dipakai memakai `PROTECT`.
- `AccountingPeriod`: unik `(tenant, period)` dan `(tenant, fiscal_year,
  period)`; tanggal di dalam rentang tahun fiskal.
- `JournalEntry`: unik `(tenant, source_key)` bila `source_key` tidak kosong;
  nomor unik `(tenant, number)`; `reversal_of` tidak boleh menunjuk dirinya.
- `JournalLine`: `debit >= 0`, `credit >= 0`, dan tepat satu sisi > 0.
- `AccountMapping`: unik `(tenant, key, effective_from)`; rentang aktif tidak
  boleh tumpang tindih.
- `DocumentSequence`: unik `(tenant, doc_type, year)` dan `last_number >= 0`.
- `FinancePaymentAllocation`: jumlah alokasi per payment tidak boleh melebihi
  jumlah payment; validasi dilakukan dalam transaksi.
- Semua FK dokumen finansial memakai `PROTECT`, bukan `CASCADE`, kecuali draft
  anak yang memang boleh ikut terhapus.

Indeks minimum: `(tenant, date)`, `(tenant, status)`, `(account, date)`,
`(tenant, party_type, party_id)`, dan `(tenant, due_date)` untuk aging.

Konkurensi: ambil nomor dengan `select_for_update()` pada `DocumentSequence`,
kunci `AccountingPeriod` saat posting, dan gunakan satu transaksi atomik untuk
dokumen sumber + jurnal + audit. Jangan memakai `bulk_create` untuk jurnal.
PostgreSQL mendukung `select_for_update()` sungguhan, tetapi penguncian tetap
wajib ditulis eksplisit; tes konkurensi belum ada.

---

## 6. Aturan posting per sumber

### 6.1 Pembelian dan pemakaian bahan

| Peristiwa | Debit | Kredit | Catatan |
|---|---|---|---|
| Beli bahan tunai | 1300 Persediaan Bahan | 1100 Kas/1110 Bank | Nilai termasuk ongkos angkut yang dikapitalisasi |
| Beli bahan kredit | 1300 Persediaan Bahan | 2100 Utang Usaha | Utang diakui saat barang diterima |
| Bayar utang bahan | 2100 Utang Usaha | 1100 Kas/1110 Bank | Pembayaran sebagian diperbolehkan |
| Pemakaian bahan ke produksi | 1310 WIP Baglog | 1300 Persediaan Bahan | Memakai biaya rata-rata saat mutasi |
| Transfer baglog ke Kumbung | 1320 Persediaan Baglog Siap Jual | 1310 WIP Baglog | Nilai reject ikut ke baglog baik |
| Retur pembelian | 2100/1100 | 1300 Persediaan Bahan | Membalik nilai dan kuantitas |

Jangan mencatat pembelian langsung sebagai beban. Pembelian bahan adalah
persediaan sampai bahan dipakai.

**Implementasi 2026-12-02.** `MaterialPurchase.payment_type` menyimpan pilihan
`tunai` atau `kredit`. Saat penerimaan stok, `finance.api.post_material_receipt`
membuat jurnal:

- debit `1300 Persediaan Bahan` sebesar subtotal baris + alokasi biaya tambahan;
- kredit `1100 Kas` untuk tunai atau `2100 Utang Usaha` untuk kredit;
- nilai dibulatkan ke rupiah (2 desimal, setengah ke atas) dan total debit sama
dengan total kredit;
- `source_key` berformat `purchase:{id}` sehingga retry tidak menggandakan jurnal;
- owner langsung menghasilkan jurnal `posted`; admin/manager menghasilkan draft
  yang harus diposting owner;
- bila fitur `finance` tidak aktif atau tenant belum menjalankan
  `initialize_tenant`, penerimaan stok tetap berjalan tanpa jurnal. Pembelian
  lama tidak dijurnal otomatis saat keuangan kemudian disiapkan;
- bila periode terkunci atau mapping akun hilang, seluruh penerimaan stok
  dibatalkan agar dokumen sumber dan jurnal tidak berbeda.

**Implementasi 2026-12-02 (pelunasan utang).** `MaterialPurchasePayment`
menyimpan pembayaran sebagian atau penuh untuk pembelian `kredit` yang sudah
diterima. `tenancy.domain.inventory.material_purchases.pay_purchase()` mengunci pembelian,
memvalidasi sisa utang, lalu memanggil `finance.api.post_purchase_payment()`:

- debit `2100 Utang Usaha`, kredit `1100 Kas`;
- `source_key` berformat `purchase_payment:{id}` sehingga retry idempoten;
- owner langsung `posted`, admin/manager `draft`;
- pembayaran sebagian diperbolehkan; total pembayaran tidak boleh melebihi
  nilai pembelian yang sudah diterima;
- tanggal bayar tidak boleh sebelum tanggal penerimaan;
- bila periode terkunci atau mapping hilang, pembayaran dibatalkan bersama
  jurnalnya;
- halaman `/stock/materials/purchases/` menampilkan sisa utang, tombol Bayar,
  dan modal pembayaran.

Retur pembelian dan backfill pembelian lama belum termasuk.

**Implementasi 2026-12-02 (pemakaian bahan).** Setiap mutasi stok
`consumption` yang dibuat Mixing, Logging, Sterilisasi, Inokulasi, dan form
pergerakan stok memanggil `finance.api.post_material_consumption`:

- debit `1310 WIP Baglog`, kredit `1300 Persediaan Bahan`;
- nilai = kuantitas × `MaterialMovement.unit_cost`, yaitu biaya rata-rata yang
  sudah dibekukan saat mutasi, jadi bukan biaya berjalan saat jurnal dibuat;
- `source_key` berformat `material_usage:{id}` sehingga retry tidak menggandakan
  jurnal;
- owner langsung posting, admin/manager menghasilkan draft;
- `adjustment_out` tidak membuat jurnal WIP karena penyesuaian keluar bukan
  pemakaian produksi. Koreksi nilai stok lewat penyesuaian belum punya akun
  sendiri dan masih terbuka;
- bila jurnal gagal (periode terkunci, mapping hilang), seluruh mutasi stok
  dibatalkan;
- `kosongkan_produksi` menghapus jurnal pemakaian `draft` milik mutasi yang
  dihapus, dan berhenti dengan pesan jelas bila jurnalnya sudah `posted` supaya
  angka buku besar tidak berubah diam-diam.

**Implementasi 2026-12-02 (transfer baglog ke Kumbung).** Titik serah WIP ke
baglog siap jual adalah saat lot **ditransfer ke Kumbung**, karena pada saat itu
baru diketahui berapa baglog baik dan berapa reject. `tenancy.
domain.baglog_racks.transfer_baglog_to_kumbung` memanggil
`finance.api.post_baglog_transfer` setelah mutasi stok baglog dicatat:

- debit `1320 Persediaan Baglog Siap Jual`, kredit `1310 WIP Baglog`;
- nilai bagian lot = saldo posted `1310` × (baglog baik + reject yang keluar) /
  (baglog hidup tenant yang masih berbiaya WIP). Sisa bagian yang lebih kecil
  dari seluruh WIP dipindahkan proporsional dari kolam WIP bersama;
- baglog hidup dihitung dari Mixing yang belum masuk Logging, Logging yang
  belum dipakai Sterilisasi, lot Sterilisasi yang belum dipakai Inokulasi, dan
  baglog di rak inkubasi. Karena WIP hanya berisi biaya bahan yang sudah
  dijurnal, bagian per lot mendekati biaya bahan lot tersebut;
- transfer yang menghabiskan sisa lot (jumlah keluar ≥ baglog hidup tenant)
  memindahkan seluruh saldo `1310` sehingga WIP tidak menyisakan angka pecahan;
- nilai reject **tidak** dijurnal sebagai kerugian terpisah; nilainya ikut pindah
  ke `1320` bersama baglog baik, sesuai aturan biaya keluar tidak hilang dan
  kerugian hanya MEMO. Harga jual per baglog baik otomatis memikul nilai reject;
- `source_key` berformat `baglog_transfer:{id mutasi stok rak}` sehingga retry
  tidak menggandakan jurnal;
- owner langsung posting, admin/manager menghasilkan draft;
- transfer ditolak bila masih ada jurnal `material_usage` atau `wip_transfer`
  berstatus draft. Urutan biaya WIP harus final dulu supaya nilai yang pindah
  tidak berbeda dari angka setelah posting. Penolakan ini ikut membatalkan
  mutasi stok rak, jadi baglog tidak pernah berpindah tanpa jurnalnya;
- bila fitur `finance` tidak aktif, ledger belum disiapkan, atau saldo WIP sudah
  nol, transfer stok tetap berjalan tanpa jurnal;
- `kosongkan_produksi` melaporkan dan menghapus jurnal transfer draft bersama
  jurnal pemakaian draft, serta berhenti bila jurnalnya sudah `posted`.

Belum termasuk: biaya mesin, tenaga kerja, dan overhead umum yang belum
mempunyai jurnal. Selama tiga komponen itu belum masuk `1310`, nilai yang
pindah ke `1320` adalah biaya bahannya saja; penjualan baglog ke COGS juga
belum termasuk.

### 6.2 Beban overhead dan alokasi produksi

| Peristiwa | Debit | Kredit | Catatan |
|---|---|---|---|
| Tagihan listrik pabrik | 1340 Kendali Overhead | 2100 Utang/1100 Kas | Cost center produksi |
| Tagihan sewa kantor | 6100 Sewa | 2100 Utang/1100 Kas | Biaya periode, bukan produk |
| Alokasi overhead final | 1310/1320/1330/5100 | 1340 Kendali Overhead | Sesuai status lot: WIP, siap jual, kumbung, atau sudah terjual |
| Late cost positif, bill belum dicatat | 5100 HPP Baglog | 2100 Utang/1100 Kas | Hanya untuk baglog yang sudah terjual |
| Late cost positif, bill sudah dicatat | 5100 HPP Baglog | 1340 Kendali Overhead | Hanya selisih alokasi; jangan catat beban dua kali |
| Late cost negatif, bill belum dicatat | 2100 Utang/1100 Kas | 5100 HPP Baglog | Pembalik true-up turun |
| Late cost negatif, bill sudah dicatat | 1340 Kendali Overhead | 5100 HPP Baglog | Pembalik true-up turun |

**Catatan rancangan — belum menjadi aturan posting.** Tabel di atas hanya
menunjukkan kemungkinan lawan akun; belum ada relasi yang membuktikan apakah
pool overhead sudah dibebankan lewat bill, apakah saldo `1340` cukup untuk
seluruh selisih, atau bagaimana menangani selisih negatif dan baglog belum
terjual. Kode saat ini membuat `BaglogLateCost` append-only saat tutup overhead,
tetapi belum membuat jurnal late cost atau jurnal overhead. Jangan gunakan
skenario ini untuk posting produksi sampai pemilik/akuntan menyetujui kebijakan,
periode pencatatan, alokasi per status stok, dan rekonsiliasinya.

`ProductionOverheadPeriod` tetap menjadi wadah alokasi. Bedanya, item tidak
lagi diinput manual; item adalah proyeksi/backlink dari baris jurnal biaya
produksi pada periode tersebut.

### 6.3 Penjualan baglog

| Peristiwa | Debit | Kredit | Catatan |
|---|---|---|---|
| Invoice baglog | 1200 Piutang Usaha | 4100 Penjualan Baglog | Nilai jual, bukan HPP |
| Pengakuan HPP saat invoice | 5100 HPP Baglog | 1320 Persediaan Baglog Siap Jual | Memakai snapshot HPP baris tagihan |
| Pembayaran pelanggan | 1100 Kas/1110 Bank | 1200 Piutang Usaha | Pembayaran sebagian diperbolehkan |
| Retur penjualan | 4100 Pendapatan | 1200 Piutang/1100 Kas | Belum masuk v1 |
| Diskon penjualan | 4100 Pendapatan | 1200 Piutang | Belum masuk v1 |

Snapshot `BaglogInvoiceLine.cost_total` tetap menjadi dasar COGS. Jangan
menghitung ulang COGS dari harga jual; harga jual dan HPP adalah dua angka
berbeda.

**Implementasi 2026-12-02.** `finance/baglog_sales.py` memposting tiga baris
untuk setiap tagihan: piutang `1200` debit nilai jual, pendapatan `4100` kredit
nilai jual, HPP `5100` debit dan persediaan `1320` kredit sebesar
`cost_total`. Pembayaran memposting `1100`/`1200`. `source_key` memoankan
`baglog_invoice:<id>` dan `baglog_payment:<id>`, sehingga pemanggilan ulang
idempoten. Owner langsung posted, admin/manager menghasilkan draft. Bila
`FinanceSetting` tenant belum ada atau fitur `finance` tidak aktif, penjualan
tetap berjalan tanpa jurnal.

Late cost **belum** dijurnal. Nilainya diketahui saat tutup overhead, tetapi
kebijakan posting dan akun lawan pada §6.2 masih terbuka; tabel tersebut adalah
skenario, bukan mapping aktif. Tagihan penjualan saat ini menjurnal snapshot
HPP awal, sedangkan `BaglogLateCost` hanya memperbarui subledger HPP/margin.

### 6.4 Payroll (menyusul)

| Peristiwa | Debit | Kredit | Catatan |
|---|---|---|---|
| Akrual upah produksi | 1340 Kendali Overhead/1310 WIP | 2120 Utang Upah | Pilih berdasarkan penelusuran |
| Akrual gaji administrasi | 6150 Gaji Administrasi | 2120 Utang Upah | Biaya periode |
| Pembayaran upah | 2120 Utang Upah | 1100 Kas/1110 Bank | Potongan pajak memakai akun utang pajak |

Payroll belum diimplementasikan karena modul HR belum ada di kode. Desain ini
hanya menetapkan bentuk jurnalnya.

### 6.5 Aset tetap dan penyusutan

| Peristiwa | Debit | Kredit | Catatan |
|---|---|---|---|
| Beli aset tunai | 1500 Aset Tetap | 1100 Kas/1110 Bank | Nilai perolehan |
| Beli aset kredit | 1500 Aset Tetap | 2100 Utang Usaha | Utang diakui |
| Penyusutan aset produksi | 1340 Kendali Overhead | 1510 Akumulasi Penyusutan | Garis lurus; masuk pool produksi |
| Penyusutan aset kantor | 6160 Beban Penyusutan | 1510 Akumulasi Penyusutan | Garis lurus; beban periode |

Pelepasan aset belum masuk v1. Saat nanti dibuat, jurnalnya memakai akun
keuntungan/kerugian pelepasan tersendiri, bukan mencampur nilai jual dengan
harga perolehan.

### 6.6 Saldo awal dan modal

| Peristiwa | Debit | Kredit | Catatan |
|---|---|---|---|
| Setoran modal | 1100 Kas/1110 Bank | 3100 Modal Pemilik | Uang masuk ke ekuitas |
| Saldo awal kas/bank | 1100 Kas/1110 Bank | 3200 Laba Ditahan | Saldo rekening saat cutover |
| Saldo awal persediaan | 1300/1310/1320 | 3200 Laba Ditahan | Nilai persediaan saat cutover |
| Saldo awal aset | 1500 Aset Tetap | 3200 Laba Ditahan/3100 Modal | Sesuai berita acara cutover |
| Saldo awal utang | 3200 Laba Ditahan | 2100 Utang Usaha | Utang yang belum dibayar |
| Saldo awal piutang | 1200 Piutang Usaha | 3200 Laba Ditahan | Piutang yang belum dibayar |

Saldo awal aset tetap disajikan bersama akumulasi penyusutannya; jangan
mencampur harga perolehan dengan nilai buku. Saldo awal harus seimbang. Jika
ada selisih, jangan disembunyikan; buat akun selisih saldo awal dan jelaskan
di berita acara cutover.

### 6.7 Pembayaran tagihan, alokasi, dan transfer kas

| Peristiwa | Debit | Kredit | Catatan |
|---|---|---|---|
| Bayar bill | 2100 Utang Usaha | 1100 Kas/1110 Bank | Jurnal dibuat sekali; alokasi tidak menambah jurnal |
| Alokasi pembayaran | — | — | Hanya menghubungkan payment ke bill/invoice; tidak ada jurnal baru |
| Uang muka belum teralokasi | 1400 Beban Dibayar Dimuka/aset uang muka | 1100 Kas/1110 Bank | Jangan biarkan pembayaran menggantung |
| Transfer kas ke bank | 1110 Bank | 1100 Kas | Perpindahan aset, bukan pendapatan/beban |
| Biaya transfer | 6180 Beban Lain-lain | 1100 Kas/1110 Bank | Beban terpisah dari transfer |

Satu pembayaran boleh memiliki beberapa alokasi. Total alokasi tidak boleh
melebihi jumlah pembayaran; sisa yang belum dialokasikan diperlakukan sebagai
uang muka atau dikembalikan, bukan disimpan sebagai angka negatif.

---

## 7. Laporan

| Laporan | Isi | Sumber |
|---|---|---|
| Jurnal harian | Daftar jurnal posted/reversed per tanggal | `JournalEntry` + lines |
| Buku besar | Mutasi per akun, saldo awal, saldo akhir | `JournalLine` posted dan jurnal asli yang sudah dibalik |
| Neraca saldo | Saldo akhir semua akun; total debit = total kredit | Buku besar |
| Laba rugi | Pendapatan - HPP - beban periode | Akun revenue/cogs/expense |
| Neraca | Aset = liabilitas + ekuitas | Akun asset/liability/equity |
| Arus kas | Belum v1 | Jurnal kas/bank |
| Kartu aset | Harga perolehan, akumulasi, nilai buku | Register aset |
| Aging piutang/utang | Saldo per pihak dan bucket umur | Jurnal party + dokumen + alokasi |
| Buku kas/bank | Mutasi per rekening dan saldo | `CashAccount` + jurnal |
| Neraca saldo per grup | Saldo akun dikelompokkan untuk laporan | `report_group` |

### 7.1 Rekonsiliasi wajib

| Subledger | Akun kontrol |
|---|---|
| Nilai persediaan bahan | 1300 Persediaan Bahan Baku |
| Nilai WIP baglog | 1310 WIP Baglog |
| Nilai baglog siap jual | 1320 Persediaan Baglog Siap Jual |
| Nilai WIP kumbung | 1330 WIP Kumbung |
| Piutang penjualan | 1200 Piutang Usaha |
| Utang pembelian/biaya | 2100 Utang Usaha |
| Aset tetap | 1500 Aset Tetap - 1510 Akumulasi |

Rekonsiliasi bukan laporan opsional. Jika selisih, tampilkan selisih dan
sumbernya; jangan menyesuaikan angka GL agar terlihat cocok.

### 7.2 Aturan laporan

- Hanya jurnal `posted` yang masuk laporan; draft tidak.
- Jurnal pembalik tetap ditampilkan, tetapi efek nettonya nol.
- Laporan per tanggal memakai tanggal jurnal, bukan tanggal input.
- Laba tahun berjalan dihitung dari pendapatan - beban sejak awal tahun.
- Tutup tahun memindahkan laba tahun berjalan ke laba ditahan.
- Baris laporan mengikuti `report_group`, bukan hanya urutan kode akun.
- Aging memakai tanggal jatuh tempo dokumen; tanpa jatuh tempo, pakai tanggal
  dokumen dan tandai sebagai estimasi.

### 7.3 Status rekonsiliasi

Setiap tutup periode memiliki status rekonsiliasi: `pending`, `in_progress`,
`reconciled`, atau `difference`. Status `difference` wajib menyimpan selisih
per akun kontrol dan alasan yang disetujui. Periode tidak boleh ditutup selama
status masih `pending` atau `difference` tanpa persetujuan owner.

---

## 8. Tutup buku dan late cost

Cutover dilakukan **sekali** pada akhir bulan yang dipilih. Setelah itu, setiap
akhir bulan hanya tutup buku rutin, bukan cutover ulang. Jangan menyamakan
keduanya.

Urutan tutup bulan:

1. Pastikan semua dokumen sumber bulan itu sudah posted.
2. Jalankan alokasi overhead produksi dan posting jurnal alokasinya.
3. Rekonsiliasi subledger dengan akun kontrol dan ubah status menjadi
   `reconciled`.
4. Tutup `AccountingPeriod`.

Aturan:

- Jika tenant punya saldo awal, batch harus berstatus `locked` sebelum jurnal
  operasional pertama.
- Periode `closed` tidak menerima jurnal baru, termasuk jurnal manual.
- Koreksi setelah tutup masuk periode terbuka berikutnya.
- Jurnal koreksi menyimpan `source_period` agar laporan manajemen bisa
  mengaitkan biaya ke periode asal.
- Ledger `BaglogLateCost` saat ini hanya menyesuaikan baris invoice baglog yang
  sudah terjual. Perlakuan selisih overhead pada baglog yang belum terjual
  (persediaan siap jual/WIP), cara rekonsiliasi nilainya, dan batas cut-off
  masih terbuka; skenario §6.2 belum menjadi instruksi posting.
- Jangan membuka kembali periode akuntansi lama; jurnal koreksi harus mengikuti
  kebijakan periode dan reversal yang disetujui.

### 8.1 Tutup tahun

1. Pastikan 12 periode tahun fiskal sudah ditutup.
2. Buat jurnal penutup: pendapatan, HPP, dan beban dipindahkan ke laba
   tahun berjalan, lalu ke laba ditahan.
3. Tutup `FiscalYear`; tahun itu tidak boleh menerima jurnal lagi.
4. Buat tahun fiskal dan 12 periode berikutnya.
5. Jangan menghapus atau mengubah jurnal penutup; koreksi memakai jurnal
   pembalik di tahun berjalan.

`ProductionOverheadPeriod` dan `AccountingPeriod` adalah dua hal berbeda:

| Periode | Fungsi |
|---|---|
| `ProductionOverheadPeriod` | Mengalokasikan pool overhead ke lot/baglog |
| `AccountingPeriod` | Mengunci jurnal dan laporan keuangan |

Keduanya boleh memiliki tanggal yang sama, tetapi status dan kewenangannya
terpisah.

---

## 9. Aset tetap dan penyusutan

- Metode v1: garis lurus.
- `Asset` menyimpan harga perolehan, nilai residu, umur manfaat dalam bulan,
  tanggal perolehan, dan akumulasi penyusutan.
- Penyusutan bulanan dijalankan sekali per periode; `DepreciationEntry` unik
  per aset dan periode.
- Penyusutan aset produksi: `Dr 1340 / Cr 1510`.
- Penyusutan aset kantor: `Dr 6160 / Cr 1510`.
- Pelepasan aset belum masuk v1; jurnal gain/loss dan UI pelepasan menyusul.

Penyusutan dimulai **bulan berikutnya** setelah perolehan dan dihitung satu
bulan penuh. Prorata hari hanya dipakai untuk pelepasan aset di tengah bulan
jika fitur pelepasan sudah ada. Nilai residu tidak disusutkan.

---

## 10. UI dan navigasi

Menu `Keuangan` dibangun dari tabel `Feature`, bukan hardcoded. Feature code
yang diusulkan: `finance`.

| Halaman | Isi | Status |
|---|---|---|
| `/finance/` | Ringkasan akun buku besar dan akses tiga laporan utama | ada; dashboard diringkas |
| `/finance/coa/` | COA; owner mengubah nama, grup, dan status | ada |
| `/finance/jurnal/` | Jurnal, filter tanggal/status; detail dan pembalik | ada |
| `/finance/jurnal/baru/` | Jurnal manual (modal) | ada |
| `/finance/laporan/buku-besar/` | Buku besar per akun | ada |
| `/finance/saldo-awal/` | Batch saldo awal, persetujuan, posting, dan kunci | ada |
| `/finance/laporan/neraca-saldo/` | Neraca saldo | ada |
| `/finance/laporan/laba-rugi/` | Laba rugi | ada |
| `/finance/laporan/neraca/` | Neraca | ada |
| `/finance/bills/` | Tagihan/biaya, pembayaran, dan alokasi | target |
| `/finance/cash/` | Master kas/bank dan transfer | target |
| `/finance/assets/` | Register aset dan penyusutan | target |
| `/finance/reports/aging/` | Aging piutang dan utang | target |
| `/finance/periods/` | Tahun fiskal, periode, tutup bulan/tahun | target |
| `/finance/audit/` | Audit log finance | target |

Aturan UI tetap: metrik dulu, aksi setelah metrik, modal 900 px, toast global,
`AngkaInput`/`data-angka`, dan label Bahasa Indonesia. Dashboard menonjolkan
Laba Rugi, Neraca, dan Neraca Saldo; Buku Besar menjadi tautan rincian. Filter
tanggal dashboard mengalir ke laporan yang dibuka. Angka kas/piutang/utang
adalah saldo akun buku besar, bukan laporan kas atau aging per invoice.
Dashboard juga menjelaskan bahwa laporan berbasis jurnal posted dan belum
mencakup overhead/upah produksi sepenuhnya. Input jurnal dan saldo awal memakai
preset `uang` (2 desimal); tampilan laporan memakai filter `rupiah`. Tombol
posting, reversal, dan tutup buku hanya tampil untuk peran yang berhak.

---

## 11. Hubungan dengan HPP dan COGS yang sudah ada

Alur target:

```text
FinanceBill (biaya produksi)
   -> 1340 Kendali Overhead Produksi
   -> alokasi ProductionOverheadPeriod
   -> 1310 WIP / 1320 Siap Jual / 1330 Kumbung / 5100 COGS
   -> BaglogInvoiceLine (snapshot HPP)
   -> jurnal penjualan
```

Yang dipertahankan:

- `ProductionOverheadPeriod` tetap menjadi snapshot alokasi per bulan.
- `BaglogInvoiceLine.cost_total` tetap menjadi snapshot HPP per baris.
- `BaglogLateCost` tetap menjadi penyesuaian bertanda untuk baglog terjual.

Yang berubah:

- `ProductionOverheadItem` tidak lagi diinput manual. Tambahkan relasi ke
  `JournalLine`/`FinanceBillLine`; input baru hanya lewat finance.
- `BaglogInvoiceLine` mendapat relasi opsional ke jurnal penjualan/COGS.
- `BaglogLateCost` mendapat relasi opsional ke jurnal late cost.
- `close_overhead_month()` memposting jurnal alokasi setelah menghitung
  alokasi lot.
- Laporan HPP dan laporan keuangan harus punya tes rekonsiliasi.

### 11.1 Kunci dokumen sumber

Dokumen sumber yang sudah menghasilkan jurnal tidak boleh diedit. Tambahkan
status finance pada dokumen sumber, misalnya `pending`, `posted`, `failed`,
`not_applicable`, dan relasi opsional ke `JournalEntry`.

Aturan integrasi:

- Posting sumber dan jurnal berada dalam satu `transaction.atomic()`.
- Jika mapping belum lengkap, transaksi gagal dan dokumen sumber tetap draft.
- Jika `event_key` sudah ada, API mengembalikan jurnal lama; payload berbeda
  ditolak.
- Dokumen sumber yang sudah `posted` hanya boleh dikoreksi lewat pembalik atau
  dokumen koreksi.
- Jika fitur finance belum aktif, status `not_applicable` dan modul sumber
  berjalan seperti sekarang.
- Jangan memakai signal Django untuk posting; panggil service secara eksplisit.

Jika COGS penjualan yang sedang dikerjakan belum masuk `master`, desain ini
menjadi target integrasinya. Jangan membuat dua ledger COGS yang terpisah.

---

## 12. Migrasi dan cutover

### 12.1 Tenant baru

- Tambahkan `Feature` finance dan petakan ke paket yang berhak.
- Buat `FinanceSetting`: basis akrual, awal tahun fiskal, dan tanggal mulai.
- Saat fitur diaktifkan, salin template COA, `report_group`, mapping default,
  dan buat tahun fiskal + 12 periode.
- Buat `CashAccount` awal untuk kas dan bank; saldo nol.
- Tetapkan owner sebagai pemosting; admin/manager hanya draft dan lihat.
- Belum ada saldo awal; semua akun nol.
- Dokumen sumber setelah aktivasi wajib menghasilkan jurnal.
- Checklist aktivasi: COA lengkap, mapping lengkap, tahun fiskal ada, kas/bank
  ada, peran ada, dan halaman laporan bisa dibuka.
- Jangan mengaktifkan fitur jika mapping wajib belum lengkap.

### 12.2 Tenant yang sudah berjalan

- Cutover dilakukan **sekali** pada tanggal terakhir bulan yang dipilih, bukan
  setiap akhir bulan. Tetapkan freeze date untuk input transaksi lama.
- Jika aktivasi dilakukan di tengah bulan, saldo awal disusun per akhir bulan
  sebelumnya dan transaksi bulan berjalan diposting normal.
- Susun batch saldo awal: kas/bank per rekening, persediaan bahan, WIP/baglog,
  piutang per pelanggan, utang per pemasok, aset tetap dan akumulasi,
  serta ekuitas penyeimbang.
- Sertakan daftar pendukung piutang, utang, dan persediaan; saldo tanpa
  pendukung tidak boleh dianggap final.
- Batch harus seimbang dan disetujui owner sebelum `locked`.
- Jangan memutar ulang seluruh histori transaksi lama ke jurnal.
- Invoice/pembelian sebelum cutover cukup menjadi saldo awal agregat.
- Data uji boleh direset; data produksi tidak boleh dihapus tanpa persetujuan.
- Setelah saldo awal `locked`, perubahan hanya lewat jurnal penyesuaian.

### 12.3 Urutan teknis

1. Tambah model dan migrasi skema.
2. Seed `Feature` finance, COA, grup laporan, dan mapping untuk tenant yang
   diaktifkan.
3. Buat tahun fiskal dan periode cutover.
4. Buat batch saldo awal, validasi, setujui, lalu `locked`.
5. Aktifkan integrasi modul sumber satu per satu.
6. Jalankan rekonsiliasi dan tutup bulan pertama.
7. Simpan berita acara cutover dan daftar selisih yang disetujui.

Tidak ada migrasi destruktif ke data produksi. Data lama yang tidak bisa
dipetakan otomatis harus masuk daftar selisih cutover, bukan diabaikan.

---

## 13. Rencana implementasi bertahap

| Tahap | Isi | Hasil yang bisa diuji |
|---|---|---|
| 0 | Dokumen desain dan keputusan | Rancangan disetujui |
| 1A | Fondasi akuntansi: kebijakan, tahun fiskal, COA + grup laporan, jurnal, periode, mapping, saldo awal, hak akses, audit, constraint, seed tenant | Jurnal seimbang, buku besar, neraca saldo, saldo awal terkunci |
| 1B | Operasional: bill/payment, alokasi, kas/bank, transfer, piutang/utang, aging, laporan dasar | Bill terbayar sebagian/penuh, aging benar, rekonsiliasi |
| 2 | Integrasi material, penjualan, overhead | Jurnal sumber, COGS, late cost, dokumen sumber terkunci |
| 3 | Aset tetap dan penyusutan | Register aset dan jurnal penyusutan |
| 4 | Payroll/HR, pajak, rekonsiliasi bank | Integrasi upah, pajak, impor rekening koran |
| 5 | Pengerasan | Uji beban, audit, dokumentasi |

Setiap tahap harus menjadi PR terpisah dengan tes dan pembaruan STATUS.

---

## 14. Rencana pengujian

### 14.1 Fondasi

- Jurnal dengan total debit != kredit ditolak.
- Baris dengan debit dan kredit sekaligus ditolak.
- Akun header, akun nonaktif, dan akun tenant lain ditolak.
- Jurnal posted tidak bisa diedit/dihapus.
- Jurnal pembalik menghasilkan saldo nol.
- Periode closed menolak jurnal; tahun fiskal closed menolak semua periode.
- Idempotency key yang sama tidak membuat jurnal ganda; payload berbeda ditolak.
- Nomor jurnal/dokumen unik dan tidak dipakai ulang.
- Constraint `(tenant, code)` akun, `(tenant, period)` periode, dan
  `(tenant, source_key)` jurnal diuji di level database.
- Mapping dengan tanggal berlaku yang tumpang tindih ditolak.
- Saldo awal tidak seimbang atau memakai akun laba rugi ditolak.
- Saldo awal `locked` tidak bisa diubah; jurnal operasional setelah lock tetap
  boleh.

### 14.2 Laporan

- Neraca saldo selalu seimbang.
- Laba rugi = pendapatan - HPP - beban.
- Neraca: aset = liabilitas + ekuitas.
- Laba tahun berjalan masuk ekuitas.
- Jurnal draft tidak muncul di laporan.
- Akun dengan `report_group` berbeda muncul di baris laporan yang benar.
- Aging piutang/utang cocok dengan saldo akun kontrol per pihak.
- Buku kas/bank cocok dengan saldo `CashAccount` dan jurnal.

### 14.3 Integrasi

- Beli bahan Rp1.000.000: persediaan +1.000.000, kas/utang -1.000.000.
- Pakai bahan Rp400.000: WIP +400.000, persediaan -400.000.
- Jual baglog Rp2.000.000 dengan HPP Rp1.200.000: piutang +2.000.000,
  pendapatan +2.000.000, COGS +1.200.000, persediaan -1.200.000.
- Bayar pelanggan Rp2.000.000: kas +2.000.000, piutang -2.000.000.
- Alokasi overhead Rp500.000: WIP/persediaan/COGS +500.000, kontrol -500.000.
- Late cost positif/negatif menyesuaikan COGS tanpa menimpa snapshot.
- Penyusutan aset kantor Rp200.000: beban +200.000, akumulasi +200.000.
- Penyusutan aset produksi Rp200.000: kontrol overhead +200.000, akumulasi +200.000.
- Transfer kas Rp1.000.000: kas -1.000.000, bank +1.000.000, tanpa laba rugi.

### 14.4 Operasional dan kontrol

- Bill Rp1.000.000 dibayar Rp400.000: status `partially_paid`, sisa utang
  Rp600.000, tidak ada jurnal alokasi tambahan.
- Satu pembayaran Rp1.000.000 dialokasikan ke dua bill; total alokasi sama
  dengan jumlah kedua bill dan tidak boleh melebihi pembayaran.
- Kelebihan bayar menjadi uang muka, bukan saldo negatif.
- Tutup bulan gagal jika rekonsiliasi `pending`/`difference` tanpa persetujuan.
- Tutup tahun memindahkan laba tahun berjalan ke laba ditahan dan menolak
  jurnal baru di tahun itu.
- Audit log mencatat posting, reversal, perubahan mapping, saldo awal, dan
  tutup periode; tidak bisa dihapus.
- Admin/manager tidak bisa posting, reversal, atau tutup; owner bisa.
- Cutover hanya sekali; batch saldo awal kedua ditolak.
- Dokumen sumber posted tidak bisa diedit; percobaan edit ditolak.
- Dua request posting bersamaan tidak menghasilkan jurnal ganda.

### 14.5 Isolasi dan UI

- Tenant B tidak bisa membaca/mengubah akun, jurnal, bill, aset tenant A.
- Halaman finance menolak pengguna tanpa fitur.
- Form memakai modal, toast, dan `AngkaInput`.

---

## 15. Keputusan

### 15.1 Sudah diputuskan

| Area | Keputusan |
|---|---|
| Akuntansi biaya | Full absorption; overhead produksi masuk persediaan/COGS |
| Overhead | Input biaya pindah ke finance; periode overhead menjadi alokasi |
| Cost center | Ditentukan per baris bill, bukan per tenant |
| Aplikasi | App `finance/` terpisah dari `tenancy/` |
| Penyusutan | Garis lurus, mulai bulan berikutnya, satu bulan penuh |
| COGS PR #7 | Snapshot HPP sudah ada; jurnal penjualan sudah ada; jurnal late cost belum |
| Tahun fiskal | Januari–Desember |
| Cutover | Sekali pada akhir bulan yang dipilih; bukan setiap akhir bulan |
| Peran sensitif | Posting, reversal, tutup, COA/mapping, dan saldo awal hanya owner |

### 15.2 Masih terbuka

| No | Keputusan | Saran | Dampak |
|---|---|---|---|
| 1 | Bulan/tahun cutover per tenant | Pilih akhir bulan sebelum go-live; data uji boleh direset | Menentukan saldo awal dan lock |
| 2 | Daftar `report_group` final | Pakai daftar di §4.1; tambah hanya jika laporan butuh | Bentuk neraca/laba rugi |
| 3 | Aging piutang/utang | Dihitung dari jurnal + dokumen + alokasi; belum tabel ledger terpisah | Kompleksitas query dan rekonsiliasi |
| 4 | Jatuh tempo invoice penjualan | Tambah `due_date` saat integrasi | Akurasi aging piutang |
| 5 | Rekonsiliasi bank otomatis | Di luar v1; status manual dulu | Ruang lingkup kas/bank |
| 6 | Pajak dan payroll | Di luar v1 | Ruang lingkup |

Keputusan 15.1 sudah disetujui pemilik pada 2026-12-02. Butir 15.2 tidak
menghalangi fondasi COA/jurnal, tetapi harus dijawab sebelum cutover dan
sebelum integrasi penjualan.

---

## 16. Referensi kode

Kode saat ini yang akan terhubung:

- `tenancy/models.py` — `ProductionOverheadPeriod`, `ProductionOverheadItem`,
  `BaglogInvoiceLine`, `BaglogLateCost`, `MaterialPurchase`, `ProductionMachine`.
- `tenancy/domain/production/overhead.py` — tutup overhead dan alokasi.
- `tenancy/domain/sales/baglog_orders.py` — pesanan, invoice, pembayaran.
- `tenancy/domain/sales/baglog_costs.py` — snapshot HPP dan late cost (bila sudah ada).
- `tenancy/domain/inventory/material_stock.py` — mutasi dan nilai persediaan bahan.
- `tenancy/view_modules/` — halaman produksi, material, penjualan, laporan.
- `core/` — fungsi murni untuk validasi jurnal, pembulatan, dan penyusutan.

Target kode baru:

- `finance/` — model, service, view, template, dan migrasi.
- `finance/api.py` — kontrak posting untuk modul sumber.
- `finance/domain/posting.py` — aturan jurnal per event.
- `finance/domain/reports.py` — buku besar, laba rugi, neraca.
- `core/accounting.py` — validasi double-entry dan jadwal penyusutan murni.

---

## 17. Ringkasan satu paragraf

Modul keuangan menjadi buku besar double-entry milik tenant. Modul material,
produksi, penjualan, dan HR mengirim event/dokumen sumber; finance memposting
jurnal yang seimbang. HPP per lot tetap dihitung di subledger biaya dan
dijembatani ke akun kontrol persediaan/WIP/COGS. Overhead produksi tidak lagi
diinput manual di halaman produksi; biaya masuk lewat finance, lalu periode
overhead hanya mengalokasikan pool ke lot. Fondasi finance mencakup tahun
fiskal, saldo awal terkunci, COA bergrup laporan, tagihan dan alokasi
pembayaran, kas/bank, aging piutang/utang, audit log, serta constraint dan
kunci konkurensi. Semua laporan formal dibangun dari jurnal posted, dan setiap
subledger wajib direkonsiliasi dengan akun kontrolnya.