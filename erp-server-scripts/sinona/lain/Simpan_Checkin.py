try:
    employee = frappe.form_dict.get("employee")
    hr_nama = frappe.form_dict.get("hr_nama")
    attendance = frappe.form_dict.get("attendance")
    log_type =  frappe.form_dict.get("log_type")
    device_id =  frappe.form_dict.get("device_id")
    lat = frappe.form_dict.get("lat")
    lon = frappe.form_dict.get("lon")
    alamat = frappe.form_dict.get("alamat")
    abs_code = frappe.form_dict.get("abs_code")
    selfie_image = frappe.form_dict.get("selfie_image")
    remarks = frappe.form_dict.get("remarks")
    
    if attendance:
        doc = frappe.get_doc({
            "doctype": "Employee Checkin",
            "employee": employee,
            "employee_name": hr_nama,
            "log_type":log_type,
            "device_id":device_id,
            "attendance":attendance,
            "skip_auto_attendance":0,
            "geo_latitude":lat,
            "geo_longitude":lon,
            "lokasi_absen":alamat,
            "warehouse":alamat,
            "abs_code":abs_code,
            "selfie_image":selfie_image,
            "remarks":remarks,
            "company":"NGABASO97"
            
            # "timestamp": now()  # jika ada field timestamp
        })
        doc.insert(ignore_permissions=True)  # Simpan meskipun user biasa
        # doc.submit()
        frappe.db.commit()
        frappe.response['message'] = f"{doc.name}"

except frappe.ValidationError as ve:
    # Jika ada validasi dari frappe.throw()
    frappe.response['message'] = f"Validation Error: {ve}"
except Exception as e:
    # Error lain
    frappe.response['message'] = f"Error: {str(e)}"
