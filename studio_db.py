"""
studio_db.py - the data layer for the music studio desktop app.

Every read and write the app makes goes through these functions, so the
app's screens never contain SQL. The fake-data generator uses the same
functions, which means the app and the test data always agree.
"""

import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

SCHEMA = Path(__file__).parent / "schema.sql"
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ---------------------------------------------------------------- setup
def connect(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row            # rows behave like dictionaries
    con.execute("PRAGMA foreign_keys = ON")
    return con


def create_schema(con):
    con.executescript(SCHEMA.read_text())


# ---------------------------------------------------------------- helpers
def iso(d):
    return d.isoformat() if isinstance(d, (date, datetime)) else d


def age_on(date_of_birth, on_date):
    dob, d = date.fromisoformat(iso(date_of_birth)), date.fromisoformat(iso(on_date))
    return d.year - dob.year - ((d.month, d.day) < (dob.month, dob.day))


def term_for(con, d):
    """Return the term row a date falls in, or None in the holidays."""
    return con.execute("SELECT * FROM terms WHERE ? BETWEEN start_date AND end_date",
                       (iso(d),)).fetchone()


def is_day_off(con, d):
    row = con.execute("SELECT reason FROM days_off WHERE day = ?", (iso(d),)).fetchone()
    return row["reason"] if row else None


# ---------------------------------------------------------------- students
def next_student_id(con):
    n = con.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    return f"S{n + 1:03d}"


def add_student(con, first_name, last_name, date_of_birth, cello_grade, location_id,
                payment_type, payment_schedule, start_date, rate_per_hour=None,
                contact_name=None, contact_email=None, contact_phone=None, notes=None):
    """Enrol a student. The rate defaults to the location's hourly rate."""
    if rate_per_hour is None:
        rate_per_hour = con.execute("SELECT hourly_rate FROM locations WHERE location_id = ?",
                                    (location_id,)).fetchone()[0]
    sid = next_student_id(con)
    con.execute("""INSERT INTO students VALUES (?,?,?,?,?,?,?,?,?,?,NULL,?,?,?,?)""",
                (sid, first_name, last_name, iso(date_of_birth), cello_grade, location_id,
                 rate_per_hour, payment_type, payment_schedule, iso(start_date),
                 contact_name, contact_email, contact_phone, notes))
    return sid


def end_enrolment(con, student_id, end_date, note=None):
    """Student stops lessons: close their enrolment and timetable slot."""
    con.execute("UPDATE students SET end_date = ?, notes = COALESCE(?, notes) WHERE student_id = ?",
                (iso(end_date), note, student_id))
    con.execute("UPDATE timetable SET valid_to = ? WHERE student_id = ? AND valid_to IS NULL",
                (iso(end_date), student_id))


# ---------------------------------------------------------------- timetable
def slot_is_free(con, location_id, weekday, start_time, minutes, valid_from, valid_to=None,
                 ignore_student=None):
    """True if no other student's slot overlaps this time on any shared date."""
    start = _mins(start_time)
    end = start + minutes
    rows = con.execute("""
        SELECT t.* FROM timetable t
        WHERE t.weekday = ?
          AND (t.valid_to IS NULL OR t.valid_to >= ?)
          AND (? IS NULL OR t.valid_from <= ?)
          AND (? IS NULL OR t.student_id <> ?)""",
        (weekday, iso(valid_from), iso(valid_to), iso(valid_to), ignore_student, ignore_student))
    for r in rows:
        s = _mins(r["start_time"])
        if start < s + r["minutes"] and s < end:
            return False
    return True


def add_slot(con, student_id, weekday, start_time, minutes, valid_from):
    cur = con.execute("INSERT INTO timetable (student_id, weekday, start_time, minutes, valid_from) "
                      "VALUES (?,?,?,?,?)", (student_id, weekday, start_time, minutes, iso(valid_from)))
    return cur.lastrowid


def change_slot(con, student_id, weekday, start_time, minutes, from_date):
    """Move a student to a new day/time/length from a date onwards."""
    last_day = date.fromisoformat(iso(from_date)) - timedelta(days=1)
    con.execute("UPDATE timetable SET valid_to = ? WHERE student_id = ? AND valid_to IS NULL",
                (last_day.isoformat(), student_id))
    return add_slot(con, student_id, weekday, start_time, minutes, from_date)


def slots_on(con, d):
    """The app's daily screen: every student timetabled on this date, in time order."""
    d = iso(d)
    weekday = date.fromisoformat(d).weekday()
    return con.execute("""
        SELECT t.slot_id, t.student_id, t.start_time, t.minutes,
               s.first_name, s.last_name, s.location_id, s.rate_per_hour,
               s.payment_schedule, s.payment_type
        FROM timetable t
        JOIN students s ON s.student_id = t.student_id
        WHERE t.weekday = ?
          AND t.valid_from <= ?
          AND (t.valid_to IS NULL OR t.valid_to >= ?)
          AND s.start_date <= ?
          AND (s.end_date IS NULL OR s.end_date >= ?)
        ORDER BY t.start_time""", (weekday, d, d, d, d)).fetchall()


def _mins(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


# ---------------------------------------------------------------- lessons
def record_lesson(con, slot, lesson_date, status, notice_given=False, note=None,
                  payment_outstanding=False, recorded_at=None):
    """Save what happened in one lesson (the buttons on the daily screen)."""
    price = round(slot["rate_per_hour"] * slot["minutes"] / 60, 2)
    recorded_at = recorded_at or datetime.now().isoformat(timespec="minutes")
    cur = con.execute("""
        INSERT INTO lessons (student_id, slot_id, lesson_date, start_time, minutes, price,
                             status, notice_given, note, payment_outstanding, recorded_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (slot["student_id"], slot["slot_id"], iso(lesson_date), slot["start_time"],
         slot["minutes"], price, status, int(notice_given), note,
         int(payment_outstanding), recorded_at))
    return cur.lastrowid


def expected_lessons(con, student_id, start, end):
    """Timetabled lesson dates and prices for a student between two dates
    (used for termly invoices, which are sent before the lessons happen)."""
    out = []
    slots = con.execute("SELECT t.*, s.rate_per_hour, s.start_date, s.end_date FROM timetable t "
                        "JOIN students s USING (student_id) WHERE t.student_id = ?",
                        (student_id,)).fetchall()
    d = date.fromisoformat(iso(start))
    end = date.fromisoformat(iso(end))
    while d <= end:
        for sl in slots:
            if (d.weekday() == sl["weekday"] and sl["valid_from"] <= d.isoformat()
                    and (sl["valid_to"] is None or d.isoformat() <= sl["valid_to"])
                    and sl["start_date"] <= d.isoformat()
                    and (sl["end_date"] is None or d.isoformat() <= sl["end_date"])
                    and is_day_off(con, d) != "public_holiday"):
                out.append((d, round(sl["rate_per_hour"] * sl["minutes"] / 60, 2)))
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------- money
def create_invoice(con, invoice_id, student_id, issue_date, due_date, period, amount, description):
    con.execute("INSERT INTO invoices VALUES (?,?,?,?,?,?,?)",
                (invoice_id, student_id, iso(issue_date), iso(due_date), period,
                 round(max(amount, 0), 2), description))
    return invoice_id


def record_payment(con, invoice_id, payment_date, amount, method):
    sid = con.execute("SELECT student_id FROM invoices WHERE invoice_id = ?",
                      (invoice_id,)).fetchone()[0]
    con.execute("INSERT INTO payments (invoice_id, student_id, payment_date, amount, method) "
                "VALUES (?,?,?,?,?)", (invoice_id, sid, iso(payment_date), round(amount, 2), method))


def amount_overdue(con, student_id, on_date):
    """Money owed on invoices already past their due date, as at on_date.
    The app uses this to pre-tick 'payment outstanding'."""
    d = iso(on_date)
    row = con.execute("""
        SELECT COALESCE(SUM(i.amount), 0) -
               COALESCE((SELECT SUM(p.amount) FROM payments p
                         JOIN invoices i2 ON i2.invoice_id = p.invoice_id
                         WHERE p.student_id = ? AND p.payment_date <= ? AND i2.due_date < ?), 0)
        FROM invoices i
        WHERE i.student_id = ? AND i.due_date < ?""", (student_id, d, d, student_id, d)).fetchone()
    return round(row[0], 2)
