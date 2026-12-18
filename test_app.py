"""Automated unit and integration tests for Reminder Tray."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from PIL import Image

from main import SingleInstanceGuard, main as cli_main
from scheduler import (
    ReminderScheduler,
    is_reminder_due,
    is_within_active_hours,
    play_notification_sound,
)
from storage import (
    SCHEDULE_DAILY,
    SCHEDULE_INTERVAL,
    SCHEDULE_MONTHLY,
    SCHEDULE_ONCE,
    SCHEDULE_WEEKLY,
    Reminder,
    ReminderStorage,
    format_timestamp,
)
from ui import (
    ReminderAppWindow,
    ReminderPopupDialog,
    create_tray_icon_image,
    ensure_icon_files,
)


class StorageTests(unittest.TestCase):
    def test_crud_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "reminders.json"
            storage = ReminderStorage(db_path)
            self.assertEqual(storage.list_reminders(), [])

            r1 = Reminder.create(
                title="Standup Pagi",
                note="Cek board Jira",
                time="9:05",
                schedule_type=SCHEDULE_WEEKLY,
                weekdays=[0, 2, 4],
            )
            self.assertEqual(r1.time, "09:05")
            storage.add(r1)
            self.assertTrue(db_path.exists())

            reloaded = ReminderStorage(db_path)
            items = reloaded.list_reminders()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].title, "Standup Pagi")
            self.assertEqual(items[0].weekdays, [0, 2, 4])

            toggled = reloaded.toggle(r1.id)
            self.assertFalse(toggled.enabled)

            reloaded.mark_triggered(r1.id, "2026-12-18 09:05", disable_once=False)
            same_sched = Reminder(
                id=r1.id,
                title="Standup Harian",
                note="Updated note",
                time="09:05",
                schedule_type=SCHEDULE_WEEKLY,
                weekdays=[0, 2, 4],
                enabled=True,
            )
            updated_same = reloaded.update(same_sched)
            self.assertEqual(updated_same.last_triggered, "2026-12-18 09:05")

            new_sched = Reminder(
                id=r1.id,
                title="Standup Harian",
                note="Updated note",
                time="10:00",
                schedule_type=SCHEDULE_WEEKLY,
                weekdays=[0, 2, 4],
                enabled=True,
            )
            updated_new = reloaded.update(new_sched)
            self.assertIsNone(updated_new.last_triggered)

            self.assertTrue(reloaded.delete(r1.id))
            self.assertEqual(reloaded.list_reminders(), [])

    def test_validation_errors(self) -> None:
        with self.assertRaises(ValueError):
            Reminder.create(title="   ", time="09:00", schedule_type=SCHEDULE_DAILY)
        with self.assertRaises(ValueError):
            Reminder.create(title="Bad time", time="25:99", schedule_type=SCHEDULE_DAILY)
        with self.assertRaises(ValueError):
            Reminder.create(
                title="Bad date", time="09:00", schedule_type=SCHEDULE_ONCE, date="2026-02-30"
            )
        with self.assertRaises(ValueError):
            Reminder.create(title="No days", time="09:00", schedule_type=SCHEDULE_WEEKLY, weekdays=[])
            self.assertRaises(
                ValueError,
                Reminder.create,
                title="Bad month day",
                time="09:00",
                schedule_type=SCHEDULE_MONTHLY,
                day_of_month=32,
            )

    def test_interval_persistence_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "reminders.json"
            storage = ReminderStorage(db_path)

            r_win = Reminder.create(
                title="Minum Air",
                note="1 gelas penuh",
                schedule_type=SCHEDULE_INTERVAL,
                interval_minutes=45,
                active_start="8:00",
                active_end="22:00",
            )
            self.assertEqual(r_win.active_start, "08:00")
            self.assertEqual(r_win.active_end, "22:00")
            self.assertEqual(r_win.schedule_summary(), "Tiap 45 mnt • 08:00–22:00")

            r_24h = Reminder.create(
                title="Cek Postur",
                schedule_type=SCHEDULE_INTERVAL,
                interval_minutes=30,
            )
            self.assertIsNone(r_24h.active_start)
            self.assertIsNone(r_24h.active_end)
            self.assertEqual(r_24h.schedule_summary(), "Tiap 30 mnt")

            storage.add(r_win)
            storage.add(r_24h)

            reloaded = ReminderStorage(db_path)
            got = reloaded.get(r_win.id)
            assert got is not None
            self.assertEqual(got.interval_minutes, 45)
            self.assertEqual(got.active_start, "08:00")
            self.assertEqual(got.active_end, "22:00")

        with self.assertRaises(ValueError):
            Reminder.create(title="Zero", schedule_type=SCHEDULE_INTERVAL, interval_minutes=0)
        with self.assertRaises(ValueError):
            Reminder.create(
                title="Half window",
                schedule_type=SCHEDULE_INTERVAL,
                interval_minutes=15,
                active_start="08:00",
            )
        with self.assertRaises(ValueError):
            Reminder.create(
                title="Same window",
                schedule_type=SCHEDULE_INTERVAL,
                interval_minutes=15,
                active_start="08:00",
                active_end="08:00",
            )


class SchedulerTests(unittest.TestCase):
    def test_once_schedule_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = ReminderStorage(Path(tmp) / "reminders.json")
            rem = Reminder.create(
                title="Bayar Listrik",
                time="14:30",
                schedule_type=SCHEDULE_ONCE,
                date="2026-12-18",
            )
            storage.add(rem)

            fired: list[Reminder] = []
            scheduler = ReminderScheduler(storage=storage, notifier=fired.append)

            scheduler.check_due_reminders(datetime(2026, 12, 18, 14, 29, 59))
            self.assertEqual(len(fired), 0)

            scheduler.check_due_reminders(datetime(2026, 12, 18, 14, 30, 5))
            self.assertEqual(len(fired), 1)

            scheduler.check_due_reminders(datetime(2026, 12, 18, 14, 30, 25))
            self.assertEqual(len(fired), 1)

            stored = storage.get(rem.id)
            assert stored is not None
            self.assertEqual(stored.last_triggered, "2026-12-18 14:30:05")
            self.assertFalse(stored.enabled)

    def test_daily_and_pause_resume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = ReminderStorage(Path(tmp) / "reminders.json")
            rem = Reminder.create(title="Minum Air", time="08:00", schedule_type=SCHEDULE_DAILY)
            storage.add(rem)

            fired: list[Reminder] = []
            scheduler = ReminderScheduler(storage=storage, notifier=fired.append)

            scheduler.set_paused(True)
            scheduler.check_due_reminders(datetime(2026, 12, 18, 8, 0, 10))
            self.assertEqual(len(fired), 0)

            scheduler.set_paused(False)
            scheduler.check_due_reminders(datetime(2026, 12, 18, 8, 0, 25))
            scheduler.check_due_reminders(datetime(2026, 12, 18, 8, 0, 45))
            self.assertEqual(len(fired), 1)

            scheduler.check_due_reminders(datetime(2026, 12, 19, 8, 0, 10))
            self.assertEqual(len(fired), 2)

    def test_snooze_5_minutes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = ReminderStorage(Path(tmp) / "reminders.json")
            rem = Reminder.create(title="Rapat Tim", note="Bawa laporan", time="14:00", schedule_type=SCHEDULE_DAILY)

            fired: list[Reminder] = []
            scheduler = ReminderScheduler(storage=storage, notifier=fired.append)

            t0 = datetime(2026, 12, 18, 14, 0, 10)
            due_at = scheduler.snooze(rem, minutes=5, now=t0)
            self.assertEqual(due_at, datetime(2026, 12, 18, 14, 5, 10))
            self.assertEqual(scheduler.pending_snooze_count(), 1)

            # Before 5 minutes -> should not fire
            scheduler.check_due_reminders(datetime(2026, 12, 18, 14, 4, 59))
            self.assertEqual(len(fired), 0)

            # At 5 minutes -> fires once with updated HH:MM label and clears queue
            scheduler.check_due_reminders(datetime(2026, 12, 18, 14, 5, 15))
            self.assertEqual(len(fired), 1)
            self.assertEqual(fired[0].title, "Rapat Tim")
            self.assertEqual(fired[0].time, "14:05")
            self.assertEqual(scheduler.pending_snooze_count(), 0)

            # Subsequent check -> does not repeat
            scheduler.check_due_reminders(datetime(2026, 12, 18, 14, 5, 30))
            self.assertEqual(len(fired), 1)

    def test_weekly_schedule(self) -> None:
        rem = Reminder.create(
            title="Olahraga",
            time="07:00",
            schedule_type=SCHEDULE_WEEKLY,
            weekdays=[0, 6],
        )
        self.assertTrue(is_reminder_due(rem, datetime(2026, 12, 20, 7, 0)))
        self.assertTrue(is_reminder_due(rem, datetime(2026, 12, 21, 7, 0)))
        self.assertFalse(is_reminder_due(rem, datetime(2026, 12, 22, 7, 0)))

    def test_monthly_short_month_clamping(self) -> None:
        rem = Reminder.create(
            title="Tutup Buku",
            time="17:00",
            schedule_type=SCHEDULE_MONTHLY,
            day_of_month=31,
        )
        self.assertFalse(is_reminder_due(rem, datetime(2026, 2, 27, 17, 0)))
        self.assertTrue(is_reminder_due(rem, datetime(2026, 2, 28, 17, 0)))

        self.assertFalse(is_reminder_due(rem, datetime(2028, 2, 28, 17, 0)))
        self.assertTrue(is_reminder_due(rem, datetime(2028, 2, 29, 17, 0)))

        self.assertTrue(is_reminder_due(rem, datetime(2026, 4, 30, 17, 0)))

        self.assertFalse(is_reminder_due(rem, datetime(2026, 1, 30, 17, 0)))
        self.assertTrue(is_reminder_due(rem, datetime(2026, 1, 31, 17, 0)))

    def test_sound_helper_does_not_raise(self) -> None:
        play_notification_sound()

    def test_interval_schedule_active_hours_and_resets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = ReminderStorage(Path(tmp) / "reminders.json")
            created_dt = datetime(2026, 12, 18, 8, 0, 0)
            rem = Reminder.create(
                title="Istirahat Mata",
                note="Lihat jauh 20 detik",
                schedule_type=SCHEDULE_INTERVAL,
                interval_minutes=45,
                active_start="08:00",
                active_end="22:00",
                created_at=format_timestamp(created_dt),
            )
            storage.add(rem)

            fired: list[Reminder] = []
            scheduler = ReminderScheduler(storage=storage, notifier=fired.append)

            # Before 45 minutes elapsed -> no trigger
            scheduler.check_due_reminders(datetime(2026, 12, 18, 8, 44, 59))
            self.assertEqual(len(fired), 0)

            # Exactly 45 minutes -> triggers and records full YYYY-MM-DD HH:MM:SS
            scheduler.check_due_reminders(datetime(2026, 12, 18, 8, 45, 0))
            self.assertEqual(len(fired), 1)
            self.assertEqual(fired[0].time, "08:45")
            stored = storage.get(rem.id)
            assert stored is not None
            self.assertEqual(stored.last_triggered, "2026-12-18 08:45:00")

            # Immediately after & 44m59s later -> does not repeat
            scheduler.check_due_reminders(datetime(2026, 12, 18, 8, 45, 30))
            scheduler.check_due_reminders(datetime(2026, 12, 18, 9, 29, 59))
            self.assertEqual(len(fired), 1)

            # Next 45m tick -> fires again
            scheduler.check_due_reminders(datetime(2026, 12, 18, 9, 30, 0))
            self.assertEqual(len(fired), 2)

            # Outside active hours (22:01 and 07:59) -> blocked even if elapsed >> 45m
            scheduler.check_due_reminders(datetime(2026, 12, 18, 22, 1, 0))
            scheduler.check_due_reminders(datetime(2026, 12, 19, 7, 59, 0))
            self.assertEqual(len(fired), 2)

            # Toggle Off -> On at 11:00:00 resets timer (no immediate spam!)
            storage.toggle(rem.id, enabled=False, now=datetime(2026, 12, 19, 10, 0, 0))
            storage.toggle(rem.id, enabled=True, now=datetime(2026, 12, 19, 11, 0, 0))
            scheduler.check_due_reminders(datetime(2026, 12, 19, 11, 0, 15))
            scheduler.check_due_reminders(datetime(2026, 12, 19, 11, 44, 59))
            self.assertEqual(len(fired), 2)

            # 45 minutes after re-enabling -> fires
            scheduler.check_due_reminders(datetime(2026, 12, 19, 11, 45, 0))
            self.assertEqual(len(fired), 3)

            # Edit at 13:00:00 to 30 minutes resets timer (no immediate spam!)
            edited = Reminder(
                id=rem.id,
                title="Istirahat Mata",
                note="Diubah ke 30 mnt",
                schedule_type=SCHEDULE_INTERVAL,
                interval_minutes=30,
                active_start="08:00",
                active_end="22:00",
                enabled=True,
            )
            storage.update(edited, now=datetime(2026, 12, 19, 13, 0, 0))
            scheduler.check_due_reminders(datetime(2026, 12, 19, 13, 0, 15))
            scheduler.check_due_reminders(datetime(2026, 12, 19, 13, 29, 59))
            self.assertEqual(len(fired), 3)

            scheduler.check_due_reminders(datetime(2026, 12, 19, 13, 30, 0))
            self.assertEqual(len(fired), 4)

    def test_overnight_active_hours(self) -> None:
        self.assertTrue(is_within_active_hours("22:00", "06:00", datetime(2026, 12, 18, 23, 30)))
        self.assertTrue(is_within_active_hours("22:00", "06:00", datetime(2026, 12, 19, 5, 45)))
        self.assertFalse(is_within_active_hours("22:00", "06:00", datetime(2026, 12, 19, 12, 0)))


class IconAndInstanceTests(unittest.TestCase):
    def test_icon_generation(self) -> None:
        img_active = create_tray_icon_image(paused=False, size=64)
        img_paused = create_tray_icon_image(paused=True, size=64)
        self.assertEqual(img_active.size, (64, 64))
        self.assertEqual(img_paused.size, (64, 64))
        self.assertNotEqual(img_active.tobytes(), img_paused.tobytes())

        with tempfile.TemporaryDirectory() as tmp:
            ico_path = ensure_icon_files(Path(tmp))
            self.assertTrue(ico_path.exists())
            with Image.open(ico_path) as ico:
                self.assertEqual(ico.format, "ICO")

    def test_cli_generate_icon(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "custom.ico"
            exit_code = cli_main(["--generate-icon", str(target)])
            self.assertEqual(exit_code, 0)
            self.assertTrue(target.exists())

    def test_single_instance_mutex(self) -> None:
        mutex_name = "Local\\ReminderTrayUnitTestMutex_9089078b"
        g1 = SingleInstanceGuard(mutex_name)
        g2 = SingleInstanceGuard(mutex_name)
        try:
            self.assertTrue(g1.acquire())
            self.assertFalse(g2.acquire())
        finally:
            g1.release()
            g2.release()

        g3 = SingleInstanceGuard(mutex_name)
        try:
            self.assertTrue(g3.acquire())
        finally:
            g3.release()


class UIWindowAndPopupTests(unittest.TestCase):
    def test_window_hidden_form_submit_and_popup_while_withdrawn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            ico_path = ensure_icon_files(tmp_dir)
            storage = ReminderStorage(tmp_dir / "reminders.json")
            paused = [False]
            snoozed_calls: list[tuple[str, int]] = []

            def toggle_pause() -> bool:
                paused[0] = not paused[0]
                return paused[0]

            window = ReminderAppWindow(
                storage=storage,
                icon_ico_path=ico_path,
                get_paused=lambda: paused[0],
                on_toggle_pause=toggle_pause,
                on_snooze=lambda rem, mins: snoozed_calls.append((rem.title, mins)),
            )
            try:
                # Root window starts withdrawn (hidden in System Tray)
                self.assertEqual(window.state(), "withdrawn")

                # Show custom popup while root window is STILL withdrawn
                rem = Reminder.create(
                    title="Waktunya Istirahat",
                    note="Regangkan badan 5 menit",
                    time="14:05",
                    schedule_type=SCHEDULE_DAILY,
                )
                popup = window.show_reminder_popup(rem, play_sound=False)
                self.assertIsInstance(popup, ReminderPopupDialog)
                self.assertEqual(len(window._active_popups), 1)
                self.assertTrue(bool(popup.overrideredirect()))
                self.assertTrue(bool(popup.attributes("-topmost")))
                self.assertEqual(popup.state(), "normal")
                self.assertEqual(window.state(), "withdrawn")

                # Snooze button triggers callback and closes popup
                popup._handle_snooze()
                self.assertEqual(snoozed_calls, [("Waktunya Istirahat", 5)])
                self.assertEqual(len(window._active_popups), 0)

                # Test header "Tes Pop-up" button
                window._handle_test_popup()
                self.assertEqual(len(window._active_popups), 1)
                window.close_all_popups()
                self.assertEqual(len(window._active_popups), 0)

                # Submit form
                window.title_entry.delete(0, "end")
                window.title_entry.insert(0, "Tes UI Reminder")
                window.note_entry.delete(0, "end")
                window.note_entry.insert(0, "Catatan singkat")
                window.time_entry.delete(0, "end")
                window.time_entry.insert(0, "11:15")
                window.schedule_selector.set("Bulanan")
                window._on_schedule_type_changed("Bulanan")
                window.monthly_day_var.set("31")
                window._handle_submit()

                items = storage.list_reminders()
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0].title, "Tes UI Reminder")
                self.assertEqual(items[0].day_of_month, 31)

                # Switch to Interval -> single time input hidden
                window.schedule_selector.set("Interval")
                window._on_schedule_type_changed("Interval")
                self.assertEqual(window.time_input_section.grid_info(), {})

                window.title_entry.delete(0, "end")
                window.title_entry.insert(0, "Minum Air Loop")
                window.interval_minutes_entry.delete(0, "end")
                window.interval_minutes_entry.insert(0, "45")
                window.active_start_entry.delete(0, "end")
                window.active_start_entry.insert(0, "08:00")
                window.active_end_entry.delete(0, "end")
                window.active_end_entry.insert(0, "22:00")
                window._handle_submit()

                all_items = storage.list_reminders()
                self.assertEqual(len(all_items), 2)
                interval_item = next(r for r in all_items if r.schedule_type == SCHEDULE_INTERVAL)
                self.assertEqual(interval_item.interval_minutes, 45)
                self.assertEqual(interval_item.active_start, "08:00")
                self.assertEqual(interval_item.active_end, "22:00")
                self.assertEqual(interval_item.schedule_summary(), "Tiap 45 mnt • 08:00–22:00")

                # Loading interval item into edit mode hides single time input and populates fields
                window._load_into_form(interval_item)
                self.assertEqual(window.time_input_section.grid_info(), {})
                self.assertEqual(window.interval_minutes_entry.get(), "45")
                self.assertEqual(window.active_start_entry.get(), "08:00")
                self.assertEqual(window.active_end_entry.get(), "22:00")

                # Switching back to Harian shows single time input again
                window.schedule_selector.set("Harian")
                window._on_schedule_type_changed("Harian")
                self.assertTrue(bool(window.time_input_section.grid_info()))
            finally:
                window.close_all_popups()
                window.destroy()


if __name__ == "__main__":
    unittest.main()
