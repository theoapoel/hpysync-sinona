# ============================================================
# Server Script #4: "Auto Plug FG Consolidate"
# Script Type      : DocType Event
# Reference Doctype : Sales Invoice
# DocType Event     : Before Validate   (ERPNext cek stok di validate; before_submit terlambat)
# Disabled          : 0
# ============================================================
# Saat Sales Invoice KONSOLIDASI (is_consolidated) divalidasi tapi FG kurang di gudang,
# tambal kekurangan dgn Material Receipt (valuation SLE terakhir), difference 5110.022,
# dengan KETERANGAN di remarks + comment. Supaya konsolidasi POS tidak pernah gagal.
# safe_exec: f-string, frappe.get_doc({...}), no import/new_doc.
#
# PROD account: "5110.022 - Penyesuaian Auto Submit - NGA"
# TEST account: "5110.022 - Penyesuaian dari Auto Submit - SNA"  (ada 'dari')

DIFF_ACCOUNT = "5110.022 - Penyesuaian Auto Submit - NGA"

if doc.get("is_consolidated") and doc.get("update_stock") and not doc.get("is_return"):

    abbr = frappe.db.get_value("Company", doc.company, "abbr")
    cost_center = "Main - " + abbr

    # kebutuhan FG per (item, gudang) dari baris SI konsolidasi
    need = {}
    for it in doc.items:
        wh = it.warehouse
        if not wh:
            continue
        key = (it.item_code, wh)
        qty = it.stock_qty or it.qty
        need[key] = need.get(key, 0) + (qty or 0)

    for key, req in need.items():
        item_code = key[0]
        wh = key[1]

        if not frappe.db.get_value("Item", item_code, "is_stock_item"):
            continue

        avail = frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": wh}, "actual_qty") or 0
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
            frappe.throw(f"Auto-plug FG GAGAL: valuation_rate untuk {item_code} tidak ditemukan di SLE manapun.")

        note = (f"AUTO-PLUG FG untuk konsolidasi POS (SI {doc.name}, customer {doc.customer}). "
                f"Item {item_code}: butuh {req}, tersedia {avail}, ditambal {short} @ {rate} ke {wh}. "
                f"Alasan: stok FG kurang saat konsolidasi. Difference account {DIFF_ACCOUNT}.")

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
        # v2 (2026-11-06): keyword args. v1 log_error(note, judul) -> teks panjang jadi judul (maks 140)
        # -> CharacterLengthExceededError -> konsolidasi POS gagal tiap kali plug FG terjadi.
        frappe.log_error(title="Auto Plug FG Consolidate", message=note)
