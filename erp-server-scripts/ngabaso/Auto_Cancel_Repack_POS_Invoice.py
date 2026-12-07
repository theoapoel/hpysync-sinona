# ============================================================
# Server Script: "Auto Cancel Repack POS Invoice"   (2026-11-05)
# Script Type        : DocType Event
# Reference Doctype  : POS Invoice
# DocType Event      : Before Cancel
# ============================================================
# Saat POS Invoice DIBATALKAN, batalkan juga semua Stock Entry hasil "Auto Repack POS Invoice"
# (Repack + Material Receipt auto-plug) yang bertanda pos_invoice = POS ini.
# Urutan: terbaru dulu (Repack dibatalkan sebelum plug-nya) supaya tidak kena error
# "units needed in warehouse" / negative stock. Satu gagal -> seluruh cancel POS batal (atomic),
# dan pesan errornya tampil ke user. Field repack_se di item dibiarkan sebagai jejak.

if doc.get("is_pos"):
    ses = frappe.get_all("Stock Entry",
                         filters={"pos_invoice": doc.name, "docstatus": 1},
                         fields=["name", "purpose"], order_by="creation desc, name desc")
    for row in ses:
        se = frappe.get_doc("Stock Entry", row.name)
        se.flags.ignore_permissions = True
        se.cancel()
        se.add_comment("Comment", f"Dibatalkan otomatis karena POS Invoice {doc.name} dibatalkan.")
