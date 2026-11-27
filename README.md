# Music Studio Database – version 2 (app-ready)

Data model and two years of fake data for a cello teaching studio, structured the way a desktop app would record it: the teacher opens the app on each teaching day, sees that day's students from the weekly timetable, and ticks attended or absent, whether 2+ hours' notice was given, whether payment is outstanding, and adds a note for missed lessons.

> All student and contact data is fake and randomly generated.

## Files

| File | What it is |
|---|---|
| `schema.sql` | Tables, constraints, indexes and the views that apply the billing rules |
| `studio_db.py` | The app's data layer: every read and write the app needs, as Python functions |
| `generate_fake_data.py` | Simulates two years of using the app, through `studio_db.py` |
| `export_data.py` | Exports CSVs: a flat lesson file, invoices, payments, and a Power BI star schema |
| `reports.sql` | Ten example reports |
| `app.py` | The desktop app (Tkinter): Today, Students and Timetable screens |
| `reference_data.py` | Fixed settings: locations, terms, days off, drop-down choices |
| `tests/` | Automated tests: unit, integration and data quality |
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
- **Students tab:** search, add, edit, set lesson time, end enrolment.
- **Timetable tab:** the weekly timetable as at any date, filtered by location. Add or change lesson times. Clashes are blocked, and the day's existing bookings are shown so free gaps are easy to spot.
- **Backups:** each day the app is opened, it copies `studio.db` into `backups/`.
- **Late payments:** warnings are worked out as at `DEMO_DATE` (14 Nov 2026, the end of the fake data). Set `DEMO_DATE = None` in `app.py` to use today's date when using real data.

## Tests

77 automated tests, all run with Python's built-in `unittest`:

| File | Type | What it checks |
|---|---|---|
| `tests/test_studio_db.py` | Unit | Each data-layer function: students, timetable clashes, travel time, payment types, late payers |
| `tests/test_integration.py` | Integration | The scripts working together: generate → export → CSV files and reports; a full data-layer flow through to balances; upgrading an older database |
| `tests/test_data_quality.py` | Data quality | The generated data obeys every rule: no clashes, travel time, term dates, prices, the missed-lesson rule (worked out independently), payment types, the payment-outstanding tick, no active student more than 14 days late |

The integration and data quality tests build the data in a temporary folder, so they never change your `studio.db`. To run the data quality checks on another database, such as a real one later:

```bash
STUDIO_CHECK_DB=path/to/studio.db python3 -m unittest tests.test_data_quality
```

## Data model

| Table | One row per | Key columns |
|---|---|---|
| `locations` | teaching location | hourly rate, free missed lessons per term, notice hours required |
| `terms` | school term | start and end dates |
| `days_off` | day with no lessons | public holiday or teacher sick |
| `students` | student | date of birth (age is calculated), cello grade, rate, payment type, payment schedule, start/end date |
| `timetable` | weekly lesson slot | weekday, start time, length, valid from/to (slots can change) |
| `lessons` | lesson recorded in the app | status, notice given, note, payment outstanding, price at the time, when it was entered |
| `invoices` | invoice sent | issue and due dates, period, amount |
| `payments` | payment received | date, amount, method |

**Views:** `lesson_charges` (is each lesson charged, and why), `invoice_status` (paid and balance per invoice), `student_balances` (what each student owes).

## Rules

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
