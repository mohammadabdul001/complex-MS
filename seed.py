import uuid, bcrypt
from database import execute, executemany, query_one

def hash_password(password):
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

PW = hash_password("Complexos@2026")

ROLES = ["MANAGER", "OWNER", "TENANT", "STAFF"]

PERMISSIONS = [
    ("VIEW_ALL_SHOPS","View all shops","Shops","View all shops in the complex.",0),
    ("VIEW_FINANCIAL_REPORTS","View financial reports","Reports","View financial reports and analytics.",1),
    ("APPROVE_EXPENSES","Approve expenses","Expenses","Approve or reject expense submissions.",1),
    ("COLLECT_RENT","Collect rent","Rent","Collect rent payments from tenants.",1),
    ("MANAGE_EMPLOYEES","Manage employees","Staff","Manage employee profiles and payroll.",1),
    ("MARK_ATTENDANCE","Mark attendance","Attendance","Mark attendance records.",1),
    ("CREATE_MAINTENANCE_TICKETS","Create maintenance tickets","Maintenance","Create maintenance tickets.",0),
    ("VIEW_OWNER_DISTRIBUTIONS","View owner distributions","Distributions","View owner distribution records.",0),
    ("PAYROLL","Payroll","Payroll","Run and view payroll.",1),
    ("LEASE_AGREEMENTS","Rental or lease agreements","Leases","Manage lease agreements.",1),
    ("PAYMENT_HISTORY","Payment history","Payments","View payment history.",0),
    ("RENT_INVOICES","Rent invoices and payment history","Rent","View rent invoices and payment history.",1),
    ("ADD_MODIFY_ALL_RECORDS","Add and modify all records","System","Add and modify all records.",1),
    ("MAINTENANCE","Maintenance","Maintenance","View and manage maintenance records.",1),
    ("USER_ACCESS","User access","Users","Manage user access and accounts.",1),
    ("AUDIT_LOGS","Audit logs","Audit","View audit logs.",1),
    ("DISTRIBUTIONS","Distributions","Distributions","Manage owner distributions.",0),
    ("EXPENSES","Expenses","Expenses","Create and view expenses.",0),
    ("ACCOUNTING","Accounting","Accounting","View accounting records.",1),
    ("CUSTOMIZE_DASHBOARD","Customize dashboard layout","Dashboard","Reorder and hide dashboard cards for your account.",0),
    ("EDIT_DASHBOARD_RECORDS","Edit dashboard records","Dashboard","Edit the records shown on your dashboard within your account's data scope.",0),
    ("VIEW_OWN_SALARY_INVOICES","View own salary invoices","Payroll","View salary invoices for the signed-in staff member only.",0),
]

# role -> list of permission codes granted by default
ROLE_GRANTS = {}
for code,name,module,desc,cfg in PERMISSIONS:
    pass
ROLE_GRANTS["MANAGER"] = [c for c,_,_,_,_ in PERMISSIONS if c not in ("VIEW_OWNER_DISTRIBUTIONS","DISTRIBUTIONS","CUSTOMIZE_DASHBOARD","EDIT_DASHBOARD_RECORDS")]
ROLE_GRANTS["OWNER"] = [c for c,_,_,_,_ in PERMISSIONS]
ROLE_GRANTS["TENANT"] = ["VIEW_ALL_SHOPS","VIEW_FINANCIAL_REPORTS","COLLECT_RENT","CREATE_MAINTENANCE_TICKETS","LEASE_AGREEMENTS","RENT_INVOICES","MAINTENANCE","EXPENSES"]
ROLE_GRANTS["STAFF"] = ["MARK_ATTENDANCE","CREATE_MAINTENANCE_TICKETS","RENT_INVOICES","MAINTENANCE","EXPENSES","ACCOUNTING","VIEW_OWN_SALARY_INVOICES"]

def seed():
    # Roles
    for name in ROLES:
        execute("INSERT INTO `role` (id,name,is_system,description) VALUES (UUID(),%s,1,%s) ON DUPLICATE KEY UPDATE name=VALUES(name)", (name, f"{name} role"), commit=True)
    # Permissions
    pid_map = {}
    for code,name,module,desc,cfg in PERMISSIONS:
        execute("INSERT INTO `permission` (id,code,name,module,description,is_configurable) VALUES (UUID(),%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE code=VALUES(code)", (code,name,module,desc,cfg), commit=True)
        pid_map[code] = query_one("SELECT id FROM `permission` WHERE code=%s",(code,))["id"]
    # Role permissions
    role_id_map = {}
    for name in ROLES:
        role_id_map[name] = query_one("SELECT id FROM `role` WHERE name=%s",(name,))["id"]
    for role, codes in ROLE_GRANTS.items():
        for code in codes:
            execute("INSERT INTO role_permission (id,role_id,permission_id,granted) VALUES (UUID(),%s,%s,1) ON DUPLICATE KEY UPDATE granted=VALUES(granted)", (role_id_map[role], pid_map[code]), commit=True)

    # Sample owner, tenant, staff users (no manager)
    def add_user(email, phone, name, role, status="ACTIVE"):
        if query_one("SELECT id FROM `user` WHERE email=%s",(email,)):
            return query_one("SELECT id FROM `user` WHERE email=%s",(email,))["id"]
        execute("INSERT INTO `user` (id,email,phone,password_hash,full_name,role,status,email_verified) VALUES (UUID(),%s,%s,%s,%s,%s,%s,1)",
                (email,phone,PW,name,role,status), commit=True)
        return query_one("SELECT id FROM `user` WHERE email=%s",(email,))["id"]

    owner_id = add_user("owner@complexos.com","+1-555-0101","Sarah Owner","OWNER")
    tenant_id = add_user("tenant@complexos.com","+1-555-0102","Mike Tenant","TENANT")
    staff_id = add_user("staff@complexos.com","+1-555-0103","John Staff","STAFF")

    # Staff profile
    sid = query_one("SELECT id FROM staff WHERE user_id=%s",(staff_id,))
    if not sid:
        execute("INSERT INTO staff (id,user_id,employee_number,designation,department,base_salary) VALUES (UUID(),%s,'EMP-001','Maintenance Supervisor','Operations',30000)", (staff_id,), commit=True)

    # Shops
    def add_shop(num,name,floor,wing,area,stype,rent,dep,status):
        if query_one("SELECT id FROM shop WHERE shop_number=%s",(num,)):
            return query_one("SELECT id FROM shop WHERE shop_number=%s",(num,))["id"]
        execute("INSERT INTO shop (id,shop_number,name,floor,wing,area_sq_ft,shop_type,monthly_rent,security_deposit,status) VALUES (UUID(),%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (num,name,floor,wing,area,stype,rent,dep,status), commit=True)
        return query_one("SELECT id FROM shop WHERE shop_number=%s",(num,))["id"]

    s1 = add_shop("G-01","Fresh Mart","Ground","A",450,"Retail",45000,90000,"OCCUPIED")
    s2 = add_shop("G-02","Vacant Shop","Ground","A",380,"Retail",38000,76000,"AVAILABLE")
    s3 = add_shop("F-01","Style Studio","First","B",320,"Retail",32000,64000,"OCCUPIED")

    # Shop owners
    for sid_ in (s1,s2,s3):
        if not query_one("SELECT id FROM shop_owner WHERE shop_id=%s AND owner_id=%s",(sid_,owner_id)):
            execute("INSERT INTO shop_owner (id,shop_id,owner_id,ownership_percentage,is_primary) VALUES (UUID(),%s,%s,100,1)", (sid_,owner_id), commit=True)

    # Shop tenant
    if not query_one("SELECT id FROM shop_tenant WHERE shop_id=%s AND tenant_id=%s",(s1,tenant_id)):
        execute("INSERT INTO shop_tenant (id,shop_id,tenant_id,is_active) VALUES (UUID(),%s,%s,1)", (s1,tenant_id), commit=True)
    # Ownership record
    if not query_one("SELECT id FROM ownership_record WHERE owner_id=%s AND shop_id=%s",(owner_id,s1)):
        execute("INSERT INTO ownership_record (id,owner_id,shop_id,ownership_percentage,capital_contribution) VALUES (UUID(),%s,%s,100,500000)", (owner_id,s1), commit=True)

    # Lease
    if not query_one("SELECT id FROM lease_agreement WHERE agreement_number='LEASE-2026-001'"):
        execute("INSERT INTO lease_agreement (id,agreement_number,shop_id,owner_id,tenant_id,start_date,end_date,monthly_rent,deposit,payment_terms,status) VALUES (UUID(),'LEASE-2026-001',%s,%s,%s,'2026-01-01','2027-12-31',45000,90000,'Monthly in advance','ACTIVE')", (s1,owner_id,tenant_id), commit=True)
    lease_id = query_one("SELECT id FROM lease_agreement WHERE agreement_number='LEASE-2026-001'")["id"]
    execute("UPDATE shop_tenant SET lease_id=%s WHERE shop_id=%s AND tenant_id=%s", (lease_id,s1,tenant_id), commit=True)

    # Rent invoice
    if not query_one("SELECT id FROM rent_invoice WHERE invoice_number='INV-2026-12-001'"):
        execute("INSERT INTO rent_invoice (id,invoice_number,lease_id,shop_id,tenant_id,owner_id,amount,due_date,period_start,period_end,status) VALUES (UUID(),'INV-2026-12-001',%s,%s,%s,%s,45000,'2026-12-05','2026-12-01','2026-12-31','SENT')", (lease_id,s1,tenant_id,owner_id), commit=True)
    inv_id = query_one("SELECT id FROM rent_invoice WHERE invoice_number='INV-2026-12-001'")["id"]
    # Payment
    if not query_one("SELECT id FROM payment WHERE payment_number='PAY-2026-12-001'"):
        execute("INSERT INTO payment (id,payment_number,invoice_id,tenant_id,amount,method,reference,status) VALUES (UUID(),'PAY-2026-12-001',%s,%s,45000,'Bank Transfer','REF-123','COMPLETED')", (inv_id,tenant_id), commit=True)
        pay_id = query_one("SELECT id FROM payment WHERE payment_number='PAY-2026-12-001'")["id"]
        execute("INSERT INTO payment_allocation (id,payment_id,invoice_id,amount) VALUES (UUID(),%s,%s,45000)", (pay_id,inv_id), commit=True)
        execute("UPDATE rent_invoice SET status='PAID' WHERE id=%s", (inv_id,), commit=True)

    # Expense category
    if not query_one("SELECT id FROM expense_category WHERE code='MAINT'"):
        execute("INSERT INTO expense_category (id,name,code,description) VALUES (UUID(),'Maintenance','MAINT','General maintenance')", commit=True)
    cat_id = query_one("SELECT id FROM expense_category WHERE code='MAINT'")["id"]
    # Expense
    if not query_one("SELECT id FROM expense WHERE expense_number='EXP-2026-001'"):
        execute("INSERT INTO expense (id,expense_number,category_id,shop_id,amount,date,description,vendor,status,created_by) VALUES (UUID(),'EXP-2026-001',%s,%s,12000,'2026-12-01','Lift servicing','ABC Elevators','PENDING',%s)", (cat_id,s1,owner_id), commit=True)

    # Attendance
    if not query_one("SELECT id FROM attendance WHERE staff_id=(SELECT id FROM staff WHERE user_id=%s) AND DATE(date)='2026-12-09'",(staff_id,)):
        st = query_one("SELECT id FROM staff WHERE user_id=%s",(staff_id,))["id"]
        execute("INSERT INTO attendance (id,staff_id,date,status,check_in,check_out,working_hours) VALUES (UUID(),%s,'2026-12-09','PRESENT','2026-12-09 09:00:00','2026-12-09 17:00:00',8)", (st,), commit=True)

    # Maintenance ticket
    if not query_one("SELECT id FROM maintenance_ticket WHERE ticket_number='MT-2026-001'"):
        st = query_one("SELECT id FROM staff WHERE user_id=%s",(staff_id,))["id"]
        execute("INSERT INTO maintenance_ticket (id,ticket_number,shop_id,requester_id,assignee_id,category,description,priority,status) VALUES (UUID(),'MT-2026-001',%s,%s,%s,'Plumbing','Leaking tap','MEDIUM','OPEN')", (s1,tenant_id,st), commit=True)

    # Accounting accounts
    for code,name,typ,bal in [("AST-001","Cash and Bank","ASSET",0),("INC-001","Rent Income","INCOME",45000),("EXP-001","Maintenance Expense","EXPENSE",12000)]:
        if not query_one("SELECT id FROM accounting_account WHERE account_code=%s",(code,)):
            execute("INSERT INTO accounting_account (id,account_code,name,type,balance) VALUES (UUID(),%s,%s,%s,%s)", (code,name,typ,bal), commit=True)

    # System setting
    if not query_one("SELECT id FROM system_setting WHERE `key`='app_name'"):
        execute("INSERT INTO system_setting (id,`key`,value,category) VALUES (UUID(),'app_name','ComplexMS','general')", commit=True)

    print("Seed completed.")
    print("Credentials: owner@complexos.com / tenant@complexos.com / staff@complexos.com  (password: Complexos@2026)")
    print("Create Manager via /setup")

if __name__ == "__main__":
    seed()
