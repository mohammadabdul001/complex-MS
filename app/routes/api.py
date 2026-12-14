import csv
import io
from flask import Blueprint, jsonify, Response
from auth_helpers import require_login, get_current_user, has_permission
from database import query_all

api_bp = Blueprint("api", __name__)

@api_bp.route("/exports/rent.csv")
@require_login
def export_rent():
    u = get_current_user()
    if u["role"] not in ("MANAGER", "OWNER") or not has_permission(u, "RENT_INVOICES"):
        return jsonify({"error": "forbidden"}), 403
    owner_filter = "WHERE ri.owner_id=%s" if u["role"] == "OWNER" else ""
    params = (u["id"],) if owner_filter else ()
    rows = query_all("SELECT ri.invoice_number, s.shop_number, t.full_name, ri.amount, ri.status, ri.due_date FROM rent_invoice ri JOIN shop s ON s.id=ri.shop_id JOIN `user` t ON t.id=ri.tenant_id " + owner_filter + " ORDER BY ri.due_date", params)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["invoice_number", "shop_number", "tenant", "amount", "status", "due_date"])
    writer.writerows([[r["invoice_number"], r["shop_number"], r["full_name"], r["amount"], r["status"], r["due_date"]] for r in rows])
    return Response(output.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=rent.csv"})

@api_bp.route("/exports/shops.csv")
@require_login
def export_shops():
    u = get_current_user()
    if u["role"] not in ("MANAGER", "OWNER") or not has_permission(u, "VIEW_ALL_SHOPS"):
        return jsonify({"error": "forbidden"}), 403
    owner_join = "JOIN shop_owner so ON so.shop_id=s.id WHERE so.owner_id=%s AND s.deleted_at IS NULL" if u["role"] == "OWNER" else "WHERE s.deleted_at IS NULL"
    params = (u["id"],) if u["role"] == "OWNER" else ()
    rows = query_all("SELECT s.shop_number,s.name,s.floor,s.status,s.monthly_rent FROM shop s " + owner_join + " ORDER BY s.shop_number", params)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["shop_number", "name", "floor", "status", "monthly_rent"])
    writer.writerows([[r["shop_number"], r["name"], r["floor"], r["status"], r["monthly_rent"]] for r in rows])
    return Response(output.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=shops.csv"})

@api_bp.route("/permissions/matrix")
@require_login
def permissions_matrix():
    u = get_current_user()
    if u["role"] != "MANAGER":
        return jsonify({"error": "forbidden"}), 403
    from auth_helpers import ROLE_DEFAULTS, CONFIGURABLE_PERMISSIONS, PERMISSIONS
    return jsonify({"matrix": ROLE_DEFAULTS, "configurable": CONFIGURABLE_PERMISSIONS})
