try:
    employee = frappe.form_dict.get("employee")
    hr_nama = frappe.form_dict.get("hr_nama")
    status = "Present"
    if not employee or not hr_nama:
        doc = frappe.get_doc({
            "doctype": "Attendance",
            "employee": employee,
            "employee_name": hr_nama,
            "status":status,
            "attendance_date":  frappe.utils.today(),
            "company":"NGABASO97"
            
            # "timestamp": now()  # jika ada field timestamp
        })
        doc.insert(ignore_permissions=True)  # Simpan meskipun user biasa
        doc.submit()
        frappe.db.commit()
        frappe.response['message'] = f"{doc.name}"

except frappe.ValidationError as ve:
    # Jika ada validasi dari frappe.throw()
    frappe.response['message'] = f"Validation Error: {ve}"
except Exception as e:
    # Error lain
    frappe.response['message'] = f"Error: {str(e)}"
