messages = []

# Ambil semua MR Item yang:
# - MR sudah submit (docstatus=1)
# - material_request_type = 'Manufacture'
# - belum ada wo_no (custom field)
# - item adalah stock item dan punya BOM aktif
items = frappe.db.sql("""
    SELECT 
        a.name AS mr_name,
        a.transaction_date,
        COALESCE(b.schedule_date, a.schedule_date, a.transaction_date) AS prod_date,
        a.company,
        e.abbr,
        b.name AS mr_item_name,
        b.item_code,
        b.qty,
        b.warehouse
    FROM `tabMaterial Request` a
    INNER JOIN `tabMaterial Request Item` b ON a.name = b.parent
    INNER JOIN `tabItem` d ON d.item_code = b.item_code
    INNER JOIN `tabBOM` f ON f.item = b.item_code
    INNER JOIN `tabCompany` e ON e.name = a.company
    WHERE a.docstatus = 1
        AND a.material_request_type = 'Manufacture'
        AND f.is_active = 1
        AND IFNULL(b.wo_no, '') = ''
        AND d.is_stock_item = 1
""", as_dict=True)

# PATCH 21 Nov 2026 — JAM POSTING PER WORK ORDER DI DETIK UTUH YANG BERBEDA.
# Sebelumnya posting_time dibiarkan diisi nowtime() (dengan pecahan detik), sehingga
# puluhan WO satu batch jatuh di DETIK YANG SAMA. Hitung-ulang stok malam (repost)
# versi 13.20.1 salah hitung pada kondisi itu: saldo berjalan terpotong 2x → Stock
# Ledger minus (kasus CREAM OLES 20 Nov 2026). Sekarang tiap WO diberi detik sendiri:
# transfer di detik genap, manufacture di detik ganjil berikutnya, mundur dari jam
# sekarang supaya tidak pernah bertanggal masa depan.
# (safe_exec melarang .strftime() -> jam diambil dari str(datetime)[11:19] = "HH:MM:SS")
now_dt = frappe.utils.now_datetime()
base_dt = frappe.utils.add_to_date(now_dt, seconds=-(2 * len(items) + 2))
spasi_ok = frappe.utils.getdate(base_dt) == frappe.utils.getdate(now_dt)   # jangan mundur melewati tengah malam
urut = 0

for row in items:

    # -----------------------------
    # AMBIL BOM
    # -----------------------------
    bom = frappe.db.get_value(
        "BOM",
        {"item": row.item_code, "is_active": 1},
        "name"
    )

    if not bom:
        messages.append(f"[SKIP] Tidak ada BOM aktif untuk {row.item_code}")
        continue
    
    
    bom_qty = frappe.db.get_value("BOM", bom, "quantity") or 1

    # posting_time hanya dipaksa ke awal hari (00:00:00) kalau prod_date
    # benar-benar di MASA DEPAN saat script ini jalan (MR dibuat hari ini,
    # jadwal besok/nanti). Kalau prod_date = HARI INI, jangan dipaksa —
    # biarkan Frappe isi jam saat ini (nowtime()), supaya transaksi tidak
    # tersisip SEBELUM transaksi lain yang sudah terjadi hari ini juga
    # (kalau dipaksa 00:00 akan merusak urutan kronologis buku stok).
    is_future_prod = frappe.utils.getdate(row.prod_date) > frappe.utils.getdate(frappe.utils.nowdate())

    jam_transfer = None
    jam_manufacture = None
    if (not is_future_prod) and spasi_ok:
        jam_transfer = str(frappe.utils.add_to_date(base_dt, seconds=2 * urut))[11:19]
        jam_manufacture = str(frappe.utils.add_to_date(base_dt, seconds=2 * urut + 1))[11:19]
        urut = urut + 1

    # =================================================
    # 1️⃣ WORK ORDER
    # =================================================
    wo = frappe.get_doc({
        "doctype": "Work Order",
        "production_item": row.item_code,
        "bom_no": bom,
        "qty": row.qty,
        "company": row.company,
        "use_multi_level_bom" : 1,
        "planned_start_date": row.prod_date,
        "fg_warehouse": row.warehouse,
        "wip_warehouse": "Work In Progress - " + row.abbr,
        "source_warehouse": "Stores - " + row.abbr,
        "material_request": row.mr_name,
        "material_request_item": row.mr_item_name
    })

    wo.insert(ignore_permissions=True)
    # wo.submit()

    # Simpan wo_no ke MR Item (custom field)
    frappe.db.set_value(
        "Material Request Item",
        row.mr_item_name,
        "wo_no",
        wo.name
    )

    messages.append(f"MR {row.mr_name} → item {row.item_code}")
    messages.append(f"Work Order {wo.name} dibuat")

    # =================================================
    # 2️⃣ TRANSFER FOR MANUFACTURING
    # =================================================
    bom_items = frappe.get_all(
        "BOM Item",
        filters={"parent": bom},
        fields=["item_code", "qty"]
    )

    se_transfer = frappe.get_doc({
        "doctype": "Stock Entry",
        "purpose": "Material Transfer for Manufacture",
        "stock_entry_type": "Material Transfer for Manufacture",
        "company": row.company,
        "work_order": wo.name,
        "from_bom": 1,
        "set_posting_time": 1,
        "posting_date": row.prod_date,
        "bom_no": bom,
        "from_warehouse": "Stores - " + row.abbr,
        "to_warehouse": "Work In Progress - " + row.abbr
    })

    if is_future_prod:
        se_transfer.posting_time = "00:00:00"
    elif jam_transfer:
        se_transfer.posting_time = jam_transfer

    for bi in bom_items:
        se_transfer.append("items", {
            "item_code": bi.item_code,
            # "qty": bi.qty * row.qty,
            "qty": (bi.qty / bom_qty) * row.qty,
            "s_warehouse": "Stores - " + row.abbr,
            "t_warehouse": "Work In Progress - " + row.abbr
        })

    se_transfer.insert(ignore_permissions=True)
    # se_transfer.submit()

    messages.append(f"Transfer for Manufacturing dibuat ({se_transfer.name})")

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
        "posting_date": row.prod_date,
        "bom_no": bom,
        "from_warehouse": "Work In Progress - " + row.abbr,
        "fg_completed_qty": row.qty,
        "to_warehouse": row.warehouse
    })

    if is_future_prod:
        se_manufacture.posting_time = "00:00:00"
    elif jam_manufacture:
        se_manufacture.posting_time = jam_manufacture

    for bi in bom_items:
        se_manufacture.append("items", {
            "item_code": bi.item_code,
            # "qty": bi.qty * row.qty,
            "qty": (bi.qty / bom_qty) * row.qty,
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

    messages.append(f"Manufacturing selesai ({se_manufacture.name})")

# =================================================
# LOG
# =================================================
if messages:
    frappe.log_error(
        "\n".join(messages),
        "Auto Manufacturing Material Request"
    )
