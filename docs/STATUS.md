# Status Proyek — Miselium / Shroomery

Diperbarui: 2026-12-17. Rencana langkah ada di [ROADMAP.md](ROADMAP.md);
aturan dan keputusan di [CATATAN-INDUK.md](CATATAN-INDUK.md).

## Cara memeriksa

```bash
docker compose up -d db # PostgreSQL lokal, tunggu healthy
python -m pytest                                # 30 tes core, < 1 detik
DJANGO_FAST_HASHER=1 python manage.py test # 579 tes
```

`DJANGO_FAST_HASHER=1` hanya mempercepat hash kata sandi saat tes. Tanpa env
itu Django memakai PBKDF2 dan suite berjalan sekitar 287 detik.

## Hasil verifikasi 2026-12-17

- **Portal Pelanggan PR-3 — bukti transfer + COD + histori transaksi**: model
  baru `MushroomPaymentProof` (tenant, tagihan, berkas, nominal, pengunggah,
  status `pending` → `verified`/`rejected`, pemeriksa, catatan) dengan migrasi
  `tenancy/0062`. Pelanggan mengunggah bukti transfer (jpg/jpeg/png/pdf, maksimal
  5 MB, maksimal satu bukti menunggu per tagihan, nominal tidak boleh melebihi
  sisa tagihan) dari halaman tagihan `/portal/tagihan/<id>/` lewat modal 900 px;
  bukti **tidak pernah** membukukan kas. Tenant memverifikasi atau menolak bukti
  di tab **Bukti transfer** pada `/portal-pelanggan/` — verifikasi mencatat
  `MushroomPayment` + jurnal kas (`Dr 1100 300.000 / Cr 1200 300.000`), penolakan
  tidak membukukan apa pun dan pelanggan boleh mengunggah ulang; status hanya
  maju satu kali, berkas/nominal/tagihan tidak dapat diubah, dan berkas tidak
  boleh dihapus. COD dicatat tenant saatandover pada tab **Tagihan portal**
  (modal "Catat pembayaran") tanpa berkas. Halaman baru `/portal/riwayat/`
  menampilkan histori tagihan, pembayaran, dan bukti transfer milik pelanggan
  sendiri saja; topbar portal memakai tautan **Riwayat**. Notifikasi baru:
  `payment_recorded`, `proof_verified`, `proof_rejected` (isi hanya jenis
  jamur/kg/status — tanpa HPP, lot, reject, atau overhead). Media disimpan di
  `MEDIA_ROOT` (`media/`, masuk `.gitignore`) dan **tidak** dipetakan ke URL
  publik: berkas bukti hanya dibaca lewat view terlindungi
  `/portal/bukti/<id>/` (pemilik tagihan) dan `/portal-pelanggan/bukti/<id>/`
  (staf tenant yang sama); object storage produksi belum diputuskan. Angka hitung
  tangan: beli 12 kg → tagihan 300.000 → bukti 300.000 → verifikasi → kas masuk
  300.000 dan tagihan lunas; COD 5 kg → 125.000. 32 tes baru (unggah
  valid/format/ukuran/nominal/duplikat, pemilik tagihan, verifikasi + jurnal +
  notifikasi, tolak, proses dua kali, COD, histori milik sendiri, akses berkas
  bukti, isolasi lintas tenant dan antar-pelanggan). Suite Django penuh
  **579 tes lulus** (547 → +32 tes PR-3) di PostgreSQL lokal; 30 tes core
  lulus; `makemigrations --check` bersih; build CSS deterministik; `node
  --check` dan `git diff --check` bersih.

- **Portal Pelanggan PR-2 — notifikasi panen + stok per jenis + pembelian FIFO**:
  model baru `PortalNotification` (tenant, customer, jenis notifikasi, judul, isi,
  panen/jenis/kg, tagihan) dengan migrasi `tenancy/0061`, plus kolom
  `MushroomInvoice.source` (`tenant`/`portal`) dan
  `MushroomInvoice.payment_method` (`transfer`/`cod`). Notifikasi panen dibuat
  otomatis di `create_harvest` untuk pelanggan yang aksesnya sudah disetujui dan
  fitur `portal-customer` aktif; keputusan akses (disetujui/ditolak) dan tagihan
  terbit juga mengirim notifikasi. Halaman portal `/portal/stok/` menampilkan
  **kg tersedia per jenis** (agregat seluruh lot, tanpa lot/HPP/reject/overhead)
  dengan form pembelian di **modal 900 px**: alokasi lot **FIFO** (panen terlama
  lebih dulu), snapshot harga (harga khusus pelanggan bila ada, jika tidak
  harga dasar tenant) dan HPP rata-rata lot, tagihan terbit sebagai
  `source=portal`, dan jurnal **draft** (`Dr 1200 300.000 / Cr 4200 300.000 /
  Dr 5200 8.400 / Cr 1330 8.400`) karena pelakunya bukan owner tenant — owner
  mem-posting di halaman Keuangan. Stok turun saat tagihan terbit (tanpa
  reservasi); minimum pembelian 0,1 kg. Topbar portal memakai pemilih tenant,
  lonceng notifikasi + badge belum dibaca, dan halaman
  `/portal/notifikasi/` untuk melihat/menandai notifikasi. Halaman tenant
  `/portal-pelanggan/` mendapat tab **Tagihan portal**; halaman penjualan
  jamur workspace mendapat kolom **Sumber** (Portal/Workspace). Angka hitung
  tangan: panen 50 kg (HPP 700/kg) → beli 12 kg → tagihan 300.000, HPP 8.400,
  stok sisa 38 kg. 39 tes baru (notifikasi, katalog stok, pembelian + FIFO +
  harga khusus, jurnal draft, isolasi dua lapis tenant/pelanggan, ganti
  tenant, tandai dibaca).

- **Portal Pelanggan PR-1 — akun pelanggan + persetujuan akses tenant**:
  model baru `PortalAccount` (satu akun global per pelanggan: Django `User` +
  profil `Customer`) dan `PortalTenantAccess` (status `pending` → `approved` /
  `rejected` / `revoked`) plus migrasi `tenancy/0060`. Pelanggan mendaftar
  sendiri di `/portal/register/`, masuk di `/portal/login/`, lalu memilih
  tenant yang ingin dipakai — akses **tidak otomatis aktif** dan wajib
  disetujui tenant (keputusan owner 2026-12-16). Halaman tenant
  `/portal-pelanggan/` (fitur baru `portal-customer`, paket **Premium**)
  memakai tab aksesibel (Menunggu / Akses aktif / Nonaktif) untuk menyetujui,
  menolak, mencabut, dan mengaktifkan kembali akses; setiap perubahan tercatat
  otomatis di `TenantAuditLog`. Pemisahan akun ditegakkan di level form:
  akun portal ditolak di login staf dan akun staf ditolak di login portal;
  akun portal juga tidak memperoleh `request.tenant` sehingga `/workspace/`
  membalas 403. Sprite ikon dipisah ke partial
  `tenancy/partials/icon_sprite.html` supaya kerangka portal memakai ikon yang
  sama. 34 tes baru (pendaftaran, pemisahan akun, permintaan akses,
  persetujuan/penolakan/cabut/aktifkan kembali, jejak audit, isolasi lintas
  tenant dan antar-pelanggan, gating fitur, menu sidebar). Bonus: filter
  `angka_ringkas` sekarang **idempoten** — angka yang sudah memakai titik
  ribuan (mis. `1.234`) tidak lagi rusak menjadi `1,234` ketika difilter dua
  kali (bug lama pada kartu metrik Panen dan Jamur Segar).

- **Portal Pelanggan — draf desain + keputusan owner** (PR dokumentasi, belum
  ada kode): dokumen baru `docs/DESAIN-PORTAL-PELANGGAN.md`. Owner menetapkan
  lima keputusan pada 2026-12-16: (1) **tidak ada model pesanan/approval
  pesanan** — setelah panen diposting, pelanggan diberi tahu lewat *in-app
  notification* (web dan Android), lalu pelanggan **membeli langsung** di portal
  dan pembelian itu langsung menjadi tagihan; (2) **satu akun global per
  pelanggan** — pelanggan memilih tenant sendiri, tetapi akses **wajib
  disetujui tenant**; (3) pembayaran **transfer (unggah bukti) dan bayar di
  tempat (COD)** keduanya didukung; (4) pelanggan melihat **kg tersedia per
  jenis** (agregat, tanpa lot/HPP/reject/overhead); (5) fitur baru
  `portal-customer` dijual di paket **Premium**. Default dokumen: notifikasi
  in-app web dulu (Android Fase 8), cakupan v1 jamur segar saja, harga daftar
  dengan snapshot saat pembelian, alokasi lot FIFO, bukti transfer jpg/png/pdf
  maks 5 MB, jurnal tagihan portal **draft** sampai owner mem-posting, stok
  turun saat tagihan terbit (tanpa reservasi), tenant dapat mencabut akses,
  minimum pembelian 0,1 kg. Rencana: PR-1 (akun + persetujuan tenant +
  feature/menu), PR-2 (notifikasi panen + stok + pembelian portal), PR-3
  (bukti transfer + COD + histori transaksi). Batas: penjualan baglog ke
  portal, notifikasi email/WhatsApp, dan aplikasi Android belum dikerjakan.

- Buku besar disiapkan otomatis (`finance.services.ensure_ledger`, idempoten)
  saat pertama kali dipakai: posting dokumen sumber (saldo awal material,
  impor Excel, pembelian, pembayaran, pemakaian bahan, perolehan mesin,
  transfer baglog, invoice/pembayaran baglog) dan setiap halaman modul
  keuangan memanggil gerbang yang sama. Tenant dengan entitlement Keuangan
  aktif tidak perlu lagi menekan tombol setup manual; COA template, mapping,
  dan 12 periode tahun berjalan ditambah hanya bila hilang, akun yang sudah
  dikustomisasi owner tidak ditimpa, dan setiap auto-inisialisasi dicatat ke
  `FinanceAuditLog`. Jurnal hanya dilewati diam-diam bila entitlement Finance
  memang tidak aktif.
- Tombol "Siapkan COA sekarang" dan endpoint `finance-setup` dihapus karena
  form POST inline di dashboard melanggar ATURAN-UI-GLOBAL §1; kartu "Buku
  besar belum siap" tersisa sebagai peringatan komponen yang tidak dapat
  diperbaiki otomatis (mis. akun template diubah/dinonaktifkan owner) dengan
  tautan ke bagan akun. Bila ledger tetap belum siap setelah auto-siap, alur
  tulis gagal dengan pesan jelas dan transaksi sumber ikut rollback
  (impor Excel tidak menyimpan separuh baris).
- Mesin dengan tanggal perolehan sebelum mulai buku besar kini tetap bisa
  didaftarkan: jurnal perolehan diakui pada `finance_start_date` dengan
  catatan "(diakui saat mulai buku besar)", tanggal perolehan asli tetap di
  catatan mesin. Sebelumnya kasus ini gagal diam-diam (tanpa jurnal) atau
  menolak penyimpanan saat ledger sudah siap.
- Tes disesuaikan dengan kontrak baru: tenant tanpa entitlement tetap tanpa
  jurnal; tenant dengan entitlement tanpa setup manual mendapat auto-init +
  jurnal (saldo awal 1300/3290, pembelian 1300/1100-2100, pembayaran,
  impor Excel 2 bahan); tambahan tes unit `ensure_ledger` (noop tanpa
  entitlement, bisa dipicu admin, idempoten, audit log, gagal untuk COA yang
  tidak bisa diperbaiki). Suite Django penuh **391 tes lulus** di SQLite
  (`DJANGO_FAST_HASHER=1`, 2 skip); `makemigrations --check --dry-run`
  bersih. Regresi tes saldo awal tanpa finance setup (merah sejak perubahan
  sebelum 2026-12-16) ikut selesai. PR #1.
- Perbaikan cepat hasil audit (PR #2): Tailwind memindai `finance/templates`
  (kelas finance sebelumnya tidak ter-build; `app.css` rebuild,
  `STATIC_VERSION` 20261216); `DJANGO_FAST_HASHER` ditolak saat `DEBUG=0`;
  `DB_PASSWORD` wajib saat produksi; `tenant_export` hanya superuser + audit
  log; Sterilisasi mengunci Tenant sebelum mesin (pola alur tulis lain);
  guard division-by-zero `estimated_baglog_count` + quantize biaya per baglog
  di view Logging; `|safe` pada `help_text` dihapus; `File Teks.txt` untrack.
- Penguatan buku besar (PR #3): balapan `source_key` di `create_journal`
  diselesaikan lewat savepoint + rekonsiliasi idempoten (bukan
  `IntegrityError` mentah); `require_owner`/`_is_owner` konsisten menerima
  superuser platform; `set_mapping` mengunci baris tenant agar perubahan
  mapping bersamaan tidak tumpang tindih; perubahan COA dicatat ke
  `FinanceAuditLog`; invariant "data perolehan mesin tidak dapat diubah
  lewat edit" dikunci tes regresi. Suite Django penuh **395 tes lulus** di
  SQLite; CI PostgreSQL PR #1 dan #2 hijau.
- Persiapan pilot (PR #4): `core/test_material_costing.py` menutup gap tes
  (10 angka tangan: rata-rata tertimbang, snapshot keluar, stok habis
  persis tanpa residu, presisi 8 desimal, guard input). AlpineJS 3.17.6
  dan Cleave-Zen 0.0.17 di-self-host ke `tenancy/static/tenancy/vendor/`
  dengan atribusi lisensi — tidak ada lagi dependensi runtime dari CDN.
  Whitenoise menyajikan `STATIC_ROOT` tanpa reverse proxy; gunicorn masuk
  `requirements.txt`; logging dasar (konsol + `logs/error.log` berotasi).
  CI kini memverifikasi sintaks `app.js`, drift build CSS, lockfile
  `requirements.lock.txt` (pip-compile), dan `pip-audit`; dependabot
  mingguan untuk pip/npm/aksi GitHub. Suite Django penuh **405 tes lulus**
  di SQLite (30 di antaranya tes core).
- Dependabot + lockfile (PR #5–#14): bump GitHub Actions (checkout/setup-
  node/setup-python v7), gunicorn 27.0.1 (di-smoke test: server start,
  login 200, static 200); Tailwind v4 dan dua bump transitif dependabot
  ditolak/di-resolve ulang karena lockfile suntingannya tidak honoring pin
  ketat (celery mem-pin python-dateutil, firebase-admin mem-pin httpx) —
  `requirements.lock.txt` kini hasil `pip-compile` dan CI menjaganya tetap
  sinkron. Clamp tanggal dokumen mundur (pembelian/sales/transfer) ke
  `finance_start_date` dengan catatan di deskripsi jurnal, menyamai mesin
  (PR #12).
- Build CSS beralih ke **Tailwind CSS v4** (PR #16): konfigurasi CSS-first
  di `input.css` (`@theme`, `@source`, `@custom-variant dark`);
  `tailwind.config.js` dihapus. Verifikasi migrasi: himpunan selector
  app.css lama vs baru dibandingkan (tidak ada kelas terpakai yang hilang;
  artefak scan v3 `!visible`/`!dark` memang tidak pernah dipakai), varian
  `dark:`, `animate-metric-enter`, kelas komponen, dan arbitrary values
  (radial-gradient/grid-cols/minmax) semuanya tergenerate; dua guard base
  ditambahkan karena preflight v4 berbeda (kursor pointer tombol + warna
  border default `--line`). Suite Django penuh **407 tes lulus**.
- **Modul Jamur Segar PR-1 — panen + pool fruiting**: `ProductionOverheadPeriod`
  kini punya `scope` (`baglog`/`fruiting`) sehingga satu bulan dapat punya dua
  pool; pool fruiting memakai tarif per kg (35.000 ÷ 50 kg = 700/kg) dan
 menutup bulan mengunci tarif final serta mencatat selisih terhadap tarif
  provisional sebagai `HarvestCostAdjustment` bertanda (snapshot `oh_per_kg`
  panen tidak ditimpa). Model `Harvest` immutable mencatat kg panen, jumlah
  baglog diafkir, konversi biaya baglog (`baglogs_retired × cost_per_baglog`
  snapshot alokasi), tarif fruiting, total biaya, dan HPP/kg; satu
  `transaction.atomic` mengurangi saldo rak (`BaglogRackStockMovement`
  negatif) dan memposting jurnal kapitalisasi `Dr 1330 / Cr 1320 + Cr 1340`
  dengan `source_key=mushroom_harvest:{id}` (idempoten, owner posted, peran
  lain draft). Halaman `/production/baglog/harvest/` memakai kerangka tiga baris
  (metrik, aksi/filter, tabel) dan modal 900 px; halaman overhead mendapat
  tab "Pool baglog"/"Pool fruiting" dan pratinjau tutup bulan per pool.
  Finance: akun 1330 di-rename "Persediaan Jamur Segar", mapping baru
  `MUSHROOM_INVENTORY`/`SALES_REVENUE_MUSHROOM`/`COGS_MUSHROOM` di-backfill
  untuk tenant lama (migrasi `finance/0007`), migrasi `tenancy/0058`.
  Katalog fitur: modul "Jamur Segar" (`mushroom-sales`) dengan anak "Panen"
  (`mushroom-harvest`) pada BASIC + PRO; menu tetap dari tabel `Feature` +
  `route_map` tanpa menu hardcoded. 20 tes baru (angka hitung tangan, jurnal,
  guard, idempotensi, lintas tenant, tutup bulan fruiting). Suite Django penuh
  **427 tes lulus** di SQLite; 30 tes core lulus; `makemigrations --check`
  bersih dan drift build CSS bersih. Batas cakupan: penjualan jamur segar,
  write-off, `MushroomLateCost`, dan jurnal true-up fruiting belum ada.
- **Modul Jamur Segar PR-2 — penjualan jamur segar**: tagihan terbit langsung
  tanpa pesanan/reservasi (Q9) memakai model baru `MushroomSalePrice` (harga
  dasar per jenis + harga khusus pelanggan, riwayat immutable),
  `MushroomInvoice`/`MushroomInvoiceLine`, `MushroomPayment`,
  `MushroomLateCost`, dan `MushroomWriteOff`. Baris tagihan membekukan HPP
  **rata-rata berjalan per lot** (12 kg × 700/kg = 8.400 dari panen
  50 kg = 35.000) beserta basisnya (`cost_basis_kg` + `cost_basis_total`),
  sehingga true-up tarif fruiting menjadi `MushroomLateCost` bertanda
  (900/kg − 700/kg × 12 kg = 2.400) tanpa mengubah snapshot baris.
  Stok jamur per lot diturunkan dari panen − terjual − write-off (tanpa tabel
  stok terpisah). Jurnal: tagihan `Dr 1200 300.000 / Cr 4200 300.000 /
  Dr 5200 8.400 / Cr 1330 8.400`, pembayaran `Dr 1100 / Cr 1200`, write-off
  busuk `Dr 6180 2.100 / Cr 1330` dan afkir baglog `Dr 6180 20.000 /
  Cr 1320`, semuanya `source_key` idempoten (owner posted, peran lain draft).
  Halaman `/production/mushroom/sales/` memakai kerangka tiga baris (metrik
  stok/nilai persediaan/piutang dan rekap bulan ini, aksi, tabel stok per
  lot + tagihan + harga + write-off); seluruh form POST berada di modal
  900 px. Katalog fitur: anak baru `mushroom-invoice` ("Penjualan Jamur
  Segar") di bawah grup "Jamur Segar" pada BASIC + PRO; menu tetap dari
  tabel `Feature` + `route_map`. Migrasi `tenancy/0059` + `finance/0008`
  (mapping `WRITE_OFF_EXPENSE` → 6180 di-backfill untuk tenant lama).
  39 tes baru (angka hitung tangan, jurnal, guard, idempotensi, lintas
  tenant, late cost, halaman). Suite Django penuh **466 tes lulus** di
  PostgreSQL lokal (database tes `test_miselium_dev`); 30 tes core lulus;
  `makemigrations --check` bersih; drift build CSS bersih (app.css dibangun
  ulang untuk kelas template baru). Batas cakupan: jurnal late cost/true-up
  fruiting, rekap bulanan (PR-3), retur/diskon/void penjualan, dan portal
  pelanggan belum ada.
- **Modul Jamur Segar PR-3 — rekap bulanan + polish navigasi**: halaman
  `/production/mushroom/sales/` kini punya filter bulan GET (`?month=YYYY-MM`)
  yang menggerakkan kartu ringkasan (pendapatan, HPP, margin, write-off) dan
  menyorot baris rekap, plus tombol "Bulan berjalan". Tabel-tabel yang
  saling terkait dikelompokkan ke tab aksesibel (Tagihan, Stok per Lot,
  Harga, Write-off, Rekap Bulanan) sesuai ATURAN-UI-GLOBAL §4. Rekap
  bulanan (12 bulan terakhir, bulan tanpa aktivitas dilewati) memuat kg
  panen, tarif fruiting, HPP/kg rata-rata, kg terjual, pendapatan, HPP,
  margin, dan write-off — dihitung dalam satu pemindaian data per rentang
  bulan (`mushroom_month_summaries`). Angka hitung tangan: panen 50 kg →
  tarif 500/kg, HPP/kg 700, kg terjual 12, pendapatan 300.000, HPP 8.400,
  margin 291.600; setelah pool fruiting final (700/kg) HPP/kg 900 dan late
  cost 2.400 sehingga HPP 10.800 dan margin 289.200. Dashboard mendapat
  kartu "Jamur Segar" (kg panen bulan ini, stok jamur, pendapatan bulan ini)
  plus tautan Panen/Penjualan, hanya saat fitur `mushroom-sales` aktif.
  7 tes baru (rekap, isolasi tenant, filter bulan, kartu dashboard).
  Suite Django penuh **473 tes lulus** di PostgreSQL lokal; 30 tes core
  lulus; `makemigrations --check` bersih; drift build CSS bersih; `node
  --check` dan `git diff --check` bersih. Batas cakupan: jurnal late
  cost/true-up fruiting, retur/diskon/void penjualan, portal pelanggan,
  dan modul Portal Pelanggan/HR/IoT belum ada.

## Hasil verifikasi 2026-12-08

- Kesiapan buku besar kini diperiksa dari FinanceSetting, COA standar (akun aktif, tipe, saldo normal, grup laporan, akun kas, dan induk), mapping aktif yang valid, serta 12 periode untuk tahun yang diperiksa. Dashboard Keuangan menampilkan daftar kekurangan dan tidak menampilkan ringkasan laporan sebelum setup lengkap. Saldo awal bahan ditolak secara atomik jika entitlement Keuangan aktif tetapi setup ledger belum lengkap; ini mencakup saldo awal form manual, impor Excel, dan layanan mutasi domain. Tenant tanpa entitlement Keuangan tetap boleh menyimpan stok tanpa jurnal. Tes terarah: **28 finance** dan **12 material** lulus; `manage.py check`, `py_compile`, dan `git diff --check` bersih. Suite penuh tidak dijalankan.

## Hasil verifikasi 2026-12-05

- Tema global diperbarui dengan nuansa gelap biru-hitam, pola titik, dan aksen lavender/ungu ala TWColors; hijau tetap hadir sebagai identitas jamur. Tema gelap menjadi default dan pilihan tersimpan sebelumnya tetap dipakai. Login, registrasi, dan alur reset kata sandi memakai kerangka autentikasi dan tombol tema yang sejalan dengan landing. Kartu Manajemen Baglog pada landing memakai ikon Tabler Mushroom dari katalog All SVG Icons (MIT, atribusi disertakan di sprite SVG). `app.css` dibangun ulang dan versi aset dinaikkan ke `20261205b`. Verifikasi: 27 tes UI tenancy lulus, `manage.py check`, `node --check tenancy/static/tenancy/app.js`, dan `git diff --check` bersih. Landing, login, dan registrasi ditinjau di browser preview dengan tema default gelap.
- Halaman Mesin & Biaya mengikuti pola Stock Material: metrik, toolbar pencarian/filter GET, lalu data. Pratinjau manual dan tombol “Hitung biaya” dihapus dari halaman; perhitungan domain dan snapshot biaya transaksi Mixing, Logging, Inokulasi, serta Sterilisasi tetap dipertahankan. Toolbar diverifikasi di browser pada viewport desktop dan seluruh tombol tetap berada di dalam panel. Verifikasi: 41 tes mesin/UI/struktur domain lulus, `manage.py check`, dan `git diff --check` bersih.

- Fondasi audit perubahan bisnis lintas tenant ditambahkan melalui `TenantAuditLog` dan migrasi `0057`: snapshot sebelum/sesudah untuk simpan/hapus model tenancy dan finance, perubahan many-to-many, aktor/sumber/request, serta aksi baca API. Riwayat baca-saja tersedia pada `/settings/audit/` untuk owner/admin/manager dan dibatasi ke tenant aktif; fitur dicantumkan dalam katalog paket. `TenantPurgeLog` tetap menjadi ringkasan purge tanpa menghasilkan log cascade massal. Tes audit khusus **9 lulus**, tes migrasi historis `0056` lulus, dan suite Django penuh **371 tes lulus** pada PostgreSQL dengan database tes terpisah. Migrasi `0057` diterapkan pada database pengembangan `miselium_dev` (bukan database referensi `shroom`); `manage.py check`, `makemigrations --check --dry-run`, dan `git diff --check` bersih. Batas cakupan: SQL langsung dan `QuerySet.update()` tidak memicu sinyal; log ini lapisan aplikasi dan bukan pengganti ledger finance atau log keamanan.
- Validasi form dinamis mulai memakai utilitas bersama `tenancy/forms/validation.py`: template pesan dengan konteks, serta helper baris bahan untuk seleksi, tenant/fase, jumlah, dan duplikasi. Diterapkan pada Mixing, Logging, Sterilisasi, preset/run Inokulasi, serta pesan kapasitas dan saldo baglog; aturan khusus tetap di masing-masing form/domain. Tampilan tooltip field sudah memakai partial global `tenancy/partials/form_field.html` dan perilaku modal/toast dari `app.js`. Ditemukan dan diperbaiki queryset pilihan material pada `StockMovementForm` yang sebelumnya tidak pernah dibatasi tenant karena kodenya berada sesudah `return`. Suite Django penuh sebelumnya **376 tes lulus**; 72 tes terkait form lulus, bersama `manage.py check`, `makemigrations --check --dry-run`, `node --check`, dan `git diff --check`.
- Pola pesan validasi bersama diterapkan pada baris pembelian bahan dan pesanan baglog: pesan baris tidak lengkap menyebut nomor baris, pesanan memakai helper duplikasi dan minimum, dan pembelian memakai pesan minimum bersama. Tes terarah **10 lulus** untuk helper, pembelian, pesanan lintas tenant, dan jurnal saldo awal material; bukan suite penuh. `manage.py check`, `py_compile`, dan `git diff --check` bersih. Saldo awal material manual/form/impor Excel menghasilkan jurnal persediaan bahan `1300` lawan ekuitas saldo awal `3290` bila buku besar lengkap; owner langsung posted, peran lain menghasilkan draft menunggu owner. Tenant tanpa entitlement Keuangan tetap dapat mencatat stok tanpa jurnal. Bila entitlement aktif tetapi ledger belum lengkap, saldo awal ditolak agar tidak ada stok bernilai yang tersimpan tanpa jurnal.

## Hasil verifikasi 2026-12-04

- Restrukturisasi layanan domain dan formulir menjadi subpaket berdasarkan area (`production`, `inventory`, `sales`, `reports`, `tenants`); lokasi model tetap `tenancy.models` untuk kestabilan app label dan migrasi. Modul lama di `tenancy.domain/` dan `tenancy.forms/` dipertahankan sebagai shim dengan ekspor eksplisit. Impor aplikasi dipindahkan ke jalur baru dan tes menjaga identitas objek impor lama/baru.
- Seleksi sumber Sterilisasi kini memberi saran FIFO yang dapat diganti operator. Jumlah per lot dan total muatan divalidasi pada form dan transaksi terkunci terhadap saldo tenant serta kapasitas Steamer; pemanggil layanan lama tanpa pilihan eksplisit tetap memakai FIFO. Tes membuktikan pemilihan lot yang bukan FIFO dan jumlah parsial beserta biaya sumber yang tepat.
- Verifikasi akhir setelah audit: suite Django penuh **360 tes lulus**; `manage.py check`, `makemigrations --check --dry-run`, `node --check tenancy/static/tenancy/app.js`, dan `git diff --check` bersih. Suite penuh juga lulus pada PostgreSQL 18 menggunakan database tes sementara; tes migrasi `0056` lulus di sana. Database pengembangan persisten `shroom` tetap pada migrasi `0055`.
- `tenancy.view_modules` tetap memisahkan handler per area; fase-fase produksi berada di subpaket `production/`, sedangkan area lain tetap berupa modul bernama jelas dan diimpor oleh facade `tenancy.views`.
- Finalisasi dokumen desain 2026-12-04 menyelaraskan kewajiban mesin Sterilisasi dengan pemilihan mesin opsional pada fase lain, memperjelas satu baris `MachineUsage` termasuk mode tanpa energi dan mesin tanpa throughput, dan membedakan late cost yang sudah tercatat dari penyesuaian umum/jurnal finance yang belum ada.
- Skema aditif dasar Mesin/Sterilisasi sudah ditambahkan pada model dan migrasi `tenancy/migrations/0056_machine_energy_snapshot_schema.py`: kategori mesin tenant, jenis energi dan tarif append-only, konfigurasi energi/pemetaan mesin, umur ekonomis bulan, durasi Sterilisasi nullable, dan `MachineUsage` dengan constraint dokumen-mesin. Backfill mengonversi `useful_life_years` positif menjadi bulan (`tahun × 12`); nilai null atau nol dibiarkan tanpa umur bulan. Form mesin baru meminta umur ekonomis dalam bulan. Migrasi tidak membuat konfigurasi energi/kategori yang belum pasti, tidak membuat pemakaian atau durasi historis sintetis, dan tidak mengubah snapshot biaya lama.
- Layanan Sterilisasi, Mixing, Logging, dan Inokulasi memakai konfigurasi mesin `READY` dan menyimpan `MachineUsage`; energi metode stok serta mutasi material ditangani dalam transaksi yang sama dengan dokumen fase. Mesin legacy yang sama sekali belum dikonfigurasi tetap kompatibel; mesin yang baru sebagian dipetakan ditolak. Halaman Mesin menyediakan master kategori, jenis energi, tarif bertanggal, filter status konfigurasi, dan aksi pemetaan mesin legacy per tenant tanpa mengubah data perolehan/jurnal atau melakukan backfill spekulatif. Tes regresi memastikan pemetaan berhasil dan ID mesin tenant lain ditolak. Migrasi belum diterapkan ke basis data produksi. Rak Kumbung tidak menyimpan varietas pada master rak; transfer memilih lot (label pilihan menampilkan varietas lot), lalu varietas otomatis ikut tercatat dari alokasi lot pada ledger. Satu rak dapat menampung lot dari varietas berbeda; daftar varietas yang ada diturunkan dari stok aktual. Tes terarah memverifikasi form rak tanpa field varietas dan campuran varietas pada rak Kumbung.
- Audit working tree: kompatibilitas nama publik jalur impor lama domain dan form diverifikasi terhadap subpaket baru; pemakaian aplikasi dan tes integrasi telah dipindah ke jalur baru. Audit menyelaraskan input umur ekonomis ke bulan, mencegah nilai legacy nol melanggar constraint migrasi, dan menutup celah UI pemetaan mesin legacy.
- Tinjauan risiko rollout migrasi `0056` PostgreSQL: suite penuh **360 tes**, termasuk tes migrasi, lulus pada PostgreSQL 18 di database tes sementara; database pengembangan persisten tetap di `0055` dan tidak diubah. Perilaku SQL `sqlmigrate` menunjukkan `configuration_status`/`energy_mode` ditambah sebagai NOT NULL lalu default sementara di-drop: writer versi lama tidak aman membuat mesin sesudah migrasi. Versi baru juga tidak boleh hidup sebelum skema `0056` tersedia, sehingga rilis ini tidak mendukung rolling deploy; gunakan jendela pemeliharaan untuk menghentikan seluruh web/worker, migrasikan dan deploy kode yang cocok, lalu mulai ulang. Rollout bertahap butuh strategi expand/contract dan kompatibilitas kode tersendiri. Backfill serta validasi constraint di tabel lama dapat menahan lock/scan sesuai volume. Reverse migrasi membuang konfigurasi/snapshot dan umur bulan baru; setelah data baru dibuat, pemulihan harus melalui backup/forward-fix, bukan rollback. Sebelum produksi wajib ada backup yang diuji restore, uji staging dengan volume representatif, pemeriksaan volume, dan jendela pemeliharaan. Migrasi tetap belum diterapkan.
- Audit rancangan jurnal late cost: `BaglogLateCost` sudah mencatat delta subledger append-only, tetapi belum ada jurnal finance. Tabel debit/kredit §6.2 di `DESAIN-KEUANGAN.md` ditegaskan sebagai skenario, bukan mapping siap-posting; perlu keputusan tentang sumber bill, selisih negatif, baglog belum terjual, cut-off periode, dan rekonsiliasi sebelum implementasi.
- Penyederhanaan UI keuangan: dashboard menonjolkan tiga laporan utama (Laba Rugi, Neraca, Neraca Saldo); Buku Besar tersedia sebagai rincian. Filter tanggal diteruskan ke laporan, COA/saldo awal hanya ditautkan untuk owner, dan catatan UI menjelaskan jurnal posted serta cakupan overhead/upah yang belum lengkap. Laporan arus kas dan aging tidak dibuat/ditampilkan sebelum datanya siap; fungsi jurnal dan integrasi yang telah ada tetap dipertahankan. Verifikasi setelah perubahan: **99 tes finance lulus** di SQLite, `manage.py check` bersih, dan `git diff --check` bersih.
- Pemeriksaan dokumentasi dan perubahan: `git diff --check` bersih; pemeriksaan nomor bagian dan tautan lokal lulus. Perubahan model/migrasi diverifikasi dengan suite Django penuh, `manage.py check`, dan `makemigrations --check --dry-run`.
- Buku besar 2026-12-03: pilihan akun kini langsung memuat ulang laporan saat diubah. Sebelumnya pengguna harus menekan Tampilkan; bila terlewat, rincian akun Kas tetap tampil untuk semua pilihan akun. 1 tes UI baru.
- Suite Django penuh 2026-12-03: **333 tes, semua lulus** di SQLite (termasuk 20 tes core, tes emas wrapper `window.Angka`, dan tes ketik/hapus input angka berbasis Node.js). Pemeriksaan migrasi tertinggal dan `manage.py check` juga bersih.
- Pengerasan autentikasi Prioritas 1–2: throttle Django Admin dan `/api/auth/token/` memakai penghitung atomik pada cache bersama; token API dapat dicabut dan otomatis dihapus saat kata sandi berubah/reset; Django Admin dimatikan default di produksi dengan allowlist staf; reset/ubah kata sandi berbasis email; verifikasi email produksi dan penerbitan token API; tautan verifikasi satu kali; rate limit registrasi/kirim ulang/reset; IP klien di belakang proxy memakai `TRUSTED_PROXY_COUNT`; batas IP-wide dipisahkan dari batas IP+username agar NAT tidak terkunci. 19 tes keamanan baru.
- Pengerasan Prioritas 3: sesi web berakhir setelah 30 menit idle, sesi admin 15 menit, dan cookie sesi admin berakhir saat browser ditutup di produksi; peristiwa login/logout/idle/token/reset/verifikasi/registrasi dicatat ke `AuthEvent` tanpa kredensial (gagal catat tidak memblokir autentikasi); konfigurasi produksi gagal tertutup bila `DJANGO_DEBUG`, `DJANGO_SECRET_KEY`, host, atau cache bersama tidak eksplisit; balapan email/username/slug registrasi ditangani lewat `IntegrityError` dan indeks unik email case-insensitive; merek UI menjadi **Miselium**. 16 tes baru.
- Form mesin 2026-12-03: `acquisition_year` diganti `acquisition_date` (tanggal perolehan) sebagai dasar awal penyusutan; migrasi `0054` mengisi tanggal 1 Januari dari tahun lama, tanggal wajib di form, dan tanggal masa depan/sebelum 1900 ditolak. Suite SQLite **323 tes lulus**.
- Integrasi jurnal bahan dan mesin 2026-12-03: input material manual, impor Excel, dan mutasi `opening` membuat jurnal persediaan `1300` lawan ekuitas saldo awal `3290`; perolehan mesin membuat jurnal aset tetap `1500` lawan kas `1100`/utang usaha `2100` dengan pilihan pembayaran tunai/kredit. Mapping baru di-backfill untuk tenant lama lewat `finance/0006`; jurnal mengikuti status owner (posted/draft) dan seluruh penyimpanan dibatalkan bila jurnal gagal dibuat. 9 tes baru; suite SQLite **332 tes lulus**.
- Perbaikan total jurnal umum 2026-12-03: `JournalEntry` kini punya properti `total_debit`/`total_credit`; sebelumnya template memanggil atribut yang tidak ada sehingga filter `rupiah` menampilkan `Rp 0` di kartu total, footer rincian, dan kolom total daftar jurnal. Daftar jurnal memuat `prefetch_related("lines")` agar tidak menambah query per baris. 2 tes diperbarui; suite SQLite **332 tes lulus**.
- Suite core via pytest: **20 tes, semua lulus**.
- Format angka: preset `rupiah` kembali ke 0 desimal di form server dan `window.Angka`. Harga per unit material tampil `20.000`, bukan `20.000,0000`; 1 tes UI diperbarui dan suite penuh lulus.
- Konsistensi format angka 2026-12-03: filter `angka_ringkas`/`rupiah` kini mendelegasikan ke `core.angka.format_angka`; input jurnal dan saldo awal memakai preset `uang` 2 desimal agar nilai sen tidak hilang; hitungan dinamis memakai `window.Angka.formatInteger`/`format`; nilai resep/preset yang dimasukkan ke input dinamis diformat Indonesia sebelum ditampilkan; tampilan angka mentah (batas pengguna, hari inkubasi, umur mesin, jumlah baris impor, pagination, tab, dan metrik pencarian) memakai filter global. Verifikasi SQLite: **322 tes Django (termasuk 20 tes core) dan 20 tes pytest core lulus**, termasuk tes emas wrapper `window.Angka`.
- Regresi format input 2026-12-03: mengetik digit kelima pada input `rupiah` (mis. `2.000` + `0`) tidak lagi memotong nilai menjadi digit pertama. `window.Angka.sanitizeInput` membuang titik ribuan sebelum cleave-zen memformat ulang, sehingga `20.000` tampil utuh; backspace juga tidak mengubah grup ribuan menjadi desimal. `trimDecimalZeros` diperbaiki agar tidak membuang koma desimal (`1,50` tetap `1,5`, bukan `15`). 1 tes Node.js baru untuk mengetik/menghapus dan nilai awal kanonik; suite SQLite **322 tes lulus**.
- Regresi UI: modal tinjauan kini tersedia untuk tenant berstatus pending, dan error validasi registrasi tampil sebagai tooltip dekat field; 1 tes baru.
- Admin Tenant: status Arsip kini benar-benar dapat disimpan lewat form Tinjau, status nonaktif tidak lagi memunculkan toast error palsu, form tidak valid membuka kembali modal dengan tooltip, dan aktivasi ulang memperbaiki langganan yang sudah dibatalkan. Dashboard tenant tanpa langganan tidak lagi memicu `VariableDoesNotExist`; 4 tes regresi baru.
- Hapus permanen tenant (migrasi `0052_tenantpurgelog`): hanya status arsip, hanya superuser, konfirmasi ketik nama, ekspor JSON seluruh objek tenant, penghapusan berurutan yang menghormati `PROTECT`, dan `TenantPurgeLog` di luar relasi tenant. Akun anggota tanpa tenant lain ikut dibersihkan agar username/email dapat dipakai lagi saat registrasi, sedangkan akun staf dan anggota yang masih punya tenant lain dipertahankan. 5 tes regresi baru.
- Admin Platform: tambah/ubah fitur, paket, dan tenant kini berupa modal 900 px di halaman daftar; fitur paket dikelompokkan per modul induk. Form tidak valid membuka kembali modal dengan tooltip; 5 tes baru.
- `python -m pytest` sebelumnya gagal di tahap collection karena ikut
  memungut `tenancy/test_*.py`; `pytest.ini` sekarang membatasi ke `core`.
- Git: repo diinisialisasi 2026-12-01, commit baseline `09b8a41`.
  `cookies.txt`, `.env`, `*.sqlite3`, `.venv`, dan `node_modules` ter-ignore.
- CI: `.github/workflows/ci.yml` menjalankan pytest, cek migrasi, dan suite
  Django di PostgreSQL 18 pada push ke `master` dan pull request.
- Remote: `origin` → `github.com/gentong-gri/shroom`. Status push cabang kerja
  dilihat dengan `git status -sb`.

## Status milestone

| Tahap | Keadaan |
|---|---|
| M0 fondasi | selesai; CI dasar ada |
| M1–M2 alur lot & layar produksi | selesai |
| M3 bahan/resep/overhead | selesai, divalidasi dogfooding |
| M4 bibit F0/F1/F2 | backend + UI selesai |
| M5 panen/penjualan/laporan | sebagian; laporan HPP per lot (HTML/PDF/Excel), input draft overhead, tutup bulan, tarif provisional, snapshot true-up HPP, snapshot HPP penjualan baglog, dan late cost selesai; panen jamur segar (pool fruiting, model `Harvest`, jurnal kapitalisasi, halaman panen) selesai; penjualan jamur segar (daftar harga, tagihan + pembayaran + write-off + `MushroomLateCost`, halaman penjualan) selesai; rekap bulanan Jamur Segar + polish navigasi selesai; jurnal late cost belum |
| M5b portal & pesanan | sebagian; akun portal + persetujuan akses tenant (PR-1), notifikasi panen + stok per jenis + pembelian FIFO (PR-2), dan bukti transfer + COD + histori transaksi (PR-3) selesai; aplikasi Android, notifikasi email/WhatsApp, dan object storage media belum |
| M6 siap pilot | sebagian; throttle login/API, verifikasi email, reset kata sandi, kebijakan admin, dan sesi idle selesai; backup dan monitoring belum |
| M7 aplikasi Android native & QR | belum; API baru sebagian |
| M5c kepegawaian, absensi, payroll | belum; desain & keputusan tercatat |
| M5d fondasi keuangan | COA/jurnal/periode/mapping/audit, saldo awal terkunci, laporan inti, dan UI `/finance/` selesai; integrasi pembelian bahan (tunai/kredit), saldo awal bahan dari input manual/impor Excel, pelunasan utang pembelian, pemakaian bahan ke WIP, transfer baglog ke persediaan siap jual, jurnal penjualan dan pembayaran baglog, serta perolehan mesin sebagai aset tetap selesai; jurnal late cost, overhead, upah, register/kartu aset, dan penyusutan otomatis belum |
| M8 IoT kumbung | belum; desain tercatat |
| M9–M10 PostgreSQL, pilot | PostgreSQL untuk pengembangan/produksi dan CI selesai; pilot belum |

## Audit isolasi tenant (2026-12-01)

- 58 view function dan query pada 27 model ber-FK `tenant` diperiksa: tidak
  ditemukan IDOR langsung; filter `tenant`/`tenant_id` konsisten. Tiga view
  laporan HPP (halaman, PDF, Excel) memakai dekorator role dan filter
  `run__tenant`; view overhead memakai decorator owner/admin dan filter tenant
  eksplisit pada item maupun periode; view tutup bulan hanya owner dan memakai
  tenant dari request.
- View `/platform/...` memang global dan hanya untuk superadmin.
- `Customer` sengaja global; `CustomerForm` menolak perubahan identitas bila
  customer juga dipakai tenant lain, jadi tidak ada pengambilalihan data.
- 42 tes menyebut isolasi lintas tenant; belum ada tes generik per view.
- Celah yang ditutup: throttle login (5 kegagalan / 15 menit per IP+username,
  batas username 20, batas IP-wide 50 agar NAT tidak terkunci), throttle Django
  Admin dan token API, token API kedaluwarsa 30 hari, pencabutan token, dan
  invalidasi token saat kata sandi berubah. Throttle memakai cache bersama
  (Redis) dan penghitung atomik; produksi menolak start tanpa `DJANGO_CACHE_URL`.
- Celah tersisa: MFA staf belum tersedia; peristiwa autentikasi sudah dicatat
  ke `AuthEvent` tetapi belum dikirim ke logging/monitoring terpusat; backup dan
  staging belum ada.

## Risiko terbuka

- PostgreSQL sudah mendukung `select_for_update()` nyata, tetapi belum ada
  tes konkurensi untuk pembayaran, invoice, atau reservasi stok.
- Belum ada backup terjadwal, staging, atau monitoring.
- Isolasi tenant masih eksplisit per query; belum ada audit menyeluruh.
- API baru mencakup tenant dan material; aplikasi Android native di Fase 8
  membutuhkan API produksi, penjualan, dan QR.
- Payroll menyentuh upah, kasbon, PPh 21/BPJS: kesalahan hitung berisiko
  finansial dan kepatuhan; butuh verifikasi akuntan sebelum dipakai.
- Perangkat absensi/IoT adalah BYOD: variasi model, firmware, dan kualitas
  jaringan tenant menambah beban dukungan.

## Langkah terdekat

1. Modul Jamur Segar selesai (PR-1 panen, PR-2 penjualan, PR-3 rekap
   bulanan + polish navigasi). Portal Pelanggan: PR-1 akun + persetujuan
   tenant, PR-2 notifikasi panen + stok + pembelian FIFO, dan PR-3 bukti
   transfer + COD + histori transaksi selesai. Berikutnya: tunggu permintaan
   nyata (kriteria keluar Fase 6: 3–5 calon pengguna), lalu lengkapi REST API
   untuk aplikasi Android (Fase 8) dan siapkan media object storage produksi.
2. Keuangan lanjutan: jurnal late cost penjualan dan jurnal true-up
   fruiting, lalu dokumen sumber upah, register aset, dan penyusutan.
3. Fase 3: penilaian persediaan/WIP kumbung. Alur pembelian sudah selesai
   sampai pelunasan utang.
4. Fase 4: tes konkurensi, backup, dan monitoring.
5. Fase 5: kepegawaian, absensi BYOD, dan payroll; uji protokol mesin lebih
   awal agar lead time tidak menahan fase ini.
6. Fase 8: lengkapi REST API untuk aplikasi Android native (Kotlin).

## Riwayat singkat

- 2026-12-02: **Pelunasan utang pembelian bahan**. `MaterialPurchasePayment`
  mencatat pembayaran sebagian/penuh untuk pembelian kredit yang diterima;
  `pay_purchase()` mengunci pembelian, memvalidasi sisa utang dan tanggal, lalu
  memposting jurnal `2100 Utang Usaha`/`1100 Kas` lewat
  `finance.api.post_purchase_payment()`. `source_key` idempoten, owner posted,
  admin/manager draft, dan periode terkunci membatalkan seluruh pembayaran.
  Halaman pembelian menampilkan sisa utang, tombol Bayar, dan modal pembayaran;
  12 tes baru, total 260 tes Django.

- 2026-12-02: **Jurnal penjualan dan pembayaran baglog**. `finance/baglog_sales.py`
  membuat jurnal piutang `1200`/pendapatan `4100` dan HPP `5100`/persediaan
  `1320` saat tagihan terbit, serta kas `1100`/piutang `1200` saat pembayaran.
  `source_key` unik membuat posting idempoten; owner langsung posted,
  admin/manager draft; tenant tanpa `FinanceSetting` tetap bisa menjual tanpa
  jurnal. Late cost belum dijurnal. `kosongkan_produksi` sekarang ikut
  menghapus tagihan, late cost, pembayaran, dan reservasi lot yang dihapus,
  serta menolak jalan bila jurnal penjualannya sudah diposting atau dibalik.
  Halaman penjualan diperbaiki kembali menyebut stok Kumbung. 7 tes baru,
  total 248 tes Django.

- 2026-12-02: **COGS penjualan baglog + late cost**. Sumber baglog siap jual
  tetap **Kumbung**; transfer Inkubasi → Kumbung memindahkan WIP ke `1320`,
  lalu penjualan mengambil stok Kumbung. Baris tagihan menyimpan snapshot HPP
  per baglog dan status provisional/final. Tutup overhead mencatat selisih
  sebagai `BaglogLateCost` bertanda tanpa menimpa snapshot. Halaman penjualan
  menampilkan pendapatan, HPP, margin, late cost periode, serta kolom HPP
  awal/late cost/margin per tagihan. Migrasi `tenancy/0049` menambah skema dan
  `tenancy/0050` mengisi HPP tagihan lama secara idempoten; 2 tes baru, total
  241 tes Django.

- 2026-12-02: **Integrasi transfer baglog ke Kumbung**. Mutasi baglog baik +
reject dari inkubasi ke Kumbung memindahkan biaya WIP ke `1320 Persediaan
Baglog Siap Jual` / `1310 WIP Baglog`, dengan `source_key`
`baglog_transfer:{id}`. Nilai reject ikut ke baglog baik, transfer terakhir
membersihkan sisa WIP, dan draft pemakaian/transfer sebelumnya memblokir
transfer agar urutan biaya benar. Migrasi `finance/0004`; 7 tes baru, total 239
tes Django.

- 2026-12-02: **Integrasi pemakaian bahan ke WIP**. Setiap mutasi stok
pemakaian membuat jurnal `1310 WIP Baglog` / `1300 Persediaan Bahan` memakai
biaya rata-rata yang dibekukan saat mutasi, dengan `source_key`
`material_usage:{id}`. Owner langsung posting, admin/manager menghasilkan draft,
`adjustment_out` tidak dijurnal, dan kegagalan jurnal membatalkan mutasi.
`kosongkan_produksi` menghapus jurnal draft milik mutasi yang dihapus dan
berhenti bila ada jurnal posted. Migrasi `finance/0003`; 8 tes baru, total 232
tes Django.

- 2026-12-02: **Integrasi pembelian bahan tunai/kredit**. Migrasi
`tenancy/0048` menambahkan `MaterialPurchase.payment_type`. Penerimaan bahan
membuat jurnal persediaan dan kas/utang secara atomik dengan `source_key`
idempoten; owner langsung posting, admin/manager menghasilkan draft. Tenant
yang belum menyiapkan keuangan tetap bisa menerima stok tanpa jurnal. Tes baru
9; total 224 tes Django.

- 2026-12-02: **Fondasi ledger keuangan**. App `finance/` berisi COA 38 akun,
  mapping akun, tahun fiskal dan 12 periode, nomor dokumen, jurnal
  double-entry, pembalik, kunci periode, audit append-only, dan seed
  idempoten. Posting/pembalik/tutup periode hanya owner; draft boleh
  admin/manager. Migrasi `finance/0001_initial`; 19 tes baru, total 188 tes
  Django. Saat itu belum ada UI, saldo awal, laporan, dan integrasi dokumen
  sumber.

- 2026-12-02: **Saldo awal, laporan, dan UI keuangan**. Migrasi
  `finance/0002` menambahkan `OpeningBalanceBatch`/`OpeningBalanceLine` dengan
  validasi akun neraca, keseimbangan, referensi pendukung, persetujuan owner,
  dan penguncian otomatis setelah posting. Laporan buku besar, neraca saldo,
  laba rugi, dan neraca memakai jurnal posted. UI `/finance/` mencakup
  dashboard, COA, jurnal, saldo awal, dan laporan; aksi sensitif hanya owner.
  27 tes baru, total 215 tes Django dan 16 tes core. Integrasi dokumen sumber,
  register aset, dan penyusutan belum.

- 2026-12-02: **Rancangan modul keuangan double-entry** di
  [DESAIN-KEUANGAN.md](DESAIN-KEUANGAN.md): COA, jurnal, buku besar, laporan,
  aset, dan integrasi modul sumber. Default arsitektur sudah disetujui; revisi
  menambahkan tahun fiskal, saldo awal terkunci, piutang/utang + aging, alokasi
  pembayaran, kas/bank, audit log, constraint, onboarding, dan kunci dokumen
  sumber. Tahun fiskal Januari–Desember; cutover sekali di akhir bulan; aksi
  sensitif hanya owner. Saat rancangan dibuat belum ada kode; 169 tes
  Django. Bulan/tahun cutover per tenant masih terbuka.

- 2026-12-01: **Tarif provisional dan true-up HPP**. Sebelum tutup bulan,
  HPP memakai tarif final terakhir sebelum bulan (bulan pertama 0). Saat
  tutup, periode menyimpan tarif/total provisional dan true-up; tiap alokasi
  Logging menyimpan nominal provisional dan true-up. HPP final memakai nominal
  aktual, bukan provisional ditambah true-up. Halaman overhead menampilkan
  metrik dan rincian provisional/true-up. Ledger late cost dan penyesuaian
  nilai stok belum ada. Migrasi 0047; 4 tes baru, total 169 tes Django.

- 2026-12-01: **Overhead Produksi** di `/production/overhead/`
  (owner/admin, fitur `production-overhead`) mencakup input item draft per
  bulan dan **tutup bulan** oleh owner. Satu periode berisi kategori sewa,
  listrik/air/internet, penyusutan, tenaga kerja produksi, administrasi, dan
  lain-lain. Tutup bulan memerlukan minimal satu item dan satu Logging,
  membagi pool proporsional ke qty Logging dengan residu deterministik di
  Logging terakhir, lalu mengunci periode dan Logging bulan itu. Snapshot
  alokasi disimpan di `ProductionOverheadAllocation`; laporan HPP menambahkan
  porsi overhead lewat Logging sumber tanpa mengubah snapshot Inokulasi.
  Saat itu true-up dan reopening belum ada. Migrasi 0046; 5 tes baru, total
  165 tes Django.

- 2026-12-01: laporan HPP read-only ditambahkan di `/reports/hpp/` dengan
  filter bulan, rincian biaya per lot, rekap 12 bulan dalam tab aksesibel,
  cetak, PDF WeasyPrint, dan Excel. Angka diambil dari snapshot
  `InoculationAllocation`, bukan harga saat laporan dibuka. Akses dibatasi owner/admin/manager lewat fitur
  `hpp-report`; pada irisan ini overhead bulanan, tenaga kerja, dan late cost
  belum termasuk. Migrasi 0044. Jumlah tes Django menjadi 150.

- 2026-12-01: berkas tes besar `tenancy/tests/test_views.py` (2.834 baris,
  88 tes) dipecah per domain: `test_setup.py`, `test_ui.py`,
  `test_materials.py`, `test_machines.py`, `test_customers.py`,
  `test_baglog.py`, `test_mixing.py`, `test_logging.py`,
  `test_sterilization.py`, dan `test_inoculation.py`. Fixture `setUp`, lima
  helper, dan import umum dipusatkan di `tests/base.py`. Jumlah dan isi tes
  tidak berubah; 142 tes Django dan 16 tes core tetap lulus.
- 2026-12-01: paket Python `tenancy` dirapikan. Form dikelompokkan di
  `tenancy/forms/`, logika alur produksi dan stok di `tenancy/domain/`,
  dan seluruh tes di `tenancy/tests/`. Modul inti tetap di akar aplikasi
  (`models.py`, `services.py`, `views.py`, `urls.py`, dan lain-lain). Isi
  modul tidak diubah selain penyesuaian import; 142 tes Django, 16 tes
  core, `check`, dan cek migrasi tetap lulus.
- 2026-12-01: template `tenancy` dirapikan per domain: `auth`, `public`,
  `platform`, `materials`, `customers`, `machines`, `baglog`, `production`,
  dan `settings`. Nama file dipendekkan sesuai konteks folder, sementara
  `base.html`, `form_page.html`, `dashboard.html`, `global_search.html`, dan
  `partials/` tetap sebagai komponen bersama. Tidak ada perubahan perilaku;
  seluruh 142 tes tetap lulus.
- 2026-12-01: form mesin dan tarif energi digabung dalam satu modal. Mesin
  listrik memakai daya HP, efisiensi (default 85%), throughput pengamatan
  tenant, dan faktor beban 1,0; mesin bensin/solar memakai laju liter/jam.
  Tarif baru bisa dibuat sekaligus, dan mesin lama tetap memakai rumus
  konsumsi standar sebagai fallback. Migrasi 0043. Jumlah tes Django penuh
  menjadi 142 (termasuk 5 tes core mesin) dan pytest core 16.
- 2026-12-01: HPP Inokulasi kini membebankan overhead mesin opsional. Operator
  memilih satu mesin kategori Inokulasi; tarif energi pada tanggal proses dipakai,
  lalu overhead dibagi proporsional menurut baglog yang diproses. Snapshot
  disimpan di `InoculationRun.machine_overhead` dan tiap alokasi, sementara
  biaya bahan pendukung tetap dibagi menurut baglog baik. Ringkasan dan riwayat
  menampilkan bibit, bahan pendukung, overhead mesin, dan HPP per baglog secara
  terpisah. Migrasi 0042. Jumlah tes Django menjadi 135 dan tes core 11.
- 2026-12-01: penyiapan produksi dipecah menjadi wizard empat langkah
  (sumber bibit, jenis jamur, kesiapan bahan, ringkasan). Setiap langkah
  disimpan sendiri, boleh dilewati dan dilanjutkan kapan saja; tidak ada
  redirect paksa dari dashboard. Dashboard menampilkan checklist progres,
  sedangkan `/settings/varieties/` tetap menjadi halaman mandiri untuk
  mengelola jenis jamur. Penyelesaian mensyaratkan sumber bibit dan minimal
  satu jenis aktif; kesiapan bahan ditampilkan tetapi tidak memblokir.
  Jumlah tes Django menjadi 131.
- 2026-12-01: relasi fase material menjadi banyak-ke-banyak
  (`production_phases`). Satu bahan boleh dipakai di beberapa fase; Majun
  (bahan pendukung) kini dapat tercatat di Inokulasi dan Logging. Logging
  menerima bahan baku dan pendukung yang terdaftar pada fase Logging, tetapi
  aturan jumlah per baglog tetap hanya untuk bahan baku. Migrasi 0040 menyalin
  fase lama ke relasi baru. Jumlah tes Django saat itu 128.
- 2026-12-01: aturan pemakaian bahan Logging tidak lagi dikunci ke nama
  "Cincin Baglog". Setiap bahan baku Logging dapat ditandai
  `follows_baglog_count` dengan faktor `quantity_per_baglog` (mis. 1
  cincin/baglog, 0,005 kg majun/baglog, atau 0,25 m tali/baglog); jumlah
  dihitung ulang di server dan inputnya terkunci di UI. Migrasi data menandai
  bahan Cincin Baglog lama secara otomatis. Jumlah tes Django menjadi 124.
- 2026-12-01: Mixing mendukung mode manual tanpa resep dengan field estimasi
  jumlah baglog wajib; mode resep mengunci jumlah bahan non-acuan. Overhead
  mixer/press kini hanya membebankan mesin yang dipilih, dan bahan bakar
  steamer masuk material `energy` Sterilisasi. Jumlah tes Django menjadi 122.
- 2026-12-01: WeasyPrint ditambahkan untuk PDF server-side beserta tes
  render dan pustaka Pango di CI.
- 2026-12-01: keputusan integrasi perangkat dicatat di
  `docs/INTEGRASI-PERANGKAT.md`: absensi BYOD dengan daftar model teruji,
  payroll harian/borongan + kasbon dengan PPh 21/BPJS yang dapat dimatikan,
  serta IoT alert real-time + jadwal penyiraman lokal dengan override.
- 2026-12-01: keputusan UI mobile native Android (Kotlin) dicatat; PWA bukan
  jalur utama, iOS masih terbuka.
- 2026-12-01: throttle login (5 gagal/15 menit per IP dan per IP+username) dan
  token API berumur 30 hari ditambahkan beserta tes; merek template diseragamkan
  menjadi Miselium; pesan error login kini menampilkan pesan sebenarnya.
- 2026-12-01: enam tes yang tertinggal dari refactor UI diselaraskan (ikon
  `+` pada tombol, partial ringkasan biaya, formatter `display`), elemen rumus
  biaya dikembalikan, `pytest.ini` dan hasher tes ditambahkan, dokumen
  dirapikan dan dokumen usang dihapus.
