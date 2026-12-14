from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, abort, current_app, send_file, send_from_directory, Response
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
import json
import csv
import io
from auth_helpers import (
    require_login, require_role, require_permission, get_current_user,
    has_permission, get_user_permissions, audit, ROLES, PERMISSIONS,
    ROLE_DEFAULTS, CONFIGURABLE_PERMISSIONS, hash_password,
)
from database import query_one, query_all, execute, get_cursor
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename
import uuid

manager_bp = Blueprint("manager", __name__)
def M():
    return get_current_user()


@manager_bp.route("/profile")
@require_role("MANAGER")
def profile():
    return render_template("profile.html", user=M())

def _perm_scope(role, code):
    return ROLE_DEFAULTS.get(role, {}).get(code, "no_access")


# ---------------- Dashboard ----------------
@manager_bp.route("/dashboard")
@require_role("MANAGER")
def dashboard():
    u = get_current_user()
    stats = {
        "total_shops": query_one("SELECT COUNT(*) c FROM shop WHERE deleted_at IS NULL")["c"],
        "occupied_shops": query_one("SELECT COUNT(*) c FROM shop WHERE status='OCCUPIED' AND deleted_at IS NULL")["c"],
        "total_owners": query_one("SELECT COUNT(*) c FROM `user` WHERE role='OWNER' AND deleted_at IS NULL")["c"],
        "total_tenants": query_one("SELECT COUNT(*) c FROM `user` WHERE role='TENANT' AND deleted_at IS NULL")["c"],
        "total_staff": query_one("SELECT COUNT(*) c FROM staff s JOIN `user` u ON u.id=s.user_id WHERE u.role='STAFF' AND u.deleted_at IS NULL")["c"],
    }
    stats["vacant_shops"] = stats["total_shops"] - stats["occupied_shops"]
    payments = query_one("SELECT COALESCE(SUM(CASE WHEN status='COMPLETED' THEN amount WHEN status='REFUNDED' THEN -amount ELSE 0 END),0) s FROM payment")
    stats["rent_collected"] = float(payments["s"])
    stats["pending_rent"] = float(sum((invoice["balance_due"] for invoice in _invoice_balance_rows()
                                      if invoice["status"] not in ("DRAFT", "VOIDED", "PAID")), Decimal("0.00")))
    te = query_one("SELECT COALESCE(SUM(amount),0) s FROM expense WHERE status='PAID'")
    stats["total_expenses"] = float(te["s"])
    pe = query_one("SELECT COALESCE(SUM(amount),0) s FROM expense WHERE status='PENDING'")
    stats["pending_expenses"] = float(pe["s"])
    tt = query_one("SELECT COUNT(*) c FROM maintenance_ticket")["c"]
    pt = query_one("SELECT COUNT(*) c FROM maintenance_ticket WHERE status IN ('OPEN','ASSIGNED','IN_PROGRESS','ON_HOLD')")["c"]
    stats["total_tickets"] = tt
    stats["pending_tickets"] = pt
    dashboard_shops = query_all("SELECT id,shop_number,name,floor,status,monthly_rent FROM shop WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT 6")
    net = stats["rent_collected"] - stats["total_expenses"]
    first_month = datetime.now().replace(day=1)
    month_starts = []
    cursor_month = first_month
    for _ in range(5):
        cursor_month = (cursor_month - timedelta(days=1)).replace(day=1)
    for _ in range(6):
        month_starts.append(cursor_month)
        if cursor_month.month == 12:
            cursor_month = cursor_month.replace(year=cursor_month.year + 1, month=1)
        else:
            cursor_month = cursor_month.replace(month=cursor_month.month + 1)
    start_period = month_starts[0].strftime("%Y-%m-01")
    payment_months = query_all("""
        SELECT DATE_FORMAT(payment_date,'%%Y-%%m') AS period,
          SUM(CASE WHEN status='COMPLETED' THEN amount WHEN status='REFUNDED' THEN -amount ELSE 0 END) AS total
        FROM payment WHERE payment_date>=%s GROUP BY DATE_FORMAT(payment_date,'%%Y-%%m')
    """, (start_period,))
    expense_months = query_all("""
        SELECT DATE_FORMAT(COALESCE(paid_at,date),'%%Y-%%m') AS period,SUM(amount) AS total
        FROM expense WHERE status='PAID' AND COALESCE(paid_at,date)>=%s GROUP BY DATE_FORMAT(COALESCE(paid_at,date),'%%Y-%%m')
    """, (start_period,))
    payment_by_month = {row["period"]: float(row["total"] or 0) for row in payment_months}
    expense_by_month = {row["period"]: float(row["total"] or 0) for row in expense_months}
    chart_labels = [month.strftime("%b %Y") for month in month_starts]
    chart_keys = [month.strftime("%Y-%m") for month in month_starts]
    return render_template("manager/dashboard.html", user=u, stats=stats, net=net,
                           chart_labels=chart_labels,
                           chart_rent=[payment_by_month.get(key, 0) for key in chart_keys],
                           chart_expenses=[expense_by_month.get(key, 0) for key in chart_keys],
                           dashboard_shops=dashboard_shops,
                           can_customize_dashboard=has_permission(u, "CUSTOMIZE_DASHBOARD"),
                           can_edit_dashboard_records=has_permission(u, "EDIT_DASHBOARD_RECORDS"))


@manager_bp.route("/dashboard/layout", methods=["GET", "POST"])
@require_permission("CUSTOMIZE_DASHBOARD")
def dashboard_layout():
    u = M()
    widgets_by_role = {
        "MANAGER": ["manager-stats", "manager-charts", "manager-financial-summary", "manager-records"],
        "OWNER": ["owner-stats", "owner-shop-records"],
        "TENANT": ["tenant-stats", "tenant-features", "tenant-shop-info", "tenant-tickets"],
        "STAFF": ["staff-stats", "staff-features", "staff-tickets"],
    }
    allowed = widgets_by_role.get(u["role"], [])
    if request.method == "GET":
        saved = query_one("SELECT layout_json FROM user_dashboard_layout WHERE user_id=%s", (u["id"],))
        layout = saved["layout_json"] if saved else [{"id": widget, "visible": True} for widget in allowed]
        if isinstance(layout, str):
            try:
                layout = json.loads(layout)
            except (TypeError, ValueError):
                layout = allowed
        entries = {}
        ordered = []
        for item in layout if isinstance(layout, list) else []:
            if isinstance(item, dict) and item.get("id") in allowed and item["id"] not in entries:
                entries[item["id"]] = bool(item.get("visible", True))
                ordered.append(item["id"])
        ordered.extend(widget for widget in allowed if widget not in entries)
        layout = [{"id": widget, "visible": entries.get(widget, True)} for widget in ordered]
        return jsonify({"widgets": layout})

    payload = request.get_json(silent=True) or {}
    layout = payload.get("widgets")
    if (not isinstance(layout, list) or not layout
            or any(not isinstance(item, dict) or not isinstance(item.get("id"), str)
                   or item["id"] not in allowed or not isinstance(item.get("visible"), bool) for item in layout)
            or len({item["id"] for item in layout if isinstance(item, dict) and isinstance(item.get("id"), str)}) != len(layout)):
        return jsonify({"ok": False, "error": "Invalid dashboard layout."}), 400
    if not any(item["visible"] for item in layout):
        return jsonify({"ok": False, "error": "At least one dashboard card must remain visible."}), 400
    present = {item["id"] for item in layout}
    layout.extend({"id": widget, "visible": True} for widget in allowed if widget not in present)
    execute("""
        INSERT INTO user_dashboard_layout (user_id,layout_json) VALUES (%s,%s)
        ON DUPLICATE KEY UPDATE layout_json=VALUES(layout_json)
    """, (u["id"], json.dumps(layout)), commit=True)
    audit("DASHBOARD_LAYOUT_UPDATE", "Dashboard", record_id=u["id"], new=",".join(item["id"] for item in layout))
    return jsonify({"ok": True, "widgets": layout})


@manager_bp.route("/dashboard/records/shops/<sid>", methods=["POST"])
@require_role("MANAGER")
@require_permission("EDIT_DASHBOARD_RECORDS")
def dashboard_shop_update(sid):
    shop = query_one("SELECT id FROM shop WHERE id=%s AND deleted_at IS NULL", (sid,))
    if not shop:
        abort(404)
    name = (request.form.get("name") or "").strip()
    floor = (request.form.get("floor") or "").strip()
    if not name or not floor:
        flash("Shop name and floor are required.", "danger")
        return redirect(url_for("manager.dashboard"))
    execute("UPDATE shop SET name=%s,floor=%s WHERE id=%s", (name, floor, sid), commit=True)
    audit("DASHBOARD_SHOP_EDIT", "Shops", record_id=sid, new=name)
    flash("Dashboard shop record updated.", "success")
    return redirect(url_for("manager.dashboard"))


# ---------------- Shops ----------------
@manager_bp.route("/shops")
@require_role("MANAGER")
def shops():
    u = M()
    shops = query_all("SELECT * FROM shop WHERE deleted_at IS NULL ORDER BY shop_number")
    return render_template("manager/shops.html", user=u, shops=shops)


@manager_bp.route("/shops/add", methods=["GET", "POST"])
@require_permission("ADD_MODIFY_ALL_RECORDS")
def shop_add():
    u = M()
    if request.method == "GET":
        return redirect(url_for("manager.shops") + "#add-shop")
    if request.method == "POST":
        data = (
            request.form.get("shop_number"), request.form.get("name"),
            request.form.get("floor"), request.form.get("wing"),
            request.form.get("area_sq_ft"), request.form.get("shop_type"),
            request.form.get("monthly_rent"), request.form.get("security_deposit"),
            request.form.get("status"), request.form.get("description"),
        )
        execute(
            "INSERT INTO shop (id,shop_number,name,floor,wing,area_sq_ft,shop_type,monthly_rent,security_deposit,status,description) VALUES (UUID(),%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            data, commit=True)
        audit("SHOP_ADD", "Shops", new=request.form.get("shop_number"))
        flash("Shop added.", "success")
        return redirect(url_for("manager.shops"))
    return redirect(url_for("manager.shops"))


@manager_bp.route("/shops/<sid>/edit", methods=["GET", "POST"])
@require_permission("ADD_MODIFY_ALL_RECORDS")
def shop_edit(sid):
    u = M()
    shop = query_one("SELECT * FROM shop WHERE id=%s AND deleted_at IS NULL", (sid,))
    if not shop:
        abort(404)
    if request.method == "POST":
        prev = str(shop)
        execute(
            "UPDATE shop SET shop_number=%s,name=%s,floor=%s,wing=%s,area_sq_ft=%s,shop_type=%s,monthly_rent=%s,security_deposit=%s,status=%s,description=%s WHERE id=%s",
            (request.form.get("shop_number"), request.form.get("name"), request.form.get("floor"),
             request.form.get("wing"), request.form.get("area_sq_ft"), request.form.get("shop_type"),
             request.form.get("monthly_rent"), request.form.get("security_deposit"),
             request.form.get("status"), request.form.get("description"), sid),
            commit=True)
        audit("SHOP_EDIT", "Shops", record_id=sid, previous=prev, new=request.form.get("shop_number"))
        flash("Shop updated.", "success")
        return redirect(url_for("manager.shops"))
    return render_template("manager/shop_form.html", user=u, shop=shop)


@manager_bp.route("/shops/<sid>/delete", methods=["POST"])
@require_permission("ADD_MODIFY_ALL_RECORDS")
def shop_delete(sid):
    execute("UPDATE shop SET deleted_at=NOW() WHERE id=%s", (sid,), commit=True)
    audit("SHOP_DELETE", "Shops", record_id=sid)
    flash("Shop archived.", "success")
    return redirect(url_for("manager.shops"))


# ---------------- Owners ----------------
@manager_bp.route("/owners")
@require_role("MANAGER")
def owners():
    u = M()
    owners = query_all("SELECT u.*, so.shop_id, so.ownership_percentage FROM `user` u LEFT JOIN shop_owner so ON so.owner_id=u.id WHERE u.role='OWNER' AND u.deleted_at IS NULL ORDER BY u.full_name")
    return render_template("manager/owners.html", user=u, owners=owners)


@manager_bp.route("/owners/add", methods=["GET", "POST"])
@require_permission("ADD_MODIFY_ALL_RECORDS")
def owner_add():
    u = M()
    if request.method == "GET":
        return redirect(url_for("manager.owners") + "#add-owner")
    if request.method == "POST":
        email = request.form.get("email")
        full_name = request.form.get("full_name")
        phone = request.form.get("phone")
        password = request.form.get("password") or "Complexos@2026"
        if query_one("SELECT id FROM `user` WHERE email=%s", (email,)):
            flash("Email exists.", "danger")
            return redirect(url_for("manager.owners") + "#add-owner")
        execute(
            "INSERT INTO `user` (id,email,phone,password_hash,full_name,role,status) VALUES (UUID(),%s,%s,%s,%s,'OWNER','ACTIVE')",
            (email, phone, hash_password(password), full_name), commit=True)
        audit("OWNER_ADD", "Owners", new=email)
        flash("Owner added.", "success")
        return redirect(url_for("manager.owners"))
    return redirect(url_for("manager.owners"))


# ---------------- Tenants ----------------
@manager_bp.route("/tenants")
@require_role("MANAGER")
def tenants():
    u = M()
    tenants = query_all("SELECT u.*, st.shop_id FROM `user` u LEFT JOIN shop_tenant st ON st.tenant_id=u.id AND st.is_active=1 WHERE u.role='TENANT' AND u.deleted_at IS NULL ORDER BY u.full_name")
    return render_template("manager/tenants.html", user=u, tenants=tenants)


@manager_bp.route("/tenants/add", methods=["GET", "POST"])
@require_permission("ADD_MODIFY_ALL_RECORDS")
def tenant_add():
    u = M()
    if request.method == "GET":
        return redirect(url_for("manager.tenants") + "#add-tenant")
    if request.method == "POST":
        email = request.form.get("email")
        full_name = request.form.get("full_name")
        phone = request.form.get("phone")
        password = request.form.get("password") or "Complexos@2026"
        if query_one("SELECT id FROM `user` WHERE email=%s", (email,)):
            flash("Email exists.", "danger")
            return redirect(url_for("manager.tenants") + "#add-tenant")
        execute(
            "INSERT INTO `user` (id,email,phone,password_hash,full_name,role,status) VALUES (UUID(),%s,%s,%s,%s,'TENANT','ACTIVE')",
            (email, phone, hash_password(password), full_name), commit=True)
        audit("TENANT_ADD", "Tenants", new=email)
        flash("Tenant added.", "success")
        return redirect(url_for("manager.tenants"))
    return redirect(url_for("manager.tenants"))


# ---------------- Staff ----------------
@manager_bp.route("/staff")
@require_role("MANAGER")
@require_permission("MANAGE_EMPLOYEES")
def staff_list():
    u = M()
    staff = query_all("SELECT u.*, s.employee_number, s.designation, s.department, s.base_salary FROM `user` u JOIN staff s ON s.user_id=u.id WHERE u.role='STAFF' AND u.deleted_at IS NULL ORDER BY u.full_name")
    return render_template("manager/staff.html", user=u, staff=staff)


@manager_bp.route("/staff/add", methods=["GET", "POST"])
@require_permission("MANAGE_EMPLOYEES")
def staff_add():
    u = M()
    if request.method == "GET":
        return redirect(url_for("manager.staff_list") + "#add-staff")
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip() or None
        emp_no = (request.form.get("employee_number") or "").strip() or None
        designation = (request.form.get("designation") or "").strip() or None
        department = (request.form.get("department") or "").strip() or None
        salary_value = (request.form.get("base_salary") or "").strip()
        password = request.form.get("password") or ""
        values = request.form

        if not email or not full_name or not password or not emp_no:
            flash("Name, email, employee number, and password are required.", "danger")
            return redirect(url_for("manager.staff_list") + "#add-staff")
        if len(password) < current_app.config["MIN_PASSWORD_LENGTH"]:
            flash("Password is too short.", "danger")
            return redirect(url_for("manager.staff_list") + "#add-staff")

        try:
            base_salary = float(salary_value) if salary_value else None
            if base_salary is not None and base_salary < 0:
                raise ValueError
        except ValueError:
            flash("Enter a valid non-negative base salary.", "danger")
            return redirect(url_for("manager.staff_list") + "#add-staff")

        if query_one("SELECT id FROM `user` WHERE email=%s", (email,)):
            flash("Email exists.", "danger")
            return redirect(url_for("manager.staff_list") + "#add-staff")
        if query_one("SELECT id FROM staff WHERE employee_number=%s", (emp_no,)):
            flash("Employee number already exists.", "danger")
            return redirect(url_for("manager.staff_list") + "#add-staff")
        with get_cursor(commit=True) as cur:
            cur.execute(
                "INSERT INTO `user` (id,email,phone,password_hash,full_name,role,status) VALUES (UUID(),%s,%s,%s,%s,'STAFF','ACTIVE')",
                (email, phone, hash_password(password), full_name))
            cur.execute("SELECT id FROM `user` WHERE email=%s", (email,))
            user = cur.fetchone()
            cur.execute("INSERT INTO staff (id,user_id,employee_number,designation,department,base_salary) VALUES (UUID(),%s,%s,%s,%s,%s)",
                        (user["id"], emp_no, designation, department, base_salary))
        audit("STAFF_ADD", "Staff", new=email)
        flash("Staff added.", "success")
        return redirect(url_for("manager.staff_list"))
    return redirect(url_for("manager.staff_list"))


# ---------------- Rent / Invoices ----------------
def _invoice_balance_rows(owner_id=None, overdue_only=False):
    conditions, params = [], []
    if owner_id:
        conditions.append("ri.owner_id=%s")
        params.append(owner_id)
    if overdue_only:
        conditions.append("ri.due_date<CURDATE()")
        conditions.append("ri.status NOT IN ('DRAFT','PAID','VOIDED')")
    where_sql = " WHERE " + " AND ".join(conditions) if conditions else ""
    rows = query_all("""
        SELECT ri.*,s.shop_number,t.full_name AS tenant_name,
          COALESCE((SELECT SUM(CASE WHEN p.status='REFUNDED' THEN -pa.amount ELSE pa.amount END) FROM payment_allocation pa JOIN payment p ON p.id=pa.payment_id
            WHERE pa.invoice_id=ri.id AND p.status IN ('COMPLETED','REFUNDED')),0) +
          COALESCE((SELECT SUM(CASE WHEN p.status='REFUNDED' THEN -p.amount ELSE p.amount END) FROM payment p WHERE p.invoice_id=ri.id AND p.status IN ('COMPLETED','REFUNDED')
            AND NOT EXISTS (SELECT 1 FROM payment_allocation any_pa WHERE any_pa.payment_id=p.id)),0) AS paid_amount
        FROM rent_invoice ri JOIN shop s ON s.id=ri.shop_id JOIN `user` t ON t.id=ri.tenant_id
    """ + where_sql + " ORDER BY ri.due_date DESC", tuple(params))
    for row in rows:
        row["balance_due"] = max(Decimal(str(row["amount"])) + Decimal(str(row["late_fee"] or 0))
                                  - Decimal(str(row["paid_amount"] or 0)), Decimal("0.00"))
        due_date = row["due_date"].date() if hasattr(row["due_date"], "date") else row["due_date"]
        row["display_status"] = "OVERDUE" if row["balance_due"] > 0 and due_date < datetime.now().date() else row["status"]
    return rows


@manager_bp.route("/rent")
@require_permission("RENT_INVOICES")
def rent():
    u = M()
    invoices = _invoice_balance_rows(u["id"] if u["role"] == "OWNER" else None)
    return render_template("manager/rent.html", user=u, invoices=invoices,
                           can_edit_status=has_permission(u, "COLLECT_RENT"))


@manager_bp.route("/rent/<invoice_id>/status", methods=["POST"])
@require_role("MANAGER", "OWNER")
@require_permission("COLLECT_RENT")
def rent_status_update(invoice_id):
    u = M()
    new_status = (request.form.get("status") or "").strip().upper()
    allowed_statuses = {"DRAFT", "SENT", "PAID", "PARTIAL", "OVERDUE", "VOIDED"}
    if new_status not in allowed_statuses:
        flash("Choose a valid rent invoice status.", "danger")
        return redirect(url_for("manager.rent"))

    invoice = query_one("SELECT id, invoice_number, owner_id, status FROM rent_invoice WHERE id=%s", (invoice_id,))
    if not invoice:
        abort(404)
    if u["role"] == "OWNER" and str(invoice["owner_id"]) != str(u["id"]):
        abort(403)
    if invoice["status"] != new_status:
        execute("UPDATE rent_invoice SET status=%s WHERE id=%s", (new_status, invoice_id), commit=True)
        audit("RENT_INVOICE_STATUS_UPDATE", "Rent", record_id=invoice_id,
              previous=invoice["status"], new=f"{new_status} · {invoice['invoice_number']}")
        flash("Rent invoice status updated.", "success")
    return redirect(url_for("manager.rent"))


@manager_bp.route("/rent/reminders/overdue", methods=["POST"])
@require_role("MANAGER", "OWNER")
@require_permission("COLLECT_RENT")
def overdue_rent_reminders():
    u = M()
    invoices = _invoice_balance_rows(u["id"] if u["role"] == "OWNER" else None, overdue_only=True)
    sent = 0
    for invoice in invoices:
        if invoice["balance_due"] <= 0:
            continue
        prior = query_one("""
            SELECT id FROM notification WHERE user_id=%s AND title='Overdue rent reminder'
              AND message LIKE %s AND DATE(created_at)=CURDATE() LIMIT 1
        """, (invoice["tenant_id"], "%" + invoice["invoice_number"] + "%"))
        if prior:
            continue
        execute("INSERT INTO notification (id,user_id,title,message,type) VALUES (UUID(),%s,%s,%s,'WARNING')",
                (invoice["tenant_id"], "Overdue rent reminder",
                 f"Invoice {invoice['invoice_number']} for shop {invoice['shop_number']} has ₹{invoice['balance_due']:,.2f} outstanding. Please contact management to arrange payment."),
                commit=True)
        sent += 1
    flash(f"Sent {sent} overdue rent reminder(s). Reminders are limited to one per invoice each day.", "success")
    audit("OVERDUE_RENT_REMINDERS", "Rent", new=f"{sent} notifications")
    return redirect(url_for("manager.rent"))


@manager_bp.route("/leases")
@require_permission("LEASE_AGREEMENTS")
def leases():
    u = M()
    leases = query_all("SELECT la.*, s.shop_number, o.full_name AS owner_name, t.full_name AS tenant_name FROM lease_agreement la JOIN shop s ON s.id=la.shop_id JOIN `user` o ON o.id=la.owner_id JOIN `user` t ON t.id=la.tenant_id ORDER BY la.created_at DESC")
    return render_template("manager/leases.html", user=u, leases=leases)


@manager_bp.route("/invoices")
@require_permission("RENT_INVOICES")
def invoices():
    u = M()
    owner_filter = "WHERE ri.owner_id=%s" if u["role"] == "OWNER" else ""
    invoices = query_all("""
        SELECT ri.*, s.shop_number, t.full_name AS tenant_name,
          COALESCE((SELECT SUM(CASE WHEN pa.id IS NOT NULL THEN pa.amount ELSE p.amount END)
            FROM payment p LEFT JOIN payment_allocation pa ON pa.payment_id=p.id AND pa.invoice_id=ri.id
            WHERE p.status IN ('COMPLETED','REFUNDED') AND (pa.id IS NOT NULL OR (p.invoice_id=ri.id AND NOT EXISTS
              (SELECT 1 FROM payment_allocation any_pa WHERE any_pa.payment_id=p.id)))),0) AS paid_amount
        FROM rent_invoice ri JOIN shop s ON s.id=ri.shop_id JOIN `user` t ON t.id=ri.tenant_id
    """ + owner_filter + """
        ORDER BY ri.created_at DESC
    """, (u["id"],) if u["role"] == "OWNER" else ())
    for invoice in invoices:
        invoice["balance_due"] = max(Decimal(str(invoice["amount"])) + Decimal(str(invoice["late_fee"] or 0))
                                     - Decimal(str(invoice["paid_amount"] or 0)), Decimal("0.00"))
        due_date = invoice["due_date"].date() if hasattr(invoice["due_date"], "date") else invoice["due_date"]
        invoice["display_status"] = ("OVERDUE" if invoice["balance_due"] > 0 and due_date < datetime.now().date()
                                      and invoice["status"] not in ("DRAFT", "VOIDED") else invoice["status"])
    return render_template("manager/invoices.html", user=u, invoices=invoices,
                           can_collect=has_permission(u, "COLLECT_RENT"))


@manager_bp.route("/invoices/<invoice_id>/payments/add", methods=["POST"])
@require_role("MANAGER", "OWNER")
@require_permission("COLLECT_RENT")
def invoice_payment_add(invoice_id):
    u = M()
    try:
        amount = Decimal((request.form.get("amount") or "").strip())
    except (InvalidOperation, TypeError):
        amount = Decimal("0")
    method = (request.form.get("method") or "").strip().upper()
    reference = (request.form.get("reference") or "").strip() or None
    if (not amount.is_finite() or amount <= 0 or amount >= Decimal("10000000000")
            or amount.as_tuple().exponent < -2 or method not in ("CASH", "BANK_TRANSFER", "UPI", "CARD", "CHEQUE", "OTHER")
            or (reference and len(reference) > 255)):
        flash("Enter a valid amount, payment method, and reference.", "danger")
        return redirect(url_for("manager.invoices"))

    payment_id = str(uuid.uuid4())
    payment_number = "PAY-" + uuid.uuid4().hex[:12].upper()
    journal_id = None
    try:
        with get_cursor(commit=True) as cur:
            cur.execute("SELECT * FROM rent_invoice WHERE id=%s FOR UPDATE", (invoice_id,))
            invoice = cur.fetchone()
            if not invoice:
                abort(404)
            if u["role"] == "OWNER" and str(invoice["owner_id"]) != str(u["id"]):
                abort(403)
            if invoice["status"] in ("DRAFT", "VOIDED"):
                flash("Payments cannot be recorded against draft or voided invoices.", "danger")
                return redirect(url_for("manager.invoices"))
            cur.execute("""
                SELECT COALESCE(SUM(CASE WHEN p.status='REFUNDED' THEN -pa.amount ELSE pa.amount END),0) AS allocated
                FROM payment_allocation pa JOIN payment p ON p.id=pa.payment_id
                WHERE pa.invoice_id=%s AND p.status IN ('COMPLETED','REFUNDED')
            """, (invoice_id,))
            allocated = Decimal(str(cur.fetchone()["allocated"] or 0))
            cur.execute("""
                SELECT COALESCE(SUM(CASE WHEN p.status='REFUNDED' THEN -p.amount ELSE p.amount END),0) AS legacy_paid FROM payment p
                WHERE p.invoice_id=%s AND p.status IN ('COMPLETED','REFUNDED')
                  AND NOT EXISTS (SELECT 1 FROM payment_allocation pa WHERE pa.payment_id=p.id)
            """, (invoice_id,))
            legacy_paid = Decimal(str(cur.fetchone()["legacy_paid"] or 0))
            paid = allocated + legacy_paid
            total_due = Decimal(str(invoice["amount"])) + Decimal(str(invoice["late_fee"] or 0))
            balance = total_due - paid
            if balance <= 0 or amount > balance:
                flash("Payment amount cannot exceed the invoice's remaining balance.", "danger")
                return redirect(url_for("manager.invoices"))

            cur.execute("""
                INSERT INTO payment (id,payment_number,invoice_id,tenant_id,amount,payment_date,method,reference,status)
                VALUES (%s,%s,%s,%s,%s,NOW(),%s,%s,'COMPLETED')
            """, (payment_id, payment_number, invoice_id, invoice["tenant_id"], amount, method, reference))
            cur.execute("INSERT INTO payment_allocation (id,payment_id,invoice_id,amount) VALUES (UUID(),%s,%s,%s)",
                        (payment_id, invoice_id, amount))
            new_status = "PAID" if paid + amount == total_due else "PARTIAL"
            cur.execute("UPDATE rent_invoice SET status=%s WHERE id=%s", (new_status, invoice_id))
            cur.execute("""
                INSERT INTO notification (id,user_id,title,message,type)
                VALUES (UUID(),%s,'Rent payment received',%s,'SUCCESS')
            """, (invoice["tenant_id"], f"Payment of ₹{amount:,.2f} was recorded for invoice {invoice['invoice_number']}."))

            # Automatically post the cash receipt to the existing double-entry ledger when its standard accounts exist.
            cur.execute("SELECT account_code,id,type FROM accounting_account WHERE account_code IN ('AST-001','INC-001') AND is_active=1")
            ledger_by_code = {row["account_code"]: row for row in cur.fetchall()}
            if "AST-001" in ledger_by_code and "INC-001" in ledger_by_code:
                journal_id = str(uuid.uuid4())
                cur.execute("INSERT INTO accounting_transaction (id,transaction_number,date,reference,description,status) VALUES (%s,%s,NOW(),%s,%s,'POSTED')",
                            (journal_id, "JRN-" + uuid.uuid4().hex[:12].upper(), payment_number,
                             f"Rent payment received for {invoice['invoice_number']}"))
                for code, debit, credit in (("AST-001", amount, 0), ("INC-001", 0, amount)):
                    account = ledger_by_code[code]
                    cur.execute("INSERT INTO journal_entry (id,transaction_id,account_id,debit,credit,description,created_by) VALUES (UUID(),%s,%s,%s,%s,%s,%s)",
                                (journal_id, account["id"], debit, credit, f"Rent payment {payment_number}", u["id"]))
                    is_normal_debit = account["type"] in ("ASSET", "EXPENSE")
                    delta = amount if is_normal_debit == (debit > 0) else -amount
                    cur.execute("UPDATE accounting_account SET balance=balance+%s WHERE id=%s", (delta, account["id"]))
    except HTTPException:
        raise
    except Exception:
        current_app.logger.exception("Could not record rent payment for invoice %s", invoice_id)
        flash("The payment could not be recorded. Please retry or contact an administrator.", "danger")
        return redirect(url_for("manager.invoices"))

    audit("RENT_PAYMENT_ADD", "Payments", record_id=payment_id,
          new=f"{payment_number} · ₹{amount:.2f} · {method} · {invoice['invoice_number']}")
    if journal_id:
        audit("ACCOUNTING_TRANSACTION_POST", "Accounting", record_id=journal_id,
              new=f"Rent receipt {payment_number} · Dr ₹{amount:.2f} / Cr ₹{amount:.2f}")
    flash("Payment recorded and allocated to the invoice.", "success")
    return redirect(url_for("manager.invoices"))


@manager_bp.route("/invoices/<invoice_id>/receipt.pdf")
@require_role("MANAGER", "OWNER", "TENANT")
@require_permission("RENT_INVOICES")
def invoice_receipt(invoice_id):
    """Download a receipt for completed payments allocated to an invoice."""
    invoice = query_one("""
        SELECT ri.*, s.shop_number, s.name AS shop_name,
               (SELECT value FROM system_setting WHERE `key`='app_name' LIMIT 1) AS complex_name,
               t.full_name AS tenant_name, t.email AS tenant_email, t.phone AS tenant_phone,
               o.full_name AS owner_name, o.email AS owner_email, o.phone AS owner_phone
        FROM rent_invoice ri
        JOIN shop s ON s.id=ri.shop_id
        JOIN `user` t ON t.id=ri.tenant_id
        JOIN `user` o ON o.id=ri.owner_id
        WHERE ri.id=%s
    """, (invoice_id,))
    if not invoice:
        abort(404)
    if M()["role"] == "OWNER" and str(invoice["owner_id"]) != str(M()["id"]):
        abort(404)
    if M()["role"] == "TENANT" and str(invoice["tenant_id"]) != str(M()["id"]):
        abort(404)
    if invoice["status"] in ("DRAFT", "VOIDED"):
        abort(409, description="A draft or voided invoice cannot have a payment receipt.")

    payments = query_all("""
        SELECT p.payment_number, p.payment_date, p.method, p.reference, p.status,
               COALESCE(pa.amount, p.amount) AS paid_amount
        FROM payment p
        LEFT JOIN payment_allocation pa ON pa.payment_id=p.id AND pa.invoice_id=%s
        WHERE p.status IN ('COMPLETED','REFUNDED')
          AND (pa.id IS NOT NULL OR (
              p.invoice_id=%s AND NOT EXISTS (
                  SELECT 1 FROM payment_allocation any_pa WHERE any_pa.payment_id=p.id
              )
          ))
        ORDER BY p.payment_date, p.payment_number
    """, (invoice_id, invoice_id))
    if not payments:
        abort(404, description="No completed payments are available for this invoice.")

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

    # Embed a Unicode font so the Indian Rupee symbol renders in common PDF readers.
    font_candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/calibri.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    font_path = next((p for p in font_candidates if p.is_file()), None)
    if font_path is None:
        current_app.logger.error("No Unicode font found for receipt PDF generation")
        abort(500, description="Receipt PDF font is unavailable.")
    if "ReceiptUnicode" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("ReceiptUnicode", str(font_path)))

    def money(value):
        return "₹{:,.2f}".format(Decimal(str(value or 0)))

    def safe(value):
        from xml.sax.saxutils import escape
        return escape(str(value or "—"))

    received = sum((Decimal(str(p["paid_amount"])) * (-1 if p["status"] == "REFUNDED" else 1)
                    for p in payments), Decimal("0.00"))
    total_due = Decimal(str(invoice["amount"])) + Decimal(str(invoice["late_fee"] or 0))
    balance = max(total_due - received, Decimal("0.00"))
    generated = datetime.now().strftime("%d %b %Y %H:%M")
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReceiptTitle", parent=styles["Title"], fontName="ReceiptUnicode", fontSize=17, textColor=colors.HexColor("#173b32"), alignment=TA_CENTER, spaceAfter=5))
    styles.add(ParagraphStyle(name="ReceiptBody", parent=styles["BodyText"], fontName="ReceiptUnicode", fontSize=9, leading=14))
    styles.add(ParagraphStyle(name="ReceiptRight", parent=styles["ReceiptBody"], alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name="ReceiptSmall", parent=styles["ReceiptBody"], fontSize=8, textColor=colors.HexColor("#52645d")))

    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=A4, rightMargin=20*mm, leftMargin=20*mm, topMargin=18*mm, bottomMargin=18*mm,
                            title=f"Receipt {invoice['invoice_number']}", author=invoice["shop_name"])
    story = [
        Paragraph(safe(invoice["complex_name"] or "Commercial Complex"), styles["ReceiptTitle"]),
        Paragraph("RENT PAYMENT RECEIPT", styles["ReceiptTitle"]),
        Spacer(1, 7*mm),
    ]
    details = [
        [Paragraph("<b>Invoice number</b>", styles["ReceiptBody"]), Paragraph(safe(invoice["invoice_number"]), styles["ReceiptBody"]), Paragraph("<b>Receipt date</b>", styles["ReceiptBody"]), Paragraph(generated, styles["ReceiptBody"])],
        [Paragraph("<b>Tenant</b>", styles["ReceiptBody"]), Paragraph(safe(invoice["tenant_name"]), styles["ReceiptBody"]), Paragraph("<b>Shop</b>", styles["ReceiptBody"]), Paragraph(safe(invoice["shop_number"]), styles["ReceiptBody"])],
        [Paragraph("<b>Contact</b>", styles["ReceiptBody"]), Paragraph(safe(invoice["tenant_phone"] or invoice["tenant_email"]), styles["ReceiptBody"]), Paragraph("<b>Owner</b>", styles["ReceiptBody"]), Paragraph(safe(invoice["owner_name"]), styles["ReceiptBody"])],
    ]
    info = Table(details, colWidths=[27*mm, 58*mm, 25*mm, 50*mm])
    info.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#f3f7f5")),("BOX",(0,0),(-1,-1),.5,colors.HexColor("#d8e3de")),("INNERGRID",(0,0),(-1,-1),.3,colors.HexColor("#d8e3de")),("LEFTPADDING",(0,0),(-1,-1),7),("RIGHTPADDING",(0,0),(-1,-1),7),("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7)]))
    story.extend([info, Spacer(1, 8*mm), Paragraph("PAYMENT DETAILS", styles["ReceiptBody"]), Spacer(1, 2*mm)])
    rows = [["Payment #", "Date", "Method", "Reference", "Status", "Amount received"]]
    for payment in payments:
        payment_date = payment["payment_date"].strftime("%d %b %Y") if hasattr(payment["payment_date"], "strftime") else str(payment["payment_date"])
        payment_amount = Decimal(str(payment["paid_amount"])) * (-1 if payment["status"] == "REFUNDED" else 1)
        rows.append([Paragraph(safe(payment["payment_number"]), styles["ReceiptSmall"]), Paragraph(safe(payment_date), styles["ReceiptSmall"]), Paragraph(safe(payment["method"]), styles["ReceiptSmall"]), Paragraph(safe(payment["reference"]), styles["ReceiptSmall"]), Paragraph(safe(payment["status"]), styles["ReceiptSmall"]), Paragraph(money(payment_amount), styles["ReceiptRight"])])
    payment_table = Table(rows, colWidths=[29*mm, 23*mm, 25*mm, 34*mm, 23*mm, 26*mm], repeatRows=1)
    payment_table.setStyle(TableStyle([("FONTNAME",(0,0),(-1,-1),"ReceiptUnicode"),("FONTSIZE",(0,0),(-1,0),8),("BACKGROUND",(0,0),(-1,0),colors.HexColor("#173b32")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.35,colors.HexColor("#d8e3de")),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("LEFTPADDING",(0,0),(-1,-1),5),("RIGHTPADDING",(0,0),(-1,-1),5),("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6)]))
    story.extend([payment_table, Spacer(1, 6*mm)])
    totals = [
        ["Rent amount", money(invoice["amount"])],
        ["Late fee", money(invoice["late_fee"])],
        ["Total amount due", money(total_due)],
        ["Total amount paid", money(received)],
        ["Remaining balance", money(balance)],
        ["Payment status", "PAID" if balance == 0 else "PARTIAL"],
    ]
    totals_table = Table([[Paragraph(safe(label), styles["ReceiptBody"]), Paragraph(value, styles["ReceiptRight"])] for label,value in totals], colWidths=[60*mm, 40*mm], hAlign="RIGHT")
    totals_table.setStyle(TableStyle([("FONTNAME",(0,0),(-1,-1),"ReceiptUnicode"),("LINEBELOW",(0,1),(-1,1),.4,colors.HexColor("#d8e3de")),("LINEBELOW",(0,2),(-1,2),.8,colors.HexColor("#173b32")),("BACKGROUND",(0,4),(-1,4),colors.HexColor("#f3f7f5")),("LEFTPADDING",(0,0),(-1,-1),7),("RIGHTPADDING",(0,0),(-1,-1),7),("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5)]))
    story.extend([totals_table, Spacer(1, 12*mm), Paragraph("Thank you for your payment.", ParagraphStyle(name="Thanks", parent=styles["ReceiptBody"], alignment=TA_CENTER, textColor=colors.HexColor("#173b32"))), Paragraph("Owner contact: " + safe(invoice["owner_phone"] or invoice["owner_email"]), ParagraphStyle(name="Contact", parent=styles["ReceiptSmall"], alignment=TA_CENTER)), Paragraph("Generated " + generated, ParagraphStyle(name="Generated", parent=styles["ReceiptSmall"], alignment=TA_CENTER))])
    doc.build(story)
    stream.seek(0)
    filename = "Receipt-" + "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in invoice["invoice_number"]) + ".pdf"
    return send_file(stream, mimetype="application/pdf", as_attachment=True, download_name=filename)


@manager_bp.route("/payments")
@require_permission("COLLECT_RENT")
def payments():
    u = M()
    owner_scope = "WHERE EXISTS (SELECT 1 FROM rent_invoice ri WHERE ri.owner_id=%s AND (ri.id=p.invoice_id OR EXISTS (SELECT 1 FROM payment_allocation pa WHERE pa.payment_id=p.id AND pa.invoice_id=ri.id)))" if u["role"] == "OWNER" else ""
    payments = query_all("""
        SELECT p.*,t.full_name AS tenant_name,ri.invoice_number
        FROM payment p JOIN `user` t ON t.id=p.tenant_id
        LEFT JOIN rent_invoice ri ON ri.id=p.invoice_id
    """ + owner_scope + " ORDER BY p.payment_date DESC", (u["id"],) if u["role"] == "OWNER" else ())
    return render_template("manager/payments.html", user=u, payments=payments, can_reconcile=True)


@manager_bp.route("/payments/<payment_id>/reconcile", methods=["POST"])
@require_role("MANAGER", "OWNER")
@require_permission("COLLECT_RENT")
def payment_reconcile(payment_id):
    u = M()
    payment = query_one("SELECT * FROM payment WHERE id=%s", (payment_id,))
    if not payment:
        abort(404)
    if u["role"] == "OWNER":
        owned_allocation = query_one("""
            SELECT 1 AS ok FROM payment p
            WHERE p.id=%s AND (
              EXISTS (SELECT 1 FROM rent_invoice ri WHERE ri.id=p.invoice_id AND ri.owner_id=%s)
              OR EXISTS (SELECT 1 FROM payment_allocation pa JOIN rent_invoice ri ON ri.id=pa.invoice_id WHERE pa.payment_id=p.id AND ri.owner_id=%s)
            ) LIMIT 1
        """, (payment_id, u["id"], u["id"]))
        if not owned_allocation:
            abort(404)
    if payment["status"] != "COMPLETED":
        flash("Only completed payments can be reconciled.", "danger")
        return redirect(url_for("manager.payments"))
    if payment["reconciled_at"]:
        flash("This payment is already reconciled.", "warning")
        return redirect(url_for("manager.payments"))
    statement_reference = (request.form.get("statement_reference") or "").strip()
    if not statement_reference or len(statement_reference) > 255:
        flash("Enter the matching bank or cash statement reference.", "danger")
        return redirect(url_for("manager.payments"))
    execute("UPDATE payment SET reconciled_at=NOW(),reconciled_by=%s,statement_reference=%s WHERE id=%s AND reconciled_at IS NULL",
            (u["id"], statement_reference, payment_id), commit=True)
    audit("PAYMENT_RECONCILED", "Payments", record_id=payment_id,
          new=f"{payment['payment_number']} matched to {statement_reference}")
    flash("Payment marked as reconciled.", "success")
    return redirect(url_for("manager.payments"))


@manager_bp.route("/payment-history")
@require_permission("PAYMENT_HISTORY")
def payment_history():
    u = M()
    rows = query_all("SELECT p.*, ri.invoice_number, t.full_name AS tenant_name FROM payment p LEFT JOIN rent_invoice ri ON ri.id=p.invoice_id JOIN `user` t ON t.id=p.tenant_id ORDER BY p.payment_date DESC")
    return render_template("manager/payment_history.html", user=u, rows=rows)


# ---------------- Expenses ----------------
@manager_bp.route("/expenses")
@require_permission("EXPENSES")
def expenses():
    u = M()
    rows = query_all("SELECT e.*, c.name AS category, s.shop_number, u.full_name AS creator FROM expense e JOIN expense_category c ON c.id=e.category_id JOIN shop s ON s.id=e.shop_id JOIN `user` u ON u.id=e.created_by ORDER BY e.created_at DESC")
    cats = query_all("SELECT * FROM expense_category ORDER BY name")
    shops = query_all("SELECT * FROM shop WHERE deleted_at IS NULL ORDER BY shop_number")
    return render_template("manager/expenses.html", user=u, rows=rows, cats=cats, shops=shops)


@manager_bp.route("/expenses/add", methods=["GET", "POST"])
@require_permission("EXPENSES")
def expense_add():
    u = M()
    if request.method == "GET":
        return redirect(url_for("manager.expenses") + "#add-expense")
    if request.method == "POST":
        if not all(request.form.get(field) for field in ("category_id", "shop_id", "amount", "date", "description")):
            flash("Complete the required expense fields.", "danger")
            return redirect(url_for("manager.expenses") + "#add-expense")
        execute(
            "INSERT INTO expense (id,expense_number,category_id,shop_id,amount,date,description,vendor,status,created_by) VALUES (UUID(),%s,%s,%s,%s,%s,%s,%s,'PENDING',%s)",
            ("EXP-" + uuid.uuid4().hex[:8].upper(), request.form.get("category_id"), request.form.get("shop_id"),
             request.form.get("amount"), request.form.get("date"), request.form.get("description"),
             request.form.get("vendor"), u["id"]), commit=True)
        audit("EXPENSE_ADD", "Expenses", new=request.form.get("description"))
        flash("Expense submitted (pending approval).", "success")
        return redirect(url_for("manager.expenses"))
    return redirect(url_for("manager.expenses"))


@manager_bp.route("/expense-approval")
@require_permission("APPROVE_EXPENSES")
def expense_approval():
    u = M()
    rows = query_all("SELECT e.*, c.name AS category, s.shop_number, u.full_name AS creator FROM expense e JOIN expense_category c ON c.id=e.category_id JOIN shop s ON s.id=e.shop_id JOIN `user` u ON u.id=e.created_by WHERE e.status='PENDING' ORDER BY e.created_at DESC")
    return render_template("manager/expense_approval.html", user=u, rows=rows)


@manager_bp.route("/expenses/<eid>/approve", methods=["POST"])
@require_permission("APPROVE_EXPENSES")
def expense_approve(eid):
    execute("UPDATE expense SET status='APPROVED', approved_by_id=%s, approved_at=NOW() WHERE id=%s", (M()["id"], eid), commit=True)
    audit("EXPENSE_APPROVE", "Expenses", record_id=eid, new="APPROVED")
    flash("Expense approved.", "success")
    return redirect(url_for("manager.expense_approval"))


@manager_bp.route("/expenses/<eid>/reject", methods=["POST"])
@require_permission("APPROVE_EXPENSES")
def expense_reject(eid):
    execute("UPDATE expense SET status='REJECTED' WHERE id=%s", (eid,), commit=True)
    audit("EXPENSE_REJECT", "Expenses", record_id=eid, new="REJECTED")
    flash("Expense rejected.", "success")
    return redirect(url_for("manager.expense_approval"))


@manager_bp.route("/expenses/<eid>/mark-paid", methods=["POST"])
@require_role("OWNER")
@require_permission("APPROVE_EXPENSES")
def expense_mark_paid(eid):
    u = M()
    expense = query_one("SELECT * FROM expense WHERE id=%s", (eid,))
    if not expense:
        abort(404)
    if u["role"] == "OWNER" and not query_one("SELECT id FROM shop_owner WHERE owner_id=%s AND shop_id=%s", (u["id"], expense["shop_id"])):
        abort(404)
    if expense["status"] != "APPROVED":
        flash("Only approved expenses can be marked paid.", "danger")
        return redirect(url_for("owner.expenses"))
    amount = Decimal(str(expense["amount"]))
    transaction_id = None
    with get_cursor(commit=True) as cur:
        cur.execute("UPDATE expense SET status='PAID',paid_at=NOW() WHERE id=%s AND status='APPROVED'", (eid,))
        if cur.rowcount != 1:
            flash("This expense was already updated. Refresh the page and try again.", "warning")
            return redirect(url_for("owner.expenses"))
        cur.execute("SELECT account_code,id,type FROM accounting_account WHERE account_code IN ('AST-001','EXP-001') AND is_active=1")
        accounts = {row["account_code"]: row for row in cur.fetchall()}
        if "AST-001" in accounts and "EXP-001" in accounts:
            transaction_id = str(uuid.uuid4())
            cur.execute("INSERT INTO accounting_transaction (id,transaction_number,date,reference,description,status) VALUES (%s,%s,NOW(),%s,%s,'POSTED')",
                        (transaction_id,"JRN-"+uuid.uuid4().hex[:12].upper(),expense["expense_number"],f"Paid expense {expense['expense_number']}"))
            for code,debit,credit in (("EXP-001",amount,Decimal("0")),("AST-001",Decimal("0"),amount)):
                account = accounts[code]
                cur.execute("INSERT INTO journal_entry (id,transaction_id,account_id,debit,credit,description,created_by) VALUES (UUID(),%s,%s,%s,%s,%s,%s)",
                            (transaction_id,account["id"],debit,credit,f"Expense payment {expense['expense_number']}",u["id"]))
                normal_debit = account["type"] in ("ASSET","EXPENSE")
                delta = amount if normal_debit == (debit > 0) else -amount
                cur.execute("UPDATE accounting_account SET balance=balance+%s WHERE id=%s",(delta,account["id"]))
    audit("EXPENSE_MARK_PAID", "Expenses", record_id=eid, new=f"{expense['expense_number']} · ₹{amount:.2f}")
    if transaction_id:
        audit("ACCOUNTING_TRANSACTION_POST", "Accounting", record_id=transaction_id,
              new=f"Expense payment {expense['expense_number']} · Dr ₹{amount:.2f} / Cr ₹{amount:.2f}")
    flash("Expense marked paid and recorded in the ledger.", "success")
    return redirect(url_for("owner.expenses"))


# ---------------- Payroll ----------------
@manager_bp.route("/payroll")
@require_permission("PAYROLL")
def payroll():
    u = M()
    rows = query_all("SELECT p.*, COUNT(pi.id) items FROM payroll p LEFT JOIN payroll_item pi ON pi.payroll_id=p.id GROUP BY p.id ORDER BY p.created_at DESC")
    return render_template("manager/payroll.html", user=u, rows=rows)


# ---------------- Attendance ----------------
@manager_bp.route("/attendance")
@require_permission("MARK_ATTENDANCE")
def attendance():
    u = M()
    rows = query_all("SELECT a.*, s.employee_number, u.full_name FROM attendance a JOIN staff s ON s.id=a.staff_id JOIN `user` u ON u.id=s.user_id ORDER BY a.date DESC")
    return render_template("manager/attendance.html", user=u, rows=rows)


# ---------------- Maintenance ----------------
def _maintenance_ticket_access(ticket, user):
    role = user["role"]
    if role == "MANAGER":
        return has_permission(user, "MAINTENANCE")
    if role == "OWNER":
        return bool(has_permission(user, "MAINTENANCE") and query_one(
            "SELECT id FROM shop_owner WHERE owner_id=%s AND shop_id=%s", (user["id"], ticket["shop_id"])))
    if role == "TENANT":
        return bool(has_permission(user, "CREATE_MAINTENANCE_TICKETS") and str(ticket["requester_id"]) == str(user["id"]))
    if role == "STAFF":
        staff = query_one("SELECT id FROM staff WHERE user_id=%s", (user["id"],))
        return bool(staff and has_permission(user, "MAINTENANCE") and str(ticket.get("assignee_id")) == str(staff["id"]))
    return False


@manager_bp.route("/maintenance")
@require_permission("MAINTENANCE")
def maintenance():
    u = M()
    scope_sql, scope_params = "", []
    if u["role"] == "OWNER":
        scope_sql = "WHERE EXISTS (SELECT 1 FROM shop_owner so WHERE so.shop_id=mt.shop_id AND so.owner_id=%s)"
        scope_params = [u["id"]]
    elif u["role"] == "STAFF":
        assigned_staff = query_one("SELECT id FROM staff WHERE user_id=%s", (u["id"],))
        scope_sql = "WHERE mt.assignee_id=%s"
        scope_params = [assigned_staff["id"] if assigned_staff else ""]
    elif u["role"] == "TENANT":
        scope_sql = "WHERE mt.requester_id=%s"
        scope_params = [u["id"]]
    rows = query_all("SELECT mt.*, s.shop_number AS shop_number, r.full_name AS requester, au.full_name AS assignee_name FROM maintenance_ticket mt LEFT JOIN shop s ON s.id=mt.shop_id JOIN `user` r ON r.id=mt.requester_id LEFT JOIN staff st ON st.id=mt.assignee_id LEFT JOIN `user` au ON au.id=st.user_id " + scope_sql + " ORDER BY mt.created_at DESC", tuple(scope_params))
    if u["role"] == "OWNER":
        shops = query_all("SELECT s.* FROM shop s JOIN shop_owner so ON so.shop_id=s.id WHERE so.owner_id=%s AND s.deleted_at IS NULL ORDER BY s.shop_number", (u["id"],))
    elif u["role"] == "MANAGER":
        shops = query_all("SELECT * FROM shop WHERE deleted_at IS NULL ORDER BY shop_number")
    else:
        shops = []
    staff = query_all("SELECT st.id, u.full_name FROM staff st JOIN `user` u ON u.id=st.user_id WHERE st.is_active=1")
    for ticket in rows:
        ticket["attachments"] = query_all("SELECT * FROM maintenance_attachment WHERE ticket_id=%s ORDER BY uploaded_at DESC", (ticket["id"],))
        ticket["history"] = query_all("SELECT h.*,u.full_name FROM maintenance_status_history h LEFT JOIN `user` u ON u.id=h.changed_by WHERE h.ticket_id=%s ORDER BY h.created_at DESC", (ticket["id"],))
    return render_template("manager/maintenance.html", user=u, rows=rows, shops=shops, staff=staff,
                           ticket_number="MT-" + uuid.uuid4().hex[:8].upper())


@manager_bp.route("/maintenance/add", methods=["GET", "POST"])
@require_permission("CREATE_MAINTENANCE_TICKETS")
def maintenance_add():
    u = M()
    if u["role"] not in ("MANAGER", "OWNER"):
        abort(403)
    if request.method == "GET":
        return redirect(url_for("manager.maintenance") + "#new-ticket")
    shop_id = request.form.get("shop_id")
    category = (request.form.get("category") or "").strip()
    description = (request.form.get("description") or "").strip()
    priority = request.form.get("priority") or "MEDIUM"
    assignee_id = request.form.get("assignee_id") or None
    if not shop_id or not description or len(description) > 1000 or priority not in ("LOW", "MEDIUM", "HIGH", "URGENT"):
        flash("Select a shop and enter a description for the ticket.", "danger")
        return redirect(url_for("manager.maintenance") + "#new-ticket")
    if not query_one("SELECT id FROM shop WHERE id=%s AND deleted_at IS NULL", (shop_id,)):
        abort(404)
    if u["role"] == "OWNER" and not query_one("SELECT id FROM shop_owner WHERE owner_id=%s AND shop_id=%s", (u["id"], shop_id)):
        abort(404)
    if assignee_id and not query_one("SELECT id FROM staff WHERE id=%s AND is_active=1", (assignee_id,)):
        flash("Choose an active staff member for assignment.", "danger")
        return redirect(url_for("manager.maintenance") + "#new-ticket")
    due_date = None
    if request.form.get("due_date"):
        try:
            due_date = datetime.strptime(request.form["due_date"], "%Y-%m-%d")
        except ValueError:
            flash("Enter a valid due date.", "danger")
            return redirect(url_for("manager.maintenance") + "#new-ticket")
    ticket_id = str(uuid.uuid4())
    ticket_number = "MT-" + uuid.uuid4().hex[:8].upper()
    status = "ASSIGNED" if assignee_id else "OPEN"
    with get_cursor(commit=True) as cur:
        cur.execute("""
            INSERT INTO maintenance_ticket (id,ticket_number,shop_id,requester_id,assignee_id,category,description,priority,status,due_date)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (ticket_id,ticket_number,shop_id,u["id"],assignee_id,category or None,description,priority,status,due_date))
        cur.execute("INSERT INTO maintenance_status_history (id,ticket_id,changed_by,from_status,to_status,note) VALUES (UUID(),%s,%s,NULL,%s,'Ticket created')",
                    (ticket_id,u["id"],status))
        if assignee_id:
            cur.execute("SELECT user_id FROM staff WHERE id=%s", (assignee_id,))
            assignee_user_id = cur.fetchone()["user_id"]
            cur.execute("INSERT INTO notification (id,user_id,title,message,type) VALUES (UUID(),%s,'Maintenance ticket assigned',%s,'INFO')",
                        (assignee_user_id, f"Ticket {ticket_number} was assigned to you."))
    audit("TICKET_ADD", "Maintenance", record_id=ticket_id, new=f"{ticket_number} · {category} · {priority}")
    flash("Maintenance ticket created.", "success")
    return redirect(url_for("manager.maintenance"))


@manager_bp.route("/maintenance/<ticket_id>/update", methods=["POST"])
@require_role("MANAGER", "OWNER")
@require_permission("MAINTENANCE")
def maintenance_update(ticket_id):
    u = M()
    ticket = query_one("SELECT * FROM maintenance_ticket WHERE id=%s", (ticket_id,))
    if not ticket or (u["role"] == "OWNER" and not query_one("SELECT id FROM shop_owner WHERE owner_id=%s AND shop_id=%s", (u["id"], ticket["shop_id"]))):
        abort(404)
    status = request.form.get("status") or ticket["status"]
    assignee_id = request.form.get("assignee_id") or None
    priority = request.form.get("priority") or ticket["priority"]
    note = (request.form.get("note") or "").strip()
    if status not in ("OPEN", "ASSIGNED", "IN_PROGRESS", "ON_HOLD", "COMPLETED", "CANCELLED") or priority not in ("LOW", "MEDIUM", "HIGH", "URGENT"):
        abort(400)
    assignee = query_one("SELECT id,user_id FROM staff WHERE id=%s AND is_active=1", (assignee_id,)) if assignee_id else None
    if assignee_id and not assignee:
        flash("Choose an active staff member.", "danger")
        return redirect(url_for("manager.maintenance"))
    if status == "ASSIGNED" and not assignee_id:
        flash("Select a staff member before assigning a ticket.", "danger")
        return redirect(url_for("manager.maintenance"))
    due_date = None
    if request.form.get("due_date"):
        try:
            due_date = datetime.strptime(request.form["due_date"], "%Y-%m-%d")
        except ValueError:
            flash("Enter a valid due date.", "danger")
            return redirect(url_for("manager.maintenance"))
    with get_cursor(commit=True) as cur:
        cur.execute("UPDATE maintenance_ticket SET status=%s,assignee_id=%s,priority=%s,due_date=%s,updated_at=NOW(),completed_at=%s WHERE id=%s",
                    (status,assignee_id,priority,due_date,datetime.now() if status == "COMPLETED" else None,ticket_id))
        if status != ticket["status"]:
            cur.execute("INSERT INTO maintenance_status_history (id,ticket_id,changed_by,from_status,to_status,note) VALUES (UUID(),%s,%s,%s,%s,%s)",
                        (ticket_id,u["id"],ticket["status"],status,note or None))
        if assignee and str(ticket["assignee_id"]) != str(assignee_id):
            cur.execute("INSERT INTO notification (id,user_id,title,message,type) VALUES (UUID(),%s,'Maintenance ticket assigned',%s,'INFO')",
                        (assignee["user_id"], f"Ticket {ticket['ticket_number']} was assigned to you."))
        if status != ticket["status"]:
            cur.execute("INSERT INTO notification (id,user_id,title,message,type) VALUES (UUID(),%s,'Maintenance ticket updated',%s,'INFO')",
                        (ticket["requester_id"], f"Ticket {ticket['ticket_number']} status changed to {status}."))
    audit("TICKET_UPDATE", "Maintenance", record_id=ticket_id, previous=ticket["status"], new=status)
    flash("Maintenance ticket updated.", "success")
    return redirect(url_for("owner.maintenance" if u["role"] == "OWNER" else "manager.maintenance"))


@manager_bp.route("/maintenance/<ticket_id>/attachments", methods=["POST"])
@require_login
def maintenance_attachment_add(ticket_id):
    u = M()
    ticket = query_one("SELECT * FROM maintenance_ticket WHERE id=%s", (ticket_id,))
    if not ticket:
        abort(404)
    permission_ok = (has_permission(u, "MAINTENANCE") or has_permission(u, "CREATE_MAINTENANCE_TICKETS"))
    if not permission_ok or not _maintenance_ticket_access(ticket, u):
        abort(403)
    upload = request.files.get("file")
    filename = secure_filename(upload.filename or "") if upload else ""
    extension = Path(filename).suffix.lower()
    if not upload or not filename or extension not in (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt"):
        flash("Choose a PDF, image, or text file to attach.", "danger")
        return redirect(url_for("manager.maintenance"))
    upload.stream.seek(0, 2)
    size = upload.stream.tell()
    upload.stream.seek(0)
    if size > 10 * 1024 * 1024:
        flash("Attachments must be 10 MB or smaller.", "danger")
        return redirect(url_for("manager.maintenance"))
    attachment_id = str(uuid.uuid4())
    stored_name = attachment_id + extension
    upload_root = Path(current_app.config["UPLOAD_FOLDER"]).resolve() / "maintenance"
    upload_root.mkdir(parents=True, exist_ok=True)
    upload.save(upload_root / stored_name)
    try:
        execute("INSERT INTO maintenance_attachment (id,ticket_id,file_url,file_name) VALUES (%s,%s,%s,%s)",
                (attachment_id,ticket_id,"maintenance/" + stored_name,filename), commit=True)
    except Exception:
        (upload_root / stored_name).unlink(missing_ok=True)
        raise
    audit("MAINTENANCE_ATTACHMENT_ADD", "Maintenance", record_id=ticket_id, new=filename)
    flash("Attachment uploaded.", "success")
    endpoint = {"MANAGER": "manager.maintenance", "OWNER": "owner.maintenance",
                "TENANT": "tenant.maintenance_requests", "STAFF": "staff.maintenance"}[u["role"]]
    return redirect(url_for(endpoint))


@manager_bp.route("/maintenance/attachments/<attachment_id>")
@require_login
def maintenance_attachment_download(attachment_id):
    u = M()
    attachment = query_one("SELECT * FROM maintenance_attachment WHERE id=%s", (attachment_id,))
    if not attachment:
        abort(404)
    ticket = query_one("SELECT * FROM maintenance_ticket WHERE id=%s", (attachment["ticket_id"],))
    if not ticket or not _maintenance_ticket_access(ticket, u):
        abort(404)
    upload_root = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    relative = Path(attachment["file_url"])
    return send_from_directory(upload_root / relative.parent, relative.name, as_attachment=True, download_name=attachment["file_name"])


# ---------------- Accounting ----------------
def _accounting_page_data(search="", start_date="", end_date="", status=""):
    accounts = query_all("SELECT * FROM accounting_account ORDER BY account_code")
    filters, params = [], []
    if start_date:
        filters.append("DATE(t.date)>=%s")
        params.append(start_date)
    if end_date:
        filters.append("DATE(t.date)<=%s")
        params.append(end_date)
    if status in ("POSTED", "DRAFT", "VOIDED"):
        filters.append("t.status=%s")
        params.append(status)
    if search:
        filters.append("(t.transaction_number LIKE %s OR t.reference LIKE %s OR t.description LIKE %s OR a.account_code LIKE %s OR a.name LIKE %s)")
        params.extend([f"%{search}%"] * 5)
    where_sql = " WHERE " + " AND ".join(filters) if filters else ""
    joined = query_all("""
        SELECT t.id,t.transaction_number,t.date,t.reference,t.description,t.status,
               je.id AS entry_id,je.debit,je.credit,je.description AS line_description,
               a.account_code,a.name AS account_name
        FROM accounting_transaction t
        LEFT JOIN journal_entry je ON je.transaction_id=t.id
        LEFT JOIN accounting_account a ON a.id=je.account_id
    """ + where_sql + " ORDER BY t.date DESC,je.created_at,je.id LIMIT 500", tuple(params))
    transactions = {}
    for row in joined:
        tx = transactions.setdefault(row["id"], {
            "id": row["id"], "transaction_number": row["transaction_number"],
            "date": row["date"], "reference": row["reference"],
            "description": row["description"], "status": row["status"],
            "debit_total": Decimal("0"), "credit_total": Decimal("0"), "lines": [],
        })
        if row["entry_id"]:
            debit, credit = row["debit"] or Decimal("0"), row["credit"] or Decimal("0")
            tx["debit_total"] += debit
            tx["credit_total"] += credit
            tx["lines"].append({
                "account_code": row["account_code"], "account_name": row["account_name"],
                "debit": debit, "credit": credit, "description": row["line_description"],
            })
    return accounts, list(transactions.values())


@manager_bp.route("/accounting")
@require_permission("ACCOUNTING")
def accounting():
    u = M()
    search = (request.args.get("q") or "").strip()[:100]
    start_date = (request.args.get("start") or "").strip()
    end_date = (request.args.get("end") or "").strip()
    status = (request.args.get("status") or "").strip().upper()
    if status and status not in ("POSTED", "DRAFT", "VOIDED"):
        abort(400, description="Choose a valid accounting transaction status.")
    for value in (start_date, end_date):
        if value:
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                abort(400, description="Use YYYY-MM-DD for date filters.")
    if start_date and end_date and start_date > end_date:
        abort(400, description="Start date must be before end date.")
    rows, transactions = _accounting_page_data(search, start_date, end_date, status)
    periods = query_all("SELECT c.*,u.full_name AS closed_by_name FROM accounting_period_close c JOIN `user` u ON u.id=c.closed_by ORDER BY c.period_start DESC LIMIT 24")
    audits = query_all("SELECT al.*,u.full_name FROM audit_log al LEFT JOIN `user` u ON u.id=al.user_id WHERE al.module='Accounting' ORDER BY al.created_at DESC LIMIT 30")
    return render_template("manager/accounting.html", user=u, rows=rows, transactions=transactions,
                           can_post=u["role"] in ("MANAGER", "OWNER"), today=datetime.now().date().isoformat(),
                           search=search, start_date=start_date, end_date=end_date, status=status, periods=periods, audits=audits,
                           last_completed_month=(datetime.now().replace(day=1)-timedelta(days=1)).strftime("%Y-%m"))


@manager_bp.route("/accounting/transactions/add", methods=["POST"])
@require_role("MANAGER", "OWNER")
@require_permission("ACCOUNTING")
def accounting_transaction_add():
    u = M()
    account_rows = query_all("SELECT id,type FROM accounting_account WHERE is_active=1")
    accounts = {account["id"]: account["type"] for account in account_rows}
    ids = request.form.getlist("account_id")
    kinds = request.form.getlist("entry_type")
    amounts = request.form.getlist("amount")
    line_descriptions = request.form.getlist("line_description")
    if len(ids) < 2 or not (len(ids) == len(kinds) == len(amounts) == len(line_descriptions)):
        flash("Add at least two complete journal entry lines.", "danger")
        return redirect(url_for("manager.accounting"))

    lines, debit_total, credit_total = [], Decimal("0"), Decimal("0")
    for account_id, kind, raw_amount, line_description in zip(ids, kinds, amounts, line_descriptions):
        try:
            amount = Decimal(raw_amount)
        except (InvalidOperation, TypeError):
            amount = Decimal("0")
        if (account_id not in accounts or kind not in ("DEBIT", "CREDIT") or not amount.is_finite()
                or amount <= 0 or amount >= Decimal("1000000000000")
                or amount.as_tuple().exponent < -2 or len((line_description or "").strip()) > 500):
            flash("Each line needs an active account, Debit or Credit, and a positive amount with at most two decimals.", "danger")
            return redirect(url_for("manager.accounting"))
        if kind == "DEBIT":
            debit, credit = amount, Decimal("0")
            debit_total += amount
        else:
            debit, credit = Decimal("0"), amount
            credit_total += amount
        lines.append((account_id, accounts[account_id], debit, credit, (line_description or "").strip() or None))
    if debit_total != credit_total:
        flash("Journal entry is not balanced. Total debits must equal total credits.", "danger")
        return redirect(url_for("manager.accounting"))
    if debit_total >= Decimal("1000000000000"):
        flash("Transaction total is above the supported account balance limit.", "danger")
        return redirect(url_for("manager.accounting"))

    description = (request.form.get("description") or "").strip()
    reference = (request.form.get("reference") or "").strip() or None
    raw_date = request.form.get("transaction_date") or datetime.now().date().isoformat()
    if not description or len(description) > 1000 or (reference and len(reference) > 255):
        flash("Enter a description (up to 1000 characters) and a reference up to 255 characters.", "danger")
        return redirect(url_for("manager.accounting"))
    try:
        transaction_date = datetime.strptime(raw_date, "%Y-%m-%d")
    except ValueError:
        flash("Enter a valid transaction date.", "danger")
        return redirect(url_for("manager.accounting"))
    closed_period = query_one("SELECT id FROM accounting_period_close WHERE period_start<=DATE(%s) AND period_end>=DATE(%s) LIMIT 1",
                              (transaction_date, transaction_date))
    if closed_period:
        flash("This accounting period is closed. Choose an open transaction date.", "danger")
        return redirect(url_for("manager.accounting"))

    transaction_id = str(uuid.uuid4())
    transaction_number = "JRN-" + datetime.now().strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:8].upper()
    with get_cursor(commit=True) as cur:
        cur.execute("""
            INSERT INTO accounting_transaction (id,transaction_number,date,reference,description,status)
            VALUES (%s,%s,%s,%s,%s,'POSTED')
        """, (transaction_id, transaction_number, transaction_date, reference, description))
        for account_id, account_type, debit, credit, line_description in lines:
            cur.execute("""
                INSERT INTO journal_entry (id,transaction_id,account_id,debit,credit,description,created_by)
                VALUES (UUID(),%s,%s,%s,%s,%s,%s)
            """, (transaction_id, account_id, debit, credit, line_description or description, u["id"]))
            normal_debit = account_type in ("ASSET", "EXPENSE")
            delta = debit - credit if normal_debit else credit - debit
            cur.execute("UPDATE accounting_account SET balance=balance+%s WHERE id=%s", (delta, account_id))
    audit("ACCOUNTING_TRANSACTION_POST", "Accounting", record_id=transaction_id,
          new=f"{transaction_number}: Dr {debit_total} / Cr {credit_total}")
    flash("Balanced journal transaction posted.", "success")
    return redirect(url_for("manager.accounting"))


@manager_bp.route("/accounting/periods/close", methods=["POST"])
@require_role("MANAGER", "OWNER")
@require_permission("ACCOUNTING")
def accounting_period_close():
    u = M()
    raw_period = request.form.get("period") or ""
    try:
        period_start = datetime.strptime(raw_period + "-01", "%Y-%m-%d").date()
    except ValueError:
        flash("Choose a valid accounting month.", "danger")
        return redirect(url_for("manager.accounting"))
    if period_start.year == 1 or (period_start.year, period_start.month) >= (datetime.now().year, datetime.now().month):
        flash("Only a completed accounting month can be closed.", "danger")
        return redirect(url_for("manager.accounting"))
    if period_start.month == 12:
        next_month = period_start.replace(year=period_start.year + 1, month=1)
    else:
        next_month = period_start.replace(month=period_start.month + 1)
    period_end = next_month - timedelta(days=1)
    existing = query_one("SELECT id FROM accounting_period_close WHERE period_start<=%s AND period_end>=%s LIMIT 1",
                         (period_end, period_start))
    if existing:
        flash("This accounting month is already closed.", "warning")
        return redirect(url_for("manager.accounting"))
    close_id = str(uuid.uuid4())
    execute("INSERT INTO accounting_period_close (id,period_start,period_end,closed_by,note) VALUES (%s,%s,%s,%s,%s)",
            (close_id, period_start, period_end, u["id"], (request.form.get("note") or "").strip() or None), commit=True)
    audit("ACCOUNTING_PERIOD_CLOSE", "Accounting", record_id=close_id,
          new=f"{period_start.isoformat()} to {period_end.isoformat()}")
    flash("Accounting month closed. New journal entries cannot be posted into this period.", "success")
    return redirect(url_for("manager.accounting"))


# ---------------- Reports ----------------
def _financial_report_data(user, start_date, end_date):
    payment_scope = ""
    payment_params = [start_date, end_date]
    expense_scope = ""
    expense_params = [start_date, end_date]
    if user["role"] == "OWNER":
        payment_scope = " AND (EXISTS (SELECT 1 FROM rent_invoice ri WHERE ri.id=p.invoice_id AND ri.owner_id=%s) OR EXISTS (SELECT 1 FROM payment_allocation pa JOIN rent_invoice ri ON ri.id=pa.invoice_id WHERE pa.payment_id=p.id AND ri.owner_id=%s))"
        payment_params.extend([user["id"], user["id"]])
        expense_scope = " AND EXISTS (SELECT 1 FROM shop_owner so WHERE so.shop_id=e.shop_id AND so.owner_id=%s)"
        expense_params.append(user["id"])
    payment_totals = query_one("""
        SELECT COALESCE(SUM(CASE WHEN p.status='COMPLETED' THEN p.amount ELSE 0 END),0) AS received,
               COALESCE(SUM(CASE WHEN p.status='REFUNDED' THEN p.amount ELSE 0 END),0) AS refunded
        FROM payment p WHERE DATE(p.payment_date) BETWEEN %s AND %s AND p.status IN ('COMPLETED','REFUNDED')
    """ + payment_scope, tuple(payment_params))
    expense_totals = query_one("""
        SELECT COALESCE(SUM(e.amount),0) AS paid
        FROM expense e WHERE e.status='PAID' AND DATE(COALESCE(e.paid_at,e.date)) BETWEEN %s AND %s
    """ + expense_scope, tuple(expense_params))
    payroll = query_one("""
        SELECT COALESCE(SUM(pi.net),0) AS paid
        FROM payroll_item pi JOIN payroll p ON p.id=pi.payroll_id
        WHERE pi.payment_status='PAID' AND DATE(COALESCE(pi.paid_at,p.paid_at)) BETWEEN %s AND %s
    """, (start_date, end_date))
    ledger = query_one("""
        SELECT COALESCE(SUM(CASE WHEN a.type='INCOME' THEN je.credit-je.debit ELSE 0 END),0) AS income,
               COALESCE(SUM(CASE WHEN a.type='EXPENSE' THEN je.debit-je.credit ELSE 0 END),0) AS expenses
        FROM journal_entry je JOIN accounting_transaction atx ON atx.id=je.transaction_id
        JOIN accounting_account a ON a.id=je.account_id
        WHERE atx.status='POSTED' AND DATE(atx.date) BETWEEN %s AND %s
    """, (start_date, end_date))
    invoice_rows = _invoice_balance_rows(user["id"] if user["role"] == "OWNER" else None)
    outstanding = sum((row["balance_due"] for row in invoice_rows
                       if row["status"] not in ("DRAFT", "VOIDED", "PAID")), Decimal("0.00"))
    received = Decimal(str(payment_totals["received"] or 0))
    refunded = Decimal(str(payment_totals["refunded"] or 0))
    expenses_paid = Decimal(str(expense_totals["paid"] or 0))
    payroll_paid = Decimal(str(payroll["paid"] or 0))
    payments = query_all("""
        SELECT p.payment_date AS date,p.payment_number AS reference,
               CONCAT('Rent payment · ',COALESCE(ri.invoice_number,'unallocated')) AS description,
               CASE WHEN p.status='REFUNDED' THEN -p.amount ELSE p.amount END AS amount,p.status
        FROM payment p LEFT JOIN rent_invoice ri ON ri.id=p.invoice_id
        WHERE DATE(p.payment_date) BETWEEN %s AND %s AND p.status IN ('COMPLETED','REFUNDED')
    """ + payment_scope, tuple(payment_params))
    expenses = query_all("""
        SELECT COALESCE(e.paid_at,e.date) AS date,e.expense_number AS reference,e.description,-e.amount AS amount,e.status
        FROM expense e WHERE e.status='PAID' AND DATE(COALESCE(e.paid_at,e.date)) BETWEEN %s AND %s
    """ + expense_scope, tuple(expense_params))
    cash_activity = sorted(payments + expenses, key=lambda row: row["date"], reverse=True)
    return {
        "received": received, "refunded": refunded, "net_rent": received-refunded,
        "expenses": expenses_paid, "payroll": payroll_paid,
        "net_cash": received-refunded-expenses_paid-payroll_paid,
        "outstanding": outstanding,
        "ledger_income": Decimal(str(ledger["income"] or 0)),
        "ledger_expenses": Decimal(str(ledger["expenses"] or 0)),
        "activity": cash_activity[:200],
    }


def _report_dates():
    today = datetime.now().date()
    start = (request.args.get("start") or today.replace(day=1).isoformat()).strip()
    end = (request.args.get("end") or today.isoformat()).strip()
    try:
        start_parsed = datetime.strptime(start, "%Y-%m-%d").date()
        end_parsed = datetime.strptime(end, "%Y-%m-%d").date()
    except ValueError:
        abort(400, description="Report dates must use YYYY-MM-DD.")
    if start_parsed > end_parsed:
        abort(400, description="Start date must be on or before end date.")
    return start, end


@manager_bp.route("/reports")
@require_permission("VIEW_FINANCIAL_REPORTS")
def reports():
    u = M()
    start_date, end_date = _report_dates()
    report = _financial_report_data(u, start_date, end_date)
    return render_template("manager/reports.html", user=u, report=report,
                           start_date=start_date, end_date=end_date)


@manager_bp.route("/reports/export.csv")
@require_permission("VIEW_FINANCIAL_REPORTS")
def reports_export():
    u = M()
    start_date, end_date = _report_dates()
    report = _financial_report_data(u, start_date, end_date)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "Type", "Reference", "Description", "Amount INR", "Status"])
    for row in report["activity"]:
        kind = "Rent / refund" if str(row["reference"]).startswith("PAY-") else "Expense"
        writer.writerow([row["date"], kind, row["reference"], row["description"], row["amount"], row["status"]])
    writer.writerow([])
    writer.writerow(["Range", start_date, end_date])
    writer.writerow(["Rent received", report["received"]])
    writer.writerow(["Refunds", report["refunded"]])
    writer.writerow(["Expenses paid", report["expenses"]])
    writer.writerow(["Payroll paid", report["payroll"]])
    writer.writerow(["Net cash movement", report["net_cash"]])
    response = Response(output.getvalue(), mimetype="text/csv; charset=utf-8")
    response.headers["Content-Disposition"] = f"attachment; filename=financial-report-{start_date}-to-{end_date}.csv"
    return response


# ---------------- Users ----------------
@manager_bp.route("/users")
@require_permission("USER_ACCESS")
def users():
    u = M()
    rows = query_all("SELECT * FROM `user` WHERE deleted_at IS NULL ORDER BY role, full_name")
    return render_template("manager/users.html", user=u, rows=rows)


@manager_bp.route("/users/<uid>/suspend", methods=["POST"])
@require_permission("USER_ACCESS")
def user_suspend(uid):
    target = query_one("SELECT role FROM `user` WHERE id=%s AND deleted_at IS NULL", (uid,))
    if not target:
        abort(404)
    if target["role"] == "MANAGER":
        flash("Cannot suspend the Manager.", "danger")
        return redirect(url_for("manager.users"))
    execute("UPDATE `user` SET status='SUSPENDED' WHERE id=%s", (uid,), commit=True)
    audit("USER_SUSPEND", "Users", record_id=uid, new="SUSPENDED")
    flash("User suspended.", "success")
    return redirect(url_for("manager.users"))


@manager_bp.route("/users/<uid>/activate", methods=["POST"])
@require_permission("USER_ACCESS")
def user_activate(uid):
    execute("UPDATE `user` SET status='ACTIVE' WHERE id=%s", (uid,), commit=True)
    audit("USER_ACTIVATE", "Users", record_id=uid, new="ACTIVE")
    flash("User activated.", "success")
    return redirect(url_for("manager.users"))


# ---------------- Permissions ----------------
@manager_bp.route("/permissions")
@require_permission("USER_ACCESS")
def permissions():
    u = M()
    roles = query_all("SELECT * FROM `role` ORDER BY name")
    editable_roles = [role for role in roles if role["name"] != "OWNER"]
    perms = query_all("SELECT * FROM permission ORDER BY module, code")
    configurable_perms = [p for p in perms if p["code"] in CONFIGURABLE_PERMISSIONS]
    rp = query_all("SELECT rp.role_id, rp.permission_id, p.code, rp.granted FROM role_permission rp JOIN permission p ON p.id=rp.permission_id")
    # matrix
    matrix = {}
    for role in roles:
        role_defaults = ROLE_DEFAULTS.get(role["name"], {})
        matrix[role["id"]] = {p["code"]: role_defaults.get(p["code"], "no_access") != "no_access" for p in perms}
    for row in rp:
        matrix[row["role_id"]][row["code"]] = bool(row["granted"])
    users = query_all("""
        SELECT id, full_name, email, role, status
        FROM `user`
        WHERE role IN ('MANAGER','TENANT','STAFF') AND deleted_at IS NULL
        ORDER BY FIELD(role,'MANAGER','STAFF','TENANT'), full_name
    """)
    grants = query_all("""
        SELECT upo.user_id, p.code
        FROM user_permission_override upo
        JOIN permission p ON p.id=upo.permission_id
        JOIN `user` target ON target.id=upo.user_id
        WHERE upo.granted=1 AND target.role IN ('MANAGER','TENANT','STAFF')
          AND target.deleted_at IS NULL
    """)
    user_grants = {}
    for grant in grants:
        user_grants.setdefault(grant["user_id"], []).append(grant["code"])
    permission_catalog = [{
        "code": p["code"], "name": p["name"], "module": p["module"],
        "description": p.get("description") or "",
    } for p in perms]
    return render_template("manager/permissions.html", user=u, roles=roles, perms=perms,
                           matrix=matrix, configurable=CONFIGURABLE_PERMISSIONS,
                           editable_roles=editable_roles, configurable_perms=configurable_perms,
                           users=users, user_grants=user_grants,
                           permission_catalog=permission_catalog)


@manager_bp.route("/permissions/toggle", methods=["POST"])
@require_permission("USER_ACCESS")
def permission_toggle():
    role_id = request.form.get("role_id")
    perm_code = request.form.get("permission_code")
    granted = 1 if request.form.get("granted") == "true" else 0
    perm = query_one("SELECT id FROM permission WHERE code=%s", (perm_code,))
    if not perm:
        return jsonify({"error": "bad permission"}), 400
    # only manager can change configurable perms; role must exist
    if perm_code not in CONFIGURABLE_PERMISSIONS:
        return jsonify({"error": "not configurable"}), 400
    role = query_one("SELECT name FROM `role` WHERE id=%s", (role_id,))
    if not role or role["name"] == "OWNER":
        return jsonify({"error": "Owner role permissions cannot be changed here."}), 400
    execute(
        "INSERT INTO role_permission (id,role_id,permission_id,granted) VALUES (UUID(),%s,%s,%s) ON DUPLICATE KEY UPDATE granted=VALUES(granted)",
        (role_id, perm["id"], granted), commit=True)
    audit("PERMISSION_CHANGE", module="Permissions", new=f"{perm_code}={granted}")
    return jsonify({"ok": True})


@manager_bp.route("/permissions/users/<uid>", methods=["POST"])
@require_role("OWNER")
@require_permission("USER_ACCESS")
def user_permission_update(uid):
    actor = M()
    target = query_one("""
        SELECT id, full_name, role FROM `user`
        WHERE id=%s AND role IN ('MANAGER','TENANT','STAFF') AND deleted_at IS NULL
    """, (uid,))
    if not target:
        abort(404)
    if str(target["id"]) == str(actor["id"]):
        return jsonify({"ok": False, "error": "You cannot change your own user-level access."}), 403

    payload = request.get_json(silent=True) or {}
    requested = payload.get("permissions")
    if not isinstance(requested, list) or any(not isinstance(code, str) for code in requested):
        return jsonify({"ok": False, "error": "Invalid permission selection."}), 400
    requested = set(requested)
    permission_rows = query_all("SELECT id, code FROM permission")
    permission_ids = {row["code"]: row["id"] for row in permission_rows}
    unknown = requested - set(permission_ids)
    if unknown:
        return jsonify({"ok": False, "error": "One or more permissions are invalid."}), 400
    if "USER_ACCESS" in requested:
        return jsonify({"ok": False, "error": "User Access cannot be granted as a user-level override."}), 400

    with get_cursor(commit=True) as cur:
        # Replace only extra grants. Preserve any explicit denials already stored.
        cur.execute("DELETE FROM user_permission_override WHERE user_id=%s AND granted=1", (uid,))
        for code in sorted(requested):
            cur.execute("""
                INSERT INTO user_permission_override (id,user_id,permission_id,granted,created_by)
                VALUES (UUID(),%s,%s,1,%s)
                ON DUPLICATE KEY UPDATE granted=1, created_by=VALUES(created_by)
            """, (uid, permission_ids[code], actor["id"]))
    audit("USER_PERMISSION_UPDATE", "Permissions", record_id=uid,
          new=",".join(sorted(requested)) or "No extra permissions")
    return jsonify({"ok": True, "permissions": sorted(requested)})


# ---------------- Audit Logs ----------------
@manager_bp.route("/audit-logs")
@require_permission("AUDIT_LOGS")
def audit_logs():
    u = M()
    rows = query_all("SELECT al.*, u.full_name FROM audit_log al LEFT JOIN `user` u ON u.id=al.user_id ORDER BY al.created_at DESC LIMIT 200")
    return render_template("manager/audit.html", user=u, rows=rows)


# ---------------- Owner Distributions ----------------
@manager_bp.route("/distributions")
@require_role("MANAGER")
@require_permission("VIEW_OWNER_DISTRIBUTIONS")
def distributions():
    u = M()
    rows = query_all("""
        SELECT distribution_number, period_start, period_end, total_amount,
               status, paid_at, created_at
        FROM owner_distribution
        ORDER BY period_start DESC, created_at DESC
    """)
    stats = query_one("""
        SELECT COUNT(*) AS total_count,
               COALESCE(SUM(total_amount), 0) AS total_amount,
               COALESCE(SUM(CASE WHEN status='PAID' THEN total_amount ELSE 0 END), 0) AS paid_amount,
               COALESCE(SUM(CASE WHEN status IN ('DRAFT','PROPOSED','APPROVED') THEN total_amount ELSE 0 END), 0) AS pending_amount
        FROM owner_distribution
    """)
    return render_template("manager/distributions.html", user=u, rows=rows, stats=stats)
