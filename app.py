"""
app.py - Music Studio desktop app (version 1: students and timetable).

Run:  python3 app.py
(On Ubuntu, Tkinter may need installing first:  sudo apt install python3-tk)

All database work goes through studio_db.py; this file only handles the screens.
"""

import shutil
import sqlite3
import tkinter as tk
import tkinter.font as tkfont
from datetime import date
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
        self.grade = self.add_field("Cello grade *", ttk.Combobox(self.body, values=ref.GRADES,
                                                                  state="readonly"))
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
            self.grade.set("Beginner")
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
        self.loc = ttk.Combobox(top, values=["All", "PLC", "WR", "HOME"], state="readonly", width=8)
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
        self.students_tab = StudentsTab(self)
        self.timetable_tab = TimetableTab(self)
        self.notebook.add(self.students_tab, text="  Students  ")
        self.notebook.add(self.timetable_tab, text="  Timetable  ")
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
        self.students_tab.refresh()
        self.timetable_tab.refresh()

    def close(self):
        self.con.close()
        self.destroy()


if __name__ == "__main__":
    StudioApp().mainloop()
