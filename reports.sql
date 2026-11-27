-- Example reports for the studio database (version 2).
-- Run with:  sqlite3 studio.db < reports.sql

.headers on
.mode column

-- 1. Today's screen in the app: who is on, and do they owe money?
--    (change the date to any teaching day)
SELECT t.start_time, s.first_name || ' ' || s.last_name AS student, s.location_id,
       t.minutes, l.status, l.notice_given, l.note, l.payment_outstanding
FROM timetable t
JOIN students s ON s.student_id = t.student_id
LEFT JOIN lessons l ON l.student_id = t.student_id AND l.lesson_date = '2026-11-12'
WHERE t.weekday = (CAST(strftime('%w', '2026-11-12') AS INTEGER) + 6) % 7   -- 0 = Monday
  AND t.valid_from <= '2026-11-12' AND (t.valid_to IS NULL OR t.valid_to >= '2026-11-12')
ORDER BY t.start_time;

-- 2. Income earned by location and term (lessons actually charged)
SELECT year, term, location_id,
       COUNT(DISTINCT student_id)          AS students,
       ROUND(SUM(price * is_charged), 2)   AS earned
FROM lesson_charges
GROUP BY year, term, location_id
ORDER BY year, term, earned DESC;

-- 3. Money in: invoiced vs received per month (cash flow)
SELECT m.month,
       ROUND(COALESCE(i.invoiced, 0), 2) AS invoiced,
       ROUND(COALESCE(p.received, 0), 2) AS received
FROM (SELECT DISTINCT substr(issue_date, 1, 7) AS month FROM invoices
      UNION SELECT DISTINCT substr(payment_date, 1, 7) FROM payments) m
LEFT JOIN (SELECT substr(issue_date, 1, 7) AS month, SUM(amount) AS invoiced
           FROM invoices GROUP BY 1) i ON i.month = m.month
LEFT JOIN (SELECT substr(payment_date, 1, 7) AS month, SUM(amount) AS received
           FROM payments GROUP BY 1) p ON p.month = m.month
ORDER BY m.month;

-- 4. Who owes money right now, and how overdue
SELECT ist.student_id, s.first_name || ' ' || s.last_name AS student, ist.invoice_id,
       ist.due_date, ist.balance,
       CAST(julianday('2026-11-14') - julianday(ist.due_date) AS INTEGER) AS days_overdue
FROM invoice_status ist
JOIN students s ON s.student_id = ist.student_id
WHERE ist.status = 'Unpaid' AND ist.due_date < '2026-11-14'
ORDER BY days_overdue DESC;

-- 5. How quickly each family pays (average days from invoice to full payment)
SELECT s.student_id, s.first_name || ' ' || s.last_name AS student, s.payment_schedule,
       COUNT(*) AS paid_invoices,
       ROUND(AVG(julianday(ist.last_payment_date) - julianday(ist.issue_date)), 1) AS avg_days_to_pay
FROM invoice_status ist
JOIN students s ON s.student_id = ist.student_id
WHERE ist.status = 'Paid' AND s.payment_schedule <> 'Per lesson'
GROUP BY s.student_id
ORDER BY avg_days_to_pay DESC
LIMIT 10;

-- 6. Missed lessons by reason, and how often notice was given
SELECT REPLACE(note, ' again', '')                  AS reason,
       COUNT(*)                                     AS missed,
       ROUND(100.0 * AVG(notice_given), 0)          AS pct_with_notice,
       SUM(is_charged)                              AS charged
FROM lesson_charges
WHERE status = 'absent'
GROUP BY reason
ORDER BY missed DESC;

-- 7. The missed-lesson rule in action: outcomes at each location
SELECT location_id, absence_outcome, COUNT(*) AS lessons,
       ROUND(SUM(price), 2) AS value
FROM lesson_charges
WHERE status = 'absent'
GROUP BY location_id, absence_outcome
ORDER BY location_id, lessons DESC;

-- 8. Students with the lowest attendance
SELECT s.student_id, s.first_name || ' ' || s.last_name AS student, s.location_id,
       COUNT(*) AS lessons,
       SUM(l.status = 'absent') AS missed,
       ROUND(100.0 * SUM(l.status = 'attended') / COUNT(*), 1) AS attendance_pct
FROM lessons l
JOIN students s ON s.student_id = l.student_id
WHERE l.status IN ('attended', 'absent')
GROUP BY s.student_id
ORDER BY attendance_pct
LIMIT 10;

-- 9. Students by age group and grade (current students)
SELECT CASE WHEN (julianday('2026-11-14') - julianday(date_of_birth)) / 365.25 >= 18 THEN 'Adult'
            WHEN (julianday('2026-11-14') - julianday(date_of_birth)) / 365.25 >= 13 THEN 'Teen'
            ELSE 'Child' END AS age_group,
       cello_grade, COUNT(*) AS students
FROM students
WHERE end_date IS NULL
GROUP BY age_group, cello_grade
ORDER BY age_group, cello_grade;

-- 10. Lessons and income lost to teacher sick days
SELECT lesson_date, COUNT(*) AS lessons_cancelled, ROUND(SUM(price), 2) AS income_lost
FROM lessons
WHERE status = 'teacher_cancelled'
GROUP BY lesson_date;

-- 11. Late payment warning: more than 14 days past a due date (as at 2026-11-14)
WITH paid AS (SELECT invoice_id, SUM(amount) AS paid FROM payments
              WHERE payment_date <= '2026-11-14' GROUP BY invoice_id)
SELECT s.student_id, s.first_name || ' ' || s.last_name AS student,
       COALESCE(s.end_date, 'active') AS enrolment,
       ROUND(SUM(i.amount - COALESCE(p.paid, 0)), 2) AS overdue,
       CAST(julianday('2026-11-14') - julianday(MIN(i.due_date)) AS INTEGER) AS days_late
FROM invoices i
JOIN students s ON s.student_id = i.student_id
LEFT JOIN paid p ON p.invoice_id = i.invoice_id
WHERE i.due_date < '2026-11-14' AND i.amount - COALESCE(p.paid, 0) > 0.005
GROUP BY s.student_id
HAVING days_late > 14;

-- 12. Students discontinued for late payment
SELECT student_id, first_name || ' ' || last_name AS student, location_id, end_date
FROM students
WHERE notes LIKE 'Discontinued%';

-- 13. Payment types by location (cash only at home)
SELECT location_id, payment_type, COUNT(*) AS students
FROM students
GROUP BY location_id, payment_type;
