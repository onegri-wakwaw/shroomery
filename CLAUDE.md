# Miselium: panduan untuk Claude

Produk SaaS multi-tenant untuk pembudidaya jamur (Tiram Putih, Tiram Coklat,
Jamur Kuping), skala kecil sampai menengah. Fokus: costing HPP per lot dan
pelacakan baglog dari mixing sampai kumbung. Pemilik proyek bekerja sendirian
dan memakai AI untuk menulis kode, jadi kode harus mudah DIBACA dan DITINJAU.
Berkomunikasi dalam Bahasa Indonesia; UI dan pesan error juga Bahasa Indonesia.

**Merek di UI:** Miselium (footer / Tentang: Miselia Perkasa Mushroom).
**Nama teknis/repo:** shroomery.

## Dokumen acuan

- [docs/STATUS.md](docs/STATUS.md) — status tes, milestone, risiko, langkah
  dekat. Perbarui setiap selesai satu pekerjaan.
- [docs/CATATAN-INDUK.md](docs/CATATAN-INDUK.md) — aturan, keputusan, domain,
  tenancy, peta URL. Acuan utama.
- [docs/ROADMAP.md](docs/ROADMAP.md) — urutan fase sampai pilot.
- [docs/ATURAN-UI-GLOBAL.md](docs/ATURAN-UI-GLOBAL.md) dan
  [docs/KOMPONEN-UI.md](docs/KOMPONEN-UI.md) — standar UI.
- [docs/DESAIN-BIAYA-PRODUKSI.md](docs/DESAIN-BIAYA-PRODUKSI.md) — desain biaya.
- [docs/DESAIN-KEUANGAN.md](docs/DESAIN-KEUANGAN.md) — desain buku besar,
  COA, jurnal, laporan, dan aset.
- [docs/INTEGRASI-PERANGKAT.md](docs/INTEGRASI-PERANGKAT.md) — absensi BYOD,
  payroll, dan IoT kumbung.

Jangan menyalin isi dokumen itu ke sini; tautkan. Jika dokumen dan kode
bertentangan, kode + tes yang menang, lalu perbaiki dokumennya.

## Struktur proyek

```text
config/   konfigurasi Django, settings, dan perakitan URL
core/     aturan hitung Python murni + tes; tidak bergantung pada Django
tenancy/  aplikasi tenant: models, middleware, URL, API, dan katalog fitur
  domain/production/  mixing, logging, mesin, sterilisasi, inokulasi, overhead
  domain/inventory/  saldo material, pembelian, dan stok baglog/rak
  domain/sales/      pesanan baglog, HPP penjualan, dan late cost
  domain/reports/    laporan HPP dan periode
  domain/tenants/    ekspor dan purge data tenant
  forms/             validasi input; subpaket production/, inventory/, sales/
  view_modules/      HTTP handlers per area; production/ per fase produksi
  templates/ static/ UI server-rendered, CSS, JS, dan vendor
  migrations/ tests/ skema Django dan pengujian domain/integrasi
finance/  aplikasi buku besar, jurnal, laporan, API, migrasi, dan tes
 db/      skema SQL PostgreSQL referensi, bukan sumber migrasi Django
docs/     panduan, keputusan, status, dan rancangan proyek
```

`tenancy.models` tetap menjadi API model publik Django agar app label dan
migrasi stabil. Modul layanan lama langsung di bawah `tenancy.domain/` hanya
shim impor kompatibilitas; kode baru memakai subpaket domain di atas.
Dokumentasi docstring dan komunikasi proyek menggunakan Bahasa Indonesia.

Tidak ada paket `produksi/`, `templates/` di akar, atau `static/js/angka.js`.
Formatter angka ada di `tenancy/static/tenancy/app.js` (`window.Angka`).

## Keputusan pemilik (jangan diubah tanpa diskusi)

- Backend Django/Python. Tanpa framework NodeJS di server dan tanpa PHP.
- Frontend AlpineJS + TailwindCSS + HTMX + cleave-zen.
- Multi-tenant modular: `Feature`/`Plan`/`PlanFeature`/`Subscription`/
  `TenantFeatureAddon`; hak fitur lewat `feature_enabled()` di
  `tenancy/services.py`. Menu sidebar dibangun dari tabel `Feature` di
  `tenancy/context_processors.py` (cache 300 detik), bukan dari file menu.
  Jangan menambah menu hardcoded.
- Kerangka halaman: sidebar collapsible; topbar berisi judul, info halaman,
  avatar; konten grid tiga baris (metrik, aksi/filter, data).
- Portal pelanggan: Stok Jamur, Pesanan, histori transaksi, harga per
  pelanggan. Tidak menampilkan HPP, lot internal, reject, atau overhead;
  isolasi dua lapis (tenant dan pelanggan).
- UI mobile: aplikasi **Android native (Kotlin)** di atas REST API `/api/...`;
  web server-rendered tetap untuk desktop/admin. PWA bukan jalur utama. iOS
  belum diputuskan.
- Perangkat absensi BYOD dengan daftar model teruji; pekerja harian/borongan
  dan kasbon; PPh 21/BPJS opsional per tenant. IoT: alert real-time + jadwal
  penyiraman lokal dengan override.
- QR di level rak, bukan per batch.
- Istilah **kumbung** (bukan “kebun”); modul **Manajemen Baglog** (bukan
  “Stok Baglog”).
- Format angka global: titik ribuan, koma desimal. `AngkaInput`/`data-angka`,
  `window.Angka` (cleave-zen), parser server `core/angka.py`. Tanpa
  formatter/parser per halaman, tanpa `parseFloat`/`parseInt`.
- UI: semua form POST setelah login memakai modal 900 px (konfirmasi tanpa
  field dikecualikan); hasil aksi lewat toast global; error validasi berupa
  tooltip dekat field. Pencarian/filter GET, logout, dan ganti tenant
  dikecualikan.
- Overhead umum dialokasikan per baglog yang diproduksi bulan itu; tenaga
  kerja rutin masuk overhead, borongan yang bisa ditelusuri boleh langsung.
- Tenant tidak dihapus permanen secara default: status ditangguhkan/ditolak,
  data dipertahankan. Purge hanya lewat alur dua langkah (arsip → ekspor +
  ketik nama tenant, superuser saja) dengan `TenantPurgeLog`.
- Login lewat `/accounts/login/`. Superadmin tanpa tenant diarahkan ke
  `/platform/tenants/`; pengguna tenant ke `/workspace/`. Django Admin di
  `/django-admin/`.
- Database PostgreSQL (lokal lewat `docker compose up -d db`, konfigurasi
  `.env`). SQLite hanya jalur cadangan `DB_ENGINE=sqlite`; MariaDB/MySQL bukan
  target baru.

## Aturan keras

1. `core/` Python murni: tidak mengimpor Django. Semua uang dan jumlah memakai
   `Decimal`, bukan float. View memuat data → memanggil `core`/layanan →
   menyimpan hasil dalam satu `transaction.atomic()`.
2. Biaya yang sudah keluar tidak hilang. Reject/kontaminasi dibagi ke unit
   selamat; nilai kerugian hanya MEMO. Lot tidak digabung, hanya dipecah;
   sterilisasi merata-ratakan tertimbang per run.
3. Setiap logika biaya baru wajib punya tes dari angka yang bisa dihitung
   tangan.
4. Isolasi tenant EKSPLISIT: tidak ada `TenantModel` atau manager yang
   memfilter otomatis. Setiap query data tenant harus menyertakan
   `tenant=request.tenant`/`tenant_id`. Dekorator di
   `tenancy/view_modules/access.py` hanya menjaga akses. Setiap view baru
   wajib punya tes lintas tenant (B tidak bisa membaca/mengubah A). Hindari
   `bulk_create` dan `raw()`.
5. Operasi stok/lot: dalam transaksi dan `select_for_update()` pada baris yang
   dibaca lalu ditulis.
6. Migrasi di-commit; jangan mengedit migrasi yang sudah diterapkan.
7. Jangan commit rahasia (`SECRET_KEY`, kredensial DB, `.env`).
8. Kerja lewat cabang dan PR, bukan langsung ke `main`.
9. DRY: satu sumber kebenaran untuk aturan domain; jangan menyatukan aturan
   yang hanya mirip.
10. Form operasional setelah login wajib modal global; halaman publik biasa.
11. Notifikasi hasil tindakan wajib toast global; dilarang `alert()`,
    `confirm()`, `prompt()`.
12. Input angka wajib `AngkaInput`/`data-angka` + `window.Angka`; parser server
    hanya `core/angka.py`.

## Perintah

```bash
docker compose up -d db                  # PostgreSQL lokal; tunggu healthy
python -m pytest                                # tes core (pytest.ini: testpaths=core)
DJANGO_FAST_HASHER=1 python manage.py test   # 321 tes di SQLite/PostgreSQL
python manage.py makemigrations && python manage.py migrate
python manage.py seed_catalog                   # katalog fitur & paket (idempoten)
```

## Keputusan yang masih terbuka

- Overhead umum: tutup bulan final, tarif provisional, snapshot true-up HPP,
  dan late cost penjualan baglog sudah jalan; jurnal late cost, jurnal
  penyesuaian nilai stok, dan penilaian persediaan/WIP kumbung belum.
- Row-Level Security PostgreSQL sebagai lapisan kedua isolasi.
- Login berbasis email (sekarang `username` diisi email).
- Verifikasi email wajib atau cukup approval admin.
- Konkurensi, antrean tugas (Celery/Redis), dan hosting bersama.
- Platform iOS, strategi token aplikasi native, cakupan layar native.
- Daftar model mesin absensi, parameter PPh 21/BPJS, satuan borongan, batas
  kasbon, kanal alert IoT, dan batas penyiraman.
