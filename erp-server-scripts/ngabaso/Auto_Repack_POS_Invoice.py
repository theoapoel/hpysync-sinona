# ============================================================
# Server Script: "Auto Repack POS Invoice"   (v3.2 - 2026-11-06)
# Script Type        : DocType Event
# Reference Doctype  : POS Invoice
# DocType Event      : Before Validate   <-- WAJIB: ERPNext cek stok FG di validate,
#                                             jadi FG harus sudah diproduksi SEBELUM validate.
# ============================================================
# Aturan ngabaso-AK: tiap baris item POS Invoice ber-BOM aktif -> saat POS DISUBMIT:
#   1 Stock Entry "Repack" PER ITEM: komponen keluar & FG masuk di gudang item POS (KEDAI).
# Kalau ada KOMPONEN yang KURANG di gudang sumber:
#   a) komponen punya BOM aktif (barang setengah jadi, mis. BOLA PANGSIT) -> AUTO-PRODUKSI:
#      Repack komponen itu sebanyak kekurangannya dulu (bertingkat, maks MAX_DEPTH level,
#      mis. BOLA PANGSIT <- DAGING PANGSIT <- bahan daging);
#   b) komponen tanpa BOM (barang beli) -> AUTO-PLUG Material Receipt @ valuation SLE terakhir
#      (difference account 5110.022);
#   c) tanpa BOM & tanpa valuation -> STOP (POS gagal submit, pesan jelas ke kasir).
# Konsolidasi (Auto Consolidate POS) kemudian mengonsumsi FG -> stok seimbang, tanpa negative stock.
#
# GUDANG SUMBER = BOM Item.source_warehouse bila diisi, kalau tidak = gudang item POS (KEDAI).
# JANGAN pakai "Stores - NGA" (kosong). JANGAN tulis ke wo_no (Link -> Work Order, merusak konsolidasi).
# Penanda: POS Invoice Item.repack_se (Repack FG) ; semua SE hasil script diberi pos_invoice +
# pos_invoice_item -> dibatalkan otomatis oleh "Auto Cancel Repack POS Invoice" (Before Cancel).
#
# docstatus==1 saat before_validate = sedang submit, jadi script HANYA jalan saat submit.
# Semua insert/submit berbagi transaksi dengan save POS: gagal -> rollback total.
# safe_exec: fungsi helper di bawah HANYA memakai parameter + frappe (nama top-level script
# tidak terlihat dari dalam fungsi, helper juga tidak bisa memanggil helper lain), tanpa rekursi
# -> produksi bertingkat pakai stack.
# v3.1: waktu posting Repack = waktu posting POS yang AKAN dipakai (tanpa set_posting_time ERPNext
#       memakai "sekarang" saat submit); stok "kurang" dihitung PADA waktu posting itu dan tidak
#       boleh membuat saldo sesudahnya minus (avail_at) -> POS draft yang disubmit belakangan aman.
# v3.2: PRESISI STOK. ERPNext membulatkan qty tiap baris SE ke System Settings.float_precision
#       (di site ini 2 desimal) dan menolak baris yang jadi 0 ("Qty in Stock UOM can not be zero").
#       Dulu produksi 26.8218 g dibulatkan ERPNext jadi 26.82 -> induk melihat masih kurang 0.0018
#       -> produksi ulang mikro -> baris 0 -> POS gagal submit (ACC-PSINV-2026-00019/00021).
#       Sekarang: qty komponen dibulatkan ke presisi SEBELUM dipakai (baris yang jadi 0 dilewati
#       dan dicatat di remark), qty PRODUKSI/PLUG dibulatkan KE ATAS ke presisi, dan "kurang"
#       memakai toleransi ERPNext (selisih dibulatkan ke presisi < 0 dan > 0.0001).

DIFF_ACCOUNT = "5110.022 - Penyesuaian Auto Submit - NGA"
MAX_DEPTH = 5
MAX_STEPS = 300
PREC = frappe.utils.cint(frappe.db.get_single_value("System Settings", "float_precision")) or 3


def get_bom(code):
    b = frappe.db.get_value("BOM", {"item": code, "is_active": 1, "is_default": 1, "docstatus": 1}, "name")
    if not b:
        b = frappe.db.get_value("BOM", {"item": code, "is_active": 1, "docstatus": 1}, "name")
    return b


def avail_at(code, wh, ts):
    # qty yang boleh dipakai pada waktu ts: saldo per ts, dibatasi saldo terendah sesudahnya
    r = frappe.db.sql("""
        SELECT qty_after_transaction FROM `tabStock Ledger Entry`
        WHERE item_code = %s AND warehouse = %s AND is_cancelled = 0
          AND TIMESTAMP(posting_date, posting_time) <= %s
        ORDER BY TIMESTAMP(posting_date, posting_time) DESC, creation DESC LIMIT 1
    """, (code, wh, ts))
    bal = r[0][0] if r else 0
    f = frappe.db.sql("""
        SELECT MIN(qty_after_transaction) FROM `tabStock Ledger Entry`
        WHERE item_code = %s AND warehouse = %s AND is_cancelled = 0
          AND TIMESTAMP(posting_date, posting_time) > %s
    """, (code, wh, ts))
    if f and f[0][0] is not None and f[0][0] < bal:
        return f[0][0]
    return bal or 0


def is_short(avail, req, prec):
    # sama dengan cek negative stock ERPNext: selisih dibulatkan ke presisi stok, toleransi 0.0001
    d = frappe.utils.flt(avail - req, prec)
    return d < 0 and abs(d) > 0.0001


def ceil_prec(x, prec):
    # bulatkan KE ATAS ke presisi stok (untuk qty produksi/plug: tidak boleh menyisakan kekurangan)
    r = frappe.utils.flt(x, prec)
    if x - r > 0.0001:
        r = frappe.utils.flt(r + 1.0 / (10 ** prec), prec)
    return r


def last_rate(code):
    r = frappe.db.sql("""
        SELECT valuation_rate FROM `tabStock Ledger Entry`
        WHERE item_code = %s AND IFNULL(valuation_rate, 0) > 0 AND is_cancelled = 0
        ORDER BY posting_date DESC, posting_time DESC, creation DESC LIMIT 1
    """, code)
    return r[0][0] if r else 0


def bom_rows(bom, qty, default_wh, prec):
    # komponen STOCK dari BOM, diskalakan ke qty produksi, dibulatkan ke presisi stok
    # (non-stock & qty 0 dilewati; yang jadi 0 setelah pembulatan dicatat di dropped)
    bom_qty = frappe.db.get_value("BOM", bom, "quantity") or 1
    rows = []
    dropped = []
    for bi in frappe.get_all("BOM Item", filters={"parent": bom, "parenttype": "BOM"},
                             fields=["item_code", "qty", "stock_qty", "source_warehouse"], order_by="idx asc"):
        if not frappe.db.get_value("Item", bi.item_code, "is_stock_item"):
            continue
        raw = ((bi.stock_qty or bi.qty or 0) / bom_qty) * qty
        if raw <= 0.000001:
            continue
        q = frappe.utils.flt(raw, prec)
        if q <= 0:
            dropped.append(bi.item_code + " " + str(round(raw, 6)))
            continue
        rows.append({"item_code": bi.item_code, "qty": q, "wh": bi.source_warehouse or default_wh})
    # dict, bukan tuple: safe_exec tidak mendukung `a, b = f()` (NameError _unpack_sequence_)
    return {"rows": rows, "drop": dropped}


def round_up_if_whole(code, qty):
    uom = frappe.db.get_value("Item", code, "stock_uom")
    if uom and frappe.db.get_value("UOM", uom, "must_be_whole_number"):
        n = int(qty)
        if qty - n > 0.000001:
            n = n + 1
        return n
    return qty


if doc.get("is_pos") and doc.docstatus == 1 and not doc.get("is_return"):

    abbr = frappe.db.get_value("Company", doc.company, "abbr")
    cost_center = "Main - " + abbr
    if doc.get("set_posting_time"):
        p_date = str(doc.posting_date)
        p_time = str(doc.posting_time)
    else:
        p_date = frappe.utils.nowdate()
        p_time = frappe.utils.nowtime()
    p_ts = p_date + " " + p_time

    for it in doc.items:
        if it.get("repack_se"):
            continue
        if it.get("name") and frappe.db.exists("Stock Entry", {"pos_invoice_item": it.name, "docstatus": 1}):
            continue
        item_code = it.item_code
        if not frappe.db.get_value("Item", item_code, "is_stock_item"):
            continue
        fg_bom = get_bom(item_code)
        if not fg_bom:
            continue
        fg_wh = it.warehouse or doc.set_warehouse
        if not fg_wh:
            frappe.throw(f"Auto-Repack GAGAL: gudang item {item_code} kosong di POS {doc.name}.")
        sell_qty = it.stock_qty or it.qty

        top = bom_rows(fg_bom, sell_qty, fg_wh, PREC)
        if not top["rows"]:
            continue

        # stack produksi: node teratas = yang sedang dikerjakan; anak (komponen setengah jadi
        # yang kurang) didorong ke atas stack & diselesaikan dulu, lalu induk dicek ulang.
        stack = [{"item_code": item_code, "qty": sell_qty, "bom": fg_bom, "wh": fg_wh,
                  "depth": 0, "rows": top["rows"], "drop": top["drop"], "parent": ""}]
        steps = 0
        top_se = None

        while stack:
            steps = steps + 1
            if steps > MAX_STEPS:
                frappe.throw(f"Auto-Repack GAGAL: produksi bertingkat {item_code} melebihi {MAX_STEPS} langkah, cek BOM. POS {doc.name}")
            node = stack[-1]
            n_item = node["item_code"]
            n_depth = node["depth"]

            need = {}
            for r in node["rows"]:
                key = (r["item_code"], r["wh"])
                need[key] = need.get(key, 0) + r["qty"]

            # (a) komponen kurang yang punya BOM -> AUTO-PRODUKSI dulu
            child = None
            if n_depth < MAX_DEPTH:
                for key, req in need.items():
                    c_code = key[0]
                    c_wh = key[1]
                    c_avail = avail_at(c_code, c_wh, p_ts)
                    if not is_short(c_avail, req, PREC):
                        continue
                    c_bom = get_bom(c_code)
                    if not c_bom:
                        continue
                    for anc in stack:
                        if anc["item_code"] == c_code:
                            frappe.throw(f"Auto-Repack GAGAL: BOM melingkar pada {c_code} (POS {doc.name}).")
                    p_qty = round_up_if_whole(c_code, ceil_prec(req - c_avail, PREC))
                    c_res = bom_rows(c_bom, p_qty, c_wh, PREC)
                    if not c_res["rows"]:
                        continue
                    child = {"item_code": c_code, "qty": p_qty, "bom": c_bom, "wh": c_wh,
                             "depth": n_depth + 1, "rows": c_res["rows"], "drop": c_res["drop"], "parent": n_item}
                    break
            if child:
                stack.append(child)
                continue

            # (b) sisa kekurangan (barang tanpa BOM) -> AUTO-PLUG Material Receipt @ valuation terakhir
            for key, req in need.items():
                comp_code = key[0]
                wh = key[1]
                avail = avail_at(comp_code, wh, p_ts)
                if not is_short(avail, req, PREC):
                    continue
                short = ceil_prec(req - avail, PREC)
                rate = last_rate(comp_code)
                if not rate:
                    comp_name = frappe.db.get_value("Item", comp_code, "item_name")
                    frappe.throw(f"POS {doc.name} tidak bisa disubmit: stok {comp_code} {comp_name} di {wh} kurang {short} "
                                 f"(butuh {req}, ada {avail}) untuk {n_item}. Item ini tidak punya BOM untuk diproduksi "
                                 f"dan belum punya valuation untuk ditambal. Input stok/penerimaan barang dulu.")
                pnote = (f"AUTO-PLUG Repack: {comp_code} kurang di {wh} (POS {doc.name}, untuk {n_item}). "
                         f"Butuh {req}, ada {avail}, ditambal {short} @ {rate}. Difference account {DIFF_ACCOUNT}.")
                rc = frappe.get_doc({
                    "doctype": "Stock Entry",
                    "stock_entry_type": "Material Receipt",
                    "purpose": "Material Receipt",
                    "company": doc.company,
                    "set_posting_time": 1,
                    "posting_date": p_date,
                    "posting_time": p_time,
                    "remarks": pnote,
                    "pos_invoice": doc.name,
                    "pos_invoice_item": it.name,
                    "items": [{
                        "item_code": comp_code, "qty": short, "t_warehouse": wh,
                        "basic_rate": rate, "allow_zero_valuation_rate": 0,
                        "expense_account": DIFF_ACCOUNT, "cost_center": cost_center,
                    }],
                })
                rc.insert(ignore_permissions=True)
                rc.submit()
                rc.add_comment("Comment", pnote)

            # (c) REPACK node: komponen keluar dari gudang sumber, hasil masuk ke gudang node
            n_qty = node["qty"]
            n_bom = node["bom"]
            n_wh = node["wh"]
            if n_depth == 0:
                remark = f"AUTO-REPACK POS {doc.name}: produksi {n_item} x{n_qty} dari BOM {n_bom} ke {n_wh}."
            else:
                n_parent = node["parent"]
                remark = (f"AUTO-PRODUKSI (Repack bertingkat L{n_depth}) POS {doc.name}: {n_item} kurang, "
                          f"diproduksi x{n_qty} dari BOM {n_bom} untuk {n_parent}.")
            if node["drop"]:
                remark = remark + " Komponen di bawah presisi stok dilewati: " + ", ".join(node["drop"]) + "."
            se = frappe.get_doc({
                "doctype": "Stock Entry",
                "stock_entry_type": "Repack",
                "purpose": "Repack",
                "company": doc.company,
                "set_posting_time": 1,
                "posting_date": p_date,
                "posting_time": p_time,
                "fg_completed_qty": n_qty,
                "remarks": remark,
                "pos_invoice": doc.name,
                "pos_invoice_item": it.name,
            })
            for r in node["rows"]:
                se.append("items", {"item_code": r["item_code"], "qty": r["qty"], "s_warehouse": r["wh"]})
            se.append("items", {"item_code": n_item, "qty": n_qty, "t_warehouse": n_wh, "is_finished_item": 1})
            se.insert(ignore_permissions=True)
            se.submit()
            se.add_comment("Comment", remark)

            stack.pop()
            if n_depth == 0:
                top_se = se.name

        it.repack_se = top_se
