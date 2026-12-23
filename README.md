# Santhi Nursing Home – Public Booking + Admin Dashboard

## Features
- Public doctor appointment page: no patient login required.
- Admin login at `/admin`.
- Add, edit and delete doctors.
- Manage consulting weekdays, leave dates, booking-complete dates, regular OP timings and date-wise special sessions.
- Doctor details are stored in SQLite and returned to all public visitors through `/api/doctors`.
- WhatsApp appointment request flow from the original frontend is retained.

## Run locally on Windows
1. Install Python 3.10 or later.
2. Open Command Prompt in this folder.
3. Create and activate a virtual environment:
   ```bat
   py -m venv venv
   venv\Scripts\activate
   ```
4. Install packages:
   ```bat
   pip install -r requirements.txt
   ```
5. Copy `.env.example` to `.env` and change the `SECRET_KEY`, `ADMIN_USERNAME`, and `ADMIN_PASSWORD`. The app loads `.env` automatically. For the untouched local defaults only, the login is `admin` / `ChangeMe-2026!`; do not deploy with these defaults.
6. Start the server:
   ```bat
   python app.py
   ```
7. Open `http://127.0.0.1:5000` for patients and `http://127.0.0.1:5000/admin` for admin.

## Environment variables
- `SECRET_KEY`: long random secret for signing sessions.
- `ADMIN_USERNAME`: administrator username.
- `ADMIN_PASSWORD`: administrator password (hashed for comparison; never put it in frontend code).
- `DATABASE_PATH`: SQLite database file path.
- `COOKIE_SECURE=true` when deployed over HTTPS.

## Render deployment
- Create a Python Web Service from this project repository.
- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn app:app`
- Add environment variables `SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `COOKIE_SECURE=true`.
- Attach a Render Persistent Disk and set `DATABASE_PATH` to a path on that disk, for example `/var/data/santhi_booking.db`. Without persistent storage, SQLite data may be lost when the service is redeployed/restarted.

## Important
The initial six doctors are imported into SQLite the first time the app starts. After that, manage doctors in the Admin Dashboard. The public website does not ask patients to log in. Admin changes are shared because every browser reads the same server database.

The current booking flow sends requests to WhatsApp; it does not reserve or lock appointment slots in a central booking ledger.


## Appointment booking management
- Patients can submit appointments without creating an account.
- Every successful request is stored in SQLite and receives a unique booking number such as `SNH-20261223-00001`.
- After saving, the patient can open WhatsApp with the booking number and details prefilled for the hospital. The patient must press Send in WhatsApp.
- Admins can open **/admin → Appointment bookings** to search/filter bookings, see patient and visit details, change status (Pending, Confirmed, Cancelled, Completed), and open a WhatsApp conversation with the patient.
- The booking status initially remains Pending; it is not an automatically confirmed appointment.
- For Render, attach a persistent disk and set `DATABASE_PATH=/var/data/santhi_booking.db` so booking records survive redeploys. Back up this database regularly and restrict admin credentials.


## User accounts, doctor logins and token booking numbers

- The first administrator account is created from `ADMIN_USERNAME` and `ADMIN_PASSWORD` when the database is initialized. Change these environment variables before first public deployment. After that, use **Change my password** in the dashboard to change the signed-in account password.
- Administrators can create additional administrator accounts and doctor accounts from **User management**. A doctor account must be linked to one doctor profile.
- Doctor accounts can view and update the status of bookings assigned to their linked doctor only. They cannot access doctor management or user management.
- In Doctor management, set **Booking numbers from** and **Booking numbers to** for each doctor. Patients select an available number after choosing that doctor, date and OP time. A number is reserved for that doctor/date/session when the booking is saved. Cancelled bookings release the number.
- Administrators can view, edit and delete bookings. Doctor profile records can also be edited or deleted.
- Existing databases are upgraded automatically with the new users and token-number columns; keep a backup before upgrading a live hospital database.

### Date-wise doctor booking number availability

In the Admin dashboard, open **Doctors**. Under the doctor details form, use **Date-wise booking number availability** to select a doctor, visit date, OP session (Morning or Evening), and a From/To booking number range. Save each session separately. The public booking page will then show only unused numbers inside the configured range for that doctor, date, and session. If no date-specific range has been configured, the doctor's general booking number range is used.
