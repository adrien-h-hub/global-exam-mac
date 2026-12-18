"""Canvas widgets for the Cadran interface.

They draw their own rounded shapes so hover, press, pop and draw-in motion
match the approved HTML preview without paid libraries.  The app passes fonts
and palettes so these widgets stay free of the dashboard's copy.
"""

import time
import tkinter as tk

from . import cadran, ui


def _rounded_points(x0, y0, x1, y1, radius, steps=6):
    r = max(0.0, min(float(radius), (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    points = []
    corners = (
        (x1 - r, y0 + r, -90.0),
        (x1 - r, y1 - r, 0.0),
        (x0 + r, y1 - r, 90.0),
        (x0 + r, y0 + r, 180.0),
    )
    import math

    for cx, cy, start in corners:
        for index in range(steps + 1):
            angle = math.radians(start + 90.0 * index / steps)
            points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def _flatten_points(points):
    flat = []
    for x, y in points:
        flat.extend((x, y))
    return flat


def _default_font(role, size, weight="normal"):
    family = "Helvetica" if role != "mono" else "Courier"
    return (family, int(size), weight)


class CadranButton(tk.Canvas):
    """Canvas button with Cadran hover, press motion and optional two-line card."""

    def __init__(
        self,
        parent,
        text="",
        command=None,
        *,
        width=150,
        height=44,
        bg="#f2c46a",
        fg="#0e0f0e",
        hover_bg=None,
        radius=10,
        font=None,
        caption=None,
        caption_color=None,
        border_color=None,
        base_bg="#0e0f0e",
        layout="center",
        motion=True,
        on_hover=None,
        a11y_name=None,
    ):
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=base_bg,
            highlightthickness=0,
            bd=0,
        )
        self._text = str(text or "")
        self._command = command
        self._width = int(width)
        self._base_width = int(width)
        self._height = int(height)
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg or cadran.blend_hex(bg, "#ffffff", 0.12)
        self._radius = int(radius)
        self._font = font or _default_font("body", 11, "bold")
        self._caption = caption
        self._caption_color = caption_color
        self._border = border_color
        self._layout = layout
        self._motion = bool(motion)
        self._on_hover = on_hover
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._hover_t = 0.0
        self._press_t = 0.0
        self._ripple = 0.0
        self._anim_token = 0
        self._focused = False
        try:
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            self.bind("<ButtonPress-1>", self._on_press)
            self.bind("<ButtonRelease-1>", self._on_release)
            self.bind("<Configure>", self._on_configure)
            self.bind("<FocusIn>", lambda _e: self._set_focused(True))
            self.bind("<FocusOut>", lambda _e: self._set_focused(False))
            self.bind("<Return>", self._on_key)
            self.bind("<space>", self._on_key)
            self.bind("<KP_Enter>", self._on_key)
        except Exception:
            pass
        label = str(a11y_name or text or caption or "Button")
        ui.describe_widget(self, label, label)
        self._draw()

    def _exists(self):
        try:
            return bool(self.winfo_exists())
        except Exception:
            return True

    def _on_configure(self, event=None):
        width = int(getattr(event, "width", 0) or 0)
        if width > 1 and width != self._width:
            self._width = width
            self._base_width = width
            self._draw()

    def _draw(self):
        try:
            self.delete("all")
        except Exception:
            return
        width = max(4, int(self._width))
        height = max(4, int(self._height))
        scale = 1.0 - 0.06 * cadran.clamp01(self._press_t)
        inset = (1.0 - scale) * width / 2.0
        inset_y = (1.0 - scale) * height / 2.0
        radius = max(
            0.0,
            min(
                float(self._radius),
                (width - 2 * inset) / 2.0,
                (height - 2 * inset_y) / 2.0,
            ),
        )
        points = _rounded_points(
            inset,
            inset_y,
            width - inset,
            height - inset_y,
            radius,
            steps=6,
        )
        fill = (
            cadran.blend_hex(self._bg, self._hover_bg, self._hover_t)
            if self._enabled
            else self._bg
        )
        if self._ripple > 0:
            fill = cadran.blend_hex(fill, "#ffffff", 0.32 * cadran.clamp01(self._ripple))
        options = {"fill": fill}
        if self._border:
            options.update({"outline": self._border, "width": 1})
        else:
            options.update({"outline": "", "width": 0})
        if self._focused:
            options.update({"outline": self._fg, "width": 2})
        try:
            self.create_polygon(*_flatten_points(points), **options)
            if self._layout == "card":
                if self._caption:
                    self.create_text(
                        14,
                        14,
                        anchor="nw",
                        text=self._caption,
                        fill=self._caption_color or self._fg,
                        font=_default_font("mono", 8, "bold"),
                    )
                self.create_text(
                    14,
                    height - 14,
                    anchor="sw",
                    text=self._text,
                    fill=self._fg,
                    font=self._font,
                )
            elif self._text:
                self.create_text(
                    width / 2.0,
                    height / 2.0 + (1 if self._pressed else 0),
                    anchor="center",
                    text=self._text,
                    fill=self._fg,
                    font=self._font,
                    width=max(20, width - 16),
                    justify="center",
                )
        except Exception:
            pass

    def _animate(self, attr, target, duration=140):
        if not self._motion:
            setattr(self, attr, float(target))
            self._draw()
            return
        start = float(getattr(self, attr))
        if abs(target - start) < 0.001:
            setattr(self, attr, float(target))
            return
        self._anim_token += 1
        token = self._anim_token
        started = time.monotonic()

        def step():
            if token != self._anim_token or not self._exists():
                return
            k = min(1.0, (time.monotonic() - started) * 1000.0 / max(1, duration))
            setattr(self, attr, cadran.lerp(start, target, cadran.ease_out_cubic(k)))
            self._draw()
            if k < 1.0:
                try:
                    self.after(16, step)
                except Exception:
                    pass

        step()

    def _on_enter(self, _event=None):
        if not self._enabled:
            return
        self._hover = True
        self._animate("_hover_t", 1.0, 180)
        if callable(self._on_hover):
            self._on_hover(True)

    def _on_leave(self, _event=None):
        self._hover = False
        self._pressed = False
        self._animate("_hover_t", 0.0, 220)
        if callable(self._on_hover):
            self._on_hover(False)

    def _on_press(self, _event=None):
        if not self._enabled:
            return
        self._pressed = True
        self._ripple = 1.0
        self._animate("_press_t", 1.0, 70)

    def _set_focused(self, focused):
        self._focused = bool(focused)
        self._draw()

    def _on_key(self, _event=None):
        if not self._enabled:
            return "break"
        self._on_press()
        self._on_release()
        return "break"

    def _on_release(self, _event=None):
        if not self._enabled or not self._pressed:
            return
        self._pressed = False
        self._animate("_press_t", 0.0, 130)
        if self._motion:
            self._anim_token += 1
            token = self._anim_token
            started = time.monotonic()

            def fade():
                if token != self._anim_token or not self._exists():
                    return
                k = min(1.0, (time.monotonic() - started) * 1000.0 / 300.0)
                self._ripple = 1.0 - k
                self._draw()
                if k < 1.0:
                    try:
                        self.after(16, fade)
                    except Exception:
                        pass

            fade()
        if callable(self._command):
            self._command()

    def set_text(self, text=None, caption=None):
        if text is not None:
            self._text = str(text)
        if caption is not None:
            self._caption = str(caption)
        self._draw()

    def set_colors(
        self, bg=None, fg=None, hover_bg=None, caption_color=None, border_color=None
    ):
        if bg is not None:
            self._bg = bg
        if fg is not None:
            self._fg = fg
        if hover_bg is not None:
            self._hover_bg = hover_bg
        if caption_color is not None:
            self._caption_color = caption_color
        if border_color is not None:
            self._border = border_color
        self._draw()

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        try:
            self.configure(takefocus=self._enabled)
        except Exception:
            pass
        self._draw()

    def set_height(self, height):
        self._height = max(8, int(height))
        try:
            self.configure(height=self._height)
        except Exception:
            pass
        self._draw()

    def pop(self):
        """Short pop used when an hour turns on."""
        if not self._motion:
            self._draw()
            return
        self._anim_token += 1
        token = self._anim_token
        started = time.monotonic()
        base = int(self._base_width)

        def step():
            if token != self._anim_token or not self._exists():
                return
            k = min(1.0, (time.monotonic() - started) * 1000.0 / 260.0)
            self._width = int(base * (0.86 + 0.14 * cadran.ease_out_back(k)))
            self._draw()
            if k < 1.0:
                try:
                    self.after(16, step)
                except Exception:
                    pass
            else:
                self._width = base

        step()


class CadranBar(tk.Canvas):
    """Rounded progress bar with an eased width animation."""

    def __init__(
        self,
        parent,
        *,
        height=8,
        width=300,
        track="#2b2e2b",
        accent="#f2c46a",
        base_bg="#151614",
        radius=4,
        motion=True,
    ):
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=base_bg,
            highlightthickness=0,
            bd=0,
        )
        self._height = int(height)
        self._width = int(width)
        self._track = track
        self._accent = accent
        self._radius = int(radius)
        self._motion = bool(motion)
        self._value = 0.0
        self._progress = 0.0
        self._anim_token = 0
        try:
            self.bind("<Configure>", self._on_configure)
        except Exception:
            pass
        self._draw()

    def _on_configure(self, event=None):
        width = int(getattr(event, "width", 0) or 0)
        if width > 1:
            self._width = width
            self._draw()

    def _draw(self):
        try:
            self.delete("all")
        except Exception:
            return
        width = max(2, int(self._width))
        height = max(2, int(self._height))
        points = _rounded_points(0, 0, width, height, min(self._radius, height / 2), steps=5)
        try:
            self.create_polygon(*_flatten_points(points), fill=self._track, outline="")
            fill_w = width * cadran.clamp01(self._progress)
            if fill_w > 0.5:
                fill_points = _rounded_points(
                    0,
                    0,
                    max(height, fill_w),
                    height,
                    min(self._radius, height / 2),
                    steps=5,
                )
                self.create_polygon(
                    *_flatten_points(fill_points), fill=self._accent, outline=""
                )
        except Exception:
            pass

    def set(self, value, animate=True):
        target = cadran.clamp01(value)
        self._value = target
        self._anim_token += 1
        token = self._anim_token
        if not animate or not self._motion:
            self._progress = target
            self._draw()
            return
        self._progress = 0.0
        self._draw()
        started = time.monotonic()

        def step():
            if token != self._anim_token:
                return
            k = min(1.0, (time.monotonic() - started) * 1000.0 / 700.0)
            self._progress = target * cadran.ease_out_cubic(k)
            self._draw()
            if k < 1.0:
                try:
                    self.after(16, step)
                except Exception:
                    pass

        step()

    def get(self):
        return self._value


class CadranSwitch(tk.Canvas):
    """44×24 toggle with a sliding knob."""

    def __init__(
        self,
        parent,
        value=False,
        command=None,
        *,
        base_bg="#151614",
        track_on="#f2c46a",
        track_off="#2b2e2b",
        knob_on="#0e0f0e",
        knob_off="#9aa09a",
        motion=True,
        a11y_name=None,
        focus_color=None,
    ):
        super().__init__(
            parent, width=44, height=24, bg=base_bg, highlightthickness=0, bd=0
        )
        self._value = bool(value)
        self._command = command
        self._track_on = track_on
        self._track_off = track_off
        self._knob_on = knob_on
        self._knob_off = knob_off
        self._motion = bool(motion)
        self._t = 1.0 if self._value else 0.0
        self._anim_token = 0
        self._focus_color = focus_color or cadran.ACCENT_YELLOW
        self._focused = False
        try:
            self.bind("<ButtonRelease-1>", self._click)
            self.bind("<FocusIn>", lambda _e: self._set_focused(True))
            self.bind("<FocusOut>", lambda _e: self._set_focused(False))
            self.bind("<Return>", self._on_key)
            self.bind("<space>", self._on_key)
            self.bind("<KP_Enter>", self._on_key)
        except Exception:
            pass
        label = str(a11y_name or "Toggle")
        ui.describe_widget(self, label, label)
        self._draw()

    def _draw(self):
        try:
            self.delete("all")
            fill = cadran.blend_hex(self._track_off, self._track_on, self._t)
            knob = cadran.blend_hex(self._knob_off, self._knob_on, self._t)
            track = _rounded_points(0, 0, 44, 24, 12, steps=6)
            self.create_polygon(*_flatten_points(track), fill=fill, outline="")
            eased = (
                cadran.ease_out_back(self._t) if 0 < self._t < 1 else self._t
            )
            cx = cadran.lerp(12.0, 32.0, eased)
            self.create_oval(cx - 9, 3, cx + 9, 21, fill=knob, outline="")
            if self._focused:
                ring = _rounded_points(1.5, 1.5, 42.5, 22.5, 11, steps=6)
                self.create_polygon(
                    *_flatten_points(ring),
                    fill="",
                    outline=self._focus_color,
                    width=2,
                )
        except Exception:
            pass

    def _set_focused(self, focused):
        self._focused = bool(focused)
        self._draw()

    def _on_key(self, _event=None):
        self._click()
        return "break"

    def _click(self, _event=None):
        self._value = not self._value
        self._animate(1.0 if self._value else 0.0)
        if callable(self._command):
            self._command(self._value)

    def _animate(self, target):
        if not self._motion:
            self._t = float(target)
            self._draw()
            return
        self._anim_token += 1
        token = self._anim_token
        start = self._t
        started = time.monotonic()

        def step():
            if token != self._anim_token:
                return
            k = min(1.0, (time.monotonic() - started) * 1000.0 / 220.0)
            self._t = cadran.lerp(start, target, cadran.ease_out_cubic(k))
            self._draw()
            if k < 1.0:
                try:
                    self.after(16, step)
                except Exception:
                    pass

        step()

    def get(self):
        return self._value

    def set(self, value, notify=False):
        self._value = bool(value)
        self._animate(1.0 if self._value else 0.0)
        if notify and callable(self._command):
            self._command(self._value)


class CadranArch(tk.Canvas):
    """Central rounded arch dial with the running-activity progress."""

    def __init__(
        self,
        parent,
        *,
        width=cadran.ARCH_WIDTH,
        height=cadran.ARCH_HEIGHT,
        palette=None,
        base_bg=None,
        motion=True,
    ):
        self._palette = dict(palette or cadran.palette("dark"))
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=base_bg or self._palette["bg"],
            highlightthickness=0,
            bd=0,
        )
        self._width = int(width)
        self._height = int(height)
        self._motion = bool(motion)
        self._state = (0.0, "", "", "")
        self._drawn_state = None

    def set_state(self, ratio, caption, number, activity):
        state = (
            cadran.clamp01(ratio),
            str(caption or ""),
            str(number or ""),
            str(activity or ""),
        )
        self._state = state
        if state == self._drawn_state:
            return
        self._drawn_state = state
        self._draw()

    def _draw(self):
        ratio, caption, number, activity = self._state
        pal = self._palette
        width = float(self._width)
        height = float(self._height)
        margin = 2.0
        radius = min(
            cadran.ARCH_RADIUS, (width - 2 * margin) / 2.0, (height - 2 * margin) / 2.0
        )
        try:
            self.delete("all")
            outline = cadran.rounded_rect_perimeter(
                width - 2 * margin, height - 2 * margin, radius
            )
            shape = [(margin + x, margin + y) for x, y in outline]
            self.create_polygon(
                *_flatten_points(shape), fill=pal["surface"], outline=""
            )
            self.create_line(
                *_flatten_points(shape),
                fill=pal["track"],
                width=3,
                capstyle=tk.ROUND,
                joinstyle=tk.ROUND,
            )
            if ratio > 0.0005:
                partial = cadran.partial_polyline(shape, ratio)
                if len(partial) >= 2:
                    self.create_line(
                        *_flatten_points(partial),
                        fill=cadran.ACCENT_YELLOW,
                        width=3,
                        capstyle=tk.ROUND,
                        joinstyle=tk.ROUND,
                    )
            self.create_text(
                width / 2.0,
                height * 0.34,
                anchor="center",
                text=caption,
                fill=pal["accent"],
                font=_default_font("mono", 9, "bold"),
            )
            self.create_text(
                width / 2.0,
                height * 0.52,
                anchor="center",
                text=number,
                fill=pal["text"],
                font=_default_font("display", 30, "bold"),
            )
            self.create_text(
                width / 2.0,
                height * 0.72,
                anchor="center",
                text=activity,
                fill=pal["muted"],
                font=_default_font("body", 10),
            )
        except Exception:
            pass


class CadranPlot(tk.Canvas):
    """Line chart with dashed daily goal line, draw-in animation and dots."""

    def __init__(
        self,
        parent,
        *,
        height=cadran.PLOT_HEIGHT,
        width=660,
        palette=None,
        base_bg=None,
        motion=True,
    ):
        self._palette = dict(palette or cadran.palette("dark"))
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=base_bg or self._palette["surface"],
            highlightthickness=0,
            bd=0,
        )
        self._width = int(width)
        self._height = int(height)
        self._motion = bool(motion)
        self._ratios = []
        self._goal_ratio = 0.0
        self._goal_text = ""
        self._day_labels = []
        self._catchup_flags = []
        self._progress = 1.0
        self._anim_token = 0
        try:
            self.bind("<Configure>", self._on_configure)
        except Exception:
            pass

    def _on_configure(self, event=None):
        width = int(getattr(event, "width", 0) or 0)
        if width > 1:
            self._width = width
            self._draw()

    def set_data(
        self,
        ratios,
        goal_ratio,
        goal_text,
        day_labels,
        animate=True,
        catchup_flags=None,
    ):
        self._ratios = list(ratios or [])
        self._goal_ratio = cadran.clamp01(goal_ratio)
        self._goal_text = str(goal_text or "")
        self._day_labels = list(day_labels or [])
        self._catchup_flags = list(catchup_flags or [])
        self._anim_token += 1
        token = self._anim_token
        if not animate or not self._motion:
            self._progress = 1.0
            self._draw()
            return
        self._progress = 0.0
        self._draw()
        started = time.monotonic()

        def step():
            if token != self._anim_token:
                return
            k = min(1.0, (time.monotonic() - started) * 1000.0 / float(cadran.PLOT_MS))
            self._progress = cadran.ease_out_cubic(k)
            self._draw()
            if k < 1.0:
                try:
                    self.after(16, step)
                except Exception:
                    pass

        step()

    def _draw(self):
        pal = self._palette
        try:
            self.delete("all")
        except Exception:
            return
        try:
            raw_width = self.winfo_width()
            width = float(raw_width) if raw_width and raw_width > 1 else float(self._width)
        except Exception:
            width = float(self._width)
        try:
            raw_height = self.winfo_height()
            height = float(raw_height) if raw_height and raw_height > 1 else float(self._height)
        except Exception:
            height = float(self._height)
        left = 6.0
        right = 6.0
        top = 14.0
        bottom = 22.0
        plot_w = max(20.0, width - left - right)
        usable = max(10.0, height - top - bottom)
        goal_y = top + (1.0 - self._goal_ratio) * usable
        try:
            self.create_line(
                left,
                goal_y,
                left + plot_w,
                goal_y,
                fill=pal["muted"],
                width=1,
                dash=(5, 5),
            )
            if self._goal_text:
                label_y = goal_y - 4 if goal_y > top + 16 else goal_y + 14
                self.create_text(
                    left,
                    label_y,
                    anchor="sw" if label_y < goal_y else "nw",
                    text=self._goal_text,
                    fill=pal["muted"],
                    font=_default_font("mono", 7, "bold"),
                )
            points = [
                (left + x, top + y)
                for x, y in cadran.chart_plot_points(
                    self._ratios, plot_w, usable, top=0.0, bottom=0.0
                )
            ]
            partial = cadran.partial_polyline(points, self._progress)
            if len(partial) >= 2:
                self.create_line(
                    *_flatten_points(partial),
                    fill=pal["accent"],
                    width=3,
                    capstyle=tk.ROUND,
                    joinstyle=tk.ROUND,
                )
            for index, (x, y) in enumerate(points):
                local = cadran.clamp01((self._progress - index * 0.11) / 0.30)
                if local <= 0.0:
                    continue
                radius = 4.5 * cadran.ease_out_back(local)
                if radius > 0.2:
                    self.create_oval(
                        x - radius,
                        y - radius,
                        x + radius,
                        y + radius,
                        fill=pal["accent"],
                        outline="",
                    )
            # Ring the points that include a catch-up session.
            for index, (x, y) in enumerate(points):
                flagged = index < len(self._catchup_flags) and self._catchup_flags[index]
                local = cadran.clamp01((self._progress - index * 0.11) / 0.30)
                if not flagged or local <= 0.0:
                    continue
                ring = 8.5 * cadran.ease_out_back(local)
                if ring > 0.5:
                    self.create_oval(
                        x - ring,
                        y - ring,
                        x + ring,
                        y + ring,
                        outline=pal["accent"],
                        width=2,
                    )
            count = len(self._ratios)
            for index, label in enumerate(self._day_labels):
                x = left + (plot_w * index / (count - 1) if count > 1 else plot_w / 2.0)
                self.create_text(
                    x,
                    height - 3,
                    anchor="s",
                    text=label,
                    fill=pal["muted"],
                    font=_default_font("body", 8),
                )
        except Exception:
            pass
