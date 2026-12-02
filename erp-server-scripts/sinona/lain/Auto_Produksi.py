# =================================================
# GUARD ANTI LOOP
# =================================================
if doc.get("wo_created"):
    pass
else:

    messages = []
    last_wo = None

    for row in doc.items:

        # -----------------------------
        # VALIDASI ITEM
        # -----------------------------
        item_meta = frappe.db.get_value(
            "Item",
            row.item_code,
            ["is_stock_item"],
            as_dict=True
        )

        if not item_meta or not item_meta.is_stock_item:
            continue

        # -----------------------------
        # AMBIL BOM
        # -----------------------------
        bom = frappe.db.get_value(
            "BOM",
            {
                "item": row.item_code,
                "is_active": 1
            },
            "name"
        )

        if not bom:
            continue

        # =================================================
        # 1️⃣ WORK ORDER
        # =================================================
        wo = frappe.get_doc({
            "doctype": "Work Order",
            "production_item": row.item_code,
            "bom_no": bom,
            "qty": row.qty,
            "company": doc.company,
            "planned_start_date": frappe.utils.nowdate(),
            "fg_warehouse": row.warehouse,
            "wip_warehouse": "Work In Progress - " + doc.company_abbr,
            "source_warehouse": "KEDAI - " + doc.company_abbr,
            "sales_invoice": doc.name
        })

        wo.insert(ignore_permissions=True)
        wo.submit()

        last_wo = wo.name
        messages.append(
            f"🛠️ <b>Work Order</b> <b>{wo.name}</b> berhasil dibuat untuk item <b>{row.item_code}</b>"
        )

        # =================================================
        # 2️⃣ TRANSFER FOR MANUFACTURING
        # =================================================
        se_transfer = frappe.get_doc({
            "doctype": "Stock Entry",
            "purpose": "Material Transfer for Manufacture",
            "stock_entry_type":"Material Transfer for Manufacture",
            "company": doc.company,
            "work_order": wo.name,
            "from_bom": 1,
            "set_posting_time":1,
            "bom_no" : bom,
            "from_warehouse": "KEDAI - " + doc.company_abbr,
            "to_warehouse": "Work In Progress - " + doc.company_abbr
        })

        bom_items = frappe.get_all(
            "BOM Item",
            filters={"parent": bom},
            fields=["item_code", "qty"]
        )

        for bi in bom_items:
            se_transfer.append("items", {
                "item_code": bi.item_code,
                "qty": bi.qty * row.qty,
                "s_warehouse": "KEDAI - " + doc.company_abbr,
                "t_warehouse": "Work In Progress - " + doc.company_abbr
            })

        se_transfer.insert(ignore_permissions=True)
        # se_transfer.submit()

        messages.append(
            f"📦 <b>Transfer for Manufacturing</b> berhasil dibuat (<b>{se_transfer.name}</b>)"
        )

        # =================================================
        # 3️⃣ MANUFACTURE
        # =================================================
        se_manufacture = frappe.get_doc({
            "doctype": "Stock Entry",
            "purpose": "Manufacture",
            "stock_entry_type": "Manufacture",
            "company": doc.company,
            "work_order": wo.name,
            "from_bom": 1,
            "set_posting_time":1,
            "bom_no" : bom,
            "from_warehouse": "Work In Progress - " + doc.company_abbr,
            "fg_completed_qty": row.qty,
            "to_warehouse": row.warehouse
        })

        for bi in bom_items:
            se_manufacture.append("items", {
                "item_code": bi.item_code,
                "qty": bi.qty * row.qty,
                "s_warehouse": "Work In Progress - " + doc.company_abbr,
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
        # se_manufacture.submit()
        
        # =================================================
        # FLAG FINAL
        # =================================================
        if last_wo:
            frappe.db.set_value("POS Invoice", doc.name, "wo_created", 1)
            frappe.db.set_value("POS Invoice", doc.name, "wo_no", last_wo)

        messages.append(
            f"🏭 <b>Manufacturing</b> selesai, FG masuk ke <b>{row.warehouse}</b> (<b>{se_manufacture.name}</b>)"
        )

    

    # =================================================
    # TAMPILKAN PESAN
    # =================================================
    if messages:
        frappe.msgprint(
            "<br>".join(messages),
            title="Proses Manufacturing Otomatis",
            indicator="green"
        )
