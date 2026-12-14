from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from auth_helpers import require_login, require_role, require_permission, get_current_user, has_permission, audit
from database import query_one, query_all, execute, get_cursor
import uuid
from datetime import datetime

staff_bp = Blueprint("staff", __name__)

def S():
    return get_current_user()


def _ensure_shared_area_ticket_schema():
    """Apply the staff repair area columns when upgrading an existing database."""
    columns = query_all(
        "SELECT COLUMN_NAME, IS_NULLABLE FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='maintenance_ticket' "
        "AND COLUMN_NAME IN ('shop_id','location')"
    )
    by_name = {column["COLUMN_NAME"]: column for column in columns}
    if "location" not in by_name:
        execute(
            "ALTER TABLE maintenance_ticket ADD COLUMN location VARCHAR(255) NULL AFTER shop_id",
            commit=True,
        )
    if by_name.get("shop_id", {}).get("IS_NULLABLE") == "NO":
        execute("ALTER TABLE maintenance_ticket MODIFY COLUMN shop_id CHAR(36) NULL", commit=True)


@staff_bp.route("/dashboard")
@require_role("MANAGER", "STAFF")
def dashboard():
    u = S()
    staff = query_one("SELECT * FROM staff WHERE user_id=%s", (u["id"],))
    attendance_summary = query_one("SELECT COUNT(*) AS total,COALESCE(SUM(status='PRESENT'),0) AS present FROM attendance WHERE staff_id=%s", (staff["id"],)) if staff else {"total": 0, "present": 0}
    tickets = query_all("SELECT mt.*, s.shop_number AS shop_number FROM maintenance_ticket mt LEFT JOIN shop s ON s.id=mt.shop_id WHERE mt.assignee_id=%s ORDER BY mt.created_at DESC", (staff["id"],)) if staff else []
    for ticket in tickets:
        ticket["history"] = query_all("SELECT h.*,u.full_name FROM maintenance_status_history h LEFT JOIN `user` u ON u.id=h.changed_by WHERE h.ticket_id=%s ORDER BY h.created_at DESC", (ticket["id"],))
        ticket["attachments"] = query_all("SELECT * FROM maintenance_attachment WHERE ticket_id=%s ORDER BY uploaded_at DESC", (ticket["id"],))
    stats = {"staff": staff, "attendance_count": attendance_summary["total"],
             "present": attendance_summary["present"], "tickets": tickets}
    feature_options = [
        ("MARK_ATTENDANCE", "My attendance", "Check in and review your own attendance", "staff.my_attendance"),
        ("MAINTENANCE", "Repair Work Management", "Manage assigned leaking taps, electrical work, and other repairs", "staff.maintenance"),
        ("VIEW_OWN_SALARY_INVOICES", "Salary invoices", "Review your own salary and payment records", "staff.salary_invoices"),
        ("ACCOUNTING", "My accounting", "View accounting entries created by you", "staff.my_accounting"),
    ]
    features = [{"permission": code, "title": title, "description": description, "url": url_for(endpoint)}
                for code, title, description, endpoint in feature_options if has_permission(u, code)]
    return render_template("staff/dashboard.html", user=u, stats=stats, tickets=tickets,
                           features=features,
                           can_customize_dashboard=has_permission(u, "CUSTOMIZE_DASHBOARD"),
                           can_edit_dashboard_records=has_permission(u, "EDIT_DASHBOARD_RECORDS"))


@staff_bp.route("/dashboard/tickets/<tid>/edit", methods=["POST"])
@require_role("STAFF")
@require_permission("EDIT_DASHBOARD_RECORDS")
def dashboard_ticket_update(tid):
    u = S()
    staff = query_one("SELECT id FROM staff WHERE user_id=%s", (u["id"],))
    ticket = query_one("""
        SELECT mt.id,mt.status,mt.requester_id,mt.ticket_number FROM maintenance_ticket mt
        WHERE mt.id=%s AND mt.assignee_id=%s
    """, (tid, staff["id"] if staff else None))
    if not ticket:
        abort(404)
    status = request.form.get("status")
    notes = (request.form.get("resolution_notes") or "").strip()
    if status not in ("ASSIGNED", "IN_PROGRESS", "ON_HOLD", "COMPLETED"):
        flash("Choose a valid task status.", "danger")
        return redirect(url_for("staff.dashboard"))
    with get_cursor(commit=True) as cur:
        cur.execute("UPDATE maintenance_ticket SET status=%s,resolution_notes=%s,completed_at=%s,updated_at=NOW() WHERE id=%s",
                    (status, notes or None, datetime.now() if status == "COMPLETED" else None, tid))
        if status != ticket["status"]:
            cur.execute("INSERT INTO maintenance_status_history (id,ticket_id,changed_by,from_status,to_status,note) VALUES (UUID(),%s,%s,%s,%s,%s)",
                        (tid,u["id"],ticket["status"],status,notes[:1000] or None))
            cur.execute("INSERT INTO notification (id,user_id,title,message,type) VALUES (UUID(),%s,'Maintenance ticket updated',%s,'INFO')",
                        (ticket["requester_id"],f"Ticket {ticket['ticket_number']} status changed to {status}."))
    audit("DASHBOARD_TICKET_EDIT", "Maintenance", record_id=tid, new=status)
    flash("Assigned maintenance record updated.", "success")
    return redirect(url_for("staff.dashboard"))


@staff_bp.route("/my-attendance")
@require_role("STAFF")
@require_permission("MARK_ATTENDANCE")
def my_attendance():
    u = S()
    staff = query_one("SELECT * FROM staff WHERE user_id=%s", (u["id"],))
    rows = query_all("SELECT * FROM attendance WHERE staff_id=%s ORDER BY date DESC", (staff["id"],)) if staff else []
    today_record = query_one("""
        SELECT id,check_in,check_out FROM attendance
        WHERE staff_id=%s AND (DATE(date)=CURDATE() OR (check_in IS NOT NULL AND check_out IS NULL))
        ORDER BY (check_in IS NOT NULL AND check_out IS NULL) DESC,date DESC LIMIT 1
    """, (staff["id"],)) if staff else None
    return render_template("staff/my_attendance.html", user=u, staff=staff, rows=rows, today_record=today_record)


@staff_bp.route("/attendance-records")
@require_role("STAFF")
@require_permission("MARK_ATTENDANCE")
def attendance_records():
    u = S()
    staff = query_one("SELECT * FROM staff WHERE user_id=%s", (u["id"],))
    rows = query_all("SELECT * FROM attendance WHERE staff_id=%s ORDER BY date DESC", (staff["id"],)) if staff else []
    return render_template("staff/attendance_records.html", user=u, staff=staff, rows=rows)


@staff_bp.route("/attendance/checkin", methods=["POST"])
@require_role("STAFF")
@require_permission("MARK_ATTENDANCE")
def checkin():
    u = S()
    staff = query_one("SELECT * FROM staff WHERE user_id=%s", (u["id"],))
    if not staff:
        abort(403)
    now = datetime.now()
    today = now.date().isoformat()
    open_shift = query_one("SELECT id FROM attendance WHERE staff_id=%s AND check_in IS NOT NULL AND check_out IS NULL ORDER BY date DESC LIMIT 1", (staff["id"],))
    if open_shift:
        flash("Check out your previous shift before checking in again.", "warning")
        return redirect(url_for("staff.my_attendance"))
    existing = query_one("SELECT id FROM attendance WHERE staff_id=%s AND DATE(date)=%s", (staff["id"], today))
    if existing:
        flash("Already checked in today.", "warning")
        return redirect(url_for("staff.my_attendance"))
    execute("INSERT INTO attendance (id,staff_id,date,status,check_in) VALUES (UUID(),%s,%s,%s,%s)",
            (staff["id"], today + " 00:00:00", "PRESENT", now), commit=True)
    audit("ATTENDANCE_CHECKIN", "Attendance", record_id=staff["id"], new=f"PRESENT at {now:%Y-%m-%d %H:%M:%S}")
    flash("Checked in.", "success")
    return redirect(url_for("staff.my_attendance"))


@staff_bp.route("/attendance/checkout", methods=["POST"])
@require_role("STAFF")
@require_permission("MARK_ATTENDANCE")
def checkout():
    u = S()
    staff = query_one("SELECT id FROM staff WHERE user_id=%s", (u["id"],))
    if not staff:
        abort(403)
    now = datetime.now()
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT id,check_in,check_out FROM attendance WHERE staff_id=%s AND check_in IS NOT NULL AND check_out IS NULL ORDER BY date DESC LIMIT 1 FOR UPDATE", (staff["id"],))
        attendance = cur.fetchone()
        if not attendance or not attendance["check_in"]:
            flash("Check in before checking out.", "warning")
            return redirect(url_for("staff.my_attendance"))
        if attendance["check_out"]:
            flash("You have already checked out today.", "warning")
            return redirect(url_for("staff.my_attendance"))
        elapsed_seconds = (now - attendance["check_in"]).total_seconds()
        if elapsed_seconds <= 0:
            flash("Check-out time must be after check-in time.", "danger")
            return redirect(url_for("staff.my_attendance"))
        hours = round(elapsed_seconds / 3600, 2)
        cur.execute("UPDATE attendance SET check_out=%s,working_hours=%s WHERE id=%s AND check_out IS NULL",
                    (now, hours, attendance["id"]))
        if cur.rowcount != 1:
            flash("Attendance was already checked out. Refresh to see the latest status.", "warning")
            return redirect(url_for("staff.my_attendance"))
    audit("ATTENDANCE_CHECKOUT", "Attendance", record_id=attendance["id"], new=f"Checked out at {now:%Y-%m-%d %H:%M:%S}; {hours:.2f} hours")
    flash(f"Checked out. Today's work time: {hours:.2f} hours.", "success")
    return redirect(url_for("staff.my_attendance"))


@staff_bp.route("/maintenance")
@require_permission("MAINTENANCE")
def maintenance():
    u = S()
    staff = query_one("SELECT * FROM staff WHERE user_id=%s", (u["id"],))
    rows = query_all("SELECT mt.*, s.shop_number AS shop_number, r.full_name AS requester FROM maintenance_ticket mt LEFT JOIN shop s ON s.id=mt.shop_id JOIN `user` r ON r.id=mt.requester_id WHERE mt.assignee_id=%s ORDER BY mt.created_at DESC", (staff["id"],)) if staff else []
    for ticket in rows:
        ticket["history"] = query_all("SELECT h.*,u.full_name FROM maintenance_status_history h LEFT JOIN `user` u ON u.id=h.changed_by WHERE h.ticket_id=%s ORDER BY h.created_at DESC", (ticket["id"],))
        ticket["attachments"] = query_all("SELECT * FROM maintenance_attachment WHERE ticket_id=%s ORDER BY uploaded_at DESC", (ticket["id"],))
    return render_template("staff/maintenance.html", user=u, staff=staff, rows=rows,
                           ticket_number="MT-" + uuid.uuid4().hex[:8].upper())


@staff_bp.route("/maintenance/add", methods=["POST"])
@require_role("STAFF")
@require_permission("CREATE_MAINTENANCE_TICKETS")
def maintenance_add():
    u = S()
    staff = query_one("SELECT id FROM staff WHERE user_id=%s", (u["id"],))
    if not staff:
        abort(403)
    area = (request.form.get("area") or "").strip()
    category = (request.form.get("category") or "").strip()
    description = (request.form.get("description") or "").strip()
    priority = (request.form.get("priority") or "MEDIUM").upper()
    if not area or len(area) > 255 or not category or len(category) > 100 or not description or len(description) > 1000 or priority not in ("LOW", "MEDIUM", "HIGH", "URGENT"):
        flash("Enter an area, repair type, description, and valid priority.", "danger")
        return redirect(url_for("staff.maintenance"))
    due_date = None
    if request.form.get("due_date"):
        try:
            due_date = datetime.strptime(request.form["due_date"], "%Y-%m-%d")
        except ValueError:
            flash("Enter a valid due date.", "danger")
            return redirect(url_for("staff.maintenance"))

    _ensure_shared_area_ticket_schema()
    ticket_id = str(uuid.uuid4())
    ticket_number = "MT-" + uuid.uuid4().hex[:8].upper()
    with get_cursor(commit=True) as cur:
        cur.execute("""
            INSERT INTO maintenance_ticket
              (id,ticket_number,shop_id,location,requester_id,assignee_id,category,description,priority,status,due_date)
            VALUES (%s,%s,NULL,%s,%s,%s,%s,%s,%s,'ASSIGNED',%s)
        """, (ticket_id,ticket_number,area,u["id"],staff["id"],category,description,priority,due_date))
        cur.execute("""
            INSERT INTO maintenance_status_history (id,ticket_id,changed_by,from_status,to_status,note)
            VALUES (UUID(),%s,%s,NULL,'ASSIGNED','Repair work created by assigned staff')
        """, (ticket_id,u["id"]))
        cur.execute("""
            SELECT id FROM `user` WHERE role='MANAGER' AND status='ACTIVE' AND deleted_at IS NULL
        """)
        recipients = [row["id"] for row in cur.fetchall()]
        for recipient_id in recipients:
            cur.execute("INSERT INTO notification (id,user_id,title,message,type) VALUES (UUID(),%s,'Repair work created',%s,'INFO')",
                        (recipient_id, f"{u['full_name']} created repair ticket {ticket_number} for {category} in {area}."))
    audit("STAFF_REPAIR_WORK_ADD", "Maintenance", record_id=ticket_id,
          new=f"{ticket_number} · {area} · {category} · {priority}")
    flash(f"Repair work {ticket_number} created and assigned to you.", "success")
    return redirect(url_for("staff.maintenance"))


@staff_bp.route("/maintenance/<tid>/update", methods=["POST"])
@require_permission("MAINTENANCE")
def maintenance_update(tid):
    u = S()
    staff = query_one("SELECT id FROM staff WHERE user_id=%s", (u["id"],))
    ticket = query_one("SELECT id,status,requester_id,ticket_number FROM maintenance_ticket WHERE id=%s AND assignee_id=%s",
                       (tid, staff["id"] if staff else None))
    if not ticket:
        abort(404)
    status = request.form.get("status")
    notes = (request.form.get("resolution_notes") or "").strip()
    if status not in ("ASSIGNED", "IN_PROGRESS", "ON_HOLD", "COMPLETED"):
        abort(400)
    with get_cursor(commit=True) as cur:
        cur.execute("UPDATE maintenance_ticket SET status=%s,resolution_notes=%s,updated_at=NOW(),completed_at=%s WHERE id=%s",
                    (status,notes or None,datetime.now() if status=="COMPLETED" else None,tid))
        if status != ticket["status"]:
            cur.execute("INSERT INTO maintenance_status_history (id,ticket_id,changed_by,from_status,to_status,note) VALUES (UUID(),%s,%s,%s,%s,%s)",
                        (tid,u["id"],ticket["status"],status,notes[:1000] or None))
            cur.execute("INSERT INTO notification (id,user_id,title,message,type) VALUES (UUID(),%s,'Maintenance ticket updated',%s,'INFO')",
                        (ticket["requester_id"],f"Ticket {ticket['ticket_number']} status changed to {status}."))
    audit("TICKET_UPDATE", "Maintenance", record_id=tid, previous=ticket["status"], new=status)
    flash("Ticket updated.", "success")
    return redirect(url_for("staff.maintenance"))


@staff_bp.route("/assigned-invoices")
@require_permission("RENT_INVOICES")
def assigned_invoices():
    u = S()
    staff = query_one("SELECT * FROM staff WHERE user_id=%s", (u["id"],))
    rows = query_all("SELECT ri.*, s.shop_number, t.full_name AS tenant_name FROM rent_invoice ri JOIN shop s ON s.id=ri.shop_id JOIN `user` t ON t.id=ri.tenant_id WHERE ri.tenant_id=%s ORDER BY ri.due_date DESC", (u["id"],))
    return render_template("staff/assigned_invoices.html", user=u, staff=staff, rows=rows)


@staff_bp.route("/salary-invoices")
@require_role("STAFF")
@require_permission("VIEW_OWN_SALARY_INVOICES")
def salary_invoices():
    u = S()
    rows = query_all("""
        SELECT pi.id,pi.gross,pi.allowances,pi.deductions,pi.bonus,pi.net,
               pi.payment_status,pi.paid_at,p.payroll_number,p.period_start,p.period_end
        FROM payroll_item pi
        JOIN payroll p ON p.id=pi.payroll_id
        JOIN staff st ON st.id=pi.staff_id
        WHERE st.user_id=%s
        ORDER BY p.period_start DESC,p.created_at DESC
    """, (u["id"],))
    return render_template("staff/salary_invoices.html", user=u, rows=rows)


@staff_bp.route("/expenses")
@require_permission("EXPENSES")
def expenses():
    u = S()
    rows = query_all("SELECT * FROM expense ORDER BY created_at DESC LIMIT 50")
    return render_template("staff/expenses.html", user=u, rows=rows)


@staff_bp.route("/my-accounting")
@require_permission("ACCOUNTING")
def my_accounting():
    u = S()
    rows = query_all("""
        SELECT atx.id,atx.transaction_number,atx.date,atx.reference,atx.description,atx.status,
               a.account_code,a.name AS account_name,je.debit,je.credit,je.description AS line_description
        FROM journal_entry je
        JOIN accounting_transaction atx ON atx.id=je.transaction_id
        JOIN accounting_account a ON a.id=je.account_id
        WHERE je.created_by=%s AND atx.status='POSTED'
        ORDER BY atx.date DESC,je.created_at DESC
    """, (u["id"],))
    return render_template("staff/my_accounting.html", user=u, rows=rows)


@staff_bp.route("/profile")
@require_login
def profile():
    u = S()
    return render_template("staff/profile.html", user=u)
