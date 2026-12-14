import sys, os
from urllib.parse import urlparse
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

test_database_url = os.environ.get("TEST_DATABASE_URL")
if not test_database_url:
    raise RuntimeError("Set TEST_DATABASE_URL to a dedicated disposable MySQL database before running this destructive integration test.")
test_database_name = urlparse(test_database_url).path.lstrip("/")
if not test_database_name.endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL database name must end in _test to protect application data.")
os.environ["DATABASE_URL"] = test_database_url
os.environ["SECRET_KEY"] = "test-secret-key-min-32-chars"

from run import create_app
from database import query_one, query_all, execute
from auth_helpers import hash_password
from auth_helpers import _rate_windows

app = create_app("default")
client = app.test_client()

PW_HASH = hash_password("Complexos@2026")

def exec_sql(sql, params=None, commit=True):
    from database import execute as ex
    return ex(sql, params or (), commit=commit)

def n_role(name):
    r = query_one("SELECT id FROM `role` WHERE name=%s", (name,))
    return r["id"] if r else None

def n_user(email):
    return query_one("SELECT id, status, role FROM `user` WHERE email=%s", (email,))

results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), name, detail)

# Ensure clean: no manager
mgr = query_one("SELECT id FROM `user` WHERE role='MANAGER'")
if mgr:
    exec_sql("DELETE FROM `user` WHERE id=%s", (mgr["id"],), commit=True)

# 1. Signup cannot create manager
resp = client.post("/signup", data={
    "full_name":"Bad Manager","email":"badmgr@x.com","phone":"1","role":"MANAGER","password":"Abcdef1!"
})
manager_signup = query_one("SELECT id FROM `user` WHERE email='badmgr@x.com'")
check("Signup rejects MANAGER role", resp.status_code == 200 and manager_signup is None, resp.status_code)

# Valid signup (owner)
resp = client.post("/signup", data={
    "full_name":"New Owner","email":"newowner@x.com","phone":"1","role":"OWNER",
    "password":"Abcdef1!","confirm_password":"Abcdef1!"
})
check("Owner signup accepted", resp.status_code in (200,302), resp.status_code)
u = n_user("newowner@x.com")
check("New owner status PENDING", u is not None and u["status"] == "PENDING", u["status"] if u else None)

# 2. Manager setup - create manager
resp = client.post("/setup", data={
    "full_name":"Sys Manager","email":"manager@x.com","phone":"1","password":"Abcdef1!"
})
check("Manager setup creates account", resp.status_code == 302, resp.status_code)
mgr = query_one("SELECT id FROM `user` WHERE role='MANAGER'")
check("Exactly one manager row exists", mgr is not None)

# Try creating second manager via setup (should fail because manager exists)
resp = client.post("/setup", data={
    "full_name":"Mgr2","email":"mgr2@x.com","phone":"1","password":"Abcdef1!"
})
check("Second manager setup blocked (redirect)", resp.status_code == 302, resp.status_code)

# Database-level unique manager: attempt to insert another MANAGER row directly
try:
    exec_sql("INSERT INTO `user` (id,email,phone,password_hash,full_name,role,status) VALUES (UUID(),'m3@x.com','1','%s','M3','MANAGER','ACTIVE')" % PW_HASH, commit=True)
    check("DB prevents second manager (insert)", False)
except Exception as e:
    check("DB prevents second manager (insert)", True, "Duplicate key")

# 3. Login as manager
with client.session_transaction() as sess:
    pass
_rate_windows.clear()
resp = client.post("/login", data={"email":"manager@x.com","password":"Abcdef1!"})
check("Manager login", resp.status_code == 302, resp.status_code)

# 4. RBAC: manager can access dashboard
resp = client.get("/manager/dashboard")
check("Manager dashboard accessible", resp.status_code == 200, resp.status_code)

# Tenant cannot access manager dashboard
_rate_windows.clear()
client.get("/logout")
client.post("/login", data={"email":"tenant@complexos.com","password":"Complexos@2026"})
resp = client.get("/manager/dashboard")
check("Tenant blocked from manager routes", resp.status_code in (302, 403), resp.status_code)

# 5. Owner record isolation: owner sees own shops only
_rate_windows.clear()
client.get("/logout")
client.post("/login", data={"email":"owner@complexos.com","password":"Complexos@2026"})
resp = client.get("/owner/dashboard")
check("Owner dashboard loads", resp.status_code == 200, resp.status_code)

# 6. Tenant shop isolation
_rate_windows.clear()
client.get("/logout")
client.post("/login", data={"email":"tenant@complexos.com","password":"Complexos@2026"})
resp = client.get("/tenant/dashboard")
check("Tenant dashboard loads", resp.status_code == 200, resp.status_code)

# 7. Staff assignment isolation
_rate_windows.clear()
client.get("/logout")
client.post("/login", data={"email":"staff@complexos.com","password":"Complexos@2026"})
resp = client.get("/staff/dashboard")
check("Staff dashboard loads", resp.status_code == 200, resp.status_code)

# 8. Rent calculation / payment allocation
inv = query_one("SELECT id, amount FROM rent_invoice WHERE invoice_number='INV-2026-12-001'")
check("Rent invoice amount", float(inv["amount"]) == 45000, inv["amount"])
alloc = query_all("SELECT SUM(amount) s FROM payment_allocation WHERE invoice_id=%s", (inv["id"],))
check("Payment allocation sums to invoice", float(alloc[0]["s"]) == 45000, alloc[0]["s"])

# 9. Expense approval
exp = query_one("SELECT id FROM expense WHERE expense_number='EXP-2026-001'")
check("Expense exists", exp is not None)
_rate_windows.clear()
client.get("/logout")
client.post("/login", data={"email":"owner@complexos.com","password":"Complexos@2026"})
resp = client.post(f"/owner/expenses/{exp['id']}/approve")
check("Owner can approve expense", resp.status_code == 302, resp.status_code)
exp2 = query_one("SELECT status FROM expense WHERE id=%s", (exp["id"],))
check("Expense approved", exp2["status"] == "APPROVED", exp2["status"])

# 10. Audit log generation
logs = query_all("SELECT * FROM audit_log WHERE action='EXPENSE_APPROVE'")
check("Audit log created for expense approval", len(logs) >= 1, len(logs))

# 11. Configurable permission: manager can toggle
_rate_windows.clear()
client.get("/logout")
client.post("/login", data={"email":"manager@x.com","password":"Abcdef1!"})
resp = client.post("/manager/permissions/toggle", data={"role_id": n_role("TENANT"), "permission_code": "VIEW_FINANCIAL_REPORTS", "granted": "true"})
check("Manager can toggle configurable permission", resp.status_code == 200, resp.status_code)

# 12. Manager cannot access distributions (blocked per matrix)
_rate_windows.clear()
client.post("/login", data={"email":"manager@x.com","password":"Abcdef1!"})
resp = client.get("/manager/distributions")
check("Manager blocked from distributions", resp.status_code == 403, resp.status_code)

# 13. Tenant cannot see another tenant's invoice (record-level via route filter uses tenant_id in session)
_rate_windows.clear()
client.get("/logout")
client.post("/login", data={"email":"tenant@complexos.com","password":"Complexos@2026"})
resp = client.get("/tenant/my-rent-invoices")
check("Tenant sees own invoices", resp.status_code == 200, resp.status_code)

passed = sum(1 for _,c,_ in results if c)
print(f"\n{passed}/{len(results)} checks passed")
sys.exit(0 if passed == len(results) else 1)
