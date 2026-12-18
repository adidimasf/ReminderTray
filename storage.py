"""Data model and JSON storage management for Reminder Tray."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

APP_NAME = "ReminderTray"
DATA_FILENAME = "reminders.json"

SCHEDULE_ONCE = "once"
SCHEDULE_DAILY = "daily"
SCHEDULE_WEEKLY = "weekly"
SCHEDULE_MONTHLY = "monthly"
SCHEDULE_INTERVAL = "interval"

VALID_SCHEDULE_TYPES = (
    SCHEDULE_ONCE,
    SCHEDULE_DAILY,
    SCHEDULE_WEEKLY,
    SCHEDULE_MONTHLY,
    SCHEDULE_INTERVAL,
)

WEEKDAY_SHORT_ID = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
WEEKDAY_FULL_ID = (
    "Senin",
    "Selasa",
    "Rabu",
    "Kamis",
    "Jumat",
    "Sabtu",
    "Minggu",
)

TIMESTAMP_FMT = "%Y-%m-%d %H:%M:%S"


def format_timestamp(dt: datetime | None = None) -> str:
    """Format full timestamp as YYYY-MM-DD HH:MM:SS."""
    return (dt or datetime.now()).strftime(TIMESTAMP_FMT)


def parse_timestamp(value: str | None) -> datetime | None:
    """Parse YYYY-MM-DD HH:MM:SS, YYYY-MM-DD HH:MM, or ISO-8601 string."""
    if not value:
        return None
    cleaned = value.strip()
    for fmt in (TIMESTAMP_FMT, "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError:
        return None


def get_app_base_dir() -> Path:
    """Return directory containing the executable (PyInstaller) or main script."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_data_dir() -> Path:
    """Resolve persistent data directory.

    Priority:
    1. Explicit REMINDER_TRAY_DATA_DIR environment variable.
    2. Portable mode if reminders.json already exists next to the executable/script.
    3. Windows %APPDATA%\\ReminderTray (safe when moving the .exe or running via shell:startup).
    4. Fallback to executable/script directory.
    """
    env_dir = os.environ.get("REMINDER_TRAY_DATA_DIR")
    if env_dir:
        path = Path(env_dir).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    base_dir = get_app_base_dir()
    if (base_dir / DATA_FILENAME).exists():
        return base_dir

    appdata = os.environ.get("APPDATA")
    if appdata:
        path = Path(appdata) / APP_NAME
        path.mkdir(parents=True, exist_ok=True)
        return path

    return base_dir


def validate_time_str(value: str, field_label: str = "Jam") -> str:
    """Validate and normalize HH:MM (24-hour format)."""
    cleaned = value.strip()
    try:
        parsed = datetime.strptime(cleaned, "%H:%M")
    except ValueError as exc:
        raise ValueError(f"{field_label} harus menggunakan format HH:MM (00:00 - 23:59).") from exc
    return parsed.strftime("%H:%M")


def validate_date_str(value: str) -> str:
    """Validate and normalize YYYY-MM-DD."""
    cleaned = value.strip()
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError("Tanggal harus menggunakan format YYYY-MM-DD (contoh: 2026-12-31).") from exc
    return parsed.isoformat()


@dataclass
class Reminder:
    """Represents a single scheduled reminder."""

    id: str
    title: str
    schedule_type: str  # once | daily | weekly | monthly | interval
    time: str = ""  # HH:MM (24-hour); empty/unused for interval
    note: str = ""
    date: str | None = None  # YYYY-MM-DD (for once)
    weekdays: list[int] = field(default_factory=list)  # 0=Mon .. 6=Sun (for weekly)
    day_of_month: int | None = None  # 1..31 (for monthly)
    interval_minutes: int | None = None  # >= 1 (for interval)
    active_start: str | None = None  # optional HH:MM (for interval)
    active_end: str | None = None  # optional HH:MM (for interval)
    enabled: bool = True
    last_triggered: str | None = None  # "YYYY-MM-DD HH:MM" or "YYYY-MM-DD HH:MM:SS"
    created_at: str = field(default_factory=format_timestamp)

    def __post_init__(self) -> None:
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("Judul reminder tidak boleh kosong.")

        self.note = self.note.strip()

        if self.schedule_type not in VALID_SCHEDULE_TYPES:
            raise ValueError(f"Tipe jadwal tidak valid: {self.schedule_type}")

        if self.schedule_type == SCHEDULE_INTERVAL:
            self.time = validate_time_str(self.time) if self.time and self.time.strip() else ""
            if self.interval_minutes is None:
                raise ValueError("Interval (menit) wajib diisi untuk jadwal Interval.")
            try:
                minutes_int = int(self.interval_minutes)
            except (TypeError, ValueError) as exc:
                raise ValueError("Interval harus berupa angka bulat minimal 1 menit.") from exc
            if minutes_int < 1:
                raise ValueError("Interval minimal 1 menit.")
            self.interval_minutes = minutes_int

            start_clean = (self.active_start or "").strip()
            end_clean = (self.active_end or "").strip()
            if bool(start_clean) != bool(end_clean):
                raise ValueError("Isi kedua Jam Aktif (mulai dan selesai), atau kosongkan keduanya.")
            if start_clean and end_clean:
                self.active_start = validate_time_str(start_clean, "Jam aktif mulai")
                self.active_end = validate_time_str(end_clean, "Jam aktif selesai")
                if self.active_start == self.active_end:
                    raise ValueError("Jam aktif mulai dan selesai tidak boleh sama.")
            else:
                self.active_start = None
                self.active_end = None

            self.date = None
            self.weekdays = []
            self.day_of_month = None
            return

        # Non-interval schedule types require HH:MM
        self.time = validate_time_str(self.time)
        self.interval_minutes = None
        self.active_start = None
        self.active_end = None

        if self.schedule_type == SCHEDULE_ONCE:
            if not self.date:
                raise ValueError("Tanggal wajib diisi untuk jadwal Sekali.")
            self.date = validate_date_str(self.date)
            self.weekdays = []
            self.day_of_month = None
        elif self.schedule_type == SCHEDULE_DAILY:
            self.date = None
            self.weekdays = []
            self.day_of_month = None
        elif self.schedule_type == SCHEDULE_WEEKLY:
            normalized_days = sorted({int(d) for d in self.weekdays})
            if not normalized_days or any(d < 0 or d > 6 for d in normalized_days):
                raise ValueError("Pilih minimal satu hari (Senin - Minggu) untuk jadwal Mingguan.")
            self.weekdays = normalized_days
            self.date = None
            self.day_of_month = None
        elif self.schedule_type == SCHEDULE_MONTHLY:
            if self.day_of_month is None:
                raise ValueError("Tanggal (1-31) wajib diisi untuk jadwal Bulanan.")
            day_int = int(self.day_of_month)
            if day_int < 1 or day_int > 31:
                raise ValueError("Tanggal bulanan harus antara 1 sampai 31.")
            self.day_of_month = day_int
            self.date = None
            self.weekdays = []

    @classmethod
    def create(
        cls,
        title: str,
        schedule_type: str,
        time: str = "",
        note: str = "",
        date: str | None = None,
        weekdays: list[int] | None = None,
        day_of_month: int | None = None,
        interval_minutes: int | None = None,
        active_start: str | None = None,
        active_end: str | None = None,
        enabled: bool = True,
        created_at: str | None = None,
    ) -> Reminder:
        return cls(
            id=uuid.uuid4().hex[:12],
            title=title,
            note=note,
            time=time,
            schedule_type=schedule_type,
            date=date,
            weekdays=list(weekdays) if weekdays else [],
            day_of_month=day_of_month,
            interval_minutes=interval_minutes,
            active_start=active_start,
            active_end=active_end,
            enabled=enabled,
            created_at=created_at or format_timestamp(),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Reminder:
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            title=str(data["title"]),
            note=str(data.get("note", "")),
            time=str(data.get("time", "")),
            schedule_type=str(data["schedule_type"]),
            date=data.get("date"),
            weekdays=list(data.get("weekdays") or []),
            day_of_month=data.get("day_of_month"),
            interval_minutes=data.get("interval_minutes"),
            active_start=data.get("active_start"),
            active_end=data.get("active_end"),
            enabled=bool(data.get("enabled", True)),
            last_triggered=data.get("last_triggered"),
            created_at=str(data.get("created_at") or format_timestamp()),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def schedule_summary(self) -> str:
        """Human-readable schedule summary in Indonesian."""
        if self.schedule_type == SCHEDULE_ONCE:
            return f"Sekali • {self.date}"
        if self.schedule_type == SCHEDULE_DAILY:
            return "Harian • Setiap hari"
        if self.schedule_type == SCHEDULE_WEEKLY:
            if len(self.weekdays) == 7:
                return "Mingguan • Setiap hari"
            days_str = ", ".join(WEEKDAY_SHORT_ID[d] for d in self.weekdays)
            return f"Mingguan • {days_str}"
        if self.schedule_type == SCHEDULE_MONTHLY:
            return f"Bulanan • Tgl {self.day_of_month}"
        if self.schedule_type == SCHEDULE_INTERVAL:
            if self.active_start and self.active_end:
                return f"Tiap {self.interval_minutes} mnt • {self.active_start}–{self.active_end}"
            return f"Tiap {self.interval_minutes} mnt"
        return self.schedule_type


class ReminderStorage:
    """Thread-safe JSON storage for reminders."""

    def __init__(self, file_path: Path | str | None = None) -> None:
        if file_path is None:
            self.file_path = get_data_dir() / DATA_FILENAME
        else:
            self.file_path = Path(file_path).resolve()
        self._lock = threading.RLock()
        self._reminders: list[Reminder] = []
        self.load()

    def load(self) -> list[Reminder]:
        """Load reminders from disk."""
        with self._lock:
            if not self.file_path.exists():
                self._reminders = []
                return []

            try:
                raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self._reminders = []
                return []

            items = raw.get("reminders", []) if isinstance(raw, dict) else raw
            loaded: list[Reminder] = []
            if isinstance(items, list):
                for entry in items:
                    if not isinstance(entry, dict):
                        continue
                    try:
                        loaded.append(Reminder.from_dict(entry))
                    except (KeyError, ValueError, TypeError):
                        continue

            self._reminders = loaded
            return list(self._reminders)

    def save(self) -> None:
        """Atomically persist reminders to disk."""
        with self._lock:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "reminders": [r.to_dict() for r in self._reminders],
            }
            fd, tmp_path = tempfile.mkstemp(
                prefix="reminders_",
                suffix=".tmp",
                dir=str(self.file_path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, indent=2, ensure_ascii=False)
                os.replace(tmp_path, self.file_path)
            except Exception:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise

    def list_reminders(self) -> list[Reminder]:
        """Return a shallow-copied list sorted by enabled status then time."""
        with self._lock:
            return sorted(
                (Reminder.from_dict(r.to_dict()) for r in self._reminders),
                key=lambda r: (not r.enabled, r.time or "99:99", r.title.lower()),
            )

    def get(self, reminder_id: str) -> Reminder | None:
        with self._lock:
            for item in self._reminders:
                if item.id == reminder_id:
                    return Reminder.from_dict(item.to_dict())
            return None

    def add(self, reminder: Reminder) -> Reminder:
        with self._lock:
            self._reminders.append(reminder)
            self.save()
            return Reminder.from_dict(reminder.to_dict())

    def update(self, reminder: Reminder, now: datetime | None = None) -> Reminder:
        with self._lock:
            for idx, existing in enumerate(self._reminders):
                if existing.id == reminder.id:
                    if reminder.schedule_type == SCHEDULE_INTERVAL:
                        # Reset interval timer baseline from edit time to avoid immediate spam
                        reminder.last_triggered = None
                        reminder.created_at = format_timestamp(now)
                    else:
                        schedule_changed = (
                            existing.time != reminder.time
                            or existing.schedule_type != reminder.schedule_type
                            or existing.date != reminder.date
                            or existing.weekdays != reminder.weekdays
                            or existing.day_of_month != reminder.day_of_month
                        )
                        if schedule_changed:
                            reminder.last_triggered = None
                            if (
                                reminder.schedule_type == SCHEDULE_ONCE
                                and existing.last_triggered is not None
                            ):
                                reminder.enabled = True
                        else:
                            reminder.last_triggered = existing.last_triggered
                        reminder.created_at = existing.created_at

                    self._reminders[idx] = reminder
                    self.save()
                    return Reminder.from_dict(reminder.to_dict())
            raise KeyError(f"Reminder dengan ID '{reminder.id}' tidak ditemukan.")

    def toggle(
        self,
        reminder_id: str,
        enabled: bool | None = None,
        now: datetime | None = None,
    ) -> Reminder:
        with self._lock:
            for item in self._reminders:
                if item.id == reminder_id:
                    was_enabled = item.enabled
                    new_enabled = (not item.enabled) if enabled is None else bool(enabled)
                    item.enabled = new_enabled

                    # Reset interval countdown when toggled Off -> On so it doesn't spam immediately
                    if (
                        item.schedule_type == SCHEDULE_INTERVAL
                        and not was_enabled
                        and new_enabled
                    ):
                        item.last_triggered = None
                        item.created_at = format_timestamp(now)

                    self.save()
                    return Reminder.from_dict(item.to_dict())
            raise KeyError(f"Reminder dengan ID '{reminder_id}' tidak ditemukan.")

    def delete(self, reminder_id: str) -> bool:
        with self._lock:
            before = len(self._reminders)
            self._reminders = [r for r in self._reminders if r.id != reminder_id]
            deleted = len(self._reminders) < before
            if deleted:
                self.save()
            return deleted

    def mark_triggered(
        self,
        reminder_id: str,
        triggered_stamp: str,
        disable_once: bool = True,
    ) -> bool:
        """Record last_triggered stamp; optionally auto-disable 'once' reminders."""
        with self._lock:
            for item in self._reminders:
                if item.id == reminder_id:
                    item.last_triggered = triggered_stamp
                    if disable_once and item.schedule_type == SCHEDULE_ONCE:
                        item.enabled = False
                    self.save()
                    return True
            return False
