# ============================================================

# ✅ AUTO CREATE STOCK ENTRY - MATERIAL ISSUE

# Source DocType : Scrap Item

# ============================================================



SOURCE_WAREHOUSE = doc.dari_lokasi



# ✅ validasi minimal

if not doc.item_code:

    frappe.throw("Item Code wajib diisi.")



if not doc.qty or doc.qty <= 0:

    frappe.throw("Qty wajib lebih dari 0.")



if not SOURCE_WAREHOUSE:

    frappe.throw("Dari Lokasi (Source Warehouse) wajib diisi.")



# ✅ buat Stock Entry pakai get_doc (karena new_doc tidak tersedia)

ste = frappe.get_doc({

    "doctype": "Stock Entry",

    "stock_entry_type": "Material Issue",

    "purpose": "Material Issue",

    "posting_date": doc.tanggal or frappe.utils.today(),

    "posting_time": doc.posting_time or frappe.utils.nowtime(),

    "remarks": f"Scrap Item: {doc.name} | Alasan: {doc.alasan or '-'}",

    "items": [

        {

            "item_code": doc.item_code,

            "item_name": doc.item_name,

            "qty": doc.qty,

            "uom": doc.uom,

            "s_warehouse": SOURCE_WAREHOUSE,

            "expense_account": doc.account

        }

    ]

})



# ✅ simpan + submit

ste.insert(ignore_permissions=True)

ste.submit()



frappe.msgprint(f"✅ Stock Entry Material Issue berhasil dibuat: <b>{ste.name}</b>")
