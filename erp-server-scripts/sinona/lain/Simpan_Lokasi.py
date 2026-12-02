try:
    lat = frappe.form_dict.get("lat")
    lon = frappe.form_dict.get("lon")
    alamat = frappe.form_dict.get("alamat")

    if not lat or not lon:
        frappe.throw("Latitude dan Longitude harus diisi.")

    doc = frappe.get_doc({
        "doctype": "Tracking Location by Check Harga",
        "lat": lat,
        "lon": lon,
        "alamat": alamat,
        "user": frappe.session.user
        # "timestamp": now()  # jika ada field timestamp
    })
    doc.insert(ignore_permissions=True)  # Simpan meskipun user biasa
    frappe.db.commit()
    frappe.response['message'] = "success"

except frappe.ValidationError as ve:
    # Jika ada validasi dari frappe.throw()
    frappe.response['message'] = f"Validation Error: {ve}"
except Exception as e:
    # Error lain
    frappe.response['message'] = f"Error: {str(e)}"
