# Miselium (shroomery) — manajemen budidaya jamur

Aplikasi multi-tenant dengan Django 6.1: UI web server-rendered, endpoint REST untuk aplikasi Android, TailwindCSS, AlpineJS, HTMX, dan Cleave-Zen untuk pemformatan angka. Badan usaha: Miselia Perkasa Mushroom.

Dokumen proyek ada di [`docs/`](docs/README.md): status di [docs/STATUS.md](docs/STATUS.md), roadmap di [docs/ROADMAP.md](docs/ROADMAP.md), aturan dan keputusan di [docs/CATATAN-INDUK.md](docs/CATATAN-INDUK.md).

## Jalankan lokal (PostgreSQL via Docker)

Prasyarat: Docker dan Docker Compose. Database berjalan di container,
aplikasi Django tetap dijalankan dari host.

```bash
cp .env.example .env
# Ubah DB_PASSWORD dan DJANGO_SECRET_KEY di .env; jangan commit .env.
docker compose up -d db
docker compose ps                 # tunggu status healthy

python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_catalog
python manage.py createsuperuser
python manage.py runserver
```

`.env` dimuat otomatis oleh `config/settings.py`. Data PostgreSQL disimpan di
volume `pgdata`; `docker compose down` tidak menghapus data, sedangkan
`docker compose down -v` menghapusnya.

Pembuatan PDF server-side memakai WeasyPrint dan membutuhkan Pango. Di
Debian/Ubuntu: `sudo apt-get install libpango-1.0-0 libpangoft2-1.0-0
libgdk-pixbuf-2.0-0 fonts-dejavu-core`.

UI tersedia di `http://127.0.0.1:8000/`; registrasi publik di `/register/`, login di `/accounts/login/`, reset kata sandi di `/accounts/password-reset/`, ubah kata sandi di `/accounts/password-change/`, dan tinjauan registrasi oleh Admin Platform di `/platform/tenants/`. Registrant menentukan password sendiri; akun pemilik menjadi anggota tenant berstatus Menunggu dan tidak mendapat akses workspace/API sampai admin menyetujui serta memilih paket. Admin dapat menyetujui, menangguhkan, menolak, atau mengarsipkan tenant. Django Admin untuk konfigurasi katalog dan paket tersedia di `/django-admin/` dan dimatikan secara default saat `DJANGO_DEBUG=0`.

### Verifikasi email registrant

Verifikasi email diwajibkan secara default di produksi (`REGISTRATION_EMAIL_VERIFICATION_REQUIRED=1` ketika `DJANGO_DEBUG=0`). Tautan verifikasi bertanda tangan, kedaluwarsa, dan hanya dapat dipakai satu kali. Penerbitan token API juga menolak pemilik tenant pending yang emailnya belum terverifikasi. Kirim ulang dibatasi 3 permintaan per 15 menit; registrasi dibatasi 10 percobaan per jam per IP. Konfigurasi provider/SMTP melalui `DJANGO_EMAIL_BACKEND`, `DJANGO_EMAIL_HOST`, `DJANGO_EMAIL_PORT`, `DJANGO_EMAIL_USER`, `DJANGO_EMAIL_PASSWORD`, `DJANGO_EMAIL_USE_TLS`, dan `DJANGO_DEFAULT_FROM_EMAIL`. Jangan menyalakan verifikasi di produksi sebelum pengiriman email keluar benar-benar diuji; backend email default produksi adalah SMTP dan approval ditolak sampai email pemilik terverifikasi.

Reset kata sandi memakai tautan email satu kali yang berlaku 1 jam (`PASSWORD_RESET_TIMEOUT`). Perubahan kata sandi, termasuk reset, mencabut seluruh token API pengguna. Token juga dapat dicabut lewat `POST /api/auth/token/revoke/`. Throttle login, token, registrasi, dan reset memakai cache bersama melalui `DJANGO_CACHE_URL` (Redis) di produksi; tanpa URL tersebut aplikasi menolak start saat `DJANGO_DEBUG=0`.

### Kebijakan Django Admin

Django Admin dimatikan default di produksi. Bila benar-benar diperlukan, set `DJANGO_ADMIN_ENABLED=1`. Hanya staf aktif yang lolos; dengan `DJANGO_ADMIN_REQUIRE_SUPERUSER=1` (default), staf non-superuser juga harus terdaftar di `DJANGO_ADMIN_ALLOWED_USERS`. Login Django Admin memakai throttle yang sama dengan login aplikasi. Jika tidak ada kebutuhan operasional, biarkan `DJANGO_ADMIN_ENABLED=0`.

## Produksi PostgreSQL

Instal dependensi yang sama, lalu set environment:

```bash
DB_ENGINE=postgresql
DB_NAME=shroom
DB_USER=shroom
DB_PASSWORD='...'
DB_HOST=127.0.0.1
DB_PORT=5432
DJANGO_SECRET_KEY='...'
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=app.example.com
DJANGO_CACHE_URL=redis://127.0.0.1:6379/1
REGISTRATION_EMAIL_VERIFICATION_REQUIRED=1
DJANGO_ADMIN_ENABLED=0
DJANGO_SECURE_SSL_REDIRECT=1
DJANGO_SECURE_HSTS_SECONDS=31536000
TRUSTED_PROXY_COUNT=1
```

`TRUSTED_PROXY_COUNT` harus sama dengan jumlah reverse proxy tepercaya. Header `X-Forwarded-For` diabaikan bila nilainya 0, sehingga klien tidak dapat memalsukan IP untuk menghindari throttle.

Jika TLS diterminasi di reverse proxy, set `DJANGO_SECURE_PROXY_SSL_HEADER=1` hanya bila proxy tepercaya menghapus nilai `X-Forwarded-Proto` dari request masuk dan menetapkannya sendiri. Jalankan `python manage.py migrate` sebelum start server. Jangan memakai SQLite untuk multi-process produksi. Untuk produksi, gunakan PostgreSQL terkelola atau container dengan backup dan pemantauan tersendiri; `compose.yaml` di repo ini disiapkan untuk pengembangan lokal.

Server WSGI yang dipakai: `gunicorn config.wsgi` (tersedia di `requirements.txt`). Berkas statis disajikan **whitenoise** dari `STATIC_ROOT` setelah `python manage.py collectstatic` — reverse proxy tidak wajib ada untuk serving statis, tetapi tetap direkomendasikan untuk TLS. Pemasangan dependensi produksi sebaiknya memakai `requirements.lock.txt` (hasil `pip-compile`; CI memverifikasi lockfile tetap sinkron dengan `requirements.txt`). Log aplikasi default ke konsol; ERROR/WARNING Django juga ditulis berotasi ke `logs/error.log`.

## API Android

Klien yang dituju adalah aplikasi Android native (Kotlin); cakupan endpoint
masih bertambah mengikuti Fase 8 [ROADMAP](docs/ROADMAP.md).

- `POST /api/auth/token/` — memperoleh DRF token dari kredensial Django; ditolak 403 bila verifikasi email pemilik tenant pending diwajibkan dan belum selesai.
- `POST /api/auth/token/revoke/` — mencabut seluruh token API pengguna; perlu autentikasi.
- `GET /api/tenant/` — tenant dan role aktif.
- `GET/POST /api/materials/` — daftar / tambah material tenant.
- `GET/PUT/PATCH/DELETE /api/materials/{id}/` — pengelolaan material; delete bersifat soft-disable.

Sertakan `Authorization: Token <token>` untuk token auth dan `X-Tenant-ID: <id>` untuk memilih tenant secara eksplisit. Server tetap memeriksa membership; header tenant bukan bukti akses.

Dependensi untuk tahap API mobile sudah tersedia di `requirements.txt`: `djangorestframework-simplejwt`, `django-filter`, `django-cors-headers`, `drf-spectacular`, `firebase-admin`, `celery`, dan `redis`. Paket-paket ini belum diaktifkan di `settings.py`/URL; penambahannya memastikan resolusi versi dan pemasangan sudah teruji sebelum endpoint native berikutnya dibuat.

## Batas skema saat ini

Berkas `db/` adalah SQL kanonik PostgreSQL 16+, memuat RLS dan fitur PostgreSQL lain. Implementasi Django ini memakai PostgreSQL, tetapi skema kanonik tersebut tidak dieksekusi oleh migrasi Django; domain yang belum dipindahkan harus diport bertahap. SQLite hanya jalur cadangan eksplisit (`DB_ENGINE=sqlite`) dan tidak dipakai di CI maupun produksi.

CSS dimuat dari hasil build Tailwind di `tenancy/static/tenancy/app.css` (jangan disunting tangan; `npm run build:css`, dan CI menolak perubahan template yang tidak rebuild). HTMX 2.0.11, AlpineJS 3.17.6, dan Cleave-Zen 0.0.17 di-*vendor* dengan versi tersemat di `tenancy/static/tenancy/vendor/` (atribusi lisensi di `vendor/LICENSES.md`); tidak ada dependensi runtime dari CDN.
