# ComplexMS — Commercial Complex Management System

ComplexMS is a full-stack Commercial Complex Management System built with **Flask (Python)**, **HTML/CSS**, and **MySQL 8+**. It manages commercial shops, owners, tenants, staff, rent, leases, expenses, payroll, accounting, maintenance, distributions, payments, and audit logs with strict Role-Based Access Control (RBAC).

## Tech Stack

- **Backend:** Flask 3, Python 3.12
- **Frontend:** HTML5, CSS3 (custom professional theme), vanilla JS
- **Database:** MySQL 8+ (PyMySQL)
- **Auth:** bcrypt password hashing, JWT tokens, server-side sessions
- **Deployment:** Docker & Docker Compose

## Four Roles (exactly)

1. **Manager** — exactly one, created via one-time secure setup (`/setup`). No public signup.
2. **Owner** — multiple, property owners.
3. **Tenant** — multiple, shop occupants.
4. **Staff** — multiple, employees.

There is **no Admin role**. The single-Manager constraint is enforced at the **database level** (generated column + unique index) and at the backend, not just in the UI.

## Prerequisites

- Python 3.10+
- MySQL 8+ server
- pip

## Installation

### 1. Clone / extract
```bash
cd commercial-complex-local
```

### 2. Configure environment
Copy `.env.example` to `.env` and adjust the `DATABASE_URL` if needed.

```bash
cp .env.example .env
```

The default `.env` already points to MySQL at `localhost:3306`:
```
DATABASE_URL="mysql://root:Abdul%40152004@localhost:3306/complexos"
```

### 3. Install Python dependencies
```bash
pip install -r requirements.txt
```

### 4. Initialize the database
Create the `complexos` database and load the schema:

```bash
# Option A: using the provided schema (drops/recreates the database)
python - <<'PY'
from database import get_cursor
with get_cursor(commit=True) as cur:
    cur.execute("DROP DATABASE IF EXISTS complexos")
    cur.execute("CREATE DATABASE complexos CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    cur.execute("USE complexos")
PY

# Then apply schema.sql (everything after the USE line)
# Or pipe the SQL directly into mysql:
mysql -u root -p complexos < schema.sql
```

### 5. Seed sample data
```bash
python seed.py
```

Sample credentials (password: `Complexos@2026`):
- `owner@complexos.com` (Owner)
- `tenant@complexos.com` (Tenant)
- `staff@complexos.com` (Staff)

The **Manager** account does not exist yet — create it via `/setup` (one-time).

### 6. Run the development server
```bash
python run.py
```
Open http://127.0.0.1:5000

First visit `/setup` to create the Manager account, then log in.

## Running with Docker

```bash
docker-compose up -d
```

The app will be available at http://localhost:5000. MySQL is exposed on port 3306.

## Running Tests

The integration script modifies user, expense, permission, and audit records. Give it a dedicated disposable MySQL database whose name ends in `_test`, initialize that database with `schema.sql`, and seed it with `seed.py` before running the script. Set `TEST_DATABASE_URL` to that database URL; the script refuses to run without it. `schema.sql` drops and recreates the hard-coded `complexos` database, so use a copy adjusted to the test database name and never run it against live application data.

PowerShell example:
```powershell
$env:DATABASE_URL = "mysql://root:password@localhost:3306/complexos_test"
python seed.py
$env:TEST_DATABASE_URL = $env:DATABASE_URL
python tests/test_app.py
```

Tests cover:
- Manager uniqueness (app + database level)
- Signup restrictions (Manager cannot be created publicly)
- Login / authentication / session
- Role-based permissions and configurable permissions
- Owner / Tenant / Staff record isolation
- Rent calculations and payment allocation
- Expense approval
- Audit log generation
- Access denial on restricted modules (e.g., Manager → Distributions = 403)

## Project Structure

```
complexos/
├── run.py                # Flask application factory + entrypoint
├── config.py             # Configuration (dev/production)
├── database.py           # MySQL connection helpers
├── auth_helpers.py       # Auth, bcrypt, JWT, RBAC, rate limiting, audit
├── schema.sql            # MySQL schema (34+ tables, FKs, indexes, unique manager)
├── seed.py               # Sample data seeder
├── requirements.txt      # Python dependencies
├── .env.example          # Environment template
├── Dockerfile            # Container image
├── docker-compose.yml    # Multi-container (app + MySQL 8)
├── .gitignore
├── tests/test_app.py     # Automated tests (Flask test client)
├── app/
│   ├── __init__.py
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── auth.py       # Login, signup, setup, logout, password reset
│   │   ├── manager.py    # Manager dashboard + all modules
│   │   ├── owner.py      # Owner dashboard + modules
│   │   ├── tenant.py     # Tenant dashboard + modules
│   │   └── staff.py      # Staff dashboard + modules
│   ├── static/
│   │   └── css/style.css # Professional theme (light/dark ready)
│   └── templates/
│       ├── base.html
│       ├── auth/         # login, signup, setup, forgot/reset password
│       ├── manager/      # 20+ templates
│       ├── owner/        # 17 templates
│       ├── tenant/       # 11 templates
│       └── staff/        # 8 templates
```

## Key Security Properties

- **Single Manager:** enforced by a virtual generated column `manager_flag` with a unique index — a second Manager row cannot be inserted even via raw SQL.
- **No public Manager signup:** the Manager role is excluded from the signup form and rejected server-side.
- **Server-side RBAC:** every protected action checks permissions on the backend; hiding a menu item is not relied upon.
- **Record-level authorization:** Tenants see only their own shop/bills; Owners see only their ownership records; Staff see only their own attendance/assigned tasks.
- **Audit logs:** login/logout, account creation, permission changes, shop/rent/expense/payroll/lease/maintenance/financial changes are recorded with user, action, module, before/after values, and IP.
- **Passwords:** bcrypt-hashed, with strength policy; rate-limited login; account lockout after repeated failures.
- **Money:** stored as `DECIMAL` (never floating-point); double-entry journal entries for accounting.
- **SQL injection:** avoided via parameterized queries (PyMySQL).

## Role-Based Dashboards

- **Manager:** shops, owners, tenants, staff, rent, leases, invoices, payments, expenses, payroll, attendance, maintenance, accounting, reports, users, permissions, audit logs, system settings. (No access to Owner Distributions per the permission matrix.)
- **Owner:** all shops, tenants, staff, rent, leases, invoices, payments, expenses, payroll, attendance, maintenance, accounting, reports, distributions, owner distributions.
- **Tenant:** my shop, my lease, my rent invoices, my bills, my payment info, maintenance requests, expenses, notifications, profile.
- **Staff:** my attendance, attendance records, maintenance (assigned), assigned invoices/payments, expenses, my accounting, profile.

## License

Internal / proprietary.
