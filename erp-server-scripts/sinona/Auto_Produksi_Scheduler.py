messages = []
last_wo = None

items = frappe.db.sql("""
    SELECT 
        a.name AS pos_name,a.posting_date,a.posting_time,
        b.item_code,
        b.qty,
        b.warehouse,
        a.company,
        e.abbr
    FROM `tabPOS Invoice` a
    INNER JOIN `tabPOS Invoice Item` b ON a.name = b.parent
    INNER JOIN `tabItem` d ON d.item_code = b.item_code
    INNER JOIN `tabBOM` f ON f.item=b.item_code
    inner join tabCompany e on e.`name`=a.company
    WHERE a.docstatus=1 
        and f.is_active=1
        and a.posting_date >'2026-01-16' 
        and IFNULL(b.wo_no,'') = ''
        AND d.is_stock_item = 1 
""", as_dict=True)

# GERBANG JAM (21 Nov 2026, permintaan user): produksi dari PENJUALAN KASIR hanya dibuat
# pada jam RUN_HOUR (20.00-20.59 WIB), bukan tiap tick. Di luar jam itu daftar dikosongkan
# sehingga script tidak membuat apa-apa. Konsolidasi POS (potong stok FG) jalan SESUDAHNYA
# jam 21.00 (lihat "Auto Consolidate POS") supaya produksi sudah selesai lebih dulu.
# Penyelesaian (submit) tetap oleh "Auto Complete Produksi" tiap tick.
# Untuk kembali ke tiap tick: set RUN_HOUR = None.
RUN_HOUR = 20
jam_sekarang = frappe.utils.cint(frappe.utils.nowtime().split(":")[0])
if RUN_HOUR is not None and jam_sekarang != RUN_HOUR:
    items = []

for row in items:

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
        "company": row.company,
        "use_multi_level_bom" : 0,
        "planned_start_date": row.posting_date,
        "fg_warehouse": row.warehouse,
        "wip_warehouse": "Work In Progress - " + row.abbr,
        "source_warehouse": "Stores - " + row.abbr
    })

    wo.insert(ignore_permissions=True)
    # wo.submit()

    last_wo = wo.name

    frappe.db.set_value(
        "POS Invoice Item",
        {"parent": row.pos_name, "item_code": row.item_code},
        "wo_no",
        wo.name
    )
    messages.append(
        f"POS Invoice {row.pos_name} mau buat untuk item {row.item_code}"
    )
    messages.append(
        f"Work Order {wo.name} dibuat untuk item {row.item_code}"
    )

    # =================================================
    # 2️⃣ TRANSFER FOR MANUFACTURING
    # =================================================
    se_transfer = frappe.get_doc({
        "doctype": "Stock Entry",
        "purpose": "Material Transfer for Manufacture",
        "stock_entry_type": "Material Transfer for Manufacture",
        "company": row.company,
        "work_order": wo.name,
        "from_bom": 1,
        "set_posting_time": 1,
        "posting_date" : row.posting_date,
        "posting_time" : row.posting_time,
        "bom_no": bom,
        "from_warehouse": "Stores - " + row.abbr,
        "to_warehouse": "Work In Progress - " + row.abbr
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
            "s_warehouse": "Stores - " + row.abbr,
            "t_warehouse": "Work In Progress - " + row.abbr
        })

    se_transfer.insert(ignore_permissions=True)
    # se_transfer.submit()

    messages.append(
        f"Transfer for Manufacturing dibuat ({se_transfer.name})"
    )

    # =================================================
    # 3️⃣ MANUFACTURE
    # =================================================
    se_manufacture = frappe.get_doc({
        "doctype": "Stock Entry",
        "purpose": "Manufacture",
        "stock_entry_type": "Manufacture",
        "company": row.company,
        "work_order": wo.name,
        "from_bom": 1,
        "set_posting_time": 1,
        "posting_date" : row.posting_date,
        "posting_time" : row.posting_time,
        "bom_no": bom,
        "from_warehouse": "Work In Progress - " + row.abbr,
        "fg_completed_qty": row.qty,
        "to_warehouse": row.warehouse
    })

    for bi in bom_items:
        se_manufacture.append("items", {
            "item_code": bi.item_code,
            "qty": bi.qty * row.qty,
            "s_warehouse": "Work In Progress - " + row.abbr,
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

    messages.append(
        f"Manufacturing selesai ({se_manufacture.name})"
    )

# =================================================
# LOG (SCHEDULER FRIENDLY)
# =================================================
if messages:
    frappe.log_error(
        "\n".join(messages),
        "Auto Manufacturing POS Invoice"
    )
