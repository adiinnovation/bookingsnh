import json
import os
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

from flask import Flask, jsonify, request, session, send_from_directory, render_template
from dotenv import load_dotenv

load_dotenv()
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("DATABASE_PATH", str(BASE_DIR / "santhi_booking.db")))
app = Flask(__name__, template_folder="templates")
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-this-secret-before-deployment")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "false").lower() == "true",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
)
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "ChangeMe-2026!")
ADMIN_PASSWORD_HASH = generate_password_hash(ADMIN_PASSWORD)

VALID_DAYS = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS doctors (id INTEGER PRIMARY KEY, data_json TEXT NOT NULL)")
        conn.execute("""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','doctor')),
            doctor_id INTEGER, active INTEGER NOT NULL DEFAULT 1, created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_no TEXT UNIQUE,
            patient_name TEXT NOT NULL,
            house_name TEXT DEFAULT '', place TEXT DEFAULT '', district TEXT DEFAULT '',
            phone TEXT NOT NULL, op_number TEXT DEFAULT '',
            doctor_id INTEGER, doctor_name TEXT NOT NULL,
            visit_date TEXT NOT NULL, visit_time TEXT NOT NULL, reason TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Pending', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        # Create the first administrator from environment variables on first startup.
        if not conn.execute("SELECT 1 FROM users WHERE username=?", (ADMIN_USERNAME,)).fetchone():
            conn.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?, 'admin')",
                         (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD)))
        cols = {r[1] for r in conn.execute("PRAGMA table_info(bookings)").fetchall()}
        if "token_number" not in cols:
            conn.execute("ALTER TABLE bookings ADD COLUMN token_number INTEGER")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_doctor_token_per_session ON bookings(doctor_id,visit_date,visit_time,token_number) WHERE token_number IS NOT NULL AND status != 'Cancelled'")
        count = conn.execute("SELECT COUNT(*) FROM doctors").fetchone()[0]
        if count == 0:
            seed_path = BASE_DIR / "initial_doctors.json"
            if seed_path.exists():
                records = json.loads(seed_path.read_text(encoding="utf-8"))
                for doctor in records:
                    conn.execute("INSERT INTO doctors(id, data_json) VALUES (?, ?)",
                                 (int(doctor["id"]), json.dumps(doctor, ensure_ascii=False)))


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Please log in."}), 401
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("role") != "admin":
            return jsonify({"error": "Administrator access required."}), 403
        return fn(*args, **kwargs)
    return wrapper


def doctor_scope(rows):
    if session.get("role") == "doctor":
        return [r for r in rows if r.get("doctor_id") == session.get("doctor_id")]
    return rows


def csrf_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            return jsonify({"error": "Security token expired. Please refresh and log in again."}), 403
        return fn(*args, **kwargs)
    return wrapper


def clean_doctor(payload, doctor_id=None):
    if not isinstance(payload, dict):
        raise ValueError("Doctor details must be an object.")
    name = str(payload.get("name", "")).strip()
    if not name:
        raise ValueError("Doctor name is required.")
    days = payload.get("days", [])
    if not isinstance(days, list) or any(day not in VALID_DAYS for day in days):
        raise ValueError("Select valid consulting weekdays.")
    preferred = payload.get("preferredTimes", [])
    if not isinstance(preferred, list) or any(not isinstance(x, str) for x in preferred):
        raise ValueError("Preferred times must be a list of text values.")
    special = payload.get("specialSessions", {})
    if not isinstance(special, dict) or any(not isinstance(v, list) for v in special.values()):
        raise ValueError("Special sessions must be a JSON object with date keys and session arrays.")
    return {
        "id": doctor_id,
        "name": name,
        "degree": str(payload.get("degree", "")).strip(),
        "specialty": str(payload.get("specialty", "")).strip(),
        "experience": str(payload.get("experience", "")).strip(),
        "fee": str(payload.get("fee", "Hospital to confirm")).strip(),
        "days": days,
        "leaveDates": payload.get("leaveDates", []) if isinstance(payload.get("leaveDates", []), list) else [],
        "bookingCompleteDates": payload.get("bookingCompleteDates", []) if isinstance(payload.get("bookingCompleteDates", []), list) else [],
        "preferredTimes": preferred,
        "specialSessions": special,
        "photo": str(payload.get("photo", "")).strip(),
        "tokenStart": max(1, int(payload.get("tokenStart", 1))),
        "tokenEnd": max(1, int(payload.get("tokenEnd", 50))),
        "dateTokenRanges": payload.get("dateTokenRanges", {}) if isinstance(payload.get("dateTokenRanges", {}), dict) else {},
    }


@app.get("/")
def public_home():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/admin")
def admin_page():
    return render_template("admin.html")


@app.get("/hospital-logo.svg")
def hospital_logo():
    return send_from_directory(BASE_DIR, "hospital-logo.svg")


@app.get("/manifest.json")
def manifest():
    return send_from_directory(BASE_DIR, "manifest.json")


@app.get("/sw.js")
def service_worker():
    response = send_from_directory(BASE_DIR, "sw.js")
    response.headers["Service-Worker-Allowed"] = "/"
    return response


@app.get("/api/doctors")
def public_doctors():
    with db() as conn:
        rows = conn.execute("SELECT data_json FROM doctors ORDER BY id").fetchall()
    return jsonify([json.loads(row["data_json"]) for row in rows])


def booking_dict(row):
    return {key: row[key] for key in row.keys()}


@app.post("/api/bookings")
def create_booking():
    data = request.get_json(silent=True) or {}
    required = ["patientName", "phone", "visitDate", "visitTime"]
    if any(not str(data.get(k, "")).strip() for k in required):
        return jsonify({"error": "Patient name, mobile, date and OP time are required."}), 400
    name = str(data["patientName"]).strip()[:120]
    phone = str(data["phone"]).strip()[:25]
    visit_date = str(data["visitDate"]).strip()
    visit_time = str(data["visitTime"]).strip()[:80]
    doctor_id = data.get("doctorId")
    try:
        from datetime import date
        parsed_date = date.fromisoformat(visit_date)
        if len(phone) < 8 or parsed_date < date.today():
            raise ValueError()
        doctor_id = int(doctor_id) if doctor_id not in (None, "", 0, "0") else None
    except (ValueError, TypeError):
        return jsonify({"error": "Enter a valid mobile number and a current or future appointment date."}), 400
    with db() as conn:
        doctor = None
        if doctor_id is not None:
            doctor = conn.execute("SELECT data_json FROM doctors WHERE id=?", (doctor_id,)).fetchone()
            if not doctor:
                return jsonify({"error": "Selected doctor is no longer available. Refresh and try again."}), 400
            doctor_data = json.loads(doctor["data_json"])
            doctor_name = doctor_data["name"]
            from datetime import datetime
            weekday = datetime.strptime(visit_date, "%Y-%m-%d").strftime("%A")
            if visit_date in doctor_data.get("leaveDates", []) or visit_date in doctor_data.get("bookingCompleteDates", []) or weekday not in doctor_data.get("days", []):
                return jsonify({"error": "This doctor is not available on the selected date."}), 409
            sessions = doctor_data.get("specialSessions", {})
            allowed = sessions.get(visit_date, doctor_data.get("preferredTimes", []))
            if visit_time not in allowed:
                return jsonify({"error": "Selected OP time is no longer available."}), 409
            try: token_number = int(data.get("tokenNumber"))
            except (TypeError, ValueError): return jsonify({"error": "Please select a booking number."}), 400
            configured_range = doctor_data.get("dateTokenRanges", {}).get(visit_date, {}).get(visit_time)
            if not configured_range:
                return jsonify({"error": "Booking numbers are not available for this doctor, date and OP session yet. Please contact the hospital."}), 409
            range_start = int(configured_range["from"])
            range_end = int(configured_range["to"])
            if not range_start <= token_number <= range_end:
                return jsonify({"error": f"Booking number must be between {range_start} and {range_end} for this doctor and session."}), 409
            exists = conn.execute("SELECT 1 FROM bookings WHERE doctor_id=? AND visit_date=? AND visit_time=? AND token_number=? AND status!='Cancelled'", (doctor_id, visit_date, visit_time, token_number)).fetchone()
            if exists: return jsonify({"error": "That booking number has already been taken. Please choose another."}), 409
        else:
            doctor_name = str(data.get("doctorName") or "General Booking")[:120]
            token_number = None
        try:
            cur = conn.execute("""INSERT INTO bookings(patient_name,house_name,place,district,phone,op_number,doctor_id,doctor_name,visit_date,visit_time,token_number,reason)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", (name, str(data.get("houseName", ""))[:120], str(data.get("place", ""))[:120], str(data.get("district", ""))[:120], phone, str(data.get("opNumber", ""))[:40], doctor_id, doctor_name, visit_date, visit_time, token_number, str(data.get("reason", ""))[:1000]))
        except sqlite3.IntegrityError:
            return jsonify({"error": "That booking number was just reserved by another patient. Please select another available number."}), 409
        booking_id = cur.lastrowid
        booking_no = f"SNH-{__import__('datetime').date.today():%Y%m%d}-{booking_id:05d}"
        conn.execute("UPDATE bookings SET booking_no=? WHERE id=?", (booking_no, booking_id))
        row = conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
    return jsonify(booking_dict(row)), 201


@app.get("/api/available-tokens")
def available_tokens():
    try: doctor_id=int(request.args.get("doctor_id", "")); visit_date=request.args.get("date", ""); visit_time=request.args.get("time", "")
    except ValueError: return jsonify({"error":"Invalid doctor."}),400
    with db() as conn:
        row=conn.execute("SELECT data_json FROM doctors WHERE id=?",(doctor_id,)).fetchone()
        if not row: return jsonify([])
        d=json.loads(row["data_json"])
        used={r[0] for r in conn.execute("SELECT token_number FROM bookings WHERE doctor_id=? AND visit_date=? AND visit_time=? AND status!='Cancelled' AND token_number IS NOT NULL",(doctor_id,visit_date,visit_time)).fetchall()}
        configured_range = d.get("dateTokenRanges", {}).get(visit_date, {}).get(visit_time)
        if not configured_range:
            return jsonify([])
        range_start = int(configured_range["from"])
        range_end = int(configured_range["to"])
    return jsonify([n for n in range(range_start,range_end+1) if n not in used])


@app.get("/api/admin/bookings")
@login_required
def list_bookings():
    with db() as conn:
        rows = [booking_dict(r) for r in conn.execute("SELECT * FROM bookings ORDER BY visit_date DESC, id DESC").fetchall()]
    if session.get("role")=="doctor": rows=[r for r in rows if r.get("doctor_id")==session.get("doctor_id")]
    return jsonify(rows)


@app.put("/api/admin/bookings/<int:booking_id>")
@login_required
@csrf_required
def edit_booking(booking_id):
    data=request.get_json(silent=True) or {}
    with db() as conn:
        row=conn.execute("SELECT * FROM bookings WHERE id=?",(booking_id,)).fetchone()
        if not row: return jsonify({"error":"Booking not found."}),404
        if session.get("role")=="doctor" and row["doctor_id"]!=session.get("doctor_id"):
            return jsonify({"error":"You can only edit your own bookings."}),403
        allowed={"patient_name","house_name","place","district","phone","op_number","visit_date","visit_time","reason","status","token_number"}
        if session.get("role")=="doctor": allowed={"status","reason"}
        changes={k:str(v).strip() for k,v in data.items() if k in allowed and k!="token_number"}
        if "status" in changes and changes["status"] not in {"Pending","Confirmed","Cancelled","Completed"}: return jsonify({"error":"Invalid status."}),400
        if "token_number" in data and session.get("role")=="admin":
            try: token=int(data["token_number"])
            except (TypeError,ValueError): return jsonify({"error":"Booking number must be a whole number."}),400
            if token<1: return jsonify({"error":"Booking number must be at least 1."}),400
            doctor_row=conn.execute("SELECT data_json FROM doctors WHERE id=?",(row["doctor_id"],)).fetchone() if row["doctor_id"] else None
            if not doctor_row: return jsonify({"error":"A doctor must be assigned before setting a booking number."}),400
            doctor_data=json.loads(doctor_row[0])
            configured_range=doctor_data.get("dateTokenRanges",{}).get(row["visit_date"],{}).get(row["visit_time"])
            if not configured_range: return jsonify({"error":"No booking number range is configured for this doctor, date and session."}),400
            range_start=int(configured_range["from"]); range_end=int(configured_range["to"])
            if not range_start<=token<=range_end: return jsonify({"error":f"Booking number must be between {range_start} and {range_end} for this doctor and session."}),400
            changes["token_number"]=token
        if changes:
            sql=", ".join(f"{k}=?" for k in changes)
            try:
                conn.execute(f"UPDATE bookings SET {sql},updated_at=CURRENT_TIMESTAMP WHERE id=?",(*changes.values(),booking_id))
            except sqlite3.IntegrityError:
                return jsonify({"error":"That booking number is already assigned to another active booking for this doctor, date and session."}),409
        return jsonify(booking_dict(conn.execute("SELECT * FROM bookings WHERE id=?",(booking_id,)).fetchone()))


@app.delete("/api/admin/bookings/<int:booking_id>")
@admin_required
@csrf_required
def delete_booking(booking_id):
    with db() as conn:
        cur=conn.execute("DELETE FROM bookings WHERE id=?",(booking_id,))
        if not cur.rowcount: return jsonify({"error":"Booking not found."}),404
    return jsonify({"ok":True})


@app.get("/api/admin/users")
@admin_required
def list_users():
    with db() as conn:
        rows=conn.execute("SELECT id,username,role,doctor_id,active,created_at FROM users ORDER BY id").fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/admin/users")
@admin_required
@csrf_required
def create_user():
    d=request.get_json(silent=True) or {}; username=str(d.get("username","")).strip(); password=str(d.get("password", "")); role=d.get("role"); doctor_id=d.get("doctor_id")
    if len(username)<3 or len(password)<8 or role not in {"admin","doctor"}: return jsonify({"error":"Username must be 3+ characters, password 8+ characters, and role valid."}),400
    if role=="doctor":
        try: doctor_id=int(doctor_id)
        except (ValueError,TypeError): return jsonify({"error":"Select a doctor for this login."}),400
        with db() as conn:
            if not conn.execute("SELECT 1 FROM doctors WHERE id=?",(doctor_id,)).fetchone(): return jsonify({"error":"Doctor not found."}),400
    else: doctor_id=None
    try:
        with db() as conn: cur=conn.execute("INSERT INTO users(username,password_hash,role,doctor_id) VALUES(?,?,?,?)",(username,generate_password_hash(password),role,doctor_id))
        return jsonify({"id":cur.lastrowid,"username":username,"role":role,"doctor_id":doctor_id}),201
    except sqlite3.IntegrityError: return jsonify({"error":"Username already exists."}),409


@app.put("/api/admin/users/<int:user_id>")
@admin_required
@csrf_required
def edit_user(user_id):
    d=request.get_json(silent=True) or {}; username=str(d.get("username","")).strip(); role=d.get("role"); doctor_id=d.get("doctor_id")
    if len(username)<3 or role not in {"admin","doctor"}: return jsonify({"error":"Enter a valid username and role."}),400
    if role=="doctor":
        try: doctor_id=int(doctor_id)
        except (ValueError,TypeError): return jsonify({"error":"Select a doctor."}),400
        with db() as conn:
            if not conn.execute("SELECT 1 FROM doctors WHERE id=?",(doctor_id,)).fetchone(): return jsonify({"error":"Doctor not found."}),400
    else: doctor_id=None
    password=str(d.get("password", ""))
    try:
        with db() as conn:
            if password:
                if len(password)<8: return jsonify({"error":"Password must contain at least 8 characters."}),400
                cur=conn.execute("UPDATE users SET username=?,role=?,doctor_id=?,password_hash=? WHERE id=?",(username,role,doctor_id,generate_password_hash(password),user_id))
            else: cur=conn.execute("UPDATE users SET username=?,role=?,doctor_id=? WHERE id=?",(username,role,doctor_id,user_id))
            if not cur.rowcount: return jsonify({"error":"User not found."}),404
    except sqlite3.IntegrityError: return jsonify({"error":"Username already exists."}),409
    return jsonify({"ok":True})


@app.delete("/api/admin/users/<int:user_id>")
@admin_required
@csrf_required
def delete_user(user_id):
    if user_id==session.get("user_id"): return jsonify({"error":"You cannot delete your own active account."}),400
    with db() as conn:
        cur=conn.execute("DELETE FROM users WHERE id=?",(user_id,))
        if not cur.rowcount: return jsonify({"error":"User not found."}),404
    return jsonify({"ok":True})


@app.post("/api/account/change-password")
@login_required
@csrf_required
def change_password():
    d=request.get_json(silent=True) or {}; old=str(d.get("currentPassword", "")); new=str(d.get("newPassword", ""))
    if len(new)<8: return jsonify({"error":"New password must contain at least 8 characters."}),400
    with db() as conn:
        row=conn.execute("SELECT password_hash FROM users WHERE id=?",(session["user_id"],)).fetchone()
        if not row or not check_password_hash(row["password_hash"],old): return jsonify({"error":"Current password is incorrect."}),400
        conn.execute("UPDATE users SET password_hash=? WHERE id=?",(generate_password_hash(new),session["user_id"]))
    return jsonify({"ok":True})


@app.post("/api/admin/login")
def admin_login():
    data=request.get_json(silent=True) or {}; username=str(data.get("username", "")).strip(); password=str(data.get("password", ""))
    with db() as conn: user=conn.execute("SELECT * FROM users WHERE username=? AND active=1",(username,)).fetchone()
    if user and check_password_hash(user["password_hash"],password):
        session.clear(); session.permanent=True; session["user_id"]=user["id"]; session["username"]=user["username"]; session["role"]=user["role"]; session["doctor_id"]=user["doctor_id"]; session["csrf_token"]=secrets.token_urlsafe(32)
        return jsonify({"ok":True,"csrfToken":session["csrf_token"],"role":user["role"],"username":user["username"]})
    return jsonify({"error":"Invalid username or password."}),401


@app.get("/api/admin/session")
def admin_session():
    if session.get("user_id"):
        return jsonify({"loggedIn":True,"csrfToken":session.get("csrf_token"),"role":session.get("role"),"username":session.get("username")})
    return jsonify({"loggedIn":False})


@app.post("/api/admin/logout")
@login_required
@csrf_required
def admin_logout():
    session.clear()
    return jsonify({"ok": True})


@app.post("/api/admin/doctors")
@admin_required
@csrf_required
def add_doctor():
    try:
        payload = request.get_json(force=True)
        with db() as conn:
            next_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM doctors").fetchone()[0]
            doctor = clean_doctor(payload, next_id)
            conn.execute("INSERT INTO doctors(id, data_json) VALUES (?, ?)",
                         (next_id, json.dumps(doctor, ensure_ascii=False)))
        return jsonify(doctor), 201
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400


@app.put("/api/admin/doctors/<int:doctor_id>")
@admin_required
@csrf_required
def update_doctor(doctor_id):
    try:
        payload = request.get_json(force=True)
        with db() as conn:
            existing = conn.execute("SELECT data_json FROM doctors WHERE id=?", (doctor_id,)).fetchone()
            if not existing:
                return jsonify({"error": "Doctor not found."}), 404
            old_data = json.loads(existing["data_json"])
            if "dateTokenRanges" not in payload:
                payload["dateTokenRanges"] = old_data.get("dateTokenRanges", {})
            doctor = clean_doctor(payload, doctor_id)
            conn.execute("UPDATE doctors SET data_json=? WHERE id=?",
                         (json.dumps(doctor, ensure_ascii=False), doctor_id))
        return jsonify(doctor)
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400


@app.put("/api/admin/doctors/<int:doctor_id>/token-range")
@admin_required
@csrf_required
def set_doctor_token_range(doctor_id):
    data=request.get_json(silent=True) or {}
    visit_date=str(data.get("date", "")).strip()
    session_name=str(data.get("session", "")).strip()
    try:
        from datetime import date
        date.fromisoformat(visit_date)
        start=int(data.get("from")); end=int(data.get("to"))
        if session_name not in {"Morning", "Evening"} or start<1 or end<start or end>10000:
            raise ValueError()
    except (ValueError,TypeError):
        return jsonify({"error":"Select a valid date and Morning/Evening session, and enter a valid booking number range."}),400
    with db() as conn:
        row=conn.execute("SELECT data_json FROM doctors WHERE id=?",(doctor_id,)).fetchone()
        if not row:return jsonify({"error":"Doctor not found."}),404
        doctor=json.loads(row["data_json"])
        used=conn.execute("SELECT token_number FROM bookings WHERE doctor_id=? AND visit_date=? AND visit_time=? AND status!='Cancelled' AND token_number IS NOT NULL",(doctor_id,visit_date,session_name)).fetchall()
        outside=[int(x[0]) for x in used if not start<=int(x[0])<=end]
        if outside:
            return jsonify({"error":"The new range would exclude existing active booking number(s): "+", ".join(map(str,sorted(outside)))+". Cancel or reassign those bookings first."}),409
        doctor.setdefault("dateTokenRanges",{}).setdefault(visit_date,{})[session_name]={"from":start,"to":end}
        conn.execute("UPDATE doctors SET data_json=? WHERE id=?",(json.dumps(doctor,ensure_ascii=False),doctor_id))
    return jsonify(doctor)


@app.delete("/api/admin/doctors/<int:doctor_id>/token-range")
@admin_required
@csrf_required
def delete_doctor_token_range(doctor_id):
    data=request.get_json(silent=True) or {}
    visit_date=str(data.get("date", "")).strip()
    session_name=str(data.get("session", "")).strip()
    try:
        from datetime import date
        date.fromisoformat(visit_date)
        if session_name not in {"Morning", "Evening"}: raise ValueError()
    except ValueError:
        return jsonify({"error":"Select a valid date and OP session."}),400
    with db() as conn:
        row=conn.execute("SELECT data_json FROM doctors WHERE id=?",(doctor_id,)).fetchone()
        if not row:return jsonify({"error":"Doctor not found."}),404
        doctor=json.loads(row["data_json"])
        # Keep a schedule from being removed while active appointments still depend on it.
        booked=conn.execute("SELECT COUNT(*) FROM bookings WHERE doctor_id=? AND visit_date=? AND visit_time=? AND status!='Cancelled' AND token_number IS NOT NULL",(doctor_id,visit_date,session_name)).fetchone()[0]
        if booked:
            return jsonify({"error":f"Cannot delete this availability because {booked} active booking(s) use this date and session. Cancel or move those bookings first."}),409
        date_ranges=doctor.get("dateTokenRanges",{})
        if visit_date in date_ranges:
            date_ranges[visit_date].pop(session_name,None)
            if not date_ranges[visit_date]: date_ranges.pop(visit_date,None)
        doctor["dateTokenRanges"]=date_ranges
        conn.execute("UPDATE doctors SET data_json=? WHERE id=?",(json.dumps(doctor,ensure_ascii=False),doctor_id))
    return jsonify(doctor)


@app.delete("/api/admin/doctors/<int:doctor_id>")
@admin_required
@csrf_required
def delete_doctor(doctor_id):
    with db() as conn:
        cur = conn.execute("DELETE FROM doctors WHERE id=?", (doctor_id,))
        if cur.rowcount == 0:
            return jsonify({"error": "Doctor not found."}), 404
    return jsonify({"ok": True})


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=os.environ.get("FLASK_DEBUG") == "1")
