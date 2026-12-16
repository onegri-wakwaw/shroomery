# Desain Portal Pelanggan — Miselium / Shroomery

Status: **DRAF — menunggu review owner.** Q1–Q5 sudah dikonfirmasi owner pada
2026-12-16 (lihat §0). Q6–Q14 memakai rekomendasi default dokumen ini dan dapat
ditolak saat review implementasi. Rencana implementasi: PR-1 s.d. PR-3 (§10).

Status implementasi: **PR-1, PR-2, dan PR-3 selesai** (PR-1: akun portal +
persetujuan akses tenant + fitur `portal-customer` + halaman tenant "Portal
Pelanggan", 34 tes; PR-2: notifikasi panen + stok per jenis + pembelian portal
FIFO + tagihan + jurnal draft, 39 tes; PR-3: bukti transfer + COD + histori
transaksi, 26 tes). Batas yang tersisa: object storage media produksi,
notifikasi email/WhatsApp, dan aplikasi Android (Fase 8).

Dokumen terkait:

- [DESAIN-PENJUALAN-JAMUR-SEGAR.md](DESAIN-PENJUALAN-JAMUR-SEGAR.md) — panen,
  pool fruiting, harga, tagihan, pembayaran, write-off, late cost.
- [DESAIN-KEUANGAN.md](DESAIN-KEUANGAN.md) — COA, aturan posting per sumber,
  tutup buku dan late cost.
- [CATATAN-INDUK.md](CATATAN-INDUK.md) — istilah domain, hak fitur, peta URL.
- [ATURAN-UI-GLOBAL.md](ATURAN-UI-GLOBAL.md) — modal 900 px, toast, format angka,
  pengelompokan tabel.

## 0. Ringkasan keputusan

| Topik | Status | Keputusan |
|---|---|---|
| Alur pembelian di portal | [KEPUTUSAN] Q1 | **Tidak ada model pesanan/approval pesanan.** Setelah panen diposting, pelanggan diberi tahu lewat *in-app notification* (web dan Android), lalu pelanggan **membeli langsung** di portal; pembelian langsung menjadi tagihan |
| Model akun portal | [KEPUTUSAN] Q2 | **Satu akun global per pelanggan** (Django `User` + profil `Customer`). Pelanggan sendiri memilih tenant yang ingin dipakai; pilihan **tidak otomatis aktif** — tenant terpilih wajib menyetujui akses |
| Cara bayar | [KEPUTUSAN] Q3 | **Transfer (unggah bukti transfer) dan bayar di tempat (COD)** keduanya didukung |
| Visibilitas stok | [KEPUTUSAN] Q4 | **Kg tersedia per jenis** (agregat seluruh lot). Tanpa nomor lot, HPP, reject, write-off, atau overhead |
| Paket fitur | [KEPUTUSAN] Q5 | **Premium** — fitur baru `portal-customer` (bukan add-on) |
| Kanal notifikasi | [DEFAULT] Q6 | *In-app* di web untuk v1; model notifikasi & aturan query dibuat agar endpoint Android (Fase 8) tinggal memakai |
| Cakupan produk | [DEFAULT] Q7 | **Jamur segar saja** pada v1; penjualan baglog ke portal menyusul sebagai PR terpisah |
| Sumber harga | [DEFAULT] Q8 | Harga daftar: harga khusus pelanggan bila ada, jika tidak harga dasar tenant; **snapshot** harga saat pembelian |
| Alokasi stok | [DEFAULT] Q9 | **FIFO**: lot dengan panen terlama lebih dulu dialokasikan |
| Bukti transfer | [DEFAULT] Q10 | Unggah berkas jpg/png/pdf, maksimal 5 MB; COD tanpa berkas |
| Jurnal tagihan portal | [DEFAULT] Q11 | **Draft** — aktor portal bukan owner tenant, jadi owner mem-posting di halaman Keuangan (pola aktor non-owner yang sudah dipakai) |
| Pengurangan stok | [DEFAULT] Q12 | Stok turun **saat tagihan terbit**; tidak ada reservasi (konsisten tagihan langsung DESAIN-PENJUALAN-JAMUR-SEGAR Q9) |
| Pencabutan akses | [DEFAULT] Q13 | Tenant dapat menolak permintaan, mencabut akses aktif, dan mengaktifkan kembali |
| Minimum pembelian | [DEFAULT] Q14 | 0,1 kg per jenis jamur per pembelian |

## 1. Tujuan dan ruang lingkup

### 1.1 Tujuan

Memberi pelanggan mushroom farm **kanal langsung untuk melihat panen yang
tersedia dan membeli jamur segar**, tanpa membuka data internal:

- pelanggan melihat notifikasi panen dan stok (**kg per jenis**, tanpa lot/HPP);
- pelanggan membeli langsung dan menerima tagihan di portal;
- pelanggan membayar (transfer + bukti, atau COD) dan memantau status;
- tenant mengatur siapa yang boleh memakai portal tenant-nya.

### 1.2 Di dalam ruang lingkup

1. **Akun portal pelanggan**: pendaftaran mandiri, login terpisah dari akun
   staf tenant, reset kata sandi.
2. **Permintaan & persetujuan akses tenant** oleh tenant.
3. **Notifikasi panen in-app** di portal (web) saat panen diposting.
4. **Stok jamur per jenis** untuk pelanggan yang aksesnya disetujui.
5. **Pembelian di portal**: alokasi FIFO, snapshot harga, tagihan, jurnal.
6. **Pembayaran**: unggah bukti transfer + verifikasi tenant, serta COD.
7. **Histori transaksi** pelanggan (tagihan, pembayaran, status).
8. **Halaman tenant "Portal Pelanggan"**: daftar pelanggan portal, permintaan
   akses, persetujuan/penolakan/cabut, verifikasi bukti transfer, pencatatan
   pembayaran COD.
9. **Fitur katalog `portal-customer`** (Premium) + menu sidebar dari
   `route_map`.

### 1.3 Di luar ruang lingkup (follow-up eksplisit)

- **Penjualan baglog ke portal** — model baglog memakai satuan & reservasi rak
  sendiri; menyusul sebagai PR terpisah (Q7).
- **Aplikasi Android native** (Fase 8) — endpoint REST untuk portal belum dibuat
  di sini; notifikasi sudah dirancang agar bisa dilayani API.
- **Notifikasi email/WhatsApp** untuk pelanggan — kanal in-app dulu; push
  WhatsApp butuh keputusan biaya/integrasi.
- **Retur, diskon, void, dan harga bertingkat** — sama dengan batasan penjualan
  baglog v1.
- **Rating/ulasan pelanggan, promo, dan keranjang multi-pesanan**.
- **Jurnal late cost** (terbuka di DESAIN-KEUANGAN §8) — tidak diubah modul ini.
- **Uang muka / DP** — pembayaran dicatat penuh setelah verifikasi.

## 2. Kondisi saat ini dan gap

Sudah ada (terverifikasi di kode 2026-12-16):

- `Customer` (profil global) + `TenantCustomer` (relasi per tenant, peran
  `is_buyer`/`is_supplier`, `is_active`) di `tenancy/models.py:347-387`.
- Modul **Customer** (`tenancy/view_modules/customers.py`) sudah mengelola
  master pelanggan per tenant, tetapi placeholder-nya masih menulis "Akun dan
  undangan portal belum aktif".
- Penjualan jamur segar lengkap: `MushroomSalePrice`, `MushroomInvoice`,
  `MushroomInvoiceLine`, `MushroomPayment`, `MushroomLateCost`,
  `MushroomWriteOff` serta domain `tenancy/domain/sales/mushroom_sales.py`.
- Panen `Harvest` (kg per lot, HPP beku per kg) + notifikasi ledger rak.
- Jurnal tagihan/pembayaran jamur sudah idempoten lewat `source_key`
  (`finance/mushroom_sales.py`).
- API REST minimal (`tenancy/api.py`: token, info tenant, CRUD material) dengan
  `SessionAuthentication` + `ExpiringTokenAuthentication`.

Gap:

1. **Tidak ada identitas portal** — pelanggan tidak punya akun, kredensial, atau
   undangan; `Customer` belum terhubung ke `User`.
2. **Tidak ada persetujuan tenant** — relasi `TenantCustomer` dibuat langsung
   oleh staf tenant; pelanggan tidak bisa meminta akses sendiri.
3. **Tidak ada kanal notifikasi** — panen tidak pernah sampai ke pelanggan.
4. **Tidak ada alur pembelian dari sisi pelanggan** — tagihan selalu terbit dari
   aplikasi tenant (Q9 modul jamur).
5. **Tidak ada bukti transfer** — `MushroomPayment` langsung membukukan kas.
6. **Belum ada feature/menu portal** — katalog fitur tidak punya
   `portal-customer`; dokumen uji manual sudah menyebut "Premium = Portal
   pelanggan" tetapi kode belum punya.
7. **Belum ada MEDIA_ROOT** — unggah bukti transfer butuh konfigurasi media.

## 3. Konsep domain

- **Akun portal** = pasangan `User` (kredensial) + `Customer` (profil global).
  Satu akun per pelanggan, dipakai di semua tenant yang ia-linked.
- **Akses tenant** = relasi `PortalTenantAccess(tenant, customer)` dengan status
  `pending` → `approved` / `rejected`, plus `revoked` untuk mencabut akses.
  Akses **tidak otomatis** hanya karena pelanggan memilih tenant (Q2).
- **Notifikasi** = `PortalNotification(tenant, customer)` bertipe: panen
  tersedia, akses disetujui/ditolak, tagihan terbit, pembayaran tercatat,
  bukti transfer diverifikasi/ditolak. Notifikasi dibuat oleh sistem saat
  kejadian terjadi; tidak ada "// kirim" manual di v1.
- **Stok portal** = agregat kg tersedia per jenis. Sumbernya tetap
  `Harvest` − terjual − write-off (lot internal tidak pernah keluar ke
  pelanggan).
- **Pembelian portal** = "tagihan langsung" dari sisi pelanggan: sistem
  memilih lot secara FIFO, membekukan harga daftar dan HPP lot, lalu menerbitkan
  `MushroomInvoice` + `MushroomInvoiceLine` dan menjurnalnya.
- **Pembayaran** = `MushroomPayment` (dokumen kas) + `MushroomPaymentProof`
  (berkas bukti transfer, status `pending/verified/rejected`). COD tidak butuh
  berkas; pembayaran dicatat tenant saat penyerahan.

## 4. Alur utama

### 4.1 Pendaftaran pelanggan & permintaan akses

```
Pelanggan (belum login)
  → /portal/register/  (nama, email, telepon, kata sandi)
  → dibuatkan User + Customer + PortalAccount
  → masuk ke portal (beranda kosong + daftar tenant)
  → pilih tenant (cari nama/slug) → membuat PortalTenantAccess(pending)
  → alur tenant: ada permintaan akses di halaman "Portal Pelanggan"
```

Akun portal **tidak bisa** masuk ke `/accounts/login/` (akun staf) dan akun
staf **tidak bisa** masuk ke `/portal/login/`. Pemisahan ini dijaga di level
form login, bukan hanya di level view.

### 4.2 Persetujuan akses oleh tenant

```
Tenant (owner/admin/manager) → /portal-pelanggan/
  → tab "Permintaan akses": Lihat detail (nama, email, telepon) → Setujui / Tolak
  → saat disetujui: buat/aktifkan TenantCustomer(tenant, customer, is_buyer=True)
  → pelanggan mendapat notifikasi "akses disetujui" dan langsung bisa memakai portal tenant itu
  → tab "Pelanggan portal": Cabut akses (revoked) / Aktifkan kembali
```

Setelah pelanggan disetujui pada beberapa tenant, portal menampilkan pemilih
tenant; semua query portal dibatasi tenant **dan** pelanggan.

### 4.3 Panen → notifikasi

```
Tenant mencatat panen (create_harvest)
  → bila fitur portal-customer aktif dan ada pelanggan dengan akses approved:
       buat PortalNotification(tenant, customer, kind=harvest,
                               harvest, variety, quantity_kg)
  → pelanggan melihat lonceng notifikasi + badge "belum dibaca" di portal web
  → aplikasi Android (Fase 8) membaca sumber data yang sama
```

Notifikasi menampilkan **jumlah panen** (kg) dan jenis jamur. Pelanggan tidak
melihat lot, rak, HPP, atau biaya overhead.

### 4.4 Pembelian di portal

```
Pelanggan → /portal/stok/ (kg tersedia per jenis + harga/kg)
  → pilih kg per jenis (≥ 0,1 kg, maksimal stok tersedia) + cara bayar
  → POST (modal 900 px) → domain purchase_portal_mushroom(...)
       - kunci Tenant + lot yang dialokasikan (FIFO)
       - harga: current_mushroom_price(customer) → snapshot
       - HPP: rata-rata berjalan lot (sama seperti tagihan tenant)
       - buat MushroomInvoice(source=portal, payment_method=transfer|cod) + lines
       - post_mushroom_invoice → jurnal (draft, Q11)
  → tagihan langsung tampil di portal + notifikasi
```

Pemeriksaan yang wajib: tenant aktif, fitur `portal-customer` aktif, akses
pelanggan `approved` pada tenant itu, stok cukup, harga tersedia.

### 4.5 Pembayaran

```
Transfer:
  Pelanggan → /portal/tagihan/<id>/ → unggah bukti (modal) → PortalNotification
  Tenant → /portal-pelanggan/ → tab "Bukti transfer" → Verifikasi / Tolak
     Verifikasi → record_mushroom_payment (jurnal kas) → notifikasi pelanggan

COD:
  Pelanggan memilih "Bayar di tempat" saat pembelian
  Tenant mencatat pembayaran saat penyerahan (modal) → jurnal kas → notifikasi
```

Berkas bukti tidak boleh diunduh pelanggan lain; hanya pemilik tagihan dan
staf tenant yang sama.

### 4.6 Histori transaksi

Pelanggan melihat daftar tagihan (nomor, tanggal, total, status bayar), daftar
pembayaran, dan status bukti transfer. Halaman ini **tidak** menampilkan HPP,
margin, lot, atau biaya internal.

## 5. Model data

Semua model baru berada di `tenancy/models.py` (API model publik) dan
dimigrasikan bertahap.

### 5.1 `PortalAccount`

| Field | Tipe | Keterangan |
|---|---|---|
| `user` | OneToOne `AUTH_USER_MODEL` | Kredensial login; `is_active` mengikuti User |
| `customer` | OneToOne `Customer` | Profil global; email pelanggan dipakai sebagai identitas login |
| `created_at` | DateTime | — |

Guard: `user` tidak boleh punya `Membership` aktif (akun staf tidak boleh
sekaligus akun portal); `customer.email` wajib terisi.

### 5.2 `PortalTenantAccess`

| Field | Tipe | Keterangan |
|---|---|---|
| `tenant` | FK `Tenant` | Tenant tujuan |
| `customer` | FK `Customer` | Pelanggan peminta |
| `status` | Char (pending/approved/rejected/revoked) | Default `pending` |
| `requested_at` | DateTime | — |
| `decided_by` | FK User (null) | Staf yang memutuskan |
| `decided_at` | DateTime (null) | — |
| `note` | Char(240) | Catatan tenant |

Constraint unik `(tenant, customer)`. `save()` memaksa `tenant` aktif.

### 5.3 `PortalNotification`

| Field | Tipe | Keterangan |
|---|---|---|
| `tenant` | FK `Tenant` | — |
| `customer` | FK `Customer` | — |
| `kind` | Char | `harvest`, `access_approved`, `access_rejected`, `invoice_issued`, `payment_recorded`, `proof_verified`, `proof_rejected` |
| `title` | Char(160) | Judul ringkas |
| `body` | Char(240) | Keterangan singkat (tanpa data internal) |
| `harvest` | FK `Harvest` (null) | Sumber notifikasi panen |
| `variety` | FK `Variety` (null) | Jenis jamur pada notifikasi panen |
| `quantity_kg` | Decimal(15,4) (null) | Kg panen pada notifikasi panen |
| `invoice` | FK `MushroomInvoice` (null) | Tagihan terkait |
| `created_at` | DateTime | — |
| `read_at` | DateTime (null) | — |

Index `(tenant, customer, created_at)`. Query portal **wajib** memfilter
`tenant` **dan** `customer`.

### 5.4 Perubahan pada `MushroomInvoice`

| Field | Tipe | Keterangan |
|---|---|---|
| `source` | Char(12) | `tenant` (default) atau `portal` |
| `payment_method` | Char(12) | `transfer` (default) atau `cod` |

Neither field mengubah snapshot yang sudah ada; migrasi mengisi nilai default
untuk tagihan lama.

### 5.5 `MushroomPaymentProof`

| Field | Tipe | Keterangan |
|---|---|---|
| `tenant` | FK `Tenant` | — |
| `invoice` | FK `MushroomInvoice` | Tagihan yang dibayar |
| `file` | FileField | Bukti transfer (jpg/png/pdf, maks 5 MB) |
| `amount` | Decimal(19,2) | Nominal yang dibayarkan pelanggan |
| `uploaded_by` | FK User | Pelanggan yang mengunggah |
| `uploaded_at` | DateTime | — |
| `status` | Char(12) | `pending` (default), `verified`, `rejected` |
| `reviewed_by` | FK User (null) | Staf tenant yang memverifikasi |
| `reviewed_at` | DateTime (null) | — |
| `note` | Char(240) | Catatan verifikasi/penolakan |

Berkas tidak boleh dihapus; status hanya maju (pending → verified/rejected).

### 5.6 Unggah berkas

`MEDIA_ROOT`/`MEDIA_URL` baru diperkenalkan (§7.4). Validasi: ekstensi
`jpg/jpeg/png/pdf`, ukuran ≤ 5 MB, nama berkas di-random (UUID) dan disimpan
per tenant/tagihan. Penyajian media pada produksi lewat reverse proxy
(dokumentasi di STATUS).

## 6. Isolasi dan keamanan

1. **Dua lapis** — setiap query portal memfilter `tenant=` **dan**
   `customer=` (akun portal). Contoh:
   `MushroomInvoice.objects.filter(tenant=tenant, customer=customer_link)`.
2. **Akses tenant** — sebelum membuka halaman portal, akses
   `PortalTenantAccess(tenant, customer)` harus `approved`.
3. **Akun staf vs akun portal** — form login saling menolak; `TenantContextMiddleware`
   hanya menghasilkan `request.tenant` bila ada `Membership` aktif, sehingga
   akun portal tidak pernah mendapat `request.tenant` (harus lewat helper
   portal sendiri).
4. **Dokumen sumber** — `create_mushroom_invoice` tetap dipakai (dengan
   refactor kecil) sehingga snapshot HPP dan jurnal tetap sama
   dengan tagihan tenant.
5. **Bukti transfer** — hanya pemilik tagihan dan staf tenant yang sama boleh
   mengunggah/melihat berkas.
6. **Audit** — setiap persetujuan akses, penolakan, cabut akses, verifikasi
   bukti, dan pencatatan pembayaran COD tercatat pada `TenantAuditLog`.
7. **Rate limit** — login portal memakai throttle yang sama dengan login staf
   (`LoginThrottleMixin`) dengan scope terpisah.
8. **Ganti tenant** — permintaan eksplisit "pakai tenant ini" hanya diterima
   bila akses pelanggan pada tenant itu `approved`; permintaan ditolak tidak
   boleh jatuh ke tenant approved lain (tenant aktif yang sedang dipakai tetap
   dipertahankan).

## 7. Aturan UI

### 7.1 Halaman publik

`/portal/`, `/portal/login/`, `/portal/register/`, `/portal/reset/` mengikuti
halaman publik: tanpa sidebar workspace, form boleh langsung di halaman
(ATURAN-UI-GLOBAL §1.2), footer "Miselium · Miselia Perkasa Mushroom".

### 7.2 Area portal (setelah login)

- Layout portal terpisah: topbar (nama tenant terpilih, pemilih tenant,
  lonceng notifikasi, nama pelanggan, keluar) + konten.
- Semua form POST memakai **modal 900 px** (termasuk unggah bukti transfer dan
  form pembelian).
- Hasil aksi lewat **toast global**; validasi gagal tampil sebagai tooltip
  dekat field.
- Angka memakai `window.Angka` / `AngkaInput` (kg 4 desimal, rupiah 2 desimal).
- Tabel yang saling terkait dikelompokkan dengan tab aksesibel
  (`tablist`/`tab`/`tabpanel`) sesuai ATURAN-UI-GLOBAL §4.

### 7.3 Halaman tenant "Portal Pelanggan"

Lima tab (PR-3): **Menunggu** (permintaan akses), **Akses aktif** (pelanggan
portal), **Nonaktif** (ditolak/dicabut), **Tagihan portal**, dan **Bukti
transfer**. Setiap tab punya aksi yang jelas; pencarian/filter memakai GET.
Semua aksi tulis (setujui/tolak/cabut, verifikasi/tolak bukti, catat
pembayaran COD) berada di **modal 900 px** dengan toast global.

### 7.4 Media

`MEDIA_ROOT = BASE_DIR / "media"` dan `MEDIA_URL = "/media/"`; `media/` masuk
`.gitignore`. Berkas **tidak** dilayani Django sebagai direktori statis —
`MEDIA_ROOT` tidak dipetakan ke URL publik. Bukti transfer hanya dibaca lewat
view terlindungi: `/portal/bukti/<id>/` (pemilik tagihan) dan
`/portal-pelanggan/bukti/<id>/` (staf tenant yang sama); keduanya menolak
pemohon lain dengan 404. Produksi tetap butuh object storage atau reverse
proxy yang replicating aturan akses tersebut (dokumentasi STATUS).

## 8. Aturan keuangan

- Tagihan portal memakai jurnal yang **sama** dengan tagihan tenant:
  `Dr 1200 AR / Cr 4200 Pendapatan Jamur` dan `Dr 5200 HPP / Cr 1330
  Persediaan Jamur` (`finance/mushroom_sales.py`, idempoten `source_key`).
- Karena portal customer bukan owner tenant, jurnal **draft** (Q11) sampai
  owner mem-posting di halaman Keuangan — sama seperti tagihan yang dibuat
  admin/manager.
- Pembayaran (transfer terverifikasi atau COD) memakai `record_mushroom_payment`
  → `Dr 1100 Kas / Cr 1200 AR`.
- Bukti transfer **tidak** pernah membukukan kas; hanya `MushroomPayment`
  yang boleh dilakukan.
- Late cost tetap di luar cakupan; nilai yang tampil di portal adalah nilai
  jual saja — HPP/margin tidak pernah tampil ke pelanggan.

## 9. Peta URL

| Halaman | URL | Akses |
|---|---|---|
| Landing portal | `/portal/` | tamu |
| Daftar akun portal | `/portal/register/` | tamu |
| Login portal | `/portal/login/` | tamu |
| Logout portal | `/portal/logout/` | pelanggan |
| Pilih tenant | `/portal/tenant/pilih/` | pelanggan |
| Beranda portal | `/portal/beranda/` | pelanggan + akses approved |
| Stok jamur + form pembelian (modal 900 px) | `/portal/stok/` | pelanggan + akses approved |
| Tagihan | `/portal/tagihan/` | pelanggan + akses approved |
| Detail tagihan | `/portal/tagihan/<int:invoice_id>/` | pemilik tagihan |
| Berkas bukti transfer (pelanggan) | `/portal/bukti/<int:proof_id>/` | pemilik tagihan + akses approved |
| Notifikasi | `/portal/notifikasi/` | pelanggan + akses approved |
| Riwayat transaksi | `/portal/riwayat/` | pelanggan + akses approved |
| Manajemen portal (tenant) | `/portal-pelanggan/` | staf tenant + fitur `portal-customer` |
| Berkas bukti transfer (tenant) | `/portal-pelanggan/bukti/<int:proof_id>/` | staf tenant yang sama |

Catatan implementasi PR-2: pembelian tidak memakai URL terpisah
(`/portal/beli/` pada draf awal). Form pembelian hidup di **modal 900 px** pada
halaman stok dan di-POST ke URL yang sama (`/portal/stok/`), sehingga
validasi gagal membuka kembali modal dengan pesan di dekat field.

## 10. Rencana implementasi bertahap

| PR | Isi | Keluaran |
|---|---|---|
| PR-1 | `PortalAccount`, `PortalTenantAccess`, feature `portal-customer` (Premium) + `route_map`, halaman publik portal (daftar/login/keluar), pemilih tenant + permintaan akses, halaman tenant "Portal Pelanggan" (permintaan & pelanggan portal), guard akun staf vs portal, tes isolasi | Pelanggan bisa mendaftar, meminta akses, dan disetujui tenant |
| PR-2 | `PortalNotification` + notifikasi panen otomatis saat `create_harvest`, halaman stok per jenis + pembelian portal (alokasi FIFO, snapshot harga/HPP, tagihan, jurnal draft), notifikasi tagihan, tes angka hitung tangan | Pelanggan melihat panen dan bisa membeli |
| PR-3 | `MushroomPaymentProof` + unggah bukti transfer (MEDIA_ROOT), verifikasi/penolakan tenant, COD, riwayat transaksi portal, polish UI + dokumentasi | Pembayaran tuntas dan histori transaksi |

Status: PR-1 **sudah dikirim** — akun portal, persetujuan akses tenant, fitur
`portal-customer` (Premium), dan halaman tenant `/portal-pelanggan/`.
PR-2 **sudah dikirim** — `PortalNotification` (migrasi `tenancy/0061`), notifikasi
panen otomatis di `create_harvest`, notifikasi keputusan akses dan tagihan,
halaman stok per jenis `/portal/stok/` dengan form pembelian modal 900 px,
alokasi lot FIFO, snapshot harga + HPP, tagihan `source=portal`, dan jurnal
**draft**. PR-3 **sudah dikirim** — `MushroomPaymentProof` (migrasi
`tenancy/0062`), unggah bukti transfer dari halaman tagihan (modal 900 px,
jpg/jpeg/png/pdf maks 5 MB), tab **Bukti transfer** di halaman tenant
(verifikasi/tolak + catatan), pencatatan COD tanpa berkas, dan halaman
histori `/portal/riwayat/`.

Catatan implementasi PR-3:

- Bukti transfer **tidak pernah** membukukan kas; verifikasi baru mencatat
  `MushroomPayment` + jurnal `Dr 1100 / Cr 1200`, penolakan tidak.
- Status bukti hanya maju satu kali (`pending` → `verified`/`rejected`);
  berkas, nominal, dan tagihan tidak boleh diubah, dan berkas tidak dapat
  dihapus.
- Nominal bukti tidak boleh melebihi sisa tagihan; hanya satu bukti
  `pending` per tagihan.
- COD dicatat tenant saatandover pada tab **Tagihan portal** (modal "Catat
  pembayaran"), tanpa berkas bukti.
- Penyajian berkas memakai view terlindungi (`/portal/bukti/<id>/` untuk
  pemilik tagihan, `/portal-pelanggan/bukti/<id>/` untuk staf tenant);
  `MEDIA_ROOT` tidak dipetakan ke URL publik, jadi URL mentah tidak bisa
  dipakai pelanggan lain. Object storage/reverse proxy produksi belum
  disiapkan (§7.4).

Keterbatasan PR-3 yang diketahui: belum ada halaman "ubah kata sandi" khusus
portal (pelanggan memakai alur "Lupa kata sandi?" di halaman masuk portal);
notifikasi belum punya tombol "tandai satu dibaca" (hanya tandai semua);
object storage dan reverse proxy media untuk produksi belum disiapkan.

Setiap PR: suite hijau (PostgreSQL lokal + PostgreSQL CI), `makemigrations
--check` bersih, drift build CSS bersih, dan `docs/STATUS.md` diperbarui.

## 11. Rencana tes

- **Akun & autentikasi**: pendaftaran membuat akun; akun portal ditolak di login
  staf; akun staf ditolak di login portal; reset kata sandi portal.
- **Persetujuan**: permintaan akses dibuat → tenant menyetujui → tautan
  `TenantCustomer` aktif; pelanggan tenant B tidak melihat data tenant A;
  tenant mencabut akses → portal 403.
- **Notifikasi panen**: panen membuat notifikasi untuk pelanggan yang
  disetujui; pelanggan tanpa akses tidak menerima notifikasi; notifikasi tenant
  lain tidak terlihat.
- **Pembelian (angka hitung tangan)**: panen 50 kg (HPP 700/kg) → pelanggan
  membeli 12 kg → tagihan 300.000 (12 × 25.000), HPP 8.400, stok tersisa 38 kg;
  FIFO: pembelian 20 kg memakai lot terlama lebih dulu; pembelian melebihi stok
  ditolak; harga khusus pelanggan dipakai bila ada.
- **Pembayaran**: unggah bukti hanya untuk pemilik tagihan; verifikasi mencatat
  pembayaran + jurnal kas; bukti yang ditolak tidak mencatat pembayaran; COD
  mencatat pembayaran tanpa berkas.
- **Isolasi dua lapis**: pelanggan A tidak melihat tagihan pelanggan B pada
  tenant yang sama; pelanggan tenant A tidak melihat apa pun dari tenant B.

## 12. Risiko dan gap yang tersisa

| Risiko | Mitigasi |
|---|---|
| Jurnal tagihan portal tertahan sebagai draft | Sudah jadi pola non-owner; owner mem-posting di halaman Keuangan. Pelanggan tidak perlu melakukan apa-apa: tagihan tetap sah dan pembayaran dicatat lewat `MushroomPayment` |
| Pelanggan memesan melebihi stok antar-pengguna | Stok dikunci (`select_for_update`) dan divalidasi ulang saat membuat tagihan |
| Bukti transfer palsu | Verifikasi manual staf tenant; berkas tidak pernah membukukan kas sendiri |
| Penyimpanan berkas lokal | Disediakan hook MEDIA_URL + `static()` khusus DEBUG; pindah ke object storage/reverse proxy saat produksi (Fase 4) |
| Notifikasi hanya di web | Endpoint Android belum ada (Fase 8); model notifikasi sudah tenant+customer scoped |

## 13. Referensi kode

| Area | Lokasi |
|---|---|
| Model customer | `tenancy/models.py` (`Customer`, `TenantCustomer`) |
| Modul Customer (tenant) | `tenancy/view_modules/customers.py`, `tenancy/templates/tenancy/customers/list.html` |
| Domain penjualan jamur | `tenancy/domain/sales/mushroom_sales.py` |
| Domain portal | `tenancy/domain/portal/` (akun, katalog, notifikasi, pembelian, pembayaran) |
| View portal (pelanggan) | `tenancy/view_modules/portal.py` |
| View tenant portal | `tenancy/view_modules/portal_management.py` |
| Jurnal jamur | `finance/mushroom_sales.py` |
| Panen | `tenancy/domain/production/harvest.py`, `tenancy/models.py` (`Harvest`) |
| Fitur & paket | `tenancy/management/commands/seed_catalog.py`, `tenancy/services.py` |
| Menu sidebar | `tenancy/context_processors.py` (`route_map`), `tenancy/templates/tenancy/base.html` |
| Login & throttle | `tenancy/forms/base.py`, `tenancy/security.py`, `config/urls.py` |
| Audit tenant | `tenancy/audit_trail.py`, `tenancy/models.py` (`TenantAuditLog`) |
| Aturan UI | `docs/ATURAN-UI-GLOBAL.md`, `docs/KOMPONEN-UI.md` |
