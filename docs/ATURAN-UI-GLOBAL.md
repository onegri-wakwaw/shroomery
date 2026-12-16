# Aturan Global UI/UX — Miselium

Status: **[KEPUTUSAN PEMILIK — 2026-11-03]**
Berlaku untuk seluruh modul, halaman, dan fitur baru maupun refactor yang sudah ada.

Dokumen ini adalah standar global. Implementasi boleh berkembang, tetapi pola
antarhalaman tidak boleh menyimpang tanpa persetujuan pemilik.

Berlaku untuk UI web. Aplikasi Android native (Fase 8 ROADMAP) akan punya
pedoman sendiri, tetapi wajib memakai format angka, istilah, dan merek yang
sama.

## 1. Form menggunakan modal (khusus area setelah login)

1. Aturan modal berlaku untuk **semua form POST pada area aplikasi setelah
   pengguna login**: form operasional dan pengelolaan data—tambah, ubah, input
   proses, penyesuaian, dan tindakan yang membutuhkan data dari pengguna—
   ditampilkan di dalam **modal**. Satu-satunya pengecualian adalah kontrol
   navigasi yang tidak mengubah data seperti pencarian/filter GET, logout, dan
   pergantian tenant. Form konfigurasi yang menyimpan perubahan juga memakai
   modal.
2. **Halaman publik sebelum login dikecualikan** dari kewajiban modal. Ini
   mencakup landing page, halaman informasi/marketing, login, dan pendaftaran.
   Form publik boleh ditampilkan langsung di halaman sesuai kebutuhan UX.
   CTA pada landing page tetap berupa tautan/tombol menuju halaman pendaftaran,
   bukan form modal.
3. Fokus implementasi dan audit aturan modal saat ini adalah halaman setelah
   login. Jangan mengubah pola form halaman publik ketika mengerjakan UI
   operasional.
4. Pada area setelah login, jangan membuat halaman form terpisah atau form
   panjang yang ditanam langsung di halaman daftar/detail. Halaman daftar dan
   detail tetap menjadi konteks; form dibuka sebagai modal.
5. Modal yang sama dapat dipakai untuk mode tambah dan ubah bila struktur
   datanya sama. Judul, tombol aksi, dan nilai awal harus jelas sesuai mode.
6. Modal wajib mendukung aksesibilitas: fokus masuk ke modal saat dibuka,
   fokus tidak berpindah ke belakang modal, tombol tutup yang jelas, dukungan
   Escape bila aman, serta label yang terhubung ke setiap input.
7. **Lebar modal form pada viewport desktop (mulai 1024 px) seragam 900 px**,
   dengan batas maksimum agar tetap muat pada viewport. Ini berlaku untuk
   seluruh form tambah/edit/pengaturan, termasuk modal yang dibuat sebelum
   standar ini. Modal konfirmasi tanpa field input dikecualikan dan boleh lebih
   kecil sesuai panjang kontennya.
8. Setelah validasi server gagal, modal tetap terbuka dan nilai input
   dipertahankan. Error field ditampilkan sebagai **tooltip validasi persisten**
   yang menempel dekat field terkait; tooltip tidak menghilang berdasarkan waktu
   atau hover. Hubungkan field dan pesan dengan `aria-invalid="true"` serta
   `aria-describedby`; untuk error non-field gunakan ringkasan error di bagian
   atas modal. Jangan mengganti detail validasi dengan toast generik.
9. Pada layar kecil, modal boleh menjadi hampir layar penuh atau full-screen
   agar nyaman dipakai, tetapi pola interaksinya tetap modal.
10. Modal form yang isinya lebih tinggi dari ruang tersedia hanya memiliki
    **satu area scroll**, yaitu isi form. Header (judul dan tombol tutup) serta
    footer (aksi batal/simpan) harus tetap terlihat dan tidak ikut bergulir.
    Jangan membuat scrollbar pada dialog, form, dan isi sekaligus; tinggi
    kontainer mengikuti viewport dan `overflow` diatur pada satu body scroll.
    Modal konfirmasi yang pendek tidak perlu area scroll khusus.
11. Form pencarian/filter sederhana yang merupakan kontrol navigasi daftar
   bukan form transaksi dan boleh tetap berada di halaman.
12. Login, pendaftaran, dan seluruh halaman publik sebelum login bukan
   pengecualian kasus per kasus; semuanya memang berada di luar cakupan aturan
   modal. Pengecualian tambahan di area setelah login harus diajukan dan
   disepakati terlebih dahulu.

## 2. Semua notifikasi menggunakan toast

1. Pesan hasil tindakan ditampilkan melalui **satu sistem toast global**:
   sukses, gagal, peringatan, dan informasi.
2. Jangan memakai `alert()`, `confirm()`, `prompt()`, pesan flash inline
   sebagai notifikasi, atau implementasi toast berbeda-beda per halaman.
3. Toast harus memakai komponen/helper bersama, konsisten dalam posisi,
   tampilan, ikon/warna, durasi, dan perilaku penutupan.
4. Toast harus dapat ditutup manual, tidak menutupi kontrol penting, dan
   menggunakan atribut/semantik aksesibilitas yang sesuai
   (`role="status"` untuk informasi biasa dan `role="alert"` untuk error
   mendesak).
5. Host toast global berada di lapisan paling atas UI, termasuk di atas dialog
   modal native yang sedang terbuka. Gunakan satu host global berbasis top layer
   (Popover API `popover="manual"` bila tersedia) beserta `z-index` tertinggi
   sebagai fallback; jangan membuat stacking context atau toast lokal per modal.
   Saat modal dibuka, host toast dipastikan tetap di depan.
6. Pesan error validasi ditampilkan sebagai tooltip persisten dekat field di
   dalam modal/form, dengan aksesibilitas keyboard dan pembaca layar. Toast boleh
   memberi ringkasan bahwa penyimpanan gagal, tetapi bukan pengganti detail
   validasi.
7. Konfirmasi tindakan destruktif atau tindakan yang tidak mudah dibatalkan
   menggunakan confirmation modal yang konsisten, bukan `confirm()`.

## 3. Semua format angka memakai mekanisme global

1. Semua input angka—uang, kuantitas, bilangan bulat, selisih, persentase,
   tarif, dan angka dinamis—wajib mengikuti kontrak angka di
   [CATATAN-INDUK.md bagian 6](CATATAN-INDUK.md).
2. Formatter di browser hanya diintegrasikan melalui
   `tenancy/static/tenancy/app.js` dengan pustaka **cleave-zen**. Jangan menggunakan
   instance Cleave/Cleave.js langsung dari halaman atau membuat formatter
   lokal.
3. Parser server tunggal adalah `core/angka.py`, menggunakan `Decimal`.
   Nilai yang disimpan dan dikirim sebagai data kanonik menggunakan titik
   desimal (contoh `1234567.89`). Input pengguna menerima koma atau titik
   sebagai desimal (`0,5` dan `0.5` setara); format Indonesia bertitik ribuan
   dan berkoma desimal tetap didukung (`1.234.567,89`). Titik tunggal dengan
   kelompok tiga digit seperti `1.234` tetap ditafsir sebagai ribuan.
4. Gunakan field/widget reusable `AngkaInput` dan atribut/preset
   `data-angka` yang disediakan proyek. Jangan membuat input angka manual
   yang melewati mekanisme tersebut.
5. Jangan memakai `parseFloat()`, `parseInt()`, `Number()` atau operasi
   string lokal untuk membaca nilai tampilan angka pengguna. Gunakan API
   `Angka` dari wrapper global. Jangan menganggap string tampilan sebagai
   angka kanonik.
6. Semua elemen angka yang dibuat dinamis (Alpine, HTMX, baris tabel, modal)
   harus diinisialisasi dan dibersihkan melalui lifecycle wrapper global yang
   sama; tidak boleh membuat instance ganda atau meninggalkan listener.
7. JavaScript hanya untuk pratinjau/interaksi. Server memvalidasi dan
   menghitung ulang nilai resmi sebelum menyimpan.
8. Tambahkan tes parser dan wrapper berdasarkan tabel kasus emas yang sama,
   serta tes browser untuk keyboard titik/koma, elemen dinamis, modal, dan
   submit form.

## 4. Standar implementasi reusable

- Sediakan satu komponen/template modal dan satu mekanisme pemanggilan modal.
- Sediakan satu komponen/layanan toast dan satu API pemanggilan notifikasi.
- Sediakan satu wrapper angka global dan preset angka yang terdokumentasi.
- Halaman hanya mengatur data dan aksi domain; jangan menggandakan markup,
  lifecycle, atau logika global tersebut.
- Komponen global harus konsisten pada desktop, tablet, dan ponsel.
- Perubahan pada komponen global wajib memeriksa seluruh pemakai yang sudah ada.
- Kumpulan tabel/data yang saling terkait dalam satu halaman dikelompokkan ke
  dalam tab, bukan ditumpuk sebagai beberapa tabel terpisah. Tab memakai pola
  aksesibel (`tablist`, `tab`, `tabpanel`, `aria-selected`, `aria-controls`, dan
  `aria-labelledby`) serta indikator aktif yang mengikuti tema.
- Scrollbar dokumen dan area gulir mengikuti tema terang/gelap. Gunakan
  `scrollbar-width`/`scrollbar-color` untuk browser standar dan
  `::-webkit-scrollbar` untuk WebKit; track transparan dan thumb cukup kontras.
  Selector mencakup elemen halaman dan turunan di dalam shell.

## 5. Checklist penerimaan setiap fitur

- [ ] Semua form POST setelah login (termasuk konfigurasi) muncul di modal; pencarian/filter GET, logout, dan pergantian tenant dikecualikan.
- [ ] Halaman publik sebelum login mempertahankan pola form/CTA non-modal.
- [ ] Pada viewport desktop (≥1024 px), semua modal form lebarnya 900 px; modal konfirmasi tanpa field boleh lebih kecil.
- [ ] Modal bisa dipakai dengan keyboard dan nyaman di layar kecil pada area setelah login.
- [ ] Modal panjang hanya menggulir area isi; header dan footer tetap terlihat, tanpa scrollbar bertumpuk.
- [ ] Sukses/gagal/peringatan/informasi memakai toast global yang berada di atas modal melalui host global/top layer.
- [ ] Kesalahan validasi tampil sebagai tooltip persisten pada field yang benar, terhubung via `aria-describedby`/`aria-invalid`, dan modal tetap terbuka.
- [ ] Tidak ada `alert()`, `confirm()`, atau `prompt()`.
- [ ] Semua input angka memakai `AngkaInput`/`data-angka` dan wrapper
      `tenancy/static/tenancy/app.js`.
- [ ] Tidak ada parser/formatter angka lokal atau `parseFloat`/`parseInt`
      pada nilai tampilan.
- [ ] Server memvalidasi dan menghitung ulang nilai yang disimpan.
- [ ] Tes yang relevan ditambahkan dan benar-benar dijalankan; status tes yang
      belum dijalankan dinyatakan secara jujur.


## 6. Status verifikasi (2026-12-01)

- Host modal global ada di `tenancy/templates/tenancy/base.html` dengan API
  `window.MPModal`; host toast `window.MPToast`.
- Formatter angka `window.Angka` ada di `tenancy/static/tenancy/app.js`;
  cleave-zen dan Alpine.js di-self-host dari `tenancy/static/tenancy/vendor/`
  dengan versi tersemat (lihat `vendor/LICENSES.md`), bukan dari CDN.
- Perilaku modal, toast, dan format angka dicakup tes Django. Uji browser
  nyata dan perangkat fisik belum otomatis.
- Status tes terakhir ada di STATUS.md; jangan mengklaim lulus tanpa eksekusi.

## 7. Pengujian manual yang belum otomatis

- Modal panjang di ponsel: header/footer tetap, hanya isi menggulir.
- Keyboard: fokus masuk modal, Esc menutup, fokus kembali ke pemicu.
- Toast tampil di atas modal dan terbaca screen reader.
- Input angka di Android/iOS: koma desimal, titik ribuan, dan backspace.

## 8. Palet warna UI [KEPUTUSAN — 2026-11-30; tema gelap diperbarui 2026-12-05]

Palet terang krem–hijau hutan dan palet gelap biru-hitam–ungu dipakai konsisten
pada landing, halaman publik, autentikasi, dan workspace. Tema gelap menjadi
pilihan awal; bila pengguna sudah menyimpan pilihan, pilihan tersebut dihormati.
Aksen hijau jamur tetap menjadi identitas pendamping, sedangkan tema gelap
memakai lavender/ungu untuk aksen antarmuka. Satu sumber nilai:

- Token CSS: `tenancy/static/tenancy/input.css`, blok `@layer base :root`
  (kanal RGB terpisah).
- Pemetaan Tailwind (v4, CSS-first): `tenancy/static/tenancy/input.css`,
  blok `@theme` (`--color-*`). `tailwind.config.js` tidak lagi dipakai;
  mode gelap berbasis kelas diatur `@custom-variant dark`, pemindaian
  sumber lewat `@source`.
- Nilai lampau yang sempat ditulis langsung sebagai `[#hex]` di
  `tenancy/templates/tenancy/public/landing.html` sudah dimigrasikan ke token ini.

Jangan menulis hex langsung di template atau CSS landing baru. Gunakan kelas
(`bg-cream`, `text-ink-muted`, `border-fern/20`, `shadow-forest/25`) atau, di
dalam CSS, `rgb(var(--fern) / .2)`.

### 8.1 Daftar token

| Token | Hex | Kegunaan |
| --- | --- | --- |
| `cream` | `#F6F8F4` | latar halaman terang |
| `linen` | `#FFFFFF` | panel dan nav terang |
| `shell` | `#F3F6EE` | krem-hijau untuk ilustrasi |
| `sand` | `#EDF3ED` | seksi bernuansa lembut |
| `haze` | `#DBE5DD` | garis dan pemisah |
| `mist` | `#D2E1CD` | wash aksen |
| `ink` | `#17261D` | teks utama terang |
| `ink-soft` | `#304437` | teks sekunder |
| `ink-muted` | `#405145` | label dan teks kecil |
| `ink-faint` | `#506255` | keterangan |
| `ink-ghost` | `#65766A` | petunjuk paling samar |
| `night` | `#0D1511` terang / `#080914` gelap | latar mode gelap |
| `night-soft` | `#101B15` terang / `#0C0D1B` gelap | gradien gelap |
| `shade` | `#19261E` terang / `#141527` gelap | kartu/panel gelap |
| `violet` | `#7B68FF` | aksen utama UI tema gelap |
| `violet-bright` | `#9789FF` | tombol dan teks aksen tema gelap |
| `violet-soft` | `#282244` | permukaan aksen tema gelap |
| `violet-line` | `#564C91` | garis aksen tema gelap |
| `forest-ink` | `#133422` | bayangan hijau tua |
| `forest-deep` | `#233429` | permukaan gelap sekunder |
| `forest` | `#1D5034` | tombol utama terang |
| `pine` | `#28633E` | hijau tua sekunder |
| `moss` | `#357549` | hijau sedang |
| `fern` | `#3A7B4C` | hijau utama terang |
| `leaf` | `#97CEA4` | hijau terang tema gelap |
| `sage` | `#B8D7BE` | hijau pucat |
| `pale` | `#D2E5D7` | hijau paling pucat |
| `lime-soft` | `#C8DD9E` | aksen limau |
| `straw` | `#E4DCBA` | netral hangat |
| `glow` | `#CEEB98` | cahaya limau |
| `porcelain` | `#F4F8F4` | teks terang di atas latar gelap |

### 8.2 Aturan pemakaian

1. `fern` sengaja disamakan dengan `brand-600` agar landing dan aplikasi tidak
   memakai dua hijau utama yang berbeda.
2. Modifier opasitas mengikuti skala Tailwind (5, 10, 15, 20, 25, 30, ...).
   Nilai di luar skala, mis. `/12`, tidak menghasilkan CSS; tulis `/[0.12]`
   bila nada 12% benar-benar diperlukan.
3. Token semantik `surface`, `surface-raised`, `surface-muted`, `surface-input`,
   `line`, `line-strong`, `fg`, `fg-muted`, `fg-subtle`, dan `primary` dipakai
   konsisten di halaman publik maupun workspace. `html.dark` mengubah token ini
   untuk membedakan tema; jangan menambahkan warna permukaan khusus per halaman.
4. Halaman publik/auth memakai token yang sama dengan aplikasi. Gunakan kelas
   `.guest-auth-page` dan `.guest-auth-card` untuk kerangka autentikasi; hindari
   palet dark utility yang terpisah dari tema global.
5. Tema gelap meniru nuansa biru-hitam, pola titik, dan aksen lavender dari
   TWColors, tanpa menghilangkan aksen hijau Miselium. Landing mempertahankan
   ilustrasi dan copy produk; login/registrasi/reset memakai navigasi merek
   yang sama agar perpindahan antarlayar terasa satu pengalaman.
4. Input memakai `surface-input` dan `line-strong`, berbeda dari panel di kedua
   tema. Placeholder dan teks sekunder harus tetap terbaca; hindari opasitas
   rendah untuk informasi penting.
5. Modifier opasitas mengikuti skala Tailwind (5, 10, 15, 20, 25, 30, ...).
   Nilai di luar skala, mis. `/12`, tidak menghasilkan CSS; tulis `/[0.12]`
   bila nada 12% benar-benar diperlukan.

