# ============================================================
# Server Script: "Auto Consolidate POS"
# Script Type      : Scheduler Event
# Event Frequency  : Hourly  (versi Frappe ini belum ada opsi Cron) + GERBANG JAM di bawah:
#                    script dipanggil tiap jam, tapi HANYA bekerja pada jam RUN_HOUR (21.00 WIB).
# Disabled         : 0
# ============================================================
# OPSI 1 (run-date): konsolidasi POS Invoice belum ter-merge, DIKELOMPOKKAN per CUSTOMER,
# memakai posting_date = HARI RUN (frappe.utils.today()) -> cek stok "sekarang" yang tersedia,
# andal lolos. Untuk operasi harian (run 1x/hari), run-date = hari jual; selisih tanggal hanya
# untuk backlog. Per-customer try/except + commit/rollback. safe_exec: f-string, get_doc, no import.

# GERBANG JAM (21 Nov 2026, permintaan user): konsolidasi 1x sehari jam 21.00 WIB saja,
# (digeser dari 20.00 ke 21.00 pada 21 Nov sore: produksi penjualan kasir kini dibuat jam 20.00
#  oleh "Auto Produksi Scheduler", dan harus SELESAI dulu sebelum stok FG dipotong di sini)
# bukan tiap jam. Pada jam lain script langsung selesai tanpa melakukan apa-apa.
# Untuk kembali ke tiap jam: set RUN_HOUR = None.
RUN_HOUR = 21
jam_sekarang = frappe.utils.cint(frappe.utils.nowtime().split(":")[0])

if RUN_HOUR is None or jam_sekarang == RUN_HOUR:
    CUTOFF = "2026-10-16"   # ikut go-live auto stock entry (16 Okt); backlog < 16 Okt ditangani terpisah
    CHUNK = 100
    RUN_DATE = frappe.utils.today()

    rows = frappe.db.sql("""
        SELECT name, customer, company
        FROM `tabPOS Invoice`
        WHERE docstatus = 1
          AND IFNULL(consolidated_invoice, '') = ''
          AND status != 'Consolidated'
          AND posting_date >= %s
        ORDER BY customer, posting_date, name
    """, CUTOFF, as_dict=True)

    groups = {}
    for r in rows:
        key = (r["customer"], r["company"])
        groups.setdefault(key, []).append(r["name"])

    created = []
    failed = []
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
                created.append(ml.name)
            except Exception as e:
                frappe.db.rollback()
                note = f"[AUTO CONSOLIDATE GAGAL {RUN_DATE}] {customer}: {str(e)[:400]}"
                # catat alasan kegagalan sebagai komen di tiap POS Invoice di grup ini
                for inv in chunk:
                    try:
                        frappe.get_doc("POS Invoice", inv).add_comment("Comment", note)
                    except Exception:
                        pass
                frappe.db.commit()
                failed.append(f"{customer}: {str(e)[:150]}")
                frappe.log_error(str(e)[:1000], f"Auto Consolidate POS GAGAL {customer}")

    if created or failed:
        frappe.log_error(f"created={created} | failed={failed}", "Auto Consolidate POS")
