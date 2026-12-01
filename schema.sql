-- =====================================================================
-- Music studio database, version 2 (SQLite)
-- This is the database the desktop app reads and writes.
-- =====================================================================

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------
-- Reference data
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS locations (
    location_id            TEXT PRIMARY KEY,
    name                   TEXT NOT NULL UNIQUE,
    hourly_rate            REAL NOT NULL CHECK (hourly_rate > 0),
    -- The two rules below are the location's CURRENT rules, shown on screens.
    -- Charges use location_rules, which keeps their history with dates.
    -- Missed lessons per term that can be free. NULL = missed lessons never charged.
    free_absences_per_term INTEGER CHECK (free_absences_per_term >= 0),
    -- Notice needed for a missed lesson to count as free (0 = none needed).
    notice_hours_required  INTEGER NOT NULL DEFAULT 0,
    -- 1 = students here may pay cash; 0 = bank transfer only
    cash_allowed           INTEGER NOT NULL DEFAULT 1 CHECK (cash_allowed IN (0, 1))
);

-- Missed-lesson rules for each location, with the date each version starts.
-- A lesson is charged under the rule in force on the lesson's date, so
-- changing a rule never changes charges for lessons before that date.
CREATE TABLE IF NOT EXISTS location_rules (
    location_id            TEXT    NOT NULL REFERENCES locations(location_id),
    valid_from             TEXT    NOT NULL,
    free_absences_per_term INTEGER CHECK (free_absences_per_term >= 0),   -- NULL = no limit
    notice_hours_required  INTEGER NOT NULL DEFAULT 0 CHECK (notice_hours_required >= 0),
    PRIMARY KEY (location_id, valid_from)
);

-- Grades a student can be at, in the order they are shown. Teachers can add
-- their own (Suzuki books, "For leisure" and so on).
CREATE TABLE IF NOT EXISTS grades (
    name       TEXT    PRIMARY KEY,
    sort_order INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS terms (
    year       INTEGER NOT NULL,
    term       INTEGER NOT NULL CHECK (term BETWEEN 1 AND 4),
    start_date TEXT    NOT NULL,
    end_date   TEXT    NOT NULL,
    PRIMARY KEY (year, term)
);

-- Days with no lessons at all: public holidays and days the teacher is sick.
CREATE TABLE IF NOT EXISTS days_off (
    day    TEXT PRIMARY KEY,
    reason TEXT NOT NULL CHECK (reason IN ('public_holiday', 'teacher_sick'))
);

-- ---------------------------------------------------------------------
-- Students
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS students (
    student_id       TEXT PRIMARY KEY,
    first_name       TEXT NOT NULL,
    last_name        TEXT NOT NULL,
    date_of_birth    TEXT NOT NULL,          -- age is calculated, never stored
    cello_grade      TEXT NOT NULL,
    location_id      TEXT NOT NULL REFERENCES locations(location_id),
    rate_per_hour    REAL NOT NULL CHECK (rate_per_hour > 0),
    payment_type     TEXT NOT NULL CHECK (payment_type IN ('Bank transfer', 'Cash')),
    payment_schedule TEXT NOT NULL CHECK (payment_schedule IN ('Termly', 'Monthly', 'Per lesson')),
    start_date       TEXT NOT NULL,
    end_date         TEXT,                   -- NULL = still enrolled
    contact_name     TEXT,
    contact_email    TEXT,
    contact_phone    TEXT,
    notes            TEXT
);

-- ---------------------------------------------------------------------
-- Weekly timetable. A student's slot can change over time (new day,
-- new time, longer lesson), so each slot has a valid_from / valid_to.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS timetable (
    slot_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT    NOT NULL REFERENCES students(student_id),
    weekday    INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),   -- 0 = Monday
    start_time TEXT    NOT NULL,                                   -- 'HH:MM'
    minutes    INTEGER NOT NULL CHECK (minutes IN (30, 45, 60)),
    valid_from TEXT    NOT NULL,
    valid_to   TEXT                                                -- NULL = current
);

-- ---------------------------------------------------------------------
-- Lessons: one row per lesson, entered in the app on the teaching day.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS lessons (
    lesson_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id          TEXT    NOT NULL REFERENCES students(student_id),
    slot_id             INTEGER NOT NULL REFERENCES timetable(slot_id),
    lesson_date         TEXT    NOT NULL,
    start_time          TEXT    NOT NULL,
    minutes             INTEGER NOT NULL,
    price               REAL    NOT NULL,        -- price at the time of the lesson
    status              TEXT    NOT NULL CHECK (status IN ('attended', 'absent', 'teacher_cancelled')),
    notice_given        INTEGER NOT NULL DEFAULT 0 CHECK (notice_given IN (0, 1)),  -- 2+ hours notice
    note                TEXT,
    payment_outstanding INTEGER NOT NULL DEFAULT 0 CHECK (payment_outstanding IN (0, 1)),
    recorded_at         TEXT    NOT NULL,        -- when it was entered in the app
    UNIQUE (student_id, lesson_date)
);

-- ---------------------------------------------------------------------
-- Money: invoices sent and payments received.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS invoices (
    invoice_id  TEXT PRIMARY KEY,
    student_id  TEXT NOT NULL REFERENCES students(student_id),
    issue_date  TEXT NOT NULL,
    due_date    TEXT NOT NULL,
    period      TEXT NOT NULL,      -- e.g. '2025 T2', '2025-05', '2025-05-14'
    amount      REAL NOT NULL CHECK (amount >= 0),
    description TEXT
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id   TEXT NOT NULL REFERENCES invoices(invoice_id),
    student_id   TEXT NOT NULL REFERENCES students(student_id),
    payment_date TEXT NOT NULL,
    amount       REAL NOT NULL CHECK (amount > 0),
    method       TEXT NOT NULL
);

-- Payment type rule: cash only where the location allows it.
-- A trigger is needed because a CHECK constraint can't look at another table.
DROP TRIGGER IF EXISTS students_payment_type_insert;
CREATE TRIGGER students_payment_type_insert
BEFORE INSERT ON students
WHEN NEW.payment_type = 'Cash'
 AND (SELECT cash_allowed FROM locations WHERE location_id = NEW.location_id) = 0
BEGIN
    SELECT RAISE(ABORT, 'Students at this location must pay by bank transfer');
END;

DROP TRIGGER IF EXISTS students_payment_type_update;
CREATE TRIGGER students_payment_type_update
BEFORE UPDATE OF payment_type, location_id ON students
WHEN NEW.payment_type = 'Cash'
 AND (SELECT cash_allowed FROM locations WHERE location_id = NEW.location_id) = 0
BEGIN
    SELECT RAISE(ABORT, 'Students at this location must pay by bank transfer');
END;

-- Same rule for payments received: no cash at a bank-transfer-only location.
DROP TRIGGER IF EXISTS payments_method_insert;
CREATE TRIGGER payments_method_insert
BEFORE INSERT ON payments
WHEN NEW.method = 'Cash'
 AND (SELECT l.cash_allowed FROM students s JOIN locations l ON l.location_id = s.location_id
      WHERE s.student_id = NEW.student_id) = 0
BEGIN
    SELECT RAISE(ABORT, 'Students at this location must pay by bank transfer');
END;

CREATE INDEX IF NOT EXISTS idx_lessons_student_date ON lessons (student_id, lesson_date);
CREATE INDEX IF NOT EXISTS idx_timetable_weekday    ON timetable (weekday, valid_from, valid_to);
CREATE INDEX IF NOT EXISTS idx_invoices_student     ON invoices (student_id, due_date);
CREATE INDEX IF NOT EXISTS idx_payments_invoice     ON payments (invoice_id);

-- =====================================================================
-- Views
-- =====================================================================

-- lesson_charges: every lesson, with its term and whether it is charged.
-- Rule (per location):
--   * teacher cancelled             -> free
--   * attended                      -> charged
--   * absent, location has no limit -> free
--   * absent with enough notice, and one of the first N such absences
--     in the term                   -> free
--   * any other absence             -> charged
DROP VIEW IF EXISTS lesson_charges;
CREATE VIEW lesson_charges AS
WITH base AS (
    SELECT l.*, s.location_id, t.year, t.term,
           r.free_absences_per_term, r.notice_hours_required,
           (l.status = 'absent' AND (l.notice_given = 1 OR r.notice_hours_required = 0)) AS excused
    FROM lessons l
    JOIN students  s ON s.student_id = l.student_id
    JOIN terms     t ON l.lesson_date BETWEEN t.start_date AND t.end_date
    -- the location's rule in force on the lesson date (the latest one that had started)
    JOIN location_rules r
      ON r.location_id = s.location_id
     AND r.valid_from = (SELECT MAX(r2.valid_from) FROM location_rules r2
                         WHERE r2.location_id = s.location_id AND r2.valid_from <= l.lesson_date)
),
numbered AS (
    SELECT base.*,
           CASE WHEN excused THEN
               ROW_NUMBER() OVER (PARTITION BY student_id, year, term, excused
                                  ORDER BY lesson_date)
           END AS excused_no
    FROM base
)
SELECT lesson_id, student_id, location_id, year, term, lesson_date, start_time,
       minutes, price, status, notice_given, note, payment_outstanding,
       CASE
           WHEN status = 'teacher_cancelled'            THEN 0
           WHEN status = 'attended'                     THEN 1
           WHEN free_absences_per_term IS NULL          THEN 0
           WHEN excused AND excused_no <= free_absences_per_term THEN 0
           ELSE 1
       END AS is_charged,
       CASE
           WHEN status <> 'absent'                      THEN NULL
           WHEN free_absences_per_term IS NULL          THEN 'Free (no limit at this location)'
           WHEN NOT excused                             THEN 'Charged (less than 2 hours notice)'
           WHEN excused_no <= free_absences_per_term    THEN 'Free (notice given, within limit)'
           ELSE 'Charged (over free limit)'
       END AS absence_outcome
FROM numbered;

-- invoice_status: each invoice with what has been paid so far.
DROP VIEW IF EXISTS invoice_status;
CREATE VIEW invoice_status AS
SELECT i.*,
       COALESCE(SUM(p.amount), 0)                         AS paid,
       ROUND(i.amount - COALESCE(SUM(p.amount), 0), 2)    AS balance,
       MAX(p.payment_date)                                AS last_payment_date,
       CASE WHEN i.amount - COALESCE(SUM(p.amount), 0) < 0.01 THEN 'Paid'
            ELSE 'Unpaid' END                             AS status
FROM invoices i
LEFT JOIN payments p ON p.invoice_id = i.invoice_id
GROUP BY i.invoice_id;

-- student_balances: what each student owes right now.
DROP VIEW IF EXISTS student_balances;
CREATE VIEW student_balances AS
SELECT s.student_id, s.first_name || ' ' || s.last_name AS student_name,
       s.payment_schedule, s.payment_type,
       ROUND(COALESCE(SUM(ist.amount), 0), 2)  AS total_invoiced,
       ROUND(COALESCE(SUM(ist.paid), 0), 2)    AS total_paid,
       ROUND(COALESCE(SUM(ist.balance), 0), 2) AS balance_owing
FROM students s
LEFT JOIN invoice_status ist ON ist.student_id = s.student_id
GROUP BY s.student_id;
