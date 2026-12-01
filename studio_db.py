"""
studio_db.py - the data layer for the music studio desktop app.

Every read and write the app makes goes through these functions, so the
app's screens never contain SQL. The fake-data generator uses the same
functions, which means the app and the test data always agree.
"""

import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from reference_data import (LATE_PAYMENT_DAYS, LOCATIONS, MIN_TRAVEL_MINUTES, PAYMENT_TYPES,
                            RULES_START)

SCHEMA = Path(__file__).parent / "schema.sql"
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ---------------------------------------------------------------- setup
def connect(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row            # rows behave like dictionaries
    con.execute("PRAGMA foreign_keys = ON")
    return con


def create_schema(con):
    """Create any missing tables, views and triggers. Also upgrades older
    databases: columns added in later versions are added here first."""
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "locations" in tables:
        cols = [r[1] for r in con.execute("PRAGMA table_info(locations)")]
        if "cash_allowed" not in cols:
            con.execute("ALTER TABLE locations ADD COLUMN cash_allowed INTEGER NOT NULL DEFAULT 1")
            # one-off upgrade: apply the studio's original cash rules to its original locations
            con.executemany("UPDATE locations SET cash_allowed = ? WHERE location_id = ?",
                            [(loc[5], loc[0]) for loc in LOCATIONS])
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


EDITABLE_FIELDS = {"first_name", "last_name", "date_of_birth", "cello_grade", "location_id",
                   "rate_per_hour", "payment_type", "payment_schedule", "start_date",
                   "contact_name", "contact_email", "contact_phone", "notes"}


def update_student(con, student_id, **fields):
    """Change a student's details. Only known columns can be changed."""
    bad = set(fields) - EDITABLE_FIELDS
    if bad:
        raise ValueError(f"Can't edit: {', '.join(sorted(bad))}")
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)          # column names come from the whitelist
    con.execute(f"UPDATE students SET {sets} WHERE student_id = ?",
                [iso(v) for v in fields.values()] + [student_id])


def get_student(con, student_id):
    return con.execute("SELECT * FROM students WHERE student_id = ?", (student_id,)).fetchone()


def list_students(con, include_left=True):
    """All students with their location name, for the Students screen."""
    sql = """SELECT s.*, l.name AS location_name FROM students s
             JOIN locations l ON l.location_id = s.location_id"""
    if not include_left:
        sql += " WHERE s.end_date IS NULL"
    return con.execute(sql + " ORDER BY s.last_name, s.first_name").fetchall()


def allowed_payment_types(con, location_id):
    """Payment types a student at this location may use."""
    row = con.execute("SELECT cash_allowed FROM locations WHERE location_id = ?",
                      (location_id,)).fetchone()
    return PAYMENT_TYPES if row and row[0] else ["Bank transfer"]


def list_locations(con):
    return con.execute("SELECT * FROM locations ORDER BY name").fetchall()


def parse_date(text, field="Date"):
    """Check a YYYY-MM-DD date typed into the app; raise ValueError if it's wrong."""
    try:
        return date.fromisoformat(text.strip())
    except (ValueError, AttributeError):
        raise ValueError(f"{field} must be a real date in the form YYYY-MM-DD, e.g. 2026-02-02")


def end_enrolment(con, student_id, end_date, note=None):
    """Student stops lessons: close their enrolment and timetable slot."""
    con.execute("UPDATE students SET end_date = ?, notes = COALESCE(?, notes) WHERE student_id = ?",
                (iso(end_date), note, student_id))
    con.execute("UPDATE timetable SET valid_to = ? WHERE student_id = ? AND valid_to IS NULL",
                (iso(end_date), student_id))


# ---------------------------------------------------------------- timetable
def find_clash(con, weekday, start_time, minutes, valid_from, valid_to=None,
               ignore_student=None, location_id=None):
    """Check a proposed lesson time against the timetable.

    Returns None if the time is fine, otherwise a dict describing the first
    problem slot, with a 'reason' key:
      'overlap' - the times overlap (any location: the teacher can't be in two places)
      'travel'  - a lesson at a different location is less than MIN_TRAVEL_MINUTES
                  before or after, so there isn't time to travel
    """
    start = _mins(start_time)
    end = start + minutes
    rows = con.execute("""
        SELECT t.*, s.location_id, s.first_name || ' ' || s.last_name AS student_name
        FROM timetable t JOIN students s ON s.student_id = t.student_id
        WHERE t.weekday = ?
          AND (t.valid_to IS NULL OR t.valid_to >= ?)
          AND (? IS NULL OR t.valid_from <= ?)
          AND (? IS NULL OR t.student_id <> ?)
        ORDER BY t.start_time""",
        (weekday, iso(valid_from), iso(valid_to), iso(valid_to), ignore_student, ignore_student))
    for r in rows:
        other_start = _mins(r["start_time"])
        other_end = other_start + r["minutes"]
        if start < other_end and other_start < end:
            return dict(r, reason="overlap")
        if location_id and r["location_id"] != location_id:
            gap = start - other_end if other_end <= start else other_start - end
            if gap < MIN_TRAVEL_MINUTES:
                return dict(r, reason="travel", gap=gap)
    return None


def slot_is_free(con, location_id, weekday, start_time, minutes, valid_from, valid_to=None,
                 ignore_student=None):
    """True if the time doesn't overlap another lesson and leaves enough
    travel time from lessons at other locations."""
    return find_clash(con, weekday, start_time, minutes, valid_from, valid_to,
                      ignore_student, location_id) is None


def add_slot(con, student_id, weekday, start_time, minutes, valid_from):
    cur = con.execute("INSERT INTO timetable (student_id, weekday, start_time, minutes, valid_from) "
                      "VALUES (?,?,?,?,?)", (student_id, weekday, start_time, minutes, iso(valid_from)))
    return cur.lastrowid


def change_slot(con, student_id, weekday, start_time, minutes, from_date):
    """Move a student to a new day/time/length from a date onwards.
    The old slot is kept for history, ending the day before."""
    from_date = iso(from_date)
    cur = current_slot(con, student_id)
    if cur and cur["valid_from"] >= from_date:
        used = con.execute("SELECT COUNT(*) FROM lessons WHERE slot_id = ?",
                           (cur["slot_id"],)).fetchone()[0]
        if not used:
            # The slot hasn't started yet: just correct it.
            con.execute("UPDATE timetable SET weekday = ?, start_time = ?, minutes = ?, "
                        "valid_from = ? WHERE slot_id = ?",
                        (weekday, start_time, minutes, from_date, cur["slot_id"]))
            return cur["slot_id"]
        raise ValueError("Lessons have already been recorded on or after that date for this slot.")
    last_day = date.fromisoformat(from_date) - timedelta(days=1)
    con.execute("UPDATE timetable SET valid_to = ? WHERE student_id = ? AND valid_to IS NULL",
                (last_day.isoformat(), student_id))
    return add_slot(con, student_id, weekday, start_time, minutes, from_date)


def current_slot(con, student_id, on_date=None):
    """The student's slot on a date (default: their latest open slot)."""
    if on_date is None:
        return con.execute("SELECT * FROM timetable WHERE student_id = ? AND valid_to IS NULL "
                           "ORDER BY valid_from DESC LIMIT 1", (student_id,)).fetchone()
    d = iso(on_date)
    return con.execute("SELECT * FROM timetable WHERE student_id = ? AND valid_from <= ? "
                       "AND (valid_to IS NULL OR valid_to >= ?) LIMIT 1",
                       (student_id, d, d)).fetchone()


def timetable_on(con, on_date):
    """The whole weekly timetable as it stands on a date, Monday to Sunday."""
    d = iso(on_date)
    return con.execute("""
        SELECT t.*, s.first_name || ' ' || s.last_name AS student_name, s.location_id
        FROM timetable t
        JOIN students s ON s.student_id = t.student_id
        WHERE t.valid_from <= ? AND (t.valid_to IS NULL OR t.valid_to >= ?)
          AND (s.end_date IS NULL OR s.end_date >= ?)
        ORDER BY t.weekday, t.start_time""", (d, d, d)).fetchall()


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


def overdue_by_student(con, on_date):
    """Every student with money past its due date on on_date, most overdue first.
    days_late counts from the oldest unpaid due date. Students who have left
    are included, because they may still owe money."""
    d = iso(on_date)
    return con.execute("""
        WITH paid AS (
            SELECT invoice_id, SUM(amount) AS paid
            FROM payments WHERE payment_date <= ?
            GROUP BY invoice_id)
        SELECT s.student_id, s.first_name || ' ' || s.last_name AS student_name,
               s.end_date, s.contact_name, s.contact_phone,
               ROUND(SUM(i.amount - COALESCE(p.paid, 0)), 2)            AS amount_overdue,
               MIN(i.due_date)                                          AS oldest_due_date,
               CAST(julianday(?) - julianday(MIN(i.due_date)) AS INTEGER) AS days_late
        FROM invoices i
        JOIN students s ON s.student_id = i.student_id
        LEFT JOIN paid p ON p.invoice_id = i.invoice_id
        WHERE i.due_date < ? AND i.amount - COALESCE(p.paid, 0) > 0.005
        GROUP BY s.student_id
        ORDER BY days_late DESC""", (d, d, d)).fetchall()


def late_payers(con, on_date, min_days=LATE_PAYMENT_DAYS):
    """Students more than min_days past a due date (the warning list)."""
    return [r for r in overdue_by_student(con, on_date) if r["days_late"] > min_days]


# ---------------------------------------------------------------- Today screen
def term_week(con, d):
    """(year, term, week number) for a date in term, or None in the holidays."""
    t = term_for(con, d)
    if not t:
        return None
    start = date.fromisoformat(t["start_date"])
    monday = start - timedelta(days=start.weekday())
    return t["year"], t["term"], (date.fromisoformat(iso(d)) - monday).days // 7 + 1


def is_teaching_day(con, d):
    """In term, not a public holiday, and at least one lesson timetabled."""
    return bool(term_for(con, d)) and is_day_off(con, d) != "public_holiday" \
        and bool(slots_on(con, d))


def next_teaching_day(con, d, step=1, max_days=120):
    """The next (step=1) or previous (step=-1) teaching day after d, or None."""
    d = date.fromisoformat(iso(d))
    for _ in range(max_days):
        d += timedelta(days=step)
        if is_teaching_day(con, d):
            return d
    return None


def lesson_on(con, student_id, d):
    return con.execute("SELECT * FROM lessons WHERE student_id = ? AND lesson_date = ?",
                       (student_id, iso(d))).fetchone()


def save_lesson(con, slot, d, status, notice_given=False, note=None, payment_outstanding=False):
    """Record a lesson, or correct the one already recorded for that student and day."""
    if status not in ("attended", "absent", "teacher_cancelled"):
        raise ValueError(f"Unknown status: {status}")
    if status != "absent":
        notice_given = False
        if status == "attended":
            note = None
    note = (note or "").strip() or None
    existing = lesson_on(con, slot["student_id"], d)
    now = datetime.now().isoformat(timespec="minutes")
    if existing:
        con.execute("""UPDATE lessons SET status = ?, notice_given = ?, note = ?,
                       payment_outstanding = ?, recorded_at = ? WHERE lesson_id = ?""",
                    (status, int(notice_given), note, int(payment_outstanding), now,
                     existing["lesson_id"]))
        return existing["lesson_id"]
    return record_lesson(con, slot, d, status, notice_given, note, payment_outstanding, now)


def delete_lesson(con, student_id, d):
    """Remove a lesson record (to undo a mistaken entry)."""
    con.execute("DELETE FROM lessons WHERE student_id = ? AND lesson_date = ?",
                (student_id, iso(d)))


def note_with_again(con, student_id, d, reason):
    """'Sick' becomes 'Sick again' if the student already missed for that
    reason earlier in the same term."""
    t = term_for(con, d)
    if not t or not reason:
        return reason
    earlier = con.execute("""
        SELECT COUNT(*) FROM lessons
        WHERE student_id = ? AND status = 'absent' AND lesson_date >= ? AND lesson_date < ?
          AND (note = ? OR note = ? || ' again')""",
        (student_id, t["start_date"], iso(d), reason, reason)).fetchone()[0]
    return f"{reason} again" if earlier else reason


def charge_preview(con, student_id, d, status, notice_given):
    """Would this lesson be charged? Returns (is_charged, reason) using the same
    rule as the lesson_charges view, counting only earlier lessons in the term."""
    if status == "teacher_cancelled":
        return False, "Free (teacher cancelled)"
    if status == "attended":
        return True, "Charged"
    location_id = con.execute("SELECT location_id FROM students WHERE student_id = ?",
                              (student_id,)).fetchone()[0]
    loc = location_rules_on(con, location_id, d)
    if loc["free_absences_per_term"] is None:
        return False, "Free (no limit at this location)"
    if not notice_given and loc["notice_hours_required"] > 0:
        return True, f"Charged (less than {loc['notice_hours_required']} hours notice)"
    t = term_for(con, d)
    used = con.execute("""
        SELECT COUNT(*) FROM lessons
        WHERE student_id = ? AND status = 'absent' AND lesson_date >= ? AND lesson_date < ?
          AND (notice_given = 1 OR ? = 0)""",
        (student_id, t["start_date"], iso(d), loc["notice_hours_required"])).fetchone()[0]
    if used < loc["free_absences_per_term"]:
        return False, f"Free (notice given, {used + 1} of {loc['free_absences_per_term']} this term)"
    return True, "Charged (over free limit)"


def set_teacher_sick(con, d, sick=True):
    """Mark a day as teacher sick (every lesson cancelled, none charged), or undo it.
    Undoing removes only the cancellations, so the day can be recorded normally."""
    d = iso(d)
    if sick:
        con.execute("INSERT OR REPLACE INTO days_off VALUES (?, 'teacher_sick')", (d,))
        for slot in slots_on(con, d):
            owing = amount_overdue(con, slot["student_id"], d) > 0
            save_lesson(con, slot, d, "teacher_cancelled", note="Teacher sick",
                        payment_outstanding=owing)
    else:
        con.execute("DELETE FROM days_off WHERE day = ? AND reason = 'teacher_sick'", (d,))
        con.execute("DELETE FROM lessons WHERE lesson_date = ? AND status = 'teacher_cancelled'", (d,))


def unrecorded_days(con, before, since=None):
    """Teaching days before a date with lessons not yet recorded:
    a list of (date, number of students missing)."""
    first = since or con.execute("SELECT MIN(start_date) FROM terms").fetchone()[0]
    d, end = date.fromisoformat(iso(first)), date.fromisoformat(iso(before))
    recorded = {}
    for r in con.execute("SELECT lesson_date, student_id FROM lessons WHERE lesson_date >= ?",
                         (iso(first),)):
        recorded.setdefault(r[0], set()).add(r[1])
    out = []
    while d < end:
        if term_for(con, d) and is_day_off(con, d) != "public_holiday":
            missing = [s for s in slots_on(con, d)
                       if s["student_id"] not in recorded.get(d.isoformat(), set())]
            if missing:
                out.append((d, len(missing)))
        d += timedelta(days=1)
    return out


def lesson_history(con, student_id, year=None, term=None):
    """A student's recorded lessons, newest first, with whether each was charged."""
    sql = """SELECT lc.lesson_id, lc.lesson_date, lc.year, lc.term, lc.start_time, lc.minutes,
                    lc.price, lc.status, lc.notice_given, lc.note, lc.payment_outstanding,
                    lc.is_charged, lc.absence_outcome, l.recorded_at
             FROM lesson_charges lc JOIN lessons l USING (lesson_id)
             WHERE lc.student_id = ?"""
    args = [student_id]
    if year is not None:
        sql += " AND lc.year = ?"
        args.append(year)
    if term is not None:
        sql += " AND lc.term = ?"
        args.append(term)
    return con.execute(sql + " ORDER BY lc.lesson_date DESC", args).fetchall()


# ---------------------------------------------------------------- Payments screen
def invoices_as_at(con, on_date, unpaid_only=False, search=None):
    """Invoices issued by on_date, with what had been paid by then.
    Unpaid first, most overdue first. days_past_due is negative before the due date."""
    d = iso(on_date)
    sql = """
        WITH paid AS (
            SELECT invoice_id, SUM(amount) AS paid, MAX(payment_date) AS last_paid
            FROM payments WHERE payment_date <= ? GROUP BY invoice_id)
        SELECT i.*, s.first_name || ' ' || s.last_name AS student_name, s.location_id,
               s.payment_type, s.end_date,
               COALESCE(p.paid, 0)                                   AS paid,
               ROUND(i.amount - COALESCE(p.paid, 0), 2)              AS balance,
               p.last_paid,
               CAST(julianday(?) - julianday(i.due_date) AS INTEGER) AS days_past_due
        FROM invoices i
        JOIN students s ON s.student_id = i.student_id
        LEFT JOIN paid p ON p.invoice_id = i.invoice_id
        WHERE i.issue_date <= ?"""
    args = [d, d, d]
    if unpaid_only:
        sql += " AND i.amount - COALESCE(p.paid, 0) > 0.005"
    if search:
        sql += " AND (s.first_name || ' ' || s.last_name LIKE ? OR i.invoice_id LIKE ?)"
        args += [f"%{search}%", f"%{search}%"]
    sql += """ ORDER BY (i.amount - COALESCE(p.paid, 0) > 0.005) DESC,
                        CASE WHEN i.amount - COALESCE(p.paid, 0) > 0.005 THEN i.due_date END,
                        i.issue_date DESC, s.last_name"""
    return con.execute(sql, args).fetchall()


def payments_for_invoice(con, invoice_id):
    return con.execute("SELECT * FROM payments WHERE invoice_id = ? ORDER BY payment_date, payment_id",
                       (invoice_id,)).fetchall()


def add_payment(con, invoice_id, payment_date, amount, method):
    """Record a payment after checking it makes sense. Raises ValueError if not."""
    inv = con.execute("SELECT * FROM invoice_status WHERE invoice_id = ?", (invoice_id,)).fetchone()
    if not inv:
        raise ValueError(f"No invoice {invoice_id}")
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        raise ValueError("Amount must be a number, e.g. 52.50")
    if amount <= 0:
        raise ValueError("Amount must be more than $0.")
    if amount > inv["balance"] + 0.005:
        raise ValueError(f"That's more than the ${inv['balance']:,.2f} still owing on this invoice.")
    d = iso(payment_date)
    if d < inv["issue_date"]:
        raise ValueError(f"The payment date can't be before the invoice was issued ({inv['issue_date']}).")
    loc = con.execute("SELECT location_id FROM students WHERE student_id = ?",
                      (inv["student_id"],)).fetchone()[0]
    if method not in allowed_payment_types(con, loc):
        raise ValueError("This student's location only takes bank transfer.")
    record_payment(con, invoice_id, d, amount, method)


def delete_payment(con, payment_id):
    """Remove a payment entered by mistake."""
    con.execute("DELETE FROM payments WHERE payment_id = ?", (payment_id,))


def money_summary(con, on_date):
    """Totals for the top of the Payments screen."""
    rows = invoices_as_at(con, on_date, unpaid_only=True)
    owed = sum(r["balance"] for r in rows)
    overdue = sum(r["balance"] for r in rows if r["days_past_due"] > 0)
    return {"invoices": len(rows), "owed": round(owed, 2), "overdue": round(overdue, 2),
            "late_students": len(late_payers(con, on_date))}



# ---------------------------------------------------------------- Settings: locations
def get_location(con, location_id):
    return con.execute("SELECT * FROM locations WHERE location_id = ?", (location_id,)).fetchone()


def location_rules_on(con, location_id, d):
    """The missed-lesson rule a location had on a date."""
    return con.execute("""SELECT * FROM location_rules WHERE location_id = ? AND valid_from <= ?
                          ORDER BY valid_from DESC LIMIT 1""", (location_id, iso(d))).fetchone()


def rule_history(con, location_id):
    return con.execute("SELECT * FROM location_rules WHERE location_id = ? ORDER BY valid_from",
                       (location_id,)).fetchall()


def students_at_location(con, location_id, current_only=False):
    sql = "SELECT COUNT(*) FROM students WHERE location_id = ?"
    if current_only:
        sql += " AND end_date IS NULL"
    return con.execute(sql, (location_id,)).fetchone()[0]


def _check_rules(free_absences, notice_hours):
    if free_absences is not None and (not isinstance(free_absences, int) or free_absences < 0):
        raise ValueError("Free missed lessons must be a whole number, 0 or more (or no limit).")
    if not isinstance(notice_hours, int) or not 0 <= notice_hours <= 168:
        raise ValueError("Notice must be a whole number of hours between 0 and 168 (one week).")


def make_location_id(con, name):
    """A short code from the name's initials: 'Chatswood Music Centre' -> 'CMC'."""
    words = [w for w in name.replace("'", "").split() if w[0].isalnum()]
    base = "".join(w[0] for w in words).upper()[:6] or "LOC"
    code, n = base, 2
    while get_location(con, code):
        code, n = f"{base}{n}", n + 1
    return code


def add_location(con, name, hourly_rate, free_absences, notice_hours, cash_allowed, code=None):
    """Add a teaching location. Its rules apply to all its lessons."""
    name = (name or "").strip()
    if not name:
        raise ValueError("The location needs a name.")
    if con.execute("SELECT 1 FROM locations WHERE lower(name) = lower(?)", (name,)).fetchone():
        raise ValueError(f"There is already a location called {name}.")
    if float(hourly_rate) <= 0:
        raise ValueError("The hourly rate must be more than $0.")
    _check_rules(free_absences, notice_hours)
    code = (code or "").strip().upper() or make_location_id(con, name)
    if not code.isalnum() or len(code) > 8:
        raise ValueError("The short code must be up to 8 letters or numbers, e.g. CMC.")
    if get_location(con, code):
        raise ValueError(f"The code {code} is already used by another location.")
    con.execute("INSERT INTO locations VALUES (?,?,?,?,?,?)",
                (code, name, float(hourly_rate), free_absences, notice_hours, int(bool(cash_allowed))))
    con.execute("INSERT INTO location_rules VALUES (?,?,?,?)",
                (code, RULES_START, free_absences, notice_hours))
    return code


def update_location(con, location_id, name, hourly_rate, cash_allowed, apply_rate_to_students=False):
    """Change a location's name, rate or cash setting. A new rate is used for new
    students, and for current students too if apply_rate_to_students is True.
    Lessons already recorded keep the price they had."""
    name = (name or "").strip()
    if not name:
        raise ValueError("The location needs a name.")
    if con.execute("SELECT 1 FROM locations WHERE lower(name) = lower(?) AND location_id <> ?",
                   (name, location_id)).fetchone():
        raise ValueError(f"There is already a location called {name}.")
    if float(hourly_rate) <= 0:
        raise ValueError("The hourly rate must be more than $0.")
    if not cash_allowed:
        n = con.execute("SELECT COUNT(*) FROM students WHERE location_id = ? AND payment_type = 'Cash' "
                        "AND end_date IS NULL", (location_id,)).fetchone()[0]
        if n:
            raise ValueError(f"{n} current student(s) here pay cash. Change their payment type to "
                             "bank transfer first.")
    con.execute("UPDATE locations SET name = ?, hourly_rate = ?, cash_allowed = ? WHERE location_id = ?",
                (name, float(hourly_rate), int(bool(cash_allowed)), location_id))
    if apply_rate_to_students:
        con.execute("UPDATE students SET rate_per_hour = ? WHERE location_id = ? AND end_date IS NULL",
                    (float(hourly_rate), location_id))


def set_location_rules(con, location_id, free_absences, notice_hours, from_date):
    """Change a location's missed-lesson rules from a date onwards. Lessons
    before that date are still charged under the rule they had."""
    _check_rules(free_absences, notice_hours)
    d = iso(from_date)
    con.execute("INSERT OR REPLACE INTO location_rules VALUES (?,?,?,?)",
                (location_id, d, free_absences, notice_hours))
    # keep the location's 'current rule' columns in step with the rule in force today
    now = location_rules_on(con, location_id, date.today())
    con.execute("UPDATE locations SET free_absences_per_term = ?, notice_hours_required = ? "
                "WHERE location_id = ?",
                (now["free_absences_per_term"], now["notice_hours_required"], location_id))


def delete_location(con, location_id):
    """Delete a location that no student has ever used."""
    n = students_at_location(con, location_id)
    if n:
        raise ValueError(f"{n} student(s) have lessons at this location, so it can't be deleted. "
                         "You can rename it instead.")
    con.execute("DELETE FROM location_rules WHERE location_id = ?", (location_id,))
    con.execute("DELETE FROM locations WHERE location_id = ?", (location_id,))


# ---------------------------------------------------------------- Settings: grades
def list_grades(con):
    """Grades in display order, with how many students are at each."""
    return con.execute("""SELECT g.name, g.sort_order,
                                 (SELECT COUNT(*) FROM students s WHERE s.cello_grade = g.name) AS students
                          FROM grades g ORDER BY g.sort_order""").fetchall()


def grade_names(con):
    return [g["name"] for g in list_grades(con)]


def _clean_grade(con, name, ignore=None):
    name = (name or "").strip()
    if not name:
        raise ValueError("The grade needs a name.")
    clash = con.execute("SELECT name FROM grades WHERE lower(name) = lower(?)", (name,)).fetchone()
    if clash and clash["name"] != ignore:
        raise ValueError(f"There is already a grade called {clash['name']}.")
    return name


def add_grade(con, name, after=None):
    """Add a grade at the end of the list, or just after another grade."""
    name = _clean_grade(con, name)
    if after:
        pos = con.execute("SELECT sort_order FROM grades WHERE name = ?", (after,)).fetchone()[0] + 1
        con.execute("UPDATE grades SET sort_order = sort_order + 1 WHERE sort_order >= ?", (pos,))
    else:
        pos = (con.execute("SELECT MAX(sort_order) FROM grades").fetchone()[0] or 0) + 1
    con.execute("INSERT INTO grades VALUES (?, ?)", (name, pos))
    return name


def rename_grade(con, old, new):
    """Rename a grade; students at that grade are updated too."""
    new = _clean_grade(con, new, ignore=old)
    con.execute("UPDATE grades SET name = ? WHERE name = ?", (new, old))
    con.execute("UPDATE students SET cello_grade = ? WHERE cello_grade = ?", (new, old))
    return new


def delete_grade(con, name):
    n = con.execute("SELECT COUNT(*) FROM students WHERE cello_grade = ?", (name,)).fetchone()[0]
    if n:
        raise ValueError(f"{n} student(s) are at {name}. Move them to another grade first.")
    con.execute("DELETE FROM grades WHERE name = ?", (name,))


def move_grade(con, name, step):
    """Move a grade up (step=-1) or down (step=1) the list."""
    names = grade_names(con)
    i = names.index(name)
    j = i + step
    if not 0 <= j < len(names):
        return
    names[i], names[j] = names[j], names[i]
    con.executemany("UPDATE grades SET sort_order = ? WHERE name = ?",
                    [(k, n) for k, n in enumerate(names, 1)])
