"""
generate_fake_data.py - pretend to use the desktop app for two years.

Builds studio.db by doing what the teacher would do in the app:
enrol students, set the weekly timetable, open the app each teaching day
and tick attended / absent / notice given / payment outstanding, add a
note for missed lessons, send invoices and record payments.

Period: 2025 Terms 1-4 and 2026 Terms 1-3 plus the first half of Term 4.
Run:  python3 generate_fake_data.py
"""

import os
import random
from datetime import date, time, timedelta
from pathlib import Path

import studio_db as db

SEED = 7
random.seed(SEED)
HERE = Path(__file__).parent
# Tests set STUDIO_DB to build into a temporary file instead of the real database
DB_PATH = Path(os.environ.get("STUDIO_DB", HERE / "studio.db"))
DATA_END = date(2026, 11, 14)      # halfway through Term 4 2026 (end of week 5)

# ====================================================================== setup
import reference_data
from reference_data import TERMS, GRADES, LATE_PAYMENT_DAYS

# Weekly teaching windows: weekday (0 = Mon), start, end
WINDOWS = {
    "PLC":  [(0, "08:00", "15:30"), (1, "08:00", "15:30"), (2, "08:00", "15:30")],
    "WR":   [(1, "15:30", "20:30"), (3, "15:00", "20:30"), (4, "15:00", "20:30")],
    "HOME": [(0, "16:30", "20:00"), (2, "16:30", "20:00"), (5, "09:00", "16:00"),
             (6, "10:00", "14:00")],
}

GIRLS = """Olivia Charlotte Amelia Isla Mia Ava Grace Chloe Matilda Ella Zoe Ruby Sophie
Harper Evie Lucy Willow Ivy Hannah Sienna Emily Audrey Lily Alice Georgia Elena Mei
Aanya Priya Yuna Hana Jia Leila Sara Noor Anika Freya Clara Maya Eloise""".split()
BOYS = """Jack Oliver Noah Leo William Henry Thomas Lucas Ethan James Samuel Daniel
Arjun Kai Ryan Hugo Max Felix Oscar Liam Isaac Jacob Aiden Rohan Ming Jun Nathan""".split()
ADULTS = [("Karen", "F"), ("Michael", "M"), ("Helen", "F"), ("David", "M")]
SURNAMES = """Smith Nguyen Chen Wang Li Kim Park Patel Singh Brown Wilson Taylor Anderson
Thompson White Martin Harris Walker Hall Young King Wright Scott Green Baker Adams
Campbell Mitchell Roberts Carter Evans Turner Murphy Kelly Cooper Ward Morris Rossi
Papadopoulos Haddad Khoury Sato Tanaka Ito Zhang Liu Huang Zhao Tran Le Pham Choi
Lee Shah Kumar Gupta Silva O'Brien Murray Fraser Stewart Reid Clarke Hughes Bennett""".split()
PARENTS = """Sarah Michelle Jennifer Rachel Lisa Emma Jessica Amanda Nicole Helen Angela
Wei Yan Priya Sunita Yuki Min-Ji David Michael Andrew Peter Mark Paul Richard John
Stephen Chris Tony Raj Vikram Kenji George Nick""".split()

# Reasons for a missed lesson: (note, chance the student gave 2+ hours notice)
REASONS = {
    "Sick":                    0.70,
    "Forgot lesson":           0.00,
    "Forgot cello to school":  0.00,
    "School excursion":        0.85,
    "School camp":             0.95,
    "Exams / study":           0.60,
    "Family holiday":          0.95,
    "Sport carnival":          0.50,
    "Doctor's appointment":    0.80,
    "No-show, no reply":       0.00,
    "Work commitment":         0.75,   # adults
    "Travelling for work":     0.95,   # adults
}
CHILD_WEIGHTS = {"Sick": 34, "Forgot lesson": 12, "Forgot cello to school": 6,
                 "School excursion": 9, "School camp": 4, "Exams / study": 7,
                 "Family holiday": 7, "Sport carnival": 7, "Doctor's appointment": 8,
                 "No-show, no reply": 3}
ADULT_WEIGHTS = {"Sick": 40, "Work commitment": 35, "Travelling for work": 15,
                 "Forgot lesson": 10}

used_names = set()


def unique_name(first_pool, surname=None):
    while True:
        f = random.choice(first_pool)
        s = surname or random.choice(SURNAMES)
        if (f, s) not in used_names:
            used_names.add((f, s))
            return f, s


def term_start(y, t):
    return date.fromisoformat(next(s for yy, tt, s, e in TERMS if (yy, tt) == (y, t)))


def term_end(y, t):
    return date.fromisoformat(next(e for yy, tt, s, e in TERMS if (yy, tt) == (y, t)))


def mid_term(y, t, lo=3, hi=7):
    return term_start(y, t) + timedelta(days=random.randint((lo - 1) * 7, hi * 7 - 1))


# ============================================================ student plans
def make_plan(loc, start, end=None, end_note=None, adult=False, **extra):
    """Decide everything about one student before enrolling them."""
    if adult:
        first, sex = random.choice([a for a in ADULTS if a[0] not in {n for n, _ in used_names}])
        first, last = unique_name([first])
        age = random.randint(25, 62)
        grade_i = random.randint(0, 5)
    else:
        pool = GIRLS if loc == "PLC" else random.choice([GIRLS, BOYS])
        first, last = unique_name(pool)
        age = random.randint(9, 17) if loc == "PLC" else random.randint(6, 15) if loc == "WR" \
            else random.randint(7, 17)
        grade_i = max(0, min(9, round((age - 7) * 0.65 + random.gauss(0, 1.2))))
    dob = date(start.year - age, random.randint(1, 12), random.randint(1, 28))
    minutes = 30 if grade_i <= 2 else 45 if grade_i <= 5 else 60
    if loc == "HOME" and minutes == 30 and random.random() < 0.4:
        minutes = 45

    if loc == "HOME":
        schedule = random.choices(["Termly", "Monthly", "Per lesson"], [45, 25, 30])[0]
    elif loc == "WR":
        schedule = random.choices(["Termly", "Monthly"], [60, 40])[0]
    else:
        schedule = random.choices(["Termly", "Monthly"], [80, 20])[0]
    if end and end_note and "mid-term" in end_note:
        schedule = "Monthly"                     # termly fees don't suit mid-term leavers
    if loc != "HOME":
        ptype = "Bank transfer"                  # PLC and West Ryde: bank transfer only
    elif schedule == "Per lesson":
        ptype = random.choices(["Cash", "Bank transfer"], [70, 30])[0]
    else:
        ptype = random.choices(["Bank transfer", "Cash"], [85, 15])[0]

    contact = f"{first} {last}" if adult else f"{random.choice(PARENTS)} {last}"
    plan = dict(
        loc=loc, start=start, end=end, end_note=end_note, adult=adult,
        first=first, last=last, dob=dob, grade=GRADES[grade_i], minutes=minutes,
        schedule=schedule, ptype=ptype, contact=contact,
        email=f"{contact.split()[0].lower()}.{last.lower().replace(chr(39), '')}"
              f"{random.randint(1, 99)}@example.com",
        phone=f"04{random.randint(10, 99)} {random.randint(100, 999)} {random.randint(100, 999)}",
        absence_rate=random.uniform(0.02, 0.07),
        # prompt = pays by the due date; slow = pays up to 2 weeks after it
        payer=random.choices(["prompt", "slow"], [75, 25])[0],
        notes=None, reason_weights=None, winter_sick=False,
    )
    plan.update(extra)
    return plan


plans = []
T1_25 = term_start(2025, 1)
for loc, n in [("PLC", 18), ("WR", 11), ("HOME", 10)]:
    plans += [make_plan(loc, T1_25) for _ in range(n)]
plans += [make_plan("HOME", T1_25, adult=True) for _ in range(3)]            # 42 so far

# The two students who miss a lot
plans[2].update(absence_rate=0.30, payer="slow",
                notes="Often forgets her lesson or her cello",
                reason_weights={"Forgot lesson": 50, "Forgot cello to school": 35, "Sick": 15})
plans[20].update(absence_rate=0.22, winter_sick=True,
                 notes="Often sick, especially in winter",
                 reason_weights={"Sick": 85, "Doctor's appointment": 15})
# Two families who stop paying. More than 2 weeks late means the teacher
# discontinues lessons (done here in the data only, not as an app feature).
plans[8].update(payer="slow", schedule="Termly", stop_paying_from=date(2025, 7, 1),
                pays_after_discontinued=True)
plans[30].update(payer="slow", schedule="Termly", stop_paying_from=date(2026, 10, 1),
                 pays_after_discontinued=False)

# 2025 leavers: two mid-term, two at the end of the year
plans[5].update(end=mid_term(2025, 2), end_note="Stopped mid-term: moved schools", schedule="Monthly")
plans[24].update(end=mid_term(2025, 3), end_note="Stopped mid-term: too busy with sport",
                 schedule="Monthly")
plans[11].update(end=term_end(2025, 4), end_note="Did not re-enrol for 2026")
plans[35].update(end=term_end(2025, 4), end_note="Did not re-enrol for 2026")

# 2026 leavers: two at the end of Term 2, two at the end of Term 3
plans[14].update(end=term_end(2026, 2), end_note="Quit at end of Term 2 2026")
plans[38].update(end=term_end(2026, 2), end_note="Quit at end of Term 2 2026")
plans[16].update(end=term_end(2026, 3), end_note="Quit at end of Term 3 2026")
plans[27].update(end=term_end(2026, 3), end_note="Quit at end of Term 3 2026")

# Joiners: 2 during 2025, 3 new for 2026, 2 at the start of Term 2 2026, 1 during Term 3 2026
plans += [make_plan("HOME", mid_term(2025, 2), notes="Joined mid-term"),
          make_plan("WR", mid_term(2025, 3), notes="Joined mid-term"),
          make_plan("PLC", term_start(2026, 1)), make_plan("PLC", term_start(2026, 1)),
          make_plan("HOME", term_start(2026, 1)),
          make_plan("PLC", term_start(2026, 2), notes="Joined start of Term 2 2026"),
          make_plan("WR", term_start(2026, 2), notes="Joined start of Term 2 2026"),
          make_plan("HOME", mid_term(2026, 3), notes="Joined mid-term")]
assert len(plans) == 50

# Six continuing students change their lesson slot (and some get longer lessons) in 2026
SLOT_CHANGES = [p for p in plans[:42] if p["end"] is None
                and p not in (plans[2], plans[20], plans[8], plans[30])][:6]

# ============================================================ build database
if DB_PATH.exists():
    DB_PATH.unlink()
con = db.connect(DB_PATH)
db.create_schema(con)
reference_data.load_into(con)
# Days the teacher was sick in the fake data (in real use, the Today screen records these)
con.executemany("INSERT INTO days_off VALUES (?, 'teacher_sick')",
                [("2025-05-20",), ("2025-08-14",), ("2025-08-15",), ("2026-03-11",), ("2026-06-22",)])


def find_free_slot(loc, minutes, from_date, ignore_student=None):
    windows = WINDOWS[loc][:]
    random.shuffle(windows)
    for wd, ws, we in windows:
        h, m = map(int, ws.split(":"))
        start, end = h * 60 + m, sum(int(x) * f for x, f in zip(we.split(":"), (60, 1)))
        while start + minutes <= end:
            hhmm = f"{start // 60:02d}:{start % 60:02d}"
            if db.slot_is_free(con, loc, wd, hhmm, minutes, from_date,
                               ignore_student=ignore_student):
                return wd, hhmm
            start += 15
    raise RuntimeError(f"No free {minutes}-min slot at {loc}")


# Enrol everyone in date order; slot changes happen on the first day of 2026
events = [(p["start"], 0, p) for p in plans] + [(term_start(2026, 1), -1, p) for p in SLOT_CHANGES]
for when, kind, p in sorted(events, key=lambda e: (e[0], e[1])):
    if kind == 0:
        p["sid"] = db.add_student(
            con, p["first"], p["last"], p["dob"], p["grade"], p["loc"], p["ptype"],
            p["schedule"], p["start"], contact_name=p["contact"], contact_email=p["email"],
            contact_phone=p["phone"], notes=p["notes"])
        wd, hhmm = find_free_slot(p["loc"], p["minutes"], p["start"])
        db.add_slot(con, p["sid"], wd, hhmm, p["minutes"], p["start"])
        if p["end"]:
            db.end_enrolment(con, p["sid"], p["end"], p["end_note"])
    else:
        new_minutes = min(60, p["minutes"] + random.choice([0, 15]))
        wd, hhmm = find_free_slot(p["loc"], new_minutes, when, ignore_student=p["sid"])
        db.change_slot(con, p["sid"], wd, hhmm, new_minutes, when)
con.commit()
plan_by_id = {p["sid"]: p for p in plans}


# ============================================================ money helpers
def schedule_payment(invoice_id, sid, issue, amount):
    """Pay an invoice according to how reliable this family is."""
    p = plan_by_id[sid]
    if amount <= 0:
        return
    # Invoices are due 14 days after issue. Slow payers are at most 2 weeks late.
    days = random.randint(0, 13) if p["payer"] == "prompt" else random.randint(15, 14 + LATE_PAYMENT_DAYS)
    pay_day = issue + timedelta(days=days)
    if pay_day <= DATA_END:
        db.record_payment(con, invoice_id, pay_day, amount, p["ptype"])


def discontinue(p, d, invoice_id):
    """The family is now more than 2 weeks late: lessons stop. The unpaid term
    invoice is reduced to the lessons actually taught."""
    last = d - timedelta(days=1)
    db.end_enrolment(con, p["sid"], last, "Discontinued: payment more than 2 weeks late")
    p["end"] = last
    inv = con.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    y, t = map(int, inv["period"].replace(" T", " ").split())
    taught = con.execute("SELECT COALESCE(SUM(price), 0), COUNT(*) FROM lesson_charges "
                         "WHERE student_id = ? AND year = ? AND term = ? AND is_charged = 1",
                         (p["sid"], y, t)).fetchone()
    credit = term_credit(p["sid"], y, t)[0]
    new_amount = round(max(taught[0] - credit, 0), 2)
    con.execute("UPDATE invoices SET amount = ?, description = description || ? WHERE invoice_id = ?",
                (new_amount, f". Reduced to {taught[1]} lessons taught: lessons stopped "
                             f"after {last.isoformat()}", invoice_id))
    if p["pays_after_discontinued"]:
        pay_day = d + timedelta(days=random.randint(10, 30))
        if pay_day <= DATA_END:
            db.record_payment(con, invoice_id, pay_day, new_amount, p["ptype"])


def lesson_is_charged(lesson_id):
    return con.execute("SELECT is_charged FROM lesson_charges WHERE lesson_id = ?",
                       (lesson_id,)).fetchone()[0]


def term_credit(sid, y, t):
    """Free lessons last term (excused absences, teacher sick) become a credit."""
    if t == 1:
        y, t = y - 1, 4
    else:
        t -= 1
    row = con.execute("SELECT COALESCE(SUM(price), 0), COUNT(*) FROM lesson_charges "
                      "WHERE student_id = ? AND year = ? AND term = ? AND is_charged = 0",
                      (sid, y, t)).fetchone()
    return round(row[0], 2), row[1], f"{y} T{t}"


# ============================================================ run the app
absences_this_term = {}        # (sid, year, term) -> list of reasons already used
to_discontinue = {}            # sid -> (date lessons stop, unpaid invoice id)
d = T1_25 - timedelta(days=1)
while d < DATA_END:
    d += timedelta(days=1)
    term = db.term_for(con, d)

    # ---- a family is now more than 2 weeks late: the teacher stops their lessons
    for sid, (when, inv) in list(to_discontinue.items()):
        if d == when:
            discontinue(plan_by_id[sid], d, inv)
            del to_discontinue[sid]

    # ---- termly invoices: sent on the first day of term (or a new student's first day)
    if term:
        y, t = term["year"], term["term"]
        for p in plans:
            if p["schedule"] != "Termly":
                continue
            first_day = max(date.fromisoformat(term["start_date"]), p["start"])
            if d != first_day or (p["end"] and p["end"] < d):
                continue
            last_day = min(date.fromisoformat(term["end_date"]), p["end"] or date.max)
            lessons = db.expected_lessons(con, p["sid"], first_day, last_day)
            fees = sum(price for _, price in lessons)
            credit, n_credit, prev = term_credit(p["sid"], y, t)
            desc = f"Term fees {y} T{t}: {len(lessons)} lessons"
            if credit:
                desc += f", less ${credit:.2f} credit for {n_credit} free lesson(s) in {prev}"
            due = d + timedelta(days=14)
            inv = db.create_invoice(con, f"INV-{y}T{t}-{p['sid']}", p["sid"], d,
                                    due, f"{y} T{t}", fees - credit, desc)
            if p.get("stop_paying_from") and d >= p["stop_paying_from"]:
                # never paid on time: more than 2 weeks late on this day
                to_discontinue[p["sid"]] = (due + timedelta(days=LATE_PAYMENT_DAYS + 1), inv)
            else:
                schedule_payment(inv, p["sid"], d, round(max(fees - credit, 0), 2))

    # ---- a teaching day: open the app and go through today's students
    day_off = db.is_day_off(con, d)
    if term and day_off != "public_holiday":
        y, t = term["year"], term["term"]
        for slot in db.slots_on(con, d):
            sid = slot["student_id"]
            p = plan_by_id[sid]
            h, m = map(int, slot["start_time"].split(":"))
            done = h * 60 + m + slot["minutes"] + random.randint(0, 8)
            entered = f"{d.isoformat()}T{done // 60:02d}:{done % 60:02d}"
            owing = db.amount_overdue(con, sid, d) > 0

            if day_off == "teacher_sick":
                db.record_lesson(con, slot, d, "teacher_cancelled", note="Teacher sick",
                                 payment_outstanding=owing, recorded_at=f"{d.isoformat()}T07:30")
                continue

            rate = p["absence_rate"] + (0.15 if p["winter_sick"] and d.month in (6, 7, 8) else 0)
            if random.random() < rate:
                weights = p["reason_weights"] or (ADULT_WEIGHTS if p["adult"] else dict(CHILD_WEIGHTS))
                if p["loc"] != "PLC":
                    weights.pop("Forgot cello to school", None)
                reason = random.choices(list(weights), list(weights.values()))[0]
                used = absences_this_term.setdefault((sid, y, t), [])
                note = reason + (" again" if reason in used else "")
                used.append(reason)
                notice = random.random() < REASONS[reason]
                lesson_id = db.record_lesson(con, slot, d, "absent", notice_given=notice,
                                             note=note, payment_outstanding=owing,
                                             recorded_at=entered)
            else:
                lesson_id = db.record_lesson(con, slot, d, "attended",
                                             payment_outstanding=owing, recorded_at=entered)

            # Per-lesson payers: usually pay on the day; otherwise within 10 days
            if p["schedule"] == "Per lesson" and lesson_is_charged(lesson_id):
                status = con.execute("SELECT status FROM lessons WHERE lesson_id = ?",
                                     (lesson_id,)).fetchone()[0]
                price = round(slot["rate_per_hour"] * slot["minutes"] / 60, 2)
                inv = db.create_invoice(con, f"INV-{d.isoformat()}-{sid}", sid, d, d,
                                        d.isoformat(), price, f"Lesson {d.isoformat()} ({status})")
                on_the_day = status == "attended" and random.random() < (
                    0.93 if p["payer"] == "prompt" else 0.75)
                pay_day = d if on_the_day else d + timedelta(days=random.randint(1, 10))
                if pay_day <= DATA_END:
                    db.record_payment(con, inv, pay_day, price, p["ptype"])

    # ---- monthly invoices: sent on the last day of the month
    if (d + timedelta(days=1)).day == 1:
        month = d.strftime("%Y-%m")
        for p in plans:
            if p["schedule"] != "Monthly":
                continue
            row = con.execute("SELECT COUNT(*), COALESCE(SUM(price), 0) FROM lesson_charges "
                              "WHERE student_id = ? AND substr(lesson_date, 1, 7) = ? "
                              "AND is_charged = 1", (p["sid"], month)).fetchone()
            if row[0]:
                inv = db.create_invoice(con, f"INV-{month}-{p['sid']}", p["sid"], d,
                                        d + timedelta(days=14), month, row[1],
                                        f"Lessons for {d.strftime('%B %Y')}: {row[0]} charged")
                schedule_payment(inv, p["sid"], d, round(row[1], 2))

con.commit()

# ============================================================ summary
q = lambda sql: con.execute(sql).fetchone()[0]
print(f"Students: {q('SELECT COUNT(*) FROM students')}   "
      f"Lessons: {q('SELECT COUNT(*) FROM lessons')}   "
      f"Invoices: {q('SELECT COUNT(*) FROM invoices')}   "
      f"Payments: {q('SELECT COUNT(*) FROM payments')}")
print(f"Owing now: ${q('SELECT SUM(balance_owing) FROM student_balances'):,.2f}")
con.close()
