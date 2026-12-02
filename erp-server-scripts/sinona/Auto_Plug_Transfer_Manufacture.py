# ============================================================
# Server Script: "Auto Plug Transfer Manufacture"
# Script Type        : DocType Event
# Reference Doctype   : Stock Entry
# DocType Event       : Before Validate   <-- WAJIB (bukan Before Submit; ERPNext cek stok di validate)
# Disabled            : 0
# ============================================================
# Saat SE "Material Transfer for Manufacture" (Stores->WIP) dari auto-produksi divalidasi
# tapi komponen di Stores KURANG, tambal selisihnya dengan Material Receipt:
#   - valuation = valuation_rate terakhir dari SLE (cari mundur sampai dapat > 0)
#   - difference account = 5110.022 - Penyesuaian Auto Submit - SNA
#   - penjelasan di remarks + comment
# Negative stock tetap OFF. PLUG saja (tidak submit WO/SE lain).
# CATATAN safe_exec: DILARANG .format() -> pakai f-string. frappe.db.sql SELECT OK.
#
# >>> UNTUK PRODUKSI (sinona-new): nama akun = "5110.022 - Penyesuaian Auto Submit - SNA"
# >>> Di sinona-test namanya "5110.022 - Penyesuaian dari Auto Submit - SNA" (ada kata 'dari').

DIFF_ACCOUNT = "5110.022 - Penyesuaian Auto Submit - SNA"

if doc.purpose == "Material Transfer for Manufacture" and doc.get("work_order"):

    abbr = frappe.db.get_value("Company", doc.company, "abbr")
    cost_center = "Main - " + abbr

    # agregasi kebutuhan per (item, gudang sumber)
    need = {}
    for it in doc.items:
        if not it.s_warehouse:
            continue
        key = (it.item_code, it.s_warehouse)
        qty = it.transfer_qty or it.qty
        need[key] = need.get(key, 0) + (qty or 0)

    for key, req in need.items():
        item_code = key[0]
        wh = key[1]

        if not frappe.db.get_value("Item", item_code, "is_stock_item"):
            continue

        # PATCH 17 Nov 2026: gunakan saldo SLE at posting_time, BUKAN Bin.actual_qty
        # (Bin = saldo now; dipakai sebelumnya menyebabkan race dgn scheduler
        # Auto Complete Produksi yang bikin Manufacture+ belakangan di detik yang sama,
        # sehingga Auto Plug kira avail cukup padahal pada posting_time yang sedang
        # di-validate saldo real masih kurang → 467 baris SLE pernah minus 16 Okt–15 Nov 2026)
        rows_avail = frappe.db.sql(
            """
            SELECT qty_after_transaction
            FROM `tabStock Ledger Entry`
            WHERE item_code = %s
              AND warehouse = %s
              AND is_cancelled = 0
              AND (posting_date < %s
                   OR (posting_date = %s AND posting_time <= %s))
            ORDER BY posting_date DESC, posting_time DESC, creation DESC
            LIMIT 1
            """,
            (item_code, wh, doc.posting_date, doc.posting_date, doc.posting_time),
        )
        avail = float(rows_avail[0][0]) if rows_avail else 0.0
        short = req - avail
        if short <= 0:
            continue

        rows = frappe.db.sql(
            """
            SELECT valuation_rate
            FROM `tabStock Ledger Entry`
            WHERE item_code = %s
              AND IFNULL(valuation_rate, 0) > 0
              AND is_cancelled = 0
            ORDER BY posting_date DESC, posting_time DESC, creation DESC
            LIMIT 1
            """,
            item_code,
        )
        rate = rows[0][0] if rows else 0
        if not rate:
            frappe.throw(f"Auto-plug GAGAL: valuation_rate untuk {item_code} tidak ditemukan di SLE manapun. Receipt tidak dibuat; proses dihentikan.")

        note = (f"AUTO-PLUG: komponen {item_code} kurang saat Transfer ke WIP "
                f"(SE {doc.name} / WO {doc.work_order}). Butuh {req}, tersedia {avail}, "
                f"ditambal {short} @ {rate} ke {wh}. Difference account {DIFF_ACCOUNT}.")

        receipt = frappe.get_doc({
            "doctype": "Stock Entry",
            "stock_entry_type": "Material Receipt",
            "purpose": "Material Receipt",
            "company": doc.company,
            "set_posting_time": 1,
            "posting_date": doc.posting_date,
            "posting_time": doc.posting_time,
            "remarks": note,
            "items": [{
                "item_code": item_code,
                "qty": short,
                "t_warehouse": wh,
                "basic_rate": rate,
                "allow_zero_valuation_rate": 0,
                "expense_account": DIFF_ACCOUNT,
                "cost_center": cost_center,
            }],
        })
        receipt.insert(ignore_permissions=True)
        receipt.submit()
        receipt.add_comment("Comment", note)
        frappe.log_error(note, "Auto Plug Transfer Manufacture")
