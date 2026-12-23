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
        count = conn.execute("SELECT COUNT(*) FROM doctors").fetchone()[0]
        if count == 0:
            seed_path = BASE_DIR / "initial_doctors.json"
            if seed_path.exists():
                records = json.loads(seed_path.read_text(encoding="utf-8"))
                for doctor in records:
                    conn.execute("INSERT INTO doctors(id, data_json) VALUES (?, ?)",
                                 (int(doctor["id"]), json.dumps(doctor, ensure_ascii=False)))


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return jsonify({"error": "Admin login required"}), 401
        return fn(*args, **kwargs)
    return wrapper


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
        else:
            doctor_name = str(data.get("doctorName") or "General Booking")[:120]
        cur = conn.execute("""INSERT INTO bookings(patient_name,house_name,place,district,phone,op_number,doctor_id,doctor_name,visit_date,visit_time,reason)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (name, str(data.get("houseName", ""))[:120], str(data.get("place", ""))[:120], str(data.get("district", ""))[:120], phone, str(data.get("opNumber", ""))[:40], doctor_id, doctor_name, visit_date, visit_time, str(data.get("reason", ""))[:1000]))
        booking_id = cur.lastrowid
        booking_no = f"SNH-{__import__('datetime').date.today():%Y%m%d}-{booking_id:05d}"
        conn.execute("UPDATE bookings SET booking_no=? WHERE id=?", (booking_no, booking_id))
        row = conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
    return jsonify(booking_dict(row)), 201


@app.get("/api/admin/bookings")
@admin_required
def list_bookings():
    with db() as conn:
        rows = conn.execute("SELECT * FROM bookings ORDER BY created_at DESC, id DESC").fetchall()
    return jsonify([booking_dict(row) for row in rows])


@app.patch("/api/admin/bookings/<int:booking_id>")
@admin_required
@csrf_required
def update_booking(booking_id):
    data = request.get_json(silent=True) or {}
    status = str(data.get("status", "")).strip()
    if status not in {"Pending", "Confirmed", "Cancelled", "Completed"}:
        return jsonify({"error": "Invalid booking status."}), 400
    with db() as conn:
        cur = conn.execute("UPDATE bookings SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (status, booking_id))
        if not cur.rowcount:
            return jsonify({"error": "Booking not found."}), 404
        row = conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
    return jsonify(booking_dict(row))


@app.post("/api/admin/login")
def admin_login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", ""))
    password = str(data.get("password", ""))
    if secrets.compare_digest(username, ADMIN_USERNAME) and check_password_hash(ADMIN_PASSWORD_HASH, password):
        session.clear()
        session.permanent = True
        session["admin_logged_in"] = True
        session["csrf_token"] = secrets.token_urlsafe(32)
        return jsonify({"ok": True, "csrfToken": session["csrf_token"]})
    return jsonify({"error": "Invalid username or password."}), 401


@app.get("/api/admin/session")
def admin_session():
    if session.get("admin_logged_in"):
        return jsonify({"loggedIn": True, "csrfToken": session.get("csrf_token")})
    return jsonify({"loggedIn": False})


@app.post("/api/admin/logout")
@admin_required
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
        doctor = clean_doctor(request.get_json(force=True), doctor_id)
        with db() as conn:
            cur = conn.execute("UPDATE doctors SET data_json=? WHERE id=?",
                               (json.dumps(doctor, ensure_ascii=False), doctor_id))
            if cur.rowcount == 0:
                return jsonify({"error": "Doctor not found."}), 404
        return jsonify(doctor)
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400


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
