"""
Integration tests: check that the parts of the project work together.

  generate_fake_data.py -> studio.db -> export_data.py -> CSV files
  studio.db -> reports.sql
  studio_db.py functions -> tables -> views (charges, invoices, balances)

Run from the project folder:  python3 -m unittest tests.test_integration -v
These are slower than the unit tests (they build the whole data set), about 10 seconds.
"""

import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from helpers import PROJECT, build_project, read_sql_statements, run_script

import reference_data
import studio_db as db

EXPECTED_FILES = {
    "data/lesson_records.csv": ["lesson_id", "lesson_date", "student_id", "status", "notice_given",
                                "note", "payment_outstanding", "is_charged", "amount_charged"],
    "data/invoices.csv": ["invoice_id", "student_id", "due_date", "amount", "paid", "balance", "status"],
    "data/payments.csv": ["payment_id", "invoice_id", "payment_date", "amount", "method"],
    "powerbi/fact_lessons.csv": ["lesson_id", "student_id", "location_id", "lesson_date",
                                 "term_label", "absence_reason", "amount_charged"],
    "powerbi/fact_invoices.csv": ["invoice_id", "amount", "paid", "balance", "days_to_pay"],
    "powerbi/fact_payments.csv": ["payment_id", "amount", "method"],
    "powerbi/dim_students.csv": ["student_id", "student_name", "age_group", "payment_type",
                                 "enrolment_status"],
    "powerbi/dim_locations.csv": ["location_id", "location_name", "hourly_rate", "cash_allowed"],
    "powerbi/dim_date.csv": ["date", "term_label", "is_term_day", "season", "day_off"],
}


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    return rows[0], rows[1:]


class GenerateAndExportTests(unittest.TestCase):
    """Build the whole project once into a temporary folder, then check it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        cls.db_path = build_project(cls.folder)
        cls.con = sqlite3.connect(cls.db_path)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    def count(self, table):
        return self.con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_every_table_has_data(self):
        self.assertEqual(self.count("students"), 50)
        self.assertEqual(self.count("locations"), 3)
        self.assertEqual(self.count("terms"), 8)
        for table in ("timetable", "lessons", "invoices", "payments", "days_off"):
            self.assertGreater(self.count(table), 0, table)

    def test_every_export_file_exists_with_its_columns(self):
        for name, must_have in EXPECTED_FILES.items():
            with self.subTest(file=name):
                path = self.folder / name
                self.assertTrue(path.exists(), f"{name} was not created")
                header, rows = read_csv(path)
                for column in must_have:
                    self.assertIn(column, header)
                self.assertGreater(len(rows), 0)

    def test_export_row_counts_match_the_database(self):
        pairs = [("data/lesson_records.csv", "lessons"), ("data/invoices.csv", "invoices"),
                 ("data/payments.csv", "payments"), ("powerbi/fact_lessons.csv", "lessons"),
                 ("powerbi/dim_students.csv", "students"), ("powerbi/dim_locations.csv", "locations")]
        for name, table in pairs:
            with self.subTest(file=name):
                self.assertEqual(len(read_csv(self.folder / name)[1]), self.count(table))

    def test_export_totals_match_the_database(self):
        header, rows = read_csv(self.folder / "powerbi/fact_lessons.csv")
        i = header.index("amount_charged")
        from_csv = round(sum(float(r[i]) for r in rows), 2)
        from_db = self.con.execute("SELECT ROUND(SUM(price * is_charged), 2) "
                                   "FROM lesson_charges").fetchone()[0]
        self.assertAlmostEqual(from_csv, from_db, places=2)

    def test_dim_date_covers_both_years(self):
        header, rows = read_csv(self.folder / "powerbi/dim_date.csv")
        self.assertEqual(len(rows), 730)
        self.assertEqual((rows[0][0], rows[-1][0]), ("2025-01-01", "2026-12-31"))

    def test_every_report_runs(self):
        for i, sql in enumerate(read_sql_statements(PROJECT / "reports.sql"), 1):
            with self.subTest(report=i):
                cur = self.con.execute(sql)
                cur.fetchall()
                self.assertTrue(cur.description, f"report {i} returned no columns")

    def test_generator_gives_the_same_data_every_time(self):
        with tempfile.TemporaryDirectory() as other:
            again = sqlite3.connect(build_project(other, export=False))
            try:
                for table in ("students", "timetable", "lessons", "invoices", "payments"):
                    with self.subTest(table=table):
                        a = self.con.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                        b = again.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                        self.assertEqual(a, b)
            finally:
                again.close()

    def test_export_can_run_twice(self):
        run_script("export_data.py", self.folder)          # overwrites cleanly, no error
        self.assertEqual(len(read_csv(self.folder / "data/lesson_records.csv")[1]),
                         self.count("lessons"))


class DataLayerFlowTests(unittest.TestCase):
    """A full day's work through studio_db.py, checking the views add up."""

    def setUp(self):
        self.con = db.connect(":memory:")
        db.create_schema(self.con)
        reference_data.load_into(self.con)

    def tearDown(self):
        self.con.close()

    def test_lessons_flow_through_to_balances(self):
        sid = db.add_student(self.con, "Ivy", "Test", "2014-03-01", "AMEB Grade 2", "WR",
                             "Bank transfer", "Monthly", "2026-02-02")
        db.add_slot(self.con, sid, 3, "16:00", 30, "2026-02-02")         # Thursdays, $26
        lessons = [("2026-02-05", "attended", False), ("2026-02-12", "absent", True),
                   ("2026-02-19", "absent", True), ("2026-02-26", "absent", True)]
        for day, status, notice in lessons:
            slot = db.slots_on(self.con, day)[0]
            db.record_lesson(self.con, slot, day, status, notice_given=notice, note="Sick",
                             recorded_at=f"{day}T16:30")
        charged = [r["is_charged"] for r in self.con.execute(
            "SELECT is_charged FROM lesson_charges ORDER BY lesson_date")]
        self.assertEqual(charged, [1, 0, 0, 1])          # 3rd notified absence is charged

        db.create_invoice(self.con, "INV-1", sid, "2026-02-28", "2026-03-14", "2026-02", 52, "Feb")
        db.record_payment(self.con, "INV-1", "2026-03-10", 20, "Bank transfer")
        inv = self.con.execute("SELECT * FROM invoice_status").fetchone()
        self.assertEqual((inv["paid"], inv["balance"], inv["status"]), (20, 32, "Unpaid"))
        bal = self.con.execute("SELECT * FROM student_balances").fetchone()
        self.assertEqual(bal["balance_owing"], 32)
        self.assertEqual(db.late_payers(self.con, "2026-03-28"), [])          # 14 days: not yet
        self.assertEqual(len(db.late_payers(self.con, "2026-03-29")), 1)      # 15 days: late

    def test_schema_can_be_applied_twice(self):
        db.create_schema(self.con)
        reference_data.load_into(self.con)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM locations").fetchone()[0], 3)

    def test_old_database_is_upgraded(self):
        old = sqlite3.connect(":memory:")
        old.execute("CREATE TABLE locations (location_id TEXT PRIMARY KEY, name TEXT NOT NULL "
                    "UNIQUE, hourly_rate REAL NOT NULL, free_absences_per_term INTEGER, "
                    "notice_hours_required INTEGER NOT NULL DEFAULT 0)")
        old.execute("INSERT INTO locations VALUES ('PLC', 'Pymble Ladies'' College', 105, 2, 2)")
        old.row_factory = sqlite3.Row
        db.create_schema(old)
        reference_data.load_into(old)
        self.assertEqual(db.allowed_payment_types(old, "PLC"), ["Bank transfer"])
        rule = db.location_rules_on(old, "PLC", "2026-01-01")                  # dated rules added
        self.assertEqual((rule["free_absences_per_term"], rule["notice_hours_required"]), (2, 2))
        self.assertIn("For leisure", db.grade_names(old))                       # grade list added
        old.close()


if __name__ == "__main__":
    unittest.main()
