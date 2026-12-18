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

## CCTV inventory (pre-installation)

The CCTV section is an inventory and planning module for Managers and Owners. It does not connect to cameras, generate camera health, or display video. Until a real camera integration is configured, every camera and recorder is shown as `NOT CONFIGURED`.

For a new database, the CCTV tables are included in `schema.sql`. For an existing database, apply `migrations/20261217_cctv_management.sql` once before opening `/cctv`. Flask does not run migrations automatically. For example, from a shell with the MySQL client installed:

```bash
mysql --user=root --password complexos < migrations/20261217_cctv_management.sql
```

In MySQL Workbench, connect to the existing `complexos` database, open and run that migration file. The migration only adds the three CCTV tables. Do not run the base `schema.sql` against an existing database: it drops and recreates the database. Updating `schema.sql` also does not update a database already stored in a Docker volume; apply the migration to that database.

Install the Python requirements, generate an encryption key, and provide it through the private deployment environment (or local `.env`):

```bash
pip install -r requirements.txt
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set the generated value as `CCTV_ENCRYPTION_KEY` in your private `.env` or deployment secrets. Keep it backed up securely and outside source control; losing it makes saved camera connection data unreadable. Secret values are encrypted before database storage and are never selected into CCTV pages or audit messages. Camera and recorder inventory can be saved without a key, but connection secrets cannot. MediaMTX settings remain disabled by default; enabling them alone does not connect cameras or publish feeds.

The module contains an application-side provider boundary for a future server-to-server MediaMTX adapter. A later integration should authenticate from the backend, keep MediaMTX private, and authorize each viewer before issuing any short-lived stream access.

### Hardware needed to activate live video later

- IP cameras that support RTSP or ONVIF, matched to the intended indoor/outdoor locations and lighting.
- A PoE switch or PoE-capable NVR, plus Cat6 Ethernet runs to each camera. Analog cameras instead require a compatible DVR and coaxial cabling.
- An NVR with surveillance-rated storage if you want local recording, sized for camera count, resolution, retention period, and continuous versus motion recording.
- A secured local network and a server to run MediaMTX. Keep camera and MediaMTX management interfaces off the public internet; use a VPN or another controlled private access path for remote viewing.
- A UPS for the NVR, PoE switch, router, and server if recordings must continue during short power interruptions.

Confirm codec, resolution, frame-rate, network, storage, and ONVIF/RTSP compatibility across the selected cameras, recorder, and MediaMTX before purchasing.

## Local development note

The local entry point runs Flask in debug mode with automatic file watching disabled. This avoids the development reloader restarting the server when it detects changes in installed Python packages. After changing code or installing dependencies, stop the running server with `Ctrl+C` and start it again with `python run.py`.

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

The CCTV unit tests do not require MySQL and can be run separately:
```bash
python -m unittest discover -s tests -p test_cctv.py
```
They cover owner/manager-only access, the NOT CONFIGURED state, the absence of a stream endpoint, secret encryption, and secret-free edit pages and audit summaries.

## Project Structure

```
complexos/
├── run.py                # Flask application factory + local entrypoint
├── config.py             # Configuration (dev/production)
├── database.py           # MySQL connection helpers
├── auth_helpers.py       # Auth, bcrypt, JWT, RBAC, rate limiting, audit
├── schema.sql            # MySQL schema, including CCTV inventory tables
├── migrations/           # Additive migrations for existing databases
├── seed.py               # Sample data seeder
├── requirements.txt      # Python dependencies
├── .env.example          # Environment template
├── Dockerfile            # Container image
├── docker-compose.yml    # Multi-container (app + MySQL 8)
├── .gitignore
├── tests/test_app.py     # MySQL integration tests (Flask test client)
├── tests/test_cctv.py    # CCTV unit tests (no MySQL required)
├── app/
│   ├── __init__.py
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── auth.py       # Login, signup, setup, logout, password reset
│   │   ├── manager.py    # Manager dashboard + all modules
│   │   ├── owner.py      # Owner dashboard + modules
│   │   ├── tenant.py     # Tenant dashboard + modules
│   │   ├── staff.py      # Staff dashboard + modules
│   │   └── cctv.py       # CCTV inventory, configuration, and audit routes
│   ├── static/
│   │   └── css/style.css # Professional theme (light/dark ready)
│   └── templates/
│       ├── base.html
│       ├── cctv/         # CCTV dashboard, cameras, groups, devices, audit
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
- **CCTV access:** restricted server-side to Owners and Managers.
- **CCTV secrets:** RTSP addresses and device credentials are encrypted before storage; the encryption key stays outside the database and source control.

## Role-Based Dashboards

- **Manager:** shops, owners, tenants, staff, rent, leases, invoices, payments, expenses, payroll, attendance, maintenance, accounting, reports, users, permissions, audit logs, system settings. (No access to Owner Distributions per the permission matrix.)
- **Owner:** all shops, tenants, staff, rent, leases, invoices, payments, expenses, payroll, attendance, maintenance, accounting, reports, distributions, owner distributions.
- **Tenant:** my shop, my lease, my rent invoices, my bills, my payment info, maintenance requests, expenses, notifications, profile.
- **Staff:** my attendance, attendance records, maintenance (assigned), assigned invoices/payments, expenses, my accounting, profile.

## License

Internal / proprietary.
