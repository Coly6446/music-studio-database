"""
app.py - Music Studio desktop app: Today, Students, Timetable, Payments and Settings screens.

Run:  python3 app.py
(On Ubuntu, Tkinter may need installing first:  sudo apt install python3-tk)

All database work goes through studio_db.py; this file only handles the screens.
"""

import shutil
import sqlite3
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import messagebox, ttk

import reference_data as ref
import studio_db as db

HERE = Path(__file__).parent
DB_PATH = HERE / "studio.db"
BACKUP_DIR = HERE / "backups"
# The fake data stops on 2026-11-14, so payment warnings are worked out as at
# that date. When you start using the app for real, set DEMO_DATE = None
# and warnings will use today's date.
DEMO_DATE = date(2026, 11, 14)

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
TIMES = [f"{h:02d}:{m:02d}" for h in range(7, 21) for m in (0, 15, 30, 45)]


# ====================================================================== helpers
def open_database():
    """Open studio.db (creating it if needed) and take a daily backup."""
    new = not DB_PATH.exists()
    con = db.connect(DB_PATH)
    db.create_schema(con)
    ref.load_into(con)
    if not new:
        BACKUP_DIR.mkdir(exist_ok=True)
        backup = BACKUP_DIR / f"studio_{date.today().isoformat()}.db"
        if not backup.exists():
            shutil.copy2(DB_PATH, backup)
    return con


def payments_as_at():
    return DEMO_DATE or date.today()


def end_time(start, minutes):
    h, m = map(int, start.split(":"))
    total = h * 60 + m + int(minutes)
    return f"{total // 60:02d}:{total % 60:02d}"


def show_error(parent, message):
    messagebox.showerror("Please check", message, parent=parent)


class Dialog(tk.Toplevel):
    """Base for pop-up forms: stays on top and blocks the main window until closed."""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.title(title)
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        self.body = ttk.Frame(self, padding=14)
        self.body.grid(sticky="nsew")
        self.row = 0
        self.bind("<Escape>", lambda e: self.destroy())

    def add_field(self, label, widget):
        ttk.Label(self.body, text=label).grid(row=self.row, column=0, sticky="w", pady=3, padx=(0, 10))
        widget.grid(row=self.row, column=1, sticky="ew", pady=3)
        self.row += 1
        return widget

    def add_buttons(self, save_text, on_save):
        bar = ttk.Frame(self.body)
        bar.grid(row=self.row, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(bar, text=save_text, command=on_save).pack(side="right")
        self.bind("<Return>", lambda e: on_save())

    def show(self):
        try:
            self.wait_visibility()      # some Linux desktops need the window shown first
            self.grab_set()
        except tk.TclError:
            pass
        self.wait_window()


# ====================================================================== student form
class StudentForm(Dialog):
    """Add a new student, or edit an existing one."""

    def __init__(self, app, student=None):
        super().__init__(app, "Edit student" if student else "Add student")
        self.app, self.student, self.saved_id = app, student, None
        self.locations = {l["name"]: l for l in db.list_locations(app.con)}
        today = date.today().isoformat()

        self.first = self.add_field("First name *", ttk.Entry(self.body, width=32))
        self.last = self.add_field("Last name *", ttk.Entry(self.body, width=32))
        self.dob = self.add_field("Date of birth * (YYYY-MM-DD)", ttk.Entry(self.body, width=32))
        self.grade = self.add_field("Cello grade *", ttk.Combobox(
            self.body, values=db.grade_names(app.con), state="readonly", width=30))
        self.location = self.add_field("Location *", ttk.Combobox(
            self.body, values=list(self.locations), state="readonly"))
        self.rate = self.add_field("Rate per hour ($) *", ttk.Entry(self.body, width=32))
        self.ptype = self.add_field("Payment type *", ttk.Combobox(
            self.body, values=ref.PAYMENT_TYPES, state="readonly"))
        self.ptype_note = ttk.Label(self.body, foreground="#555")
        self.add_field("", self.ptype_note)
        self.schedule = self.add_field("Payment schedule *", ttk.Combobox(
            self.body, values=ref.PAYMENT_SCHEDULES, state="readonly"))
        self.start = self.add_field("Start date * (YYYY-MM-DD)", ttk.Entry(self.body, width=32))
        self.contact = self.add_field("Contact name", ttk.Entry(self.body, width=32))
        self.email = self.add_field("Contact email", ttk.Entry(self.body, width=32))
        self.phone = self.add_field("Contact phone", ttk.Entry(self.body, width=32))
        self.notes = self.add_field("Notes", ttk.Entry(self.body, width=32))
        self.location.bind("<<ComboboxSelected>>", self.location_changed)

        if student:
            s = student
            for widget, value in [(self.first, s["first_name"]), (self.last, s["last_name"]),
                                  (self.dob, s["date_of_birth"]), (self.rate, f"{s['rate_per_hour']:g}"),
                                  (self.start, s["start_date"]), (self.contact, s["contact_name"]),
                                  (self.email, s["contact_email"]), (self.phone, s["contact_phone"]),
                                  (self.notes, s["notes"])]:
                widget.insert(0, value or "")
            self.grade.set(s["cello_grade"])
            self.location.set(next(n for n, l in self.locations.items()
                                   if l["location_id"] == s["location_id"]))
            self.ptype.set(s["payment_type"])
            self.schedule.set(s["payment_schedule"])
            self.update_payment_choices()
        else:
            self.grade.set(db.grade_names(app.con)[0])
            self.ptype.set("Bank transfer")
            self.schedule.set("Termly")
            self.start.insert(0, today)

        self.add_buttons("Save", self.save)
        self.first.focus_set()

    def location_changed(self, _event=None):
        """Fill in the location's usual rate (it can still be changed)."""
        loc = self.locations[self.location.get()]
        self.rate.delete(0, "end")
        self.rate.insert(0, f"{loc['hourly_rate']:g}")
        self.update_payment_choices()

    def update_payment_choices(self):
        """Only offer the payment types this location allows."""
        loc = self.locations[self.location.get()]
        allowed = db.allowed_payment_types(self.app.con, loc["location_id"])
        self.ptype.config(values=allowed)
        if self.ptype.get() not in allowed:
            self.ptype.set(allowed[0])
        if len(allowed) == 1:
            self.ptype.config(state="disabled")
            self.ptype_note.config(text=f"{loc['name']}: {allowed[0].lower()} only")
        else:
            self.ptype.config(state="readonly")
            self.ptype_note.config(text="")

    def save(self):
        try:
            first, last = self.first.get().strip(), self.last.get().strip()
            if not first or not last:
                raise ValueError("First and last name are required.")
            dob = db.parse_date(self.dob.get(), "Date of birth")
            start = db.parse_date(self.start.get(), "Start date")
            if dob >= date.today():
                raise ValueError("Date of birth must be in the past.")
            if not self.location.get():
                raise ValueError("Choose a location.")
            try:
                rate = float(self.rate.get())
            except ValueError:
                raise ValueError("Rate per hour must be a number, e.g. 105.")
            if rate <= 0:
                raise ValueError("Rate per hour must be more than 0.")
            email = self.email.get().strip()
            if email and "@" not in email:
                raise ValueError("That email address doesn't look right.")
            location_id = self.locations[self.location.get()]["location_id"]
            if self.ptype.get() not in db.allowed_payment_types(self.app.con, location_id):
                raise ValueError(f"Students at {self.location.get()} must pay by bank transfer.")
        except ValueError as e:
            return show_error(self, str(e))

        fields = dict(
            first_name=first, last_name=last, date_of_birth=dob, cello_grade=self.grade.get(),
            location_id=self.locations[self.location.get()]["location_id"], rate_per_hour=rate,
            payment_type=self.ptype.get(), payment_schedule=self.schedule.get(), start_date=start,
            contact_name=self.contact.get().strip() or None, contact_email=email or None,
            contact_phone=self.phone.get().strip() or None, notes=self.notes.get().strip() or None)
        try:
            if self.student:
                db.update_student(self.app.con, self.student["student_id"], **fields)
                self.saved_id = self.student["student_id"]
            else:
                self.saved_id = db.add_student(self.app.con, **fields)
            self.app.con.commit()
        except sqlite3.Error as e:
            self.app.con.rollback()
            return show_error(self, f"Couldn't save: {e}")
        self.destroy()


# ====================================================================== end enrolment
class EndEnrolmentForm(Dialog):
    def __init__(self, app, student):
        super().__init__(app, "End enrolment")
        self.app, self.student, self.saved = app, student, False
        ttk.Label(self.body, text=f"{student['first_name']} {student['last_name']} will stop "
                                  f"lessons after this date.").grid(row=0, column=0, columnspan=2,
                                                                     sticky="w", pady=(0, 8))
        self.row = 1
        self.end = self.add_field("Last lesson date (YYYY-MM-DD)", ttk.Entry(self.body, width=24))
        self.end.insert(0, date.today().isoformat())
        self.reason = self.add_field("Reason (optional)", ttk.Entry(self.body, width=24))
        self.add_buttons("End enrolment", self.save)

    def save(self):
        try:
            end = db.parse_date(self.end.get(), "Last lesson date")
            if end.isoformat() < self.student["start_date"]:
                raise ValueError("The last lesson can't be before the student started.")
        except ValueError as e:
            return show_error(self, str(e))
        db.end_enrolment(self.app.con, self.student["student_id"], end,
                         self.reason.get().strip() or None)
        self.app.con.commit()
        self.saved = True
        self.destroy()


# ====================================================================== slot form
class SlotForm(Dialog):
    """Give a student a weekly lesson time, or change their existing one."""

    def __init__(self, app, student_id=None):
        super().__init__(app, "Lesson time")
        self.app, self.saved = app, False
        self.students = {f"{s['first_name']} {s['last_name']} ({s['student_id']})": s
                         for s in db.list_students(app.con, include_left=False)}

        self.student = self.add_field("Student", ttk.Combobox(self.body, values=list(self.students),
                                                              state="readonly", width=34))
        self.current = ttk.Label(self.body, foreground="#555")
        self.add_field("Current lesson time", self.current)
        self.day = self.add_field("Day", ttk.Combobox(self.body, values=DAY_NAMES, state="readonly"))
        self.time = self.add_field("Start time", ttk.Combobox(self.body, values=TIMES, width=8))
        self.minutes = self.add_field("Length (minutes)", ttk.Combobox(
            self.body, values=ref.LESSON_LENGTHS, state="readonly", width=8))
        self.start = self.add_field("Starting from (YYYY-MM-DD)", ttk.Entry(self.body, width=14))

        ttk.Label(self.body, text="Already booked that day:").grid(row=self.row, column=0,
                                                                   columnspan=2, sticky="w",
                                                                   pady=(10, 2))
        self.row += 1
        self.booked = tk.Listbox(self.body, height=9, width=52, activestyle="none")
        self.booked.grid(row=self.row, column=0, columnspan=2, sticky="ew")
        self.row += 1

        self.student.bind("<<ComboboxSelected>>", self.student_changed)
        self.day.bind("<<ComboboxSelected>>", lambda e: self.show_booked())
        self.start.bind("<FocusOut>", lambda e: self.show_booked())

        self.minutes.set(45)
        self.time.set("16:00")
        self.start.insert(0, date.today().isoformat())
        if student_id:
            key = next((k for k, s in self.students.items() if s["student_id"] == student_id), None)
            if key:
                self.student.set(key)
                self.student_changed()
        self.add_buttons("Save lesson time", self.save)

    def chosen(self):
        return self.students.get(self.student.get())

    def student_changed(self, _event=None):
        s = self.chosen()
        slot = db.current_slot(self.app.con, s["student_id"])
        if slot:
            self.current.config(text=f"{DAY_NAMES[slot['weekday']]} {slot['start_time']}, "
                                     f"{slot['minutes']} min (since {slot['valid_from']})")
            self.day.set(DAY_NAMES[slot["weekday"]])
            self.time.set(slot["start_time"])
            self.minutes.set(slot["minutes"])
        else:
            self.current.config(text="None yet")
            if s["start_date"] > date.today().isoformat():
                self.start.delete(0, "end")
                self.start.insert(0, s["start_date"])
        self.show_booked()

    def show_booked(self):
        """List the other lessons on the chosen day, so free gaps are easy to see."""
        self.booked.delete(0, "end")
        if not self.day.get():
            return
        try:
            on = db.parse_date(self.start.get())
        except ValueError:
            return
        weekday = DAY_NAMES.index(self.day.get())
        me = self.chosen()["student_id"] if self.chosen() else None
        rows = [r for r in db.timetable_on(self.app.con, on)
                if r["weekday"] == weekday and r["student_id"] != me]
        for r in rows:
            self.booked.insert("end", f"{r['start_time']}-{end_time(r['start_time'], r['minutes'])}"
                                      f"   {r['student_name']}  ({r['location_id']})")
        if not rows:
            self.booked.insert("end", "(nothing booked - the whole day is free)")

    def save(self):
        s = self.chosen()
        try:
            if not s:
                raise ValueError("Choose a student.")
            if not self.day.get():
                raise ValueError("Choose a day.")
            if self.time.get() not in TIMES:
                raise ValueError("Start time must be on the quarter hour, between 07:00 and 20:45.")
            start = db.parse_date(self.start.get(), "Starting from")
            if start.isoformat() < s["start_date"]:
                raise ValueError(f"This student starts on {s['start_date']}.")
        except ValueError as e:
            return show_error(self, str(e))

        weekday, minutes = DAY_NAMES.index(self.day.get()), int(self.minutes.get())
        clash = db.find_clash(self.app.con, weekday, self.time.get(), minutes, start,
                              ignore_student=s["student_id"], location_id=s["location_id"])
        if clash:
            other = (f"{clash['student_name']} ({clash['location_id']}): "
                     f"{DAY_NAMES[clash['weekday']]} {clash['start_time']}-"
                     f"{end_time(clash['start_time'], clash['minutes'])}")
            if clash["reason"] == "travel":
                return show_error(self, f"Not enough travel time. You need at least "
                                        f"{db.MIN_TRAVEL_MINUTES} minutes between lessons at "
                                        f"different locations, but this is only "
                                        f"{clash['gap']} minutes from {other}.")
            return show_error(self, f"That clashes with {other}.")
        try:
            if db.current_slot(self.app.con, s["student_id"]):
                db.change_slot(self.app.con, s["student_id"], weekday, self.time.get(), minutes, start)
            else:
                db.add_slot(self.app.con, s["student_id"], weekday, self.time.get(), minutes, start)
            self.app.con.commit()
        except (ValueError, sqlite3.Error) as e:
            self.app.con.rollback()
            return show_error(self, str(e))
        self.saved = True
        self.destroy()



# ====================================================================== today tab
class ScrollFrame(ttk.Frame):
    """A frame with a vertical scrollbar; put widgets in .inner."""

    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=bar.set)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(
            self.window, width=e.width))
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        # Mouse wheel scrolls the list while the pointer is over it (Windows, Mac and Linux)
        self.canvas.bind("<Enter>", lambda e: self._wheel(True))
        self.canvas.bind("<Leave>", lambda e: self._wheel(False))

    def _wheel(self, on):
        if on:
            self.canvas.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(
                int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units"))
            self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))
            self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))
        else:
            for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.canvas.unbind_all(ev)


class LessonRow:
    """One student on the Today screen. Every change is saved straight away."""

    def __init__(self, tab, parent, row, slot, d):
        self.tab, self.con, self.slot, self.d = tab, tab.app.con, slot, d
        self.sid = slot["student_id"]
        self.price = round(slot["rate_per_hour"] * slot["minutes"] / 60, 2)
        existing = db.lesson_on(self.con, self.sid, d)
        overdue = db.amount_overdue(self.con, self.sid, d) > 0

        self.status = tk.StringVar(value=existing["status"] if existing else "")
        self.notice = tk.BooleanVar(value=bool(existing["notice_given"]) if existing else False)
        self.outstanding = tk.BooleanVar(
            value=bool(existing["payment_outstanding"]) if existing else overdue)
        self.saved_note = (existing["note"] if existing else None) or ""

        pad = {"padx": 6, "pady": 5}
        ttk.Label(parent, text=f"{slot['start_time']}-{end_time(slot['start_time'], slot['minutes'])}"
                  ).grid(row=row, column=0, sticky="nw", **pad)
        who = ttk.Frame(parent)
        who.grid(row=row, column=1, sticky="nw", **pad)
        name = ttk.Label(who, text=f"{slot['first_name']} {slot['last_name']}", font=tab.bold,
                         cursor="hand2")
        name.pack(anchor="w")
        name.bind("<Button-1>", lambda e: self.tab.open_history(self.sid))
        ttk.Label(who, text=f"{slot['location_id']} · {slot['minutes']} min · ${self.price:.2f}",
                  foreground="#666").pack(anchor="w")

        buttons = ttk.Frame(parent)
        buttons.grid(row=row, column=2, sticky="nw", **pad)
        # Toolbutton style: each choice looks like a button that stays pressed (and coloured) when chosen
        self.radios = [ttk.Radiobutton(buttons, text=text, value=value, variable=self.status,
                                       command=self.status_changed, style=style, width=9)
                       for text, value, style in (("Attended", "attended", "Attended.Toolbutton"),
                                                  ("Absent", "absent", "Absent.Toolbutton"))]
        for r in self.radios:
            r.pack(side="left", padx=(0, 6))

        hours = db.location_rules_on(self.con, slot["location_id"], d)["notice_hours_required"]
        self.notice_box = ttk.Checkbutton(parent, text=f"{hours}+ hours notice" if hours else "Gave notice",
                                          variable=self.notice, command=self.save)
        self.notice_box.grid(row=row, column=3, sticky="nw", **pad)

        self.note = ttk.Combobox(parent, values=ref.ABSENCE_REASONS, width=26)
        self.note.insert(0, self.saved_note)
        self.note.grid(row=row, column=4, sticky="nw", **pad)
        self.note.bind("<<ComboboxSelected>>", self.reason_picked)
        self.note.bind("<Return>", lambda e: self.note_typed())
        self.note.bind("<FocusOut>", lambda e: self.note_typed())

        pay = ttk.Frame(parent)
        pay.grid(row=row, column=5, sticky="nw", **pad)
        ttk.Checkbutton(pay, text="Payment outstanding", variable=self.outstanding,
                        command=self.save).pack(anchor="w")
        late = tab.late.get(self.sid)
        if late:
            tk.Label(pay, text=f"⚠ {late['days_late']} days late (${late['amount_overdue']:,.2f})",
                     fg="#9b1c1c").pack(anchor="w")

        record = ttk.Frame(parent)
        record.grid(row=row, column=6, sticky="nw", **pad)
        self.status_label = tk.Label(record, font=tab.bold, anchor="w", width=34)
        self.status_label.pack(anchor="w")
        self.result = ttk.Label(record, foreground="#555")
        self.result.pack(anchor="w")
        actions = ttk.Frame(parent)
        actions.grid(row=row, column=7, sticky="nw", **pad)
        self.clear_button = ttk.Button(actions, text="Clear", width=7, command=self.clear)
        self.clear_button.pack(anchor="w")
        ttk.Button(actions, text="History", width=7,
                   command=lambda: self.tab.open_history(self.sid)).pack(anchor="w", pady=(3, 0))
        self.update_look()

    # ---- reacting to clicks
    def status_changed(self):
        if self.status.get() == "attended":
            self.notice.set(False)
            self.note.delete(0, "end")
        elif not self.note.get():
            self.note.focus_set()           # ready to pick a reason
        self.save()

    def reason_picked(self, _event=None):
        """A quick-pick reason: add 'again' if it happened earlier this term, and mark absent."""
        text = db.note_with_again(self.con, self.sid, self.d, self.note.get())
        self.note.set(text)
        if self.status.get() != "absent":
            self.status.set("absent")
        self.save()

    def note_typed(self):
        if self.note.get().strip() != self.saved_note and self.status.get() == "absent":
            self.save()

    def clear(self):
        db.delete_lesson(self.con, self.sid, self.d)
        self.con.commit()
        self.status.set("")
        self.notice.set(False)
        self.note.delete(0, "end")
        self.saved_note = ""
        self.outstanding.set(db.amount_overdue(self.con, self.sid, self.d) > 0)
        self.update_look()
        self.tab.update_summary()
        self.tab.update_backlog()

    # ---- saving
    def save(self):
        status = self.status.get()
        if not status:                        # nothing to save until attended/absent is chosen
            self.update_look()
            return
        try:
            db.save_lesson(self.con, self.slot, self.d, status, self.notice.get(),
                           self.note.get(), self.outstanding.get())
            self.con.commit()
        except (ValueError, sqlite3.Error) as e:
            self.con.rollback()
            return show_error(self.tab, f"Couldn't save: {e}")
        self.saved_note = self.note.get().strip() if status == "absent" else ""
        self.update_look()
        self.tab.update_summary()
        self.tab.update_backlog()

    def update_look(self):
        status = self.status.get()
        cancelled = status == "teacher_cancelled"
        for r in self.radios:
            r.config(state="disabled" if cancelled else "normal")
        self.notice_box.config(state="normal" if status == "absent" else "disabled")
        self.note.config(state="disabled" if status in ("attended", "teacher_cancelled") else "normal")
        self.clear_button.config(state="disabled" if cancelled or not status else "normal")
        if not status:
            self.status_label.config(text="\u2013 Not recorded", fg="#888")
            self.result.config(text="")
            return
        lesson = db.lesson_on(self.con, self.sid, self.d)
        row = self.con.execute("SELECT is_charged, absence_outcome FROM lesson_charges "
                               "WHERE lesson_id = ?", (lesson["lesson_id"],)).fetchone()
        saved = datetime.fromisoformat(lesson["recorded_at"]).strftime("%d %b %H:%M").lstrip("0")
        if cancelled:
            self.status_label.config(text="Cancelled: teacher sick", fg="#475569")
            charge = "Free"
        elif status == "attended":
            self.status_label.config(text="\u2713 Attended", fg="#1a7f37")
            charge = f"Charged ${self.price:.2f}"
        else:
            parts = ["\u2717 Absent"] + ([lesson["note"]] if lesson["note"] else []) + \
                    (["notice given"] if lesson["notice_given"] else [])
            self.status_label.config(text=" \u00b7 ".join(parts), fg="#b42318")
            charge = row["absence_outcome"].replace("Charged", f"Charged ${self.price:.2f}")
        self.result.config(text=f"{charge}  \u00b7  saved {saved}")


class HistoryDialog(Dialog):
    """Every lesson recorded for one student, with a filter and a summary.
    Double-click a lesson to open that day on the Today screen."""

    def __init__(self, app, student_id, around, on_pick):
        s = db.get_student(app.con, student_id)
        super().__init__(app, f"Lesson history: {s['first_name']} {s['last_name']}")
        self.resizable(True, True)
        self.app, self.sid, self.on_pick = app, student_id, on_pick
        self.tw = db.term_week(app.con, around) or db.term_week(
            app.con, db.next_teaching_day(app.con, around, -1) or around)

        top = ttk.Frame(self.body)
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Show:").pack(side="left")
        choices = ["All lessons"]
        if self.tw:
            choices = [f"Term {self.tw[1]} {self.tw[0]}", f"All of {self.tw[0]}", "All lessons"]
        self.filter = ttk.Combobox(top, values=choices, state="readonly", width=16)
        self.filter.set(choices[0])
        self.filter.pack(side="left", padx=6)
        self.filter.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.totals = ttk.Label(self.body, foreground="#555")
        self.totals.grid(row=1, column=0, sticky="w", pady=(8, 4))

        cols = [("date", "Date", 110), ("status", "Status", 100), ("notice", "Notice", 60),
                ("note", "Note", 170), ("charge", "Charge", 230), ("owing", "Owing", 60)]
        self.tree = ttk.Treeview(self.body, columns=[c[0] for c in cols], show="headings", height=16)
        for key, title, width in cols:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w")
        self.tree.tag_configure("absent", foreground="#b42318")
        self.tree.tag_configure("cancelled", foreground="#64748b")
        self.tree.grid(row=2, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", lambda e: self.pick())
        ttk.Label(self.body, text="Double-click a lesson to open that day.", foreground="#777"
                  ).grid(row=3, column=0, sticky="w", pady=(6, 0))
        bar = ttk.Frame(self.body)
        bar.grid(row=4, column=0, sticky="e", pady=(8, 0))
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")
        self.refresh()

    def refresh(self):
        choice = self.filter.get()
        year = term = None
        if choice.startswith("Term"):
            year, term = self.tw[0], self.tw[1]
        elif choice.startswith("All of"):
            year = self.tw[0]
        lessons = db.lesson_history(self.app.con, self.sid, year, term)
        self.tree.delete(*self.tree.get_children())
        for l in lessons:
            status = {"attended": "✓ Attended", "absent": "✗ Absent",
                      "teacher_cancelled": "Cancelled"}[l["status"]]
            charge = (f"Charged ${l['price']:.2f}" if l["status"] == "attended"
                      else "Free (teacher sick)" if l["status"] == "teacher_cancelled"
                      else l["absence_outcome"].replace("Charged", f"Charged ${l['price']:.2f}"))
            tag = {"absent": ("absent",), "teacher_cancelled": ("cancelled",)}.get(l["status"], ())
            self.tree.insert("", "end", iid=l["lesson_date"], tags=tag, values=(
                date.fromisoformat(l["lesson_date"]).strftime("%a %d %b %Y"), status,
                "Yes" if l["notice_given"] else "", l["note"] or "", charge,
                "Yes" if l["payment_outstanding"] else ""))
        attended = sum(l["status"] == "attended" for l in lessons)
        absent = [l for l in lessons if l["status"] == "absent"]
        free = sum(not l["is_charged"] for l in absent)
        charged = sum(l["price"] * l["is_charged"] for l in lessons)
        self.totals.config(text=f"{len(lessons)} lessons  ·  {attended} attended  ·  "
                                f"{len(absent)} absent ({free} free)  ·  ${charged:,.2f} charged")

    def pick(self):
        sel = self.tree.selection()
        if sel:
            self.destroy()
            self.on_pick(date.fromisoformat(sel[0]))


class TodayTab(ttk.Frame):
    """The daily screen: tick off each student as their lesson happens."""

    def __init__(self, app):
        super().__init__(app.notebook, padding=10)
        self.app, self.rows, self.late = app, [], {}
        self.bold = tkfont.nametofont("TkDefaultFont").copy()
        self.bold.configure(weight="bold")
        self.day = date.today()
        style = ttk.Style(self)
        for name, fill, text in (("Attended.Toolbutton", "#c9f0d3", "#14532d"),
                                 ("Absent.Toolbutton", "#fbd5d0", "#7f1d1d")):
            style.configure(name, padding=(8, 3), anchor="center")
            style.map(name, background=[("selected", fill), ("active", "#e5e7eb")],
                      foreground=[("selected", text)], relief=[("selected", "sunken")])

        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Button(top, text="◀", width=3, command=lambda: self.step(-1)).pack(side="left")
        self.date_entry = ttk.Entry(top, width=12)
        self.date_entry.pack(side="left", padx=4)
        self.date_entry.bind("<Return>", lambda e: self.go_to_typed())
        ttk.Button(top, text="▶", width=3, command=lambda: self.step(1)).pack(side="left")
        ttk.Button(top, text="Today", command=lambda: self.show(date.today())).pack(side="left", padx=6)
        self.heading = ttk.Label(top, font=self.bold)
        self.heading.pack(side="left", padx=10)
        self.sick_button = ttk.Button(top, command=self.toggle_sick)
        self.sick_button.pack(side="right")

        self.summary = ttk.Label(self, foreground="#555")
        self.summary.pack(fill="x", pady=(8, 0))
        self.backlog = ttk.Frame(self)
        self.backlog_label = tk.Label(self.backlog, bg="#fff4e5", fg="#8a4b00", anchor="w", padx=8)
        self.backlog_label.pack(side="left", fill="x", expand=True)
        self.backlog_button = ttk.Button(self.backlog, text="Go to the first one")
        self.backlog_button.pack(side="right")

        self.list = ScrollFrame(self)
        self.list.pack(fill="both", expand=True, pady=(8, 0))
        self.empty = ttk.Label(self.list.inner, foreground="#666", padding=20)

    # ---- moving between days
    def show(self, d):
        self.day = d
        self.refresh()

    def step(self, direction):
        nxt = db.next_teaching_day(self.app.con, self.day, direction)
        if nxt:
            self.show(nxt)
        else:
            show_error(self, "No teaching days found that way.")

    def go_to_typed(self):
        try:
            self.show(db.parse_date(self.date_entry.get(), "Date"))
        except ValueError as e:
            show_error(self, str(e))

    # ---- drawing the day
    def refresh(self):
        con, d = self.app.con, self.day
        self.date_entry.delete(0, "end")
        self.date_entry.insert(0, d.isoformat())
        for r in self.rows:
            for w in r.widgets:
                w.destroy()
        self.rows = []
        self.empty.grid_forget()

        tw = db.term_week(con, d)
        when = d.strftime("%A %d %B %Y").replace(" 0", " ")
        self.heading.config(text=f"{when}   –   Term {tw[1]}, Week {tw[2]}" if tw else when)
        day_off = db.is_day_off(con, d)
        self.sick_button.config(text="Undo teacher sick day" if day_off == "teacher_sick"
                                else "Teacher sick today")
        slots = db.slots_on(con, d) if tw and day_off != "public_holiday" else []
        self.sick_button.config(state="normal" if slots else "disabled")

        if not tw:
            self.empty.config(text="School holidays: no lessons.")
        elif day_off == "public_holiday":
            self.empty.config(text="Public holiday: no lessons.")
        elif not slots:
            self.empty.config(text=f"No lessons timetabled on a {d.strftime('%A')}.")
        if not slots:
            self.empty.grid(row=0, column=0, columnspan=8, sticky="w")

        self.late = {r["student_id"]: r for r in db.late_payers(con, d)}
        for i, slot in enumerate(slots):
            before = set(self.list.inner.grid_slaves())
            row = LessonRow(self, self.list.inner, i, slot, d)
            row.widgets = [w for w in self.list.inner.grid_slaves() if w not in before]
            self.rows.append(row)
        self.update_summary()
        self.update_backlog()

    def update_summary(self):
        if not self.rows:
            self.summary.config(text="")
            return
        done = [r for r in self.rows if r.status.get()]
        absent = [r for r in done if r.status.get() == "absent"]
        if len(done) == len(self.rows):
            self.summary.config(text=f"\u2713 Day complete: all {len(self.rows)} lessons recorded  "
                                     f"\u00b7  {len(absent)} absent", foreground="#1a7f37")
        else:
            self.summary.config(text=f"{len(self.rows)} students  \u00b7  {len(done)} recorded  "
                                     f"\u00b7  {len(self.rows) - len(done)} to go  \u00b7  "
                                     f"{len(absent)} absent", foreground="#555")

    def update_backlog(self):
        """Warn about past teaching days (in the last 90 days) not fully recorded."""
        today = date.today()
        missing = db.unrecorded_days(self.app.con, today, since=today - timedelta(days=90))
        if missing:
            first = missing[0][0]
            n = sum(c for _, c in missing)
            self.backlog_label.config(text=f"⚠  {n} lessons on {len(missing)} earlier day(s) "
                                           f"aren't recorded yet, starting {first.strftime('%a %d %b')}.")
            self.backlog_button.config(command=lambda: self.show(first))
            self.backlog.pack(fill="x", pady=(6, 0), before=self.list)
        else:
            self.backlog.pack_forget()

    def open_history(self, student_id):
        HistoryDialog(self.app, student_id, self.day, on_pick=self.show).show()

    # ---- teacher sick
    def toggle_sick(self):
        con, d = self.app.con, self.day
        if db.is_day_off(con, d) == "teacher_sick":
            if not messagebox.askyesno("Undo sick day", "Remove the teacher sick day? The cancelled "
                                       "lessons will go back to 'not recorded'.", parent=self):
                return
            db.set_teacher_sick(con, d, False)
        else:
            recorded = [r for r in self.rows if r.status.get() not in ("", "teacher_cancelled")]
            msg = f"Cancel all {len(self.rows)} lessons on this day? They won't be charged."
            if recorded:
                msg += f"\n\n{len(recorded)} lessons already recorded will be changed to cancelled."
            if not messagebox.askyesno("Teacher sick", msg, parent=self):
                return
            db.set_teacher_sick(con, d, True)
        con.commit()
        self.refresh()

# ====================================================================== students tab
class StudentsTab(ttk.Frame):
    COLUMNS = [("id", "ID", 60), ("name", "Name", 170), ("age", "Age", 45),
               ("grade", "Grade", 120), ("location", "Location", 160),
               ("lesson", "Lesson time", 150), ("schedule", "Pays", 90),
               ("ptype", "Payment type", 100), ("payment", "Payment", 150),
               ("status", "Status", 120)]

    def __init__(self, app):
        super().__init__(app.notebook, padding=10)
        self.app = app

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="Search:").pack(side="left")
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *a: self.refresh())
        ttk.Entry(top, textvariable=self.search, width=24).pack(side="left", padx=(4, 16))
        self.show_left = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Show students who have left", variable=self.show_left,
                        command=self.refresh).pack(side="left")
        self.count = ttk.Label(top, foreground="#555")
        self.count.pack(side="right")

        self.banner = tk.Label(self, bg="#fde2e1", fg="#9b1c1c", anchor="w", padx=8, pady=4)

        self.tree = ttk.Treeview(self, columns=[c[0] for c in self.COLUMNS], show="headings",
                                 selectmode="browse")
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w")
        self.scroll = scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.tag_configure("left", foreground="#999")
        self.tree.tag_configure("late", background="#fde2e1", foreground="#9b1c1c")
        self.tree.tag_configure("overdue", foreground="#b45309")
        self.tree.bind("<Double-1>", lambda e: self.edit_student())

        buttons = ttk.Frame(self)
        buttons.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Add student", command=self.add_student).pack(side="left")
        ttk.Button(buttons, text="Edit student", command=self.edit_student).pack(side="left", padx=6)
        ttk.Button(buttons, text="Set lesson time", command=self.set_slot).pack(side="left")
        ttk.Button(buttons, text="End enrolment", command=self.end_enrolment).pack(side="right")

        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        today = date.today().isoformat()
        text = self.search.get().strip().lower()
        shown = 0
        overdue = {r["student_id"]: r for r in db.overdue_by_student(self.app.con, payments_as_at())}
        late = [r for r in overdue.values() if r["days_late"] > ref.LATE_PAYMENT_DAYS]
        if late:
            names = ", ".join(f"{r['student_name']} ({r['days_late']} days, ${r['amount_overdue']:,.2f})"
                              for r in late)
            self.banner.config(text=f"\u26a0  More than {ref.LATE_PAYMENT_DAYS} days late with "
                                    f"payment: {names}")
            self.banner.pack(fill="x", pady=(0, 8), before=self.scroll)
        else:
            self.banner.pack_forget()
        for s in db.list_students(self.app.con, include_left=self.show_left.get()):
            name = f"{s['first_name']} {s['last_name']}"
            if text and text not in name.lower():
                continue
            slot = db.current_slot(self.app.con, s["student_id"])
            lesson = (f"{db.WEEKDAYS[slot['weekday']]} {slot['start_time']} ({slot['minutes']}m)"
                      if slot else "-")
            if s["end_date"]:
                status = f"Left {s['end_date']}"
            elif s["start_date"] > today:
                status = f"Starts {s['start_date']}"
            else:
                status = "Active"
            o = overdue.get(s["student_id"])
            if not o:
                payment, tags = "Up to date", ()
            elif o["days_late"] > ref.LATE_PAYMENT_DAYS:
                payment, tags = f"\u26a0 {o['days_late']} days late (${o['amount_overdue']:,.2f})", ("late",)
            else:
                payment, tags = f"Overdue {o['days_late']} days (${o['amount_overdue']:,.2f})", ("overdue",)
            if s["end_date"] and not o:
                tags = ("left",)
            self.tree.insert("", "end", iid=s["student_id"], tags=tags,
                             values=(s["student_id"], name, db.age_on(s["date_of_birth"], today),
                                     s["cello_grade"], s["location_name"], lesson,
                                     s["payment_schedule"], s["payment_type"], payment, status))
            shown += 1
        self.count.config(text=f"{shown} students")

    def selected(self):
        sel = self.tree.selection()
        if not sel:
            show_error(self, "Select a student in the list first.")
            return None
        return db.get_student(self.app.con, sel[0])

    def add_student(self):
        form = StudentForm(self.app)
        form.show()
        if form.saved_id:
            self.app.refresh_all()
            if self.tree.exists(form.saved_id):
                self.tree.selection_set(form.saved_id)
                self.tree.see(form.saved_id)
            if messagebox.askyesno("Lesson time", "Student added. Set their weekly lesson time now?",
                                   parent=self):
                self.set_slot(form.saved_id)

    def edit_student(self):
        s = self.selected()
        if s:
            form = StudentForm(self.app, s)
            form.show()
            if form.saved_id:
                self.app.refresh_all()

    def set_slot(self, student_id=None):
        if student_id is None:
            s = self.selected()
            if not s:
                return
            if s["end_date"]:
                return show_error(self, "This student has left.")
            student_id = s["student_id"]
        form = SlotForm(self.app, student_id)
        form.show()
        if form.saved:
            self.app.refresh_all()

    def end_enrolment(self):
        s = self.selected()
        if not s:
            return
        if s["end_date"]:
            return show_error(self, "This student has already left.")
        form = EndEnrolmentForm(self.app, s)
        form.show()
        if form.saved:
            self.app.refresh_all()


# ====================================================================== timetable tab
class TimetableTab(ttk.Frame):
    def __init__(self, app):
        super().__init__(app.notebook, padding=10)
        self.app = app

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="Timetable as at (YYYY-MM-DD):").pack(side="left")
        self.as_at = ttk.Entry(top, width=12)
        self.as_at.insert(0, date.today().isoformat())
        self.as_at.pack(side="left", padx=4)
        self.as_at.bind("<Return>", lambda e: self.refresh())
        ttk.Button(top, text="Show", command=self.refresh).pack(side="left")
        ttk.Label(top, text="   Location:").pack(side="left")
        self.loc = ttk.Combobox(top, values=["All"], state="readonly", width=8)
        self.loc.set("All")
        self.loc.pack(side="left", padx=4)
        self.loc.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.summary = ttk.Label(top, foreground="#555")
        self.summary.pack(side="right")

        cols = [("time", "Time", 110), ("student", "Student", 200), ("location", "Location", 90),
                ("length", "Length", 70)]
        self.tree = ttk.Treeview(self, columns=[c[0] for c in cols], show="tree headings",
                                 selectmode="browse")
        self.tree.heading("#0", text="Day")
        self.tree.column("#0", width=170)
        for key, title, width in cols:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w")
        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")
        self.tree.tag_configure("day", font=bold)
        self.tree.bind("<Double-1>", lambda e: self.change_slot())

        buttons = ttk.Frame(self)
        buttons.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Add lesson time", command=self.add_slot).pack(side="left")
        ttk.Button(buttons, text="Change selected lesson time",
                   command=self.change_slot).pack(side="left", padx=6)

        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)

    def refresh(self):
        try:
            on = db.parse_date(self.as_at.get(), "Timetable date")
        except ValueError as e:
            return show_error(self, str(e))
        self.tree.delete(*self.tree.get_children())
        codes = [l["location_id"] for l in db.list_locations(self.app.con)]
        self.loc.config(values=["All"] + codes)
        if self.loc.get() not in codes:
            self.loc.set("All")
        rows = [r for r in db.timetable_on(self.app.con, on)
                if self.loc.get() == "All" or r["location_id"] == self.loc.get()]
        total_minutes = 0
        for wd, day in enumerate(DAY_NAMES):
            todays = [r for r in rows if r["weekday"] == wd]
            if not todays:
                continue
            mins = sum(r["minutes"] for r in todays)
            total_minutes += mins
            parent = self.tree.insert("", "end", text=f"{day}  ({len(todays)} lessons, "
                                                      f"{mins / 60:g} h)", open=True, tags=("day",))
            for r in todays:
                self.tree.insert(parent, "end", iid=f"slot{r['slot_id']}",
                                 values=(f"{r['start_time']}-{end_time(r['start_time'], r['minutes'])}",
                                         r["student_name"], r["location_id"], f"{r['minutes']} min"))
        self.summary.config(text=f"{len(rows)} lessons a week, {total_minutes / 60:g} teaching hours")

    def add_slot(self):
        form = SlotForm(self.app)
        form.show()
        if form.saved:
            self.app.refresh_all()

    def change_slot(self):
        sel = self.tree.selection()
        if not sel or not sel[0].startswith("slot"):
            return show_error(self, "Select a lesson (not a day heading) first.")
        slot_id = int(sel[0][4:])
        student_id = self.app.con.execute("SELECT student_id FROM timetable WHERE slot_id = ?",
                                          (slot_id,)).fetchone()[0]
        form = SlotForm(self.app, student_id)
        form.show()
        if form.saved:
            self.app.refresh_all()


# ====================================================================== payments
def invoice_status_text(inv):
    """'Paid', 'Due in 5 days', 'Overdue 3 days' or '⚠ 18 days late' for an invoice row."""
    if inv["balance"] <= 0.005:
        return "Paid", "paid"
    days = inv["days_past_due"]
    if days > ref.LATE_PAYMENT_DAYS:
        return f"⚠ {days} days late", "late"
    if days > 0:
        return f"Overdue {days} day{'s' if days != 1 else ''}", "overdue"
    if days == 0:
        return "Due today", "due"
    return f"Due in {-days} day{'s' if days != -1 else ''}", "due"


class PaymentForm(Dialog):
    """Record a cash or bank transfer payment against one invoice."""

    def __init__(self, app, invoice, default_date):
        super().__init__(app, "Record payment")
        self.app, self.inv, self.saved = app, invoice, False
        info = (f"{invoice['student_name']}  ·  {invoice['invoice_id']}\n"
                f"{invoice['description']}\n"
                f"Invoice ${invoice['amount']:,.2f}, paid ${invoice['paid']:,.2f}, "
                f"owing ${invoice['balance']:,.2f}  (due {invoice['due_date']})")
        ttk.Label(self.body, text=info, justify="left").grid(row=0, column=0, columnspan=2,
                                                             sticky="w", pady=(0, 10))
        self.row = 1
        self.amount = self.add_field("Amount ($)", ttk.Entry(self.body, width=16))
        self.amount.insert(0, f"{invoice['balance']:.2f}")
        self.date = self.add_field("Date paid (YYYY-MM-DD)", ttk.Entry(self.body, width=16))
        self.date.insert(0, default_date.isoformat())
        methods = db.allowed_payment_types(app.con, invoice["location_id"])
        self.method = self.add_field("Method", ttk.Combobox(self.body, values=methods,
                                                            state="readonly", width=16))
        self.method.set(invoice["payment_type"] if invoice["payment_type"] in methods else methods[0])
        if len(methods) == 1:
            self.method.config(state="disabled")
        self.add_buttons("Save payment", self.save)
        self.amount.focus_set()

    def save(self):
        try:
            d = db.parse_date(self.date.get(), "Date paid")
            if d > date.today():
                raise ValueError("The payment date can't be in the future.")
            db.add_payment(self.app.con, self.inv["invoice_id"], d, self.amount.get().replace("$", "")
                           .replace(",", "").strip(), self.method.get())
            self.app.con.commit()
        except (ValueError, sqlite3.Error) as e:
            self.app.con.rollback()
            return show_error(self, str(e))
        self.saved = True
        self.destroy()


class PaymentsTab(ttk.Frame):
    """Who owes what: invoices with their payments, and recording payments."""

    COLUMNS = [("invoice", "Invoice", 150), ("student", "Student", 150), ("period", "Period", 80),
               ("due", "Due", 90), ("amount", "Amount", 80), ("paid", "Paid", 80),
               ("balance", "Owing", 80), ("status", "Status", 130)]

    def __init__(self, app):
        super().__init__(app.notebook, padding=10)
        self.app = app

        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="As at (YYYY-MM-DD):").pack(side="left")
        self.as_at = ttk.Entry(top, width=12)
        self.as_at.insert(0, payments_as_at().isoformat())
        self.as_at.pack(side="left", padx=4)
        self.as_at.bind("<Return>", lambda e: self.refresh())
        ttk.Button(top, text="Show", command=self.refresh).pack(side="left")
        ttk.Label(top, text="   Show:").pack(side="left")
        self.which = ttk.Combobox(top, values=["Unpaid invoices", "All invoices"], state="readonly",
                                  width=15)
        self.which.set("Unpaid invoices")
        self.which.pack(side="left", padx=4)
        self.which.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        ttk.Label(top, text="   Search:").pack(side="left")
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *a: self.refresh())
        ttk.Entry(top, textvariable=self.search, width=18).pack(side="left", padx=4)

        self.summary = tk.Label(self, anchor="w", padx=8, pady=4, bg="#eef2f7")
        self.summary.pack(fill="x", pady=(8, 8))

        self.tree = ttk.Treeview(self, columns=[c[0] for c in self.COLUMNS], show="headings",
                                 selectmode="browse", height=14)
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="e" if key in ("amount", "paid", "balance")
                             else "w")
        self.tree.tag_configure("late", background="#fde2e1", foreground="#9b1c1c")
        self.tree.tag_configure("overdue", foreground="#b45309")
        self.tree.tag_configure("paid", foreground="#6b7280")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.show_payments())
        self.tree.bind("<Double-1>", lambda e: self.record_payment())
        self.tree.pack(fill="both", expand=True)

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", pady=(8, 0))
        left = ttk.Frame(bottom)
        left.pack(side="left", fill="x", expand=True)
        self.payments_title = ttk.Label(left, text="Payments for the selected invoice", foreground="#555")
        self.payments_title.pack(anchor="w")
        self.payments = ttk.Treeview(left, columns=("date", "amount", "method"), show="headings",
                                     height=4, selectmode="browse")
        for key, title, width in (("date", "Date", 110), ("amount", "Amount", 90),
                                  ("method", "Method", 120)):
            self.payments.heading(key, text=title)
            self.payments.column(key, width=width, anchor="e" if key == "amount" else "w")
        self.payments.pack(anchor="w", fill="x")
        buttons = ttk.Frame(bottom)
        buttons.pack(side="right", anchor="n", padx=(12, 0))
        ttk.Button(buttons, text="Record payment", command=self.record_payment).pack(fill="x")
        ttk.Button(buttons, text="Delete selected payment",
                   command=self.delete_payment).pack(fill="x", pady=(6, 0))

    def as_at_date(self):
        return db.parse_date(self.as_at.get(), "As at date")

    def refresh(self):
        try:
            d = self.as_at_date()
        except ValueError as e:
            return show_error(self, str(e))
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.invoices = {}
        for inv in db.invoices_as_at(self.app.con, d, self.which.get() == "Unpaid invoices",
                                     self.search.get().strip() or None):
            text, tag = invoice_status_text(inv)
            if inv["end_date"] and inv["balance"] > 0.005:
                text += " (left)"
            self.invoices[inv["invoice_id"]] = inv
            self.tree.insert("", "end", iid=inv["invoice_id"], tags=(tag,), values=(
                inv["invoice_id"], inv["student_name"], inv["period"], inv["due_date"],
                f"${inv['amount']:,.2f}", f"${inv['paid']:,.2f}", f"${inv['balance']:,.2f}", text))
        m = db.money_summary(self.app.con, d)
        text = (f"Owed: ${m['owed']:,.2f} on {m['invoices']} unpaid invoice(s)   ·   "
                f"Overdue: ${m['overdue']:,.2f}")
        if m["late_students"]:
            text += f"   ·   ⚠ {m['late_students']} student(s) more than " \
                    f"{ref.LATE_PAYMENT_DAYS} days late"
        self.summary.config(text=text, bg="#fde2e1" if m["late_students"] else "#eef2f7")
        if selected and self.tree.exists(selected[0]):
            self.tree.selection_set(selected[0])
        self.show_payments()

    def selected_invoice(self, quiet=False):
        sel = [i for i in self.tree.selection() if i in self.invoices]   # ignore rows no longer listed
        if not sel:
            if not quiet:
                show_error(self, "Select an invoice in the list first.")
            return None
        return self.invoices[sel[0]]

    def show_payments(self):
        self.payments.delete(*self.payments.get_children())
        inv = self.selected_invoice(quiet=True)
        if not inv:
            self.payments_title.config(text="Payments for the selected invoice")
            return
        rows = db.payments_for_invoice(self.app.con, inv["invoice_id"])
        self.payments_title.config(text=f"Payments for {inv['invoice_id']} ({inv['student_name']}): "
                                        f"{len(rows) or 'none yet'}")
        for p in rows:
            self.payments.insert("", "end", iid=str(p["payment_id"]),
                                 values=(p["payment_date"], f"${p['amount']:,.2f}", p["method"]))

    def record_payment(self):
        inv = self.selected_invoice()
        if not inv:
            return
        current = db.invoices_as_at(self.app.con, date.today(), search=inv["invoice_id"])
        current = next((r for r in current if r["invoice_id"] == inv["invoice_id"]), inv)
        if current["balance"] <= 0.005:
            return show_error(self, "This invoice is already paid in full.")
        form = PaymentForm(self.app, current, min(self.as_at_date(), date.today()))
        form.show()
        if form.saved:
            self.app.refresh_all()

    def delete_payment(self):
        sel = self.payments.selection()
        if not sel:
            return show_error(self, "Select a payment in the lower list first.")
        p = self.app.con.execute("SELECT * FROM payments WHERE payment_id = ?", (int(sel[0]),)).fetchone()
        if not messagebox.askyesno("Delete payment", f"Delete the ${p['amount']:,.2f} {p['method'].lower()} "
                                   f"payment from {p['payment_date']}?", parent=self):
            return
        db.delete_payment(self.app.con, p["payment_id"])
        self.app.con.commit()
        self.app.refresh_all()


# ====================================================================== settings
def describe_rules(free_absences, notice_hours):
    """Plain-English summary of a location's missed-lesson rule."""
    if free_absences is None:
        return "Missed lessons never charged"
    if free_absences == 0:
        return "Every missed lesson charged"
    notice = f" with {notice_hours}+ hours notice" if notice_hours else ""
    return f"First {free_absences} missed per term free{notice}"


class LocationForm(Dialog):
    """Add a location, or edit one. Missed-lesson rule changes apply from a chosen date."""

    def __init__(self, app, location=None):
        super().__init__(app, "Edit location" if location else "Add location")
        self.app, self.loc, self.saved = app, location, False
        rules = db.location_rules_on(app.con, location["location_id"], date.today()) if location else None

        self.name = self.add_field("Name *", ttk.Entry(self.body, width=32))
        self.code = self.add_field("Short code (shown in lists)", ttk.Entry(self.body, width=10))
        self.rate = self.add_field("Hourly rate ($) *", ttk.Entry(self.body, width=10))
        self.cash = tk.BooleanVar(value=bool(location["cash_allowed"]) if location else True)
        self.add_field("Payment", ttk.Checkbutton(self.body, text="Cash accepted (bank transfer always is)",
                                                  variable=self.cash))
        self.apply_rate = tk.BooleanVar(value=False)
        if location:
            n = db.students_at_location(app.con, location["location_id"], current_only=True)
            self.add_field("", ttk.Checkbutton(self.body, variable=self.apply_rate,
                                               text=f"Use a changed rate for the {n} current student(s) here too"))

        ttk.Separator(self.body).grid(row=self.row, column=0, columnspan=2, sticky="ew", pady=10)
        self.row += 1
        ttk.Label(self.body, text="Missed lessons", font=app.today_tab.bold).grid(
            row=self.row, column=0, sticky="w")
        self.row += 1
        self.no_limit = tk.BooleanVar(value=rules["free_absences_per_term"] is None if rules else False)
        self.add_field("", ttk.Checkbutton(self.body, text="Never charge for missed lessons",
                                           variable=self.no_limit, command=self.update_look))
        self.free = self.add_field("Free missed lessons per term", ttk.Entry(self.body, width=10))
        self.notice = self.add_field("Notice needed for a free miss (hours)", ttk.Entry(self.body, width=10))
        self.from_date = self.add_field("Rule applies from (YYYY-MM-DD)", ttk.Entry(self.body, width=14))
        self.history = ttk.Label(self.body, foreground="#555", justify="left")
        self.add_field("", self.history)

        if location:
            self.name.insert(0, location["name"])
            self.code.insert(0, location["location_id"])
            self.code.config(state="disabled")          # the code links lessons to it, so it stays
            self.rate.insert(0, f"{location['hourly_rate']:g}")
            if rules["free_absences_per_term"] is not None:
                self.free.insert(0, str(rules["free_absences_per_term"]))
            self.notice.insert(0, str(rules["notice_hours_required"]))
            self.from_date.insert(0, date.today().isoformat())
            past = db.rule_history(app.con, location["location_id"])
            self.history.config(text="Rule history:\n" + "\n".join(
                f"  from {'the start' if r['valid_from'] == ref.RULES_START else r['valid_from']}: "
                f"{describe_rules(r['free_absences_per_term'], r['notice_hours_required'])}" for r in past)
                + "\nLessons before the 'applies from' date keep the rule they had.")
        else:
            self.free.insert(0, "2")
            self.notice.insert(0, "2")
            self.from_date.insert(0, ref.RULES_START)
            self.from_date.config(state="disabled")     # a new location's rule applies to all its lessons
            self.history.config(text="Leave the code blank to make one from the name.")
        self.update_look()
        self.add_buttons("Save", self.save)
        self.name.focus_set()

    def update_look(self):
        state = "disabled" if self.no_limit.get() else "normal"
        self.free.config(state=state)
        self.notice.config(state=state)

    def save(self):
        con = self.app.con
        try:
            try:
                rate = float(self.rate.get().replace("$", ""))
            except ValueError:
                raise ValueError("The hourly rate must be a number, e.g. 85.")
            if self.no_limit.get():
                free, notice = None, 0
            else:
                try:
                    free, notice = int(self.free.get()), int(self.notice.get() or 0)
                except ValueError:
                    raise ValueError("Free missed lessons and notice hours must be whole numbers.")
            if self.loc:
                lid = self.loc["location_id"]
                db.update_location(con, lid, self.name.get(), rate, self.cash.get(), self.apply_rate.get())
                old = db.location_rules_on(con, lid, date.today())
                if (old["free_absences_per_term"], old["notice_hours_required"]) != (free, notice):
                    start = db.parse_date(self.from_date.get(), "Rule applies from")
                    db.set_location_rules(con, lid, free, notice, start)
            else:
                db.add_location(con, self.name.get(), rate, free, notice, self.cash.get(), self.code.get())
            con.commit()
        except (ValueError, sqlite3.Error) as e:
            con.rollback()
            return show_error(self, str(e))
        self.saved = True
        self.destroy()


class GradeNameForm(Dialog):
    def __init__(self, app, title, current=""):
        super().__init__(app, title)
        self.value = None
        self.entry = self.add_field("Grade name", ttk.Entry(self.body, width=30))
        self.entry.insert(0, current)
        self.add_buttons("Save", self.save)
        self.entry.focus_set()

    def save(self):
        self.value = self.entry.get().strip()
        self.destroy()


class SettingsTab(ttk.Frame):
    """Locations (with their rates and missed-lesson rules) and the grade list."""

    def __init__(self, app):
        super().__init__(app.notebook, padding=10)
        self.app = app
        inner = ttk.Notebook(self)
        inner.pack(fill="both", expand=True)

        # ---- locations
        locs = ttk.Frame(inner, padding=10)
        inner.add(locs, text="  Locations  ")
        cols = [("code", "Code", 70), ("name", "Name", 200), ("rate", "Rate / hour", 90),
                ("cash", "Cash?", 60), ("rule", "Missed lessons", 300), ("students", "Students", 80)]
        self.locations = ttk.Treeview(locs, columns=[c[0] for c in cols], show="headings",
                                      selectmode="browse", height=10)
        for key, title, width in cols:
            self.locations.heading(key, text=title)
            self.locations.column(key, width=width, anchor="w")
        self.locations.bind("<Double-1>", lambda e: self.edit_location())
        self.locations.pack(fill="both", expand=True)
        bar = ttk.Frame(locs)
        bar.pack(fill="x", pady=(8, 0))
        ttk.Button(bar, text="Add location", command=self.add_location).pack(side="left")
        ttk.Button(bar, text="Edit location", command=self.edit_location).pack(side="left", padx=6)
        ttk.Button(bar, text="Delete location", command=self.delete_location).pack(side="right")

        # ---- grades
        grades = ttk.Frame(inner, padding=10)
        inner.add(grades, text="  Grades  ")
        self.grades = ttk.Treeview(grades, columns=("grade", "students"), show="headings",
                                   selectmode="browse", height=14)
        self.grades.heading("grade", text="Grade (in order)")
        self.grades.heading("students", text="Students")
        self.grades.column("grade", width=260)
        self.grades.column("students", width=80)
        self.grades.pack(side="left", fill="y")
        side = ttk.Frame(grades, padding=(10, 0))
        side.pack(side="left", fill="y")
        for text, cmd in (("Add grade", self.add_grade), ("Rename", self.rename_grade),
                          ("Move up", lambda: self.move_grade(-1)),
                          ("Move down", lambda: self.move_grade(1)), ("Delete", self.delete_grade)):
            ttk.Button(side, text=text, command=cmd, width=12).pack(pady=(0, 6))
        ttk.Label(side, text="Add your own grades, such as\nSuzuki books, and put them\nin the order "
                             "you want them\nshown in lists.", foreground="#666").pack(pady=(10, 0))

    def refresh(self):
        con = self.app.con
        self.locations.delete(*self.locations.get_children())
        for l in db.list_locations(con):
            r = db.location_rules_on(con, l["location_id"], date.today())
            self.locations.insert("", "end", iid=l["location_id"], values=(
                l["location_id"], l["name"], f"${l['hourly_rate']:,.2f}", "Yes" if l["cash_allowed"] else "No",
                describe_rules(r["free_absences_per_term"], r["notice_hours_required"]),
                db.students_at_location(con, l["location_id"], current_only=True)))
        selected = self.grades.selection()
        self.grades.delete(*self.grades.get_children())
        for g in db.list_grades(con):
            self.grades.insert("", "end", iid=g["name"], values=(g["name"], g["students"]))
        if selected and self.grades.exists(selected[0]):
            self.grades.selection_set(selected[0])

    # ---- locations
    def selected_location(self):
        sel = self.locations.selection()
        if not sel:
            show_error(self, "Select a location first.")
            return None
        return db.get_location(self.app.con, sel[0])

    def add_location(self):
        form = LocationForm(self.app)
        form.show()
        if form.saved:
            self.app.refresh_all()

    def edit_location(self):
        loc = self.selected_location()
        if loc:
            form = LocationForm(self.app, loc)
            form.show()
            if form.saved:
                self.app.refresh_all()

    def delete_location(self):
        loc = self.selected_location()
        if not loc or not messagebox.askyesno("Delete location", f"Delete {loc['name']}?", parent=self):
            return
        try:
            db.delete_location(self.app.con, loc["location_id"])
            self.app.con.commit()
        except ValueError as e:
            self.app.con.rollback()
            return show_error(self, str(e))
        self.app.refresh_all()

    # ---- grades
    def selected_grade(self, quiet=False):
        sel = self.grades.selection()
        if not sel and not quiet:
            show_error(self, "Select a grade first.")
        return sel[0] if sel else None

    def change_grades(self, action):
        try:
            result = action()
            self.app.con.commit()
        except ValueError as e:
            self.app.con.rollback()
            return show_error(self, str(e))
        self.app.refresh_all()
        if isinstance(result, str) and self.grades.exists(result):
            self.grades.selection_set(result)

    def add_grade(self):
        form = GradeNameForm(self.app, "Add grade")
        form.show()
        if form.value:
            after = self.selected_grade(quiet=True)
            self.change_grades(lambda: db.add_grade(self.app.con, form.value, after=after))

    def rename_grade(self):
        old = self.selected_grade()
        if old:
            form = GradeNameForm(self.app, "Rename grade", old)
            form.show()
            if form.value and form.value != old:
                self.change_grades(lambda: db.rename_grade(self.app.con, old, form.value))

    def move_grade(self, step):
        name = self.selected_grade()
        if name:
            self.change_grades(lambda: (db.move_grade(self.app.con, name, step), name)[1])

    def delete_grade(self):
        name = self.selected_grade()
        if name and messagebox.askyesno("Delete grade", f"Delete the grade {name}?", parent=self):
            self.change_grades(lambda: db.delete_grade(self.app.con, name))


# ====================================================================== main window
class StudioApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Music Studio")
        self.geometry("1150x650")
        self.minsize(900, 500)
        self.con = open_database()

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)
        self.today_tab = TodayTab(self)
        self.students_tab = StudentsTab(self)
        self.timetable_tab = TimetableTab(self)
        self.notebook.add(self.today_tab, text="  Today  ")
        self.notebook.add(self.students_tab, text="  Students  ")
        self.notebook.add(self.timetable_tab, text="  Timetable  ")
        self.payments_tab = PaymentsTab(self)
        self.notebook.add(self.payments_tab, text="  Payments  ")
        self.settings_tab = SettingsTab(self)
        self.notebook.add(self.settings_tab, text="  Settings  ")
        self.refresh_all()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(400, self.warn_late_payers)

    def warn_late_payers(self):
        """Pop-up when the app opens if anyone is more than 2 weeks late paying."""
        late = db.late_payers(self.con, payments_as_at())
        if not late:
            return
        lines = []
        for r in late:
            who = f"{r['student_name']} - ${r['amount_overdue']:,.2f}, {r['days_late']} days late"
            if r["end_date"]:
                who += " (has left)"
            if r["contact_phone"]:
                who += f"\n      contact: {r['contact_name']} {r['contact_phone']}"
            lines.append(who)
        messagebox.showwarning(
            "Late payments",
            f"These students are more than {ref.LATE_PAYMENT_DAYS} days late with payment "
            f"(as at {payments_as_at().isoformat()}):\n\n" + "\n".join(lines), parent=self)

    def refresh_all(self):
        self.today_tab.refresh()
        self.students_tab.refresh()
        self.timetable_tab.refresh()
        self.payments_tab.refresh()
        self.settings_tab.refresh()

    def close(self):
        self.con.close()
        self.destroy()


if __name__ == "__main__":
    StudioApp().mainloop()
