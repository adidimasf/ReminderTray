"""Background scheduler with interval, snooze support, and Windows sound helper."""

from __future__ import annotations

import calendar
import logging
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from storage import (
    SCHEDULE_DAILY,
    SCHEDULE_INTERVAL,
    SCHEDULE_MONTHLY,
    SCHEDULE_ONCE,
    SCHEDULE_WEEKLY,
    Reminder,
    ReminderStorage,
    format_timestamp,
    parse_timestamp,
)

if sys.platform == "win32":
    import winsound
else:  # pragma: no cover
    winsound = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


def format_minute_key(dt: datetime) -> str:
    """Return minute-precision deduplication prefix (YYYY-MM-DD HH:MM)."""
    return dt.strftime("%Y-%m-%d %H:%M")


def play_notification_sound() -> None:
    """Play a lightweight built-in Windows notification sound asynchronously."""
    if winsound is None:
        return
    try:
        winsound.PlaySound(
            "SystemNotification",
            winsound.SND_ALIAS | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
        )
    except Exception:
        try:
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            logger.debug("Gagal memutar suara notifikasi Windows.", exc_info=True)


def is_within_active_hours(
    active_start: str | None,
    active_end: str | None,
    now: datetime,
) -> bool:
    """Check whether `now` falls within optional [active_start, active_end] HH:MM window."""
    if not active_start or not active_end:
        return True

    now_hm = now.strftime("%H:%M")
    if active_start < active_end:
        return active_start <= now_hm <= active_end
    # Support overnight window (e.g., 22:00 - 06:00)
    return now_hm >= active_start or now_hm <= active_end


def is_reminder_due(reminder: Reminder, now: datetime) -> bool:
    """Determine whether a reminder should trigger at the given datetime."""
    if not reminder.enabled:
        return False

    if reminder.schedule_type == SCHEDULE_INTERVAL:
        if not reminder.interval_minutes or reminder.interval_minutes < 1:
            return False
        if not is_within_active_hours(reminder.active_start, reminder.active_end, now):
            return False

        ref_dt = parse_timestamp(reminder.last_triggered) or parse_timestamp(reminder.created_at)
        if ref_dt is None:
            return True
        return (now - ref_dt) >= timedelta(minutes=reminder.interval_minutes)

    minute_key = format_minute_key(now)
    if reminder.last_triggered and reminder.last_triggered.startswith(minute_key):
        return False

    if now.strftime("%H:%M") != reminder.time:
        return False

    if reminder.schedule_type == SCHEDULE_ONCE:
        return reminder.date == now.strftime("%Y-%m-%d")

    if reminder.schedule_type == SCHEDULE_DAILY:
        return True

    if reminder.schedule_type == SCHEDULE_WEEKLY:
        return now.weekday() in reminder.weekdays

    if reminder.schedule_type == SCHEDULE_MONTHLY:
        if reminder.day_of_month is None:
            return False
        last_day_of_month = calendar.monthrange(now.year, now.month)[1]
        effective_day = min(reminder.day_of_month, last_day_of_month)
        return now.day == effective_day

    return False


@dataclass
class _SnoozedItem:
    reminder: Reminder
    due_at: datetime


class ReminderScheduler:
    """Background daemon scheduler polling reminders every ~15 seconds."""

    def __init__(
        self,
        storage: ReminderStorage,
        interval_seconds: float = 15.0,
        notifier: Callable[[Reminder], None] | None = None,
        on_triggered: Callable[[Reminder], None] | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self.storage = storage
        self.interval_seconds = max(1.0, float(interval_seconds))
        self._notifier = notifier
        self._on_triggered = on_triggered
        self._now_provider = now_provider or datetime.now

        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._paused = False
        self._snoozed: list[_SnoozedItem] = []
        self._thread: threading.Thread | None = None

    @property
    def is_paused(self) -> bool:
        with self._state_lock:
            return self._paused

    def set_paused(self, paused: bool) -> bool:
        with self._state_lock:
            self._paused = bool(paused)
            return self._paused

    def toggle_paused(self) -> bool:
        with self._state_lock:
            self._paused = not self._paused
            return self._paused

    def snooze(
        self,
        reminder: Reminder,
        minutes: int = 5,
        now: datetime | None = None,
    ) -> datetime:
        """Schedule a one-time snoozed re-notification after N minutes."""
        base_time = now or self._now_provider()
        due_at = base_time + timedelta(minutes=max(1, int(minutes)))
        snapshot = Reminder.from_dict(reminder.to_dict())
        snapshot.time = due_at.strftime("%H:%M")

        with self._state_lock:
            self._snoozed.append(_SnoozedItem(reminder=snapshot, due_at=due_at))

        return due_at

    def pending_snooze_count(self) -> int:
        with self._state_lock:
            return len(self._snoozed)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="ReminderSchedulerThread",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.check_due_reminders()
            except Exception:
                logger.exception("Error saat memeriksa jadwal reminder.")
            self._stop_event.wait(self.interval_seconds)

    def _dispatch_notification(self, reminder: Reminder) -> None:
        if self._notifier is not None:
            try:
                self._notifier(reminder)
            except Exception:
                logger.exception("Gagal mengirim notifikasi untuk reminder %s", reminder.id)

        if self._on_triggered is not None:
            try:
                self._on_triggered(reminder)
            except Exception:
                logger.exception("Callback on_triggered gagal dijalankan.")

    def check_due_reminders(self, now: datetime | None = None) -> list[Reminder]:
        """Evaluate scheduled and snoozed reminders for the given timestamp."""
        if self.is_paused:
            return []

        current_time = now or self._now_provider()
        triggered_stamp = format_timestamp(current_time)
        triggered: list[Reminder] = []

        # 1. Check regular stored reminders
        for reminder in self.storage.list_reminders():
            if not is_reminder_due(reminder, current_time):
                continue

            # Persist full timestamp YYYY-MM-DD HH:MM:SS first to prevent duplicates
            self.storage.mark_triggered(reminder.id, triggered_stamp, disable_once=True)
            reminder.last_triggered = triggered_stamp
            if reminder.schedule_type == SCHEDULE_ONCE:
                reminder.enabled = False
            if reminder.schedule_type == SCHEDULE_INTERVAL:
                reminder.time = current_time.strftime("%H:%M")

            self._dispatch_notification(reminder)
            triggered.append(reminder)

        # 2. Check snoozed reminders whose due_at has arrived
        due_snoozed: list[Reminder] = []
        with self._state_lock:
            remaining: list[_SnoozedItem] = []
            for item in self._snoozed:
                if item.due_at <= current_time:
                    due_snoozed.append(item.reminder)
                else:
                    remaining.append(item)
            self._snoozed = remaining

        for snoozed_rem in due_snoozed:
            self._dispatch_notification(snoozed_rem)
            triggered.append(snoozed_rem)

        return triggered
