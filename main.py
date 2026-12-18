"""Entrypoint for Reminder Tray: single-instance guard, System Tray, scheduler, and UI."""

from __future__ import annotations

import argparse
import ctypes
import io
import logging
import os
import sys
from pathlib import Path

# PyInstaller --noconsole sets sys.stdout/sys.stderr to None on Windows.
# Ensure valid streams BEFORE importing libraries (e.g. customtkinter) that write to sys.stderr.
if sys.stdout is None:
    try:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    except OSError:
        sys.stdout = io.StringIO()
if sys.stderr is None:
    try:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    except OSError:
        sys.stderr = io.StringIO()

import pystray
from pystray import Menu, MenuItem

from scheduler import ReminderScheduler
from storage import ReminderStorage, get_data_dir
from ui import ReminderAppWindow, create_tray_icon_image, ensure_icon_files

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Windows Win32 constants
ERROR_ALREADY_EXISTS = 183
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203


class SingleInstanceGuard:
    """Prevents multiple running instances on Windows via a named kernel Mutex."""

    def __init__(self, mutex_name: str = "Local\\ReminderTraySingleInstanceMutex") -> None:
        self.mutex_name = mutex_name
        self._handle: int | None = None

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_bool,
            ctypes.c_wchar_p,
        ]
        kernel32.CreateMutexW.restype = ctypes.c_void_p

        handle = kernel32.CreateMutexW(None, False, self.mutex_name)
        last_error = ctypes.get_last_error()
        if not handle:
            return False

        self._handle = int(handle)
        if last_error == ERROR_ALREADY_EXISTS:
            self.release()
            return False
        return True

    def release(self) -> None:
        if self._handle is not None and sys.platform == "win32":
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle.restype = ctypes.c_bool
                kernel32.CloseHandle(ctypes.c_void_p(self._handle))
            finally:
                self._handle = None


class DoubleClickTrayIcon(pystray.Icon):
    """pystray.Icon subclass that activates the default action on double-click (Win32)."""

    def _on_notify(self, wparam, lparam):  # type: ignore[override]
        if lparam == WM_LBUTTONDBLCLK:
            self()
            return
        if lparam == WM_LBUTTONUP:
            return
        super()._on_notify(wparam, lparam)


class ReminderTrayController:
    """Coordinates Storage, Scheduler, CustomTkinter Window, and System Tray Icon."""

    def __init__(
        self,
        storage: ReminderStorage | None = None,
        check_interval: float = 15.0,
    ) -> None:
        self.data_dir = get_data_dir()
        self.ico_path = ensure_icon_files(self.data_dir)
        self.storage = storage or ReminderStorage()
        self._shutdown_called = False

        self.scheduler = ReminderScheduler(
            storage=self.storage,
            interval_seconds=check_interval,
            notifier=self._on_scheduler_notify,
            on_triggered=self._on_reminder_triggered,
        )

        self.window = ReminderAppWindow(
            storage=self.storage,
            icon_ico_path=self.ico_path,
            get_paused=lambda: self.scheduler.is_paused,
            on_toggle_pause=self._toggle_pause_from_ui,
            on_snooze=self._handle_snooze,
        )

        self.tray_icon = DoubleClickTrayIcon(
            name="ReminderTray",
            icon=create_tray_icon_image(paused=False, size=64),
            title="Reminder Tray (Aktif)",
            menu=self._build_tray_menu(),
        )

    def _build_tray_menu(self) -> Menu:
        return Menu(
            MenuItem(
                "Buka / Kelola Reminder",
                self._on_tray_open,
                default=True,
            ),
            MenuItem(
                "Tambah Cepat",
                self._on_tray_quick_add,
            ),
            MenuItem(
                lambda _item: (
                    "Resume Notifikasi"
                    if self.scheduler.is_paused
                    else "Pause Notifikasi"
                ),
                self._on_tray_toggle_pause,
            ),
            Menu.SEPARATOR,
            MenuItem(
                "Exit",
                self._on_tray_exit,
            ),
        )

    def _sync_tray_visuals(self) -> None:
        paused = self.scheduler.is_paused
        self.tray_icon.icon = create_tray_icon_image(paused=paused, size=64)
        self.tray_icon.title = (
            "Reminder Tray (Notifikasi Dijeda)" if paused else "Reminder Tray (Aktif)"
        )
        try:
            self.tray_icon.update_menu()
        except Exception:
            pass

    def _toggle_pause_from_ui(self) -> bool:
        paused = self.scheduler.toggle_paused()
        self._sync_tray_visuals()
        return paused

    def _on_tray_open(self, _icon: pystray.Icon, _item: MenuItem) -> None:
        self.window.after(0, lambda: self.window.show_window(focus_quick_add=False))

    def _on_tray_quick_add(self, _icon: pystray.Icon, _item: MenuItem) -> None:
        self.window.after(0, lambda: self.window.show_window(focus_quick_add=True))

    def _on_tray_toggle_pause(self, _icon: pystray.Icon, _item: MenuItem) -> None:
        self.scheduler.toggle_paused()
        self._sync_tray_visuals()
        self.window.after(0, self.window.refresh_pause_state)

    def _on_tray_exit(self, _icon: pystray.Icon, _item: MenuItem) -> None:
        self.window.after(0, self.shutdown)

    def _on_scheduler_notify(self, reminder) -> None:
        """Safely marshal pop-up dialog creation from scheduler thread to Tk main thread."""
        if self._shutdown_called:
            return
        try:
            self.window.after(0, lambda rem=reminder: self.window.show_reminder_popup(rem))
        except Exception:
            logger.exception("Gagal menjadwalkan pop-up reminder di UI thread.")

    def _handle_snooze(self, reminder, minutes: int) -> None:
        self.scheduler.snooze(reminder, minutes=minutes)

    def _on_reminder_triggered(self, _reminder) -> None:
        if self._shutdown_called:
            return
        try:
            self.window.after(0, self.window.refresh_reminder_list)
        except Exception:
            pass

    def run(self) -> None:
        """Start background scheduler, tray icon thread, and hidden Tk mainloop."""
        self.scheduler.start()
        self.tray_icon.run_detached()

        try:
            self.window.mainloop()
        except KeyboardInterrupt:
            self.shutdown()
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Cleanly stop scheduler, tray icon, and Tk window."""
        if self._shutdown_called:
            return
        self._shutdown_called = True

        self.scheduler.stop()

        try:
            self.tray_icon.stop()
        except Exception:
            pass

        try:
            self.window.close_all_popups()
            self.window.quit()
            self.window.destroy()
        except Exception:
            pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Windows Reminder System Tray")
    parser.add_argument(
        "--generate-icon",
        metavar="PATH",
        nargs="?",
        const="reminder_tray.ico",
        help="Generate file .ico via Pillow untuk PyInstaller lalu keluar.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.generate_icon:
        out_path = Path(args.generate_icon).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img = create_tray_icon_image(paused=False, size=256)
        img.save(
            out_path,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
        print(f"Ikon berhasil dibuat: {out_path}")
        return 0

    guard = SingleInstanceGuard()
    if not guard.acquire():
        logger.info("Instance Reminder Tray sudah berjalan di background. Menutup instance ganda.")
        return 0

    try:
        controller = ReminderTrayController(check_interval=15.0)
        controller.run()
    finally:
        guard.release()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
