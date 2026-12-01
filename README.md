# Music Studio Database

![Tests](https://github.com/Coly6446/music-studio-database/actions/workflows/tests.yml/badge.svg)

A desktop app and SQLite database for running a private cello teaching studio across several locations: weekly timetable, daily attendance, missed-lesson rules, invoices and payments. Built with Python (Tkinter) and SQL, with 97 automated tests.

Each teaching day, the teacher opens the app, sees that day's students from the weekly timetable, and records whether each attended or was absent, whether 2+ hours' notice was given, any reason for the absence, and whether payment is outstanding. The database works out which lessons are charged, tracks invoices and payments, and flags families who are more than two weeks late paying.

> All student and contact data is fake and randomly generated.

## Screenshots

**Today screen: recording attendance (Pymble Ladies' College)**

![Today screen at PLC](docs/screenshots/today-plc.png)

The attendance options are attended, absent with notice, and absent without notice, with a reason for the absence such as "Forgot lesson". Each row shows straight away whether the lesson is charged under the location's rules. The data is saved, so the student's attendance history can be checked at any time.

**Today screen: home studio**

![Today screen at the home studio](docs/screenshots/today-home.png)

The home studio has no notice requirement, so a missed lesson there is never charged. The notice box is still available, to keep track of how well each student communicates absences.

**Timetable**

![Weekly timetable](docs/screenshots/timetable.png)

The weekly timetable, grouped by day, with the number of lessons and teaching hours. It can be viewed as at any date and filtered by location. Lesson times are checked for clashes and for at least an hour's travel between locations.

**Students**

![Student list](docs/screenshots/students.png)

The student list shows age (worked out from date of birth), grade, location, lesson time, payment details, and whether payment is up to date.

## Files

| File | What it is |
|---|---|
| `schema.sql` | Tables, constraints, indexes and the views that apply the billing rules |
| `studio_db.py` | The app's data layer: every read and write the app needs, as Python functions |
| `generate_fake_data.py` | Simulates two years of using the app, through `studio_db.py` |
| `export_data.py` | Exports CSVs: a flat lesson file, invoices, payments, and a Power BI star schema |
| `reports.sql` | Ten example reports |
| `app.py` | The desktop app (Tkinter): Today, Students, Timetable, Payments and Settings screens |
| `reference_data.py` | Fixed settings: locations, terms, days off, drop-down choices |
| `tests/` | Automated tests: unit, integration and data quality |
| `docs/screenshots/` | Screenshots used in this README |
| `studio.db` | The SQLite database (the app's single data file) |

## Run it

```bash
python3 generate_fake_data.py      # builds studio.db
python3 export_data.py             # writes data/*.csv and powerbi/*.csv
sqlite3 studio.db < reports.sql    # runs the reports
```

## Desktop app

```bash
python3 app.py                     # Ubuntu may first need: sudo apt install python3-tk
python3 -m unittest discover tests # run all the tests (about 5 seconds)
```

- **Today tab** (opens first): the day's students from the timetable, with ◀ ▶ to step between teaching days.
  - For each student: Attended or Absent, a "2+ hours notice" tick, and a note with quick-pick reasons ("again" is added automatically for a repeat in the same term).
  - "Payment outstanding" is pre-ticked from the invoices, and a red ⚠ shows anyone more than 14 days late.
  - Each row shows straight away whether the lesson is charged or free under the rules.
  - Changes save instantly. Recorded lessons stay clearly marked when you come back to a day: the Attended or Absent button stays pressed, and a status line shows the note, notice, charge and when it was saved.
  - Past days can be corrected, and Clear removes a mistaken entry. "Day complete" shows once everyone is recorded.
  - **History** (or click a student's name) lists every lesson recorded for that student, for this term, this year or everything, with a summary. Double-click a lesson to open that day.
  - "Teacher sick today" cancels every lesson that day without charge, and can be undone.
  - A warning lists earlier teaching days (last 90 days) with lessons not yet recorded.
- **Payments tab:** every invoice as at any date (unpaid or all), with search.
  - A summary shows what's owed, how much is overdue, and how many students are more than 14 days late.
  - Each invoice shows "Due in 5 days", "Overdue 3 days" or a red "⚠ 18 days late", along with the payments made against it.
  - **Record payment:** amount, date, and method (cash only for home students). The app refuses overpayments, payments dated before the invoice or in the future, and cash at PLC or West Ryde. A database trigger also blocks cash payments there.
  - **Delete selected payment** fixes a mistake.
- **Settings tab:**
  - **Locations:** add, edit or delete teaching locations, each with a short code, hourly rate, whether cash is accepted, free missed lessons per term, and notice needed. A new rate can optionally apply to current students; lessons already recorded keep their price.
  - **Dated rules:** a change to a location's missed-lesson rule applies from a date you choose. Lessons before that date are still charged under the rule they had, and each location shows its rule history.
  - **Grades:** add (in any position), rename, reorder or delete grades, such as Suzuki books or "For leisure". Renaming a grade updates every student at it.
  - Safety checks: you can't delete a location or grade that's in use, or stop accepting cash while students still pay cash.
- **Students tab:** search, add, edit, set lesson time, end enrolment.
- **Timetable tab:** the weekly timetable as at any date, filtered by location. Add or change lesson times. Clashes are blocked, and the day's existing bookings are shown so free gaps are easy to spot.
- **Backups:** each day the app is opened, it copies `studio.db` into `backups/`.
- **Late payments:** warnings are worked out as at `DEMO_DATE` (14 Nov 2026, the end of the fake data). Set `DEMO_DATE = None` in `app.py` to use today's date when using real data.

## Tests

97 automated tests, all run with Python's built-in `unittest`:

| File | Type | What it checks |
|---|---|---|
| `tests/test_studio_db.py` | Unit | Each data-layer function: students, timetable clashes, travel time, payment types, late payers |
| `tests/test_integration.py` | Integration | The scripts working together: generate → export → CSV files and reports; a full data-layer flow through to balances; upgrading an older database |
| `tests/test_data_quality.py` | Data quality | The generated data obeys every rule: no clashes, travel time, term dates, prices, the missed-lesson rule (worked out independently), payment types, the payment-outstanding tick, no active student more than 14 days late |

GitHub Actions runs all the tests automatically on every push (`.github/workflows/tests.yml`); the badge at the top of this page shows the latest result.

The integration and data quality tests build the data in a temporary folder, so they never change your `studio.db`. To run the data quality checks on another database, such as a real one later:

```bash
STUDIO_CHECK_DB=path/to/studio.db python3 -m unittest tests.test_data_quality
```

## Data model

| Table | One row per | Key columns |
|---|---|---|
| `locations` | teaching location | hourly rate, cash allowed, current missed-lesson rule |
| `location_rules` | version of a location's missed-lesson rule | valid from, free missed lessons per term, notice hours required |
| `grades` | grade a student can be at | name, display order |
| `terms` | school term | start and end dates |
| `days_off` | day with no lessons | public holiday or teacher sick |
| `students` | student | date of birth (age is calculated), cello grade, rate, payment type, payment schedule, start/end date |
| `timetable` | weekly lesson slot | weekday, start time, length, valid from/to (slots can change) |
| `lessons` | lesson recorded in the app | status, notice given, note, payment outstanding, price at the time, when it was entered |
| `invoices` | invoice sent | issue and due dates, period, amount |
| `payments` | payment received | date, amount, method |

**Views:** `lesson_charges` (is each lesson charged, and why), `invoice_status` (paid and balance per invoice), `student_balances` (what each student owes).

## Rules

Locations and their rules are set up in the Settings tab. The fake data uses these:

- **Pymble Ladies' College and West Ryde:** a missed lesson is free only if the student gave at least 2 hours' notice, and only for the first 2 such absences in a term. Any other missed lesson is charged.
- **Home studio:** missed lessons are not charged.
- **Payment types:** PLC and West Ryde students pay by bank transfer only. Home students can pay cash or bank transfer. A database trigger enforces this.
- **Late payment:** anyone more than 14 days past a due date is flagged in the app: a pop-up when it opens, a red banner, and a Payment column on the Students tab. In the fake data, families pay on time or up to 2 weeks late, and two families who went past 2 weeks were discontinued. Discontinuing is not an app feature.
- **Teacher sick days:** lessons are never charged.
- **Payment schedules:**
  - *Termly:* invoiced on the first day of term for the timetabled lessons. Free lessons from the previous term are credited.
  - *Monthly:* invoiced at month end for the lessons charged that month.
  - *Per lesson:* paid on the day.

## The data

- 50 students in total, with 42–45 enrolled in any one term. Some join and leave during both years.
- 2025 Terms 1–4 and 2026 Terms 1–3 plus the first half of Term 4 (to 14 November 2026).
- 2,976 lessons, 630 invoices and 627 payments, paid by bank transfer or cash.
- Two students miss lessons often: one forgets her lesson or her cello, and one is often sick, especially in winter.
- A quarter of families pay up to 2 weeks late. Two were discontinued for paying more than 2 weeks late; one still owes $225.

## Security and privacy

The app is designed to hold personal information about students (many of them children) and their families, so protecting that data is part of the plan.

**Now:**
- All data in this repository is fake and randomly generated. When the app is used for real, `studio.db` is added to `.gitignore` so real records never reach GitHub.
- The app copies the database to a `backups/` folder each day it is opened, and `backups/` is never committed.
- Database rules (constraints and triggers) block invalid data even if the app is bypassed.

**Planned:**
- **Login:** a password to open the app, stored only as a salted hash (`hashlib.pbkdf2_hmac`), never as plain text. Also automatic locking after a period of inactivity, and a password reset.
- **Protecting the data file:** an app password alone doesn't protect `studio.db`, because anyone with access to the file could open it in another tool. The data should also be protected at the device level, with a strong Windows login and BitLocker disk encryption. Backups should be encrypted, and the database could optionally be encrypted with SQLCipher.

## Planned improvements

From testing the app:

- **Customisable payment schedules:** schedules are currently fixed as termly, monthly or per lesson. The teacher should be able to add others, such as weekly.
- **Timetable display:** the timetable works, but its layout could be clearer, for example a week grid with a column per day.

Next features:

- Creating invoices from the app (term and monthly), with printable PDFs
- Settings screen for school terms, public holidays and rates
- Backup and restore
- Make-up lessons and one-off lesson changes
- Free slot finder
- Income by financial year (July–June)
- Dashboard tab
- Export for Power BI button
- Packaging as a Windows program (.exe), with error logging
- Login and security (see Security and privacy above)
- Import students: bring in an existing list or timetable from Excel/CSV or a screenshot, with a review screen to check and correct entries before saving (optional extra later: photos of handwritten timetables)
- Docker: a container so the tests and data scripts run the same way on any computer
