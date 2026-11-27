"""
reference_data.py - fixed settings for the studio: locations, school terms,
days with no lessons, and the choices offered in the app's drop-down lists.
"""

LOCATIONS = [
    # id,    name,                     $/hr, free misses/term, notice hours, cash allowed
    ("PLC",  "Pymble Ladies' College", 105,  2,    2,  0),
    ("WR",   "West Ryde",              52,   2,    2,  0),
    ("HOME", "Home studio",            100,  None, 0,  1),
]

TERMS = [
    (2025, 1, "2025-02-06", "2025-04-11"), (2025, 2, "2025-04-30", "2025-07-04"),
    (2025, 3, "2025-07-22", "2025-09-26"), (2025, 4, "2025-10-14", "2025-12-19"),
    (2026, 1, "2026-02-02", "2026-04-02"), (2026, 2, "2026-04-22", "2026-07-03"),
    (2026, 3, "2026-07-21", "2026-09-25"), (2026, 4, "2026-10-13", "2026-12-17"),
]

# Public holidays that fall in term time (no lessons). Teacher sick days are
# recorded in the app (Today screen), not here.
DAYS_OFF = [
    ("2025-06-09", "public_holiday"),          # King's Birthday
    ("2026-06-08", "public_holiday"),
]

# Quick-pick reasons for a missed lesson on the Today screen
ABSENCE_REASONS = ["Sick", "Forgot lesson", "Forgot cello to school", "School excursion",
                   "School camp", "Exams / study", "Family holiday", "Sport carnival",
                   "Doctor's appointment", "No-show, no reply", "Work commitment",
                   "Travelling for work"]

GRADES = ["Beginner", "AMEB Preliminary"] + [f"AMEB Grade {n}" for n in range(1, 9)]
PAYMENT_TYPES = ["Bank transfer", "Cash"]
PAYMENT_SCHEDULES = ["Termly", "Monthly", "Per lesson"]
LESSON_LENGTHS = [30, 45, 60]

# Minimum gap between lessons at different locations (travel time), in minutes
MIN_TRAVEL_MINUTES = 60

# A payment more than this many days past its due date shows a warning
LATE_PAYMENT_DAYS = 14


def load_into(con):
    """Fill the database with the fixed settings (safe to run again: existing
    rows are kept, and each location's cash rule is brought up to date)."""
    con.executemany("INSERT OR IGNORE INTO locations VALUES (?,?,?,?,?,?)", LOCATIONS)
    con.executemany("UPDATE locations SET cash_allowed = ? WHERE location_id = ?",
                    [(loc[5], loc[0]) for loc in LOCATIONS])
    con.executemany("INSERT OR IGNORE INTO terms VALUES (?,?,?,?)", TERMS)
    con.executemany("INSERT OR IGNORE INTO days_off VALUES (?,?)", DAYS_OFF)
    con.commit()
