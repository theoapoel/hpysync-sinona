# ============================================================
# Server Script: "Auto Consolidate POS"
# Script Type      : Scheduler Event
# Disabled         : 0
# ============================================================
# v3 (2026-11-06): POS Invoice yang belum ter-merge DIKELOMPOKKAN per CUSTOMER + TANGGAL POS.
# 1 Merge Log (-> 1 Sales Invoice) per customer per tanggal, diposting di tanggal POS tsb.
# Jam merge log = jam POS terakhir di kelompok (untuk hari ini: jam sekarang).
# ERPNext mengisi tanggal/jam Sales Invoice dari POS TERAKHIR di merge log, dan tanggal credit
# note (retur) dari tanggal merge log. v2 (per customer saja) menumpuk backlog beberapa hari ke
# 1 tanggal; v3 menjaga tiap penjualan di harinya sendiri.
# Kelompok diproses urut tanggal, jadi POS asli sudah terkonsolidasi sebelum returnya di hari
# berikutnya. Per-kelompok try/except + commit/rollback: 1 hari gagal tidak menahan hari lain.
# safe_exec: f-string, get_doc, no import. log_error WAJIB keyword (v15: arg-1 = judul, maks 140).

CUTOFF = "2026-11-02"   # ikut go-live auto stock entry; backlog sebelum tanggal ini ditangani terpisah
CHUNK = 100
TODAY = frappe.utils.today()

rows = frappe.db.sql("""
    SELECT name, customer, company, posting_date,
           TIME_FORMAT(posting_time, '%%H:%%i:%%s') AS ptime
    FROM `tabPOS Invoice`
    WHERE docstatus = 1
      AND IFNULL(consolidated_invoice, '') = ''
      AND status != 'Consolidated'
      AND posting_date >= %s
    ORDER BY customer, posting_date, posting_time, name
""", CUTOFF, as_dict=True)

groups = {}
for r in rows:
    key = (r["customer"], r["company"], str(r["posting_date"]))
    groups.setdefault(key, []).append(r)

created = []
failed = []
for key, invs in groups.items():
    customer = key[0]
    company = key[1]
    pdate = key[2]
    for i in range(0, len(invs), CHUNK):
        chunk = invs[i:i + CHUNK]
        if pdate == TODAY:
            ptime = frappe.utils.nowtime()
        else:
            ptime = chunk[-1]["ptime"] or "23:59:59"
        try:
            ml = frappe.get_doc({
                "doctype": "POS Invoice Merge Log",
                "posting_date": pdate,
                "posting_time": ptime,
                "customer": customer,
                "company": company,
                "pos_invoices": [{"pos_invoice": x["name"]} for x in chunk],
            })
            ml.insert(ignore_permissions=True)
            ml.submit()
            frappe.db.commit()
            created.append(ml.name)
        except Exception as e:
            frappe.db.rollback()
            note = f"[AUTO CONSOLIDATE GAGAL {TODAY}] {customer} tgl POS {pdate}: {str(e)[:400]}"
            # catat alasan kegagalan sebagai komen di tiap POS Invoice di kelompok ini
            for x in chunk:
                try:
                    frappe.get_doc("POS Invoice", x["name"]).add_comment("Comment", note)
                except Exception:
                    pass
            frappe.db.commit()
            failed.append(f"{customer} {pdate}: {str(e)[:150]}")
            frappe.log_error(title=f"Auto Consolidate POS GAGAL {customer} {pdate}"[:140], message=str(e)[:2000])

if created or failed:
    frappe.log_error(title="Auto Consolidate POS", message=f"created={created} | failed={failed}")
