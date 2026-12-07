# Server Script HPYERP — Ngabaso-AK

Salinan Server Script yang berjalan di HPYERP produksi Ngabaso-AK (`ngabaso-ak.hpy.co.id`, Frappe/ERPNext **v15**), diambil langsung dari server pada **7 Desember 2026**.

Seperti folder `sinona/`, script ini **tidak** dipasang dari repo. Tempat aslinya adalah menu *Server Script* di HPYERP; folder ini hanya salinan untuk riwayat. Kalau script di HPYERP diubah, salin ulang ke sini.

## Daftar script

| File | Jenis | Pemicu | Status | Terakhir diubah | Guna |
|---|---|---|---|---|---|
| `POS_Invoice_Owner_Kasir.py` | DocType Event | POS Invoice, Before Insert | Aktif | 7 Des 2026 14:11 | Mempertahankan `owner` = email kasir yang dikirim HPYSync (lihat di bawah) |
| `Auto_Complete_Produksi.py` | Scheduler Event | All | Aktif | 2 Des 2026 16:21 | Menyelesaikan Work Order Draft (submit WO → Transfer → Manufacture); jam posting = jam pengesahan |
| `Auto_Repack_POS_Invoice.py` | DocType Event | POS Invoice, Before Validate | Aktif | 6 Nov 2026 | v3.2: satu Stock Entry Repack per item ber-BOM di gudang kasir (KEDAI); komponen kurang diproduksi bertingkat atau di-plug |
| `Auto_Cancel_Repack_POS_Invoice.py` | DocType Event | POS Invoice, Before Cancel | Aktif | 5 Nov 2026 | Membatalkan Repack dan plug milik POS Invoice yang dibatalkan |
| `Auto_Plug_Transfer_Manufacture.py` | DocType Event | Stock Entry, Before Validate | Aktif | 6 Nov 2026 | Auto adjust bahan (v3, presisi 2 desimal) |
| `Auto_Plug_FG_Consolidate.py` | DocType Event | Sales Invoice, Before Validate | Aktif | 6 Nov 2026 | Auto adjust barang jadi saat konsolidasi |
| `Auto_Consolidate_POS.py` | Scheduler Event | Cron `15,45 * * * *` | Aktif | 6 Nov 2026 | Konsolidasi POS per pelanggan per tanggal (v3) |
| `Auto_Produksi_Material_Request.py` | Scheduler Event | All | Aktif | 6 Nov 2026 | Permintaan dapur → Work Order + Stock Entry Draft (gudang dari BOM) |
| `Auto_Produksi_Scheduler.py` | Scheduler Event | All | **Dimatikan** | 4 Nov 2026 | Cara lama produksi dari penjualan kasir |
| `Scrap_Item.py` | DocType Event | Scrap Item, After Submit | Aktif | 1 Des 2026 | Stock Entry Material Issue dari dokumen Scrap Item |

## Beda penting dengan Sinona (v13)

- **Owner POS Invoice.** HPYSync mengirim `owner` = email kasir di body POST POS Invoice. Frappe v13 (Sinona) mempertahankannya; Frappe v15 menimpa `owner` dengan user API untuk dokumen baru. Akibatnya Laporan Pembayaran (Rekap per Kasir) dan rekonsiliasi tutup shift di HPYSync tidak menemukan kasirnya. `POS_Invoice_Owner_Kasir.py` mengembalikan `owner` dari `frappe.form_dict` bila request datang dari user API dan email itu User aktif. Invoice lama (9 Nov – 6 Des 2026) diperbaiki sekali jalan pada 7 Des 2026 dengan `frappe.db.set_value(..., update_modified=False)`.
- **`frappe.log_error`** di v15 wajib keyword (`title=`, `message=`), judul maks 140 karakter.
- **Mesin produksi** memakai Repack bertingkat (bukan Work Order dari gudang `Stores`). Jangan menyalin script produksi dari `sinona/` ke sini apa adanya.

## Riwayat

- **7 Des 2026** — `POS Invoice Owner Kasir` dipasang; owner invoice lama dibetulkan ke email kasir.
- **2 Des 2026** — `Auto Complete Produksi`: patch jam posting = jam pengesahan (port dari Sinona), CUTOFF ngabaso tetap 2 Nov 2026.
