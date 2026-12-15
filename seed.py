"""Load sample data so the system can be tested straight away.

    python seed.py            # only seeds an empty database
    python seed.py --reset    # wipes the database first

Sample logins (change these passwords before real use):
    admin     / Admin@12345     (Admin: sees everything)
    manager1  / Manager@12345   (Site Manager: Riverside Apartments only)
    manager2  / Manager@12345   (Site Manager: Kitengela Warehouse only)
"""
import random
import sys
from datetime import timedelta
from pathlib import Path

from app import db as dbmod
from app.security import hash_password
from app.utils import day_pay, iso_now, today

SITES = [
    ("Riverside Apartments", "Ngong Road, Nairobi", "active", -120),
    ("Kitengela Warehouse", "Kitengela, Kajiado", "active", -60),
]
DEPARTMENTS = {
    0: ["Masonry", "Electrical", "Plumbing"],
    1: ["Masonry", "Carpentry", "Steel Fixing"],
}
# name, national id, phone, role, site idx, dept name, daily wage, days since joined
EMPLOYEES = [
    ("John Kamau", "23456781", "0712345678", "Mason", 0, "Masonry", 1500, 110),
    ("Peter Otieno", "24567892", "0723456789", "Mason", 0, "Masonry", 1400, 100),
    ("Grace Wanjiku", "25678903", "0734567890", "Electrician", 0, "Electrical", 2000, 90),
    ("Samuel Mwangi", "26789014", "0745678901", "Plumber", 0, "Plumbing", 1800, 80),
    ("Hassan Abdi", "27890125", "0756789012", "Helper", 0, "Masonry", 800, 40),
    ("David Kiprop", "28901236", "0767890123", "Mason", 1, "Masonry", 1500, 55),
    ("Mary Achieng", "29012347", "0778901234", "Carpenter", 1, "Carpentry", 1700, 50),
    ("James Mutua", "30123458", "0789012345", "Carpenter", 1, "Carpentry", 1600, 45),
    ("Joseph Njoroge", "31234569", "0790123456", "Steel Fixer", 1, "Steel Fixing", 1900, 40),
    ("Esther Naliaka", "32345670", "0701234567", "Steel Fixer", 1, "Steel Fixing", 1850, 35),
]
# name, unit, site idx, reorder level, unit cost, [(type, qty, days ago, dept or None, person/note)]
MATERIALS = [
    ("Cement", "bags", 0, 50, 780, [("received", 400, 60, None, "Bamburi Cement"), ("issued", 120, 40, "Masonry", "Foundation"),
                                    ("issued", 150, 20, "Masonry", "Walls"), ("returned", 10, 18, "Masonry", "Unopened bags"),
                                    ("issued", 100, 5, "Masonry", "Slab")]),
    ("Steel bars Y12", "pieces", 0, 100, 1250, [("received", 500, 55, None, "Devki Steel"), ("issued", 380, 30, "Masonry", "Columns"),
                                              ("issued", 70, 4, "Masonry", "Beams")]),
    ("River sand", "tonnes", 0, 10, 2200, [("received", 60, 50, None, "Supplier"), ("issued", 35, 25, "Masonry", "Plaster"),
                                           ("issued", 12, 6, "Masonry", "Plaster")]),
    ("Cement", "bags", 1, 40, 780, [("received", 300, 30, None, "Bamburi Cement"), ("issued", 90, 15, "Masonry", "Floor slab")]),
    ("Timber 2x4", "pieces", 1, 80, 420, [("received", 250, 28, None, "Timber yard"), ("issued", 120, 14, "Carpentry", "Roof trusses")]),
    ("Paint", "litres", 1, 20, 650, [("received", 100, 10, None, "Crown Paints"), ("issued", 30, 3, "Carpentry", "Doors")]),
]


def seed(reset: bool = False):
    if dbmod.POSTGRES:
        raise RuntimeError("seed.py is for local sample data only; do not seed a hosted database.")
    if reset:
        Path(dbmod.DB_PATH).unlink(missing_ok=True)
        for ext in ("-wal", "-shm"):
            Path(dbmod.DB_PATH + ext).unlink(missing_ok=True)
    dbmod.init_db()
    db = dbmod.connect()
    if db.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]:
        print("Database already has data. Use --reset to start over.")
        return
    now, t = iso_now(), today()
    day = lambda n: (t + timedelta(days=n)).isoformat()

    site_ids, dept_ids = [], {}
    for name, loc, status, start in SITES:
        site_ids.append(db.execute("INSERT INTO sites (name, location, status, start_date, created_at) VALUES (?,?,?,?,?)",
                                   (name, loc, status, day(start), now)).lastrowid)
    for idx, names in DEPARTMENTS.items():
        for n in names:
            dept_ids[(idx, n)] = db.execute("INSERT INTO departments (site_id, name, created_at) VALUES (?,?,?)",
                                            (site_ids[idx], n, now)).lastrowid

    users = [("admin", "Admin User", "Admin@12345", "admin", []),
             ("manager1", "Site Manager (Riverside)", "Manager@12345", "site_manager", [0]),
             ("manager2", "Site Manager (Kitengela)", "Manager@12345", "site_manager", [1])]
    admin_id = None
    for username, full, pw, role, idxs in users:
        uid = db.execute("INSERT INTO users (username, full_name, password_hash, role, is_active, created_at) "
                         "VALUES (?,?,?,?,1,?)", (username, full, hash_password(pw), role, now)).lastrowid
        admin_id = admin_id or uid
        for i in idxs:
            db.execute("INSERT INTO user_sites (user_id, site_id) VALUES (?, ?)", (uid, site_ids[i]))

    emps = []
    for name, nid, phone, role, sidx, dept, wage, joined_ago in EMPLOYEES:
        phone = "+254" + phone[1:]
        joined = day(-joined_ago)
        eid = db.execute(
            "INSERT INTO employees (full_name, national_id, phone, job_role, department_id, site_id, daily_wage, "
            "date_joined, status, created_at) VALUES (?,?,?,?,?,?,?,?, 'active', ?)",
            (name, nid, phone, role, dept_ids[(sidx, dept)], site_ids[sidx], wage, joined, now)).lastrowid
        db.execute("INSERT INTO employee_wage_history (employee_id, daily_wage, effective_from, changed_by) VALUES (?,?,?,?)",
                   (eid, wage, joined, admin_id))
        emps.append((eid, sidx, dept_ids[(sidx, dept)], wage, joined))

    # Two weeks of attendance (Sundays off). Today is left blank so the sheet can be tried out.
    rnd = random.Random(42)
    for back in range(14, 0, -1):
        d = t - timedelta(days=back)
        if d.weekday() == 6:
            continue
        for eid, sidx, did, wage, joined in emps:
            if d.isoformat() < joined:
                continue
            status = rnd.choices(["present", "half_day", "absent"], [80, 10, 10])[0]
            ot = rnd.choice([0, 0, 0, 1, 2]) if status != "absent" else 0
            db.execute(
                "INSERT INTO attendance (employee_id, site_id, department_id, date, status, overtime_hours, "
                "overtime_multiplier, notes, marked_by, created_at, updated_at) VALUES (?,?,?,?,?,?,1.5,NULL,?,?,?)",
                (eid, site_ids[sidx], did, d.isoformat(), status, ot, admin_id, now, now))

    for name, unit, sidx, reorder, cost, txns in MATERIALS:
        mid = db.execute(
            "INSERT INTO materials (name, unit, site_id, quantity_in_stock, initial_quantity, reorder_level, unit_cost, "
            "created_at) VALUES (?,?,?,0,0,?,?,?)", (name, unit, site_ids[sidx], reorder, cost, now)).lastrowid
        stock = 0
        for typ, qty, ago, dept, note in txns:
            stock += qty if typ in ("received", "returned") else -qty
            db.execute(
                "INSERT INTO material_transactions (material_id, type, quantity, txn_date, department_id, person, notes, "
                "created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (mid, typ, qty, day(-ago), dept_ids.get((sidx, dept)) if dept else None,
                 None if dept else note, note if dept else None, admin_id, now))
        db.execute("UPDATE materials SET quantity_in_stock = ? WHERE id = ?", (stock, mid))

    db.commit()
    db.close()
    print("Sample data loaded: 2 sites, 6 departments, 10 employees, 6 materials, 2 weeks of attendance.")
    print("Logins: admin / Admin@12345    manager1 / Manager@12345    manager2 / Manager@12345")


if __name__ == "__main__":
    seed("--reset" in sys.argv)
