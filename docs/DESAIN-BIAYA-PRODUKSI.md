# Desain Biaya Produksi dan Overhead — Miselium / Shroomery

Dibuat: **2026-11-13**

Diperbarui: **2026-12-04**

Status: **spesifikasi Mesin/Sterilisasi disepakati; skema aditif tersedia di migrasi `0056`; master tenant dan pemetaan mesin tersedia; layanan transaksi Sterilisasi, Mixing, Logging, dan Inokulasi memakai snapshot baru untuk mesin `READY`; migrasi belum diterapkan ke produksi**

Dokumen acuan: `docs/CATATAN-INDUK.md`. Rincian implementasi aktif dan
status verifikasi tetap dicatat di §21 dan `docs/STATUS.md`.

Dokumen ini merinci aturan biaya produksi, overhead bahan, overhead mesin,
overhead produksi, overhead fruiting, dan alur HPP dari Mixing sampai Panen.
Dokumen ini adalah hasil diskusi dengan pemilik proyek. Status implementasi
kode dirangkum di §21; bagian desain tetap menjadi acuan aturan bisnis.

Label yang dipakai mengikuti `CATATAN-INDUK.md`:

- **[KEPUTUSAN]** — sudah diputuskan pemilik.
- **[SARAN]** — usulan teknis, perlu konfirmasi sebelum dijadikan dasar kode.
- **[TERBUKA]** — masih menunggu keputusan atau perlu diputuskan saat implementasi.
- **[ILUSTRASI]** — angka contoh, bukan data kebun nyata.

---

## 0. Ringkasan keputusan

| No | Area | Keputusan |
|---|---|---|
| 1 | Overhead bahan | Bahan penunjang/pendukung habis pakai dari master Material, dicatat sebagai pemakaian dan **mengurangi stok** |
| 2 | Mixing | Batch biaya; qty baglog hanya **estimasi dari resep**, belum final |
| 3 | Logging | Qty baglog aktual dicatat di sini; lot yang sama berubah fase menjadi `LOGGED` |
| 4 | Hubungan Mixing–Logging | Satu lot mixing menghasilkan satu batch logging |
| 5 | Sterilisasi | Mesin wajib dipilih untuk kapasitas run; operator memilih lot; sisa baglog tetap di lot yang sama; kapasitas run dapat diturunkan dari maksimum mesin |
| 6 | Durasi Sterilisasi | Default 8 jam, dapat diedit; konsumsi energi per jam × durasi |
| 7 | SterilizationInput | Menyimpan kuantitas, biaya unit, dan biaya total sebagai snapshot |
| 8 | Satu run sterilisasi | Boleh mencampur beberapa lot; saran FIFO; biaya input dirata-ratakan tertimbang |
| 9 | Overhead produksi | Dialokasikan **per baglog** |
| 10 | Overhead fruiting | Dialokasikan **per kg panen per bulan** |
| 11 | Bahan fruiting | Pembelian bulan itu langsung menjadi beban fruiting; **tidak masuk stok** |
| 12 | Pembelian bahan produksi | Tetap menambah stok seperti sekarang |
| 13 | Jenis energi dan tarif | Konfigurasi per tenant; satu jenis energi memakai satu metode biaya: tarif atau stok material |
| 14 | Jenis energi | Tenant dapat membuat nama, satuan, dan label harga; Listrik, Solar, Bensin, BBG, Kayu Bakar adalah contoh, bukan pilihan tertutup |
| 15 | Penyusutan mesin | Tetap masuk overhead produksi bulanan, bukan overhead mesin per fase; umur ekonomis baru dalam bulan |
| 16 | Tenaga kerja | Level A: biaya bulanan per kategori, belum modul HR penuh |
| 17 | Harvest | Memakai biaya penuh dari Mixing sampai Inokulasi |
| 18 | Late cost | Provisional → final; sesuaikan stok bila masih ada, bebankan ke periode ditemukan bila sudah terjual |
| 19 | Menu Pembelian | Dihapus dari sidebar; menjadi tab di halaman Bahan Baku |
| 20 | Form pembelian | Tidak dibuat sekarang; desain ulang menyusul |
| 21 | Mesin Pompa/Sprayer | Non-produksi; energi dicatat pada pool fruiting, bukan HPP baglog |

---

## 1. Tujuan dan ruang lingkup

### 1.1 Tujuan

1. Menyatukan aturan biaya untuk semua fase produksi.
2. Memisahkan dengan jelas:
   - bahan langsung,
   - overhead bahan,
   - overhead mesin,
   - overhead produksi,
   - overhead fruiting.
3. Membuat HPP per baglog dapat dihitung dari Mixing sampai Inokulasi, lalu
   dibawa ke Panen.
4. Menjaga jejak audit: snapshot biaya tidak ditimpa; koreksi memakai
   penyesuaian tercatat.
5. Menghindari double counting antara biaya mesin, overhead produksi, dan
   overhead fruiting.

### 1.2 Di luar ruang lingkup dokumen ini

- Integrasi payroll/absensi ke HPP dan perluasan modul HR. Modul HR dasar sudah
  ada (`Employee`, `Attendance`, `Payroll`, `Leave`), tetapi belum dipakai
  sebagai sumber biaya produksi.
- Akuntansi umum dan laporan keuangan formal.
- Redesign form pembelian. Form pembelian akan didesain ulang pada pekerjaan
  terpisah.

### 1.3 Kondisi saat ini dan gap

Status implementasi pada tabel ini membedakan transaksi legacy dan jalur target
aktif. Migrasi `0056` menambahkan skema dasar; halaman Mesin menyediakan master
tenant dan pemetaan, sedangkan layanan transaksi Sterilisasi, Mixing, Logging,
dan Inokulasi memakai skema tersebut untuk mesin `READY`. Mesin legacy yang
belum mulai dikonfigurasi tetap melalui jalur kompatibilitas. Rincian ada di §10
dan §21.

| Area | Kondisi saat ini | Gap terhadap desain |
|---|---|---|
| Mixing | Bahan langsung; mesin `READY` memakai konfigurasi energi tenant dan membuat `MachineUsage`; biayanya diagregasi sekali di `MixingBatch.machine_overhead`; mesin legacy tetap kompatibel | Jumlah baglog masih estimasi sampai Logging; migrasi belum diterapkan ke produksi |
| Logging | Bahan Logging; mesin `READY` memakai konfigurasi energi tenant dan membuat `MachineUsage`; biayanya diagregasi sekali di `BaglogLogging.machine_overhead`; mesin legacy tetap kompatibel | Migrasi belum diterapkan ke produksi |
| Sterilisasi | Mesin Steamer wajib untuk kapasitas; form memberi pilihan lot dengan saran kuantitas FIFO yang dapat diubah operator; mesin `READY` memakai durasi eksplisit, snapshot `MachineUsage`, tarif atau mutasi stok energi, dan biaya agregat satu kali; jalur mesin legacy tetap kompatibel | Migrasi mesin belum diterapkan ke produksi |
| Inokulasi | Bahan pendukung dan mesin opsional; mesin `READY` membuat `MachineUsage` dan biayanya diagregasi sekali di `InoculationRun.machine_overhead`; mesin legacy tetap kompatibel | Migrasi belum diterapkan ke produksi |
| Overhead produksi | Pool final bulanan dialokasikan ke Logging berdasarkan qty aktual; HPP memakai tarif provisional sebelum tutup dan nominal final setelah tutup | Penilaian persediaan/WIP kumbung belum ada |
| Harvest | Belum ada model panen; produksi berhenti di stok baglog/Kumbung | Model panen, yield, dan HPP jamur segar per kg belum ada |
| Late cost | `BaglogLateCost` mencatat selisih HPP tagihan saat tutup overhead; snapshot awal tidak ditimpa | Penyesuaian terpadu untuk lot/stok, panen, dan nilai persediaan belum ada |
| Format Rupiah | Preset `rupiah` 0 desimal; `rp` satu-satunya formatter uang | Tampilan lama 2 desimal sudah dibersihkan pada Fase 8 |

---

## 2. Definisi biaya

| Istilah | Definisi |
|---|---|
| **Bahan langsung** | Bahan yang menjadi bagian produk dan dapat dilacak ke batch/fase, mis. serbuk, bekatul, plastik baglog, bibit F2. |
| **Overhead bahan** | Bahan penunjang habis pakai yang tidak menjadi bagian utama produk, mis. alkohol, sarung tangan, masker, lakban, desinfektan. |
| **Overhead mesin** | Biaya energi mesin dan biaya mesin lain yang dapat dilacak ke fase, mis. listrik mixer, solar steamer. |
| **HPP Produksi** | Akumulasi bahan langsung + overhead bahan + overhead mesin sampai Inokulasi, dibagi baglog selamat. |
| **Overhead Produksi** | Biaya periode yang mendukung produksi baglog: sewa lahan, internet, listrik non-mesin, penyusutan mesin, tenaga kerja produksi. Dialokasikan per baglog. |
| **Overhead Fruiting** | Biaya periode kumbung: insektisida, pestisida, pupuk, energi pompa/sprayer, sewa kumbung, tenaga kerja fruiting. Dialokasikan per kg panen. |
| **HPP Penuh per baglog** | HPP Produksi per baglog + Overhead Produksi per baglog. |
| **HPP Panen per kg** | (baglog dipanen × HPP Penuh per baglog) / kg panen, ditambah Overhead Fruiting per kg. |
| **Late cost** | Biaya yang baru diketahui setelah transaksi produksi selesai, mis. tagihan listrik bulan lalu yang baru datang. |

### 2.1 Rumus pokok

```text
HPP Produksi per baglog
  = total biaya sampai Inokulasi / qty_out Inokulasi

Overhead Produksi per baglog
  = pool overhead produksi bulan itu / qty baglog logging bulan itu

HPP Penuh per baglog
  = HPP Produksi per baglog + Overhead Produksi per baglog

Overhead Fruiting per kg
  = pool overhead fruiting bulan itu / total kg panen bulan itu

HPP Panen per kg
  = (baglog dipanen × HPP Penuh per baglog) / kg panen
    + Overhead Fruiting per kg

Profit per kg
  = harga jual per kg - HPP Panen per kg

Profit per baglog
  = yield (kg/baglog) × profit per kg
```

Contoh pemilik:

```text
Yield = 45.000 kg / 150.000 baglog = 0,3 kg/baglog
Harga jual = Rp20.000/kg
Revenue per baglog = 0,3 × 20.000 = Rp6.000

HPP Produksi per baglog = Rp1.500
Overhead Produksi per baglog = Rp1.000
HPP Penuh per baglog = Rp2.500

Profit per baglog = 6.000 - 2.500 = Rp3.500
```

Catatan: jika `HPP Penuh per baglog` sudah Rp2.500, jangan mengurangi overhead
Rp1.000 lagi. Overhead fruiting dihitung terpisah per kg panen. Contoh di atas
belum memasukkan overhead fruiting; jika ada, profit per baglog dikurangi lagi
sebesar `yield × overhead fruiting per kg`.

Jika angka Rp1.000 pada contoh pemilik sebenarnya sudah mencakup overhead
produksi dan overhead fruiting, maka angka itu adalah total overhead. Dalam
desain ini komponennya tetap dipisah agar bisa dilacak dan dialokasikan ke
dasar yang berbeda (baglog vs kg panen).

---

## 3. Alur produksi target

```text
Mixing (batch biaya, qty estimasi)
   ↓
Logging (qty aktual, lot menjadi LOGGED)
   ↓
Sterilisasi (boleh sebagian, satu run boleh beberapa lot)
   ↓
Inokulasi (dibagi per jenis jamur)
   ↓
Inkubasi
   ↓
Fruiting (non-produksi, pool overhead fruiting)
   ↓
Panen (kg)
```

Status implementasi legacy pada tabel ini adalah deskripsi kondisi historis.
Target perubahan Mesin/Sterilisasi dijelaskan di §10.

| Tahap | Objek biaya | Qty | Komponen biaya | Output |
|---|---|---|---|---|
| **Mixing** | Lot `MIXED` / batch mixing | Estimasi resep, belum final | Bahan langsung + biaya mesin terpilih | Lot `MIXED` |
| **Logging** | `BaglogLogging` + lot yang sama | Qty aktual + reject | Biaya mixing dibawa + bahan logging + biaya mesin terpilih | Lot `LOGGED` |
| **Sterilisasi** | `SterilizationRun` | Porsi qty per lot | Porsi biaya logging + material Sterilisasi + biaya mesin/energi tersnapshot | Lot `STERILIZED` |
| **Inokulasi** | `InoculationRun` / `InoculationBatch` | Porsi qty per lot | Porsi biaya steril + bibit + bahan penunjang + biaya mesin terpilih | Lot `INOCULATED` |
| **Fruiting** | Pool overhead fruiting | — | Bahan fruiting + mesin non-produksi + sewa + tenaga kerja | Overhead per kg |
| **Panen** | `Harvest` | Kg | HPP Penuh + overhead fruiting | HPP per kg, profit |

---

## 4. Fase Mixing

### 4.1 Prinsip [KEPUTUSAN]

Mixing adalah **batch biaya**, bukan batch baglog final.

- Yang dicatat: pemakaian bahan langsung dan overhead mesin.
- Qty baglog hanya estimasi dari resep. Angka ini dipakai untuk perencanaan,
  bukan untuk HPP final.
- Belum ada reject baglog di Mixing. Reject baglog baru ada saat Logging
  sampai transfer baglog.
- HPP per baglog belum final. `unit_cost` lot boleh bersifat sementara atau 0
  sampai Logging.

### 4.2 Komponen biaya

```text
Mixing total
  = bahan langsung
  + biaya energi mesin terpilih (jika ada)
```

Untuk transaksi baru, energi tarif atau biaya rata-rata energi stok masuk
agregat `machine_overhead` satu kali. Pemakaian stok juga membuat mutasi
persediaan yang tertaut, tetapi tidak menambah biaya kedua kali.

### 4.3 Data yang dicatat

- `Lot` fase `MIXED`.
- `LotMaterial` untuk bahan langsung, baik dari resep maupun pilihan manual.
- `MixingBatch.machine_overhead` untuk snapshot overhead mixer terpilih.
- `MaterialMovement` untuk setiap pemakaian bahan (stok keluar).
- Qty estimasi disimpan terpisah dari qty aktual, yaitu
  `estimated_baglog_count` pada batch.

Dua mode pencatatan batch:

- **Mode resep** — resep dipilih. Estimasi jumlah baglog dihitung server dari
  takaran bahan acuan. Di UI, jumlah bahan non-acuan dikunci dan hanya bahan
  acuan yang dapat diubah untuk menskalakan seluruh takaran.
- **Mode manual** — resep dikosongkan. Operator wajib mengisi **Estimasi Jumlah
  Baglog** dan bebas memilih bahan mixing. Batch manual disimpan tanpa
  `MixingRecipeVersion`; angka estimasi menjadi pembagi HPP per baglog.

### 4.4 Yang tidak dilakukan di Mixing

- Tidak mengalokasikan overhead produksi.
- Tidak mencatat bahan penunjang; bahan penunjang dicatat pada fase Inokulasi.
- Tidak menghitung HPP final per baglog.
- Tidak mencatat reject baglog.
- Tidak mengizinkan sterilisasi sebelum Logging.

---

## 5. Fase Logging

### 5.1 Prinsip [KEPUTUSAN]

Logging adalah titik pertama qty baglog aktual diketahui.

- Satu lot mixing menghasilkan **satu** batch logging.
- Qty aktual baglog dicatat di sini, bersama reject.
- Lot yang sama berubah fase dari `MIXED` menjadi `LOGGED`.
- `BaglogLogging` menjadi dokumen yang memfinalkan biaya lot.
- Setelah `LOGGED`, lot tersedia untuk sterilisasi.

### 5.2 Komponen biaya

```text
Logging total
  = Mixing total
  + bahan langsung logging (plastik/preset, bahan tambahan)
  + overhead bahan logging
  + biaya energi mesin logging terpilih (jika ada)
```

### 5.3 Perhitungan

```text
qty_out logging = qty_aktual - reject_logging

HPP per baglog
  = Logging total / qty_out logging
```

### 5.4 Data yang dicatat

- `BaglogLogging`:
  - qty baglog aktual,
  - reject,
  - qty_out,
  - biaya mixing yang dibawa,
  - bahan langsung logging,
  - overhead bahan logging,
  - overhead mesin logging,
  - total biaya,
  - unit cost.
- Update `Lot`:
  - qty aktual,
  - reject,
  - qty_out,
  - fase `LOGGED`,
  - total cost,
  - unit cost,
  - komponen biaya (bila disimpan).
- `MaterialMovement` untuk pemakaian bahan logging.
- `MachineUsage` fase logging.

### 5.5 Reject

- Reject baglog dicatat di Logging sampai transfer baglog.
- Reject harus difinalkan sebelum lot masuk sterilisasi.
- Jika reject ditemukan setelah sebagian lot disterilkan, gunakan penyesuaian
  tercatat, bukan menimpa snapshot lama.

### 5.6 Overhead produksi

Overhead produksi dialokasikan di Logging, karena qty baglog aktual baru ada di
sini. Setelah dialokasikan, biaya dibawa maju lewat `unit_cost`.

---

## 6. Fase Sterilisasi

### 6.1 Prinsip [KEPUTUSAN]

- Sumber sterilisasi adalah satu atau beberapa lot `LOGGED` yang masih punya saldo.
- Lot boleh diproses sebagian; sisa lot tetap di lot asal, tidak dipecah menjadi lot anak.
- Sistem menyarankan kuantitas FIFO, tetapi operator dapat memilih lot dan mengubah kuantitas tiap lot.
- Jumlah tiap lot harus positif dan tidak melebihi saldo; total muatan tidak melebihi kapasitas run.
- Biaya input dihitung dari porsi qty × unit cost lot sumber.
- Jika beberapa lot masuk satu run, biaya input dirata-ratakan tertimbang.

### 6.2 Kasus kapasitas steamer

Contoh [ILUSTRASI]:

```text
LOG-001: 300 baglog
Total biaya: Rp4.500.000
Unit cost: Rp15.000/baglog

Steamer capacity: 200 baglog

SR-001 mengambil 200 baglog dari LOG-001:
  biaya input       = 200 × Rp15.000 = Rp3.000.000
  biaya sterilisasi = Rp1.000.000
  total             = Rp4.000.000
  output 200 baglog = Rp20.000/baglog

Sisa LOG-001:
  100 baglog × Rp15.000 = Rp1.500.000

SR-002 mengambil 100 baglog sisa:
  biaya input       = 100 × Rp15.000 = Rp1.500.000
  biaya sterilisasi = Rp500.000
  total             = Rp2.000.000
  output 100 baglog = Rp20.000/baglog
```

Jika satu run mencampur beberapa lot:

```text
SR-003 mengambil:
  100 baglog dari LOG-001 @ Rp15.000 = Rp1.500.000
  100 baglog dari LOG-002 @ Rp16.000 = Rp1.600.000
  total input = Rp3.100.000
  rata-rata tertimbang = Rp15.500/baglog

Tambah biaya sterilisasi, lalu bagi qty_out.
```

### 6.3 Data yang dicatat

- `SterilizationRun`:
  - tanggal proses (default hari ini), mesin, kapasitas maksimum mesin, kapasitas run yang dipilih, dan durasi (default 8 jam);
  - qty_in, reject, qty_out, total biaya, unit cost, dan loss memo;
  - satu baris `MachineUsage` untuk mesin yang wajib dipilih, termasuk mode `without_energy` bila mesin tidak memakai energi.
- Kapasitas run dapat lebih kecil daripada kapasitas maksimum mesin, tetapi tidak boleh lebih besar.
- Energi mesin dihitung dari konsumsi per jam × durasi; jangan menambahkannya lagi sebagai baris bahan manual.
- `SterilizationInput`:
  - lot sumber,
  - qty,
  - **snapshot `unit_cost`**,
  - **snapshot `total_cost`**.
- `Lot` output fase `STERILIZED`.
- `MaterialMovement` untuk bahan sterilisasi.
- `MachineUsage` fase sterilisasi.

### 6.4 Aturan UI

- Tanggal proses default hari ini; operator memilih mesin Sterilisasi aktif.
- Kapasitas maksimum mesin ditampilkan; kapasitas run default sama dengan maksimum, dapat diturunkan, dan tidak dapat dinaikkan melewati maksimum.
- Durasi default 8 jam, dapat diedit, dan harus lebih dari nol.
- Lot Logging ditampilkan dengan saldo tersisa; FIFO hanya saran awal yang dapat diedit operator.
- Kuantitas per lot dibatasi oleh `min(sisa lot, kapasitas run - qty yang sudah dipilih)`; tiap jumlah harus positif.
- Sisa lot tetap tampil sampai saldo 0; lot yang habis ditandai atau disaring.
- Ringkasan menampilkan konsumsi energi hasil hitung, satu sumber biaya (tarif atau stok material), serta snapshot biaya.

### 6.5 Reject

- Reject dicatat per run sterilisasi.
- Reject menaikkan HPP unit yang selamat.
- Nilai reject hanya memo, tidak dijumlahkan dua kali.
- Sisa lot sumber tidak terpengaruh reject run lain.

### 6.6 Late cost pada sterilisasi sebagian

- Porsi yang sudah diproses memiliki snapshot biaya di `SterilizationInput`.
- Jika ada true-up setelah sebagian diproses, jangan menimpa snapshot lama.
- Buat penyesuaian:
  - sisa lot sumber disesuaikan bila masih ada;
  - output lot sterilisasi disesuaikan bila masih di stok;
  - bila sudah diinokulasi/dipanen, ikuti kebijakan late cost.

---

## 7. Fase Inokulasi

### 7.1 Prinsip

- Sumber: lot `STERILIZED` dengan saldo.
- Lot steril boleh dipakai sebagian.
- Output dibagi per jenis jamur.
- Biaya input + bibit + bahan penunjang + overhead inokulasi dibagi ke output.

### 7.2 Komponen biaya

```text
Inokulasi total
  = porsi biaya lot steril
  + bibit F2 (botol × HPP botol)
  + bahan penunjang inokulasi
  + overhead mesin inokulasi
```

### 7.3 Data yang dicatat

- `InoculationRun`.
- `InoculationBatch` per jenis.
- `MaterialMovement` untuk bahan penunjang.
- `MachineUsage` fase inokulasi.
- `Lot` output fase `INOCULATED`.
- `IncubationRecord`.

### 7.4 Biaya bahan penunjang

- Bahan penunjang dicatat sebagai pemakaian bahan (`PhaseMaterialUsage`),
  bukan satu angka manual `support_materials_total`.
- Jika masih perlu biaya lain yang tidak tercatat sebagai bahan, sediakan field
  “biaya penunjang lainnya” dengan alasan.
- Alokasi ke beberapa output batch sebanding qty.

### 7.5 Catatan implementasi lama: overhead mesin Inokulasi

Pada implementasi yang tercatat 2026-12-01, operator memilih mesin kategori
`inoculation`; biaya dihitung memakai tarif energi aktif dan disimpan pada
`InoculationRun.machine_overhead` serta `InoculationAllocation.machine_overhead`.
Tarif/data yang belum lengkap dapat menghasilkan biaya nol. Ini menjelaskan
perilaku kode lama, bukan aturan untuk run baru. Target setelah redesign:
memakai sumber biaya tunggal tarif atau stok material, konsumsi per jam dan
durasi, menolak konfigurasi tarif yang tidak lengkap, dan menyimpan snapshot
`MachineUsage` sesuai §10.

---

## 8. Fruiting dan Panen

### 8.1 Fruiting adalah non-produksi [KEPUTUSAN]

- Pompa dan Sprayer dipakai saat fruiting sebagai penyemprot.
- Biayanya **tidak masuk HPP Produksi baglog**.
- Biaya fruiting masuk pool **Overhead Fruiting**.
- Bahan fruiting: insektisida, pestisida, pupuk, dan bahan penunjang lain.

### 8.2 Pool overhead fruiting

Isi pool:

- Insektisida.
- Pestisida.
- Pupuk.
- Energi pompa/sprayer.
- Sewa kumbung.
- Tenaga kerja fruiting.

Dasar alokasi [KEPUTUSAN]:

```text
Overhead Fruiting per kg
  = total pool fruiting bulan itu / total kg panen bulan itu
```

### 8.3 Harvest

`Harvest` menyimpan:

- lot,
- tanggal panen,
- kg panen,
- jumlah baglog dipanen,
- lokasi/kumbung,
- snapshot `overhead_fruiting_per_kg`,
- harga jual per kg bila tersedia.

Rumus:

```text
HPP Panen per kg
  = (baglog dipanen × HPP Penuh per baglog) / kg panen
    + overhead fruiting per kg
```

### 8.4 Profit

```text
Profit per kg = harga jual per kg - HPP Panen per kg
Profit per baglog = yield × profit per kg
```

Sumber harga jual masih **[TERBUKA]**:
- harga jual aktual dari transaksi penjualan,
- harga master per jenis jamur,
- input manual di form panen.

### 8.5 Penjualan baglog dan COGS [KEPUTUSAN]

- Yang boleh dijual adalah **baglog di Kumbung**. Transfer baglog baik dari
  Inkubasi ke Kumbung adalah titik baglog menjadi siap jual; pada saat itu
  biaya WIP dipindahkan ke `1320 Persediaan Baglog Siap Jual` dan reject
  diserap ke baglog baik. Transfer bukan pengakuan COGS.
- COGS diakui saat tagihan penjualan terbit. Mutasi stok keluar dari Kumbung,
  snapshot HPP baris tagihan, dan jurnal piutang/pendapatan/HPP dibuat dalam
  transaksi yang sama. Pembayaran pelanggan dijurnal terpisah ke kas.
- Saat pemenuhan pesanan, HPP per baglog dibekukan di baris tagihan:

```text
COGS baris = HPP per baglog snapshot × jumlah baglog terjual
```

  Status baris `provisional` bila masih ada Logging sumber yang belum final,
  atau `final` bila seluruh Logging sumber sudah final. Snapshot ini tidak
  ditimpa.
- Saat tutup overhead, selisih terhadap HPP target dicatat sebagai late cost
  bertanda hanya untuk baglog yang sudah terjual:

```text
late = (HPP target × qty) − (cost_total + late cost sebelumnya)
```

  Nilai negatif diperbolehkan saat true-up turun. Baglog Kumbung yang belum
  terjual tetap persediaan `1320`; penilaian stok dan panen jamur segar belum
  dibuat. Jurnal late cost belum dibuat; yang ada baru jurnal tagihan dan
  pembayaran.
- Halaman `/production/baglog/sales/` menampilkan pendapatan, HPP, margin
  kotor, late cost periode, serta HPP/late cost/margin per tagihan. Tidak ada
  laporan laba-rugi penuh, retur, diskon, atau void pada v1.

---

## 9. Overhead bahan

### 9.1 Klasifikasi bahan [KEPUTUSAN]

Klasifikasi legacy memakai field `Material.kind`:

```text
raw | packaging | support | energy | other
```

- `raw` — bahan baku langsung (serbuk kayu, bekatul, kapur, dll.).
- `packaging` — kemasan.
- `support` — bahan pendukung, mis. alkohol pada Inokulasi.
- `energy` — bahan energi lama yang dapat dipilih manual pada Sterilisasi.
- `other` — lainnya.

Aturan di atas menggambarkan alur lama saja. Untuk proses baru, sumber energi
mesin ditentukan oleh konfigurasi `EnergyType`: tarif atau stok material.
Konsumsi metode stok dihitung otomatis dari konsumsi per jam × durasi, dicatat
sebagai mutasi stok, dan tidak boleh dimasukkan lagi pada baris bahan manual.
Bahan Sterilisasi non-energi tetap dicatat terpisah. Data dan biaya proses lama
tidak dihitung ulang.

### 9.2 Alur pencatatan

1. Form fase menampilkan bagian “Bahan penunjang”.
2. Dropdown hanya berisi bahan `supporting` untuk fase tersebut.
3. User mengisi qty.
4. Sistem memanggil `prepare_material_consumption()`:
   - mengunci baris bahan,
   - mengecek saldo,
   - mengambil harga rata-rata berjalan.
5. Sistem membuat `PhaseMaterialUsage`.
6. Sistem membuat `MaterialMovement` bertipe `consumption` → stok berkurang.
7. Total biaya masuk komponen `material_overhead` fase.
8. Jika satu pemakaian menghasilkan beberapa output, alokasikan proporsional
   qty.

### 9.3 Model data yang diusulkan [SARAN]

```text
PhaseMaterialUsage
- phase
- cost_object (lot / logging / sterilization run / inoculation run)
- material
- quantity
- unit_cost
- total_cost
- is_overhead
- created_at
```

`MaterialMovement` tetap menjadi ledger stok append-only. `PhaseMaterialUsage`
menjadi jembatan audit antara stok dan objek biaya fase.

### 9.4 Bahan fruiting: pengecualian [KEPUTUSAN]

- Bahan fruiting tetap ada di master Material untuk dipilih.
- Pembelian bahan fruiting **tidak menambah stok**.
- Nilai pembelian langsung menjadi baris Overhead Fruiting bulan tersebut.
- Pembelian tetap tercatat sebagai dokumen untuk audit.
- Pembelian bahan produksi tetap menambah stok.

---

## 10. Mesin dan biaya energi

### 10.1 Prinsip [KEPUTUSAN]

- Mesin yang dibebankan harus dipilih operator dan cocok dengan fungsi proses.
  Untuk Sterilisasi, mesin wajib dipilih karena menentukan kapasitas maksimum
  run. Pada fase lain pemilihan mesin opsional: tanpa pilihan tidak ada
  pemakaian atau biaya mesin. Nama kategori boleh diatur tenant, sedangkan
  fungsi internal dipilih dari daftar tervalidasi: Mixing, Logging,
  Sterilisasi, Inokulasi, atau non-produksi/Fruiting. Mesin non-produksi hanya
  masuk pool Fruiting, bukan pemakaian mesin HPP baglog.
- Jenis energi, satuan, label harga, dan metode pembebanan dikonfigurasi per
  tenant. Satu jenis energi memakai tepat satu metode biaya: tarif atau stok
  material; keduanya tidak boleh dibebankan bersamaan.
- Konsumsi mesin berenergi dicatat sebagai jumlah energi per jam. Biaya aktual
  dihitung dari konsumsi per jam × durasi; untuk mesin berenergi pada
  Mixing/Logging/Inokulasi, durasi dihitung dari jumlah baglog ÷ throughput
  snapshot yang positif. Mesin berenergi tanpa konsumsi per jam atau throughput
  valid belum siap dipakai pada fase tersebut. Mesin tanpa energi boleh tidak
  memiliki throughput; pada keadaan itu durasi energi tidak berlaku dan biaya
  energi tetap nol. Durasi Sterilisasi selalu dimasukkan operator (default 8
  jam), termasuk bila mesin tidak memakai energi.
- Biaya pemakaian mesin diakumulasi ke dokumen proses sesuai fase. Pada
  Sterilisasi, biaya sumber tarif masuk `direct_cost`; bila sumbernya stok
  material, konsumsi otomatis menjadi mutasi stok dan biayanya memakai biaya
  rata-rata persediaan pada `material_cost`. Pada Mixing, Logging, dan
  Inokulasi, nilainya masuk agregat biaya mesin fase.
- Bahan Sterilisasi non-energi tetap bisa dicatat terpisah. Material energi
  yang sudah dihitung otomatis tidak boleh dipilih ulang sebagai bahan manual
  pada run yang sama. Pada fase lain, konsumsi energi berbasis stok juga tidak
  boleh ikut dihitung sebagai pemakaian bahan pendukung.
- Penyusutan mesin tidak masuk biaya energi per run; penyusutan masuk pool
  Overhead Produksi bulanan (§11).

### 10.2 Master mesin, kategori, dan jenis energi

Struktur model target dan nama tabel final berikut tersedia sebagai skema aditif di `0056`. Halaman Mesin kini menyediakan master kategori, energi, tarif, dan pemetaan mesin; layanan empat fase produksi memakai struktur tersebut untuk mesin `READY`. Data legacy yang ambigu tidak di-backfill secara spekulatif.

| Data | Ketentuan |
|---|---|
| Kategori mesin tenant | Nama dapat diubah/dibuat tenant; fungsi proses internal dipilih dari nilai tervalidasi: Mixing, Logging, Sterilisasi, Inokulasi, atau non-produksi/Fruiting. Nama kategori bukan aturan bisnis; mesin hanya ditawarkan pada fungsi yang cocok. Fungsi tidak dapat diubah setelah kategori dipakai. |
| Jenis energi tenant | Nama dan kode unik tenant, satuan pemakaian (mis. kWh, liter, kg, tabung), label harga yang dapat diatur, dan metode biaya tarif (`tariff`) atau stok material (`stock_material`). Setelah dipakai, metode, kode, dan satuan tidak diubah; buat jenis energi baru. |
| Material energi | Wajib dipilih untuk metode `stock_material`; harus aktif, berjenis `energy`, milik tenant yang sama, dan satuannya sama dengan satuan jenis energi. |
| Mesin | Nama unik tenant, kategori/fungsi, jenis energi opsional, konsumsi per jam positif bila memakai energi, throughput positif untuk Mixing/Logging/Inokulasi bila memakai energi, kapasitas maksimum bila relevan, tanggal/harga perolehan, pembayaran, nilai residu, umur ekonomis dalam bulan, status aktif, dan status kesiapan konfigurasi. |
| Tarif energi | Per tenant dan jenis energi; memiliki nilai harga per satuan serta tanggal mulai berlaku. Label tampil dibentuk dari konfigurasi jenis energi. |

Migrasi `0056` menambahkan skema dasar `ProductionMachineCategory`, `EnergyType`,
`EnergyTypeRate`, `MachineUsage`, serta field pemetaan mesin, energi per jam,
umur ekonomis bulan, dan durasi Sterilisasi. Migrasi tidak membuat kategori atau
jenis energi tenant dari master legacy. Halaman Mesin kini menyediakan pengaturan
master tenant dan pemetaan tanpa menghapus jalur legacy. Layanan transaksi empat
fase produksi memakai skema tersebut untuk mesin `READY`; mesin legacy yang
belum dikonfigurasi tetap menggunakan jalur lama.
Konsumsi per jam adalah input kanonik untuk mesin berenergi baru; nilainya
dimasukkan tenant dari manual atau pengukuran, bukan disimpulkan dari nama
energi. Throughput baglog/jam diperlukan pada Mixing/Logging/Inokulasi untuk
menghitung durasi dan tidak menggantikan konsumsi per jam. Mesin tanpa energi
boleh tidak memiliki konsumsi atau throughput. Kode/nama kategori dan jenis
energi unik per tenant; konfigurasi yang sudah dipakai tidak dihapus. Jika
fungsi, satuan, atau sumber biaya perlu diubah, nonaktifkan konfigurasi lama
dan buat konfigurasi baru. Perubahan nama diperbolehkan karena dokumen proses
menyimpan snapshot nama.

Fungsi kategori minimal mencakup Mixing, Logging, Sterilisasi, dan Inokulasi.
Kategori dapat memakai nama tampilan seperti “Autoclave 1” atau “Press
Baglog”, tetapi pilihan fungsi proses disimpan terpisah dan tervalidasi di
server. Kapasitas Steamer menjadi kapasitas maksimum run mesin Sterilisasi.

Field lama `motor_power`, `motor_power_hp`, `motor_efficiency_percent`,
`fuel_rate_liters_per_hour`, `standard_consumption`, `basis_baglogs`,
`energy_type` statis, dan `useful_life_years` tidak boleh menyebabkan data
historis dihitung ulang. Field lama dipertahankan selama migrasi bertahap;
field konsumsi per jam dan umur ekonomis bulan menjadi sumber untuk data baru.

### 10.3 Metode biaya energi dan tarif

Jenis energi tenant memilih tepat satu sumber biaya. Material untuk sumber
stok wajib berjenis energi, aktif, memiliki satuan yang sama dengan satuan
konsumsi, serta berasal dari tenant sama; relasi jenis energi–material tidak
dapat dihapus setelah dipakai. Mesin tanpa energi dapat membiarkan jenis energi
kosong dan tidak membebankan biaya energi:

1. **Tarif:** tarif disimpan per tenant/jenis energi/tanggal berlaku. Sistem
   memakai tarif terbaru yang tidak melewati tanggal proses. Jika tidak ada
   tarif yang berlaku, run ditolak saat mesin memerlukan energi berbiaya;
   biaya tidak boleh diam-diam dianggap nol.
2. **Stok material:** jenis energi menunjuk satu material energi tenant.
   Konsumsi hasil hitung otomatis dicatat sebagai pemakaian material,
   mengurangi stok, dan memakai biaya rata-rata stok yang dikunci saat run.
   Tidak ada tarif energi kedua untuk jenis ini.

Label harga disimpan pada konfigurasi jenis energi dan ditampilkan dinamis,
misalnya “Tarif listrik (Rp/kWh)” atau “Harga kayu bakar (Rp/kg)”. Tarif yang
dipakai serta nama energi, satuan, sumber biaya, jumlah konsumsi, dan biaya
harus dibekukan sebagai snapshot pada dokumen proses agar perubahan master
tidak mengubah histori. Kode, metode biaya, satuan, serta tautan material tidak
dapat diubah setelah konfigurasi dipakai; tenant menonaktifkannya dan membuat
konfigurasi pengganti.

Untuk listrik dengan satu meter utama, harga per kWh dapat memakai tarif
efektif all-in dari tagihan: `total_tagihan / total_kwh`. Konsumsi per mesin
adalah hasil estimasi dari konsumsi per jam dan durasi, bukan klaim pembacaan
meter individual. Jika tagihan mencakup konsumsi mesin dan non-mesin, alokasi
mesin memakai snapshot estimasi penggunaan; selisih terhadap tagihan aktual
tidak mengubah snapshot dan perlu dicatat sebagai adjustment bila rekonsiliasi
diaktifkan.

### 10.4 Rumus

Rumus umum mesin:

```text
konsumsi_energi = konsumsi_per_jam × durasi_jam
biaya_tarif     = konsumsi_energi × snapshot_tarif_per_satuan
biaya_stok      = konsumsi_energi × snapshot_biaya_rata_rata_material
biaya_energi    = biaya_tarif ATAU biaya_stok (tidak keduanya)
```

Untuk mesin berenergi pada fase selain Sterilisasi:

```text
durasi_jam = jumlah_baglog / throughput_baglog_per_jam
```

Jika mesin tanpa energi tidak memiliki throughput, durasi energi tidak
berlaku dan tidak perlu dihitung. Untuk Sterilisasi, `durasi_jam` selalu diisi
operator dan defaultnya 8 jam, baik mesin menggunakan energi maupun tidak.
Konsumsi per jam, durasi, dan kuantitas energi disimpan presisi desimal;
biaya uang dibulatkan sesuai aturan `Decimal` proyek. Jika sumber biaya adalah
stok material, line cost pemakaian masuk ke `material_cost`; jika tarif, biaya
masuk ke `direct_cost`. Keduanya masuk `total_cost` tepat satu kali.

Rumus daya HP/efisiensi dan laju liter/jam yang ada tetap didukung sebagai
jalur legacy atau kalkulasi mesin lama, bukan dipakai untuk mengarang nilai
`konsumsi_per_jam` baru. Contoh yang sudah terdokumentasi untuk mesin listrik
1 HP tetap dapat digunakan sebagai tes kompatibilitas rumus lama.

### 10.5 Alur pencatatan

1. Operator memilih mesin aktif yang fungsi prosesnya sesuai. Pilihan mesin
   opsional pada Mixing, Logging, dan Inokulasi; mesin Sterilisasi wajib dipilih
   untuk menentukan dan memvalidasi kapasitas run.
2. Server memverifikasi tenant, kategori/fungsi, kapasitas, dan sumber energi.
3. Dalam transaksi atomik, server mengunci mesin, konfigurasi energi, tarif
   atau saldo material, dan antrean/lot sumber yang terkait.
4. Untuk mesin berenergi, server menghitung durasi dari throughput atau
   memakai durasi eksplisit Sterilisasi, lalu menghitung konsumsi dan biaya.
   Mesin tanpa energi menyimpan mode `without_energy` dengan konsumsi dan biaya
   nol; durasi energi tidak diperlukan bila throughput tidak berlaku.
5. Untuk metode stok, server membuat mutasi konsumsi material yang sama dalam
   transaksi; kekurangan stok membatalkan seluruh run.
6. Server menyimpan rincian biaya energi sebagai snapshot pada dokumen proses.
   Perubahan tarif/master setelahnya tidak mengubah biaya yang sudah tercatat.

### 10.6 Data yang disimpan

Snapshot mesin yang sudah ada tetap berlaku bagi run lama. Layanan Sterilisasi,
Mixing, Logging, dan Inokulasi menulis `MachineUsage` untuk mesin `READY`; mesin
legacy tetap menyimpan agregat biaya tanpa membuat snapshot sintetis. Gunakan
satu tabel `MachineUsage` dengan `tenant` dan FK nullable ke
`MixingBatch`, `BaglogLogging`, `SterilizationRun`, atau `InoculationRun`;
tepat satu FK dokumen proses wajib terisi (constraint database). Satu mesin
terpilih menghasilkan satu baris pemakaian dan satu dokumen boleh memiliki
beberapa baris untuk mesin berbeda. Pasangan dokumen-mesin tidak boleh
duplikat. FK mesin dan dokumen memakai `PROTECT`; service memvalidasi tenant
pemakaian, mesin, dan dokumen agar sama. Simpan snapshot nama mesin,
nama/fungsi kategori, nama energi dan satuan, konsumsi per jam, throughput
dan dasar durasi bila relevan, durasi, jumlah energi, metode biaya, tarif atau
biaya rata-rata material, total biaya, tanggal efektif tarif bila dipakai,
tanggal proses, pengguna pencatat, dan waktu pencatatan. Simpan juga jumlah
proses serta throughput/dasar durasi sebagai snapshot bila relevan. Nilai snapshot
wajib dapat dibaca tanpa mengandalkan master
yang dapat berubah.

Mode snapshot memakai nilai `tariff`, `stock_material`, atau `without_energy`. Constraint
memastikan tepat satu dokumen proses terhubung serta kombinasi field sumber
biaya sesuai mode. Untuk metode stok, `MachineUsage` menyimpan FK material
energi, snapshot nama/satuan material, dan relasi satu-ke-satu ke
`MaterialMovement` yang mengurangi stok. Untuk metode tarif, simpan FK tarif
yang dipakai bila tersedia serta nominal dan tanggal berlakunya sebagai
snapshot. Nilai tarif unit hanya diisi pada metode tarif; biaya rata-rata
material hanya diisi pada metode stok. Mode `without_energy` tidak memiliki
sumber biaya, jumlah konsumsi dan biaya nol, tetapi penggunaan mesin tetap
tersimpan. Bila mesin tanpa energi tidak memiliki throughput, durasi energi dan
waktu berbasis throughput tidak berlaku; durasi tetap wajib untuk Sterilisasi
karena merupakan input proses.

Nilai biaya per pemakaian masuk agregat biaya yang sesuai pada dokumen fase;
pada Sterilisasi metode tarif masuk `direct_cost`, sedangkan metode stok
masuk `material_cost`, tepat satu kali. Pada Mixing, Logging, dan Inokulasi,
biaya energi tarif masuk agregat `machine_overhead`; konsumsi energi stok
membuat mutasi stok, sedangkan biaya yang sama masuk agregat `machine_overhead`
dan tidak ditambahkan lagi sebagai material pendukung. `MachineUsage` menjadi
rincian audit, bukan tambahan biaya di atas agregat. Untuk mesin berenergi
pada Mixing, Logging, dan Inokulasi, durasi dihitung dari jumlah baglog ÷
throughput snapshot; mesin berenergi tanpa throughput positif tidak dapat
dipakai pada proses baru. Mesin tanpa energi boleh tidak memiliki throughput.
Sterilisasi selalu memakai durasi eksplisit operator.

### 10.7 Energi Sterilisasi dan bahan pendukung [KEPUTUSAN]

- Energi mesin Sterilisasi dihitung dari konsumsi per jam × durasi run.
- Jenis energi dengan metode tarif membebankan biaya energi ke
  `SterilizationRun.direct_cost`.
- Jenis energi dengan metode stok material otomatis mengonsumsi material yang
  ditautkan; mutasi stok dan penyimpanan run harus atomik. Biaya snapshot
  mutasi energi masuk `SterilizationRun.material_cost` sebagai komponen biaya
  mesin berbasis stok, bukan overhead bahan pendukung.
- Nilai energi hanya masuk satu komponen biaya: tarif ke `direct_cost` atau
  stok energi ke `material_cost`; kedua jalur tidak boleh aktif bersamaan.
  `MachineUsage` mencatat detail yang sama untuk audit, bukan biaya tambahan.
- Material pendukung Sterilisasi tambahan tetap masuk `material_cost`.
  Material energi yang sudah dipakai otomatis tidak boleh dikirim ulang pada
  baris material manual.
- Laporan HPP membedakan biaya input lot, energi/mesin, dan material
  Sterilisasi. Run lama dengan `direct_cost` nol tidak dihitung ulang.

### 10.8 Penyusutan

- Penyusutan tetap masuk pool Overhead Produksi bulanan, bukan biaya energi
  per run.
- Umur ekonomis baru dicatat dalam bulan; nilai wajib lebih dari nol bila
  diisi. Rumus dasar bulanan: `(harga perolehan - nilai residu) /
  umur_ekonomis_bulan`.
- Tanggal perolehan menentukan awal masa manfaat; jadwal dan snapshot
  penyusutan otomatis tetap pekerjaan terpisah.
- Data `useful_life_years` lama yang positif dikonversi ke bulan dengan
  `tahun × 12`; nilai null atau nol tidak diisi otomatis. Form mesin baru
  meminta umur ekonomis dalam bulan. Migrasi tidak mengubah harga, nilai
  residu, tanggal perolehan, jurnal aset, ataupun biaya historis run.

### 10.9 Rekonsiliasi tagihan energi

Rekonsiliasi tagihan terhadap snapshot `MachineUsage` tetap pekerjaan lanjutan,
bukan bagian wajib redesign pertama. Jika diterapkan, bandingkan tagihan aktual
dengan pemakaian untuk jenis energi dan rentang tanggal yang sama; selisih
dicatat sebagai penyesuaian append-only dengan alokasi yang dapat diaudit,
bukan dengan mengedit snapshot atau membebankan biaya untuk kedua kalinya.

---

## 11. Overhead produksi (umum)

### 11.1 Isi pool

- Sewa lahan.
- Internet.
- Listrik non-mesin.
- Penyusutan mesin.
- Tenaga kerja produksi.
- Biaya administrasi produksi.

### 11.2 Dasar alokasi [KEPUTUSAN]

```text
Overhead Produksi per baglog
  = total pool produksi bulan itu / qty baglog logging bulan itu
```

- Dasar qty: `qty_in` baglog logging (bukan `qty_out`), supaya reject ikut
  menanggung overhead dan HPP unit tetap dibagi `qty_out`.
- Alokasi dilakukan sekali di Logging dan disimpan sebagai snapshot
  `ProductionOverheadAllocation`. Porsi yang terbawa ke lot dihitung dari
  Logging sumber Sterilisasi/Inokulasi saat laporan dibaca; snapshot
  `InoculationAllocation` tidak diubah.
- Tidak dialokasikan ulang di Sterilisasi/Inokulasi untuk menghindari double
  counting.

### 11.3 Provisional dan final

1. **Sebelum tutup** — HPP memakai tarif final terakhir sebelum bulan
   sebagai provisional. Bulan pertama yang belum punya tarif final memakai
   0. Tidak ada backfill historis.
2. **Final** — tutup bulan menghitung pool aktual dan tarif final, lalu
   menyimpan snapshot alokasi per Logging.
3. **True-up** — saat tutup, selisih pool final terhadap provisional disimpan
   di periode (`provisional_total`, `true_up_total`) dan tiap alokasi Logging
   (`provisional_amount`, `true_up_amount`). HPP final memakai nominal aktual
   alokasi, bukan provisional ditambah true-up, sehingga tidak double count.
   Setelah alokasi disimpan, tutup bulan memanggil pencatatan late cost
   penjualan baglog.
4. Nilai stok belum punya modul penilaian; penyesuaian nilai lot saat true-up
   **belum diterapkan**. HPP final sudah memuat biaya aktual.
5. Jika baglog sudah terjual, selisih masuk `BaglogLateCost` pada periode
   tutup. Baglog di Kumbung **bukan** penjualan; jangan menganggapnya otomatis
   sebagai unit terjual saat true-up. Stok yang belum terjual tetap
   persediaan/WIP.
6. Tutup bulan hanya owner; tidak ada reopen pada v1; koreksi dilakukan pada
   bulan berikutnya.

### 11.4 Implementasi input draft dan tutup bulan (2026-12-01)

- `ProductionOverheadPeriod` menyimpan satu periode per tenant dan bulan
  (selalu tanggal 1), berstatus `draft` atau `final`, serta snapshot
  `baglog_count`, `total_cost`, `rate_per_baglog`, tarif provisional, total
  provisional, dan total true-up saat final.
- `ProductionOverheadItem` menyimpan kategori, keterangan, jumlah, dan
  pencatat. Kategori: sewa, listrik/air/internet, penyusutan, tenaga kerja
  produksi, administrasi, lain-lain.
- `ProductionOverheadAllocation` menyimpan snapshot satu Logging: qty,
  tarif, nominal, tarif provisional, nominal provisional, dan true-up. Residu
  pembulatan ditempatkan deterministik pada Logging terakhir sehingga jumlah
  alokasi sama dengan pool.
- Halaman `/production/overhead/` menampilkan metrik, filter bulan, tabel
  item, pratinjau tutup bulan, serta modal tambah/ubah/hapus. Hanya
  owner/admin dan fitur `production-overhead`; tombol tutup bulan hanya
  owner.
- Tutup bulan memerlukan minimal satu item dan satu Logging, menolak bulan
  tanpa Logging, lalu mengunci item dan Logging bulan itu. Tidak ada reopen
  pada v1.
- Laporan HPP menambahkan porsi overhead final lewat Logging sumber; sebelum
  final dipakai tarif final terakhir sebagai provisional. True-up HPP sudah
  dihitung dan disimpan; late cost penjualan baglog dicatat saat tutup bulan.
- Listrik mesin tidak diinput di sini karena sudah masuk biaya energi yang
  tersnapshot pada run produksi; input listrik di halaman ini hanya listrik
  non-mesin.

### 11.5 Listrik non-mesin

Rumus konsep:

```text
Listrik non-mesin = tagihan listrik - biaya listrik mesin
```

Agar tidak mencampur selisih kuantitas dan tarif, pisahkan dua langkah:

**Langkah 1 — rekonsiliasi biaya mesin.**

```text
biaya mesin seharusnya = kWh mesin × tarif aktual
selisih mesin = biaya mesin seharusnya - biaya mesin tercatat
```

Selisih mesin perlu menjadi penyesuaian append-only yang merujuk ke
`MachineUsage`; jangan mengedit snapshot pemakaian aslinya.

**Langkah 2 — hitung listrik non-mesin.**

```text
kWh non-mesin = kWh tagihan - kWh mesin
biaya non-mesin = kWh non-mesin × tarif rata-rata aktual
```

Contoh [ILUSTRASI]:

```text
Tagihan Januari   : 12.000 kWh, Rp18.000.000 → Rp1.500/kWh
Mesin tercatat    : 8.000 kWh
Listrik non-mesin : 4.000 kWh × Rp1.500 = Rp6.000.000

Jika tarif aktual Rp1.600/kWh:
  biaya mesin seharusnya = 8.000 × Rp1.600 = Rp12.800.000
  selisih mesin          = Rp800.000
  listrik non-mesin      = 4.000 × Rp1.600 = Rp6.400.000
```

Jika hasil non-mesin negatif, itu indikasi data salah. Jangan membuat overhead
negatif; tandai error dan minta koreksi pemakaian mesin.

### 11.6 Tenaga kerja [KEPUTUSAN: Level A]

- Input total biaya tenaga kerja per bulan per kategori.
- Kategori:
  - Tenaga kerja produksi → Overhead Produksi.
  - Tenaga kerja fruiting → Overhead Fruiting.
  - Tenaga kerja administrasi → Overhead Produksi atau pool administrasi.
- Modul HR dasar sudah ada (`Employee`, `Attendance`, `Payroll`, `Leave`),
  tetapi desain ini belum mengaitkan payroll ke overhead.
- Integrasi payroll/absensi ke HPP ditunda sampai alur biaya stabil.
- Modul HR penuh tidak termasuk ruang lingkup dokumen ini.

### 11.7 Bulan tanpa baglog logging [TERBUKA]

Jika tidak ada baglog logging dalam satu bulan, pool tidak bisa dibagi per
baglog. Pilihan:
- bawa pool ke bulan berikutnya;
- bebankan sebagai biaya periode;
- gunakan estimasi/resep.

Perlu keputusan saat implementasi.

### 11.8 Mixing dan Logging beda bulan [TERBUKA]

Jika mixing terjadi bulan A dan logging bulan B:
- biaya mixing tetap dibawa ke lot;
- overhead produksi dialokasikan di bulan B (bulan logging);
- perlu aturan eksplisit untuk laporan per bulan.

---

## 12. Overhead fruiting

### 12.1 Isi pool

- Insektisida.
- Pestisida.
- Pupuk.
- Energi pompa/sprayer.
- Sewa kumbung.
- Tenaga kerja fruiting.

### 12.2 Alokasi [KEPUTUSAN]

```text
Overhead Fruiting per kg
  = total pool fruiting bulan itu / total kg panen bulan itu
```

- `Harvest` menyimpan snapshot `overhead_fruiting_per_kg`.
- Jika pool final berubah setelah panen, gunakan kebijakan late cost.
- Alokasi per kg, bukan per baglog, karena biaya fruiting lebih terkait hasil
  panen.

### 12.3 Bahan fruiting

- Pembelian bulan itu langsung menjadi beban.
- Tidak menambah stok.
- Tetap tercatat sebagai dokumen pembelian.
- Bahan produksi tetap menambah stok.

---

## 13. Late cost

### 13.1 Definisi

Late cost adalah biaya yang baru diketahui setelah transaksi produksi selesai.
Contoh:

- Tagihan listrik Januari baru datang Februari.
- Harga BBM berubah dan invoice baru diterima bulan berikutnya.
- Biaya perbaikan mesin.
- Tagihan sewa terlambat.
- Koreksi penyusutan.

### 13.2 Kebijakan [KEPUTUSAN]

1. Snapshot biaya tidak pernah ditimpa.
2. Selisih dibuat sebagai penyesuaian dengan alasan dan tanggal.
3. Jika lot masih di stok → nilai lot disesuaikan.
4. Jika lot sudah dipanen/dijual → selisih dicatat sebagai “selisih HPP” di
   periode saat ditemukan.
5. Lot `final` tidak boleh diubah diam-diam.
6. Untuk sterilisasi sebagian, snapshot `SterilizationInput` melindungi porsi
   yang sudah diproses.

### 13.3 Contoh

```text
Januari:
  1.000 baglog, estimasi listrik Rp1.500/baglog

Februari:
  aktual Rp1.700/baglog
  selisih Rp200/baglog

Jika 400 baglog masih di stok:
  400 × Rp200 = Rp80.000 → tambah nilai persediaan

Jika 600 baglog sudah dijual:
  600 × Rp200 = Rp120.000 → beban "selisih HPP" Februari
```

### 13.4 Mekanisme yang sudah ada

- Model adjustment umum pemakaian mesin untuk selisih tagihan energi belum ada.
- `close_overhead_month()` untuk menutup pool overhead produksi, menyimpan
  alokasi per Logging, snapshot provisional/true-up, lalu mencatat
  `BaglogLateCost` untuk tagihan baglog yang masih provisional.
- `BaglogInvoiceLine.cost_status` untuk status provisional/final HPP baris
  tagihan; `BaglogLateCost` menyimpan penyesuaian bertanda tanpa mengubah
  snapshot awal.

Kekurangan sebelum Fase 7 (sudah diperbaiki):
- `BaglogLogging` snapshot bisa tertinggal setelah biaya mixing berubah.
- Lot `final` masih bisa berubah.
- Harvest memakai `lot.unit_cost`, sedangkan `BaglogLogging.unit_cost` bisa
  berbeda.
- Belum ada penyesuaian terpadu untuk sterilisasi sebagian.

### 13.5 Rancangan koreksi HPP umum (belum diterapkan)

- Rancangan `CostAdjustment` adalah catatan append-only dengan tepat satu
  target: lot, logging baglog, input sterilisasi, panen, atau periode overhead.
  Baris ini menyimpan nilai bertanda, nilai yang dikapitalisasi, nilai yang
  dibebankan, qty stok/terproses, alasan, tanggal biaya, tanggal pengakuan,
  referensi, dan pengguna pencatat.
- Porsi lot yang masih stok menambah nilai persediaan. Porsi yang sudah
  diproses ke sterilisasi/inokulasi atau sudah dipanen tidak menimpa snapshot
  historis; selisihnya menjadi beban pada periode ditemukan.
- Model `Harvest` dan snapshot `Harvest.cost_per_baglog` masih rancangan; belum
  ada model panen untuk membekukan HPP per baglog.
- Rancangan `Lot.save()` membatasi perubahan biaya lot final ke jalur resmi
  yang tercatat. Penyesuaian umum, rekonsiliasi energi, dan pemakaian mesin
  belum menjadi jalur koreksi yang diterapkan.
- Yang sudah diterapkan khusus late cost penjualan baglog dijelaskan di §13.6.

### 13.6 Implementasi late cost penjualan baglog (2026-12-02)

- `BaglogInvoiceLine` menyimpan `unit_cost`, `cost_total`, `cost_status`, dan
  `cost_finalized_at`. Harga jual tetap snapshot terpisah; HPP tidak mengubah
  harga.
- `post_late_costs_for_overhead()` berjalan di dalam transaksi tutup bulan.
  Untuk setiap baris provisional, fungsi menghitung HPP target dari snapshot
  Inokulasi + porsi overhead Logging sumber, lalu membuat `BaglogLateCost`
  sebesar selisih terhadap `cost_total + late cost sebelumnya`.
- `BaglogLateCost.amount` bertanda dan tidak boleh nol; baris ini append-only
  (tidak dapat diedit/dihapus) serta menyimpan `unit_cost_before` dan
  `unit_cost_after` untuk audit.
- Baris ditandai `final` setelah seluruh Logging sumbernya final. Snapshot
  `cost_total` tidak pernah ditimpa, sehingga laporan historis tetap dapat
  direkonstruksi.
- `finance/baglog_sales.py` menjurnal tagihan saat terbit: piutang `1200`
  debit, pendapatan `4100` kredit, HPP `5100` debit, dan persediaan `1320`
  kredit sebesar `cost_total`. Pembayaran menjurnal kas `1100` debit dan
  piutang `1200` kredit. `source_key` unik membuat posting idempoten; owner
  langsung posted, admin/manager draft. Late cost belum dijurnal.
- Migrasi `tenancy.0049` menambahkan model/kolom; `tenancy.0050` mengisi HPP
  awal tagihan lama sebagai provisional secara idempoten. Tidak ada reservasi
  Kumbung yang dilepas karena Kumbung tetap sumber baglog siap jual.

---

## 14. Perubahan model data yang diusulkan

Tabel ini adalah ringkasan konsep, bukan instruksi migrasi final. Pilihan
struktur `MachineUsage` untuk empat dokumen proses sudah ditetapkan pada §10.6.

| Model | Perubahan | Alasan |
|---|---|---|
| `Material` | Tambah `cost_role` (`direct`/`supporting`) | Membedakan bahan langsung dan overhead bahan |
| `ProductionPhase` | Tambah `FRUITING` | Fase non-produksi untuk bahan/mesin fruiting |
| `ProductionMachineCategory` (konsep baru) | Tenant, nama tampilan, fungsi proses internal, status aktif | Nama bebas tanpa menghilangkan validasi fase |
| `EnergyType` (konsep baru) | Tenant, nama/kode, satuan, label harga, metode `tariff`/`stock_material`, tautan material opsional; metode/unit/kode dikunci setelah dipakai | Konfigurasi energi tenant dan satu sumber biaya |
| `ProductionMachine` | Relasi kategori/energi, konsumsi per jam, throughput, kapasitas maksimum, umur ekonomis bulan, status `ready`/`needs_mapping` | Mesin dan konsumsi terkonfigurasi; memblokir konfigurasi legacy yang belum dipetakan |
| `MachineEnergyRate` | Master tarif statis legacy yang dipertahankan selama transisi | Jalur lama tetap kompatibel |
| `EnergyTypeRate` (baru di `0056`) | Relasi ke jenis energi tenant dan tanggal berlaku | Tarif yang tersnapshot per proses target |
| `MachineUsage` | Tenant, tepat satu FK nullable ke MixingBatch/BaglogLogging/SterilizationRun/InoculationRun terisi; mesin; konsumsi/durasi/metode; snapshot biaya; MaterialMovement opsional; imutabel setelah dibuat | Rincian audit mesin; biaya diagregasi sekali pada dokumen fase |
| `Lot` | Tambah fase `LOGGED`; qty estimasi vs aktual; komponen biaya | Mixing belum punya qty final |
| `BaglogLogging` | Rincian biaya mixing/logging/overhead; finalisasi lot | Logging menjadi titik HPP final |
| `SterilizationInput` | Tambah `unit_cost`, `total_cost` | Snapshot porsi biaya |
| `PhaseMaterialUsage` (baru) | Bahan per fase + objek biaya | Overhead bahan dan audit stok |
| Pool overhead | Pisahkan produksi dan fruiting, atau tambah `scope` | Mencegah double counting |
| `Harvest` | Snapshot overhead fruiting per kg; snapshot HPP per baglog; harga jual | Profit panen dan HPP historis |
| `BaglogInvoiceLine` (sudah) | `unit_cost`, `cost_total`, `cost_status`, `cost_finalized_at` | Snapshot HPP penjualan baglog |
| `BaglogLateCost` (baru, sudah) | Baris tagihan, periode overhead, nilai bertanda, HPP sebelum/sesudah, pengguna | Late cost append-only tanpa menimpa snapshot |
| `CostAdjustment` (rancangan) | Target lot/logging/input sterilisasi/panen/periode overhead; nilai, pembagian, alasan, tanggal, pengguna | Late cost umum dan audit; belum diterapkan |
| `MaterialPurchase` | Penanda pembelian langsung beban untuk bahan fruiting | Bahan fruiting tidak masuk stok |

Catatan implementasi:
- `core/material_costing.py` dan `core/machine_costing.py` tetap menjadi
  tempat rumus murni.
- `tenancy/services.py` mengorkestrasi transaksi dan snapshot.
- Jangan menghitung biaya di view.
- Jangan mengedit migrasi yang sudah diterapkan.

---

## 15. Perubahan UI dan navigasi

### 15.1 Menu Pembelian [KEPUTUSAN]

- Menu “Pembelian” di sidebar dihapus.
- Halaman Bahan Baku punya dua tab:
  - **Daftar Bahan**
  - **Pembelian**
- Tombol “Buat Pembelian” tetap ada di halaman Bahan Baku.
- Form pembelian **tidak** didesain ulang sekarang. Desain ulang menyusul.

### 15.2 Form mesin

- Form pengelolaan master kategori, jenis energi, dan tarif energi tenant
  tersedia pada halaman Mesin.
- Kategori memiliki nama tenant dan fungsi proses tervalidasi yang menjaga
  penyaringan mesin pada Mixing, Logging, Sterilisasi, Inokulasi, atau
  non-produksi/Fruiting.
- Jenis energi tenant memiliki nama, satuan, label harga dinamis, metode biaya
  (tarif atau stok material), dan tautan material bila memakai stok.
- Form mesin memuat konsumsi per jam dengan satuan dari jenis energi,
  throughput bila proses perlu menghitung durasi, kapasitas maksimum untuk
  mesin Sterilisasi, harga/tanggal perolehan, umur ekonomis dalam bulan, dan
  nilai residu.
- Mesin tanpa energi tidak memerlukan konfigurasi energi dan boleh dipilih
  untuk proses; pemakaian mesin tersimpan dengan konsumsi dan biaya energi nol.
  Pada fase yang mengizinkan mesin opsional, tanpa pilihan tidak ada baris
  pemakaian. Mesin Sterilisasi wajib dipilih.
- Pemilihan energi harus konsisten dengan satu metode biaya. Tarif yang belum
  berlaku atau material energi dengan satuan/tenant tidak sesuai membuat
  konfigurasi tidak siap untuk run baru; sistem tidak boleh diam-diam
  menghitung biaya nol.
- Tarif dan umur baru divalidasi tenant-side serta disimpan Decimal; kategori
  maupun jenis energi tenant lain tidak boleh dipilih.
- Migrasi hanya menetapkan mesin lama `ready` bila kategori/fungsi, jenis
  energi (atau tanpa energi), satuan, metode biaya, dan konsumsi per jam yang
  diperlukan sudah terpetakan dengan pasti. Kasus yang meragukan menjadi
  `needs_mapping`. Daftar mesin menyediakan filter “Perlu pemetaan”; tenant
  melengkapi data lalu status menjadi `ready`. Tidak perlu model antrean
  terpisah. Mesin belum siap tidak dapat dipilih pada proses baru, tetapi
  tetap dapat dibaca untuk histori.

### 15.3 Form logging

- Qty baglog aktual.
- Reject.
- Preset plastik.
- Bahan penunjang logging.
- Ringkasan biaya: mixing dibawa + bahan logging + overhead.

### 15.4 Form sterilisasi

- Tanggal proses default hari ini; mesin Sterilisasi aktif wajib dipilih
  karena kapasitas run dan konfigurasi proses mengikuti mesin tersebut.
- Kapasitas run default mengikuti kapasitas maksimum mesin, dapat diedit
  turun, dan tidak boleh lebih besar dari kapasitas maksimum. Snapshot
  `steamer_capacity` menyimpan kapasitas maksimum mesin; `effective_capacity`
  menyimpan kapasitas run yang dipilih.
- Durasi default 8 jam, dapat diedit, dan harus lebih dari nol.
- Operator dapat memilih satu atau beberapa lot Logging dan jumlah tiap lot;
  sistem mengisi saran jumlah FIFO yang dapat disunting operator. Jumlah tidak
  boleh melebihi saldo lot atau kapasitas run.
- Tampilkan sisa lot, biaya input per lot, kapasitas maksimum, kapasitas run,
  durasi, energi yang dihitung, sumber biaya, tarif/biaya rata-rata, material
  lain, total energi, total run, reject, memo loss, dan HPP per baglog baik.
- Untuk energi bersumber stok, kebutuhan dihitung otomatis; tidak diminta
  ulang sebagai baris material manual. Server menolak duplikasi material
  energi pada baris manual dan membatalkan seluruh transaksi bila stok tidak
  mencukupi.
- Kuantitas tiap lot wajib positif; total kuantitas pilihan tidak melebihi
  kapasitas run. Reject harus kurang dari jumlah muatan agar output baglog baik
  tetap ada.

### 15.5 Form overhead

- Overhead Produksi: baris kategori (sewa, internet, listrik non-mesin,
  penyusutan, tenaga kerja produksi).
- Overhead Fruiting: baris kategori (insektisida, pestisida, pupuk, energi
  pompa/sprayer, sewa kumbung, tenaga kerja fruiting).
- Status provisional/final.
- Aksi tutup bulan.

### 15.6 Format angka

Semua input uang operasional memakai `AngkaInput`/`data-angka` dengan
`preset="rupiah"` 0 desimal. Jurnal dan saldo awal buku besar memakai preset
`uang` 2 desimal karena nominal akuntansi menyimpan sen. Tampilan memakai
filter `rupiah`/`angka_ringkas`. Tidak ada formatter lokal.

### 15.7 Laporan HPP per lot (implementasi awal)

- Rute `/reports/hpp/` menampilkan HPP per lot untuk satu bulan, dengan
  filter `?month=YYYY-MM`, rekap 12 bulan, tombol cetak, PDF server-side, dan
  Excel. PDF dan Excel memakai data yang sama dengan halaman.
- Sumber angka adalah snapshot `InoculationAllocation` ditambah porsi
  `ProductionOverheadAllocation` dari Logging sumber: biaya sumber
  Sterilisasi, bibit, bahan pendukung, overhead mesin, overhead produksi,
  total HPP, HPP per baglog baik, dan memo reject. Harga material saat
  laporan dibuka tidak dipakai untuk menghitung ulang.
- Akses hanya owner/admin/manager dan memerlukan fitur `hpp-report`.
- Cakupan ini memasukkan porsi **Overhead Produksi final** yang terserap
  lewat Logging sumber. Tenaga kerja manual belum termasuk; late cost
  penjualan baglog tampil di halaman penjualan, bukan di laporan HPP produksi.
- Overhead dibebankan ke lot saat Logging sumbernya dipakai; pool yang belum
  terpakai di Sterilisasi/Inokulasi belum muncul sebagai HPP lot.
- Laporan tidak mengubah data produksi maupun stok.

### 15.8 Penjualan baglog, COGS, dan margin

- Halaman `/production/baglog/sales/` tetap menjadi pusat harga, pesanan,
  pemenuhan, tagihan, dan pembayaran.
- Metrik fisik dan reservasi memakai stok Kumbung yang sudah siap jual. Baris
  tagihan menampilkan Total, HPP awal, late cost, margin, dibayar, sisa, dan
  status pembayaran.
- Empat metrik keuangan bulan berjalan: Pendapatan, HPP, Margin kotor, dan
  Late cost periode. HPP tagihan mencakup snapshot awal ditambah seluruh
  late cost-nya; Late cost periode hanya penyesuaian yang dibukukan pada
  periode overhead itu, sehingga dapat berbeda dari bulan tagihan.
- Jurnal pendapatan/COGS dan pembayaran masuk ke `/finance/jurnal/` dengan
  sumber `baglog_invoice` dan `baglog_payment`. Late cost belum dijurnal.
- Tidak ada laporan laba-rugi penuh, retur, diskon, atau void pada v1.

---

## 16. Migrasi dan kompatibilitas data

### 16.1 Rencana bertahap Mesin/Sterilisasi

1. **Selesai di kode, belum diterapkan ke produksi:** migrasi `0056` menambah
   master konfigurasi tenant, `MachineUsage`, field pemetaan mesin, konsumsi
   energi per jam, umur ekonomis bulan, dan durasi Sterilisasi secara aditif.
2. **Selesai di kode:** halaman Mesin memungkinkan tenant membuat kategori,
   jenis energi, tarif bertanggal, dan pemetaan mesin. Master tenant tidak
   di-backfill dari master legacy yang ambigu.
3. **Selesai di migrasi `0056`:** umur ekonomis bulan diisi dengan
   `tahun × 12` hanya untuk nilai tahun positif; nilai legacy null atau nol
   tidak diisi otomatis. Field tahun tetap dipertahankan, dan jalur simpan lama
   menyinkronkan nilai tahun positif ke bulan.
4. Status baru `configuration_status` default `needs_mapping` untuk mesin lama.
   Transaksi baru menolak mesin yang mulai dikonfigurasi tetapi belum `ready`;
   mesin yang sama sekali belum dikonfigurasi tetap kompatibel melalui jalur legacy.
5. Jalur baca histori tetap memakai field lama. Tidak dibuat `MachineUsage`
   fiktif untuk run lama, tidak ada durasi default/backfill pada run lama, dan
   snapshot biaya tidak diubah.
6. **Selesai di kode:** layanan Sterilisasi, Mixing, Logging, dan Inokulasi
   menulis agregat biaya serta rincian `MachineUsage` dalam transaksi atomik
   untuk mesin `READY`; mesin legacy tetap memakai jalur kompatibilitas.
7. Setelah tes, audit data, dan periode kompatibilitas selesai, deprecate
   field legacy secara terpisah. Jangan menghapus field atau menggabungkan
   migrasi expand/contract dalam satu langkah.

### 16.2 Prinsip

- Migrasi baru boleh dibuat; migrasi yang sudah diterapkan jangan diedit.
- Perubahan harus aditif; gunakan urutan expand → backfill → dual-read/validasi → cutover → deprecate.
- Data historis tidak boleh berubah diam-diam.
- Lot `final` dipertahankan.
- Backup database sebelum migrasi.

### 16.3 Data lama

- Lot `MIXED` yang sudah punya `BaglogLogging`:
  - qty aktual diambil dari logging;
  - biaya logging dipetakan ke kolom baru;
  - fase menjadi `LOGGED`.
- Lot `MIXED` tanpa logging:
  - qty tetap dianggap estimasi;
  - fase tetap `MIXED`.
- Lot `STERILIZED` dan `INOCULATED`:
  - tetap seperti sekarang;
  - biaya historis tidak dihitung ulang.
- Kategori mesin statis lama dibuat sebagai kategori tenant dengan fungsi
  proses yang sesuai; nama tampilan lama dipertahankan.
- Jenis energi dan tarif lama dipetakan ke konfigurasi energi tenant. Nilai
  `fuel` yang tidak dapat diidentifikasi tidak boleh ditebak menjadi solar;
  mesin diberi status `needs_mapping` sampai tenant melengkapi pemetaan. Mesin
  yang belum siap tidak dapat dipakai untuk run baru. Snapshot historis tidak
  bergantung pada konfigurasi baru.
- Tarif energi lama dihubungkan ke jenis energi hasil pemetaan dengan nominal
  dan tanggal berlaku tetap sama.
- Konsumsi per jam baru diisi dari field yang memang menyatakan laju energi
  lama bila unitnya sepadan. Data yang hanya punya konsumsi/basis baglog atau
  daya tanpa efisiensi yang dapat dipercaya dibiarkan sebagai legacy; jangan
  membuat angka hasil konversi spekulatif.
- Nilai `useful_life_years` lama yang positif disalin ke umur bulan
  (`tahun × 12`); nilai nol/null tidak diisi otomatis. Field lama
  dipertahankan sementara untuk kompatibilitas aplikasi.
- `BaglogLogging` lama:
  - `base_material_cost` dan `machine_overhead` dipetakan ke komponen baru;
  - jangan mengubah total historis tanpa penyesuaian tercatat.
- Status konfigurasi mesin lama menjadi `needs_mapping` bila pemetaan kategori,
  energi, satuan, atau konsumsi tidak pasti. Tenant menyelesaikan pemetaan
  sebelum mesin dipakai pada transaksi baru; histori tidak ditulis ulang.
- Run Sterilisasi lama: durasi dan konsumsi energi tidak diketahui, dibiarkan
  kosong; pertahankan `direct_cost`, total, HPP, serta snapshot sumber/material
  persis seperti sebelumnya.
- Run baru: simpan seluruh snapshot energi dan durasi agar perubahan master
  energi, tarif, mesin, atau material tidak mengubah histori. Snapshot pemakaian
  baru immutable; koreksi memakai penyesuaian append-only.
- Snapshot run lama mempertahankan kapasitas mesin/run, input, bahan, biaya,
  dan HPP seperti tersimpan; jangan mengisi durasi atau energi historis dengan
  nilai default 8 jam saat migrasi.

### 16.4 Data yang belum bisa dipetakan otomatis

- Jenis energi lama dengan kode generik `fuel` tidak dapat dipastikan sebagai
  Solar, Bensin, gas, atau energi lain. Jangan menebak; tandai untuk pemetaan
  tenant atau gunakan label sementara yang jelas.
- Konsumsi mesin lama yang hanya berupa konsumsi per basis baglog atau daya
  tanpa laju/jam yang tepercaya tidak dapat diubah otomatis menjadi konsumsi
  per jam. Pertahankan jalur legacy dan minta tenant melengkapi konfigurasi
  sebelum mesin dipakai pada proses baru.
- Tarif energi lama tanpa jenis/satuan yang dapat dipastikan perlu dipetakan
  tenant sebelum digunakan untuk run baru.
- Kategori mesin lama dipetakan ke fungsi berdasarkan kategori yang tercatat;
  kategori tak dikenal perlu pemetaan, bukan dipaksa ke proses default.
- Bahan penunjang lama (belum ada `cost_role`), overhead fruiting historis,
  dan harga jual panen historis tidak dapat direkonstruksi otomatis.

Migrasi hanya boleh menyalin data dan membentuk konfigurasi yang ekuivalen;
kasus ambigu harus dilaporkan untuk tindakan tenant, tidak boleh mengubah
biaya historis atau mengarang nilai.

---

## 17. Rencana pengujian

Setiap logika biaya baru wajib punya tes dengan angka yang bisa dihitung tangan.

### 17.1 Kasus wajib

1. **Sterilisasi sebagian 300/200**
   - Lot 300 baglog @ Rp15.000.
   - Run 200, biaya sterilisasi Rp1.000.000.
   - Output 200 @ Rp20.000.
   - Sisa 100 @ Rp15.000.
   - Run berikutnya 100, biaya Rp500.000.
   - Output 100 @ Rp20.000.

2. **Satu run beberapa lot**
   - 100 @ Rp15.000 + 100 @ Rp16.000.
   - Rata-rata tertimbang Rp15.500.
   - Tambah biaya sterilisasi.

3. **Reject sterilisasi**
   - 200 masuk, 10 reject, 190 keluar.
   - Total biaya / 190.
   - Loss memo 10 × biaya per input.

4. **Overhead bahan**
   - Bahan penunjang 2 kg @ Rp50.000.
   - Stok berkurang 2 kg.
   - Biaya fase bertambah Rp100.000.

5. **Konfigurasi energi tenant dan snapshot tarif**
   - Tenant membuat Solar (liter, label “Harga Solar (Rp/liter)”, metode tarif).
   - Tarif Rp12.000/liter, konsumsi 1 liter/jam, durasi 2 jam → biaya Rp24.000.
   - Perubahan tarif/label/master tidak mengubah snapshot pemakaian lama.
6. **Energi dari stok**
   - Tenant membuat Kayu Bakar (kg, metode stok) yang menunjuk material satuan kg.
   - Konsumsi 3 kg/jam × 2 jam = 6 kg; stok turun 6 kg dan biaya memakai
     biaya rata-rata terkunci saat proses.
   - Kekurangan stok membatalkan run sepenuhnya; energi tidak boleh
     dibebankan lagi sebagai tarif atau baris material manual.

7. **Overhead produksi per baglog**
   - Pool Rp150.000.000 / 150.000 baglog = Rp1.000.
   - True-up pool Rp180.000.000 / 150.000 = Rp1.200.
   - Selisih Rp200/baglog.

8. **Overhead fruiting per kg**
   - Pool Rp30.000.000 / 15.000 kg = Rp2.000/kg.
   - Panen 45.000 kg / 150.000 baglog = 0,3 kg/baglog.
   - Overhead fruiting per baglog = 0,3 × Rp2.000 = Rp600.

9. **Late cost**
   - 1.000 baglog, selisih Rp200/baglog.
   - 400 masih stok → tambah Rp80.000.
   - 600 sudah terjual → beban Rp120.000.

10. **Tenant isolation**
   - Lot, mesin, kategori, jenis energi, tarif, bahan, dan overhead tenant lain
     tidak boleh terpilih.

11. **Sterilisasi: kapasitas dan durasi**
   - Tanggal default hari ini dan durasi default 8 jam.
   - Kapasitas dapat diturunkan per run, tetapi tidak melebihi maksimum mesin.
   - Durasi harus positif; energi = konsumsi per jam × durasi.
   - Multi-lot mengikuti saran FIFO yang dapat disunting; jumlah muatan tidak
     melebihi kapasitas.
   - Kuantitas lot positif, tidak melebihi saldo, dan reject menyisakan output
     baglog baik.
12. **Migrasi kompatibel**
   - Umur tahun lama yang positif menjadi tahun × 12 bulan; nol/null tidak
     diisi otomatis.
   - Data `fuel` lama tidak dipetakan menebak ke jenis energi tertentu.
   - Mesin yang belum terpetakan ditandai `needs_mapping` dan diblokir untuk run baru.
   - Run lama mempertahankan snapshot dan tidak mendapat default durasi/energi.
13. **Format Rupiah 0 desimal**
    - Tampilan `Rp 1.500`, bukan `Rp 1.500,00`.
    - Input `1.500` diterima; `1.500,00` setara dan diterima.
    - Input `1.500,50` ditolak karena uang 0 desimal.

### 17.2 Tes yang sudah ada

Tes terkait yang sudah ada antara lain:
- `tenancy/tests/test_ui.py` — format angka, template, dan modal.
- `tenancy/tests/test_*.py` — alur web per domain dan isolasi tenant.
- `tenancy/tests/test_regressions.py` — regresi UI dan biaya.
- `core/test_inoculation.py`, `core/test_sterilization.py` — rumus murni.

Jangan mengklaim tes lulus tanpa menjalankannya.

---

## 18. Catatan konteks: format Rupiah 0 desimal

Ini **bukan bagian dari desain biaya**, tetapi penting dicatat agar tidak
menimbulkan kebingungan saat implementasi.

### 18.1 Keadaan yang diinginkan

- Preset `rupiah` sekarang **0 desimal**.
- Contoh tampilan: `Rp 1.500`, bukan `Rp 1.500,00`.
- Parser server menerima input dengan koma desimal. Nol di belakang
  (`1.500,00`) setara dengan `1.500`; desimal bernilai (`1.500,50`) ditolak
  untuk input uang.

### 18.2 Keadaan yang masih ada

- Sisa tampilan 2 desimal sudah diaudit dan diperbaiki pada Fase 8.
- Beberapa tes UI lama masih gagal karena aset CSS/menu, bukan karena format
  angka; kegagalan itu tidak terkait Fase 8.
- Angka non-uang memakai `num` dengan presisi sesuai satuan (maks. 6 desimal
  untuk takaran) dan membuang nol di belakang.

### 18.3 Aturan untuk pekerjaan baru

- Gunakan filter `rp` dan `AngkaField` dengan `preset="rupiah"` untuk uang.
- Gunakan `num` hanya untuk angka non-uang; jangan memakainya untuk uang.
- Jangan membuat formatter lokal.
- Jangan mengubah preset `rupiah` kembali ke 2 desimal.
- Jangan mengubah nilai `Decimal` hanya demi tampilan.
- Saat mengerjakan fitur baru, jangan menambah contoh format 2 desimal baru.

### 18.4 Status

- Perubahan preset ke 0 desimal sudah dilakukan.
- Audit dan perbaikan sisa tampilan 2 desimal **selesai** pada Fase 8.
- `rp` adalah satu-satunya formatter uang; `num` untuk non-uang.
- Tidak ada migrasi data; presisi tersimpan tidak diubah.

---

## 19. Pertanyaan teknis yang masih terbuka

Butir berikut berada di luar spesifikasi Mesin/Sterilisasi yang telah
disepakati dan perlu keputusan sebelum area tersebut diimplementasikan:

1. **Bulan overhead saat Mixing dan Logging beda bulan.** Pakai bulan logging
   atau bulan mixing?
2. **Bulan tanpa baglog logging.** Pool dibawa ke bulan berikutnya, dibebankan
   sebagai biaya periode, atau pakai estimasi?
3. **Model `PhaseCost`.** Satu model generik dengan relasi objek biaya, atau
   field komponen di tiap model fase?
4. **Pool overhead.** Tambah `scope` di model overhead yang ada, atau buat model
   terpisah untuk produksi dan fruiting?
5. **Harga jual panen.** Diambil dari penjualan, master harga, atau input manual?
6. **Bahan fruiting tanpa stok.** Apakah purchase record tetap dibuat tanpa
   `MaterialMovement`, atau ada model “pembelian langsung beban” terpisah?

Keputusan Mesin/Sterilisasi tentang tabel `MachineUsage` ber-FK eksplisit,
pemetaan mesin legacy melalui filter “Perlu pemetaan”, dan penanganan late
cost Sterilisasi sebagian dengan snapshot serta penyesuaian tercatat ditetapkan
pada §6.6, §10.6, §15.2, dan §16; hal-hal tersebut bukan lagi butir terbuka.

## 20. Referensi kode

Seluruh model dan view berada di satu aplikasi `tenancy`:

- `core/material_costing.py`, `core/machine_costing.py`,
  `core/sterilization.py`, `core/inoculation.py` — rumus murni.
- `tenancy/models.py` — model yang ada: Material, MaterialMovement,
  MaterialBalance, MaterialPurchase, MixingBatch, BaglogLogging,
  ProductionMachine, MachineEnergyRate, SterilizationRun/Input,
  InoculationRun/Allocation, BaglogLocation/Rack, BaglogOrder/Invoice/Payment.
- `tenancy/domain/inventory/material_stock.py` dan
  `tenancy/domain/inventory/material_purchases.py` — stok dan pembelian;
  `tenancy/view_modules/materials.py` — tampilan.
- `tenancy/domain/sales/baglog_costs.py` — snapshot HPP penjualan, total
  tagihan, metrik bulanan, dan late cost; `tenancy/domain/sales/baglog_orders.py`
  — pesanan, reservasi Inkubasi, pemenuhan, dan tagihan.
- `tenancy/domain/production/mixing.py`,
  `tenancy/domain/production/logging.py`,
  `tenancy/domain/production/sterilization.py`,
  `tenancy/domain/production/inoculation.py` — alur batch.
- `tenancy/services.py` — layanan bersama (fitur, cache).
- Model `CostAdjustment` dan `Harvest` yang disebut di atas belum ada.
  `MachineUsage` ditambahkan secara aditif di migrasi `0056` dan kini ditulis
  layanan empat fase untuk mesin `READY`. Pool overhead produksi memakai
  `ProductionOverheadPeriod`/`ProductionOverheadAllocation`.

## 21. Status implementasi

| Bagian | Status |
|---|---|
| Desain aturan bisnis | sebagian berjalan, sebagian target |
| Perubahan model/migrasi | skema aditif tahap awal tersedia di `0056`; model lama dan field legacy dipertahankan; belum ada backfill kategori/energi dari master legacy |
| Perubahan layanan | Sterilisasi, Mixing, Logging, dan Inokulasi memakai skema baru untuk mesin `READY`, termasuk `MachineUsage`; mesin legacy tetap melalui jalur kompatibilitas |
| Perubahan UI | sebagian; halaman penjualan sudah menampilkan HPP/margin; form penyesuaian biaya umum belum |
| Tes | ada untuk rumus inti; lihat STATUS.md |
| Snapshot true-up HPP | ada di periode/alokasi |
| Late cost penjualan baglog | ada (`BaglogInvoiceLine` + `BaglogLateCost`) |
| Model panen dan penilaian persediaan/WIP | belum ada |

Jangan menandai bagian mana pun "selesai" tanpa perubahan kode dan tes yang
benar-benar dijalankan.
