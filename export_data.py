"""
export_data.py - export studio.db to CSV files.

  data/lesson_records.csv   flat file: one row per lesson with student details
                            (the same idea as the old fake_students.csv)
  data/invoices.csv         every invoice with amount paid and balance
  data/payments.csv         every payment received
  powerbi/*.csv             star schema for Power BI

Run after generate_fake_data.py (or any time the app has added data):
    python3 export_data.py
"""

import csv
import os
import sqlite3
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
# Tests set these to read a temporary database and write to a temporary folder
DB_PATH = Path(os.environ.get("STUDIO_DB", HERE / "studio.db"))
OUT = Path(os.environ.get("STUDIO_EXPORT_DIR", HERE))
con = sqlite3.connect(DB_PATH)
(OUT / "data").mkdir(parents=True, exist_ok=True)
(OUT / "powerbi").mkdir(parents=True, exist_ok=True)


def export(path, sql):
    cur = con.execute(sql)
    with open(OUT / path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([c[0] for c in cur.description])
        w.writerows(cur)


AGE = ("CAST((julianday({d}) - julianday(s.date_of_birth)) / 365.25 AS INTEGER)")

# ------------------------------------------------------------ flat files
export("data/lesson_records.csv", f"""
    SELECT lc.lesson_id, lc.lesson_date, lc.start_time, lc.year, lc.term,
           s.student_id, s.first_name, s.last_name,
           {AGE.format(d='lc.lesson_date')} AS age_at_lesson,
           s.cello_grade, loc.name AS location, s.rate_per_hour,
           lc.minutes, lc.price, s.payment_type, s.payment_schedule,
           lc.status, lc.notice_given, COALESCE(lc.note, '') AS note,
           lc.payment_outstanding, lc.is_charged,
           ROUND(lc.price * lc.is_charged, 2) AS amount_charged,
           COALESCE(lc.absence_outcome, '') AS absence_outcome
    FROM lesson_charges lc
    JOIN students  s   ON s.student_id = lc.student_id
    JOIN locations loc ON loc.location_id = s.location_id
    ORDER BY lc.lesson_date, lc.start_time""")

export("data/invoices.csv", "SELECT * FROM invoice_status ORDER BY issue_date, invoice_id")
export("data/payments.csv", "SELECT * FROM payments ORDER BY payment_date, payment_id")

# ------------------------------------------------------------ Power BI star schema
export("powerbi/fact_lessons.csv", """
    SELECT lesson_id, student_id, location_id, lesson_date, start_time, year, term,
           year || ' T' || term AS term_label, minutes, price, status, notice_given,
           COALESCE(note, '') AS note,
           CASE WHEN note IS NULL THEN ''
                ELSE REPLACE(note, ' again', '') END AS absence_reason,
           payment_outstanding, is_charged,
           ROUND(price * is_charged, 2) AS amount_charged,
           COALESCE(absence_outcome, '') AS absence_outcome
    FROM lesson_charges""")

export("powerbi/fact_invoices.csv", """
    SELECT invoice_id, student_id, issue_date, due_date, period, amount, paid, balance,
           last_payment_date, status,
           CAST(julianday(COALESCE(last_payment_date, '2026-11-14')) - julianday(issue_date)
                AS INTEGER) AS days_to_pay
    FROM invoice_status""")

export("powerbi/fact_payments.csv", "SELECT * FROM payments")

export("powerbi/dim_students.csv", f"""
    SELECT s.student_id, s.first_name || ' ' || s.last_name AS student_name,
           s.date_of_birth, {AGE.format(d="'2026-11-14'")} AS age_now,
           CASE WHEN {AGE.format(d="'2026-11-14'")} >= 18 THEN 'Adult'
                WHEN {AGE.format(d="'2026-11-14'")} >= 13 THEN 'Teen (13-17)'
                ELSE 'Child (under 13)' END AS age_group,
           s.cello_grade, s.location_id, s.rate_per_hour, s.payment_type,
           s.payment_schedule, s.start_date, COALESCE(s.end_date, '') AS end_date,
           CASE WHEN s.end_date IS NULL THEN 'Active' ELSE 'Left' END AS enrolment_status,
           COALESCE(s.notes, '') AS notes
    FROM students s""")

export("powerbi/dim_locations.csv", """
    SELECT location_id, name AS location_name, hourly_rate,
           COALESCE(free_absences_per_term, '') AS free_absences_per_term,
           notice_hours_required, cash_allowed
    FROM locations""")

terms = con.execute("SELECT year, term, start_date, end_date FROM terms").fetchall()
off = dict(con.execute("SELECT day, reason FROM days_off").fetchall())
with open(OUT / "powerbi/dim_date.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["date", "year", "month", "month_name", "quarter", "weekday", "weekday_no",
                "term", "term_label", "is_term_day", "season", "day_off"])
    d = date(2025, 1, 1)
    while d <= date(2026, 12, 31):
        t = next((tt for y, tt, s, e in terms if s <= d.isoformat() <= e), None)
        season = {12: "Summer", 1: "Summer", 2: "Summer", 3: "Autumn", 4: "Autumn",
                  5: "Autumn", 6: "Winter", 7: "Winter", 8: "Winter"}.get(d.month, "Spring")
        w.writerow([d.isoformat(), d.year, d.month, d.strftime("%b"), (d.month - 1) // 3 + 1,
                    d.strftime("%a"), d.isoweekday(), t or "",
                    f"{d.year} T{t}" if t else "Holidays", 1 if t else 0, season,
                    off.get(d.isoformat(), "")])
        d += timedelta(days=1)

for folder in ("data", "powerbi"):
    for f in sorted((OUT / folder).glob("*.csv")):
        print(f"{folder}/{f.name}: {sum(1 for _ in open(f)) - 1} rows")
