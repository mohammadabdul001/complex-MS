from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from auth_helpers import require_login, require_role, require_permission, get_current_user, has_permission, audit
from database import query_one, query_all, execute, get_cursor
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation

owner_bp = Blueprint("owner", __name__)

def O():
    return get_current_user()


@owner_bp.route("/profile", methods=["GET", "POST"])
@require_role("OWNER")
def profile():
    u = O()
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip() or None
        if not full_name:
            flash("Full name is required.", "danger")
            return redirect(url_for("owner.profile"))
        execute("UPDATE `user` SET full_name=%s,phone=%s WHERE id=%s", (full_name, phone, u["id"]), commit=True)
        audit("PROFILE_EDIT", "Profile", record_id=u["id"], new=full_name)
        flash("Your profile was updated.", "success")
        return redirect(url_for("owner.profile"))
    return render_template("profile.html", user=u, can_edit_profile=True)


@owner_bp.route("/profiles")
@require_role("OWNER")
def profiles():
    rows = query_all("""
        SELECT id,full_name,email,phone,role,status FROM `user`
        WHERE deleted_at IS NULL ORDER BY FIELD(role,'OWNER','MANAGER','STAFF','TENANT'),full_name
    """)
    return render_template("owner/profiles.html", user=O(), rows=rows)


@owner_bp.route("/profiles/<uid>", methods=["GET", "POST"])
@require_role("OWNER")
def profile_edit(uid):
    target = query_one("SELECT id,full_name,email,phone,role,status FROM `user` WHERE id=%s AND deleted_at IS NULL", (uid,))
    if not target:
        abort(404)
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip() or None
        if not full_name:
            flash("Full name is required.", "danger")
            return redirect(url_for("owner.profile_edit", uid=uid))
        execute("UPDATE `user` SET full_name=%s,phone=%s WHERE id=%s", (full_name, phone, uid), commit=True)
        audit("PROFILE_EDIT", "Profile", record_id=uid, new=full_name)
        flash("User profile updated.", "success")
        return redirect(url_for("owner.profile_edit", uid=uid))
    return render_template("owner/profile_edit.html", user=O(), target=target)


@owner_bp.route("/dashboard")
@require_role("MANAGER", "OWNER")
def dashboard():
    u = O()
    shops = query_all("""
        SELECT s.*,
               EXISTS(SELECT 1 FROM shop_owner so WHERE so.shop_id=s.id AND so.owner_id=%s) AS is_assigned
        FROM shop s
        WHERE s.deleted_at IS NULL
        ORDER BY s.shop_number
    """, (u["id"],))
    occupied = [s for s in shops if s["status"] == "OCCUPIED"]
    vacant = [s for s in shops if s["status"] == "AVAILABLE"]
    monthly_rent = sum(float(s["monthly_rent"]) for s in shops)
    stats = {
        "total_shops": len(shops),
        "my_shops": sum(1 for s in shops if s["is_assigned"]),
        "occupied": len(occupied),
        "vacant": len(vacant),
        "monthly_rent": monthly_rent,
    }
    return render_template("owner/dashboard.html", user=u, stats=stats, shops=shops,
                           can_customize_dashboard=has_permission(u, "CUSTOMIZE_DASHBOARD"),
                           can_edit_dashboard_records=has_permission(u, "EDIT_DASHBOARD_RECORDS"))


@owner_bp.route("/dashboard/shops/<sid>/edit", methods=["POST"])
@require_role("OWNER")
@require_permission("EDIT_DASHBOARD_RECORDS")
def dashboard_shop_update(sid):
    u = O()
    shop = query_one("""
        SELECT s.id FROM shop s JOIN shop_owner so ON so.shop_id=s.id
        WHERE s.id=%s AND so.owner_id=%s AND s.deleted_at IS NULL
    """, (sid, u["id"]))
    if not shop:
        abort(404)
    name = (request.form.get("name") or "").strip()
    floor = (request.form.get("floor") or "").strip()
    if not name or not floor:
        flash("Shop name and floor are required.", "danger")
        return redirect(url_for("owner.dashboard"))
    execute("UPDATE shop SET name=%s,floor=%s WHERE id=%s", (name, floor, sid), commit=True)
    audit("DASHBOARD_SHOP_EDIT", "Shops", record_id=sid, new=name)
    flash("Shop record updated.", "success")
    return redirect(url_for("owner.dashboard"))


@owner_bp.route("/shops")
@require_role("MANAGER", "OWNER")
def all_shops():
    u = O()
    shops = query_all("SELECT * FROM shop WHERE deleted_at IS NULL ORDER BY shop_number")
    return render_template("owner/all_shops.html", user=u, shops=shops)


@owner_bp.route("/tenants")
@require_role("MANAGER", "OWNER")
def tenants():
    u = O()
    rows = query_all("SELECT u.*, st.shop_id, s.shop_number FROM `user` u JOIN shop_tenant st ON st.tenant_id=u.id AND st.is_active=1 JOIN shop s ON s.id=st.shop_id WHERE u.role='TENANT' AND u.deleted_at IS NULL ORDER BY u.full_name")
    return render_template("owner/tenants.html", user=u, rows=rows)


@owner_bp.route("/owners")
@require_role("OWNER")
def owners():
    u = O()
    rows = query_all("""
        SELECT u.id,u.full_name,u.email,u.phone,u.status,s.shop_number,so.ownership_percentage
        FROM `user` u
        LEFT JOIN shop_owner so ON so.owner_id=u.id
        LEFT JOIN shop s ON s.id=so.shop_id
        WHERE u.role='OWNER' AND u.deleted_at IS NULL
        ORDER BY u.full_name,s.shop_number
    """)
    return render_template("owner/owners.html", user=u, rows=rows)


@owner_bp.route("/staff")
@require_role("MANAGER", "OWNER")
def staff_list():
    u = O()
    rows = query_all("SELECT u.*, s.employee_number, s.designation, s.department, s.base_salary FROM `user` u JOIN staff s ON s.user_id=u.id WHERE u.role='STAFF' AND u.deleted_at IS NULL ORDER BY u.full_name")
    return render_template("owner/staff.html", user=u, rows=rows)


@owner_bp.route("/rent")
@require_permission("COLLECT_RENT")
def rent():
    u = O()
    rows = query_all("SELECT ri.*, s.shop_number, t.full_name AS tenant_name FROM rent_invoice ri JOIN shop s ON s.id=ri.shop_id JOIN `user` t ON t.id=ri.tenant_id WHERE ri.owner_id=%s ORDER BY ri.due_date DESC", (u["id"],))
    return render_template("owner/rent.html", user=u, rows=rows)


@owner_bp.route("/leases")
@require_permission("LEASE_AGREEMENTS")
def leases():
    u = O()
    rows = query_all("SELECT la.*, s.shop_number, t.full_name AS tenant_name FROM lease_agreement la JOIN shop s ON s.id=la.shop_id JOIN `user` t ON t.id=la.tenant_id WHERE la.owner_id=%s ORDER BY la.created_at DESC", (u["id"],))
    shops = query_all("SELECT s.id,s.shop_number,s.name FROM shop s JOIN shop_owner so ON so.shop_id=s.id WHERE so.owner_id=%s AND s.deleted_at IS NULL ORDER BY s.shop_number", (u["id"],))
    tenants = query_all("""SELECT DISTINCT t.id,t.full_name,t.email FROM `user` t
        WHERE t.role='TENANT' AND t.status='ACTIVE' AND t.deleted_at IS NULL
        AND (NOT EXISTS (SELECT 1 FROM shop_tenant st WHERE st.tenant_id=t.id AND st.is_active=1)
        OR EXISTS (SELECT 1 FROM shop_tenant st JOIN shop_owner so ON so.shop_id=st.shop_id
                   WHERE st.tenant_id=t.id AND st.is_active=1 AND so.owner_id=%s))
        ORDER BY t.full_name""", (u["id"],))
    return render_template("owner/leases.html", user=u, rows=rows, shops=shops, tenants=tenants,
                           agreement_number="LEASE-" + uuid.uuid4().hex[:10].upper())


@owner_bp.route("/leases/add", methods=["GET", "POST"])
@require_permission("LEASE_AGREEMENTS")
def lease_add():
    u = O()
    if request.method == "GET":
        return redirect(url_for("owner.leases") + "#new-lease")
    shops = query_all("""
        SELECT s.id, s.shop_number, s.name FROM shop s
        JOIN shop_owner so ON so.shop_id=s.id
        WHERE so.owner_id=%s AND s.deleted_at IS NULL
        ORDER BY s.shop_number
    """, (u["id"],))
    tenants = query_all("""
        SELECT DISTINCT t.id, t.full_name, t.email FROM `user` t
        WHERE t.role='TENANT' AND t.status='ACTIVE' AND t.deleted_at IS NULL
          AND (NOT EXISTS (
                SELECT 1 FROM shop_tenant st WHERE st.tenant_id=t.id AND st.is_active=1
              ) OR EXISTS (
                SELECT 1 FROM shop_tenant st
                JOIN shop_owner so ON so.shop_id=st.shop_id
                WHERE st.tenant_id=t.id AND st.is_active=1 AND so.owner_id=%s
              ))
        ORDER BY t.full_name
    """, (u["id"],))
    if request.method == "POST":
        shop_id = request.form.get("shop_id")
        tenant_id = request.form.get("tenant_id")
        if not any(str(shop["id"]) == str(shop_id) for shop in shops):
            abort(403)
        if not any(str(tenant["id"]) == str(tenant_id) for tenant in tenants):
            abort(403)
        try:
            start_date = datetime.strptime(request.form.get("start_date", ""), "%Y-%m-%d")
            end_date = datetime.strptime(request.form.get("end_date", ""), "%Y-%m-%d")
            monthly_rent = Decimal(request.form.get("monthly_rent", ""))
            deposit = Decimal(request.form.get("deposit", ""))
            if (end_date < start_date or not monthly_rent.is_finite() or not deposit.is_finite()
                    or monthly_rent <= 0 or deposit < 0
                    or monthly_rent > Decimal("9999999999.99")
                    or deposit > Decimal("9999999999.99")):
                raise ValueError
        except (ValueError, InvalidOperation):
            flash("Enter valid lease dates, a positive rent, and a non-negative deposit.", "danger")
            return redirect(url_for("owner.leases") + "#new-lease")

        status = request.form.get("status", "DRAFT")
        if status not in ("DRAFT", "ACTIVE"):
            abort(400)
        if status == "ACTIVE":
            conflict = query_one("""
                SELECT id FROM lease_agreement
                WHERE shop_id=%s AND status IN ('ACTIVE','EXPIRING')
                  AND start_date<=%s AND end_date>=%s LIMIT 1
            """, (shop_id, end_date, start_date))
            if conflict:
                flash("This shop already has an active lease for the selected dates.", "danger")
                return redirect(url_for("owner.leases") + "#new-lease")
            shop_assignment = query_one("SELECT id FROM shop_tenant WHERE shop_id=%s AND tenant_id<>%s AND is_active=1 LIMIT 1", (shop_id, tenant_id))
            if shop_assignment:
                flash("This shop is already assigned to another active tenant.", "danger")
                return redirect(url_for("owner.leases") + "#new-lease")
            current_assignment = query_one("SELECT shop_id FROM shop_tenant WHERE tenant_id=%s AND is_active=1 LIMIT 1", (tenant_id,))
            if current_assignment and str(current_assignment["shop_id"]) != str(shop_id):
                flash("This tenant is already assigned to another active shop.", "danger")
                return redirect(url_for("owner.leases") + "#new-lease")

        agreement_number = "LEASE-" + uuid.uuid4().hex[:10].upper()
        lease_id = str(uuid.uuid4())
        with get_cursor(commit=True) as cur:
            cur.execute("""
                INSERT INTO lease_agreement
                    (id,agreement_number,shop_id,owner_id,tenant_id,start_date,end_date,
                     monthly_rent,deposit,payment_terms,renewal_conditions,status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (lease_id, agreement_number, shop_id, u["id"], tenant_id, start_date, end_date,
                  monthly_rent, deposit, request.form.get("payment_terms") or None,
                  request.form.get("renewal_conditions") or None, status))
            if status == "ACTIVE":
                cur.execute("""
                    INSERT INTO shop_tenant (id,shop_id,tenant_id,lease_id,occupied_from,is_active)
                    VALUES (UUID(),%s,%s,%s,%s,1)
                    ON DUPLICATE KEY UPDATE lease_id=VALUES(lease_id), occupied_from=VALUES(occupied_from),
                                            occupied_to=NULL, is_active=1
                """, (shop_id, tenant_id, lease_id, start_date))
                cur.execute("UPDATE shop SET status='OCCUPIED' WHERE id=%s", (shop_id,))
        audit("LEASE_ADD", "Leases", record_id=lease_id, new=agreement_number)
        flash("Lease agreement created.", "success")
        return redirect(url_for("owner.leases"))

    return redirect(url_for("owner.leases"))


@owner_bp.route("/invoices")
@require_permission("RENT_INVOICES")
def invoices():
    u = O()
    rows = query_all("SELECT ri.*, s.shop_number, t.full_name AS tenant_name FROM rent_invoice ri JOIN shop s ON s.id=ri.shop_id JOIN `user` t ON t.id=ri.tenant_id WHERE ri.owner_id=%s ORDER BY ri.created_at DESC", (u["id"],))
    return render_template("owner/invoices.html", user=u, rows=rows)


@owner_bp.route("/payments")
@require_permission("COLLECT_RENT")
def payments():
    u = O()
    rows = query_all("SELECT p.*, ri.invoice_number, t.full_name AS tenant_name FROM payment p LEFT JOIN rent_invoice ri ON ri.id=p.invoice_id JOIN `user` t ON t.id=p.tenant_id WHERE p.tenant_id IN (SELECT tenant_id FROM shop_tenant st JOIN shop_owner so ON so.shop_id=st.shop_id WHERE so.owner_id=%s) ORDER BY p.payment_date DESC", (u["id"],))
    return render_template("owner/payments.html", user=u, rows=rows)


@owner_bp.route("/payment-history")
@require_permission("PAYMENT_HISTORY")
def payment_history():
    u = O()
    rows = query_all("SELECT p.*, ri.invoice_number, t.full_name AS tenant_name FROM payment p LEFT JOIN rent_invoice ri ON ri.id=p.invoice_id JOIN `user` t ON t.id=p.tenant_id WHERE p.tenant_id IN (SELECT tenant_id FROM shop_tenant st JOIN shop_owner so ON so.shop_id=st.shop_id WHERE so.owner_id=%s) ORDER BY p.payment_date DESC", (u["id"],))
    return render_template("owner/payment_history.html", user=u, rows=rows)


@owner_bp.route("/expenses")
@require_permission("EXPENSES")
def expenses():
    u = O()
    rows = query_all("SELECT e.*, c.name AS category, s.shop_number FROM expense e JOIN expense_category c ON c.id=e.category_id JOIN shop s ON s.id=e.shop_id WHERE s.id IN (SELECT shop_id FROM shop_owner WHERE owner_id=%s) ORDER BY e.created_at DESC", (u["id"],))
    return render_template("owner/expenses.html", user=u, rows=rows)


@owner_bp.route("/expense-approval")
@require_permission("APPROVE_EXPENSES")
def expense_approval():
    u = O()
    rows = query_all("SELECT e.*, c.name AS category, s.shop_number, cr.full_name AS creator FROM expense e JOIN expense_category c ON c.id=e.category_id JOIN shop s ON s.id=e.shop_id JOIN `user` cr ON cr.id=e.created_by WHERE e.status='PENDING' AND s.id IN (SELECT shop_id FROM shop_owner WHERE owner_id=%s) ORDER BY e.created_at DESC", (u["id"],))
    return render_template("owner/expense_approval.html", user=u, rows=rows)


@owner_bp.route("/expenses/<eid>/approve", methods=["POST"])
@require_permission("APPROVE_EXPENSES")
def expense_approve(eid):
    execute("UPDATE expense SET status='APPROVED', approved_by_id=%s, approved_at=NOW() WHERE id=%s", (O()["id"], eid), commit=True)
    audit("EXPENSE_APPROVE", "Expenses", record_id=eid, new="APPROVED")
    flash("Expense approved.", "success")
    return redirect(url_for("owner.expense_approval"))


@owner_bp.route("/expenses/<eid>/reject", methods=["POST"])
@require_permission("APPROVE_EXPENSES")
def expense_reject(eid):
    execute("UPDATE expense SET status='REJECTED' WHERE id=%s", (eid,), commit=True)
    audit("EXPENSE_REJECT", "Expenses", record_id=eid, new="REJECTED")
    flash("Expense rejected.", "success")
    return redirect(url_for("owner.expense_approval"))


@owner_bp.route("/payroll")
@require_permission("PAYROLL")
def payroll():
    u = O()
    search = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").upper()
    conditions, params = [], []
    if search:
        conditions.append("p.payroll_number LIKE %s")
        params.append(f"%{search}%")
    if status in ("DRAFT", "PROCESSING", "PAID", "CANCELLED"):
        conditions.append("p.status=%s")
        params.append(status)
    where_sql = " WHERE " + " AND ".join(conditions) if conditions else ""
    rows = query_all("""
        SELECT p.*,
               (SELECT COUNT(*) FROM payroll_item pi WHERE pi.payroll_id=p.id) AS items
        FROM payroll p
    """ + where_sql + " ORDER BY p.period_start DESC,p.created_at DESC", tuple(params))
    summary = query_one("""
        SELECT COUNT(*) AS runs,
               COALESCE(SUM(total_gross),0) AS gross,
               COALESCE(SUM(total_deductions),0) AS deductions,
               COALESCE(SUM(total_net),0) AS net,
               COALESCE(SUM(status='PAID'),0) AS paid_runs
        FROM payroll
    """)
    return render_template("owner/payroll.html", user=u, rows=rows, summary=summary,
                           search=search, selected_status=status)


@owner_bp.route("/payroll/<payroll_id>/pay", methods=["POST"])
@require_role("OWNER")
@require_permission("PAYROLL")
def payroll_pay(payroll_id):
    u = O()
    transaction_id = None
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT id,payroll_number,status FROM payroll WHERE id=%s FOR UPDATE", (payroll_id,))
        payroll = cur.fetchone()
        if not payroll:
            abort(404)
        if payroll["status"] == "PAID":
            flash("This payroll run has already been paid.", "info")
            return redirect(url_for("owner.payroll"))

        cur.execute("SELECT id,net,payment_status FROM payroll_item WHERE payroll_id=%s FOR UPDATE", (payroll_id,))
        items = cur.fetchall()
        unpaid_items = [item for item in items if item["payment_status"] != "PAID"]
        if not items:
            flash("This payroll run has no staff items to pay.", "warning")
            return redirect(url_for("owner.payroll"))
        if not unpaid_items:
            cur.execute("UPDATE payroll SET status='PAID',paid_at=COALESCE(paid_at,NOW()) WHERE id=%s", (payroll_id,))
            flash("All staff items in this payroll run are already paid.", "info")
            return redirect(url_for("owner.payroll"))

        amount = sum((Decimal(str(item["net"] or 0)) for item in unpaid_items), Decimal("0.00"))
        cur.execute("UPDATE payroll_item SET payment_status='PAID',paid_at=NOW() WHERE payroll_id=%s AND payment_status<>'PAID'", (payroll_id,))
        cur.execute("UPDATE payroll SET status='PAID',paid_at=NOW(),updated_at=NOW() WHERE id=%s", (payroll_id,))

        cur.execute("SELECT account_code,id,type FROM accounting_account WHERE account_code IN ('AST-001','EXP-001') AND is_active=1")
        accounts = {row["account_code"]: row for row in cur.fetchall()}
        if amount > 0 and "AST-001" in accounts and "EXP-001" in accounts:
            transaction_id = str(uuid.uuid4())
            cur.execute("INSERT INTO accounting_transaction (id,transaction_number,date,reference,description,status) VALUES (%s,%s,NOW(),%s,%s,'POSTED')",
                        (transaction_id,"JRN-"+uuid.uuid4().hex[:12].upper(),payroll["payroll_number"],f"Paid payroll {payroll['payroll_number']}"))
            for code,debit,credit in (("EXP-001",amount,Decimal("0")),("AST-001",Decimal("0"),amount)):
                account = accounts[code]
                cur.execute("INSERT INTO journal_entry (id,transaction_id,account_id,debit,credit,description,created_by) VALUES (UUID(),%s,%s,%s,%s,%s,%s)",
                            (transaction_id,account["id"],debit,credit,f"Payroll payment {payroll['payroll_number']}",u["id"]))
                normal_debit = account["type"] in ("ASSET","EXPENSE")
                delta = amount if normal_debit == (debit > 0) else -amount
                cur.execute("UPDATE accounting_account SET balance=balance+%s WHERE id=%s", (delta,account["id"]))

    audit("PAYROLL_MARK_PAID", "Payroll", record_id=payroll_id,
          new=f"{payroll['payroll_number']} · {len(unpaid_items)} staff · ₹{amount:.2f}")
    if transaction_id:
        audit("ACCOUNTING_TRANSACTION_POST", "Accounting", record_id=transaction_id,
              new=f"Payroll payment {payroll['payroll_number']} · Dr ₹{amount:.2f} / Cr ₹{amount:.2f}")
    flash(f"Paid {len(unpaid_items)} staff item(s) for ₹{amount:,.2f}.", "success")
    return redirect(url_for("owner.payroll"))


@owner_bp.route("/attendance")
@require_permission("MARK_ATTENDANCE")
def attendance():
    u = O()
    rows = query_all("SELECT a.*, s.employee_number, u.full_name FROM attendance a JOIN staff s ON s.id=a.staff_id JOIN `user` u ON u.id=s.user_id ORDER BY a.date DESC")
    return render_template("owner/attendance.html", user=u, rows=rows)


@owner_bp.route("/maintenance")
@require_permission("MAINTENANCE")
def maintenance():
    u = O()
    rows = query_all("""
        SELECT mt.*,s.shop_number,r.full_name AS requester,st.id AS assigned_staff_id,au.full_name AS assignee_name
        FROM maintenance_ticket mt JOIN shop s ON s.id=mt.shop_id JOIN `user` r ON r.id=mt.requester_id
        LEFT JOIN staff st ON st.id=mt.assignee_id LEFT JOIN `user` au ON au.id=st.user_id
        WHERE s.id IN (SELECT shop_id FROM shop_owner WHERE owner_id=%s) ORDER BY mt.created_at DESC
    """, (u["id"],))
    shops = query_all("SELECT s.id,s.shop_number,s.name FROM shop s JOIN shop_owner so ON so.shop_id=s.id WHERE so.owner_id=%s AND s.deleted_at IS NULL ORDER BY s.shop_number", (u["id"],))
    staff = query_all("SELECT st.id,u.full_name FROM staff st JOIN `user` u ON u.id=st.user_id WHERE st.is_active=1 ORDER BY u.full_name")
    for ticket in rows:
        ticket["attachments"] = query_all("SELECT * FROM maintenance_attachment WHERE ticket_id=%s ORDER BY uploaded_at DESC", (ticket["id"],))
        ticket["history"] = query_all("SELECT h.*,u.full_name FROM maintenance_status_history h LEFT JOIN `user` u ON u.id=h.changed_by WHERE h.ticket_id=%s ORDER BY h.created_at DESC", (ticket["id"],))
    return render_template("owner/maintenance.html", user=u, rows=rows, shops=shops, staff=staff,
                           ticket_number="MT-" + uuid.uuid4().hex[:8].upper())


@owner_bp.route("/maintenance/add", methods=["GET", "POST"])
@require_permission("CREATE_MAINTENANCE_TICKETS")
def maintenance_add():
    u = O()
    if request.method == "GET":
        return redirect(url_for("owner.maintenance") + "#new-ticket")
    shops = query_all("""
        SELECT s.* FROM shop s
        JOIN shop_owner so ON so.shop_id=s.id
        WHERE so.owner_id=%s AND s.deleted_at IS NULL
        ORDER BY s.shop_number
    """, (u["id"],))
    if request.method == "POST":
        shop_id = request.form.get("shop_id")
        if not any(str(shop["id"]) == str(shop_id) for shop in shops):
            abort(403)
        category = (request.form.get("category") or "").strip()
        description = (request.form.get("description") or "").strip()
        priority = request.form.get("priority") or "MEDIUM"
        assignee_id = request.form.get("assignee_id") or None
        if not category or not description or len(description) > 1000 or priority not in ("LOW", "MEDIUM", "HIGH", "URGENT"):
            flash("Enter a category and description.", "danger")
            return redirect(url_for("owner.maintenance") + "#new-ticket")
        if assignee_id and not query_one("SELECT id FROM staff WHERE id=%s AND is_active=1", (assignee_id,)):
            flash("Choose an active staff member for assignment.", "danger")
            return redirect(url_for("owner.maintenance") + "#new-ticket")
        due_date = None
        if request.form.get("due_date"):
            try:
                due_date = datetime.strptime(request.form["due_date"], "%Y-%m-%d")
            except ValueError:
                flash("Enter a valid due date.", "danger")
                return redirect(url_for("owner.maintenance") + "#new-ticket")
        ticket_id = str(uuid.uuid4())
        ticket_number = "MT-" + uuid.uuid4().hex[:8].upper()
        status = "ASSIGNED" if assignee_id else "OPEN"
        with get_cursor(commit=True) as cur:
            cur.execute("""INSERT INTO maintenance_ticket
                (id,ticket_number,shop_id,requester_id,assignee_id,category,description,priority,status,due_date)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (ticket_id,ticket_number,shop_id,u["id"],assignee_id,category,description,priority,status,due_date))
            cur.execute("INSERT INTO maintenance_status_history (id,ticket_id,changed_by,from_status,to_status,note) VALUES (UUID(),%s,%s,NULL,%s,'Ticket created')",
                        (ticket_id,u["id"],status))
            if assignee_id:
                cur.execute("SELECT user_id FROM staff WHERE id=%s", (assignee_id,))
                assigned_user = cur.fetchone()["user_id"]
                cur.execute("INSERT INTO notification (id,user_id,title,message,type) VALUES (UUID(),%s,'Maintenance ticket assigned',%s,'INFO')",
                            (assigned_user,f"Ticket {ticket_number} was assigned to you."))
        audit("TICKET_ADD", "Maintenance", record_id=ticket_id, new=f"{ticket_number} · {category} · {priority}")
        flash("Maintenance ticket created.", "success")
        return redirect(url_for("owner.maintenance"))
    return redirect(url_for("owner.maintenance") + "#new-ticket")


@owner_bp.route("/accounting")
@require_permission("ACCOUNTING")
def accounting():
    return redirect(url_for("manager.accounting"))


@owner_bp.route("/reports")
@require_permission("VIEW_FINANCIAL_REPORTS")
def reports():
    u = O()
    from app.routes.manager import _financial_report_data, _report_dates
    start_date, end_date = _report_dates()
    report = _financial_report_data(u, start_date, end_date)
    return render_template("owner/reports.html", user=u, report=report,
                           start_date=start_date, end_date=end_date)


@owner_bp.route("/distributions")
@require_role("OWNER")
def distributions():
    u = O()
    # Owner views own distributions
    shops = query_all("SELECT s.shop_number, s.name FROM shop s JOIN shop_owner so ON so.shop_id=s.id WHERE so.owner_id=%s", (u["id"],))
    dists = query_all("SELECT * FROM owner_distribution ORDER BY created_at DESC")
    return render_template("owner/distributions.html", user=u, shops=shops, dists=dists)


@owner_bp.route("/owner-distributions")
@require_role("OWNER")
def owner_distributions():
    u = O()
    recs = query_all("SELECT orr.*, s.shop_number FROM ownership_record orr JOIN shop s ON s.id=orr.shop_id WHERE orr.owner_id=%s", (u["id"],))
    return render_template("owner/owner_distributions.html", user=u, recs=recs)
