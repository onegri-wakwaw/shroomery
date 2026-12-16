# Catatan Induk — Miselium / Shroomery

Diperbarui: 2026-12-16. Dokumen acuan untuk aturan, keputusan, domain, dan peta
teknis. Status pengujian dan rencana dekat ada di [STATUS.md](STATUS.md);
standar UI di [ATURAN-UI-GLOBAL.md](ATURAN-UI-GLOBAL.md) dan
[KOMPONEN-UI.md](KOMPONEN-UI.md); desain biaya rinci di
[DESAIN-BIAYA-PRODUKSI.md](DESAIN-BIAYA-PRODUKSI.md); desain penjualan jamur
segar di [DESAIN-PENJUALAN-JAMUR-SEGAR.md](DESAIN-PENJUALAN-JAMUR-SEGAR.md);
desain Portal Pelanggan di
[DESAIN-PORTAL-PELANGGAN.md](DESAIN-PORTAL-PELANGGAN.md); checklist uji konsol
platform di [UJI-MANUAL-ADMIN-PLATFORM.md](UJI-MANUAL-ADMIN-PLATFORM.md);
integrasi perangkat di [INTEGRASI-PERANGKAT.md](INTEGRASI-PERANGKAT.md).

## 0. Cara memakai dokumen

- **[KEPUTUSAN]** mengikat dan tidak diubah tanpa bertanya ke pemilik.
  **[SARAN]** menunggu persetujuan. **[TERBUKA]** belum diputuskan.
- Urutan kebenaran: kode + tes yang benar-benar dijalankan > keputusan pemilik
  terbaru > dokumen ini > dokumen rinci.
- Dokumen tidak boleh mengklaim "tes lulus" tanpa eksekusi; angka terakhir ada
  di STATUS.md.
- Sumber kebenaran teknis: `tenancy/models.py`, `tenancy/urls.py`,
  `tenancy/services.py`, `tenancy/context_processors.py`,
  `tenancy/management/commands/seed_catalog.py`, dan tes.

## 1. Identitas

| Lapisan | Nama |
|---|---|
| UI (header, judul, tombol) | **Miselium** |
| Footer / halaman Tentang | **Miselia Perkasa Mushroom** |
| Repo, package, path teknis | **shroomery** |

Tagline: *Budidaya terkelola* / *Hasil terukur* (dua baris).

Produk: SaaS multi-tenant untuk pembudidaya jamur skala kecil–menengah. Fokus
pada HPP per lot dan pelacakan baglog dari mixing sampai kumbung, bukan ERP
umum. Jenis jamur awal: Tiram Putih, Tiram Coklat, Jamur Kuping. Model bisnis:
klien mendaftar, admin platform menyetujui, lalu memakai server bersama.

### Keputusan UI mobile

**[KEPUTUSAN] UI mobile memakai aplikasi Android native (Kotlin)**, bukan PWA.
Web server-rendered tetap menjadi UI untuk desktop, admin tenant, dan platform.
Aplikasi native memakai REST API `/api/...` (token + `X-Tenant-ID`), sehingga
kelengkapan dan kestabilan API menjadi prasyarat. Pengembangan masuk Fase 8
ROADMAP; iOS belum diputuskan.

### Keputusan perangkat, absensi, dan payroll

**[KEPUTUSAN]** Perangkat absensi memakai skema **BYOD**: tenant membeli dan
merawat mesin, platform menyediakan daftar model yang didukung dan dukungan
integrasi. Pekerja terdiri dari **harian dan borongan**, dengan **kasbon**.
Payroll menghitung **PPh 21/BPJS** hanya bila tenant mengaktifkannya; fitur itu
dapat dimatikan per tenant. IoT memakai alert real-time dan jadwal penyiraman
lokal yang dapat di-override dari cloud. Arsitektur, batas data pribadi, dan
kriteria pilot ada di [INTEGRASI-PERANGKAT.md](INTEGRASI-PERANGKAT.md).

Akuntansi umum sudah mulai lewat modul **Keuangan**; yang masih ditunda:
analitik ad-hoc dan aplikasi iOS. Absensi/payroll masuk Fase 5 ROADMAP,
aplikasi Android native Fase 8, dan IoT kumbung Fase 9.

## 2. Stack dan struktur

- **Backend:** Django 6.1.x (`requirements.txt`: `>=6.1,<6.2`), Django REST
  Framework untuk API aplikasi Android native (Kotlin).
- **Frontend:** Django Templates, AlpineJS, TailwindCSS, HTMX, cleave-zen.
  Formatter angka ada di `tenancy/static/tenancy/app.js` (`window.Angka`).
- **Database:** PostgreSQL (pengembangan dan produksi; lokal lewat
  `compose.yaml`). SQLite hanya jalur cadangan eksplisit `DB_ENGINE=sqlite`;
  MariaDB/MySQL bukan target baru. CI menjalankan seluruh suite di PostgreSQL.
- **Berkas tambahan:** `openpyxl` (impor/ekspor Excel), `qrcode` (QR rak),
  `weasyprint` (PDF server-side; butuh Pango di sistem).

```text
config/            settings.py (env, DB, cache), urls.py
core/              Python murni: angka, inoculation, sterilization,
                   material_costing, machine_costing + tesnya
tenancy/             aplikasi tenant: model, middleware, URL, API, dan katalog fitur
  domain/production/ aturan mixing, logging, mesin, sterilisasi, inokulasi, overhead
  domain/inventory/  saldo material, pembelian, dan stok baglog/rak
  domain/sales/      pesanan baglog, HPP penjualan, dan late cost
  domain/reports/    laporan HPP dan periode laporan
  domain/tenants/    ekspor dan purge data tenant
  forms/             input; subpaket production/, inventory/, sales/ mengikuti domain
  view_modules/      HTTP handlers per area; production/ mengelompokkan fase
  templates/tenancy/ semua template dan partials
  static/tenancy/    app.css, app.js, input.css, vendor/
  migrations/        migrasi domain tenant
  tests/             tes domain, UI, dan integrasi
finance/             aplikasi buku besar, jurnal, periode, laporan, dan tes
db/                  SQL kanonik PostgreSQL 16 (RLS), tidak dijalankan Django
docs/                panduan, keputusan, status, dan rancangan proyek
```

`core/` tidak boleh mengimpor Django. `tenancy/` mengurus ORM, tenant,
transaksi, lalu memanggil `core/`.

## 3. Aturan keras

1. `core/` Python murni. Semua uang dan jumlah memakai `Decimal`. View memuat
   data → memanggil `core`/layanan → menyimpan dalam satu `transaction.atomic()`.
2. Biaya yang sudah keluar tidak hilang. Reject dan kontaminasi dibagi ke unit
   yang selamat; nilai kerugian hanya MEMO (jangan dijumlahkan dua kali). Lot
   tidak digabung, hanya dipecah; sterilisasi merata-ratakan tertimbang per run.
3. Setiap logika biaya baru wajib punya tes dari angka yang bisa dihitung tangan.
4. Isolasi tenant **eksplisit**: tidak ada `TenantModel` dan tidak ada manager
   yang memfilter otomatis. Setiap query data tenant menyertakan
   `tenant=request.tenant` (atau `tenant_id`). Dekorator
   `tenancy/view_modules/access.py` hanya menjaga akses, bukan isi query.
   Setiap view baru wajib punya tes lintas tenant (tenant B tidak bisa membaca
   atau mengubah data tenant A). Hindari `bulk_create` dan `raw()`.
5. Operasi yang mengubah stok atau lot: dalam transaksi dan
   `select_for_update()` pada baris yang dibaca lalu ditulis.
6. Migrasi di-commit; jangan mengedit migrasi yang sudah diterapkan.
7. Jangan commit rahasia (`SECRET_KEY`, kredensial DB, `.env`).
8. Kerja lewat cabang, lalu PR/review; bukan langsung ke `main`.
9. DRY: aturan domain punya satu sumber kebenaran. Jangan menyatukan aturan
   yang kebetulan mirip.
10. Semua form operasional setelah login memakai modal 900 px. Pencarian/filter
    GET, logout, dan ganti tenant dikecualikan. Halaman publik memakai pola
    halaman biasa.
11. Notifikasi hasil tindakan memakai toast global. Dilarang `alert()`,
    `confirm()`, `prompt()`. Error validasi tampil dekat field.
12. Semua input angka memakai `AngkaInput`/`data-angka` + `window.Angka`
    (cleave-zen); parser server hanya `core/angka.py`. Dilarang
    `parseFloat`/`parseInt` pada tampilan angka.

## 4. Keputusan pemilik

### 2026-11-03

- Nama produk Miselium; badan usaha Miselia Perkasa Mushroom.
- Format angka global: titik ribuan, koma desimal, pustaka cleave-zen, satu
  parser Python (`core/angka.py`).
- M3 (bahan/ledger, resep, overhead) dikerjakan sebelum UI M1/M2.
- Overhead umum dialokasikan per baglog yang diproduksi bulan itu.
- Tenaga kerja rutin masuk overhead bulanan; upah borongan yang bisa
  ditelusuri ke lot boleh menjadi biaya langsung. Payroll penuh ditunda.
- Form setelah login memakai modal lebar seragam.

### 2026-11-04

- Stack: Django + AlpineJS + TailwindCSS + HTMX. Tanpa Node/PHP di server.
- Multi-tenant dengan fitur modular per paket; tenant hanya melihat modul
  dalam paketnya.
- Kerangka halaman: sidebar collapsible; topbar berisi judul, info halaman,
  dan avatar; setiap menu memakai grid tiga baris (metrik, aksi/filter, data).
- Portal pelanggan: Stok Jamur, Pesanan, histori transaksi, harga per
  pelanggan. Tidak menampilkan HPP, lot internal, reject, atau overhead.
- QR dipasang di level rak. Modul baglog bernama **Manajemen Baglog**.
  Rak Kumbung bersifat varietas-agnostik: master rak tidak menyimpan varietas;
  varietas berasal dari lot inokulasi yang dipilih saat transfer dan otomatis
  tercatat pada ledger per lot. Karena itu satu rak dapat menampung beberapa
  varietas, dan varietas yang tampil merupakan ringkasan stok lot aktual.
- Status tenant: ditangguhkan/ditolak; penghapusan permanen hanya lewat alur purge dua langkah (lihat §9).

### 2026-11-08

- Klasifikasi bahan (bibit/baglog/keduanya) dikelola tenant.
- Urutan menu Produksi Baglog: Mixing → Logging → Sterilisasi → Inokulasi.

### 2026-11-30

- Palet krem–hijau hutan menjadi token proyek di `input.css` (`:root`, kanal
  RGB) dan dipetakan di `tailwind.config.js`. `fern` = `#4F7356` = `brand-600`.
  Halaman publik memakai palet ini; area setelah login tetap `brand` + `slate`.

### 2026-12-04

- Kategori mesin tenant memiliki nama fleksibel dan fungsi proses yang
  tervalidasi. Jenis energi tenant memiliki satuan, label harga dinamis,
  konsumsi per jam pada mesin, serta satu metode biaya: tarif atau stok
  material. Run baru menyimpan snapshot; data historis tidak dihitung ulang.
- Sterilisasi mencatat durasi (default 8 jam, dapat diedit), wajib memilih
  mesin untuk kapasitas run, serta satu atau beberapa lot Logging dengan saran
  FIFO. Kapasitas run dapat diturunkan dari maksimum mesin, tidak dapat
  dilampaui; konsumsi energi dikali durasi. Umur ekonomis baru dalam bulan;
  data tahun lama dikonversi tanpa mengubah snapshot biaya.

### 2026-12-02

- Keuangan menjadi buku besar pusat dengan **double-entry**: COA, jurnal,
  buku besar, laba rugi, neraca, serta aset dan penyusutan.
- Modul lain mengirim event/dokumen sumber ke finance; modul sumber tidak
  menulis jurnal langsung.
- Overhead produksi menjadi lapisan alokasi; input biaya sewa, listrik, air,
  internet, dan upah pindah ke finance.
- Default arsitektur disetujui: app `finance/` terpisah, full absorption,
  `cost_center` per baris bill, penyusutan mulai bulan berikutnya, dan PR COGS
  #7 ditahan sampai fondasi finance selesai.
- Fondasi operasional ditambahkan ke rancangan: tahun fiskal/tutup tahun,
  `report_group`, mapping berversi, saldo awal terkunci, piutang/utang dan
  aging, alokasi pembayaran, kas/bank dan transfer, matriks peran + audit log,
  constraint/konkurensi, onboarding tenant, serta kunci dokumen sumber.
- Tahun fiskal disetujui **Januari–Desember**. Cutover dilakukan **sekali**
  pada akhir bulan yang dipilih, bukan setiap akhir bulan; bulan/tahun cutover
  per tenant masih terbuka.
- Posting, reversal, tutup buku, perubahan COA/mapping, dan saldo awal hanya
  untuk **owner**. Admin/manager boleh membuat draft dan melihat.
- Penjualan baglog memakai stok Kumbung. HPP per baglog dibekukan pada baris
  tagihan; tutup overhead mencatat **late cost bertanda** tanpa menimpa snapshot.
  Tagihan terbit dan pembayaran membuat jurnal keuangan (piutang/pendapatan/HPP,
  lalu kas/piutang); late cost belum dijurnal.
- UI laporan keuangan disederhanakan: dashboard menonjolkan Laba Rugi,
  Neraca, dan Neraca Saldo; Buku Besar menjadi rincian. Laporan tetap hanya
  memakai jurnal posted, dan belum mencakup overhead/upah produksi sepenuhnya.
  Arus kas dan aging ditunda sampai sumber datanya lengkap. Rincian di
  [DESAIN-KEUANGAN.md](DESAIN-KEUANGAN.md).

### 2026-12-16

- Build CSS beralih ke **Tailwind CSS v4** (CSS-first): konfigurasi hidup di
  `tenancy/static/tenancy/input.css` (`@theme`, `@source`,
  `@custom-variant dark`); `tailwind.config.js` dihapus. Palet token dan
  slot semantik tidak berubah. Aset runtime (Alpine, Cleave-Zen, HTMX)
  di-self-host dengan versi tersemat; Node hanya dipakai saat build, bukan
  di server.

## 5. Domain produksi dan prinsip biaya

```text
Mixing/Logging → Sterilisasi → Inokulasi → Inkubasi → Transfer kumbung → Panen
   (lot MX)        (lot S)     (lot per jenis)                      (kg)
Bibit: F0 (media PDA) → F1 → F2 → inokulasi baglog
```

| Istilah | Arti |
|---|---|
| Baglog | Kantong media tanam. |
| Lot | Kelompok baglog hasil satu proses dengan HPP per baglog sendiri. |
| Mixing/Logging | Pencampuran bahan + overhead mesin menjadi N baglog. |
| Sterilisasi | Per kapasitas sterilizer; lot bisa terpecah, run bisa memuat beberapa lot. |
| Inokulasi | Memasukkan bibit; hasil dibagi per jenis jamur. |
| Kumbung | Ruang budidaya (inkubasi dan fruiting). Jangan sebut "kebun". |
| HPP | Harga pokok produksi per unit. |
| Reject / Kontaminasi | Baglog rusak / terserang jamur lain. |
| Opname | Hitung fisik untuk mencocokkan saldo. |
| F0/F1/F2 | Tahapan produksi bibit. |

Prinsip biaya **[KEPUTUSAN]**:

1. `HPP = total biaya fase / unit selamat (qty_in - reject)`.
2. Nilai kerugian reject hanya MEMO; sudah termasuk di HPP unit selamat.
3. Biaya dibawa maju per unit dari fase ke fase.
4. Beberapa lot dalam satu run sterilisasi dirata-ratakan tertimbang per run.
5. Tiga lapisan: bahan langsung, biaya energi mesin per run yang disnapshot,
   dan overhead umum bulanan (sewa, penyusutan, listrik non-mesin, upah rutin).
   Energi mesin per tenant memakai satu metode biaya: tarif atau stok material;
   bila sumbernya stok, konsumsi otomatis mengurangi saldo.
6. Overhead umum: HPP sementara memakai tarif bulan lalu, final saat tutup
   bulan.
7. Setelah inokulasi: `biaya keluar / baglog hidup`.
8. Semua uang `Decimal`.
9. Mixing punya dua mode: **resep** (estimasi baglog dari bahan acuan, qty
   non-acuan dikunci) dan **manual** (tanpa resep, estimasi baglog wajib
   diisi operator).
10. Mesin dan kategori ditentukan tenant. Nama kategori fleksibel, tetapi
    fungsi proses divalidasi: Mixing, Logging, Sterilisasi, Inokulasi, atau
    non-produksi/Fruiting. Mesin non-produksi masuk pool Fruiting, bukan HPP
    baglog. Jenis energi tenant memiliki nama, satuan, label harga dinamis,
    konsumsi per jam pada mesin, dan satu metode biaya: tarif atau stok material.
    Mesin tanpa energi dapat dipakai tanpa biaya energi.
11. Pemakaian mesin yang dipilih operator disimpan pada snapshot immutable;
    perubahan master atau tarif tidak menghitung ulang histori. Untuk mesin
    berenergi pada Mixing, Logging, dan Inokulasi, pemilihan mesin opsional dan
    durasi dihitung dari jumlah / throughput. Mesin tanpa energi boleh tidak
    memiliki throughput; jika tidak ada mesin terpilih, tidak ada baris
    pemakaian. Sterilisasi wajib memakai mesin untuk menentukan kapasitas dan
    durasi eksplisit yang dapat diedit, default 8 jam.
12. Biaya energi masuk agregat biaya mesin tepat satu kali. Di Sterilisasi,
    metode tarif masuk `direct_cost`, metode stok masuk `material_cost` sambil
    memotong stok dengan biaya rata-rata terkunci. Di Mixing, Logging, dan
    Inokulasi, biaya energi masuk `machine_overhead`; konsumsi stok tetap
    membuat mutasi, tetapi tidak ditambahkan lagi sebagai bahan pendukung.
    Kuantitas energi = konsumsi per jam × durasi. Energi otomatis tidak boleh
    dicatat ulang sebagai material manual.
13. Operator memilih satu atau beberapa lot Logging untuk run Sterilisasi;
    sistem menyarankan kuantitas FIFO yang dapat diubah, dan memvalidasi saldo
    lot serta kapasitas run. Kapasitas default mengikuti mesin, dapat
    diturunkan per run, tetapi tidak boleh melampaui kapasitas maksimum mesin.
    Reject harus menyisakan baglog baik.
14. Umur ekonomis mesin baru diinput dalam bulan. Penyusutan tetap masuk pool
    overhead produksi bulanan, bukan biaya energi per run. Nilai tahun lama
    yang positif dikonversi menjadi tahun × 12; nilai null/nol tidak diisi
    otomatis. Konversi tidak mengubah biaya historis.
15. Pada Logging, bahan baku fase Logging dapat ditandai
    `follows_baglog_count` dengan faktor `quantity_per_baglog`. Jumlahnya
    dihitung server dari Jumlah Baglog Aktual, bukan dari nama bahan; cincin,
    tali, atau bahan baku lain memakai aturan yang sama. Faktor per baglog
    menangani satuan berbeda (mis. 1 cincin/baglog atau 0,25 m tali/baglog).
16. Satu bahan boleh memiliki lebih dari satu fase produksi
    (`production_phases`). Contoh: Majun adalah bahan pendukung yang dipakai
    di Inokulasi dan Logging. Logging menerima bahan baku dan bahan pendukung
    yang terdaftar pada fase Logging; aturan `follows_baglog_count` tetap
    hanya berlaku untuk bahan baku.
17. Biaya mesin Inokulasi hanya dari mesin fungsi Inokulasi yang dipilih;
    biaya mengikuti snapshot energi dan dibagi proporsional menurut baglog
    yang diproses, bukan baglog baik. Tanpa mesin terpilih, tidak ada biaya
    mesin. Bahan pendukung tetap dibagi menurut baglog baik.
18. Satuan awal tenant mengikuti `DEFAULT_UNITS` di
    `tenancy/view_modules/common.py`: `Kg`, `liter`, `pcs`, `Pack`, `Karung`,
    `Paket`, `Botol`, `Tabung`, dan `Roll`. Daftar ini mengikuti data
    produksi lama ditambah `Roll` (plastik baglog dan tali yang dijual per
    gulungan); gram, mililiter, dan baglog tidak didaftarkan otomatis
    karena bukan satuan beli yang dipakai pembudidaya pada data acuan.

19. Overhead produksi diinput sebagai item draft per bulan. Kategori yang
    tersedia: sewa, listrik/air/internet, penyusutan, tenaga kerja produksi,
    administrasi, dan lain-lain. Listrik mesin tidak boleh dimasukkan lagi
    karena sudah dihitung pada run produksi. Tutup bulan dilakukan owner,
    memerlukan minimal satu item dan satu Logging, lalu membagi pool ke qty
    Logging. Sebelum tutup, HPP memakai tarif final terakhir sebagai
    provisional; bulan pertama memakai 0. Saat tutup, selisih pool final
    terhadap provisional disimpan sebagai true-up per periode dan per
    Logging. HPP final memakai nominal aktual, bukan provisional ditambah
    true-up. Periode `final` mengunci item dan Logging bulan itu; tidak ada
    reopen pada v1. Late cost penjualan baglog sudah tercatat append-only;
    jurnal finance untuk late cost dan penyesuaian nilai stok belum ada.

### Contoh angka emas

Angka ini dipakai di tes (`core/test_*.py`, `tenancy/tests/`).

| Kasus | Hitungan | Hasil |
|---|---|---|
| Sterilisasi run 1 | Lot A 1000 @500, ambil 600, biaya 300/baglog | 800/baglog; sisa A 400 @500 |
| Sterilisasi run 2 | 400 dari A (@500) + 600 dari B (@550), biaya 300 | (400×800 + 600×850)/1000 = **830** |
| Sterilisasi + reject | 600 @500 + 300, reject 10 | 480.000 / 590 = **813,56**; memo 8.000 |
| Inokulasi | 1000 @850, 20 botol F2 @8000, reject 20 | 1.010.000 / 980 = **1.030,61**; memo 20.200 |
| Inokulasi + mesin | 1000 @850, 10 bibit @8000, penunjang 40.000, mesin 200, reject 20 | 970.200 / 980 = **990** |
| Inokulasi per jenis | 1000 @850; TP 600 (12 botol, reject 6), JK 400 (8 botol), penunjang 40.000 sebanding | TP **1.060,61**; JK **1.050** |
| Mesin listrik | 1 HP, efisiensi 85%, 500 baglog/jam, 500 baglog, Rp1.500/kWh | 0,877647 kWh; **Rp1.316,4706**; **Rp2,6329/baglog** |
| Mesin BBM | 1,2 L/jam, 500 baglog/jam, 1.000 baglog, Rp6.800/L | 2,4 L; **Rp16.320**; **Rp16,32/baglog** |
| Biaya F1 → F2 | F1 Rp4.000, 1 botol F1 menjadi 50–60 F2 | **80**–**66,67** per botol |
| Overhead umum | 3.000.000/10.000 vs 3.200.000/8.000 | sementara **300**, final **400**; HPP 1000 → **1.100** |
| Mixing | bahan 450.000 + mesin 13.500, 1000 baglog | **463,50**; reject 50 tanpa mesin → **473,68** |
| Saldo/opname | terima 980; pindah 900 + kontaminasi 20 | inkubasi 60, kumbung 900; fisik 55 = **-5** |
| HPP efektif | 1.010.000 / 955 | **1.057,59** |
| Alur penuh | mixing 1000 @500 → steril @800 → inokulasi 20 botol @8000, reject 20 → pindah 950 + kontaminasi 30 | 960.000 / 950 = **1.010,53** |

Angka dari pemilik: F1 Rp4.000; 1 F1 → 50–60 F2; contoh bibit 20 botol
@8000; kapasitas sterilizer 600 dari 1000 baglog. Lama inkubasi, tarif mesin,
dan botol per baglog di tes adalah ilustrasi; minta data nyata sebelum
menetapkan standar.

### Ledger bahan dan pembelian

- Stok bertambah saat barang **diterima**, bukan saat faktur dicatat. Pemasok
  boleh kosong untuk pembelian tunai.
- Setiap perubahan stok lewat pergerakan bahan (masuk/keluar/opname), bukan
  edit angka saldo.
- Uang dijumlahkan di Python dengan `Decimal`, bukan `Sum` database.
- Impor Excel stok awal memakai klasifikasi bahan dan fase produksi tenant.
  Template menyediakan dua kolom fase agar satu bahan dapat masuk ke dua fase.

### Bibit, mesin, dan overhead

- Bibit F0/F1/F2 punya lot dan pergerakan sendiri; inokulasi memakai FIFO.
  Klasifikasi bahan menentukan mana yang boleh dipakai di fase mana
  (`filter_materials_for_production`).
- Master mesin/energi legacy tetap dipertahankan untuk kompatibilitas. Kategori,
  jenis energi, tarif tenant, pemetaan mesin, serta snapshot `MachineUsage` sudah
  tersedia untuk transaksi Sterilisasi, Mixing, Logging, dan Inokulasi dengan
  mesin `READY`; migrasi belum diterapkan ke produksi dan data legacy ambigu
  tidak di-backfill. Rincian ada di §4 dan `STATUS.md`.
- Overhead umum diinput sebagai draft bulanan. Tutup bulan (owner) membagi
  pool ke qty Logging dan menyimpan snapshot `ProductionOverheadAllocation`;
  laporan HPP menambahkan porsi overhead lewat Logging sumber. Tarif
  provisional dan true-up HPP sudah diimplementasikan. Keputusan: tidak ada
  reopen pada v1, koreksi dilakukan bulan berikutnya.
- Satu bulan dapat punya dua pool overhead (`ProductionOverheadPeriod.scope`):
  `baglog` (default, alokasi ke Logging) dan `fruiting` (alokasi per kg panen
  jamur segar). Tutup bulan fruiting mengunci tarif per kg dan mencatat selisih
  terhadap tarif provisional sebagai `HarvestCostAdjustment` bertanda; snapshot
  `oh_per_kg` panen tidak ditimpa. Jurnal GL untuk true-up fruiting belum ada.
- Penjualan jamur segar terbit langsung tanpa pesanan/reservasi (Q9). Baris
  tagihan membekukan HPP rata-rata berjalan per lot beserta basisnya
  (`cost_basis_kg` + `cost_basis_total`), sehingga true-up tarif fruiting
  menjadi `MushroomLateCost` bertanda tanpa mengubah snapshot. Stok jamur per
  lot diturunkan dari panen dikurangi terjual dan write-off; tidak ada tabel
  stok terpisah. Write-off busuk keluar dari 1330, afkir baglog akhir siklus
  keluar dari 1320, keduanya dibebankan ke 6180. Jurnal late cost belum ada.
- Rekap bulanan Jamur Segar hidup di tab "Rekap Bulanan" halaman penjualan
  (`/production/mushroom/sales/?month=YYYY-MM`): kg panen, tarif fruiting,
  HPP/kg rata-rata, kg terjual, pendapatan, HPP, margin, dan write-off untuk
  12 bulan terakhir; bulan tanpa aktivitas dilewati. Kartu "Jamur Segar" di
  dashboard hanya muncul bila fitur `mushroom-sales` aktif.

## 6. Format angka

- Tampilan: titik ribuan, koma desimal. Rupiah 0 desimal.
- Satu parser JS: `window.Angka` di `tenancy/static/tenancy/app.js`
  (cleave-zen dari CDN). Satu parser Python: `core/angka.py`.
- Input memakai `AngkaInput`/`data-angka`; preset menentukan desimal dan
  batas. Jangan membuat formatter per halaman. Preset resmi: `rupiah`,
  `selisih`, dan `int` 0 desimal; `uang` 2 desimal; `qty` dan `tarif` 4
  desimal; `takaran` 6 desimal. Daftar ini harus sama antara
  `tenancy/forms/angka.py` dan `scales` di `window.Angka`.
- Jalur buku besar memakai `uang` 2 desimal karena nominal akuntansi
  menyimpan sen; harga operasional dan HPP memakai `rupiah` 0 desimal.
- `window.Angka.format`/`formatInteger` adalah formatter tampilan untuk nilai
  kanonik (titik desimal); jangan memakai `Intl.NumberFormat` langsung di
  halaman atau membuat formatter lokal.
- Saat pengguna mengetik, wrapper memanggil `window.Angka.sanitizeInput` untuk
  membuang titik ribuan sebelum cleave-zen memformat ulang. Jangan menafsirkan
  titik hasil ketikan sebagai desimal; desimal diketik dengan koma.
- Tes emas format angka dan tes ketik/hapus input ada di
  `tenancy/tests/test_ui.py`.

## 7. UI global

- Modal form 900 px (desktop ≥1024 px), header/footer tetap, isi menggulir.
- Toast global untuk hasil tindakan; error validasi berupa tooltip dekat field.
- Sidebar collapsible, topbar judul + info + avatar, konten grid tiga baris.
- Ikon lewat `partials/icon.html`; tombol aksi memakai ikon `plus`, bukan
  karakter "＋".
- Dropdown unik mencegah pilihan ganda pada satu halaman.
- Rincian kelas, token warna, dan komponen ada di ATURAN-UI-GLOBAL.md dan
  KOMPONEN-UI.md. Jangan menduplikasi aturan di dokumen ini.

## 8. Multi-tenant, paket, dan langganan

- `TenantContextMiddleware` hanya memasang tenant yang benar-benar diikuti
  pengguna (`Membership` aktif, tenant berstatus aktif), tidak pernah dari ID
  mentah.
- Hak akses: `tenant_required`, `tenant_role_required` di
  `tenancy/view_modules/access.py`. Peran: owner, admin, staf.
- Hak fitur: `feature_enabled(tenant, code)` di `tenancy/services.py`.
  Fitur `is_core` selalu aktif; selain itu butuh langganan aktif/trial atau
  add-on yang masih berlaku. Akses induk tidak otomatis memberi akses anak.
- Menu sidebar dibangun dari tabel `Feature` (induk/anak, `sort_order`) di
  `context_processors.py`, dipetakan ke nama rute lewat `route_map`, dan
  di-cache 300 detik per pengguna/tenant. Cache dibersihkan lewat
  `tenancy/services.py`.
- Katalog fitur & paket diisi `python manage.py seed_catalog`.
- Aksi keuangan sensitif (posting, pembalik, tutup periode, ubah COA/mapping,
  dan saldo awal) hanya owner; admin/manager boleh membuat draft dan melihat.

| Paket | Isi |
|---|---|
| **Basic** | dashboard, stock-material, settings, production-baglog (mixing, logging, sterilisasi, inokulasi), baglog-stock, sales, finance |
| **Pro** | Basic + hr, seed-production, customer |
| **Premium** | semua fitur aktif |

Fitur `dashboard`, `stock-material`, dan `settings` bertanda `is_core` sehingga
selalu tersedia.

Portal pelanggan adalah lapisan terpisah: isolasi dua tingkat (tenant dan
pelanggan). Portal tidak boleh menampilkan HPP, lot internal, reject, atau
overhead.

### 2026-12-16 — keputusan Portal Pelanggan

- **Alur**: tidak ada model pesanan/approval pesanan. Setelah panen diposting,
  pelanggan diberi tahu lewat *in-app notification* (web dan Android), lalu
  pelanggan **membeli langsung** di portal; pembelian itu langsung menjadi
  tagihan (konsisten tagihan langsung DESAIN-PENJUALAN-JAMUR-SEGAR Q9).
- **Akun**: satu akun global per pelanggan (Django `User` + profil `Customer`).
  Pelanggan sendiri memilih tenant yang dipakai, tetapi akses **wajib
  disetujui tenant**; akun portal tidak bisa masuk ke workspace staf dan akun
  staf tidak bisa masuk ke portal.
- **Pembayaran**: transfer (unggah bukti transfer) dan bayar di tempat (COD)
  keduanya didukung; bukti transfer tidak pernah membukukan kas sendiri.
- **Stok portal**: kg tersedia per jenis (agregat seluruh lot), tanpa lot,
  HPP, reject, write-off, atau overhead.
- **Paket**: fitur `portal-customer` di paket **Premium**.
- Detail lengkap: [DESAIN-PORTAL-PELANGGAN.md](DESAIN-PORTAL-PELANGGAN.md).

Implementasi **PR-1** (2026-12-16): model `PortalAccount` (satu akun global
per pelanggan: Django `User` + profil `Customer`) dan `PortalTenantAccess`
(status `pending` → `approved` / `rejected` / `revoked`) dengan migrasi
`tenancy/0060`. Pelanggan mendaftar di `/portal/register/`, masuk di
`/portal/login/`, lalu meminta akses tenant di `/portal/tenant/pilih/`; akses
hanya aktif setelah tenant menyetujuinya di `/portal-pelanggan/`. Pemisahan
akun ditegakkan di level form (login staf menolak akun portal, login portal
menolak akun staf) sehingga portal tidak pernah bercampur dengan workspace.
Profil `Customer` hanya dipakai ulang bila namanya sama, supaya email tanpa
verifikasi tidak bisa mengambil alih profil pelanggan lain.

Implementasi **PR-2** (2026-12-17): model `PortalNotification` (tenant, customer,
jenis notifikasi, judul, isi, panen/jenis/kg, tagihan) dengan migrasi
`tenancy/0061`, plus kolom `MushroomInvoice.source` (`tenant`/`portal`) dan
`MushroomInvoice.payment_method` (`transfer`/`cod`). Notifikasi panen dibuat
otomatis di `create_harvest` untuk pelanggan yang aksesnya sudah disetujui dan
fitur `portal-customer` aktif; keputusan akses dan tagihan terbit juga
mengirim notifikasi. Halaman portal `/portal/stok/` menampilkan kg tersedia per
jenis (agregat lot) dengan form pembelian di modal 900 px: alokasi lot **FIFO**
(panen terlama lebih dulu), snapshot harga (harga khusus pelanggan bila ada)
dan HPP lot, tagihan terbit sebagai `source=portal`, dan jurnal **draft**
karena pelakunya bukan owner tenant (owner mem-posting di halaman Keuangan).
Tagihan portal sudah turunkan stok saat terbit (tanpa reservasi).

Implementasi **PR-3** (2026-12-17): model `MushroomPaymentProof` (tenant, tagihan,
berkas, nominal, pengunggah, status `pending` → `verified`/`rejected`, pemeriksa,
catatan) dengan migrasi `tenancy/0062`. Pelanggan mengunggah bukti transfer
(jpg/jpeg/png/pdf, maksimal 5 MB) dari halaman tagihan `/portal/tagihan/<id>/`
lewat modal 900 px; bukti **tidak pernah** membukukan kas. Tenant memverifikasi
bukti di tab **Bukti transfer** pada `/portal-pelanggan/` — verifikasi mencatat
`MushroomPayment` + jurnal kas (`Dr 1100 / Cr 1200`), penolakan tidak
membukukan apa pun dan pelanggan boleh mengunggah ulang. COD dicatat tenant saat
penyerahan lewat modal **Catat pembayaran** (tanpa berkas). Berkas bukti tidak
boleh dihapus atau diubah nominalnya, dan status hanya maju satu kali. Halaman
`/portal/riwayat/` menampilkan histori tagihan, pembayaran, dan bukti transfer
milik pelanggan sendiri saja. Media disimpan di `MEDIA_ROOT` (`media/`) dan
**tidak** dipetakan ke URL publik: berkas bukti hanya dibaca lewat view
terlindungi `/portal/bukti/<id>/` (pemilik tagihan) dan
`/portal-pelanggan/bukti/<id>/` (staf tenant yang sama); object storage
produksi belum diputuskan.

## 9. Admin platform dan URL nyata

| Halaman | URL | Akses |
|---|---|---|
| Landing publik | `/` | tamu |
| Registrasi | `/register/` | tamu |
| Status registrasi | `/registration/status/` | calon tenant |
| Login / logout | `/accounts/login/`, `/accounts/logout/` | publik |
| Reset kata sandi | `/accounts/password-reset/` | publik |
| Ubah kata sandi | `/accounts/password-change/` | pengguna masuk |
| Dasbor tenant | `/workspace/` | anggota tenant |
| Dasbor Platform | `/platform/tenants/` | superadmin |
| Katalog paket | `/platform/plans/` | superadmin |
| Katalog fitur | `/platform/features/` | superadmin |
| Django Admin | `/django-admin/` | staf/superuser; mati default di produksi |
| Pengaturan produksi | `/settings/production-setup/` | admin tenant (wizard 4 langkah) |
| Varietas | `/settings/varieties/` | admin tenant |
| Produksi bibit | `/settings/seed-production/` | admin tenant |
| Pengguna | `/settings/users/` | admin tenant |
| Mesin | `/settings/machines/` | admin tenant |
| Bahan | `/stock/materials/` | anggota tenant |
| Pembelian | `/stock/materials/purchases/` | anggota tenant |
| Pelanggan | `/customers/` | anggota tenant |
| Portal Pelanggan (publik) | `/portal/`, `/portal/register/`, `/portal/login/` | tamu |
| Portal Pelanggan (beranda) | `/portal/beranda/`, `/portal/tenant/pilih/` | pelanggan portal |
| Portal Pelanggan (stok & pembelian) | `/portal/stok/` | pelanggan portal + akses approved |
| Portal Pelanggan (tagihan) | `/portal/tagihan/`, `/portal/tagihan/<id>/` | pemilik tagihan |
| Portal Pelanggan (riwayat) | `/portal/riwayat/` | pelanggan portal + akses approved |
| Portal Pelanggan (berkas bukti) | `/portal/bukti/<id>/` | pemilik tagihan + akses approved |
| Portal Pelanggan (notifikasi) | `/portal/notifikasi/` | pelanggan portal + akses approved |
| Keluar portal | `/portal/logout/` (POST) | pelanggan portal |
| Kelola Portal Pelanggan | `/portal-pelanggan/` | owner/admin/manager, fitur `portal-customer` |
| Produksi baglog | `/production/baglog/{mixing,logging,sterilization,inoculation}/` | sesuai fitur |
| Overhead produksi | `/production/overhead/` | owner/admin, fitur `production-overhead` |
| Tutup bulan overhead | `/production/overhead/close/` | owner, POST, fitur `production-overhead` |
| Stok/inkubasi/kumbung | `/production/baglog/{stock,incubation,kumbung}/` | sesuai fitur |
| Penjualan baglog | `/production/baglog/sales/` | sesuai fitur |
| Panen jamur segar | `/production/baglog/harvest/` | sesuai fitur `mushroom-harvest` |
| Penjualan jamur segar | `/production/mushroom/sales/` | sesuai fitur `mushroom-invoice` |
| Laporan HPP | `/reports/hpp/`, `/reports/hpp/pdf/`, `/reports/hpp/excel/` | owner/admin/manager, fitur `hpp-report` |
| API | `/api/` | token |
| Cabut token API | `/api/auth/token/revoke/` | token/sesi pengguna |
| Keuangan | `/finance/` | anggota tenant, fitur `finance` |
| COA | `/finance/coa/`, `/finance/coa/{id}/edit/` | lihat anggota; ubah owner |
| Jurnal | `/finance/jurnal/`, `/finance/jurnal/baru/`, `/finance/jurnal/{id}/` | lihat anggota; draft admin/manager; posting/pembalik owner |
| Saldo awal | `/finance/saldo-awal/` | lihat anggota; siapkan/setujui/posting owner |
| Laporan | `/finance/laporan/{neraca-saldo,laba-rugi,neraca,buku-besar}/` | anggota tenant |

Modul **Keuangan** sudah punya UI di `/finance/`; fitur `finance` aktif di paket
Basic, Pro, dan Premium. Penerimaan pembelian bahan sudah membuat jurnal
tunai/kredit, saldo awal bahan dari input manual/impor Excel sudah membuat
jurnal persediaan lawan ekuitas saldo awal, pemakaian bahan sudah membuat jurnal
WIP/persediaan, dan transfer baglog ke Kumbung sudah memindahkan WIP ke
persediaan siap jual. Perolehan mesin sudah membuat jurnal aset tetap lawan
kas/utang usaha. Penjualan baglog sudah menyimpan snapshot HPP per baris tagihan
beserta late cost tutup overhead, menjurnal piutang/pendapatan/HPP serta
pembayarannya, dan melunasi utang pembelian bahan lewat kas; jurnal late cost,
overhead, upah, register/kartu aset, dan penyusutan otomatis belum terintegrasi.

URL lama yang muncul di dokumen sebelumnya (`/dashboard/`, `/login/`,
`/multi-tenant/platform-admin/`, `/multi-tenant/subscription/`,
`/settings/recipes/`, `/purchases/`) **tidak dipakai**; jangan menyalinnya.

Penyiapan produksi memakai wizard empat langkah yang disimpan per langkah dan
boleh dilewati. Dashboard menampilkan checklist kemajuan; tidak ada redirect
paksa ke wizard. Penyelesaian mensyaratkan sumber bibit dan minimal satu jenis
jamur aktif. Halaman `/settings/varieties/` tetap berdiri sendiri untuk
mengelola jenis jamur.

Superadmin yang login tanpa tenant diarahkan ke `/platform/tenants/`.
Superadmin hanya bisa membuka Django Admin lewat menu bila `DJANGO_ADMIN_ENABLED=1` dan kebijakan staf terpenuhi.

### Tinjau tenant, pemblokiran akses, dan penghapusan

- Status tenant adalah satu-satunya penanda akses: `TenantContextMiddleware`
  hanya memasang tenant berstatus `active`, jadi `suspended`, `rejected`, dan
  `archived` langsung memutus akses anggota. `pending` tetap bisa login untuk
  melihat status registrasi.
- Tombol **Tinjau** mengirim `TenantReviewForm` (status, paket, catatan) ke
  `tenant_review`. Status `Arsipkan` juga dilayani form ini; sebelumnya hanya
  ada di template sehingga POST arsip selalu ditolak dengan toast
  “Keputusan tidak valid” karena pilihan status arsip tidak ada di form.
- Paket wajib hanya saat status `active`. Status lain tidak mengubah
  langganan. Saat tenant diaktifkan kembali, langganan yang ada dipakai; jika
  tidak ada langganan berstatus uji coba/aktif (misalnya sudah dibatalkan),
  dibuat langganan `trialing` baru dengan paket terpilih agar dashboard dan
  `feature_enabled()` kembali berjalan.
- Form tidak valid membuka kembali modal tenant yang sama dengan
  `data-open-on-load` dan tooltip error per field, bukan toast generik.
- Dashboard membaca `tenant.current_subscription` hanya di dalam blok
  `{% if %}`, sehingga tenant aktif tanpa langganan menampilkan
  “Belum berlangganan” alih-alih `VariableDoesNotExist`.
- Penghapusan permanen tenant tersedia lewat alur dua langkah yang dikeraskan:
  1. Tenant wajib berstatus `archived`; selain itu view menolak dan hanya
     menampilkan toast pengingat untuk mengarsipkan dahulu.
  2. Admin melayani `POST /platform/tenants/<id>/purge/` dengan mengetik
     persis nama tenant (`TenantPurgeForm`). Hanya superuser; staff biasa
     mendapat 403, dan GET ditolak 405.
  3. Sebelum menghapus, admin dapat mengunduh
     `GET /platform/tenants/<id>/export/` berisi JSON seluruh objek tenant
     (dibangun oleh `tenancy/domain/tenants/purge.py` lewat penelusuran relasi
     CASCADE), sehingga ada cadangan di luar sistem.
  4. `purge_tenant_graph()` menghapus per model dengan urutan yang
     menghormati relasi `PROTECT` (misalnya `MaterialMovement`→`Material`,
     `Account.parent` yang menunjuk dirinya sendiri), lalu
     `Tenant.delete()`. Semuanya dalam satu `transaction.atomic()`. Akun
     anggota yang tidak lagi punya tenant lain dan bukan staf/superuser ikut
     dihapus, sehingga username/email pemilik lama dapat dipakai saat
     mendaftar kembali; akun yang masih punya tenant lain dipertahankan.
  5. `TenantPurgeLog` (tabel `tenancy_tenantpurgelog`) menyimpan id, nama,
     slug, pelaku, waktu, dan ringkasan jumlah objek per model. Catatan ini
     tidak memakai ForeignKey ke `Tenant` sehingga tetap ada setelah tenant
     hilang. Jika ada relasi yang tetap terkunci, transaksi dibatalkan
     utuh dan admin menerima toast error.
- Keselamatan: aksi hanya muncul untuk tenant berstatus arsip, memakai
  modal 900 px dengan tombol *Batal* + *Hapus permanen* (merah) dan
  konfirmasi ketik nama, tanpa `alert()`/`confirm()`.

## 10. Status singkat

| Tahap | Keadaan |
|---|---|
| M0 fondasi | selesai; CI dasar ada |
| M1–M2 alur lot & layar produksi | selesai |
| M3 bahan/resep/overhead | selesai, divalidasi dogfooding |
| M4 bibit F0/F1/F2 | backend + UI selesai |
| M5 panen/penjualan/laporan | sebagian; laporan HPP, input draft overhead, tutup bulan, tarif provisional, snapshot true-up HPP, HPP penjualan baglog, dan ledger late cost selesai; panen jamur segar (pool fruiting + harvest + jurnal kapitalisasi) selesai di PR-1; penjualan jamur segar (harga, tagihan, pembayaran, write-off, late cost, halaman penjualan) selesai di PR-2; rekap bulanan Jamur Segar + polish navigasi selesai di PR-3; jurnal late cost belum |
| M5b portal & pesanan | sebagian |
| M6 siap pilot | sebagian; throttle login, verifikasi email, reset kata sandi, kebijakan admin, dan sesi idle selesai; backup/monitoring belum |
| M5c kepegawaian, absensi, payroll | belum; desain & keputusan tercatat |
| M7 aplikasi Android native & QR | belum; API baru sebagian |
| M8 IoT kumbung | belum; desain tercatat |
| M9–M10 PostgreSQL, pilot | PostgreSQL untuk pengembangan/produksi selesai; pilot belum |

Rincian dan bukti ada di STATUS.md; urutan langkah ada di ROADMAP.md.

## 11. Pekerjaan berikutnya dan keputusan terbuka

Urutan yang disarankan: selesaikan HPP/laporan → backup + monitoring →
kepegawaian/absensi/payroll → portal → bibit → Android native →
IoT → peluncuran. Push + PR + branch protection tetap langkah rilis.

Keamanan yang sudah aktif:

- Login dibatasi `LOGIN_MAX_ATTEMPTS=5` kegagalan per IP+username, 20 per
  username, dan 50 per IP-wide dalam `LOGIN_LOCKOUT_SECONDS=900` detik. Batas
  IP-wide sengaja jauh lebih longgar agar satu NAT tidak memblokir semua
  pengguna; setelah batas tercapai muncul pesan "Terlalu banyak percobaan
  masuk".
- Django Admin dan `/api/auth/token/` memakai throttle yang sama. Django Admin
  mati secara default di produksi; bila diaktifkan hanya staf aktif yang lolos,
  dan staf non-superuser harus masuk `DJANGO_ADMIN_ALLOWED_USERS`.
- Throttle memakai cache bersama lewat `DJANGO_CACHE_URL` dan operasi
  `cache.add`/`cache.incr` yang atomik. Produksi menolak start tanpa cache
  bersama.
- IP klien di belakang proxy mengikuti `TRUSTED_PROXY_COUNT`; header
  `X-Forwarded-For` diabaikan bila tidak ada proxy tepercaya.
- Token API kedaluwarsa setelah `API_TOKEN_MAX_AGE_DAYS=30` hari; login ulang
  menerbitkan token baru. Token dicabut lewat `POST /api/auth/token/revoke/`
  dan otomatis dihapus saat kata sandi berubah atau direset.
- Reset kata sandi memakai tautan email satu kali (berlaku 1 jam); ubah kata
  sandi tersedia di `/accounts/password-change/`.
- Verifikasi email registrant diwajibkan default di produksi, tautannya satu
  kali, dan penerbitan token API menolak pemilik tenant pending yang belum
  terverifikasi. Registrasi, kirim ulang verifikasi, dan reset kata sandi punya
  rate limit terpisah.
- Sesi web berakhir setelah 30 menit idle. Sesi Django Admin lebih pendek (15
  menit) dan di produksi cookie-nya berakhir saat browser ditutup. Middleware
  menyegarkan aktivitas paling sering sekali per menit; API yang idle menerima
  `401`, halaman web diarahkan ke login dengan `?idle=1&next=...`.
- Peristiwa autentikasi penting dicatat ke model `AuthEvent`: login berhasil/gagal,
  blokir throttle, logout/idle, penerbitan/pencabutan token, reset/ubah kata
  sandi, verifikasi email, dan registrasi. Kegagalan mencatat audit tidak
  menggagalkan autentikasi, dan kredensial/token mentah tidak pernah disimpan.
- Produksi gagal tertutup saat start bila `DJANGO_DEBUG` tidak bernilai `0`/`1`,
  `DJANGO_SECRET_KEY` tidak eksplisit atau terlalu pendek, host kosong, atau
  `DJANGO_CACHE_URL` tidak diatur. Header proxy SSL hanya dipercaya bila
  `TRUSTED_PROXY_COUNT > 0`.
- Email pengguna dijaga unik secara case-insensitive di level database. Form
  registrasi juga mengunci username/email/slug; bila tetap terjadi balapan,
  `IntegrityError` di-rollback dan ditampilkan sebagai tooltip field.

Belum diputuskan:

- Row-Level Security PostgreSQL sebagai lapisan kedua isolasi.
- Login berbasis email (sekarang `username` diisi email).
- Platform iOS: menyusul atau Android saja.
- Strategi token aplikasi native: login ulang tiap 30 hari atau refresh token.
- Cakupan layar native: staf lapangan (rak/produksi) dulu atau termasuk penjualan.
- Daftar model mesin absensi, parameter PPh 21/BPJS, satuan borongan, dan
  batas kasbon (rincian di INTEGRASI-PERANGKAT.md).
- Kanal alert IoT, batas durasi penyiraman, dan siapa yang berwenang
  mengubah jadwal.
- Konkurensi/antrean tugas (Celery/Redis) dan hosting server bersama.
- IoT kumbung (ESP32 → MQTT → TimescaleDB) sebagai layanan terpisah.
