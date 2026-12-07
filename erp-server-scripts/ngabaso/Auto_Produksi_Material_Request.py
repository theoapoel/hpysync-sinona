# ============================================================
# Server Script: "Auto Produksi Material Request"   (v2 - 2026-11-06)
# Script Type      : Scheduler Event
# Event Frequency  : All
# ============================================================
# Material Request (Manufacture, submitted) -> tiap item ber-BOM aktif yang belum punya wo_no
# dibuatkan DRAFT: Work Order + SE "Material Transfer for Manufacture" (gudang sumber -> WIP)
# + SE "Manufacture" (WIP -> gudang item MR). "Auto Complete Produksi" yang men-submit rantai ini.
# Kekurangan komponen ditangani "Auto Plug Transfer Manufacture" saat Transfer DISUBMIT
# (komponen ber-BOM diproduksi via Repack bertingkat, sisanya di-plug).
#
# v2: - gudang sumber = BOM Item.source_warehouse atau gudang item MR (KEDAI). BUKAN "Stores" (kosong).
#     - use_multi_level_bom = 0: baris SE = komponen level-1 BOM, konsisten dgn required items WO.
#     - qty pakai stock_qty; komponen non-stock & qty 0 dilewati; Transfer diberi fg_completed_qty.
#     - MR Stopped/Cancelled tidak diproduksi; BOM harus submitted (EXISTS, tanpa duplikasi baris).
#     - per baris MR: commit / rollback + log -> satu MR gagal tidak memblokir MR lain.
#     - frappe.log_error(title=..., message=...) -> v1 bisa crash (judul > 140 karakter).

rows = frappe.db.sql("""
    SELECT
        a.name AS mr_name,
        COALESCE(b.schedule_date, a.schedule_date, a.transaction_date) AS prod_date,
        a.company,
        e.abbr,
        b.name AS mr_item_name,
        b.item_code,
        b.qty,
        b.stock_qty,
        b.warehouse
    FROM `tabMaterial Request` a
    INNER JOIN `tabMaterial Request Item` b ON a.name = b.parent
    INNER JOIN `tabItem` d ON d.item_code = b.item_code
    INNER JOIN `tabCompany` e ON e.name = a.company
    WHERE a.docstatus = 1
        AND a.material_request_type = 'Manufacture'
        AND a.status NOT IN ('Stopped', 'Cancelled')
        AND IFNULL(b.wo_no, '') = ''
        AND d.is_stock_item = 1
        AND EXISTS (SELECT 1 FROM `tabBOM` f WHERE f.item = b.item_code AND f.is_active = 1 AND f.docstatus = 1)
    ORDER BY a.name, b.idx
""", as_dict=True)

messages = []
since = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-1)

for row in rows:
    try:
        bom = frappe.db.get_value("BOM", {"item": row.item_code, "is_active": 1, "is_default": 1, "docstatus": 1}, "name")
        if not bom:
            bom = frappe.db.get_value("BOM", {"item": row.item_code, "is_active": 1, "docstatus": 1}, "name")
        if not bom:
            continue
        if not row.warehouse:
            messages.append(f"[SKIP] MR {row.mr_name} item {row.item_code}: gudang item MR kosong")
            continue

        bom_qty = frappe.db.get_value("BOM", bom, "quantity") or 1
        qty = row.stock_qty or row.qty
        fg_wh = row.warehouse
        wip = "Work In Progress - " + row.abbr

        comps = []
        for bi in frappe.get_all("BOM Item", filters={"parent": bom, "parenttype": "BOM"},
                                 fields=["item_code", "qty", "stock_qty", "source_warehouse"], order_by="idx asc"):
            if not frappe.db.get_value("Item", bi.item_code, "is_stock_item"):
                continue
            q = ((bi.stock_qty or bi.qty or 0) / bom_qty) * qty
            if q <= 0.000001:
                continue
            comps.append({"item_code": bi.item_code, "qty": q, "src": bi.source_warehouse or fg_wh})
        if not comps:
            messages.append(f"[SKIP] MR {row.mr_name} item {row.item_code}: BOM {bom} tanpa komponen stock")
            continue

        # 1) WORK ORDER (draft)
        wo = frappe.get_doc({
            "doctype": "Work Order",
            "production_item": row.item_code,
            "bom_no": bom,
            "qty": qty,
            "company": row.company,
            "use_multi_level_bom": 0,
            "planned_start_date": row.prod_date,
            "fg_warehouse": fg_wh,
            "wip_warehouse": wip,
            "source_warehouse": fg_wh,
            "material_request": row.mr_name,
            "material_request_item": row.mr_item_name,
        })
        wo.insert(ignore_permissions=True)
        frappe.db.set_value("Material Request Item", row.mr_item_name, "wo_no", wo.name)

        # 2) TRANSFER FOR MANUFACTURE (draft): gudang sumber -> WIP
        tr = frappe.get_doc({
            "doctype": "Stock Entry",
            "purpose": "Material Transfer for Manufacture",
            "stock_entry_type": "Material Transfer for Manufacture",
            "company": row.company,
            "work_order": wo.name,
            "from_bom": 1,
            "bom_no": bom,
            "use_multi_level_bom": 0,
            "fg_completed_qty": qty,
            "set_posting_time": 1,
            "posting_date": row.prod_date,
            "to_warehouse": wip,
            "remarks": f"AUTO-PRODUKSI MR {row.mr_name}: transfer bahan untuk {row.item_code} x{qty} ke {wip}.",
        })
        for c in comps:
            tr.append("items", {"item_code": c["item_code"], "qty": c["qty"], "s_warehouse": c["src"], "t_warehouse": wip})
        tr.insert(ignore_permissions=True)

        # 3) MANUFACTURE (draft): WIP -> gudang item MR
        mf = frappe.get_doc({
            "doctype": "Stock Entry",
            "purpose": "Manufacture",
            "stock_entry_type": "Manufacture",
            "company": row.company,
            "work_order": wo.name,
            "from_bom": 1,
            "bom_no": bom,
            "use_multi_level_bom": 0,
            "fg_completed_qty": qty,
            "set_posting_time": 1,
            "posting_date": row.prod_date,
            "from_warehouse": wip,
            "to_warehouse": fg_wh,
            "remarks": f"AUTO-PRODUKSI MR {row.mr_name}: produksi {row.item_code} x{qty} ke {fg_wh}.",
        })
        for c in comps:
            mf.append("items", {"item_code": c["item_code"], "qty": c["qty"], "s_warehouse": wip, "is_finished_item": 0})
        mf.append("items", {"item_code": row.item_code, "qty": qty, "t_warehouse": fg_wh, "is_finished_item": 1})
        mf.insert(ignore_permissions=True)

        frappe.db.commit()
        messages.append(f"MR {row.mr_name} / {row.item_code} x{qty}: WO {wo.name}, Transfer {tr.name}, Manufacture {mf.name} (draft)")
    except Exception as e:
        frappe.db.rollback()
        title = f"Auto Produksi MR GAGAL {row.mr_name}"
        if not frappe.db.exists("Error Log", {"method": title, "creation": [">", since]}):
            frappe.log_error(title=title, message=f"{row.mr_name} / {row.item_code}: {str(e)[:2000]}")
            frappe.db.commit()

if messages:
    frappe.log_error(title="Auto Produksi Material Request", message="\n".join(messages))
