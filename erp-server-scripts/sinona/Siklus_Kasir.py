# ============================================================
# Server Script: "Siklus Kasir"
# Script Type      : Scheduler Event
# Event Frequency  : All   (dipanggil tiap tick scheduler ±4 menit; gerbang menit di bawah
#                           membuatnya hanya BEKERJA sekali tiap SELANG_MENIT)
# Disabled         : 0
# ============================================================
# Menggantikan DUA script lama untuk PENJUALAN KASIR:
#   - "Auto Produksi Scheduler"  (buat WO + 2 Stock Entry Draft dari POS Invoice)
#   - "Auto Consolidate POS"     (konsolidasi POS Invoice -> Sales Invoice, potong stok FG)
# Dulu keduanya dijadwalkan terpisah sehingga konsolidasi bisa MENDAHULUI produksi
# (FG ditambal auto adjust lalu produksinya menyusul = stok dobel). Di sini urutannya
# TERKUNCI dalam satu script:
#   LANGKAH 1  Produksi : tiap baris POS ber-BOM yang belum diproduksi -> WO, Transfer, Manufacture,
#                         langsung DISELESAIKAN (submit). Satu WO = satu transaksi DB (commit/rollback).
#   LANGKAH 2  Potong stok FG : konsolidasi HANYA POS Invoice yang semua produksinya sudah Completed.
#                         Yang belum selesai DITAHAN ke siklus berikutnya. TIDAK ADA konsolidasi paksa.
#
# KARTU DAPUR (24 Nov 2026): POS Invoice dari kasir yang berisi barang ber-BOM diberi tanda
# `tunggu_dapur` oleh HPYSync. POS seperti itu TIDAK disentuh sama sekali sampai dapur menekan
# "Selesai" di Kitchen Monitor (HPYSync mengisi `dapur_selesai`). Sesudah itu diproduksi lalu
# langsung dikonsolidasi pada tick berikutnya (tidak menunggu menit :10/:40). POS tanpa tanda
# (tanpa barang ber-BOM) diproses seperti biasa pada menit :10/:40.
#
# ATURAN WAJIB (penyebab Stock Ledger minus 20 Nov 2026): jam posting dokumen produksi HARUS
# DETIK UTUH: jam transaksi kasir untuk POS tanpa kartu, jam pemrosesan (dipotong ke detik) untuk POS
# berkartu dapur. JANGAN pernah memakai jam berpecahan detik (nowtime) untuk dokumen produksi: hitung ulang malam versi 13.20.1 salah hitung bila dalam satu
# detik ada baris WIP dengan pecahan detik berbeda.
#
# Tidak tersentuh: permintaan dapur ("Auto Produksi Material Request" + "Auto Complete Produksi").
# safe_exec: f-string (bukan .format), frappe.get_doc (bukan new_doc), tanpa .strftime(), tanpa import.

SELANG_MENIT = 30        # jarak antar siklus (menit). 60 = sejam sekali.
MENIT_MULAI = 10         # siklus pada menit :10 dan :40 -> tidak bersamaan dengan coba-ulang
                         # pengiriman backoffice HPYSync (menit :00 dan :30)
LEBAR_JENDELA = 4        # = jarak tick scheduler; tepat satu tick jatuh di tiap jendela
CUTOFF = "2026-10-16"    # sama dengan script lama (go-live auto stock entry)
BATAS_DETIK_PRODUKSI = 150   # langkah 1 berhenti membuat WO baru setelah sekian detik; sisanya siklus berikut
MENIT_HINDAR = (29, 0, 1)    # menit (mod 30) yang dihindari jalur kartu dapur: coba-ulang pengiriman
                             # backoffice HPYSync jalan tepat :00 dan :30
CHUNK = 100
# Nama kunci memuat nama database: sinona-test dan sinona-new berada di SATU server MariaDB,
# dan kunci GET_LOCK berlaku se-server. Tanpa ini siklus test bisa membuat siklus produksi terlewat.
KUNCI = "siklus_kasir_" + str(frappe.db.sql("SELECT DATABASE()")[0][0])

now_dt = frappe.utils.now_datetime()
jam_str = str(now_dt)[11:19]
menit_hari = frappe.utils.cint(jam_str[0:2]) * 60 + frappe.utils.cint(jam_str[3:5])
dalam_jendela = ((menit_hari - MENIT_MULAI) % SELANG_MENIT) < LEBAR_JENDELA

jalur_dapur = dalam_jendela or ((menit_hari % 30) not in MENIT_HINDAR)

# jalur biasa (POS tanpa kartu dapur) hanya pada jendela :10/:40; POS ber-`dapur_selesai` tiap tick
if dalam_jendela:
    SYARAT_POS = "(IFNULL({t}.tunggu_dapur, 0) = 0 OR IFNULL({t}.dapur_selesai, 0) = 1)"
else:
    SYARAT_POS = "(IFNULL({t}.tunggu_dapur, 0) = 1 AND IFNULL({t}.dapur_selesai, 0) = 1)"

ada_kerja = False
if dalam_jendela or jalur_dapur:
    ada_kerja = bool(frappe.db.sql(
        "SELECT p.name FROM `tabPOS Invoice` p WHERE p.docstatus = 1 AND IFNULL(p.consolidated_invoice, '') = '' "
        "AND p.status != 'Consolidated' AND p.posting_date >= %s AND " + SYARAT_POS.replace("{t}", "p") + " LIMIT 1", CUTOFF))

if ada_kerja:
    # Kunci: hanya satu siklus boleh berjalan. Kunci lepas sendiri kalau proses mati.
    dapat_kunci = frappe.db.sql("SELECT GET_LOCK(%s, 0)", KUNCI)[0][0]

    if dapat_kunci == 1:
        diproduksi = []
        gagal_produksi = []
        dikonsolidasi = []
        gagal_konsolidasi = []
        ditahan = []
        RUN_DATE = frappe.utils.today()

        # =====================================================================
        # LANGKAH 1 — PRODUKSI (buat + selesaikan)
        # =====================================================================
        baris = frappe.db.sql("""
            SELECT
                a.name AS pos_name, a.posting_date, a.posting_time,
                b.name AS pos_item, b.item_code, b.qty, b.warehouse,
                a.company, e.abbr, IFNULL(a.tunggu_dapur, 0) AS tunggu_dapur
            FROM `tabPOS Invoice` a
            INNER JOIN `tabPOS Invoice Item` b ON a.name = b.parent
            INNER JOIN `tabItem` d ON d.item_code = b.item_code
            INNER JOIN `tabCompany` e ON e.name = a.company
            WHERE a.docstatus = 1
              AND a.posting_date >= %s
              AND IFNULL(a.consolidated_invoice, '') = ''
              AND a.status != 'Consolidated'
              AND """ + SYARAT_POS.replace("{t}", "a") + """
              AND IFNULL(b.wo_no, '') = ''
              AND b.qty > 0
              AND d.is_stock_item = 1
              AND EXISTS (SELECT 1 FROM `tabBOM` f WHERE f.item = b.item_code AND f.is_active = 1)
            ORDER BY a.posting_date, a.posting_time, a.name, b.idx
        """, CUTOFF, as_dict=True)

        for row in baris:
            if frappe.utils.time_diff_in_seconds(frappe.utils.now_datetime(), now_dt) > BATAS_DETIK_PRODUKSI:
                break
            try:
                bom = frappe.db.get_value("BOM", {"item": row.item_code, "is_active": 1}, "name")
                # DETIK UTUH (lihat ATURAN WAJIB di atas)
                if row.tunggu_dapur:
                    # dapur bisa menekan Selesai lama sesudah transaksi: pakai saat ini, bukan jam
                    # kasir, supaya produksi tidak bertanggal mundur
                    sekarang = str(frappe.utils.now_datetime())
                    tgl_pos = sekarang[0:10]
                    jam_pos = sekarang[11:19]
                else:
                    tgl_pos = row.posting_date
                    jam_pos = str(row.posting_time).split(".")[0]
                gudang_sumber = "Stores - " + row.abbr
                gudang_wip = "Work In Progress - " + row.abbr

                wo = frappe.get_doc({
                    "doctype": "Work Order",
                    "production_item": row.item_code,
                    "bom_no": bom,
                    "qty": row.qty,
                    "company": row.company,
                    "use_multi_level_bom": 0,
                    "planned_start_date": tgl_pos,
                    "fg_warehouse": row.warehouse,
                    "wip_warehouse": gudang_wip,
                    "source_warehouse": gudang_sumber
                })
                wo.insert(ignore_permissions=True)
                wo.submit()

                frappe.db.set_value("POS Invoice Item", row.pos_item, "wo_no", wo.name)

                bom_items = frappe.get_all("BOM Item", filters={"parent": bom}, fields=["item_code", "qty"])

                se_transfer = frappe.get_doc({
                    "doctype": "Stock Entry",
                    "purpose": "Material Transfer for Manufacture",
                    "stock_entry_type": "Material Transfer for Manufacture",
                    "company": row.company,
                    "work_order": wo.name,
                    "from_bom": 1,
                    "set_posting_time": 1,
                    "posting_date": tgl_pos,
                    "posting_time": jam_pos,
                    "bom_no": bom,
                    "from_warehouse": gudang_sumber,
                    "to_warehouse": gudang_wip
                })
                for bi in bom_items:
                    se_transfer.append("items", {
                        "item_code": bi.item_code,
                        "qty": bi.qty * row.qty,
                        "s_warehouse": gudang_sumber,
                        "t_warehouse": gudang_wip
                    })
                se_transfer.insert(ignore_permissions=True)
                se_transfer.submit()

                se_manufacture = frappe.get_doc({
                    "doctype": "Stock Entry",
                    "purpose": "Manufacture",
                    "stock_entry_type": "Manufacture",
                    "company": row.company,
                    "work_order": wo.name,
                    "from_bom": 1,
                    "set_posting_time": 1,
                    "posting_date": tgl_pos,
                    "posting_time": jam_pos,
                    "bom_no": bom,
                    "from_warehouse": gudang_wip,
                    "fg_completed_qty": row.qty,
                    "to_warehouse": row.warehouse
                })
                for bi in bom_items:
                    se_manufacture.append("items", {
                        "item_code": bi.item_code,
                        "qty": bi.qty * row.qty,
                        "s_warehouse": gudang_wip,
                        "is_finished_item": 0
                    })
                se_manufacture.append("items", {
                    "item_code": row.item_code,
                    "qty": row.qty,
                    "t_warehouse": row.warehouse,
                    "is_finished_item": 1
                })
                se_manufacture.fg_completed_qty = row.qty
                se_manufacture.for_quantity = row.qty
                se_manufacture.use_multi_level_bom = 1
                se_manufacture.insert(ignore_permissions=True)
                se_manufacture.submit()

                frappe.db.commit()
                diproduksi.append(f"{row.pos_name}/{row.item_code}={wo.name}")
            except Exception as e:
                frappe.db.rollback()
                gagal_produksi.append(f"{row.pos_name}/{row.item_code}: {str(e)[:150]}")
                # catat sekali saja di POS Invoice supaya terlihat tanpa Error Log
                tanda = f"[SIKLUS KASIR] Produksi {row.item_code} GAGAL"
                try:
                    sudah = frappe.db.sql(
                        "SELECT name FROM `tabComment` WHERE reference_doctype = 'POS Invoice' AND reference_name = %s AND content LIKE %s LIMIT 1",
                        (row.pos_name, "%" + tanda + "%"))
                    if not sudah:
                        frappe.get_doc("POS Invoice", row.pos_name).add_comment(
                            "Comment", f"{tanda} ({RUN_DATE} {jam_str}): {str(e)[:400]}. Dicoba lagi tiap siklus; potong stok ditahan.")
                        frappe.db.commit()
                except Exception:
                    frappe.db.rollback()

        # =====================================================================
        # LANGKAH 2 — POTONG STOK FG (konsolidasi) hanya yang produksinya sudah selesai
        # =====================================================================
        calon = frappe.db.sql("""
            SELECT
                p.name, p.customer, p.company,
                (SELECT COUNT(*)
                   FROM `tabPOS Invoice Item` i
                   INNER JOIN `tabItem` d ON d.item_code = i.item_code
                   LEFT JOIN `tabWork Order` w ON w.name = i.wo_no
                  WHERE i.parent = p.name
                    AND i.qty > 0
                    AND d.is_stock_item = 1
                    AND EXISTS (SELECT 1 FROM `tabBOM` f WHERE f.item = i.item_code AND f.is_active = 1)
                    AND (IFNULL(i.wo_no, '') = '' OR IFNULL(w.status, '') != 'Completed')
                ) AS belum
            FROM `tabPOS Invoice` p
            WHERE p.docstatus = 1
              AND IFNULL(p.consolidated_invoice, '') = ''
              AND p.status != 'Consolidated'
              AND p.posting_date >= %s
              AND """ + SYARAT_POS.replace("{t}", "p") + """
            ORDER BY p.customer, p.posting_date, p.name
        """, CUTOFF, as_dict=True)

        groups = {}
        for r in calon:
            if r["belum"]:
                ditahan.append(r["name"])
                continue
            key = (r["customer"], r["company"])
            groups.setdefault(key, []).append(r["name"])

        for key, invoices in groups.items():
            customer = key[0]
            company = key[1]
            for i in range(0, len(invoices), CHUNK):
                chunk = invoices[i:i + CHUNK]
                try:
                    ml = frappe.get_doc({
                        "doctype": "POS Invoice Merge Log",
                        "posting_date": RUN_DATE,
                        "customer": customer,
                        "company": company,
                        "pos_invoices": [{"pos_invoice": inv} for inv in chunk],
                    })
                    ml.insert(ignore_permissions=True)
                    ml.submit()
                    frappe.db.commit()
                    dikonsolidasi.append(ml.name)
                except Exception as e:
                    frappe.db.rollback()
                    note = f"[SIKLUS KASIR] Konsolidasi GAGAL {RUN_DATE} {jam_str} ({customer}): {str(e)[:400]}"
                    for inv in chunk:
                        try:
                            frappe.get_doc("POS Invoice", inv).add_comment("Comment", note)
                        except Exception:
                            pass
                    frappe.db.commit()
                    gagal_konsolidasi.append(f"{customer}: {str(e)[:150]}")

        frappe.db.sql("SELECT RELEASE_LOCK(%s)", KUNCI)

        if diproduksi or gagal_produksi or dikonsolidasi or gagal_konsolidasi or ditahan:
            try:
                frappe.log_error(
                    f"diproduksi={diproduksi}\ngagal_produksi={gagal_produksi}\ndikonsolidasi={dikonsolidasi}\n"
                    f"gagal_konsolidasi={gagal_konsolidasi}\nditahan={ditahan}",
                    "Siklus Kasir")
                frappe.db.commit()
            except Exception:
                frappe.db.rollback()

# =====================================================================
# LANGKAH 3 — JURNAL DISKON KASIR (26 Nov 2026)
# =====================================================================
# Penggabungan POS (versi 13.20.1) membuang diskon: harga barang diganti harga setelah diskon dan
# diskon di-nol-kan, sehingga penjualan tercatat BERSIH. Langkah ini memindahkan diskon itu: tiap
# Sales Invoice gabungan yang POS-nya berdiskon diberi SATU Journal Entry
#     Debit  AKUN_DISKON                 = total diskon
#     Kredit akun penjualan tiap barang  = bagian diskon barang itu
# sehingga penjualan tercatat KOTOR dan diskon terpisah. Total faktur, pembayaran dan stok tidak berubah.
# Besar diskon = jumlah (amount - net_amount) baris POS = persis yang hilang dari akun penjualan.
# Penanda: user_remark = "[DISKON KASIR] <nama Sales Invoice>" (satu jurnal per faktur, tidak dobel).
# Faktur gabungan dibatalkan -> jurnalnya ikut dibatalkan pada siklus berikut.
# POS berdiskon dengan pajak "termasuk harga" dilewati (net_amount-nya tidak murni diskon) + catatan.
AKUN_DISKON = "5110.014 - Biaya Diskon Penjualan - SNA"
DISKON_MULAI = "2026-11-26"   # hanya Sales Invoice gabungan bertanggal mulai tanggal ini
TANDA_DISKON = "[DISKON KASIR] "

if (ada_kerja or dalam_jendela) and frappe.db.exists("Account", AKUN_DISKON):
    if frappe.db.sql("SELECT GET_LOCK(%s, 0)", KUNCI)[0][0] == 1:
        jurnal_dibuat = []
        jurnal_batal = []
        jurnal_gagal = []
        pos_pajak_termasuk = """EXISTS (SELECT 1 FROM `tabSales Taxes and Charges` t
                                 WHERE t.parent = p.name AND t.parenttype = 'POS Invoice' AND t.included_in_print_rate = 1)"""

        # (a) faktur gabungan yang dibatalkan -> batalkan jurnal diskonnya
        for j in frappe.db.sql("""
            SELECT je.name, s.name AS si
            FROM `tabJournal Entry` je
            INNER JOIN `tabSales Invoice` s ON CONCAT(%s, s.name) = je.user_remark
            WHERE je.docstatus = 1 AND je.user_remark LIKE %s AND s.docstatus = 2
        """, (TANDA_DISKON, TANDA_DISKON + "%"), as_dict=True):
            try:
                frappe.get_doc("Journal Entry", j.name).cancel()
                frappe.db.commit()
                jurnal_batal.append(f"{j.name} ({j.si})")
            except Exception as e:
                frappe.db.rollback()
                jurnal_gagal.append(f"batal {j.name}: {str(e)[:150]}")

        # (b) faktur gabungan berdiskon yang belum punya jurnal
        calon_si = frappe.db.sql("""
            SELECT DISTINCT s.name
            FROM `tabSales Invoice` s
            INNER JOIN `tabPOS Invoice` p ON p.consolidated_invoice = s.name AND p.docstatus = 1
            WHERE s.docstatus = 1
              AND s.posting_date >= %s
              AND p.base_discount_amount <> 0
              AND NOT EXISTS (SELECT 1 FROM `tabJournal Entry` je
                               WHERE je.docstatus = 1 AND je.user_remark = CONCAT(%s, s.name))
              AND NOT EXISTS (SELECT 1 FROM `tabComment` k WHERE k.reference_doctype = 'Sales Invoice'
                               AND k.reference_name = s.name AND k.content LIKE '%%[SIKLUS KASIR] Jurnal diskon DILEWATI%%')
            ORDER BY s.name
            LIMIT 100
        """, (DISKON_MULAI, TANDA_DISKON))

        for c in calon_si:
            si = c[0]
            try:
                info = frappe.db.get_value("Sales Invoice", si, ["company", "posting_date"], as_dict=True)
                if frappe.db.sql("SELECT p.name FROM `tabPOS Invoice` p WHERE p.consolidated_invoice = %s AND p.docstatus = 1 "
                                 "AND p.base_discount_amount <> 0 AND " + pos_pajak_termasuk + " LIMIT 1", si):
                    # dilewati selamanya: beri catatan sekali
                    tanda = "[SIKLUS KASIR] Jurnal diskon DILEWATI"
                    if not frappe.db.sql(
                            "SELECT name FROM `tabComment` WHERE reference_doctype = 'Sales Invoice' AND reference_name = %s AND content LIKE %s LIMIT 1",
                            (si, "%" + tanda + "%")):
                        frappe.get_doc("Sales Invoice", si).add_comment(
                            "Comment", f"{tanda}: ada POS berdiskon dengan pajak termasuk harga; diskon faktur ini tetap memotong akun penjualan.")
                        frappe.db.commit()
                    continue

                lines = frappe.db.sql("""
                    SELECT i.income_account, i.cost_center, SUM(i.base_amount - i.base_net_amount) AS diskon
                    FROM `tabPOS Invoice` p
                    INNER JOIN `tabPOS Invoice Item` i ON i.parent = p.name
                    WHERE p.consolidated_invoice = %s AND p.docstatus = 1 AND p.base_discount_amount <> 0
                    GROUP BY i.income_account, i.cost_center
                    ORDER BY i.income_account, i.cost_center
                """, si, as_dict=True)

                accounts = []
                total = 0
                for r in lines:
                    amt = frappe.utils.flt(r.diskon, 2)
                    if amt == 0:
                        continue
                    total = total + amt
                    if amt > 0:
                        accounts.append({"account": r.income_account, "cost_center": r.cost_center,
                                         "debit_in_account_currency": 0, "credit_in_account_currency": amt})
                    else:
                        accounts.append({"account": r.income_account, "cost_center": r.cost_center,
                                         "debit_in_account_currency": -amt, "credit_in_account_currency": 0})
                total = frappe.utils.flt(total, 2)
                if total == 0:
                    continue
                cc = (lines[0].cost_center if lines else None) or frappe.db.get_value("Company", info.company, "cost_center")
                if total > 0:
                    accounts.insert(0, {"account": AKUN_DISKON, "cost_center": cc,
                                        "debit_in_account_currency": total, "credit_in_account_currency": 0})
                else:
                    accounts.insert(0, {"account": AKUN_DISKON, "cost_center": cc,
                                        "debit_in_account_currency": 0, "credit_in_account_currency": -total})
                je = frappe.get_doc({
                    "doctype": "Journal Entry",
                    "voucher_type": "Journal Entry",
                    "company": info.company,
                    "posting_date": info.posting_date,
                    "title": f"Diskon Kasir {si}",
                    "user_remark": TANDA_DISKON + si,
                    "accounts": accounts,
                })
                je.insert(ignore_permissions=True)
                je.submit()
                frappe.db.commit()
                jurnal_dibuat.append(f"{je.name} ({si} {total})")
            except Exception as e:
                frappe.db.rollback()
                jurnal_gagal.append(f"{si}: {str(e)[:150]}")
                tanda = "[SIKLUS KASIR] Jurnal diskon GAGAL"
                try:
                    if not frappe.db.sql(
                            "SELECT name FROM `tabComment` WHERE reference_doctype = 'Sales Invoice' AND reference_name = %s AND content LIKE %s LIMIT 1",
                            (si, "%" + tanda + "%")):
                        frappe.get_doc("Sales Invoice", si).add_comment(
                            "Comment", f"{tanda} ({jam_str}): {str(e)[:400]}. Dicoba lagi tiap siklus.")
                        frappe.db.commit()
                except Exception:
                    frappe.db.rollback()

        frappe.db.sql("SELECT RELEASE_LOCK(%s)", KUNCI)

        if jurnal_dibuat or jurnal_batal or jurnal_gagal:
            try:
                frappe.log_error(
                    f"jurnal_dibuat={jurnal_dibuat}\njurnal_batal={jurnal_batal}\njurnal_gagal={jurnal_gagal}",
                    "Siklus Kasir - Jurnal Diskon")
                frappe.db.commit()
            except Exception:
                frappe.db.rollback()
