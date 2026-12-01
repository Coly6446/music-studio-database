"""
Tests for studio_db.py (the app's data layer).

Run from the project folder:  python3 -m unittest discover tests -v
Each test uses a fresh database in memory, so studio.db is never touched.
"""

import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import reference_data
import studio_db as db


def new_db():
    con = db.connect(":memory:")
    db.create_schema(con)
    reference_data.load_into(con)
    return con


def enrol(con, first="Test", last="Student", loc="PLC", start="2026-02-02"):
    return db.add_student(con, first, last, "2012-05-01", "AMEB Grade 2", loc,
                          "Bank transfer", "Termly", start)


class StudentTests(unittest.TestCase):
    def setUp(self):
        self.con = new_db()

    def tearDown(self):
        self.con.close()

    def test_add_student_uses_location_rate(self):
        sid = enrol(self.con, loc="WR")
        self.assertEqual(sid, "S001")
        self.assertEqual(db.get_student(self.con, sid)["rate_per_hour"], 52)

    def test_ids_count_up(self):
        enrol(self.con)
        self.assertEqual(enrol(self.con, first="Second"), "S002")

    def test_update_student(self):
        sid = enrol(self.con)
        db.update_student(self.con, sid, cello_grade="AMEB Grade 3", payment_schedule="Monthly")
        s = db.get_student(self.con, sid)
        self.assertEqual((s["cello_grade"], s["payment_schedule"]), ("AMEB Grade 3", "Monthly"))

    def test_update_rejects_unknown_column(self):
        sid = enrol(self.con)
        with self.assertRaises(ValueError):
            db.update_student(self.con, sid, end_date="2026-01-01")   # must use end_enrolment

    def test_database_rejects_card_payment(self):
        with self.assertRaises(Exception):
            db.add_student(self.con, "A", "B", "2012-01-01", "Beginner", "PLC", "Card",
                           "Termly", "2026-02-02")

    def test_age(self):
        self.assertEqual(db.age_on("2012-05-01", "2026-04-30"), 13)
        self.assertEqual(db.age_on("2012-05-01", "2026-05-01"), 14)

    def test_parse_date(self):
        self.assertEqual(str(db.parse_date(" 2026-02-02 ")), "2026-02-02")
        for bad in ("2026-02-30", "2/2/2026", ""):
            with self.assertRaises(ValueError):
                db.parse_date(bad)

    def test_list_students_hides_leavers(self):
        a, b = enrol(self.con), enrol(self.con, first="Leaver")
        db.end_enrolment(self.con, b, "2026-04-02")
        ids = [s["student_id"] for s in db.list_students(self.con, include_left=False)]
        self.assertEqual(ids, [a])


class PaymentRuleTests(unittest.TestCase):
    def setUp(self):
        self.con = new_db()

    def tearDown(self):
        self.con.close()

    def add(self, loc, ptype):
        return db.add_student(self.con, "A", "B", "2012-01-01", "Beginner", loc, ptype,
                              "Termly", "2026-02-02")

    def test_allowed_payment_types(self):
        self.assertEqual(db.allowed_payment_types(self.con, "PLC"), ["Bank transfer"])
        self.assertEqual(db.allowed_payment_types(self.con, "WR"), ["Bank transfer"])
        self.assertEqual(db.allowed_payment_types(self.con, "HOME"), ["Bank transfer", "Cash"])

    def test_cash_blocked_at_plc_and_west_ryde(self):
        for loc in ("PLC", "WR"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.add(loc, "Cash")

    def test_cash_allowed_at_home(self):
        self.assertEqual(self.add("HOME", "Cash"), "S001")

    def test_cannot_move_cash_student_to_plc(self):
        sid = self.add("HOME", "Cash")
        with self.assertRaises(sqlite3.IntegrityError):
            db.update_student(self.con, sid, location_id="PLC")
        db.update_student(self.con, sid, location_id="PLC", payment_type="Bank transfer")


class LatePaymentTests(unittest.TestCase):
    def setUp(self):
        self.con = new_db()
        self.sid = enrol(self.con)
        db.create_invoice(self.con, "INV-1", self.sid, "2026-02-02", "2026-02-16", "2026 T1",
                          900, "Term fees")

    def tearDown(self):
        self.con.close()

    def test_not_overdue_before_due_date(self):
        self.assertEqual(db.overdue_by_student(self.con, "2026-02-16"), [])

    def test_overdue_but_not_late_yet(self):
        rows = db.overdue_by_student(self.con, "2026-03-02")        # 14 days after due
        self.assertEqual((rows[0]["days_late"], rows[0]["amount_overdue"]), (14, 900))
        self.assertEqual(db.late_payers(self.con, "2026-03-02"), [])

    def test_more_than_two_weeks_late(self):
        late = db.late_payers(self.con, "2026-03-03")               # 15 days after due
        self.assertEqual(late[0]["student_id"], self.sid)

    def test_part_payment_reduces_amount(self):
        db.record_payment(self.con, "INV-1", "2026-02-20", 400, "Bank transfer")
        self.assertEqual(db.late_payers(self.con, "2026-03-03")[0]["amount_overdue"], 500)

    def test_paid_in_full_clears_warning(self):
        db.record_payment(self.con, "INV-1", "2026-02-20", 900, "Bank transfer")
        self.assertEqual(db.late_payers(self.con, "2026-03-03"), [])

    def test_payment_after_the_date_does_not_count_yet(self):
        db.record_payment(self.con, "INV-1", "2026-03-10", 900, "Bank transfer")
        self.assertEqual(len(db.late_payers(self.con, "2026-03-03")), 1)


class PaymentsTests(unittest.TestCase):
    """Recording payments against invoices (Payments screen)."""

    def setUp(self):
        self.con = new_db()
        self.plc = enrol(self.con, first="Pia", loc="PLC")
        self.home = db.add_student(self.con, "Hal", "Home", "2012-01-01", "Beginner", "HOME", "Cash",
                                   "Monthly", "2026-02-02")
        db.create_invoice(self.con, "INV-P", self.plc, "2026-02-02", "2026-02-16", "2026 T1", 900, "Term")
        db.create_invoice(self.con, "INV-H", self.home, "2026-02-28", "2026-03-14", "2026-02", 400, "Feb")

    def tearDown(self):
        self.con.close()

    def balance(self, invoice_id):
        return self.con.execute("SELECT balance FROM invoice_status WHERE invoice_id = ?",
                                (invoice_id,)).fetchone()[0]

    def test_part_then_full_payment(self):
        db.add_payment(self.con, "INV-P", "2026-02-10", "300", "Bank transfer")
        self.assertEqual(self.balance("INV-P"), 600)
        db.add_payment(self.con, "INV-P", "2026-02-20", 600, "Bank transfer")
        self.assertEqual(self.balance("INV-P"), 0)

    def test_rejects_bad_payments(self):
        bad = [("INV-P", "2026-02-10", 901, "Bank transfer"),     # more than owing
               ("INV-P", "2026-02-10", 0, "Bank transfer"),       # nothing
               ("INV-P", "2026-02-10", "abc", "Bank transfer"),   # not a number
               ("INV-P", "2026-01-30", 100, "Bank transfer"),     # before the invoice
               ("INV-P", "2026-02-10", 100, "Cash"),              # cash at PLC
               ("INV-X", "2026-02-10", 100, "Bank transfer")]     # no such invoice
        for args in bad:
            with self.subTest(args=args), self.assertRaises(ValueError):
                db.add_payment(self.con, *args)
        self.assertEqual(self.balance("INV-P"), 900)

    def test_cash_fine_at_home(self):
        db.add_payment(self.con, "INV-H", "2026-03-01", 400, "Cash")
        self.assertEqual(self.balance("INV-H"), 0)

    def test_database_blocks_cash_at_plc_directly(self):
        with self.assertRaises(sqlite3.IntegrityError):
            db.record_payment(self.con, "INV-P", "2026-02-10", 100, "Cash")

    def test_delete_payment(self):
        db.add_payment(self.con, "INV-P", "2026-02-10", 300, "Bank transfer")
        pid = db.payments_for_invoice(self.con, "INV-P")[0]["payment_id"]
        db.delete_payment(self.con, pid)
        self.assertEqual(self.balance("INV-P"), 900)

    def test_invoices_as_at(self):
        db.add_payment(self.con, "INV-P", "2026-02-25", 900, "Bank transfer")
        before = {r["invoice_id"]: r for r in db.invoices_as_at(self.con, "2026-02-20")}
        self.assertEqual(list(before), ["INV-P"])                     # INV-H not issued yet
        self.assertEqual((before["INV-P"]["balance"], before["INV-P"]["days_past_due"]), (900, 4))
        after = db.invoices_as_at(self.con, "2026-03-20", unpaid_only=True)
        self.assertEqual([r["invoice_id"] for r in after], ["INV-H"])  # INV-P paid by then
        self.assertEqual([r["invoice_id"] for r in db.invoices_as_at(self.con, "2026-03-20",
                                                                       search="Hal")], ["INV-H"])

    def test_money_summary(self):
        db.add_payment(self.con, "INV-H", "2026-03-01", 100, "Cash")
        m = db.money_summary(self.con, "2026-03-20")
        self.assertEqual((m["invoices"], m["owed"], m["overdue"], m["late_students"]), (2, 1200, 1200, 1))


class LocationSettingsTests(unittest.TestCase):
    """Customisable locations and their dated missed-lesson rules."""

    def setUp(self):
        self.con = new_db()

    def tearDown(self):
        self.con.close()

    def test_new_database_has_starting_locations_and_rules(self):
        self.assertEqual([l["location_id"] for l in db.list_locations(self.con)], ["HOME", "PLC", "WR"])
        self.assertEqual(db.location_rules_on(self.con, "WR", "2026-03-01")["free_absences_per_term"], 2)

    def test_add_location_makes_a_code_and_a_rule(self):
        code = db.add_location(self.con, "Chatswood Music Centre", 85, 1, 24, False)
        self.assertEqual(code, "CMC")
        rule = db.location_rules_on(self.con, "CMC", "2026-03-01")
        self.assertEqual((rule["free_absences_per_term"], rule["notice_hours_required"]), (1, 24))
        self.assertEqual(db.allowed_payment_types(self.con, "CMC"), ["Bank transfer"])
        self.assertEqual(db.add_location(self.con, "Chatswood Mall", 80, None, 0, True), "CM")
        self.assertEqual(db.add_location(self.con, "Castle Mews", 80, None, 0, True), "CM2")

    def test_add_location_checks(self):
        bad = [("", 85, 1, 2, True), ("West Ryde", 85, 1, 2, True), ("New", 0, 1, 2, True),
               ("New", 85, -1, 2, True), ("New", 85, 1, 500, True)]
        for args in bad:
            with self.subTest(args=args), self.assertRaises(ValueError):
                db.add_location(self.con, *args)
        with self.assertRaises(ValueError):
            db.add_location(self.con, "New", 85, 1, 2, True, code="PLC")      # code taken

    def test_rule_change_applies_from_its_date_only(self):
        sid = enrol(self.con, loc="WR")
        db.add_slot(self.con, sid, 0, "16:00", 30, "2026-02-02")
        def miss(d):
            slot = db.slots_on(self.con, d)[0]
            return db.save_lesson(self.con, slot, d, "absent", notice_given=True, note="Sick")
        early = miss("2026-02-02")                     # first notified miss of Term 1
        db.set_location_rules(self.con, "WR", 0, 2, "2026-02-09")   # from 9 Feb: no free misses
        late = miss("2026-02-16")
        charged = dict(self.con.execute("SELECT lesson_id, is_charged FROM lesson_charges").fetchall())
        self.assertEqual((charged[early], charged[late]), (0, 1))
        self.assertEqual(db.charge_preview(self.con, sid, "2026-02-02", "absent", True)[0], False)
        self.assertEqual(db.charge_preview(self.con, sid, "2026-02-23", "absent", True)[0], True)
        self.assertEqual(len(db.rule_history(self.con, "WR")), 2)

    def test_current_rule_columns_follow_todays_rule(self):
        db.set_location_rules(self.con, "PLC", 3, 24, "2020-01-01")
        loc = db.get_location(self.con, "PLC")
        self.assertEqual((loc["free_absences_per_term"], loc["notice_hours_required"]), (3, 24))
        db.set_location_rules(self.con, "PLC", 0, 24, "2099-01-01")   # future change
        self.assertEqual(db.get_location(self.con, "PLC")["free_absences_per_term"], 3)

    def test_rate_change_for_current_students_only_if_asked(self):
        a = enrol(self.con, loc="PLC")
        b = enrol(self.con, first="Left", loc="PLC")
        db.end_enrolment(self.con, b, "2026-04-02")
        db.update_location(self.con, "PLC", "Pymble Ladies' College", 110, False)
        self.assertEqual(db.get_student(self.con, a)["rate_per_hour"], 105)
        db.update_location(self.con, "PLC", "Pymble Ladies' College", 110, False, apply_rate_to_students=True)
        self.assertEqual((db.get_student(self.con, a)["rate_per_hour"],
                          db.get_student(self.con, b)["rate_per_hour"]), (110, 105))

    def test_cannot_stop_cash_while_students_pay_cash(self):
        db.add_student(self.con, "C", "Ash", "2012-01-01", "Beginner", "HOME", "Cash", "Monthly",
                       "2026-02-02")
        with self.assertRaises(ValueError):
            db.update_location(self.con, "HOME", "Home studio", 100, False)

    def test_delete_location_only_if_unused(self):
        enrol(self.con, loc="WR")
        with self.assertRaises(ValueError):
            db.delete_location(self.con, "WR")
        code = db.add_location(self.con, "Temporary", 50, 1, 2, True)
        db.delete_location(self.con, code)
        self.assertIsNone(db.get_location(self.con, code))
        self.assertEqual(db.rule_history(self.con, code), [])


class GradeSettingsTests(unittest.TestCase):
    def setUp(self):
        self.con = new_db()

    def tearDown(self):
        self.con.close()

    def test_default_grades_in_order(self):
        names = db.grade_names(self.con)
        self.assertEqual(names[:3], ["Beginner", "AMEB Preliminary", "AMEB Grade 1"])
        self.assertIn("For leisure", names)
        self.assertIn("AMEB AMusA", names)

    def test_add_at_end_and_after(self):
        db.add_grade(self.con, "Suzuki Book 1", after="Beginner")
        db.add_grade(self.con, "Adult returner")
        names = db.grade_names(self.con)
        self.assertEqual(names[:2], ["Beginner", "Suzuki Book 1"])
        self.assertEqual(names[-1], "Adult returner")
        with self.assertRaises(ValueError):
            db.add_grade(self.con, "suzuki book 1")
        with self.assertRaises(ValueError):
            db.add_grade(self.con, "  ")

    def test_rename_moves_students(self):
        sid = enrol(self.con)                                  # AMEB Grade 2
        db.rename_grade(self.con, "AMEB Grade 2", "Grade 2 (AMEB)")
        self.assertEqual(db.get_student(self.con, sid)["cello_grade"], "Grade 2 (AMEB)")
        self.assertNotIn("AMEB Grade 2", db.grade_names(self.con))

    def test_delete_only_if_unused(self):
        enrol(self.con)
        with self.assertRaises(ValueError):
            db.delete_grade(self.con, "AMEB Grade 2")
        db.delete_grade(self.con, "AMEB FMusA")
        self.assertNotIn("AMEB FMusA", db.grade_names(self.con))

    def test_move(self):
        db.move_grade(self.con, "AMEB Preliminary", -1)
        self.assertEqual(db.grade_names(self.con)[:2], ["AMEB Preliminary", "Beginner"])
        db.move_grade(self.con, "AMEB Preliminary", -1)        # already first: no change
        self.assertEqual(db.grade_names(self.con)[0], "AMEB Preliminary")


class TimetableTests(unittest.TestCase):
    def setUp(self):
        self.con = new_db()
        self.a = enrol(self.con, first="Amy")
        self.b = enrol(self.con, first="Ben")
        db.add_slot(self.con, self.a, 0, "09:00", 45, "2026-02-02")   # Mon 9:00-9:45

    def tearDown(self):
        self.con.close()

    def test_overlap_is_a_clash(self):
        clash = db.find_clash(self.con, 0, "09:30", 30, "2026-02-02")
        self.assertEqual(clash["student_name"], "Amy Student")

    def test_back_to_back_is_fine(self):
        self.assertIsNone(db.find_clash(self.con, 0, "09:45", 30, "2026-02-02"))
        self.assertIsNone(db.find_clash(self.con, 0, "08:30", 30, "2026-02-02"))

    def test_other_day_is_fine(self):
        self.assertIsNone(db.find_clash(self.con, 1, "09:00", 45, "2026-02-02"))

    def test_slot_freed_after_student_leaves(self):
        db.end_enrolment(self.con, self.a, "2026-04-02")
        self.assertIsNone(db.find_clash(self.con, 0, "09:00", 45, "2026-04-20"))
        self.assertIsNotNone(db.find_clash(self.con, 0, "09:00", 45, "2026-03-01"))

    def test_moving_yourself_is_not_a_clash(self):
        self.assertIsNone(db.find_clash(self.con, 0, "09:15", 45, "2026-02-02",
                                        ignore_student=self.a))

    def test_change_slot_keeps_history(self):
        db.change_slot(self.con, self.a, 2, "10:00", 60, "2026-04-22")
        self.assertEqual(db.current_slot(self.con, self.a, "2026-03-02")["weekday"], 0)
        new = db.current_slot(self.con, self.a, "2026-04-22")
        self.assertEqual((new["weekday"], new["start_time"], new["minutes"]), (2, "10:00", 60))
        old = db.current_slot(self.con, self.a, "2026-04-21")
        self.assertEqual(old["valid_to"], "2026-04-21")

    def test_change_slot_before_it_starts_corrects_it(self):
        db.add_slot(self.con, self.b, 3, "16:00", 30, "2026-07-21")
        db.change_slot(self.con, self.b, 4, "17:00", 30, "2026-07-21")
        rows = self.con.execute("SELECT * FROM timetable WHERE student_id = ?", (self.b,)).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["weekday"], 4)

    def test_timetable_on_date(self):
        db.add_slot(self.con, self.b, 0, "08:00", 30, "2026-02-02")
        names = [r["student_name"] for r in db.timetable_on(self.con, "2026-02-09")]
        self.assertEqual(names, ["Ben Student", "Amy Student"])        # sorted by time
        self.assertEqual(db.timetable_on(self.con, "2026-01-01"), [])  # before slots start

    def test_travel_gap_between_locations(self):
        enrol(self.con, first="Wendy", loc="WR")
        # Amy: Mon 9:00-9:45 at PLC. West Ryde needs 60 minutes either side.
        clash = db.find_clash(self.con, 0, "10:30", 30, "2026-02-02", location_id="WR")
        self.assertEqual((clash["reason"], clash["gap"]), ("travel", 45))
        self.assertIsNone(db.find_clash(self.con, 0, "10:45", 30, "2026-02-02", location_id="WR"))
        self.assertIsNone(db.find_clash(self.con, 0, "07:30", 30, "2026-02-02", location_id="WR"))
        self.assertEqual(db.find_clash(self.con, 0, "07:45", 30, "2026-02-02",
                                       location_id="WR")["reason"], "travel")

    def test_same_location_back_to_back_is_fine(self):
        self.assertIsNone(db.find_clash(self.con, 0, "09:45", 30, "2026-02-02", location_id="PLC"))

    def test_overlap_reported_before_travel(self):
        clash = db.find_clash(self.con, 0, "09:30", 30, "2026-02-02", location_id="WR")
        self.assertEqual(clash["reason"], "overlap")

    def test_slots_on_a_day(self):
        self.assertEqual(len(db.slots_on(self.con, "2026-02-09")), 1)   # a Monday
        self.assertEqual(len(db.slots_on(self.con, "2026-02-10")), 0)   # a Tuesday


class TodayTests(unittest.TestCase):
    """The functions behind the Today screen. Term 1 2026 starts Monday 2 Feb."""

    def setUp(self):
        self.con = new_db()
        self.plc = enrol(self.con, first="Pia", loc="PLC")
        self.home = enrol(self.con, first="Hal", loc="HOME")
        db.add_slot(self.con, self.plc, 0, "09:00", 30, "2026-02-02")    # Mondays at PLC
        db.add_slot(self.con, self.home, 0, "17:00", 30, "2026-02-02")   # Mondays at home

    def tearDown(self):
        self.con.close()

    def slot(self, student, d):
        return next(s for s in db.slots_on(self.con, d) if s["student_id"] == student)

    def record(self, student, d, status, notice=False, note=None):
        return db.save_lesson(self.con, self.slot(student, d), d, status, notice, note)

    def test_term_week(self):
        self.assertEqual(db.term_week(self.con, "2026-02-02"), (2026, 1, 1))
        self.assertEqual(db.term_week(self.con, "2026-02-16"), (2026, 1, 3))
        self.assertIsNone(db.term_week(self.con, "2026-01-12"))          # holidays

    def test_next_and_previous_teaching_day(self):
        self.assertEqual(str(db.next_teaching_day(self.con, "2026-02-02")), "2026-02-09")
        self.assertEqual(str(db.next_teaching_day(self.con, "2026-02-09", -1)), "2026-02-02")
        self.assertIsNone(db.next_teaching_day(self.con, "2026-02-02", -1, max_days=30))
        self.assertEqual(str(db.next_teaching_day(self.con, "2026-06-01")), "2026-06-15")  # 8 Jun is a public holiday

    def test_save_then_correct_keeps_one_row(self):
        first = self.record(self.plc, "2026-02-02", "attended")
        again = self.record(self.plc, "2026-02-02", "absent", notice=True, note="Sick")
        self.assertEqual(first, again)
        rows = self.con.execute("SELECT * FROM lessons").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["status"], rows[0]["notice_given"], rows[0]["note"]),
                         ("absent", 1, "Sick"))

    def test_attended_clears_notice_and_note(self):
        self.record(self.plc, "2026-02-02", "absent", notice=True, note="Sick")
        self.record(self.plc, "2026-02-02", "attended", notice=True, note="Sick")
        row = db.lesson_on(self.con, self.plc, "2026-02-02")
        self.assertEqual((row["notice_given"], row["note"]), (0, None))

    def test_delete_lesson(self):
        self.record(self.plc, "2026-02-02", "attended")
        db.delete_lesson(self.con, self.plc, "2026-02-02")
        self.assertIsNone(db.lesson_on(self.con, self.plc, "2026-02-02"))

    def test_again_only_within_the_same_term(self):
        self.assertEqual(db.note_with_again(self.con, self.plc, "2026-02-09", "Sick"), "Sick")
        self.record(self.plc, "2026-02-02", "absent", note="Sick")
        self.assertEqual(db.note_with_again(self.con, self.plc, "2026-02-09", "Sick"), "Sick again")
        self.assertEqual(db.note_with_again(self.con, self.plc, "2026-02-09", "Forgot lesson"),
                         "Forgot lesson")
        self.assertEqual(db.note_with_again(self.con, self.plc, "2026-04-27", "Sick"), "Sick")  # Term 2

    def test_charge_preview_matches_the_view(self):
        """Record a term of absences and check the preview agreed with the view each time."""
        days = ["2026-02-02", "2026-02-09", "2026-02-16", "2026-02-23", "2026-03-02"]
        notices = [True, False, True, True, True]
        for d, notice in zip(days, notices):
            for student in (self.plc, self.home):
                preview, _ = db.charge_preview(self.con, student, d, "absent", notice)
                lesson_id = self.record(student, d, "absent", notice=notice, note="Sick")
                actual = self.con.execute("SELECT is_charged FROM lesson_charges WHERE lesson_id = ?",
                                          (lesson_id,)).fetchone()[0]
                self.assertEqual(bool(actual), preview, f"{student} {d}")
        plc = [r[0] for r in self.con.execute("SELECT is_charged FROM lesson_charges WHERE student_id = ? "
                                              "ORDER BY lesson_date", (self.plc,))]
        self.assertEqual(plc, [0, 1, 0, 1, 1])     # notice+free, no notice, notice+free, over limit x2
        home = [r[0] for r in self.con.execute("SELECT is_charged FROM lesson_charges WHERE student_id = ?",
                                               (self.home,))]
        self.assertEqual(home, [0] * 5)            # home: missed lessons never charged

    def test_teacher_sick_day_and_undo(self):
        self.record(self.plc, "2026-02-02", "attended")
        db.set_teacher_sick(self.con, "2026-02-02")
        statuses = [r[0] for r in self.con.execute("SELECT status FROM lessons WHERE lesson_date = '2026-02-02'")]
        self.assertEqual(statuses, ["teacher_cancelled"] * 2)
        self.assertEqual(db.is_day_off(self.con, "2026-02-02"), "teacher_sick")
        charged = self.con.execute("SELECT SUM(is_charged) FROM lesson_charges").fetchone()[0]
        self.assertEqual(charged, 0)
        db.set_teacher_sick(self.con, "2026-02-02", False)
        self.assertIsNone(db.is_day_off(self.con, "2026-02-02"))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM lessons").fetchone()[0], 0)

    def test_lesson_history(self):
        self.record(self.plc, "2026-02-02", "attended")
        self.record(self.plc, "2026-02-09", "absent", notice=False, note="Forgot lesson")
        self.record(self.plc, "2026-04-27", "attended")                    # Term 2
        everything = db.lesson_history(self.con, self.plc)
        self.assertEqual([r["lesson_date"] for r in everything],
                         ["2026-04-27", "2026-02-09", "2026-02-02"])         # newest first
        term1 = db.lesson_history(self.con, self.plc, 2026, 1)
        self.assertEqual([(r["status"], r["is_charged"], r["note"]) for r in term1],
                         [("absent", 1, "Forgot lesson"), ("attended", 1, None)])
        self.assertEqual(db.lesson_history(self.con, self.home), [])

    def test_unrecorded_days(self):
        self.record(self.plc, "2026-02-02", "attended")
        self.record(self.home, "2026-02-02", "attended")
        self.record(self.plc, "2026-02-09", "attended")
        missing = db.unrecorded_days(self.con, "2026-02-17", since="2026-02-02")
        self.assertEqual([(str(d), n) for d, n in missing], [("2026-02-09", 1), ("2026-02-16", 2)])
        self.assertEqual(db.unrecorded_days(self.con, "2026-02-09", since="2026-02-02"), [])


if __name__ == "__main__":
    unittest.main()
