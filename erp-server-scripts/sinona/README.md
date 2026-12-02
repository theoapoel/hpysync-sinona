# Server Script HPYERP — Sinona

Salinan Server Script yang berjalan di HPYERP produksi Sinona (`sinona-new.hpy.co.id`), diambil langsung dari server pada **24 November 2026**.

Script-script ini **tidak** dipasang dari repo ini. Tempat aslinya adalah menu *Server Script* di HPYERP; folder ini hanya salinan supaya ada riwayat dan bisa dipakai saat menyiapkan situs HPYERP baru. Kalau script di HPYERP diubah, salin ulang ke sini.

## Daftar script

| File | Jenis | Pemicu | Status | Terakhir diubah | Guna |
|---|---|---|---|---|---|
| `Siklus_Kasir.py` | Scheduler Event | All (±4 menit): POS berkartu dapur yang sudah Selesai tiap putaran (kecuali menit 29, 0, 1 dari tiap 30 menit); POS tanpa kartu di menit 10 dan 40 | Aktif | 24 Nov 2026 23:31 | Penjualan kasir: produksi lalu potong stok barang jadi, dalam satu script berurutan |
| `Auto_Produksi_Material_Request.py` | Scheduler Event | All (±4 menit) | Aktif | 21 Nov 2026 15:53 | Permintaan dapur (Material Request Manufacture) → Work Order + 2 Stock Entry Draft |
| `Auto_Complete_Produksi.py` | Scheduler Event | All (±4 menit) | Aktif | 1 Nov 2026 | Menyelesaikan Work Order Draft (submit WO → Transfer → Manufacture) |
| `Auto_Plug_Transfer_Manufacture.py` | DocType Event | Stock Entry, Before Validate | Aktif | 17 Nov 2026 | Auto adjust bahan: menambal bahan yang kurang saat Transfer ke WIP |
| `Auto_Plug_FG_Consolidate.py` | DocType Event | Sales Invoice, Before Validate | Aktif | 19 Okt 2026 | Auto adjust barang jadi: menambal barang jadi yang kurang saat konsolidasi |
| `Auto_Produksi_Scheduler.py` | Scheduler Event | All | **Dimatikan** 24 Nov 2026 | 21 Nov 2026 (isi) | Cara lama: produksi dari penjualan kasir (terakhir digerbang jam 20.00). Digantikan `Siklus_Kasir.py` |
| `Auto_Consolidate_POS.py` | Scheduler Event | Hourly | **Dimatikan** 24 Nov 2026 | 21 Nov 2026 (isi) | Cara lama: konsolidasi POS (terakhir digerbang jam 21.00). Digantikan `Siklus_Kasir.py` |

## Script lain (folder `lain/`)

Script server lain yang ada di HPYERP Sinona, di luar alur produksi dan kasir di atas. Disalin apa adanya pada 24 November 2026.

| File | Jenis | Pemicu | Status | Terakhir diubah | Guna |
|---|---|---|---|---|---|
| `lain/PR-PI-Payment.py` | DocType Event | Purchase Receipt, After Submit | Aktif | 28 Jul 2026 | Membuat Purchase Invoice dan Payment Entry dari Purchase Receipt |
| `lain/PI_PR.py` | DocType Event | Purchase Invoice, After Submit | Dimatikan | 2 Jul 2026 | Membuat Purchase Receipt dari Purchase Invoice |
| `lain/Scrap_Item.py` | DocType Event | Scrap Item, After Submit | Aktif | 25 Jan 2026 | Membuat Stock Entry Material Issue dari dokumen Scrap Item |
| `lain/Simpan_Checkin.py` | API | `simpan_checkin` | Aktif | 21 Jan 2026 | Menyimpan Employee Checkin |
| `lain/Simpan_Attendance.py` | API | `simpan_attendance` | Aktif | 21 Jan 2026 | Menyimpan Attendance |
| `lain/Simpan_Lokasi.py` | API | `simpan_tracking_location` | Aktif | 21 Jan 2026 | Menyimpan Tracking Location by Check Harga |
| `lain/Auto_Produksi.py` | DocType Event | POS Invoice, After Submit | Dimatikan | 10 Jan 2026 | Cara paling lama: produksi langsung saat POS Invoice disubmit |

## Alur penjualan kasir (Siklus Kasir)

Transaksi kasir yang berisi barang ber-BOM mendapat **kartu dapur** di Kitchen Monitor HPYSync (hanya info, tanpa Material Request) dan POS Invoice-nya ditandai `tunggu_dapur`. POS seperti itu tidak disentuh sampai dapur menekan Selesai (HPYSync mengisi `dapur_selesai` dan `dapur_selesai_pada`). Transaksi tanpa barang ber-BOM tidak punya kartu dan diproses di menit 10 dan 40. Fitur ini dihidupkan lewat setting HPYSync `kasir_tunggu_dapur` (1 = menyala).

Satu script menjalankan dua langkah berurutan:

1. **Produksi.** Tiap baris POS Invoice yang punya BOM aktif dan belum diproduksi dibuatkan Work Order, Transfer, dan Manufacture, lalu langsung diselesaikan. Satu Work Order adalah satu transaksi database: kalau gagal, dibatalkan utuh dan dicoba lagi di siklus berikutnya.
2. **Potong stok barang jadi.** POS Invoice dikonsolidasi per pelanggan menjadi Sales Invoice, hanya kalau semua produksinya sudah Completed. Yang belum selesai ditahan. Tidak ada konsolidasi paksa.

Kegagalan dicatat sebagai komentar di POS Invoice yang bersangkutan, berawalan `[SIKLUS KASIR]`.

### Aturan yang tidak boleh dilanggar

- **Jam posting dokumen produksi harus detik utuh.** Jalur kasir memakai jam transaksi kasir (tanpa kartu) atau jam pemrosesan yang dipotong ke detik (berkartu dapur); jalur permintaan dapur memberi tiap Work Order detiknya sendiri. Jangan memakai jam "sekarang" (berpecahan detik) untuk banyak dokumen produksi sekaligus: hitung ulang stok malam versi 13.20.1 salah hitung bila dalam satu detik ada baris gudang WIP dengan pecahan detik berbeda, dan saldo berjalan Stock Ledger menjadi minus (kejadian 20 November 2026).
- **Produksi harus selesai sebelum konsolidasi.** Dulu keduanya dijadwalkan terpisah dan konsolidasi bisa mendahului produksi, sehingga barang jadi ditambal lalu produksinya menyusul (stok dobel). Karena itu keduanya sekarang satu script.
- **Hanya satu siklus boleh jalan.** Script memakai kunci database (`GET_LOCK`) yang namanya memuat nama database, karena situs test dan produksi berada di satu server MariaDB.
- **Batasan lingkungan Server Script:** `.format()`, `.strftime()`, `frappe.new_doc`, dan `import` tidak diizinkan. Script terjadwal yang gagal tidak meninggalkan catatan galat, jadi uji ekspresi baru lewat Server Script jenis API sementara.

## Jadwal server yang terkait (crontab pengguna `sinona`)

```
*/30 * * * *  php artisan delivery-notes:retry-draft
20,50 * * * * php artisan stock:sync-erp
0 10 * * *    php artisan customers:reconcile-erp
*/5 * * * *   php artisan kasir:kirim-selesai
```

- `stock:sync-erp` menimpa stok HPYSync dengan saldo HPYERP. Sejak 24 November 2026 jalan di menit 20 dan 50 (sebelumnya tiap jam di menit 00) supaya selalu sesudah Siklus Kasir (menit 10 dan 40).
- `kasir:kirim-selesai` mengirim ulang tanda Selesai dapur yang belum sampai di HPYERP.
- Siklus Kasir sengaja tidak jalan di menit 00 dan 30, karena di menit itu `delivery-notes:retry-draft` mencoba ulang pengiriman backoffice.
- `routes/console.php` di repo ini masih menulis `stock:sync-erp` tiap jam. Di server Sinona baris itu tidak dipakai, karena `schedule:run` tidak ada di crontab; yang berlaku adalah crontab di atas.

## Memasang di situs HPYERP lain

- Nama akun selisih di kedua script auto adjust berbeda per situs (`5110.022 - Penyesuaian Auto Submit - <abbr>`; di situs test namanya memakai kata "dari").
- Nama gudang dibentuk dari singkatan perusahaan: `Stores - <abbr>` dan `Work In Progress - <abbr>`.
- Perlu custom field `wo_no` di POS Invoice Item dan Material Request Item, serta `tunggu_dapur` (Check), `dapur_selesai` (Check), dan `dapur_selesai_pada` (Datetime) di POS Invoice dengan Allow on Submit.
- `CUTOFF` di dalam script adalah tanggal mulai berlakunya alur otomatis di Sinona (16 Oktober 2026); sesuaikan untuk situs baru.

## Mematikan kartu dapur kasir

Setel `kasir_tunggu_dapur` = 0 di HPYSync. Hanya berlaku untuk transaksi baru; kartu yang sudah ada tetap harus di-Selesai-kan. Jangan memasang kembali Siklus Kasir versi sebelumnya selagi masih ada POS `tunggu_dapur` yang belum Selesai, karena versi itu langsung memprosesnya.

## Mengembalikan cara lama

Matikan `Siklus Kasir`, hidupkan lagi `Auto Produksi Scheduler` dan `Auto Consolidate POS`, lalu kembalikan baris `stock:sync-erp` di crontab ke `0 * * * *`.

## Riwayat

- **24 Nov 2026 23:31** — Kartu dapur kasir: `Siklus Kasir` menunggu tanda Selesai dapur, konsolidasi paksa 3 jam dihapus, cron `kasir:kirim-selesai` ditambah.
- **24 Nov 2026** — Tujuh script lain ditambahkan ke folder `lain/` supaya semua Server Script Sinona ada di repo.
- **24 Nov 2026** — `Siklus Kasir` dipasang; `Auto Produksi Scheduler` dan `Auto Consolidate POS` dimatikan; `stock:sync-erp` digeser ke menit 20 dan 50.
- **21 Nov 2026** — `Auto Produksi Material Request`: tiap Work Order diberi jam posting di detik utuh yang berbeda. Produksi kasir digerbang jam 20.00 dan konsolidasi jam 21.00 (dicabut 24 Nov karena stok HPYSync tidak update di siang hari).
- **17 Nov 2026** — `Auto Plug Transfer Manufacture`: memakai saldo pada jam posting, bukan saldo saat ini.
