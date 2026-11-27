"""
Data quality tests: check that the generated data obeys every studio rule.

The data is generated fresh into a temporary folder, then checked. Each test
works its answer out independently in Python, not by trusting the SQL views,
so a mistake in a view is caught too.

Run from the project folder:  python3 -m unittest tests.test_data_quality -v
To check another database instead (for example your real one later):
    STUDIO_CHECK_DB=path/to/studio.db python3 -m unittest tests.test_data_quality
"""

import os
import sqlite3
import tempfile
import unittest
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from helpers import build_project

import reference_data as ref
import studio_db as db

DATA_END = date(2026, 11, 14)
con = None
_tmp = None


def setUpModule():
    global con, _tmp
    if os.environ.get("STUDIO_CHECK_DB"):
        path = os.environ["STUDIO_CHECK_DB"]
    else:
        _tmp = tempfile.TemporaryDirectory()
        path = build_project(_tmp.name, export=False)
    con = db.connect(path)


def tearDownModule():
    con.close()
    if _tmp:
        _tmp.cleanup()


def rows(sql, *args):
    return con.execute(sql, args).fetchall()


def mins(hhmm):
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def dates_overlap(a, b):
    return (a["valid_to"] or "9999") >= b["valid_from"] and (b["valid_to"] or "9999") >= a["valid_from"]


def gap_between(a, b):
    """Minutes between two lessons on the same day (negative = they overlap)."""
    a_end, b_end = mins(a["start_time"]) + a["minutes"], mins(b["start_time"]) + b["minutes"]
    return max(mins(b["start_time"]) - a_end, mins(a["start_time"]) - b_end)


class TimetableQuality(unittest.TestCase):
    def setUp(self):
        self.slots = rows("SELECT t.*, s.location_id FROM timetable t JOIN students s USING (student_id)")

    def pairs_same_day(self):
        for i, a in enumerate(self.slots):
            for b in self.slots[i + 1:]:
                if a["weekday"] == b["weekday"] and dates_overlap(a, b):
                    yield a, b

    def test_no_two_slots_overlap(self):
        bad = [(a["student_id"], b["student_id"]) for a, b in self.pairs_same_day()
               if gap_between(a, b) < 0]
        self.assertEqual(bad, [])

    def test_travel_time_between_locations(self):
        bad = [(a["student_id"], a["location_id"], b["student_id"], b["location_id"], gap_between(a, b))
               for a, b in self.pairs_same_day()
               if a["location_id"] != b["location_id"] and gap_between(a, b) < ref.MIN_TRAVEL_MINUTES]
        self.assertEqual(bad, [])

    def test_a_student_has_one_slot_at_a_time(self):
        by_student = defaultdict(list)
        for s in self.slots:
            by_student[s["student_id"]].append(s)
        for sid, slots in by_student.items():
            for i, a in enumerate(slots):
                for b in slots[i + 1:]:
                    self.assertFalse(dates_overlap(a, b), f"{sid} has two slots at once")

    def test_no_actual_lessons_overlap(self):
        by_day = defaultdict(list)
        for lesson in rows("SELECT lesson_date, start_time, minutes FROM lessons"):
            by_day[lesson["lesson_date"]].append(lesson)
        for day, lessons in by_day.items():
            lessons.sort(key=lambda r: r["start_time"])
            for a, b in zip(lessons, lessons[1:]):
                self.assertLessEqual(mins(a["start_time"]) + a["minutes"], mins(b["start_time"]),
                                     f"overlapping lessons on {day}")


class LessonQuality(unittest.TestCase):
    def test_lessons_only_in_term_time(self):
        bad = rows("""SELECT l.lesson_id FROM lessons l
                      WHERE NOT EXISTS (SELECT 1 FROM terms t
                                        WHERE l.lesson_date BETWEEN t.start_date AND t.end_date)""")
        self.assertEqual(bad, [])

    def test_no_lessons_on_public_holidays(self):
        self.assertEqual(rows("""SELECT lesson_date FROM lessons WHERE lesson_date IN
                                 (SELECT day FROM days_off WHERE reason = 'public_holiday')"""), [])

    def test_teacher_sick_days_cancel_every_lesson(self):
        statuses = rows("""SELECT DISTINCT status, note FROM lessons WHERE lesson_date IN
                           (SELECT day FROM days_off WHERE reason = 'teacher_sick')""")
        self.assertEqual([tuple(r) for r in statuses], [("teacher_cancelled", "Teacher sick")])
        self.assertEqual(rows("""SELECT lesson_id FROM lessons WHERE status = 'teacher_cancelled'
                                 AND lesson_date NOT IN (SELECT day FROM days_off)"""), [])

    def test_lessons_within_enrolment(self):
        bad = rows("""SELECT l.lesson_id FROM lessons l JOIN students s USING (student_id)
                      WHERE l.lesson_date < s.start_date
                         OR (s.end_date IS NOT NULL AND l.lesson_date > s.end_date)""")
        self.assertEqual(bad, [])

    def test_lessons_match_their_timetable_slot(self):
        wrong = [l["lesson_id"] for l in rows(
                     "SELECT l.*, t.weekday, t.start_time AS slot_time, t.minutes AS slot_minutes, "
                     "t.valid_from, t.valid_to FROM lessons l JOIN timetable t USING (slot_id)")
                 if date.fromisoformat(l["lesson_date"]).weekday() != l["weekday"]
                 or (l["start_time"], l["minutes"]) != (l["slot_time"], l["slot_minutes"])
                 or not l["valid_from"] <= l["lesson_date"] <= (l["valid_to"] or "9999")]
        self.assertEqual(wrong, [], f"{len(wrong)} lessons don't match their timetable slot")

    def test_no_lessons_after_data_end(self):
        self.assertLessEqual(rows("SELECT MAX(lesson_date) FROM lessons")[0][0], DATA_END.isoformat())

    def test_prices_match_rate_and_length(self):
        bad = rows("""SELECT l.lesson_id FROM lessons l JOIN students s USING (student_id)
                      WHERE ABS(l.price - s.rate_per_hour * l.minutes / 60.0) > 0.005""")
        self.assertEqual(bad, [])

    def test_notes_fit_the_status(self):
        self.assertEqual(rows("SELECT lesson_id FROM lessons WHERE status = 'absent' AND note IS NULL"), [])
        self.assertEqual(rows("SELECT lesson_id FROM lessons WHERE status = 'attended' AND note IS NOT NULL"), [])
        self.assertEqual(rows("SELECT lesson_id FROM lessons WHERE status <> 'absent' AND notice_given = 1"), [])

    def test_again_notes_follow_an_earlier_same_reason_in_the_term(self):
        seen = defaultdict(set)
        for l in rows("""SELECT l.student_id, l.note, t.year, t.term FROM lessons l
                         JOIN terms t ON l.lesson_date BETWEEN t.start_date AND t.end_date
                         WHERE l.status = 'absent' ORDER BY l.lesson_date"""):
            key, reason = (l["student_id"], l["year"], l["term"]), l["note"].replace(" again", "")
            if l["note"].endswith(" again"):
                self.assertIn(reason, seen[key], f"'{l['note']}' with no earlier '{reason}'")
            seen[key].add(reason)

    def test_missed_lesson_rule(self):
        """Work out every lesson's charge independently and compare with lesson_charges."""
        locs = {r["location_id"]: r for r in rows("SELECT * FROM locations")}
        excused = Counter()
        charged_by_view = {r["lesson_id"]: r["is_charged"]
                           for r in rows("SELECT lesson_id, is_charged FROM lesson_charges")}
        for l in rows("""SELECT l.*, s.location_id, t.year, t.term FROM lessons l
                         JOIN students s USING (student_id)
                         JOIN terms t ON l.lesson_date BETWEEN t.start_date AND t.end_date
                         ORDER BY l.lesson_date"""):
            loc = locs[l["location_id"]]
            if l["status"] == "teacher_cancelled":
                expected = 0
            elif l["status"] == "attended":
                expected = 1
            elif loc["free_absences_per_term"] is None:
                expected = 0
            elif l["notice_given"] or loc["notice_hours_required"] == 0:
                excused[(l["student_id"], l["year"], l["term"])] += 1
                expected = 0 if excused[(l["student_id"], l["year"], l["term"])] <= loc["free_absences_per_term"] else 1
            else:
                expected = 1
            self.assertEqual(charged_by_view[l["lesson_id"]], expected, f"lesson {l['lesson_id']}")


class StudentQuality(unittest.TestCase):
    def test_fifty_students(self):
        self.assertEqual(rows("SELECT COUNT(*) FROM students")[0][0], 50)

    def test_at_most_fifty_enrolled_in_any_term(self):
        for r in rows("""SELECT year, term, COUNT(DISTINCT student_id) AS n FROM lesson_charges
                         GROUP BY year, term"""):
            self.assertLessEqual(r["n"], 50, f"{r['year']} T{r['term']}")

    def test_sensible_ages_and_dates(self):
        for s in rows("SELECT * FROM students"):
            with self.subTest(student=s["student_id"]):
                age = db.age_on(s["date_of_birth"], s["start_date"])
                self.assertTrue(5 <= age <= 70, f"age {age}")
                if s["end_date"]:
                    self.assertGreaterEqual(s["end_date"], s["start_date"])

    def test_values_come_from_the_allowed_lists(self):
        for s in rows("SELECT * FROM students"):
            with self.subTest(student=s["student_id"]):
                self.assertIn(s["cello_grade"], ref.GRADES)
                self.assertIn(s["payment_schedule"], ref.PAYMENT_SCHEDULES)

    def test_no_cash_at_plc_or_west_ryde(self):
        bad = rows("""SELECT s.student_id FROM students s JOIN locations l USING (location_id)
                      WHERE s.payment_type = 'Cash' AND l.cash_allowed = 0""")
        self.assertEqual(bad, [])
        bad = rows("""SELECT p.payment_id FROM payments p JOIN students s USING (student_id)
                      JOIN locations l USING (location_id)
                      WHERE p.method = 'Cash' AND l.cash_allowed = 0""")
        self.assertEqual(bad, [])

    def test_leavers_have_no_open_timetable_slot(self):
        bad = rows("""SELECT t.slot_id FROM timetable t JOIN students s USING (student_id)
                      WHERE s.end_date IS NOT NULL AND (t.valid_to IS NULL OR t.valid_to > s.end_date)""")
        self.assertEqual(bad, [])


class MoneyQuality(unittest.TestCase):
    def test_no_invoice_overpaid(self):
        self.assertEqual(rows("SELECT invoice_id FROM invoice_status WHERE balance < -0.005"), [])

    def test_payments_after_issue_and_within_data(self):
        bad = rows("""SELECT p.payment_id FROM payments p JOIN invoices i USING (invoice_id)
                      WHERE p.payment_date < i.issue_date OR p.payment_date > ?""", DATA_END.isoformat())
        self.assertEqual(bad, [])

    def test_due_date_never_before_issue(self):
        self.assertEqual(rows("SELECT invoice_id FROM invoices WHERE due_date < issue_date"), [])

    def test_payment_outstanding_flag_matches_invoices(self):
        """The tick on each lesson must agree with what was overdue that day."""
        wrong = [l["lesson_id"] for l in rows("SELECT * FROM lessons")
                 if bool(l["payment_outstanding"]) != (db.amount_overdue(con, l["student_id"], l["lesson_date"]) > 0)]
        self.assertEqual(wrong, [])

    def test_no_active_student_more_than_two_weeks_late(self):
        """Families more than 14 days late are discontinued, so no one still
        enrolled is ever on the late list. Checked every day of the data."""
        d, problems = date(2025, 2, 1), []
        while d <= DATA_END:
            for r in db.late_payers(con, d):
                if not r["end_date"] or r["end_date"] >= d.isoformat():
                    problems.append((d.isoformat(), r["student_name"], r["days_late"]))
            d += timedelta(days=1)
        self.assertEqual(problems, [])

    def test_discontinued_students_were_more_than_two_weeks_late(self):
        for s in rows("SELECT * FROM students WHERE notes LIKE 'Discontinued%'"):
            with self.subTest(student=s["student_id"]):
                stop_day = date.fromisoformat(s["end_date"]) + timedelta(days=1)
                late = [r["student_id"] for r in db.late_payers(con, stop_day)]
                self.assertIn(s["student_id"], late)
                earlier = [r["student_id"] for r in db.late_payers(con, stop_day - timedelta(days=1))]
                self.assertNotIn(s["student_id"], earlier, "discontinued later than needed")


if __name__ == "__main__":
    unittest.main()
