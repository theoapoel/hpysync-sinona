def run(doc):
    if doc.update_stock:
        frappe.msgprint("Purchase Receipt tidak dibuat karena 'Update Stock' aktif.", alert=True)
        return

    existing = frappe.db.exists("Purchase Receipt Item", {
        "purchase_invoice": doc.name,
        "docstatus": ["!=", 2]
    })
    if existing:
        frappe.msgprint("Purchase Receipt sudah ada untuk Invoice " + doc.name, alert=True)
        return

    items = []
    for item in doc.items:
        is_stock_item = frappe.db.get_value("Item", item.item_code, "is_stock_item")
        if not is_stock_item:
            continue

        items.append({
            "doctype": "Purchase Receipt Item",
            "item_code": item.item_code,
            "item_name": item.item_name,
            "description": item.description,
            "qty": item.qty,
            "uom": item.uom,
            "stock_uom": item.stock_uom,
            "conversion_factor": item.conversion_factor or 1,
            "rate": item.rate,
            "amount": item.amount,
            "warehouse": item.warehouse or doc.set_warehouse,
            "received_qty": item.qty,
            "rejected_qty": 0,
            "purchase_invoice": doc.name,
            "purchase_invoice_item": item.name,
            "purchase_order": item.purchase_order or None,
            "po_detail": item.po_detail or None,
            "cost_center": item.cost_center,
            "project": item.project or doc.project,
        })

    if not items:
        frappe.msgprint("Tidak ada item stok. Purchase Receipt tidak dibuat.", alert=True)
        return

    taxes = []
    for t in doc.taxes:
        taxes.append({
            "doctype": "Purchase Taxes and Charges",
            "charge_type": t.charge_type,
            "account_head": t.account_head,
            "description": t.description,
            "rate": t.rate,
            "tax_amount": t.tax_amount,
            "cost_center": t.cost_center,
        })

    pr = frappe.get_doc({
        "doctype": "Purchase Receipt",
        "supplier": doc.supplier,
        "supplier_name": doc.supplier_name,
        "company": doc.company,
        "posting_date": frappe.utils.nowdate(),
        "posting_time": frappe.utils.nowtime(),
        "set_warehouse": doc.set_warehouse or "",
        "buying_price_list": doc.buying_price_list,
        "currency": doc.currency,
        "conversion_rate": doc.conversion_rate,
        "bill_no": doc.bill_no,
        "bill_date": doc.bill_date,
        "remarks": "Dibuat otomatis dari Purchase Invoice " + doc.name,
        "items": items,
        "taxes": taxes,
    })

    pr.flags.ignore_permissions = True
    pr.insert()
    pr.submit()

    frappe.msgprint(
        "Purchase Receipt <b>" + pr.name + "</b> berhasil dibuat.",
        title="Sukses",
        indicator="green"
    )

run(doc)
