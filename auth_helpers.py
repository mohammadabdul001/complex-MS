import bcrypt
import jwt
import time
from datetime import datetime, timedelta, timezone
from flask import session, request, current_app, g
from database import query_one, query_all, execute, get_cursor

ROLES = ["MANAGER", "OWNER", "TENANT", "STAFF"]

# Permission codes mirroring the required matrix.
PERMISSIONS = {
    "VIEW_ALL_SHOPS": ("View all shops", "Shops", False),
    "VIEW_FINANCIAL_REPORTS": ("View financial reports", "Reports", True),
    "APPROVE_EXPENSES": ("Approve expenses", "Expenses", True),
    "COLLECT_RENT": ("Collect rent", "Rent", True),
    "MANAGE_EMPLOYEES": ("Manage employees", "Staff", True),
    "MARK_ATTENDANCE": ("Mark attendance", "Attendance", True),
    "CREATE_MAINTENANCE_TICKETS": ("Create maintenance tickets", "Maintenance", False),
    "VIEW_OWNER_DISTRIBUTIONS": ("View owner distributions", "Distributions", False),
    "PAYROLL": ("Payroll", "Payroll", True),
    "LEASE_AGREEMENTS": ("Rental or lease agreements", "Leases", True),
    "PAYMENT_HISTORY": ("Payment history", "Payments", False),
    "RENT_INVOICES": ("Rent invoices and payment history", "Rent", True),
    "ADD_MODIFY_ALL_RECORDS": ("Add and modify all records", "System", True),
    "MAINTENANCE": ("Maintenance", "Maintenance", True),
    "USER_ACCESS": ("User access", "Users", True),
    "AUDIT_LOGS": ("Audit logs", "Audit", True),
    "DISTRIBUTIONS": ("Distributions", "Distributions", False),
    "EXPENSES": ("Expenses", "Expenses", False),
    "ACCOUNTING": ("Accounting", "Accounting", True),
    "CUSTOMIZE_DASHBOARD": ("Customize dashboard layout", "Dashboard", False),
    "EDIT_DASHBOARD_RECORDS": ("Edit dashboard records", "Dashboard", False),
    "VIEW_OWN_SALARY_INVOICES": ("View own salary invoices", "Payroll", False),
}

CONFIGURABLE_PERMISSIONS = [code for code, (_, _, cfg) in PERMISSIONS.items() if cfg]

# Role defaults from the matrix (scope semantics).
ROLE_DEFAULTS = {
    "MANAGER": {
        "VIEW_ALL_SHOPS": "allowed", "VIEW_FINANCIAL_REPORTS": "configurable",
        "APPROVE_EXPENSES": "configurable", "COLLECT_RENT": "configurable",
        "MANAGE_EMPLOYEES": "configurable", "MARK_ATTENDANCE": "configurable",
        "CREATE_MAINTENANCE_TICKETS": "allowed", "VIEW_OWNER_DISTRIBUTIONS": "no_access",
        "PAYROLL": "configurable", "LEASE_AGREEMENTS": "configurable",
        "PAYMENT_HISTORY": "allowed", "RENT_INVOICES": "configurable",
        "ADD_MODIFY_ALL_RECORDS": "configurable", "MAINTENANCE": "configurable",
        "USER_ACCESS": "configurable", "AUDIT_LOGS": "configurable",
        "DISTRIBUTIONS": "no_access", "EXPENSES": "allowed", "ACCOUNTING": "configurable",
        "CUSTOMIZE_DASHBOARD": "no_access", "EDIT_DASHBOARD_RECORDS": "no_access",
        "VIEW_OWN_SALARY_INVOICES": "no_access",
    },
    "OWNER": {
        "VIEW_ALL_SHOPS": "allowed", "VIEW_FINANCIAL_REPORTS": "allowed",
        "APPROVE_EXPENSES": "allowed", "COLLECT_RENT": "allowed",
        "MANAGE_EMPLOYEES": "allowed", "MARK_ATTENDANCE": "allowed",
        "CREATE_MAINTENANCE_TICKETS": "allowed", "VIEW_OWNER_DISTRIBUTIONS": "allowed",
        "PAYROLL": "allowed", "LEASE_AGREEMENTS": "allowed",
        "PAYMENT_HISTORY": "allowed", "RENT_INVOICES": "allowed",
        "ADD_MODIFY_ALL_RECORDS": "allowed", "MAINTENANCE": "allowed",
        "USER_ACCESS": "allowed", "AUDIT_LOGS": "allowed",
        "DISTRIBUTIONS": "allowed", "EXPENSES": "allowed", "ACCOUNTING": "allowed",
        "CUSTOMIZE_DASHBOARD": "allowed", "EDIT_DASHBOARD_RECORDS": "allowed",
        "VIEW_OWN_SALARY_INVOICES": "no_access",
    },
    "TENANT": {
        "VIEW_ALL_SHOPS": "own_shop", "VIEW_FINANCIAL_REPORTS": "own_bills",
        "APPROVE_EXPENSES": "no_access", "COLLECT_RENT": "own_shop",
        "MANAGE_EMPLOYEES": "no_access", "MARK_ATTENDANCE": "no_access",
        "CREATE_MAINTENANCE_TICKETS": "allowed", "VIEW_OWNER_DISTRIBUTIONS": "no_access",
        "PAYROLL": "no_access", "LEASE_AGREEMENTS": "own_shop",
        "PAYMENT_HISTORY": "no_access", "RENT_INVOICES": "own_shop",
        "ADD_MODIFY_ALL_RECORDS": "no_access", "MAINTENANCE": "own_shop",
        "USER_ACCESS": "no_access", "AUDIT_LOGS": "no_access",
        "DISTRIBUTIONS": "no_access", "EXPENSES": "allowed", "ACCOUNTING": "no_access",
        "CUSTOMIZE_DASHBOARD": "no_access", "EDIT_DASHBOARD_RECORDS": "no_access",
        "VIEW_OWN_SALARY_INVOICES": "no_access",
    },
    "STAFF": {
        "VIEW_ALL_SHOPS": "no_access", "VIEW_FINANCIAL_REPORTS": "no_access",
        "APPROVE_EXPENSES": "no_access", "COLLECT_RENT": "no_access",
        "MANAGE_EMPLOYEES": "no_access", "MARK_ATTENDANCE": "own",
        "CREATE_MAINTENANCE_TICKETS": "allowed", "VIEW_OWNER_DISTRIBUTIONS": "no_access",
        "PAYROLL": "no_access", "LEASE_AGREEMENTS": "no_access",
        "PAYMENT_HISTORY": "no_access", "RENT_INVOICES": "own",
        "ADD_MODIFY_ALL_RECORDS": "no_access", "MAINTENANCE": "allowed",
        "USER_ACCESS": "no_access", "AUDIT_LOGS": "no_access",
        "DISTRIBUTIONS": "no_access", "EXPENSES": "allowed", "ACCOUNTING": "own",
        "CUSTOMIZE_DASHBOARD": "no_access", "EDIT_DASHBOARD_RECORDS": "no_access",
        "VIEW_OWN_SALARY_INVOICES": "own",
    },
}


def hash_password(password):
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password, hashval):
    return bcrypt.checkpw(password.encode("utf-8"), hashval.encode("utf-8"))


def make_token(payload, expires_seconds):
    secret = current_app.config["SECRET_KEY"]
    return jwt.encode({**payload, "exp": datetime.now(timezone.utc) + timedelta(seconds=expires_seconds)}, secret, algorithm="HS256")


def decode_token(token):
    secret = current_app.config["SECRET_KEY"]
    try:
        return jwt.decode(token, secret, algorithms=["HS256"])
    except Exception:
        return None


def get_current_user():
    """Return dict user from session or None."""
    if "user_id" not in session:
        return None
    if not getattr(g, "_user", None):
        g._user = query_one("SELECT * FROM `user` WHERE id=%s AND deleted_at IS NULL", (session["user_id"],))
    if not g._user or g._user["status"] != "ACTIVE":
        session.clear()
        g._user = None
    return g._user


def login_user(user):
    session.clear()
    session["user_id"] = user["id"]
    session["user_role"] = user["role"]
    session.permanent = True


def logout_user():
    session.clear()


def require_login(view):
    from functools import wraps
    from flask import redirect, url_for, flash
    @wraps(view)
    def wrapper(*a, **k):
        if not get_current_user():
            flash("Please log in.", "warning")
            return redirect(url_for("auth.login"))
        return view(*a, **k)
    return wrapper


def require_role(*allowed):
    from functools import wraps
    from flask import abort
    def deco(view):
        @wraps(view)
        def wrapper(*a, **k):
            u = get_current_user()
            if not u or u["role"] not in allowed:
                abort(403)
            return view(*a, **k)
        return wrapper
    return deco


def get_user_permissions(user):
    """Return set of permission codes granted to user (role + overrides)."""
    role = user["role"]
    granted = set()
    # role defaults
    for code, scope in ROLE_DEFAULTS.get(role, {}).items():
        if scope != "no_access":
            granted.add(code)
    # db role_permission rows override
    rows = query_all("""
        SELECT p.code, rp.granted
        FROM role_permission rp JOIN permission p ON p.id=rp.permission_id
        WHERE rp.role_id=(SELECT id FROM `role` WHERE name=%s)
    """, (role,))
    for r in rows:
        if r["granted"]:
            granted.add(r["code"])
        else:
            granted.discard(r["code"])
    # user overrides
    rows = query_all("""
        SELECT p.code, upo.granted
        FROM user_permission_override upo JOIN permission p ON p.id=upo.permission_id
        WHERE upo.user_id=%s
    """, (user["id"],))
    for r in rows:
        if r["granted"]:
            granted.add(r["code"])
        else:
            granted.discard(r["code"])
    return granted


def has_permission(user, code):
    return code in get_user_permissions(user)


def require_permission(code):
    from functools import wraps
    from flask import abort
    def deco(view):
        @wraps(view)
        def wrapper(*a, **k):
            u = get_current_user()
            if not u or code not in get_user_permissions(u):
                abort(403)
            return view(*a, **k)
        return wrapper
    return deco


def audit(action, module, record_id=None, previous=None, new=None):
    u = get_current_user()
    ip = request.headers.get("X-Forwarded-For", request.remote_addr)
    if ip and "," in ip:
        ip = ip.split(",")[0].strip()
    execute(
        "INSERT INTO audit_log (id,user_id,user_role,action,module,record_id,previous_value,new_value,ip_address) VALUES (UUID(),%s,%s,%s,%s,%s,%s,%s,%s)",
        (u["id"] if u else None, u["role"] if u else None, action, module, record_id, previous, new, ip),
        commit=True,
    )


# rate limiting (in-memory)
_rate_windows = {}


def rate_limited(key, max_attempts, window_seconds):
    now = time.time()
    win = _rate_windows.get(key)
    if not win or now > win["reset"]:
        _rate_windows[key] = {"count": 1, "reset": now + window_seconds}
        return False
    if win["count"] >= max_attempts:
        return True
    win["count"] += 1
    return False
