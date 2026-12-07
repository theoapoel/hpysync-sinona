# ============================================================
# Server Script: "POS Invoice Owner Kasir"
# Script Type     : DocType Event
# Reference       : POS Invoice
# DocType Event   : Before Insert
# ============================================================
# HPYSync mengirim owner = email kasir yang login (body JSON POST /api/resource/POS Invoice).
# Frappe v15 menimpa owner dokumen baru dengan user API (hpyagent) sebelum before_insert,
# sehingga laporan per kasir HPYSync & rekonsiliasi tutup shift membaca "HPY".
# Script ini mengembalikan owner ke email kasir yang dikirim HPYSync.
# (Sinona = Frappe v13 tidak perlu: v13 mempertahankan owner kiriman.)
# Hanya untuk dokumen yang dibuat user API integrasi, dan hanya bila email itu User aktif.

API_USERS = ("hpyagent@hpy.co.id", "hpysync@hpy.co.id")

if frappe.session.user in API_USERS:
    want = (frappe.form_dict or {}).get("owner")
    if want and want != doc.owner and frappe.db.exists("User", {"name": want, "enabled": 1}):
        doc.owner = want
