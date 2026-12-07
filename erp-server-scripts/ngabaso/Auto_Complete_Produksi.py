# ============================================================
# Server Script #2: "Auto Complete Produksi"
# Script Type      : Scheduler Event
# Event Frequency  : All        (jalan tiap tick scheduler, seperti auto-produksi existing)
# Disabled         : 0
# ============================================================
# Men-submit rantai auto-produksi supaya "sekali jalan" dari raw material -> finished goods:
#   1) submit Work Order (Draft)
#   2) submit SE "Material Transfer for Manufacture"  -> Script #1 (Before Validate) menambal kekurangan
#   3) submit SE "Manufacture"  -> WO Completed, FG masuk Stores
#
# Lingkup: WO Draft hasil auto-produksi dengan planned_start_date >= 2026-10-17 (go-live),
# yang masih punya SE Manufacture berstatus Draft. Idempoten (WO Completed dilewati).
# Per-WO transaksional: kalau satu WO gagal (mis. plug throw karena valuation tak ada) ->
# rollback WO itu saja, log, lanjut WO lain. safe_exec: pakai f-string, frappe.db.sql SELECT OK.

# v2 (2026-11-06): frappe.log_error(title=..., message=...) -- v1 menaruh teks panjang sebagai judul
# (maks 140 karakter) -> CharacterLengthExceededError. Log gagal per WO maks 1x/jam (anti-spam tiap tick).

# PATCH 02 Des 2026 (port dari sinona) — JAM POSTING = JAM PENGESAHAN.
# Sebelumnya kedua Stock Entry disahkan dengan jam posting bawaan (jam saat DRAFT dibuat). Kalau di
# sela itu ada produksi lain yang memakai bahan sama, dokumen jadi "bertanggal mundur" dan ditolak:
#   "X units of <bahan> needed in Stores on <waktu> for <Stock Entry lain>"
# Sekarang tepat sebelum disahkan, tanggal & jam posting kedua Stock Entry diisi waktu SAAT INI
# (detik utuh), sehingga tidak pernah mundur dan auto adjust menilai stok terkini.

CUTOFF = "2026-11-02"
processed = []
failed = []
since = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-1)

wos = frappe.db.sql("""
    SELECT w.name AS name
    FROM `tabWork Order` w
    WHERE w.docstatus = 0
      AND w.status = 'Draft'
      AND w.planned_start_date >= %s
      AND DATE(w.planned_start_date) <= CURDATE()
      AND EXISTS (
          SELECT 1 FROM `tabStock Entry` m
          WHERE m.work_order = w.name
            AND m.purpose = 'Manufacture'
            AND m.docstatus = 0
      )
""", CUTOFF, as_dict=True)

for r in wos:
    name = r["name"]
    try:
        wo = frappe.get_doc("Work Order", name)
        if wo.docstatus == 0:
            wo.submit()

        # jam pengesahan WO ini: detik utuh, dipakai untuk Transfer dan Manufacture
        sekarang = str(frappe.utils.now_datetime())
        tgl_sah = sekarang[0:10]
        jam_sah = sekarang[11:19]

        # 2) Transfer for Manufacture (plug jalan via Script #1 saat validate)
        for se in frappe.get_all("Stock Entry",
                filters={"work_order": name, "purpose": "Material Transfer for Manufacture", "docstatus": 0},
                fields=["name"]):
            d = frappe.get_doc("Stock Entry", se["name"])
            d.set_posting_time = 1
            d.posting_date = tgl_sah
            d.posting_time = jam_sah
            d.submit()

        # 3) Manufacture -> WO Completed
        for se in frappe.get_all("Stock Entry",
                filters={"work_order": name, "purpose": "Manufacture", "docstatus": 0},
                fields=["name"]):
            d = frappe.get_doc("Stock Entry", se["name"])
            d.set_posting_time = 1
            d.posting_date = tgl_sah
            d.posting_time = jam_sah
            d.submit()

        frappe.db.commit()
        processed.append(name)
    except Exception as e:
        frappe.db.rollback()
        failed.append(name)
        title = "Auto Complete Produksi GAGAL " + name
        if not frappe.db.exists("Error Log", {"method": title, "creation": [">", since]}):
            frappe.log_error(title=title, message=str(e)[:2000])
            frappe.db.commit()

if processed:
    frappe.log_error(title="Auto Complete Produksi", message=f"Processed: {processed} | Failed: {failed}")
