# Construction Site Management System

Daily attendance, wages, payroll reports and materials inventory for one or many construction sites.
Mobile-first web app: **FastAPI + SQLite locally, PostgreSQL for hosted deployments**, plain HTML/CSS/JS frontend (no build step, no external
requests, so it stays fast on slow connections).

## Quick start

```bash
cd site_manager
python3 -m venv .venv && source .venv/bin/activate      # optional but recommended
pip install -r requirements.txt
python seed.py                                          # sample data (use --reset to start over)
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open <http://localhost:8000>. From a phone on the same Wi-Fi, use `http://<your-computer-ip>:8000`.
To install it on Android, open the deployed HTTPS address in Chrome and choose **Install app** from the menu.
The installed app uses the same server and login as the website; internet access is required for live data.

| Login      | Password       | Role                                    |
|------------|----------------|-----------------------------------------|
| `admin`    | `Admin@12345`  | Admin: sees everything                  |
| `manager1` | `Manager@12345`| Site Manager: Riverside Apartments only |
| `manager2` | `Manager@12345`| Site Manager: Kitengela Warehouse only  |

**Change these passwords before real use** (tap your name at the top right, or Admin > Users).
To start with an empty system instead of sample data, skip `seed.py` and create the first Admin:

```bash
python -m app.bootstrap_admin
```

The command prompts for a password without echoing it and requires at least 12 characters.
If you forget an admin password, select **Forgot password?** on the sign-in screen to receive a single-use,
30-minute reset link by email. This requires the email and SMTP environment variables described below. For local
development or recovery without email, run `python -m app.reset_admin_password`; it shows which database it will
target, asks for confirmation, prompts securely for a replacement, and signs out existing sessions.

Sample data: 2 sites, 6 departments (Masonry, Electrical, Plumbing at Riverside; Masonry, Carpentry, Steel Fixing
at Kitengela), 10 workers, 6 materials and two weeks of attendance. Today is left unmarked so you can try the sheet.

### Configuration (environment variables)
| Variable | Default | Meaning |
|---|---|---|
| `SITE_DB` | `data/site.db` | SQLite file path |
| `DATABASE_URL` | unset | PostgreSQL connection string; set it to use PostgreSQL instead of SQLite |
| `APP_TZ` | `Africa/Nairobi` | Time zone used for "today" and the no-future-dates rule |
| `SESSION_DAYS` | `7` | How long a login lasts |
| `ADMIN_RESET_EMAIL` | unset | Email address authorized to receive administrator reset links |
| `ADMIN_RESET_USERNAME` | `admin` | Username of the administrator account to reset |
| `APP_BASE_URL` | unset | Public HTTPS app origin used to build reset links (for example `https://your-app.onrender.com`) |
| `SMTP_HOST` | unset | Outgoing mail server host |
| `SMTP_PORT` | `587` | Outgoing mail server port; STARTTLS is required |
| `SMTP_USERNAME` | unset | SMTP login username |
| `SMTP_PASSWORD` | unset | SMTP password or provider app password |
| `SMTP_FROM` | `SMTP_USERNAME` | Optional sender address accepted by the SMTP provider |

Put the app behind HTTPS (for example Caddy or nginx) when it is reachable over the internet.
Password-reset requests are rate-limited per client IP in memory. Configure a trusted SMTP provider and never
commit its password or app password to the repository.

## Deploy with Render and Neon

The repository includes a Render Blueprint in `render.yaml`. The app runs on a paid Render web service, while
Neon stores PostgreSQL data separately.

1. For live operational data, create a paid Neon Launch project, enable scheduled snapshots, and copy its
   **pooled** connection string from the Connect dialog.
2. In Render, create a Blueprint from this GitHub repository. Set `DATABASE_URL` in the Render service's
   environment settings to the Neon connection string; never commit it to Git.
3. In the Render service environment settings, configure `ADMIN_RESET_EMAIL` to the administrator's email,
   `APP_BASE_URL` to the deployed HTTPS origin, and the SMTP settings above. With Gmail, enable 2-Step
   Verification and create an App Password; use `smtp.gmail.com`, port `587`, and your Gmail address as
   `SMTP_USERNAME` and `SMTP_FROM`. Add the App Password as `SMTP_PASSWORD`, not to source control.
4. Deploy. The app creates or updates its PostgreSQL schema on startup.
5. In the Render service Shell, run `python -m app.bootstrap_admin` once to create the first administrator.
   Choose a unique password; do not use the sample credentials above.
6. Verify that a snapshot restore works before entering operational data.

`seed.py` is for local sample data and refuses to run against PostgreSQL. The existing SQLite database is not
copied to Neon automatically; arrange a separate, verified data migration if it contains records to keep.

## What it does

* **Workers**: add, edit, transfer between sites/departments, soft-delete (history kept, hidden from future
  sheets, can be restored), search by name/ID/phone/role, filter by site and department.
* **Attendance**: pick site and date, tap Present / Half-day / Absent, optional overtime hours and note,
  "Mark all present" (fills only unmarked workers), live pay preview. One record per worker per day;
  saving again edits rather than duplicates, and past days can be corrected. Future dates are refused.
* **Pay rules**: Present = full day wage, Half-day = 50%, Absent = 0. Overtime = hours x (daily wage / 8) x
  multiplier (default 1.5, change under Admin > Settings). Overtime is only paid on days worked.
* **Wage changes** apply from the day of change. Every wage is kept with its start date and each past day is
  priced at the wage in force on that day, so old payroll never changes. The overtime multiplier is likewise
  stored with each attendance record.
* **Payroll & reports** (daily / weekly Mon-Sun / monthly / custom): per worker, per department, per site, grand
  total, attendance rate (days worked / days recorded; half-day = 0.5). Export PDF, Excel, CSV; printable
  **pay sheet** (wages and unpaid site expenses, with a combined grand total and signature columns) and
  **payslips** (one worker or all, with a cash signature line). Admins can set the company name and upload or
  replace a PNG/JPEG logo under Admin > Settings; both appear on the pay sheet.
* **Paying wages**: on the Payroll page, **Pay** (one worker) or **Mark all as paid** (everyone in the current
  period, site and department filter). Choose the date, how it was paid (cash / M-Pesa / bank / other) and an
  optional reference such as the M-Pesa code. Paid days drop out of "Balance due", show a **Paid** badge and
  are locked on the attendance sheet. The Payments tab lists every payment; an Admin can **Cancel** one entered
  by mistake, which re-opens those days. Days marked Absent carry no pay and stay editable. Recording a payment
  does not move money; it records that you paid. Reports, pay sheets and payslips show earned, paid and balance due.
* **Materials**: register per site with unit, reorder level, opening stock and optional unit cost; record
  received / issued / returned with a running balance (history screen); stock can never go negative, even for
  back-dated entries; low-stock alerts (stock below reorder level) on the Materials page and Dashboard;
  inventory report (opening, received, issued, returned, closing, value used) with PDF/Excel/CSV.
* **Dashboard**: per site: workers, today's attendance, wages payable this month to date, low-stock items.
* **Roles**: Site Managers only ever see and change their own site(s) (enforced on the server, not just
  hidden), and can add departments at those sites. Admins manage sites, rename or delete departments, users,
  settings and read the audit log.
* **Audit log** (Admin > Audit log): who changed attendance, wages, transfers, stock, sites and users, and when.
* **Adding a site** is a form in Admin; Site Managers can add a department from Workers. Admins can also add,
  rename and delete departments. **Deleting** a site or department (Admin > Edit) works only if nothing has ever
  used it; otherwise the system says why. Mark a finished site
  **Completed** to keep its history. Workers are removed (not erased) from the Workers page so their pay
  history stays intact; **Restore** brings them back.

## Project layout

```
app/
  main.py            app setup; one include_router line per module
  db.py              SQLite/PostgreSQL connection and database initialization
  schema.sql         SQLite schema
  schema_postgres.sql PostgreSQL schema
  bootstrap_admin.py securely create the first administrator
  reset_admin_password.py securely reset a local administrator password
  security.py        passwords, sessions, role and site checks
  utils.py           dates, money and the pay rules (single source of truth)
  audit.py           audit-log helper
  exports.py         CSV / Excel / PDF builders
  modules/
    auth.py          login, email password reset, users, settings, audit log API
    sites.py         sites and departments
    employees.py     worker management
    attendance.py    daily sheet
    payroll.py       payroll engine (attendance -> pay, paid vs unpaid)
    payments.py      mark wages as paid, list payments, cancel a payment
    reports.py       reports, exports, pay sheets, payslips
    inventory.py     materials, stock movements, inventory report
    dashboard.py     per-site overview
static/              index.html, style.css, core.js (shell), people.js, ops.js (pages), boot.js
seed.py              sample data
render.yaml          Render web-service configuration
tests/               pytest suite
```

Adding a feature such as **advances/deductions, NSSF/SHA or equipment**: add `app/modules/<name>.py` with an
`APIRouter`, add its tables to `schema.sql`, register it in `main.py`, and (for deductions) subtract from the
totals in `payroll.summarize`, which every report, export and payslip already uses.

## API

Interactive docs with every endpoint: <http://localhost:8000/docs>. All `/api` calls except login need
`Authorization: Bearer <token>` (from `POST /api/auth/login`).

| Area | Endpoints |
|---|---|
| Auth | `POST /api/auth/login`, `/logout`, `/change-password`, `/forgot-password`, `/reset-password`; `GET /api/auth/me` |
| Users, settings, audit (Admin) | `GET/POST /api/users`, `PATCH /api/users/{id}`, `GET/PUT /api/settings`, `GET/PUT /api/settings/company`, `GET /api/audit` |
| Sites, departments | `GET/POST /api/sites`, `PATCH/DELETE /api/sites/{id}`, `GET/POST /api/departments`, `PATCH/DELETE /api/departments/{id}` |
| Workers | `GET/POST /api/employees`, `GET/PATCH/DELETE /api/employees/{id}`, `POST .../transfer`, `POST .../restore` |
| Attendance | `GET/PUT /api/attendance/sheet` |
| Payroll | `GET /api/payroll/summary` |
| Wage payments | `POST /api/payments`, `GET /api/payments`, `POST /api/payments/{id}/void` (Admin) |
| Reports | `GET /api/reports/payroll`, `/attendance` (`format=json\|csv\|xlsx\|pdf`), `/paysheet`, `/payslip` |
| Materials | `GET/POST /api/materials`, `PATCH /api/materials/{id}`, `POST .../transactions`, `GET .../ledger`, `GET /api/materials/alerts`, `GET /api/materials/report/summary` |
| Dashboard | `GET /api/dashboard` |

## Tests

```bash
python -m pytest tests -q
```

## Upgrading an existing database

For an existing local SQLite database, replace the code and start the app. On start it adds anything new (for
example the payments table) without touching existing records. Back up `data/site.db` first if it holds real
records. A Neon PostgreSQL database is separate and is not populated from the SQLite file automatically.

## Notes and limits
* Money is calculated with exact decimals and rounded to cents per attendance record.
* PDFs use a standard Latin font; names with non-Latin characters may not print correctly in PDFs (CSV/Excel are fine).
* Login attempts are throttled per username (5 failures, 5 minutes) in memory; with several server processes
  put a proxy-level rate limit in front.
* Not included yet: deductions/advances, NSSF/SHA, equipment, offline mode. Wage payments are per worker and
  period; part-payments and advances are not tracked yet.
