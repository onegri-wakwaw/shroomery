# Roadmap — Miselium / Shroomery

Diperbarui: 2026-12-01. Urutan langkah dari keadaan sekarang sampai pilot.
Status pengujian ada di [STATUS.md](STATUS.md); aturan dan keputusan di
[CATATAN-INDUK.md](CATATAN-INDUK.md).

Prinsip: satu fase dianggap selesai hanya jika kriteria keluarnya terpenuhi
dan tes hijau. Jangan mulai fitur besar sebelum fondasi dan keamanan beres.

## Fase 0 — Titik pulih dan dokumen (selesai)

- Backup `db.sqlite3`, hapus/rotasi cookie sesi lama, git init + commit baseline.
- Dokumen dirapikan: satu sumber kebenaran, dokumen usang dihapus.
- Suite tes hijau (122 Django + 9 core), `pytest.ini`, hasher cepat untuk tes.

**Kriteria keluar:** suite hijau < 30 detik; dokumen cocok dengan kode;
working tree bersih di cabang.

## Fase 1 — CI dan disiplin rilis (1–2 hari)

- Workflow CI: `pytest` + `manage.py test` dengan `DJANGO_FAST_HASHER=1`.
- Cek migrasi tertinggal (`makemigrations --check`).
- Remote GitHub sudah ada; aktifkan branch protection dan aturan PR.

**Kriteria keluar:** setiap PR menjalankan tes otomatis; merge hanya saat hijau.

## Fase 2 — Keamanan dan isolasi tenant (minggu 1–2)

- Audit isolasi per view: pastikan setiap query menyertakan `tenant`.
- Tambah tes lintas tenant untuk view yang belum punya.
- Throttle percobaan login, siklus/kedaluwarsa token API, cookie aman + HTTPS.
- Audit log untuk aksi admin platform (setujui/tangguh/ubah paket).
- Perbaiki bug langganan, cache menu, dan seed katalog.

**Kriteria keluar:** tidak ada kebocoran lintas tenant yang diketahui; login
dibatasi; perubahan status tenant tercatat.

## Fase 3 — Fitur inti: pembelian dan laporan HPP (minggu 2–3)

- [x] Alur pembelian: faktur → penerimaan → stok → pembayaran utang bahan
  (sebagian/penuh, jurnal 2100/1100).
- [x] Laporan HPP per lot dan per bulan: halaman cetak, PDF server-side
  (WeasyPrint dengan CSS khusus, bukan Tailwind), dan Excel. Cakupan saat ini
  snapshot biaya Inokulasi ditambah porsi overhead produksi final atau
  provisional.
- [x] Input draft overhead produksi bulanan di `/production/overhead/`:
  periode draft, kategori, filter bulan, modal tambah/ubah/hapus; periode
  final sudah mengunci perubahan.
- [x] Tutup bulan overhead: owner, pratinjau alokasi per qty Logging,
  snapshot alokasi, kunci periode/Logging, dan kolom overhead di laporan HPP.
- [x] Tarif provisional dari tarif final terakhir, snapshot true-up saat
  tutup bulan, dan HPP final memakai nominal aktual.
- [x] COGS penjualan baglog: snapshot HPP saat tagihan, late cost bertanda
  saat tutup overhead, metrik margin di halaman penjualan, serta jurnal
  piutang/pendapatan/HPP dan pembayaran.
- [x] Pool overhead fruiting per bulan (tarif per kg panen) dan model `Harvest`
  dengan konversi biaya baglog saat afkir, ledger rak, jurnal kapitalisasi
  1330/1320/1340, serta true-up bertanda saat tutup bulan fruiting.
- [x] Penjualan jamur segar: daftar harga per jenis/pelanggan, tagihan
  langsung tanpa pesanan, pembayaran, write-off busuk/afkir baglog dengan
  jurnal 1330/1320 dan beban 6180, `MushroomLateCost` saat tarif fruiting
  final, serta halaman penjualan `/production/mushroom/sales/`.
- [x] Rekap bulanan Jamur Segar (kg panen, tarif fruiting, HPP/kg rata-rata,
  kg terjual, pendapatan, HPP, margin, write-off) sebagai tab di halaman
  penjualan + filter bulan GET, plus kartu Jamur Segar di dashboard dan
  polish navigasi/katalog fitur (PR-3).
- [ ] Jurnal late cost dan penilaian persediaan/WIP kumbung.

**Kriteria keluar:** pemilik bisa menutup satu bulan dan mencetak HPP tanpa
hitung manual; tes memakai angka hitung tangan.

## Fase 4 — PostgreSQL dan operasi (minggu 3–4, sebelum pilot)

- [x] PostgreSQL sebagai database pengembangan/produksi: `compose.yaml`,
  `psycopg`, dan CI menjalankan suite di PostgreSQL.
- Tes konkurensi dengan row lock nyata.
- Backup harian + uji restore — terblokir keputusan hosting (lihat tabel
  keputusan); wajib sebelum data tenant nyata masuk.
- Monitoring error + logging terpusat — logging dasar sudah ada (konsol +
  `logs/error.log` berotasi); pemilihan penyedia monitoring masih terbuka.
- Penegakan paket di semua rute (feature gating) dan SMTP untuk email.

**Kriteria keluar:** restore teruji; beberapa pengguna bisa menulis bersamaan;
tidak ada rute yang lolos dari gating.

## Fase 5 — Kepegawaian, absensi, dan payroll

- Data pekerja harian/borongan, penempatan, dan status keluar.
- Integrasi mesin absensi BYOD dari daftar model teruji lewat agen lokal.
- Koreksi kehadiran dengan persetujuan; rekap periode terkunci.
- Payroll: upah harian/borongan, kasbon, slip PDF; PPh 21/BPJS dapat
  diaktifkan/dimatikan per tenant.
- Rincian arsitektur dan batas data ada di
  [INTEGRASI-PERANGKAT.md](INTEGRASI-PERANGKAT.md).

**Kriteria keluar:** 50+ pekerja satu tenant tercatat dan digaji dari sistem;
selisih dengan hitungan manual nol; koreksi absen dan kasbon teruji; fitur pajak
dapat dimatikan per tenant.

## Fase 6 — Portal pelanggan dan pesanan (setelah ada permintaan nyata)

- Stok jamur, pesanan, invoice, bukti transfer, harga per pelanggan.
- Isolasi dua lapis (tenant dan pelanggan); tanpa HPP/lot/reject/overhead.

Status 2026-12-17: **draf desain disetujui owner** (`docs/DESAIN-PORTAL-PELANGGAN.md`)
dan implementasi dimulai lewat 3 PR: PR-1 akun portal + persetujuan tenant +
feature `portal-customer` (Premium) — **selesai**: `/portal/register/`,
`/portal/login/`, pemilih tenant, halaman tenant `/portal-pelanggan/` dengan
tab setujui/tolak/cabut/aktifkan; PR-2 notifikasi panen + stok per jenis +
pembelian portal (tagihan langsung, alokasi FIFO) — **selesai**: model
`PortalNotification` (migrasi `tenancy/0061`), notifikasi panen otomatis saat
`create_harvest`, lonceng notifikasi + badge belum dibaca, halaman
`/portal/stok/` dengan form pembelian modal 900 px, snapshot harga + HPP,
tagihan `source=portal`, dan jurnal **draft** sampai owner mem-posting;
PR-3 bukti transfer + COD + histori transaksi — **selesai**: model
`MushroomPaymentProof` (migrasi `tenancy/0062`), unggah bukti transfer
(jpg/jpeg/png/pdf, maks 5 MB) dari halaman tagihan, verifikasi/tolak bukti di
tab **Bukti transfer** (verifikasi mencatat pembayaran + jurnal kas), pencatatan
COD tanpa berkas, halaman `/portal/riwayat/`, dan berkas bukti yang hanya
dibaca lewat view terlindungi (pemilik tagihan atau staf tenant yang sama). Keputusan owner: tidak
ada model pesanan/approval pesanan — panen diposting → notifikasi in-app →
pelanggan membeli langsung di portal; satu akun global per pelanggan, akses
wajib disetujui tenant; transfer + bukti dan COD keduanya didukung; pelanggan
hanya melihat kg tersedia per jenis. Batas: object storage media produksi,
notifikasi email/WhatsApp, dan aplikasi Android belum dikerjakan.

**Kriteria keluar:** pelanggan bisa memesan dan melihat riwayat tanpa data
internal; 3–5 calon pengguna memintanya.

## Fase 7 — Produksi bibit lanjutan

- Alur bibit terpisah (mixing media → sterilisasi → inkubasi → pemeriakan)
  bila keputusan pemilik menghendaki, memakai mesin lot yang sama.

**Kriteria keluar:** keputusan pemilik tertulis; HPP bibit vs beli terbanding.

## Fase 8 — Aplikasi Android native dan QR rak

- Lengkapi REST API untuk kebutuhan aplikasi: auth, tenant, material,
  produksi, penjualan, dan QR rak.
- Aplikasi Android native (Kotlin): login, pilih tenant, alur rak (pindah,
  panen, afkir), dan layar operasional lapangan.
- Scan QR rak dengan kamera; validasi dan aturan tetap di server.

**Kriteria keluar:** staf menyelesaikan alur rak di Android tanpa membuka web;
endpoint yang dipakai punya tes lintas tenant. PWA bukan jalur utama.

## Fase 9 — IoT kumbung

- Sensor suhu/kelembapan + alert real-time; broker MQTT dan layanan ingest
  terpisah dari aplikasi web.
- Jadwal penyiraman berjalan lokal dengan override dari cloud; fail-safe wajib
  (lihat [INTEGRASI-PERANGKAT.md](INTEGRASI-PERANGKAT.md)).

**Kriteria keluar:** satu sampai dua kumbung stabil dua minggu; alert < 1 menit;
jadwal tetap jalan saat internet diputus; tidak ada penyiraman ganda.

## Fase 10 — Peluncuran

- Halaman hukum (Syarat/Privasi), harga dan penagihan, onboarding mandiri.
- Dukungan pengguna dan dokumentasi bantuan.

**Kriteria keluar:** pilot terbatas berjalan tanpa intervensi harian pemilik.

## Keputusan yang dibutuhkan

| Sebelum fase | Keputusan |
|---|---|
| 1 | Remote repo dan alur PR dipakai atau tidak |
| 2 | Verifikasi email wajib atau cukup approval admin |
| 4 | Penyedia hosting dan jadwal pilot |
| 5 | Daftar model mesin absensi; sumber parameter PPh 21/BPJS; satuan borongan |
| 6 | ~~Portal dijual di paket mana~~ → **Premium** (fitur `portal-customer`, keputusan owner 2026-12-16) |
| 7 | Produksi bibit dijadwalkan atau ditunda |
| 8 | Platform iOS menyusul atau Android saja; strategi token native |
| 9 | Anggaran sensor/aktuator, batas penyiraman, dan kanal alert |

## Tidak dikerjakan sekarang

Akuntansi umum, analitik ad-hoc, aplikasi iOS, dan integrasi bank/pajak
otomatis. Absensi/payroll masuk Fase 5, aplikasi Android native Fase 8, dan IoT
Fase 9 — direncanakan, tetapi tidak dikerjakan sekarang.
