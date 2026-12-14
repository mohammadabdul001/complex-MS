from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from auth_helpers import require_login, require_role, require_permission, get_current_user, has_permission, audit
from database import query_one, query_all, execute, get_cursor
import uuid

tenant_bp = Blueprint("tenant", __name__)

def T():
    return get_current_user()


@tenant_bp.route("/dashboard")
@require_role("MANAGER", "TENANT")
def dashboard():
    u = T()
    st = query_one("SELECT s.*, st.occupied_from FROM shop_tenant st JOIN shop s ON s.id=st.shop_id WHERE st.tenant_id=%s AND st.is_active=1", (u["id"],))
    invoices = query_all("""
        SELECT ri.amount,ri.late_fee,ri.status,ri.due_date,
          COALESCE((SELECT SUM(CASE WHEN p.status='REFUNDED' THEN -1 ELSE 1 END *
            CASE WHEN pa.id IS NOT NULL THEN pa.amount ELSE p.amount END)
            FROM payment p LEFT JOIN payment_allocation pa ON pa.payment_id=p.id AND pa.invoice_id=ri.id
            WHERE p.status IN ('COMPLETED','REFUNDED') AND (pa.id IS NOT NULL OR (p.invoice_id=ri.id AND NOT EXISTS
              (SELECT 1 FROM payment_allocation any_pa WHERE any_pa.payment_id=p.id)))),0) AS paid_amount
        FROM rent_invoice ri WHERE ri.tenant_id=%s AND ri.status NOT IN ('DRAFT','VOIDED')
    """, (u["id"],))
    paid = sum(float(i["paid_amount"] or 0) for i in invoices)
    outstanding = sum(max(float(i["amount"] + (i["late_fee"] or 0) - (i["paid_amount"] or 0)), 0)
                      for i in invoices)
    tickets = query_all("SELECT mt.*, s.shop_number FROM maintenance_ticket mt JOIN shop s ON s.id=mt.shop_id WHERE mt.requester_id=%s ORDER BY mt.created_at DESC", (u["id"],))
    for ticket in tickets:
        ticket["attachments"] = query_all("SELECT * FROM maintenance_attachment WHERE ticket_id=%s ORDER BY uploaded_at DESC", (ticket["id"],))
        ticket["history"] = query_all("SELECT h.*,u.full_name FROM maintenance_status_history h LEFT JOIN `user` u ON u.id=h.changed_by WHERE h.ticket_id=%s ORDER BY h.created_at DESC", (ticket["id"],))
    stats = {"shop": st, "monthly_rent": float(st["monthly_rent"]) if st else 0, "paid": paid, "outstanding": outstanding}
    features = []
    feature_options = [
        ("VIEW_ALL_SHOPS", "My shop", "View your assigned shop and rental details", "tenant.my_shop", "building"),
        ("LEASE_AGREEMENTS", "My lease", "Review your lease agreement and terms", "tenant.my_lease", "file-text"),
        ("RENT_INVOICES", "Rent invoices & payments", "View invoices, payment history, and receipts", "tenant.my_rent_invoices", "receipt"),
        ("VIEW_FINANCIAL_REPORTS", "My bills", "Review bills and outstanding amounts", "tenant.my_bills", "bar-chart"),
        ("CREATE_MAINTENANCE_TICKETS", "Maintenance requests", "Create a ticket and follow its updates", "tenant.maintenance_requests", "tool"),
        ("EXPENSES", "Shop expenses", "View expenses recorded for your shop", "tenant.expenses", "bill"),
    ]
    for permission, title, description, endpoint, icon in feature_options:
        if has_permission(u, permission):
            features.append({"title": title, "description": description, "url": url_for(endpoint), "icon": icon})
    return render_template("tenant/dashboard.html", user=u, stats=stats, tickets=tickets,
                           features=features,
                           can_customize_dashboard=has_permission(u, "CUSTOMIZE_DASHBOARD"),
                           can_edit_dashboard_records=has_permission(u, "EDIT_DASHBOARD_RECORDS"))


@tenant_bp.route("/dashboard/tickets/<tid>/edit", methods=["POST"])
@require_role("TENANT")
@require_permission("EDIT_DASHBOARD_RECORDS")
def dashboard_ticket_update(tid):
    u = T()
    ticket = query_one("SELECT id,status FROM maintenance_ticket WHERE id=%s AND requester_id=%s", (tid, u["id"]))
    if not ticket:
        abort(404)
    if ticket["status"] != "OPEN":
        flash("Only open maintenance tickets can be edited from the dashboard.", "warning")
        return redirect(url_for("tenant.dashboard"))
    category = (request.form.get("category") or "").strip()
    description = (request.form.get("description") or "").strip()
    priority = request.form.get("priority") or "MEDIUM"
    if not category or not description or priority not in ("LOW", "MEDIUM", "HIGH", "URGENT"):
        flash("Enter a category, description, and valid priority.", "danger")
        return redirect(url_for("tenant.dashboard"))
    execute("UPDATE maintenance_ticket SET category=%s,description=%s,priority=%s,updated_at=NOW() WHERE id=%s",
            (category, description, priority, tid), commit=True)
    audit("DASHBOARD_TICKET_EDIT", "Maintenance", record_id=tid, new=category)
    flash("Maintenance ticket updated.", "success")
    return redirect(url_for("tenant.dashboard"))


@tenant_bp.route("/my-shop")
@require_role("MANAGER", "TENANT")
def my_shop():
    u = T()
    shop = query_one("SELECT s.* FROM shop s JOIN shop_tenant st ON st.shop_id=s.id WHERE st.tenant_id=%s AND st.is_active=1", (u["id"],))
    if not shop:
        flash("No shop assigned.", "warning")
    return render_template("tenant/my_shop.html", user=u, shop=shop)


@tenant_bp.route("/my-lease")
@require_permission("LEASE_AGREEMENTS")
def my_lease():
    u = T()
    lease = query_one("SELECT la.*, s.shop_number FROM lease_agreement la JOIN shop s ON s.id=la.shop_id WHERE la.tenant_id=%s ORDER BY la.created_at DESC LIMIT 1", (u["id"]))
    return render_template("tenant/my_lease.html", user=u, lease=lease)


@tenant_bp.route("/my-rent-invoices")
@require_permission("RENT_INVOICES")
def my_rent_invoices():
    u = T()
    rows = query_all("""
        SELECT ri.*,
          COALESCE((SELECT SUM(CASE WHEN p.status='REFUNDED' THEN -1 ELSE 1 END *
            CASE WHEN pa.id IS NOT NULL THEN pa.amount ELSE p.amount END)
            FROM payment p LEFT JOIN payment_allocation pa ON pa.payment_id=p.id AND pa.invoice_id=ri.id
            WHERE p.status IN ('COMPLETED','REFUNDED') AND (pa.id IS NOT NULL OR (p.invoice_id=ri.id AND NOT EXISTS
              (SELECT 1 FROM payment_allocation any_pa WHERE any_pa.payment_id=p.id)))),0) AS paid_amount
        FROM rent_invoice ri WHERE ri.tenant_id=%s ORDER BY ri.due_date DESC
    """, (u["id"],))
    return render_template("tenant/my_rent_invoices.html", user=u, rows=rows)


@tenant_bp.route("/my-bills")
@require_permission("VIEW_FINANCIAL_REPORTS")
def my_bills():
    u = T()
    rows = query_all("SELECT * FROM rent_invoice WHERE tenant_id=%s ORDER BY due_date DESC", (u["id"]))
    return render_template("tenant/my_bills.html", user=u, rows=rows)


@tenant_bp.route("/my-shop-payment-info")
@require_permission("RENT_INVOICES")
def my_shop_payment_info():
    u = T()
    rows = query_all("SELECT p.*, ri.invoice_number FROM payment p LEFT JOIN rent_invoice ri ON ri.id=p.invoice_id WHERE p.tenant_id=%s ORDER BY p.payment_date DESC", (u["id"]))
    return render_template("tenant/my_shop_payment_info.html", user=u, rows=rows)


@tenant_bp.route("/maintenance-requests")
@require_permission("CREATE_MAINTENANCE_TICKETS")
def maintenance_requests():
    u = T()
    rows = query_all("SELECT mt.*, s.shop_number FROM maintenance_ticket mt JOIN shop s ON s.id=mt.shop_id WHERE mt.requester_id=%s ORDER BY mt.created_at DESC", (u["id"],))
    shop = query_one("SELECT s.* FROM shop s JOIN shop_tenant st ON st.shop_id=s.id WHERE st.tenant_id=%s AND st.is_active=1", (u["id"],))
    return render_template("tenant/maintenance_requests.html", user=u, rows=rows, shop=shop,
                           ticket_number="MT-" + uuid.uuid4().hex[:8].upper())


@tenant_bp.route("/maintenance-requests/add", methods=["GET", "POST"])
@require_permission("CREATE_MAINTENANCE_TICKETS")
def maintenance_add():
    u = T()
    if request.method == "GET":
        return redirect(url_for("tenant.maintenance_requests") + "#new-ticket")
    shop = query_one("SELECT s.* FROM shop s JOIN shop_tenant st ON st.shop_id=s.id WHERE st.tenant_id=%s AND st.is_active=1", (u["id"],))
    if request.method == "POST":
        if not shop:
            flash("No shop assigned.", "danger")
            return redirect(url_for("tenant.maintenance_requests") + "#new-ticket")
        category = (request.form.get("category") or "").strip()
        description = (request.form.get("description") or "").strip()
        priority = request.form.get("priority") or "MEDIUM"
        if not category or not description or priority not in ("LOW", "MEDIUM", "HIGH", "URGENT"):
            flash("Enter a category, description, and valid priority.", "danger")
            return redirect(url_for("tenant.maintenance_requests") + "#new-ticket")
        ticket_id = str(uuid.uuid4())
        ticket_number = "MT-" + uuid.uuid4().hex[:8].upper()
        with get_cursor(commit=True) as cur:
            cur.execute("INSERT INTO maintenance_ticket (id,ticket_number,shop_id,requester_id,category,description,priority,status) VALUES (%s,%s,%s,%s,%s,%s,%s,'OPEN')",
                        (ticket_id,ticket_number,shop["id"],u["id"],category,description,priority))
            cur.execute("INSERT INTO maintenance_status_history (id,ticket_id,changed_by,from_status,to_status,note) VALUES (UUID(),%s,%s,NULL,'OPEN','Ticket created by tenant')",
                        (ticket_id,u["id"]))
        audit("TICKET_ADD", "Maintenance", new=category)
        flash("Maintenance ticket created.", "success")
        return redirect(url_for("tenant.maintenance_requests"))
    return redirect(url_for("tenant.maintenance_requests"))


@tenant_bp.route("/expenses")
@require_permission("EXPENSES")
def expenses():
    u = T()
    rows = query_all("""
        SELECT e.* FROM expense e
        WHERE e.shop_id IN (SELECT st.shop_id FROM shop_tenant st WHERE st.tenant_id=%s AND st.is_active=1)
        ORDER BY e.created_at DESC LIMIT 50
    """, (u["id"],))
    return render_template("tenant/expenses.html", user=u, rows=rows)


@tenant_bp.route("/notifications")
@require_login
def notifications():
    u = T()
    rows = query_all("SELECT * FROM notification WHERE user_id=%s ORDER BY created_at DESC", (u["id"]))
    return render_template("tenant/notifications.html", user=u, rows=rows)


@tenant_bp.route("/profile")
@require_login
def profile():
    u = T()
    return render_template("tenant/profile.html", user=u)
