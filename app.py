import os
import sqlite3
from datetime import date, timedelta
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for, flash, session
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "event-management-demo-secret"

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "db.sqlite")

CURRENCY = "₹"  # change to "$", "€", ... if needed
PER_PAGE = 6
EVENT_TYPES = ["Wedding", "Corporate", "Birthday", "Conference", "Concert", "Other"]
COST_CATEGORIES = [
    "Venue", "Catering", "Decoration", "Entertainment",
    "Photography", "Transport", "Equipment", "Staff",
]
# Requested -> (manager adds costs) -> Cost Proposed -> (guest decides) -> Approved / Rejected
STATUSES = ["Requested", "Cost Proposed", "Approved", "Rejected"]


def money(value):
    if value is None:
        return "—"
    return f"{CURRENCY}{float(value):,.2f}"


app.jinja_env.filters["money"] = money
app.jinja_env.globals.update(
    EVENT_TYPES=EVENT_TYPES,
    COST_CATEGORIES=COST_CATEGORIES,
    STATUSES=STATUSES,
    CURRENCY=CURRENCY,
)


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
def init_db():
    """Create db.sqlite; if it already exists, delete it and regenerate."""
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = sqlite3.connect(DB_PATH)
    conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL CHECK (role IN ('manager', 'guest')),
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            phone TEXT NOT NULL,
            organization TEXT,
            password TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guest_id INTEGER NOT NULL REFERENCES users(id),
            title TEXT NOT NULL,
            event_type TEXT NOT NULL,
            event_date TEXT NOT NULL,
            venue TEXT NOT NULL,
            guest_count INTEGER NOT NULL,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'Requested',
            approved_cost REAL,
            approved_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE budgets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL REFERENCES events(id),
            guest_id INTEGER NOT NULL REFERENCES users(id),
            amount REAL NOT NULL,
            note TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE price_list (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item TEXT NOT NULL,
            category TEXT NOT NULL,
            unit_price REAL NOT NULL
        );

        CREATE TABLE costs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL REFERENCES events(id),
            item TEXT NOT NULL,
            category TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    seed_demo_data(conn)
    conn.commit()
    conn.close()


def seed_demo_data(conn):
    """Demo data so the dashboard has something to show (password: password123)."""
    pw = generate_password_hash("password123")

    def user(role, name, email, phone, org):
        return conn.execute(
            "INSERT INTO users (role, full_name, email, phone, organization, password) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (role, name, email, phone, org, pw),
        ).lastrowid

    user("manager", "Meera Kapoor", "manager@events.com", "9000000000", "EventPro Planners")
    g1 = user("guest", "Asha Rao", "guest1@events.com", "9111111111", "Rao Industries")
    g2 = user("guest", "Vivek Shah", "guest2@events.com", "9222222222", "Shah & Co")

    catalog = [
        ("Venue Rental - Hall", "Venue", 150000),
        ("Catering (per plate)", "Catering", 450),
        ("Stage & Decoration", "Decoration", 60000),
        ("Sound & Lighting", "Equipment", 35000),
        ("Photography Package", "Photography", 40000),
        ("Live Band", "Entertainment", 75000),
        ("Guest Transport (per vehicle)", "Transport", 5000),
        ("Event Staff (per person)", "Staff", 1500),
    ]
    conn.executemany(
        "INSERT INTO price_list (item, category, unit_price) VALUES (?, ?, ?)", catalog
    )
    prices = {item: (cat, price) for item, cat, price in catalog}
    today = date.today()

    def event(guest, title, etype, days, venue, count, desc, status, items, budgets):
        eid = conn.execute(
            "INSERT INTO events (guest_id, title, event_type, event_date, venue, "
            "guest_count, description, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (guest, title, etype, (today + timedelta(days=days)).isoformat(),
             venue, count, desc, status),
        ).lastrowid
        total = 0
        for name, qty in items:
            cat, price = prices[name]
            conn.execute(
                "INSERT INTO costs (event_id, item, category, quantity, unit_price) "
                "VALUES (?, ?, ?, ?, ?)",
                (eid, name, cat, qty, price),
            )
            total += qty * price
        for amount, note in budgets:
            conn.execute(
                "INSERT INTO budgets (event_id, guest_id, amount, note) VALUES (?, ?, ?, ?)",
                (eid, guest, amount, note),
            )
        if status == "Approved":
            conn.execute(
                "UPDATE events SET approved_cost = ?, approved_at = CURRENT_TIMESTAMP WHERE id = ?",
                (total, eid),
            )

    event(g1, "Annual Tech Conference", "Conference", 20, "Grand Convention Hall", 250,
          "Two-day conference with keynotes and workshops.", "Cost Proposed",
          [("Venue Rental - Hall", 1), ("Catering (per plate)", 250),
           ("Sound & Lighting", 1), ("Photography Package", 1)],
          [(300000, "Initial budget"), (350000, "Revised after management approval")])
    event(g1, "Wedding Reception", "Wedding", 45, "Lakeview Gardens", 400,
          "Evening reception with dinner and live music.", "Approved",
          [("Venue Rental - Hall", 1), ("Catering (per plate)", 400),
           ("Stage & Decoration", 1), ("Photography Package", 1), ("Live Band", 1)],
          [(520000, "Family budget")])
    event(g1, "Team Offsite", "Corporate", 10, "Hillside Resort", 40,
          "One-day offsite with team activities.", "Requested", [],
          [(80000, "Approved by finance")])
    event(g2, "Product Launch Party", "Corporate", -15, "City Convention Centre", 150,
          "Launch event for our new product line.", "Approved",
          [("Venue Rental - Hall", 1), ("Catering (per plate)", 150),
           ("Sound & Lighting", 1), ("Event Staff (per person)", 10)],
          [(280000, "Marketing budget")])
    event(g2, "Birthday Bash", "Birthday", 5, "Rooftop Lounge", 60,
          "50th birthday celebration.", "Rejected",
          [("Catering (per plate)", 60), ("Stage & Decoration", 1), ("Live Band", 1)],
          [(100000, "Personal budget")])
    event(g2, "Charity Concert", "Concert", 60, "Open Air Arena", 800,
          "Fundraiser concert for a local charity.", "Requested", [],
          [(250000, "Sponsor funds")])


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# --------------------------------------------------------------------------
# Shared SQL + helpers
# --------------------------------------------------------------------------
EVENT_SELECT = """
SELECT e.*, u.full_name AS guest_name,
       COALESCE((SELECT SUM(c.quantity * c.unit_price) FROM costs c
                 WHERE c.event_id = e.id), 0) AS total_cost,
       (SELECT b.amount FROM budgets b WHERE b.event_id = e.id
        ORDER BY b.id DESC LIMIT 1) AS current_budget
FROM events e JOIN users u ON u.id = e.guest_id
"""

BUDGET_SELECT = """
SELECT b.*, e.title AS event_title, e.status AS event_status, u.full_name AS guest_name,
       COALESCE((SELECT SUM(c.quantity * c.unit_price) FROM costs c
                 WHERE c.event_id = e.id), 0) AS total_cost,
       (b.id = (SELECT MAX(x.id) FROM budgets x WHERE x.event_id = b.event_id)) AS is_current
FROM budgets b
JOIN events e ON e.id = b.event_id
JOIN users u ON u.id = b.guest_id
"""


def login_required(role=None):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to continue.", "warning")
                return redirect(url_for("index"))
            if role and session.get("role") != role:
                flash("You are not authorised to open that page.", "danger")
                return redirect(url_for("dashboard"))
            return f(*args, **kwargs)
        return wrapper
    return decorator


def event_scope(alias="e"):
    """Guests only see their own events, managers see everything."""
    if session.get("role") == "guest":
        return f" WHERE 1=1 AND {alias}.guest_id = ?", [session["user_id"]]
    return " WHERE 1=1", []


def paginate(conn, base_sql, params, order, page, per_page=PER_PAGE):
    total = conn.execute(f"SELECT COUNT(*) FROM ({base_sql})", params).fetchone()[0]
    pages = max(1, -(-total // per_page))
    page = min(max(page, 1), pages)
    rows = conn.execute(
        f"{base_sql} {order} LIMIT ? OFFSET ?",
        params + [per_page, (page - 1) * per_page],
    ).fetchall()
    return rows, {"page": page, "pages": pages, "total": total, "per_page": per_page}


def current_filters():
    return {k: v for k, v in request.args.items() if k != "page" and v}


# --------------------------------------------------------------------------
# Public pages / authentication
# --------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/about")
def about():
    return render_template("about.html")


def handle_login(role, template):
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE email = ? AND role = ?", (email, role)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["full_name"] = user["full_name"]
            session["role"] = user["role"]
            flash(f"Welcome back, {user['full_name']}!", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template(template)


@app.route("/manager/login", methods=["GET", "POST"])
def manager_login():
    return handle_login("manager", "manager_login.html")


@app.route("/guest/login", methods=["GET", "POST"])
def guest_login():
    return handle_login("guest", "guest_login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        f = request.form
        role = f.get("role", "")
        full_name = f.get("full_name", "").strip()
        email = f.get("email", "").strip().lower()
        phone = f.get("phone", "").strip()
        organization = f.get("organization", "").strip()
        password = f.get("password", "")
        confirm = f.get("confirm_password", "")

        if role not in ("manager", "guest") or not all([full_name, email, phone, password, confirm]):
            flash("Please fill in all required fields.", "danger")
        elif password != confirm:
            flash("Passwords do not match.", "danger")
        elif len(password) < 6:
            flash("Password must be at least 6 characters.", "danger")
        else:
            conn = get_db()
            try:
                conn.execute(
                    "INSERT INTO users (role, full_name, email, phone, organization, password) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (role, full_name, email, phone, organization, generate_password_hash(password)),
                )
                conn.commit()
                flash("Registration successful! Please log in.", "success")
                return redirect(url_for(f"{role}_login"))
            except sqlite3.IntegrityError:
                flash("This email is already registered.", "warning")
            finally:
                conn.close()

    return render_template("manager_guest_registration.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# --------------------------------------------------------------------------
# Profile
# --------------------------------------------------------------------------
@app.route("/profile", methods=["GET", "POST"])
@login_required()
def profile():
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()

    if request.method == "POST":
        f = request.form
        full_name = f.get("full_name", "").strip()
        phone = f.get("phone", "").strip()
        organization = f.get("organization", "").strip()
        new_password = f.get("new_password", "")

        if not full_name or not phone:
            flash("Name and phone are required.", "danger")
        elif new_password and len(new_password) < 6:
            flash("New password must be at least 6 characters.", "danger")
        else:
            conn.execute(
                "UPDATE users SET full_name=?, phone=?, organization=? WHERE id=?",
                (full_name, phone, organization, user["id"]),
            )
            if new_password:
                conn.execute(
                    "UPDATE users SET password=? WHERE id=?",
                    (generate_password_hash(new_password), user["id"]),
                )
            conn.commit()
            conn.close()
            session["full_name"] = full_name
            flash("Profile updated successfully.", "success")
            return redirect(url_for("profile"))

    conn.close()
    return render_template("profile.html", user=user)


# --------------------------------------------------------------------------
# Events (guest creates / edits / deletes, then approves the manager's cost)
# --------------------------------------------------------------------------
@app.route("/events")
@login_required()
def view_events():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    event_type = request.args.get("event_type", "")
    page = request.args.get("page", 1, type=int)

    where, params = event_scope()
    if q:
        where += " AND (e.title LIKE ? OR e.venue LIKE ? OR u.full_name LIKE ?)"
        params += [f"%{q}%"] * 3
    if status in STATUSES:
        where += " AND e.status = ?"
        params.append(status)
    if event_type in EVENT_TYPES:
        where += " AND e.event_type = ?"
        params.append(event_type)

    conn = get_db()
    events, pg = paginate(
        conn, EVENT_SELECT + where, params, "ORDER BY e.event_date DESC, e.id DESC", page
    )
    costs_by_event = {}
    if events:
        ids = [e["id"] for e in events]
        rows = conn.execute(
            f"SELECT * FROM costs WHERE event_id IN ({','.join('?' * len(ids))}) ORDER BY id",
            ids,
        ).fetchall()
        for r in rows:
            costs_by_event.setdefault(r["event_id"], []).append(r)
    conn.close()

    return render_template(
        "view_event.html", events=events, pg=pg, costs_by_event=costs_by_event,
        filters=current_filters(), q=q, status=status, event_type=event_type,
    )


def validate_event(d):
    if not all([d["title"], d["event_type"], d["event_date"], d["venue"], d["guest_count"]]):
        return "Please fill in all required fields."
    if d["event_type"] not in EVENT_TYPES:
        return "Please choose a valid event type."
    try:
        when = date.fromisoformat(d["event_date"])
    except ValueError:
        return "Please enter a valid event date."
    if when < date.today():
        return "The event date cannot be in the past."
    try:
        count = int(d["guest_count"])
    except ValueError:
        count = 0
    if count < 1:
        return "Number of guests must be a positive whole number."
    return None


def save_event(event_id):
    conn = get_db()
    event = None
    if event_id:
        event = conn.execute(
            "SELECT * FROM events WHERE id = ? AND guest_id = ?",
            (event_id, session["user_id"]),
        ).fetchone()
        if not event:
            conn.close()
            flash("Event not found.", "danger")
            return redirect(url_for("view_events"))
        if event["status"] == "Approved":
            conn.close()
            flash("Approved events are locked and cannot be edited.", "warning")
            return redirect(url_for("view_events"))

    form = dict(event) if event else {}

    if request.method == "POST":
        f = request.form
        form = {
            "title": f.get("title", "").strip(),
            "event_type": f.get("event_type", ""),
            "event_date": f.get("event_date", "").strip(),
            "venue": f.get("venue", "").strip(),
            "guest_count": f.get("guest_count", "").strip(),
            "description": f.get("description", "").strip(),
        }
        error = validate_event(form)
        if error:
            flash(error, "danger")
        elif event:
            # Changing the event invalidates any cost already proposed or rejected
            conn.execute(
                "UPDATE events SET title=?, event_type=?, event_date=?, venue=?, "
                "guest_count=?, description=?, status='Requested', "
                "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (form["title"], form["event_type"], form["event_date"], form["venue"],
                 int(form["guest_count"]), form["description"], event_id),
            )
            conn.commit()
            conn.close()
            flash("Event updated. The manager will review the costs again.", "success")
            return redirect(url_for("view_events"))
        else:
            conn.execute(
                "INSERT INTO events (guest_id, title, event_type, event_date, venue, "
                "guest_count, description) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session["user_id"], form["title"], form["event_type"], form["event_date"],
                 form["venue"], int(form["guest_count"]), form["description"]),
            )
            conn.commit()
            conn.close()
            flash("Event created. Add your budget so the manager can prepare a cost.", "success")
            return redirect(url_for("view_events"))

    conn.close()
    return render_template("add_event.html", event=event, form=form)


@app.route("/events/add", methods=["GET", "POST"])
@login_required("guest")
def add_event():
    return save_event(None)


@app.route("/events/<int:event_id>/edit", methods=["GET", "POST"])
@login_required("guest")
def edit_event(event_id):
    return save_event(event_id)


@app.route("/events/<int:event_id>/delete", methods=["POST"])
@login_required("guest")
def delete_event(event_id):
    conn = get_db()
    event = conn.execute(
        "SELECT * FROM events WHERE id = ? AND guest_id = ?", (event_id, session["user_id"])
    ).fetchone()
    if not event:
        flash("Event not found.", "danger")
    elif event["status"] == "Approved":
        flash("Approved events cannot be deleted.", "warning")
    else:
        conn.execute("DELETE FROM costs WHERE event_id = ?", (event_id,))
        conn.execute("DELETE FROM budgets WHERE event_id = ?", (event_id,))
        conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
        conn.commit()
        flash("Event deleted.", "info")
    conn.close()
    return redirect(url_for("view_events"))


@app.route("/events/<int:event_id>/decision", methods=["POST"])
@login_required("guest")
def decide_event(event_id):
    decision = request.form.get("decision")
    conn = get_db()
    event = conn.execute(
        "SELECT * FROM events WHERE id = ? AND guest_id = ?", (event_id, session["user_id"])
    ).fetchone()

    if not event:
        flash("Event not found.", "danger")
    elif event["status"] != "Cost Proposed":
        flash("There is no cost waiting for your approval on this event.", "warning")
    elif decision == "approve":
        total = conn.execute(
            "SELECT COALESCE(SUM(quantity * unit_price), 0) FROM costs WHERE event_id = ?",
            (event_id,),
        ).fetchone()[0]
        conn.execute(
            "UPDATE events SET status='Approved', approved_cost=?, "
            "approved_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (total, event_id),
        )
        conn.commit()
        flash(f"Event approved with a final cost of {money(total)}.", "success")
    elif decision == "reject":
        conn.execute(
            "UPDATE events SET status='Rejected', updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (event_id,),
        )
        conn.commit()
        flash("Cost rejected. The manager can revise it.", "info")
    else:
        flash("Invalid decision.", "danger")
    conn.close()
    return redirect(url_for("view_events"))


# --------------------------------------------------------------------------
# Budgets (guest informs the current budget)
# --------------------------------------------------------------------------
@app.route("/budgets")
@login_required()
def view_budgets():
    q = request.args.get("q", "").strip()
    event_id = request.args.get("event_id", type=int)
    show = request.args.get("show", "")
    page = request.args.get("page", 1, type=int)

    where, params = " WHERE 1=1", []
    if session["role"] == "guest":
        where += " AND b.guest_id = ?"
        params.append(session["user_id"])
    if q:
        where += " AND (e.title LIKE ? OR b.note LIKE ? OR u.full_name LIKE ?)"
        params += [f"%{q}%"] * 3
    if event_id:
        where += " AND b.event_id = ?"
        params.append(event_id)
    if show == "current":
        where += " AND b.id = (SELECT MAX(x.id) FROM budgets x WHERE x.event_id = b.event_id)"

    conn = get_db()
    budgets, pg = paginate(conn, BUDGET_SELECT + where, params, "ORDER BY b.id DESC", page)
    scope, sp = event_scope()
    events = conn.execute(
        "SELECT e.id, e.title FROM events e" + scope + " ORDER BY e.title", sp
    ).fetchall()
    conn.close()

    return render_template(
        "view_budgets.html", budgets=budgets, pg=pg, events=events,
        filters=current_filters(), q=q, event_id=event_id, show=show,
    )


@app.route("/budgets/add", methods=["GET", "POST"])
@login_required("guest")
def add_budget():
    conn = get_db()
    events = conn.execute(
        EVENT_SELECT + " WHERE e.guest_id = ? ORDER BY e.event_date DESC", (session["user_id"],)
    ).fetchall()
    selected = request.args.get("event_id", type=int)

    if request.method == "POST":
        selected = request.form.get("event_id", type=int)
        note = request.form.get("note", "").strip()
        event = next((e for e in events if e["id"] == selected), None)
        try:
            amount = float(request.form.get("amount", ""))
        except ValueError:
            amount = None

        if not event:
            flash("Please select one of your events.", "danger")
        elif amount is None or amount <= 0:
            flash("Please enter a budget greater than zero.", "danger")
        else:
            conn.execute(
                "INSERT INTO budgets (event_id, guest_id, amount, note) VALUES (?, ?, ?, ?)",
                (event["id"], session["user_id"], amount, note),
            )
            conn.commit()
            if event["total_cost"] > 0 and amount < event["total_cost"]:
                flash(
                    f"Budget saved, but it is below the current cost estimate of "
                    f"{money(event['total_cost'])}.", "warning",
                )
            else:
                flash(f"Current budget for '{event['title']}' set to {money(amount)}.", "success")
            conn.close()
            return redirect(url_for("view_budgets"))

    conn.close()
    return render_template("add_budget.html", events=events, selected=selected)


@app.route("/budgets/<int:budget_id>/delete", methods=["POST"])
@login_required("guest")
def delete_budget(budget_id):
    conn = get_db()
    row = conn.execute(
        "SELECT id FROM budgets WHERE id = ? AND guest_id = ?", (budget_id, session["user_id"])
    ).fetchone()
    if row:
        conn.execute("DELETE FROM budgets WHERE id = ?", (budget_id,))
        conn.commit()
        flash("Budget entry deleted.", "info")
    else:
        flash("Budget entry not found.", "danger")
    conn.close()
    return redirect(url_for("view_budgets"))


# --------------------------------------------------------------------------
# Cost management (manager)
# --------------------------------------------------------------------------
def editable_event(conn, event_id):
    ev = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if not ev:
        flash("Event not found.", "danger")
        return None
    if ev["status"] == "Approved":
        flash("This event is approved by the guest, so its costs are locked.", "warning")
        return None
    return ev


def reopen_proposed(conn, event_id):
    """Costs changed after being proposed -> the manager must send them again."""
    conn.execute(
        "UPDATE events SET status='Requested', updated_at=CURRENT_TIMESTAMP "
        "WHERE id=? AND status='Cost Proposed'",
        (event_id,),
    )


def parse_cost_form():
    f = request.form
    item = f.get("item", "").strip()
    category = f.get("category", "")
    try:
        qty = int(f.get("quantity", ""))
        price = float(f.get("unit_price", ""))
    except ValueError:
        return None, "Quantity and unit price must be numbers."
    if not item or category not in COST_CATEGORIES:
        return None, "Item name and a valid category are required."
    if qty < 1 or price < 0:
        return None, "Quantity must be at least 1 and price cannot be negative."
    return (item, category, qty, price), None


@app.route("/costs")
@login_required("manager")
def cost_management():
    tab = request.args.get("tab", "costs")
    event_id = request.args.get("event_id", type=int)

    conn = get_db()
    events = conn.execute(EVENT_SELECT + " ORDER BY e.event_date DESC").fetchall()
    selected, costs = None, []
    if event_id:
        selected = conn.execute(EVENT_SELECT + " WHERE e.id = ?", (event_id,)).fetchone()
        if selected:
            costs = conn.execute(
                "SELECT * FROM costs WHERE event_id = ? ORDER BY id", (event_id,)
            ).fetchall()
    catalog = conn.execute("SELECT * FROM price_list ORDER BY category, item").fetchall()
    conn.close()

    return render_template(
        "cost_management.html", tab=tab, events=events, selected=selected,
        costs=costs, catalog=catalog,
    )


def cost_redirect(event_id):
    return redirect(url_for("cost_management", event_id=event_id))


@app.route("/costs/add", methods=["POST"])
@login_required("manager")
def add_cost():
    event_id = request.form.get("event_id", type=int)
    conn = get_db()
    ev = editable_event(conn, event_id)
    if not ev:
        conn.close()
        return redirect(url_for("cost_management"))
    data, error = parse_cost_form()
    if error:
        flash(error, "danger")
    else:
        conn.execute(
            "INSERT INTO costs (event_id, item, category, quantity, unit_price) "
            "VALUES (?, ?, ?, ?, ?)",
            (event_id, *data),
        )
        reopen_proposed(conn, event_id)
        conn.commit()
        flash("Cost item added.", "success")
    conn.close()
    return cost_redirect(event_id)


@app.route("/costs/<int:cost_id>/edit", methods=["POST"])
@login_required("manager")
def edit_cost(cost_id):
    conn = get_db()
    cost = conn.execute("SELECT * FROM costs WHERE id = ?", (cost_id,)).fetchone()
    if not cost:
        conn.close()
        flash("Cost item not found.", "danger")
        return redirect(url_for("cost_management"))
    event_id = cost["event_id"]
    if editable_event(conn, event_id):
        data, error = parse_cost_form()
        if error:
            flash(error, "danger")
        else:
            conn.execute(
                "UPDATE costs SET item=?, category=?, quantity=?, unit_price=? WHERE id=?",
                (*data, cost_id),
            )
            reopen_proposed(conn, event_id)
            conn.commit()
            flash("Cost item updated.", "success")
    conn.close()
    return cost_redirect(event_id)


@app.route("/costs/<int:cost_id>/delete", methods=["POST"])
@login_required("manager")
def delete_cost(cost_id):
    conn = get_db()
    cost = conn.execute("SELECT * FROM costs WHERE id = ?", (cost_id,)).fetchone()
    if not cost:
        conn.close()
        flash("Cost item not found.", "danger")
        return redirect(url_for("cost_management"))
    event_id = cost["event_id"]
    if editable_event(conn, event_id):
        conn.execute("DELETE FROM costs WHERE id = ?", (cost_id,))
        reopen_proposed(conn, event_id)
        conn.commit()
        flash("Cost item deleted.", "info")
    conn.close()
    return cost_redirect(event_id)


@app.route("/events/<int:event_id>/submit-cost", methods=["POST"])
@login_required("manager")
def submit_cost(event_id):
    conn = get_db()
    ev = editable_event(conn, event_id)
    if ev:
        total = conn.execute(
            "SELECT COALESCE(SUM(quantity * unit_price), 0) FROM costs WHERE event_id = ?",
            (event_id,),
        ).fetchone()[0]
        if total <= 0:
            flash("Add at least one cost item before sending for approval.", "warning")
        elif ev["status"] == "Cost Proposed":
            flash("This cost has already been sent to the guest.", "info")
        else:
            conn.execute(
                "UPDATE events SET status='Cost Proposed', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (event_id,),
            )
            conn.commit()
            flash(f"Final cost of {money(total)} sent to the guest for approval.", "success")
    conn.close()
    return cost_redirect(event_id)


# ---- Price catalog ----
def parse_price_form():
    f = request.form
    item = f.get("item", "").strip()
    category = f.get("category", "")
    try:
        price = float(f.get("unit_price", ""))
    except ValueError:
        return None, "Unit price must be a number."
    if not item or category not in COST_CATEGORIES:
        return None, "Item name and a valid category are required."
    if price < 0:
        return None, "Price cannot be negative."
    return (item, category, price), None


@app.route("/prices/add", methods=["POST"])
@login_required("manager")
def add_price():
    data, error = parse_price_form()
    if error:
        flash(error, "danger")
    else:
        conn = get_db()
        conn.execute("INSERT INTO price_list (item, category, unit_price) VALUES (?, ?, ?)", data)
        conn.commit()
        conn.close()
        flash("Price added to the catalog.", "success")
    return redirect(url_for("cost_management", tab="catalog"))


@app.route("/prices/<int:price_id>/edit", methods=["POST"])
@login_required("manager")
def edit_price(price_id):
    data, error = parse_price_form()
    if error:
        flash(error, "danger")
    else:
        conn = get_db()
        conn.execute(
            "UPDATE price_list SET item=?, category=?, unit_price=? WHERE id=?", (*data, price_id)
        )
        conn.commit()
        conn.close()
        flash("Price updated. Cost items already added to events keep their old price.", "success")
    return redirect(url_for("cost_management", tab="catalog"))


@app.route("/prices/<int:price_id>/delete", methods=["POST"])
@login_required("manager")
def delete_price(price_id):
    conn = get_db()
    conn.execute("DELETE FROM price_list WHERE id = ?", (price_id,))
    conn.commit()
    conn.close()
    flash("Price removed from the catalog.", "info")
    return redirect(url_for("cost_management", tab="catalog"))


# --------------------------------------------------------------------------
# Dashboard / analytics
# --------------------------------------------------------------------------
@app.route("/dashboard")
@login_required()
def dashboard():
    conn = get_db()
    where, params = event_scope()
    ev = conn.execute(EVENT_SELECT + where + " ORDER BY e.event_date", params).fetchall()
    cat_rows = conn.execute(
        "SELECT c.category, SUM(c.quantity * c.unit_price) AS total "
        "FROM costs c JOIN events e ON e.id = c.event_id" + where +
        " GROUP BY c.category ORDER BY total DESC",
        params,
    ).fetchall()
    conn.close()

    today = date.today().isoformat()
    status_counts = {s: 0 for s in STATUSES}
    type_counts, monthly = {}, {}
    approved_value = 0
    for e in ev:
        status_counts[e["status"]] += 1
        type_counts[e["event_type"]] = type_counts.get(e["event_type"], 0) + 1
        month = e["event_date"][:7]
        monthly[month] = monthly.get(month, 0) + 1
        if e["status"] == "Approved":
            approved_value += e["approved_cost"] or 0

    if session["role"] == "guest":
        attention = [e for e in ev if e["status"] == "Cost Proposed"]
    else:
        attention = [e for e in ev if e["status"] in ("Requested", "Rejected")]

    stats = {
        "total": len(ev),
        "upcoming": sum(1 for e in ev if e["event_date"] >= today),
        "approved_value": approved_value,
        "attention": len(attention),
    }

    recent = [e for e in ev if e["current_budget"] is not None or e["total_cost"]][-8:]
    months = sorted(monthly)
    chart = {
        "status_labels": STATUSES,
        "status_counts": [status_counts[s] for s in STATUSES],
        "type_labels": list(type_counts),
        "type_counts": list(type_counts.values()),
        "month_labels": months,
        "month_counts": [monthly[m] for m in months],
        "category_labels": [r["category"] for r in cat_rows],
        "category_totals": [round(r["total"], 2) for r in cat_rows],
        "bvc_labels": [e["title"] for e in recent],
        "bvc_budget": [e["current_budget"] or 0 for e in recent],
        "bvc_cost": [e["total_cost"] for e in recent],
    }
    return render_template("dashboard.html", stats=stats, chart=chart, attention=attention[:5])


# --------------------------------------------------------------------------
# Chatbot (select-a-question, answers come straight from the database)
# --------------------------------------------------------------------------
MONEY_COLS = {
    "Current Budget", "Total Cost", "Difference", "Approved Cost", "Unit Price",
    "Line Total", "Amount", "Approved Value", "Total Budget", "Estimated Cost",
}


def run_query(conn, sql, params=()):
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return cols, [list(r) for r in cur.fetchall()]


def cb_status_summary(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT e.status AS "Status", COUNT(*) AS "Events"
        FROM events e {where} GROUP BY e.status ORDER BY 2 DESC""", p)


def cb_upcoming(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT e.title AS "Event", e.event_date AS "Date", e.venue AS "Venue",
               u.full_name AS "Guest", e.status AS "Status"
        FROM events e JOIN users u ON u.id = e.guest_id
        {where} AND e.event_date >= date('now') ORDER BY e.event_date""", p)


def cb_approved(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT e.title AS "Event", e.event_date AS "Date", u.full_name AS "Guest",
               e.approved_cost AS "Approved Cost", substr(e.approved_at, 1, 10) AS "Approved On"
        FROM events e JOIN users u ON u.id = e.guest_id
        {where} AND e.status = 'Approved' ORDER BY e.event_date""", p)


def cb_awaiting(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT e.title AS "Event", e.event_date AS "Date", u.full_name AS "Guest",
               (SELECT COALESCE(SUM(c.quantity * c.unit_price), 0) FROM costs c
                WHERE c.event_id = e.id) AS "Estimated Cost"
        FROM events e JOIN users u ON u.id = e.guest_id
        {where} AND e.status = 'Cost Proposed' ORDER BY e.event_date""", p)


def cb_needs_costing(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT e.title AS "Event", e.event_date AS "Date", u.full_name AS "Guest",
               e.status AS "Status"
        FROM events e JOIN users u ON u.id = e.guest_id
        {where} AND e.status IN ('Requested', 'Rejected') ORDER BY e.event_date""", p)


BUDGET_COST_SUB = """
    (SELECT e.id, e.title,
            (SELECT b.amount FROM budgets b WHERE b.event_id = e.id
             ORDER BY b.id DESC LIMIT 1) AS budget,
            COALESCE((SELECT SUM(c.quantity * c.unit_price) FROM costs c
                      WHERE c.event_id = e.id), 0) AS cost
     FROM events e {where})"""


def cb_budget_vs_cost(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT t.title AS "Event", t.budget AS "Current Budget", t.cost AS "Total Cost",
               t.budget - t.cost AS "Difference",
               CASE WHEN t.cost = 0 THEN 'No estimate yet'
                    WHEN t.budget IS NULL THEN 'No budget informed'
                    WHEN t.cost <= t.budget THEN 'Within budget'
                    ELSE 'Over budget' END AS "Verdict"
        FROM {BUDGET_COST_SUB.format(where=where)} t ORDER BY t.title""", p)


def cb_total_budget(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT COALESCE(SUM(t.budget), 0) AS "Total Budget",
               COALESCE(SUM(t.cost), 0) AS "Estimated Cost"
        FROM {BUDGET_COST_SUB.format(where=where)} t""", p)


def cb_highest_cost(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT e.title AS "Event", u.full_name AS "Guest",
               (SELECT SUM(c.quantity * c.unit_price) FROM costs c
                WHERE c.event_id = e.id) AS "Total Cost"
        FROM events e JOIN users u ON u.id = e.guest_id
        {where} AND EXISTS (SELECT 1 FROM costs c WHERE c.event_id = e.id)
        ORDER BY 3 DESC LIMIT 5""", p)


def cb_cost_by_category(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT c.category AS "Category", SUM(c.quantity * c.unit_price) AS "Total Cost"
        FROM costs c JOIN events e ON e.id = c.event_id
        {where} GROUP BY c.category ORDER BY 2 DESC""", p)


def cb_cost_breakdown(conn, event_id):
    where, p = event_scope()
    cols, rows = run_query(conn, f"""
        SELECT c.item AS "Item", c.category AS "Category", c.quantity AS "Qty",
               c.unit_price AS "Unit Price", c.quantity * c.unit_price AS "Line Total"
        FROM costs c JOIN events e ON e.id = c.event_id
        {where} AND c.event_id = ? ORDER BY c.id""", p + [event_id])
    if rows:
        rows.append(["Total", "", "", "", sum(r[4] for r in rows)])
    return cols, rows


def cb_budget_history(conn, arg):
    where, p = event_scope()
    return run_query(conn, f"""
        SELECT e.title AS "Event", u.full_name AS "Guest", b.amount AS "Amount",
               b.note AS "Note", substr(b.created_at, 1, 10) AS "Date"
        FROM budgets b JOIN events e ON e.id = b.event_id JOIN users u ON u.id = b.guest_id
        {where} ORDER BY b.id DESC""", p)


def cb_price_catalog(conn, arg):
    return run_query(conn, """
        SELECT item AS "Item", category AS "Category", unit_price AS "Unit Price"
        FROM price_list ORDER BY category, item""")


def cb_revenue(conn, arg):
    return run_query(conn, """
        SELECT COUNT(*) AS "Approved Events",
               COALESCE(SUM(approved_cost), 0) AS "Approved Value"
        FROM events WHERE status = 'Approved'""")


def cb_guest_summary(conn, arg):
    return run_query(conn, """
        SELECT u.full_name AS "Guest", COUNT(e.id) AS "Events",
               SUM(CASE WHEN e.status = 'Approved' THEN 1 ELSE 0 END) AS "Approved",
               COALESCE(SUM(CASE WHEN e.status = 'Approved' THEN e.approved_cost END), 0)
                   AS "Approved Value"
        FROM users u LEFT JOIN events e ON e.guest_id = u.id
        WHERE u.role = 'guest' GROUP BY u.id ORDER BY 4 DESC""")


BOTH = ("manager", "guest")
CHAT_QUERIES = [
    {"id": "status_summary", "label": "How many events are in each status?", "roles": BOTH, "fn": cb_status_summary},
    {"id": "upcoming", "label": "Which events are upcoming?", "roles": BOTH, "fn": cb_upcoming},
    {"id": "approved", "label": "Which events are approved, and at what final cost?", "roles": BOTH, "fn": cb_approved},
    {"id": "awaiting", "label": "Which events are awaiting guest approval?", "roles": BOTH, "fn": cb_awaiting},
    {"id": "needs_costing", "label": "Which events still need a cost from the manager?", "roles": BOTH, "fn": cb_needs_costing},
    {"id": "budget_vs_cost", "label": "How does each event's budget compare with its cost?", "roles": BOTH, "fn": cb_budget_vs_cost},
    {"id": "total_budget", "label": "What is the total budget informed vs the estimated cost?", "roles": BOTH, "fn": cb_total_budget},
    {"id": "highest_cost", "label": "Which are the five most expensive events?", "roles": BOTH, "fn": cb_highest_cost},
    {"id": "cost_by_category", "label": "How much is spent in each cost category?", "roles": BOTH, "fn": cb_cost_by_category},
    {"id": "cost_breakdown", "label": "Show the cost breakdown of a selected event", "roles": BOTH, "fn": cb_cost_breakdown, "needs_event": True},
    {"id": "budget_history", "label": "Show the budget history", "roles": BOTH, "fn": cb_budget_history},
    {"id": "price_catalog", "label": "Show the price catalog", "roles": ("manager",), "fn": cb_price_catalog},
    {"id": "revenue", "label": "What is the total value of approved events?", "roles": ("manager",), "fn": cb_revenue},
    {"id": "guest_summary", "label": "Show a summary of events per guest", "roles": ("manager",), "fn": cb_guest_summary},
]


def format_cell(col, value):
    if value is None:
        return "—"
    if col in MONEY_COLS and isinstance(value, (int, float)):
        return money(value)
    return value


@app.route("/chatbot", methods=["GET", "POST"])
@login_required()
def chatbot():
    available = [q for q in CHAT_QUERIES if session["role"] in q["roles"]]
    conn = get_db()
    where, params = event_scope()
    events = conn.execute(
        "SELECT e.id, e.title FROM events e" + where + " ORDER BY e.title", params
    ).fetchall()

    result, selected_q, selected_e = None, "", ""
    if request.method == "POST":
        selected_q = request.form.get("query_id", "")
        selected_e = request.form.get("event_id", "")
        q = next((x for x in available if x["id"] == selected_q), None)
        if not q:
            flash("Please choose one of the listed questions.", "danger")
        elif q.get("needs_event") and not selected_e.isdigit():
            flash("Please choose an event for this question.", "danger")
        else:
            cols, rows = q["fn"](conn, int(selected_e) if selected_e.isdigit() else None)
            result = {
                "title": q["label"],
                "columns": cols,
                "rows": [[format_cell(c, v) for c, v in zip(cols, r)] for r in rows],
            }
    conn.close()
    return render_template(
        "chatbot.html", queries=available, events=events, result=result,
        selected_q=selected_q, selected_e=selected_e,
    )


if __name__ == "__main__":
    init_db()
    # use_reloader=False prevents the DB from being deleted again on auto-reload
    app.run(debug=True, use_reloader=False)