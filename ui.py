"""Minimal Dark Mode CustomTkinter UI and Pillow icon generator."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw

from scheduler import play_notification_sound
from storage import (
    SCHEDULE_DAILY,
    SCHEDULE_INTERVAL,
    SCHEDULE_MONTHLY,
    SCHEDULE_ONCE,
    SCHEDULE_WEEKLY,
    WEEKDAY_SHORT_ID,
    Reminder,
    ReminderStorage,
)

# Color Palette (Clean Slate Dark Mode)
BG_MAIN = "#0F1117"
BG_CARD = "#171A23"
BG_ITEM = "#1F2430"
BG_ITEM_DISABLED = "#181B24"
BG_INPUT = "#11141C"
BORDER_SUBTLE = "#2B3140"
ACCENT_BLUE = "#3B82F6"
ACCENT_BLUE_HOVER = "#2563EB"
ACCENT_TEAL = "#10B981"
ACCENT_AMBER = "#F59E0B"
ACCENT_RED = "#EF4444"
ACCENT_RED_HOVER = "#DC2626"
TEXT_PRIMARY = "#F3F4F6"
TEXT_SECONDARY = "#9CA3AF"
TEXT_MUTED = "#6B7280"

SCHEDULE_LABELS = {
    "Sekali": SCHEDULE_ONCE,
    "Harian": SCHEDULE_DAILY,
    "Mingguan": SCHEDULE_WEEKLY,
    "Bulanan": SCHEDULE_MONTHLY,
    "Interval": SCHEDULE_INTERVAL,
}
SCHEDULE_TYPE_TO_LABEL = {v: k for k, v in SCHEDULE_LABELS.items()}


def create_tray_icon_image(paused: bool = False, size: int = 256) -> Image.Image:
    """Generate a crisp minimal reminder bell icon via Pillow (no external assets)."""
    canvas_size = max(size, 256)
    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(canvas_size * 0.06)
    radius = int(canvas_size * 0.24)
    bg_color = (71, 85, 105, 255) if paused else (37, 99, 235, 255)
    draw.rounded_rectangle(
        [pad, pad, canvas_size - pad, canvas_size - pad],
        radius=radius,
        fill=bg_color,
    )

    white = (248, 250, 252, 255)
    cx = canvas_size // 2

    # Bell top knob
    knob_r = int(canvas_size * 0.055)
    knob_y = int(canvas_size * 0.22)
    draw.ellipse(
        [cx - knob_r, knob_y - knob_r, cx + knob_r, knob_y + knob_r],
        fill=white,
    )

    # Bell dome (upper rounded half + lower flared body)
    dome_top = int(canvas_size * 0.24)
    dome_w = int(canvas_size * 0.44)
    dome_h = int(canvas_size * 0.42)
    draw.pieslice(
        [cx - dome_w // 2, dome_top, cx + dome_w // 2, dome_top + dome_h],
        start=180,
        end=360,
        fill=white,
    )

    mid_y = dome_top + dome_h // 2
    base_y = int(canvas_size * 0.70)
    flare_w = int(canvas_size * 0.56)
    draw.polygon(
        [
            (cx - dome_w // 2, mid_y),
            (cx + dome_w // 2, mid_y),
            (cx + flare_w // 2, base_y),
            (cx - flare_w // 2, base_y),
        ],
        fill=white,
    )

    # Bell bottom rim
    rim_h = int(canvas_size * 0.075)
    draw.rounded_rectangle(
        [cx - flare_w // 2 - int(canvas_size * 0.03), base_y - rim_h // 2,
         cx + flare_w // 2 + int(canvas_size * 0.03), base_y + rim_h // 2],
        radius=rim_h // 2,
        fill=white,
    )

    # Bell clapper
    clapper_r = int(canvas_size * 0.075)
    clapper_y = int(canvas_size * 0.77)
    draw.ellipse(
        [cx - clapper_r, clapper_y - clapper_r, cx + clapper_r, clapper_y + clapper_r],
        fill=white,
    )

    # Status dot / pause badge in top-right corner
    if paused:
        badge_r = int(canvas_size * 0.16)
        bx = int(canvas_size * 0.78)
        by = int(canvas_size * 0.24)
        draw.ellipse(
            [bx - badge_r, by - badge_r, bx + badge_r, by + badge_r],
            fill=(245, 158, 11, 255),
            outline=(15, 23, 42, 255),
            width=max(2, int(canvas_size * 0.025)),
        )
        # Two vertical pause bars
        bar_w = int(canvas_size * 0.04)
        bar_h = int(canvas_size * 0.14)
        gap = int(canvas_size * 0.03)
        draw.rectangle(
            [bx - gap - bar_w, by - bar_h // 2, bx - gap, by + bar_h // 2],
            fill=(15, 23, 42, 255),
        )
        draw.rectangle(
            [bx + gap, by - bar_h // 2, bx + gap + bar_w, by + bar_h // 2],
            fill=(15, 23, 42, 255),
        )
    else:
        dot_r = int(canvas_size * 0.095)
        dx = int(canvas_size * 0.77)
        dy = int(canvas_size * 0.24)
        draw.ellipse(
            [dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r],
            fill=(52, 211, 153, 255),
            outline=(37, 99, 235, 255),
            width=max(2, int(canvas_size * 0.02)),
        )

    if size != canvas_size:
        img = img.resize((size, size), Image.Resampling.LANCZOS)
    return img


def ensure_icon_files(target_dir: Path, base_name: str = "reminder_tray") -> Path:
    """Generate multi-resolution .ico icon file if missing."""
    target_dir.mkdir(parents=True, exist_ok=True)
    ico_path = target_dir / f"{base_name}.ico"

    if not ico_path.exists():
        base_img = create_tray_icon_image(paused=False, size=256)
        base_img.save(
            ico_path,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )

    return ico_path


class ReminderPopupDialog(ctk.CTkToplevel):
    """Custom dark-mode center-screen reminder pop-up that stays visible until dismissed."""

    POPUP_WIDTH = 430

    def __init__(
        self,
        master: ctk.CTk,
        reminder: Reminder,
        on_snooze: Callable[[Reminder, int], None] | None = None,
        on_close: Callable[[ReminderPopupDialog], None] | None = None,
        cascade_index: int = 0,
        play_sound: bool = True,
    ) -> None:
        super().__init__(master, fg_color="#05070B")

        # Hide while constructing widgets and measuring exact dimensions
        self.withdraw()
        # Frameless floating dialog: stays out of Windows taskbar and works even when master is withdrawn
        self.overrideredirect(True)

        self.reminder = reminder
        self._on_snooze = on_snooze
        self._on_close = on_close
        self._closed = False
        self._drag_origin_x = 0
        self._drag_origin_y = 0

        self._bell_image = ctk.CTkImage(
            light_image=create_tray_icon_image(paused=False, size=64),
            dark_image=create_tray_icon_image(paused=False, size=64),
            size=(36, 36),
        )

        self._build_ui()
        self._position_center(cascade_index=cascade_index)

        # Reveal on top of all other windows and grab focus
        self.deiconify()
        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()

        if play_sound:
            play_notification_sound()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Crisp high-contrast dark card with prominent accent border
        card = ctk.CTkFrame(
            self,
            fg_color="#141824",
            corner_radius=0,
            border_width=2,
            border_color=ACCENT_BLUE,
            width=self.POPUP_WIDTH,
        )
        card.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
        card.grid_columnconfigure(0, weight=1)

        # Top luminous accent bar
        accent_bar = ctk.CTkFrame(card, fg_color=ACCENT_BLUE, height=4, corner_radius=0)
        accent_bar.grid(row=0, column=0, sticky="ew")

        # Header row (draggable)
        header = ctk.CTkFrame(card, fg_color="transparent")
        header.grid(row=1, column=0, sticky="ew", padx=22, pady=(16, 12))
        header.grid_columnconfigure(1, weight=1)

        bell_label = ctk.CTkLabel(header, text="", image=self._bell_image)
        bell_label.grid(row=0, column=0, rowspan=2, padx=(0, 12), sticky="w")

        tag_label = ctk.CTkLabel(
            header,
            text="PENGINGAT",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color="#60A5FA",
            anchor="w",
        )
        tag_label.grid(row=0, column=1, sticky="sw")

        sched_label = ctk.CTkLabel(
            header,
            text=self.reminder.schedule_summary(),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
            anchor="w",
        )
        sched_label.grid(row=1, column=1, sticky="nw")

        time_pill = ctk.CTkLabel(
            header,
            text=self.reminder.time or datetime.now().strftime("%H:%M"),
            font=ctk.CTkFont(family="Consolas", size=18, weight="bold"),
            text_color="#FFFFFF",
            fg_color="#1E293B",
            corner_radius=8,
            padx=12,
            pady=6,
        )
        time_pill.grid(row=0, column=2, rowspan=2, padx=(12, 0), sticky="e")

        # Allow dragging popup via header area
        for drag_widget in (accent_bar, header, bell_label, tag_label, sched_label, time_pill):
            drag_widget.bind("<ButtonPress-1>", self._start_drag)
            drag_widget.bind("<B1-Motion>", self._on_drag)

        # Subtle divider
        ctk.CTkFrame(card, fg_color="#252C3D", height=1, corner_radius=0).grid(
            row=2, column=0, sticky="ew", padx=22
        )

        # Body: Large bold title + optional note
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.grid(row=3, column=0, sticky="ew", padx=22, pady=(14, 16))
        body.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            body,
            text=self.reminder.title,
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
            text_color="#F8FAFC",
            anchor="w",
            justify="left",
            wraplength=self.POPUP_WIDTH - 52,
        ).grid(row=0, column=0, sticky="ew")

        if self.reminder.note:
            note_box = ctk.CTkFrame(
                body,
                fg_color="#1B2130",
                corner_radius=8,
                border_width=1,
                border_color=BORDER_SUBTLE,
            )
            note_box.grid(row=1, column=0, sticky="ew", pady=(10, 0))
            note_box.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(
                note_box,
                text=self.reminder.note,
                font=ctk.CTkFont(family="Segoe UI", size=13),
                text_color="#CBD5E1",
                anchor="w",
                justify="left",
                wraplength=self.POPUP_WIDTH - 76,
            ).grid(row=0, column=0, sticky="ew", padx=12, pady=10)

        # Action Buttons
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=4, column=0, sticky="ew", padx=22, pady=(2, 20))
        btn_row.grid_columnconfigure(0, weight=1)
        btn_row.grid_columnconfigure(1, weight=1)

        self.snooze_btn = ctk.CTkButton(
            btn_row,
            text="Tunda 5 Menit",
            height=40,
            corner_radius=8,
            font=ctk.CTkFont(family="Segoe UI", size=13),
            fg_color="#1F2636",
            hover_color="#2D364D",
            border_width=1,
            border_color="#374151",
            text_color="#E5E7EB",
            command=self._handle_snooze,
        )
        self.snooze_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.ok_btn = ctk.CTkButton(
            btn_row,
            text="OK / Tutup",
            height=40,
            corner_radius=8,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            text_color="#FFFFFF",
            command=self.dismiss,
        )
        self.ok_btn.grid(row=0, column=1, sticky="ew", padx=(8, 0))

    def _position_center(self, cascade_index: int = 0) -> None:
        self.update_idletasks()
        width = self.POPUP_WIDTH + 4
        height = max(self.winfo_reqheight(), 220)
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()

        offset = (cascade_index % 6) * 26
        x = max(16, min(screen_w - width - 16, (screen_w - width) // 2 + offset))
        y = max(16, min(screen_h - height - 16, (screen_h - height) // 2 + offset))
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _start_drag(self, event) -> None:
        self._drag_origin_x = event.x_root - self.winfo_x()
        self._drag_origin_y = event.y_root - self.winfo_y()

    def _on_drag(self, event) -> None:
        new_x = event.x_root - self._drag_origin_x
        new_y = event.y_root - self._drag_origin_y
        self.geometry(f"+{new_x}+{new_y}")

    def _handle_snooze(self) -> None:
        if self._on_snooze is not None:
            self._on_snooze(self.reminder, 5)
        self.dismiss()

    def dismiss(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close is not None:
            try:
                self._on_close(self)
            except Exception:
                pass
        try:
            self.destroy()
        except Exception:
            pass


class ReminderAppWindow(ctk.CTk):
    """Minimal Dark Mode CustomTkinter window that hides to System Tray on close."""

    WINDOW_WIDTH = 900
    WINDOW_HEIGHT = 620

    def __init__(
        self,
        storage: ReminderStorage,
        icon_ico_path: Path | None = None,
        get_paused: Callable[[], bool] | None = None,
        on_toggle_pause: Callable[[], bool] | None = None,
        on_snooze: Callable[[Reminder, int], None] | None = None,
    ) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        super().__init__(fg_color=BG_MAIN)

        # Hide immediately at startup so the app never flashes in the taskbar
        self.withdraw()

        self.storage = storage
        self._get_paused = get_paused or (lambda: False)
        self._on_toggle_pause = on_toggle_pause
        self._on_snooze = on_snooze
        self._active_popups: list[ReminderPopupDialog] = []
        self._editing_id: str | None = None
        self._status_clear_job: str | None = None
        self._positioned_once = False

        self.title("Reminder Tray")
        self.minsize(820, 560)

        if icon_ico_path and icon_ico_path.exists():
            try:
                self.iconbitmap(str(icon_ico_path))
            except Exception:
                pass

        # Closing window hides to System Tray instead of terminating app
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self._weekday_vars: list[ctk.BooleanVar] = [
            ctk.BooleanVar(value=False) for _ in range(7)
        ]

        self._build_layout()
        self._reset_form()
        self.refresh_reminder_list()
        self.refresh_pause_state()

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # --- Top Header ---
        header = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=0, height=56)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        title_wrap = ctk.CTkFrame(header, fg_color="transparent")
        title_wrap.grid(row=0, column=0, padx=20, pady=12, sticky="w")

        ctk.CTkLabel(
            title_wrap,
            text="Reminder Tray",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=TEXT_PRIMARY,
        ).pack(side="left")

        self.active_badge = ctk.CTkLabel(
            title_wrap,
            text="0 aktif",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=ACCENT_TEAL,
            fg_color="#112A25",
            corner_radius=10,
            padx=10,
            pady=2,
        )
        self.active_badge.pack(side="left", padx=(12, 0))

        header_actions = ctk.CTkFrame(header, fg_color="transparent")
        header_actions.grid(row=0, column=2, padx=20, pady=12, sticky="e")

        self.test_popup_btn = ctk.CTkButton(
            header_actions,
            text="Tes Pop-up",
            width=104,
            height=30,
            corner_radius=8,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=BG_ITEM,
            hover_color=BORDER_SUBTLE,
            border_width=1,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            command=self._handle_test_popup,
        )
        self.test_popup_btn.pack(side="left", padx=(0, 8))

        self.pause_btn = ctk.CTkButton(
            header_actions,
            text="Notifikasi: Aktif",
            width=150,
            height=30,
            corner_radius=8,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color="#1B2E28",
            hover_color="#233E35",
            text_color=ACCENT_TEAL,
            command=self._handle_pause_click,
        )
        self.pause_btn.pack(side="left")

        # --- Main Two-Column Content ---
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.grid(row=1, column=0, sticky="nsew", padx=16, pady=(14, 8))
        content.grid_columnconfigure(0, weight=0, minsize=366)
        content.grid_columnconfigure(1, weight=1)
        content.grid_rowconfigure(0, weight=1)

        self._build_form_panel(content)
        self._build_list_panel(content)

        # --- Footer ---
        footer = ctk.CTkFrame(self, fg_color="transparent", height=26)
        footer.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 8))

        ctk.CTkLabel(
            footer,
            text=f"Tutup (X) menyembunyikan ke System Tray  •  Data: {self.storage.file_path}",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_MUTED,
            anchor="w",
        ).pack(fill="x")

    def _build_form_panel(self, parent: ctk.CTkFrame) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=BG_CARD,
            corner_radius=12,
            border_width=1,
            border_color=BORDER_SUBTLE,
            width=366,
        )
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        card.grid_propagate(False)
        card.grid_columnconfigure(0, weight=1)

        self.form_heading = ctk.CTkLabel(
            card,
            text="Tambah Reminder",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        )
        self.form_heading.grid(row=0, column=0, padx=16, pady=(14, 10), sticky="ew")

        # Title
        ctk.CTkLabel(
            card,
            text="Judul Reminder",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 4), sticky="ew")

        self.title_entry = ctk.CTkEntry(
            card,
            placeholder_text="Contoh: Minum air / Standup meeting",
            height=34,
            fg_color=BG_INPUT,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
        )
        self.title_entry.grid(row=2, column=0, padx=16, pady=(0, 10), sticky="ew")
        self.title_entry.bind("<Return>", lambda _e: self._handle_submit())

        # Note (Optional)
        ctk.CTkLabel(
            card,
            text="Catatan Singkat (Opsional)",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).grid(row=3, column=0, padx=16, pady=(0, 4), sticky="ew")

        self.note_entry = ctk.CTkEntry(
            card,
            placeholder_text="Detail singkat (boleh dikosongkan)",
            height=34,
            fg_color=BG_INPUT,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
        )
        self.note_entry.grid(row=4, column=0, padx=16, pady=(0, 10), sticky="ew")
        self.note_entry.bind("<Return>", lambda _e: self._handle_submit())

        # Schedule Type (placed before time so hiding single time input feels natural)
        ctk.CTkLabel(
            card,
            text="Tipe Jadwal",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).grid(row=5, column=0, padx=16, pady=(0, 4), sticky="ew")

        self.schedule_selector = ctk.CTkSegmentedButton(
            card,
            values=["Sekali", "Harian", "Mingguan", "Bulanan", "Interval"],
            font=ctk.CTkFont(family="Segoe UI", size=11),
            selected_color=ACCENT_BLUE,
            selected_hover_color=ACCENT_BLUE_HOVER,
            unselected_color=BG_INPUT,
            unselected_hover_color=BG_ITEM,
            fg_color=BG_INPUT,
            height=32,
            command=self._on_schedule_type_changed,
        )
        self.schedule_selector.grid(row=6, column=0, padx=16, pady=(0, 10), sticky="ew")

        # Single Time HH:MM section (hidden automatically when Interval is selected)
        self.time_input_section = ctk.CTkFrame(card, fg_color="transparent")
        self.time_input_section.grid(row=7, column=0, padx=16, pady=(0, 10), sticky="ew")
        self.time_input_section.grid_columnconfigure(0, weight=1)

        time_label_row = ctk.CTkFrame(self.time_input_section, fg_color="transparent")
        time_label_row.grid(row=0, column=0, pady=(0, 4), sticky="ew")
        ctk.CTkLabel(
            time_label_row,
            text="Jam (HH:MM)",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
        ).pack(side="left")
        ctk.CTkLabel(
            time_label_row,
            text="Format 24 jam",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_MUTED,
        ).pack(side="right")

        self.time_entry = ctk.CTkEntry(
            self.time_input_section,
            placeholder_text="09:00",
            height=34,
            fg_color=BG_INPUT,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
        )
        self.time_entry.grid(row=1, column=0, sticky="ew")
        self.time_entry.bind("<Return>", lambda _e: self._handle_submit())

        # Dynamic Schedule Detail Container
        self.schedule_detail_frame = ctk.CTkFrame(
            card,
            fg_color=BG_INPUT,
            corner_radius=8,
            border_width=1,
            border_color=BORDER_SUBTLE,
            height=138,
        )
        self.schedule_detail_frame.grid(row=8, column=0, padx=16, pady=(0, 12), sticky="ew")
        self.schedule_detail_frame.grid_propagate(False)
        self.schedule_detail_frame.grid_columnconfigure(0, weight=1)

        # Sub-views for each schedule type
        self._build_schedule_subviews()

        # Submit / Cancel Buttons
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=9, column=0, padx=16, pady=(2, 6), sticky="ew")
        btn_row.grid_columnconfigure(0, weight=1)

        self.submit_btn = ctk.CTkButton(
            btn_row,
            text="Tambah Reminder",
            height=36,
            corner_radius=8,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            command=self._handle_submit,
        )
        self.submit_btn.grid(row=0, column=0, sticky="ew")

        self.cancel_edit_btn = ctk.CTkButton(
            btn_row,
            text="Batal",
            width=76,
            height=36,
            corner_radius=8,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            fg_color=BG_ITEM,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_SECONDARY,
            command=self._reset_form,
        )

        # Inline status message
        self.status_label = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=ACCENT_TEAL,
            wraplength=330,
            justify="left",
            anchor="w",
        )
        self.status_label.grid(row=10, column=0, padx=16, pady=(2, 10), sticky="ew")

    def _build_schedule_subviews(self) -> None:
        # 1. Once (YYYY-MM-DD)
        self.once_frame = ctk.CTkFrame(self.schedule_detail_frame, fg_color="transparent")
        self.once_frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self.once_frame,
            text="Tanggal (YYYY-MM-DD)",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).grid(row=0, column=0, padx=10, pady=(8, 4), sticky="ew")

        date_row = ctk.CTkFrame(self.once_frame, fg_color="transparent")
        date_row.grid(row=1, column=0, padx=10, pady=(0, 6), sticky="ew")
        date_row.grid_columnconfigure(0, weight=1)

        self.date_entry = ctk.CTkEntry(
            date_row,
            placeholder_text="YYYY-MM-DD",
            height=30,
            fg_color=BG_CARD,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
        )
        self.date_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        ctk.CTkButton(
            date_row,
            text="Hari Ini",
            width=62,
            height=30,
            corner_radius=6,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color=BG_ITEM,
            hover_color=BORDER_SUBTLE,
            command=lambda: self._set_date_offset(0),
        ).grid(row=0, column=1, padx=(0, 4))

        ctk.CTkButton(
            date_row,
            text="Besok",
            width=54,
            height=30,
            corner_radius=6,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color=BG_ITEM,
            hover_color=BORDER_SUBTLE,
            command=lambda: self._set_date_offset(1),
        ).grid(row=0, column=2)

        # 2. Daily
        self.daily_frame = ctk.CTkFrame(self.schedule_detail_frame, fg_color="transparent")
        ctk.CTkLabel(
            self.daily_frame,
            text="Notifikasi akan berjalan setiap hari\npada jam yang ditentukan.",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=TEXT_SECONDARY,
            justify="left",
            anchor="w",
        ).pack(fill="both", expand=True, padx=12, pady=24)

        # 3. Weekly (Senin - Minggu)
        self.weekly_frame = ctk.CTkFrame(self.schedule_detail_frame, fg_color="transparent")
        ctk.CTkLabel(
            self.weekly_frame,
            text="Pilih Hari (Senin - Minggu)",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(fill="x", padx=10, pady=(8, 4))

        days_grid = ctk.CTkFrame(self.weekly_frame, fg_color="transparent")
        days_grid.pack(fill="x", padx=10, pady=(0, 6))
        for idx, short_name in enumerate(WEEKDAY_SHORT_ID):
            row_idx = 0 if idx < 4 else 1
            col_idx = idx if idx < 4 else idx - 4
            cb = ctk.CTkCheckBox(
                days_grid,
                text=short_name,
                variable=self._weekday_vars[idx],
                width=64,
                checkbox_width=16,
                checkbox_height=16,
                corner_radius=4,
                font=ctk.CTkFont(family="Segoe UI", size=11),
                fg_color=ACCENT_BLUE,
                hover_color=ACCENT_BLUE_HOVER,
                border_color=BORDER_SUBTLE,
                text_color=TEXT_PRIMARY,
            )
            cb.grid(row=row_idx, column=col_idx, sticky="w", padx=(0, 4), pady=4)

        # 4. Monthly (1-31)
        self.monthly_frame = ctk.CTkFrame(self.schedule_detail_frame, fg_color="transparent")
        self.monthly_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self.monthly_frame,
            text="Tanggal Bulanan (1 - 31)",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, padx=10, pady=(8, 4), sticky="ew")

        self.monthly_day_var = ctk.StringVar(value=str(date.today().day))
        self.monthly_day_menu = ctk.CTkOptionMenu(
            self.monthly_frame,
            values=[str(i) for i in range(1, 32)],
            variable=self.monthly_day_var,
            width=84,
            height=28,
            fg_color=BG_CARD,
            button_color=ACCENT_BLUE,
            button_hover_color=ACCENT_BLUE_HOVER,
            dropdown_fg_color=BG_CARD,
            dropdown_hover_color=BG_ITEM,
        )
        self.monthly_day_menu.grid(row=1, column=0, padx=(10, 8), pady=(0, 4), sticky="w")

        ctk.CTkLabel(
            self.monthly_frame,
            text="Bulan pendek (mis. Feb)\njalan di hari terakhir bulan.",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=TEXT_MUTED,
            justify="left",
            anchor="w",
        ).grid(row=1, column=1, padx=(0, 10), pady=(0, 4), sticky="w")

        # 5. Interval (repeat every N minutes + optional active hours)
        self.interval_frame = ctk.CTkFrame(self.schedule_detail_frame, fg_color="transparent")
        self.interval_frame.grid_columnconfigure(0, weight=1)

        interval_top = ctk.CTkFrame(self.interval_frame, fg_color="transparent")
        interval_top.grid(row=0, column=0, padx=10, pady=(10, 6), sticky="ew")

        ctk.CTkLabel(
            interval_top,
            text="Ulangi setiap (menit):",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
        ).pack(side="left")

        self.interval_minutes_entry = ctk.CTkEntry(
            interval_top,
            placeholder_text="45",
            width=72,
            height=28,
            fg_color=BG_CARD,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
        )
        self.interval_minutes_entry.pack(side="left", padx=(8, 6))
        self.interval_minutes_entry.bind("<Return>", lambda _e: self._handle_submit())

        ctk.CTkLabel(
            interval_top,
            text="(min. 1)",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=TEXT_MUTED,
        ).pack(side="left")

        ctk.CTkLabel(
            self.interval_frame,
            text="Jam aktif (opsional, format HH:MM):",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).grid(row=1, column=0, padx=10, pady=(2, 4), sticky="ew")

        active_row = ctk.CTkFrame(self.interval_frame, fg_color="transparent")
        active_row.grid(row=2, column=0, padx=10, pady=(0, 4), sticky="ew")

        self.active_start_entry = ctk.CTkEntry(
            active_row,
            placeholder_text="08:00",
            width=84,
            height=28,
            fg_color=BG_CARD,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
        )
        self.active_start_entry.pack(side="left")
        self.active_start_entry.bind("<Return>", lambda _e: self._handle_submit())

        ctk.CTkLabel(
            active_row,
            text="–",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=TEXT_SECONDARY,
        ).pack(side="left", padx=8)

        self.active_end_entry = ctk.CTkEntry(
            active_row,
            placeholder_text="22:00",
            width=84,
            height=28,
            fg_color=BG_CARD,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
        )
        self.active_end_entry.pack(side="left")
        self.active_end_entry.bind("<Return>", lambda _e: self._handle_submit())

        ctk.CTkLabel(
            self.interval_frame,
            text="Kosongkan jam aktif jika ingin berjalan 24 jam.",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=TEXT_MUTED,
            anchor="w",
        ).grid(row=3, column=0, padx=10, pady=(2, 6), sticky="ew")

    def _build_list_panel(self, parent: ctk.CTkFrame) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=BG_CARD,
            corner_radius=12,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        card.grid(row=0, column=1, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(1, weight=1)

        list_header = ctk.CTkFrame(card, fg_color="transparent")
        list_header.grid(row=0, column=0, padx=16, pady=(14, 8), sticky="ew")

        self.list_heading = ctk.CTkLabel(
            list_header,
            text="Daftar Reminder",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color=TEXT_PRIMARY,
        )
        self.list_heading.pack(side="left")

        self.list_sublabel = ctk.CTkLabel(
            list_header,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_MUTED,
        )
        self.list_sublabel.pack(side="right")

        self.reminder_scroll = ctk.CTkScrollableFrame(
            card,
            fg_color="transparent",
            scrollbar_button_color=BORDER_SUBTLE,
            scrollbar_button_hover_color="#3D465C",
        )
        self.reminder_scroll.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.reminder_scroll.grid_columnconfigure(0, weight=1)

    def _on_schedule_type_changed(self, selected_label: str) -> None:
        for frame in (
            self.once_frame,
            self.daily_frame,
            self.weekly_frame,
            self.monthly_frame,
            self.interval_frame,
        ):
            frame.grid_forget()

        schedule_type = SCHEDULE_LABELS.get(selected_label, SCHEDULE_DAILY)
        if schedule_type == SCHEDULE_INTERVAL:
            self.time_input_section.grid_remove()
            self.interval_frame.grid(row=0, column=0, sticky="nsew")
        else:
            self.time_input_section.grid()
            if schedule_type == SCHEDULE_ONCE:
                self.once_frame.grid(row=0, column=0, sticky="nsew")
            elif schedule_type == SCHEDULE_DAILY:
                self.daily_frame.grid(row=0, column=0, sticky="nsew")
            elif schedule_type == SCHEDULE_WEEKLY:
                self.weekly_frame.grid(row=0, column=0, sticky="nsew")
            elif schedule_type == SCHEDULE_MONTHLY:
                self.monthly_frame.grid(row=0, column=0, sticky="nsew")

    def _set_date_offset(self, days: int) -> None:
        target = date.today() + timedelta(days=days)
        self.date_entry.delete(0, "end")
        self.date_entry.insert(0, target.isoformat())

    def _set_status(self, message: str, is_error: bool = False) -> None:
        if self._status_clear_job is not None:
            try:
                self.after_cancel(self._status_clear_job)
            except Exception:
                pass
            self._status_clear_job = None

        self.status_label.configure(
            text=message,
            text_color=ACCENT_RED if is_error else ACCENT_TEAL,
        )
        if message and not is_error:
            self._status_clear_job = self.after(
                4000, lambda: self.status_label.configure(text="")
            )

    def _reset_form(self) -> None:
        self._editing_id = None
        self.form_heading.configure(text="Tambah Reminder")
        self.submit_btn.configure(text="Tambah Reminder")
        self.cancel_edit_btn.grid_forget()

        self.title_entry.delete(0, "end")
        self.note_entry.delete(0, "end")

        default_time = (datetime.now() + timedelta(minutes=5)).strftime("%H:%M")
        self.time_entry.delete(0, "end")
        self.time_entry.insert(0, default_time)

        self.date_entry.delete(0, "end")
        self.date_entry.insert(0, date.today().isoformat())

        today_wd = date.today().weekday()
        for idx, var in enumerate(self._weekday_vars):
            var.set(idx == today_wd)

        self.monthly_day_var.set(str(date.today().day))

        self.interval_minutes_entry.delete(0, "end")
        self.interval_minutes_entry.insert(0, "45")
        self.active_start_entry.delete(0, "end")
        self.active_end_entry.delete(0, "end")

        self.schedule_selector.set("Harian")
        self._on_schedule_type_changed("Harian")
        self._set_status("")

    def _load_into_form(self, reminder: Reminder) -> None:
        self._editing_id = reminder.id
        self.form_heading.configure(text="Edit Reminder")
        self.submit_btn.configure(text="Simpan Perubahan")
        self.cancel_edit_btn.grid(row=0, column=1, padx=(8, 0))

        self.title_entry.delete(0, "end")
        self.title_entry.insert(0, reminder.title)

        self.note_entry.delete(0, "end")
        self.note_entry.insert(0, reminder.note)

        self.time_entry.delete(0, "end")
        if reminder.time:
            self.time_entry.insert(0, reminder.time)
        else:
            self.time_entry.insert(0, (datetime.now() + timedelta(minutes=5)).strftime("%H:%M"))

        label = SCHEDULE_TYPE_TO_LABEL.get(reminder.schedule_type, "Harian")
        self.schedule_selector.set(label)
        self._on_schedule_type_changed(label)

        if reminder.date:
            self.date_entry.delete(0, "end")
            self.date_entry.insert(0, reminder.date)

        for idx, var in enumerate(self._weekday_vars):
            var.set(idx in reminder.weekdays)

        if reminder.day_of_month is not None:
            self.monthly_day_var.set(str(reminder.day_of_month))

        if reminder.interval_minutes is not None:
            self.interval_minutes_entry.delete(0, "end")
            self.interval_minutes_entry.insert(0, str(reminder.interval_minutes))

        self.active_start_entry.delete(0, "end")
        if reminder.active_start:
            self.active_start_entry.insert(0, reminder.active_start)

        self.active_end_entry.delete(0, "end")
        if reminder.active_end:
            self.active_end_entry.insert(0, reminder.active_end)

        self._set_status("Mode edit aktif.")
        self.title_entry.focus_set()

    def _handle_submit(self) -> None:
        title = self.title_entry.get().strip()
        note = self.note_entry.get().strip()
        schedule_label = self.schedule_selector.get()
        schedule_type = SCHEDULE_LABELS.get(schedule_label, SCHEDULE_DAILY)
        time_str = "" if schedule_type == SCHEDULE_INTERVAL else self.time_entry.get().strip()

        date_str: str | None = None
        weekdays: list[int] = []
        day_of_month: int | None = None
        interval_minutes: int | None = None
        active_start: str | None = None
        active_end: str | None = None

        if schedule_type == SCHEDULE_ONCE:
            date_str = self.date_entry.get().strip()
        elif schedule_type == SCHEDULE_WEEKLY:
            weekdays = [idx for idx, var in enumerate(self._weekday_vars) if var.get()]
        elif schedule_type == SCHEDULE_MONTHLY:
            try:
                day_of_month = int(self.monthly_day_var.get())
            except ValueError:
                self._set_status("Tanggal bulanan tidak valid.", is_error=True)
                return
        elif schedule_type == SCHEDULE_INTERVAL:
            raw_minutes = self.interval_minutes_entry.get().strip()
            try:
                interval_minutes = int(raw_minutes)
            except ValueError:
                self._set_status("Interval harus berupa angka bulat minimal 1 menit.", is_error=True)
                return
            active_start = self.active_start_entry.get().strip() or None
            active_end = self.active_end_entry.get().strip() or None

        try:
            if self._editing_id is not None:
                existing = self.storage.get(self._editing_id)
                enabled_state = existing.enabled if existing else True
                updated = Reminder(
                    id=self._editing_id,
                    title=title,
                    note=note,
                    time=time_str,
                    schedule_type=schedule_type,
                    date=date_str,
                    weekdays=weekdays,
                    day_of_month=day_of_month,
                    interval_minutes=interval_minutes,
                    active_start=active_start,
                    active_end=active_end,
                    enabled=enabled_state,
                )
                self.storage.update(updated)
                self._reset_form()
                self._set_status("Perubahan reminder berhasil disimpan.")
            else:
                new_reminder = Reminder.create(
                    title=title,
                    note=note,
                    time=time_str,
                    schedule_type=schedule_type,
                    date=date_str,
                    weekdays=weekdays,
                    day_of_month=day_of_month,
                    interval_minutes=interval_minutes,
                    active_start=active_start,
                    active_end=active_end,
                    enabled=True,
                )
                self.storage.add(new_reminder)
                self._reset_form()
                self._set_status("Reminder berhasil ditambahkan.")
        except ValueError as exc:
            self._set_status(str(exc), is_error=True)
            return
        except Exception as exc:
            self._set_status(f"Gagal menyimpan: {exc}", is_error=True)
            return

        self.refresh_reminder_list()

    def _handle_toggle_reminder(self, reminder_id: str, switch_var: ctk.BooleanVar) -> None:
        try:
            self.storage.toggle(reminder_id, enabled=switch_var.get())
        except KeyError:
            pass
        self.refresh_reminder_list()

    def _handle_delete_reminder(self, reminder_id: str) -> None:
        self.storage.delete(reminder_id)
        if self._editing_id == reminder_id:
            self._reset_form()
        self.refresh_reminder_list()
        self._set_status("Reminder dihapus.")

    def _handle_pause_click(self) -> None:
        if self._on_toggle_pause is not None:
            self._on_toggle_pause()
        self.refresh_pause_state()

    def _handle_test_popup(self) -> None:
        sample = Reminder.create(
            title="Tes Pop-up Reminder",
            note="Pop-up ini tampil di tengah layar, selalu di paling depan, dan tetap terbuka sampai Anda klik tombol.",
            time=datetime.now().strftime("%H:%M"),
            schedule_type=SCHEDULE_DAILY,
        )
        self.show_reminder_popup(sample)

    def show_reminder_popup(
        self,
        reminder: Reminder,
        play_sound: bool = True,
    ) -> ReminderPopupDialog:
        """Display a center-screen topmost custom pop-up on the main UI thread."""
        popup = ReminderPopupDialog(
            master=self,
            reminder=reminder,
            on_snooze=self._handle_popup_snooze,
            on_close=self._remove_popup_ref,
            cascade_index=len(self._active_popups),
            play_sound=play_sound,
        )
        self._active_popups.append(popup)
        return popup

    def _handle_popup_snooze(self, reminder: Reminder, minutes: int) -> None:
        if self._on_snooze is not None:
            self._on_snooze(reminder, minutes)
        self._set_status(f"Reminder '{reminder.title}' ditunda {minutes} menit.")

    def _remove_popup_ref(self, popup: ReminderPopupDialog) -> None:
        if popup in self._active_popups:
            self._active_popups.remove(popup)

    def close_all_popups(self) -> None:
        for popup in list(self._active_popups):
            popup.dismiss()
        self._active_popups.clear()

    def refresh_pause_state(self) -> None:
        """Sync UI pause indicator with scheduler state."""
        paused = self._get_paused()
        if paused:
            self.pause_btn.configure(
                text="Notifikasi: Dijeda",
                fg_color="#3B2E17",
                hover_color="#4E3B1D",
                text_color=ACCENT_AMBER,
            )
        else:
            self.pause_btn.configure(
                text="Notifikasi: Aktif",
                fg_color="#1B2E28",
                hover_color="#233E35",
                text_color=ACCENT_TEAL,
            )

    def refresh_reminder_list(self) -> None:
        """Re-render all reminder cards from storage."""
        for child in self.reminder_scroll.winfo_children():
            child.destroy()

        reminders = self.storage.list_reminders()
        active_count = sum(1 for r in reminders if r.enabled)

        self.active_badge.configure(text=f"{active_count} aktif")
        self.list_sublabel.configure(text=f"Total {len(reminders)} reminder")

        if not reminders:
            empty_box = ctk.CTkFrame(self.reminder_scroll, fg_color="transparent")
            empty_box.grid(row=0, column=0, sticky="nsew", pady=60)
            ctk.CTkLabel(
                empty_box,
                text="Belum ada reminder",
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                text_color=TEXT_SECONDARY,
            ).pack()
            ctk.CTkLabel(
                empty_box,
                text="Tambahkan jadwal baru melalui form di sebelah kiri.",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=TEXT_MUTED,
            ).pack(pady=(4, 0))
            return

        for idx, reminder in enumerate(reminders):
            self._render_reminder_card(idx, reminder)

    def _render_reminder_card(self, row_idx: int, reminder: Reminder) -> None:
        is_on = reminder.enabled
        card = ctk.CTkFrame(
            self.reminder_scroll,
            fg_color=BG_ITEM if is_on else BG_ITEM_DISABLED,
            corner_radius=10,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        card.grid(row=row_idx, column=0, sticky="ew", pady=(0, 8), padx=2)
        card.grid_columnconfigure(0, weight=1)

        # Top row: Time badge + schedule summary + switch
        top_row = ctk.CTkFrame(card, fg_color="transparent")
        top_row.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))

        is_interval = reminder.schedule_type == SCHEDULE_INTERVAL
        badge_text = "LOOP" if is_interval else reminder.time
        badge_bg = "#0D9488" if (is_on and is_interval) else (ACCENT_BLUE if is_on else BORDER_SUBTLE)

        time_badge = ctk.CTkLabel(
            top_row,
            text=badge_text,
            font=ctk.CTkFont(family="Consolas", size=12 if is_interval else 13, weight="bold"),
            text_color="#FFFFFF" if is_on else TEXT_MUTED,
            fg_color=badge_bg,
            corner_radius=6,
            padx=8,
            pady=2,
        )
        time_badge.pack(side="left")

        ctk.CTkLabel(
            top_row,
            text=reminder.schedule_summary(),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=TEXT_SECONDARY if is_on else TEXT_MUTED,
        ).pack(side="left", padx=(8, 0))

        if not is_on:
            status_text = (
                "Selesai"
                if (reminder.schedule_type == SCHEDULE_ONCE and reminder.last_triggered)
                else "Nonaktif"
            )
            ctk.CTkLabel(
                top_row,
                text=status_text,
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                text_color=TEXT_MUTED,
                fg_color=BG_INPUT,
                corner_radius=6,
                padx=7,
                pady=1,
            ).pack(side="left", padx=(8, 0))

        switch_var = ctk.BooleanVar(value=is_on)
        toggle_switch = ctk.CTkSwitch(
            top_row,
            text="",
            width=40,
            switch_width=36,
            switch_height=18,
            variable=switch_var,
            progress_color=ACCENT_TEAL,
            button_color=TEXT_PRIMARY,
            fg_color=BORDER_SUBTLE,
            command=lambda rid=reminder.id, var=switch_var: self._handle_toggle_reminder(rid, var),
        )
        toggle_switch.pack(side="right")

        # Title
        ctk.CTkLabel(
            card,
            text=reminder.title,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=TEXT_PRIMARY if is_on else TEXT_MUTED,
            anchor="w",
            wraplength=410,
            justify="left",
        ).grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 2))

        # Optional Note
        if reminder.note:
            ctk.CTkLabel(
                card,
                text=reminder.note,
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=TEXT_SECONDARY if is_on else TEXT_MUTED,
                anchor="w",
                wraplength=410,
                justify="left",
            ).grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 4))

        # Bottom row: last_triggered + Edit / Hapus buttons
        bottom_row = ctk.CTkFrame(card, fg_color="transparent")
        bottom_row.grid(row=3, column=0, sticky="ew", padx=12, pady=(4, 10))

        if reminder.last_triggered:
            ctk.CTkLabel(
                bottom_row,
                text=f"Terakhir muncul: {reminder.last_triggered}",
                font=ctk.CTkFont(family="Segoe UI", size=10),
                text_color=TEXT_MUTED,
            ).pack(side="left")

        ctk.CTkButton(
            bottom_row,
            text="Hapus",
            width=62,
            height=26,
            corner_radius=6,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#2D1B22",
            hover_color=ACCENT_RED_HOVER,
            text_color="#FCA5A5",
            command=lambda rid=reminder.id: self._handle_delete_reminder(rid),
        ).pack(side="right")

        ctk.CTkButton(
            bottom_row,
            text="Edit",
            width=56,
            height=26,
            corner_radius=6,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color=BG_CARD,
            hover_color=BORDER_SUBTLE,
            text_color=TEXT_PRIMARY,
            command=lambda rem=reminder: self._load_into_form(rem),
        ).pack(side="right", padx=(0, 6))

    def _center_window(self) -> None:
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        x = max(0, (screen_w - self.WINDOW_WIDTH) // 2)
        y = max(0, (screen_h - self.WINDOW_HEIGHT) // 2)
        self.geometry(f"{self.WINDOW_WIDTH}x{self.WINDOW_HEIGHT}+{x}+{y}")

    def show_window(self, focus_quick_add: bool = False) -> None:
        """Restore window from System Tray and bring to foreground."""
        if not self._positioned_once:
            self._center_window()
            self._positioned_once = True

        self.refresh_reminder_list()
        self.refresh_pause_state()

        if focus_quick_add:
            self._reset_form()

        self.deiconify()
        self.lift()
        self.focus_force()

        # Brief topmost toggle guarantees focus on Windows when launched from Tray
        self.attributes("-topmost", True)
        self.after(150, lambda: self.attributes("-topmost", False))

        if focus_quick_add:
            self.after(50, self.title_entry.focus_set)

    def hide_to_tray(self) -> None:
        """Hide window without terminating the application."""
        self.withdraw()
