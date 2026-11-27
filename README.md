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
| `app.py` | The desktop app (Tkinter): Students and Timetable screens |
| `reference_data.py` | Fixed settings: locations, terms, days off, drop-down choices |
| `tests/` | Automated tests for the data layer |
| `studio.db` | The SQLite database (the app's single data file) |

## Run it

```bash
python3 generate_fake_data.py      # builds studio.db
python3 export_data.py             # writes data/*.csv and powerbi/*.csv
sqlite3 studio.db < reports.sql    # runs the reports
```

## Desktop app (version 1)

```bash
python3 app.py                     # Ubuntu may first need: sudo apt install python3-tk
python3 -m unittest discover tests # run the tests
```

- **Students tab:** search, add, edit, set lesson time, end enrolment.
- **Timetable tab:** the weekly timetable as at any date, filtered by location. Add or change lesson times. Clashes are blocked, and the day's existing bookings are shown so free gaps are easy to spot.
- **Backups:** each day the app is opened, it copies `studio.db` into `backups/`.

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
- **Teacher sick days:** lessons are never charged.
- **Payment schedules:**
  - *Termly:* invoiced on the first day of term for the timetabled lessons. Free lessons from the previous term are credited.
  - *Monthly:* invoiced at month end for the lessons charged that month.
  - *Per lesson:* paid on the day.

## The data

- 50 students in total, with 42–45 enrolled in any one term. Some join and leave during both years.
- 2025 Terms 1–4 and 2026 Terms 1–3 plus the first half of Term 4 (to 14 November 2026).
- 3,028 lessons, 594 invoices and 606 payments, paid by bank transfer or cash.
- Two students miss lessons often: one forgets her lesson or her cello, and one is often sick, especially in winter.
- A few families pay late, and some invoices are still unpaid at the end of the data.
