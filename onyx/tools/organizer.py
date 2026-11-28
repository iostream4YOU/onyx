"""Calendar and Reminders through Apple's EventKit (native, fast, works with
iCloud, Google and Exchange calendars already set up on the Mac)."""

from __future__ import annotations

import datetime as dt
import threading

from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool
from onyx.util.when import parse_when, say_when

_store = None
_granted: dict[int, bool] = {}
EVENT, REMINDER = 0, 1  # EKEntityTypeEvent, EKEntityTypeReminder


def _ek():
    import EventKit

    return EventKit


def store(entity: int):
    """Shared EKEventStore, asking macOS for access the first time."""
    global _store
    EK = _ek()
    if _store is None:
        _store = EK.EKEventStore.alloc().init()
    if _granted.get(entity):
        return _store
    status = EK.EKEventStore.authorizationStatusForEntityType_(entity)
    if status == 3:  # full access
        _granted[entity] = True
        return _store
    if status == 0:  # not asked yet
        done = threading.Event()
        res = {}

        def handler(granted, error):
            res["ok"] = bool(granted)
            done.set()

        if entity == EVENT:
            _store.requestFullAccessToEventsWithCompletion_(handler)
        else:
            _store.requestFullAccessToRemindersWithCompletion_(handler)
        done.wait(120)
        if res.get("ok"):
            _granted[entity] = True
            return _store
    what = "Calendars" if entity == EVENT else "Reminders"
    raise PermissionError(
        f"Onyx doesn't have {what} access. Turn it on in System Settings > Privacy & Security > {what} "
        "for the app you run Onyx from (Terminal, iTerm or VS Code)."
    )


def _nsdate(d: dt.datetime):
    from Foundation import NSDate

    return NSDate.dateWithTimeIntervalSince1970_(d.timestamp())


def _pydate(nsd) -> dt.datetime | None:
    return dt.datetime.fromtimestamp(nsd.timeIntervalSince1970()) if nsd is not None else None


def _day_range(day: str) -> tuple[dt.datetime, dt.datetime]:
    now = dt.datetime.now()
    s = (day or "today").strip().lower()
    if s in ("this week", "week", "next 7 days"):
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, start + dt.timedelta(days=7)
    d = parse_when(s if s != "today" else "today 00:00", now)
    start = d.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + dt.timedelta(days=1)


@tool(untrusted=True)
def list_events(day: str = "today") -> str:
    """List calendar events for a day ("today", "tomorrow", "friday", "2026-12-03") or "this week".

    Args:
        day: Which day to look at.
    """
    s = store(EVENT)
    start, end = _day_range(day)
    pred = s.predicateForEventsWithStartDate_endDate_calendars_(_nsdate(start), _nsdate(end), None)
    events = sorted(s.eventsMatchingPredicate_(pred) or [], key=lambda e: e.startDate().timeIntervalSince1970())
    if not events:
        return f"No events {day}."
    lines = []
    for e in events[:25]:
        st = _pydate(e.startDate())
        when = "all day" if e.isAllDay() else f"{st:%a %H:%M}-{_pydate(e.endDate()):%H:%M}"
        loc = f" at {e.location()}" if e.location() else ""
        lines.append(f"{when}: {e.title()}{loc} [{e.calendar().title()}]")
    return "\n".join(lines)


@tool(Risk.CHANGE)
def create_event(title: str, start: str, duration_minutes: int = 60, location: str = "") -> ToolOutput:
    """Add an event to the default calendar. No one is invited.

    Args:
        title: Event name.
        start: When it starts, ISO like 2026-11-29T15:00 or a phrase like "tomorrow 3pm".
        duration_minutes: Length in minutes.
        location: Optional place.
    """
    EK = _ek()
    s = store(EVENT)
    begin = parse_when(start)
    ev = EK.EKEvent.eventWithEventStore_(s)
    ev.setTitle_(title)
    ev.setStartDate_(_nsdate(begin))
    ev.setEndDate_(_nsdate(begin + dt.timedelta(minutes=max(5, duration_minutes))))
    if location:
        ev.setLocation_(location)
    ev.setCalendar_(s.defaultCalendarForNewEvents())
    ok, err = s.saveEvent_span_error_(ev, 0, None)
    if not ok:
        raise RuntimeError(f"Calendar refused the event: {err.localizedDescription() if err else 'unknown error'}")
    return ToolOutput(
        f"Added '{title}' {say_when(begin)} for {duration_minutes} minutes.",
        undo={"kind": "delete_event", "id": str(ev.eventIdentifier())},
        summary=f"Event '{title}'",
    )


@undo_handler("delete_event")
def _undo_event(r: dict) -> str:
    s = store(EVENT)
    ev = s.eventWithIdentifier_(r["id"])
    if ev is None:
        return "That event is already gone."
    s.removeEvent_span_error_(ev, 0, None)
    return f"Removed '{ev.title()}' from your calendar."


def _fetch_reminders(s, pred) -> list:
    done = threading.Event()
    box: dict = {}

    def handler(items):
        box["items"] = list(items or [])
        done.set()

    s.fetchRemindersMatchingPredicate_completion_(pred, handler)
    done.wait(20)
    return box.get("items", [])


@tool(untrusted=True)
def list_reminders() -> str:
    """List open (not completed) reminders, soonest due first."""
    s = store(REMINDER)
    pred = s.predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(None, None, None)
    items = _fetch_reminders(s, pred)
    if not items:
        return "No open reminders."

    def due(r):
        c = r.dueDateComponents()
        d = c.date() if c is not None else None
        return _pydate(d) if d is not None else None

    items.sort(key=lambda r: (due(r) is None, due(r) or dt.datetime.max))
    lines = []
    for r in items[:25]:
        d = due(r)
        lines.append(f"{r.title()}" + (f" (due {say_when(d)})" if d else ""))
    return "\n".join(lines)


@tool(Risk.CHANGE)
def create_reminder(title: str, due: str = "") -> ToolOutput:
    """Create a reminder in Apple Reminders, with an alert at the due time.

    Args:
        title: What to be reminded of, e.g. "Call mom".
        due: When, ISO like 2026-11-29T17:00 or a phrase like "tomorrow 5pm". Leave empty for no due date.
    """
    EK = _ek()
    from Foundation import NSCalendar

    s = store(REMINDER)
    r = EK.EKReminder.reminderWithEventStore_(s)
    r.setTitle_(title)
    r.setCalendar_(s.defaultCalendarForNewReminders())
    msg = f"I'll remind you to {title[0].lower() + title[1:] if title else title}."
    if due:
        when = parse_when(due)
        units = (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5) | (1 << 6)  # year, month, day, hour, minute
        comps = NSCalendar.currentCalendar().components_fromDate_(units, _nsdate(when))
        r.setDueDateComponents_(comps)
        r.addAlarm_(EK.EKAlarm.alarmWithAbsoluteDate_(_nsdate(when)))
        msg = f"Reminder set: {title}, {say_when(when)}."
    ok, err = s.saveReminder_commit_error_(r, True, None)
    if not ok:
        raise RuntimeError(f"Reminders refused it: {err.localizedDescription() if err else 'unknown error'}")
    return ToolOutput(msg, undo={"kind": "delete_reminder", "id": str(r.calendarItemIdentifier())}, summary=f"Reminder '{title}'")


@undo_handler("delete_reminder")
def _undo_reminder(r: dict) -> str:
    s = store(REMINDER)
    item = s.calendarItemWithIdentifier_(r["id"])
    if item is None:
        return "That reminder is already gone."
    s.removeReminder_commit_error_(item, True, None)
    return f"Deleted the reminder '{item.title()}'."
