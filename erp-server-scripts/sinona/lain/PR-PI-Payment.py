def run(doc):
    existing = frappe.db.exists("Purchase Invoice Item", {
        "purchase_receipt": doc.name,
        "docstatus": ["!=", 2]
    })
    if existing:
        frappe.msgprint("Purchase Invoice sudah ada untuk Purchase Receipt " + doc.name, alert=True)
        return

    items = []
    for item in doc.items:
        items.append({
            "doctype": "Purchase Invoice Item",
            "item_code": item.item_code,
            "item_name": item.item_name,
            "description": item.description,
            "qty": item.qty,
            "uom": item.uom,
            "stock_uom": item.stock_uom,
            "conversion_factor": item.conversion_factor or 1,
            "rate": item.rate,
            "amount": item.amount,
            "warehouse": item.warehouse,
            "expense_account": "2115.000 - Stock Diterima Tapi Tidak Ditagih - SNA",
            "purchase_receipt": doc.name,
            "pr_detail": item.name,
            "purchase_order": item.purchase_order or None,
            "po_detail": item.po_detail or None,
            "cost_center": item.cost_center,
            "project": item.project or doc.project,
        })

    if not items:
        frappe.msgprint("Tidak ada item. Purchase Invoice tidak dibuat.", alert=True)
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

    pi = frappe.get_doc({
        "doctype": "Purchase Invoice",
        "supplier": doc.supplier,
        "supplier_name": doc.supplier_name,
        "company": doc.company,
        "posting_date": frappe.utils.nowdate(),
        "posting_time": frappe.utils.nowtime(),
        "due_date": frappe.utils.nowdate(),
        "buying_price_list": doc.buying_price_list,
        "currency": doc.currency,
        "conversion_rate": doc.conversion_rate,
        "bill_no": doc.bill_no,
        "bill_date": doc.bill_date,
        "update_stock": 0,
        "remarks": "Dibuat otomatis dari Purchase Receipt " + doc.name,
        "items": items,
        "taxes": taxes,
    })
    pi.flags.ignore_permissions = True
    pi.insert()
    pi.submit()

    frappe.msgprint(
        "Purchase Invoice <b>" + pi.name + "</b> berhasil dibuat.",
        title="Sukses",
        indicator="green"
    )

    pembayaran = doc.get("pembayaran")
    if pembayaran in ("CASH", "BANK"):
        account_map = {
            "CASH": {"mode": "Cash", "account": "1111.003 - Kas Store - SNA"},
            "BANK": {"mode": "Bank Transfer", "account": "1121.001 - BCA - SNA"},
            "KAS KECIL": {"mode": "KAS KECIL", "account": "1111.001 - Kas Kecil - SNA"},
            "KAS BESAR": {"mode": "KAS BESAR", "account": "1111.002 - Kas Besar - SNA"},
        }
        info = account_map[pembayaran]

        payable_account = frappe.db.get_value("Company", doc.company, "default_payable_account")

        pe = frappe.get_doc({
            "doctype": "Payment Entry",
            "payment_type": "Pay",
            "party_type": "Supplier",
            "party": doc.supplier,
            "party_name": doc.supplier_name,
            "company": doc.company,
            "posting_date": frappe.utils.nowdate(),
            "mode_of_payment": info["mode"],
            "paid_from": info["account"],
            "paid_to": payable_account,
            "paid_amount": pi.grand_total,
            "received_amount": pi.grand_total,
            "source_exchange_rate": 1,
            "target_exchange_rate": 1,
            "reference_no": pi.bill_no or pi.name,
            "reference_date": frappe.utils.nowdate(),
            "references": [{
                "doctype": "Payment Entry Reference",
                "reference_doctype": "Purchase Invoice",
                "reference_name": pi.name,
                "total_amount": pi.grand_total,
                "outstanding_amount": pi.grand_total,
                "allocated_amount": pi.grand_total,
            }],
        })
        pe.flags.ignore_permissions = True
        pe.insert()
        pe.submit()

        frappe.msgprint(
            "Payment Entry <b>" + pe.name + "</b> berhasil dibuat (" + pembayaran + ").",
            title="Sukses",
            indicator="green"
        )

run(doc)
