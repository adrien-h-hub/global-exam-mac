"""Cadran dashboard mixin.

The mixin builds the visible Cadran interface on top of the existing dashboard
logic.  The older Design B widgets stay alive but hidden, so every existing
feature (hidden browser automation, planner state machine, history store,
support tickets, tray, updates, licence checks and language switch) keeps its
tested code path while the user sees the owner-approved Cadran screens.
"""

import threading
import time
from datetime import datetime

from . import backup, cadran, config, farm, guard, history, i18n, live_check, planner, progress, support


class CadranMixin:
    # -- small helpers ---------------------------------------------------
    def _cadran_motion(self):
        return not bool(getattr(self, "settings", {}).get("reduce_motion"))

    def _cadran_font(self, role, size, weight="normal"):
        maker = getattr(self, "_cadran_make_font", None)
        if callable(maker):
            return maker(role, size, weight)
        family = self._cadran_ui_family(role) if hasattr(self, "_cadran_ui_family") else "Helvetica"
        return (family, int(size), weight)

    def _cadran_canvas_font(self, role, size, weight="normal"):
        from . import ui

        return (ui.font_family(role), int(size), weight)

    def _cadran_label(self, parent, text, role="text", size=10, weight="normal", **kwargs):
        c = self._cadran_ctk
        pal = self._cadran_pal
        options = {
            "text": text,
            "text_color": pal.get(role, pal["text"]),
            "font": self._cadran_font("body", size, weight),
        }
        options.update(kwargs)
        return c.CTkLabel(parent, **options)

    def _cadran_caption(self, parent, text, **kwargs):
        return self._cadran_label(parent, text, "muted", 8, "bold", **kwargs)

    def _cadran_panel(self, parent, **kwargs):
        c = self._cadran_ctk
        pal = self._cadran_pal
        options = {"fg_color": pal["surface"], "corner_radius": cadran.CARD_RADIUS}
        options.update(kwargs)
        return c.CTkFrame(parent, **options)

    def _cadran_button(self, parent, text, command=None, *, primary=False, width=150, height=42, radius=cadran.BUTTON_RADIUS, size=11, font_role="body", **kwargs):
        pal = self._cadran_pal
        cw = self._cadran_widgets
        options = {
            "text": text,
            "command": command,
            "width": width,
            "height": height,
            "radius": radius,
            "base_bg": pal.get("bg", pal["bg"]),
            "font": self._cadran_canvas_font(font_role, size, "bold"),
            "motion": getattr(self, "_cadran_motion_on", True),
        }
        if primary:
            options.update(
                {
                    "bg": cadran.ACCENT_YELLOW,
                    "fg": cadran.ACCENT_ON_YELLOW,
                    "hover_bg": pal["accent_hover"],
                }
            )
        else:
            options.update(
                {
                    "bg": pal["surface"],
                    "fg": pal["text"],
                    "hover_bg": pal["surface_2"],
                    "border_color": pal.get("border"),
                }
            )
        options.update(kwargs)
        return cw.CadranButton(parent, **options)

    def _cadran_screen_content(self, c, frame, pal):
        """Scrollable page body so every tab stays usable at small heights."""
        scroll_cls = getattr(c, "CTkScrollableFrame", None)
        if scroll_cls is not None:
            scroll = scroll_cls(
                frame,
                fg_color=pal["bg"],
                corner_radius=0,
                scrollbar_fg_color=pal["bg"],
                scrollbar_button_color=pal["muted"],
                scrollbar_button_hover_color=pal["text"],
            )
            scroll.pack(fill="both", expand=True)
            bar = getattr(scroll, "_scrollbar", None)
            canvas = getattr(scroll, "_parent_canvas", None)
            if bar is not None:
                try:
                    bar.grid_remove()
                except Exception:
                    pass
            content = c.CTkFrame(scroll, fg_color=pal["bg"], corner_radius=0)
            content.pack(fill="both", expand=True, padx=cadran.PAGE_PADDING, pady=12)
            if bar is not None and canvas is not None:

                def sync_scrollbar(_event=None):
                    try:
                        view_h = float(canvas.winfo_height())
                        if view_h <= 1:
                            return
                        content_h = float(content.winfo_reqheight()) + 24.0
                        shown = bool(bar.winfo_manager())
                        if not shown and content_h > view_h + 2:
                            bar.grid()
                        elif shown and content_h <= view_h - 2:
                            bar.grid_remove()
                    except Exception:
                        pass

                try:
                    scroll.bind(
                        "<Configure>",
                        lambda _e: scroll.after_idle(sync_scrollbar),
                        add="+",
                    )
                    content.bind(
                        "<Configure>",
                        lambda _e: scroll.after_idle(sync_scrollbar),
                        add="+",
                    )
                except Exception:
                    pass
            return content
        content = c.CTkFrame(frame, fg_color=pal["bg"], corner_radius=0)
        content.pack(fill="both", expand=True, padx=cadran.PAGE_PADDING, pady=12)
        return content

    # -- mount / rebuild -------------------------------------------------
    def _cadran_mount(self, start_tab=None):
        c = self._cadran_ctk
        cw = self._cadran_widgets
        self._cadran_gen = int(getattr(self, "_cadran_gen", 0)) + 1
        gen = self._cadran_gen
        self._cadran_busy = False
        self._cadran_pal = cadran.palette("light" if getattr(self, "_cadran_light", False) else "dark")
        pal = self._cadran_pal
        self._cadran_motion_on = self._cadran_motion()
        if not hasattr(self, "_cadran_minimize_to_tray"):
            self._cadran_minimize_to_tray = True
        if not hasattr(self, "_cadran_auto_update"):
            self._cadran_auto_update = True
        if not hasattr(self, "_cadran_remember"):
            self._cadran_remember = True
        if not hasattr(self, "_cadran_last_action"):
            self._cadran_last_action = ""
        if not hasattr(self, "_cadran_tab"):
            self._cadran_tab = None
        if not hasattr(self, "_cadran_plan_day"):
            self._cadran_plan_day = datetime.now().weekday()

        if not getattr(self, "_cadran_log_wrapped", False):
            original_append = self.append_log

            def cadran_append(message, _original=original_append):
                _original(message)
                text = str(message or "").strip()
                if text:
                    lines = [line.strip() for line in text.splitlines() if line.strip()]
                    if lines:
                        self._cadran_last_action = lines[-1][:160]

            self.append_log = cadran_append
            self._cadran_log_wrapped = True

        try:
            self.configure(fg_color=pal["bg"])
        except Exception:
            pass
        for widget in (
            getattr(self, "rail_frame", None),
            getattr(self, "main_frame", None),
        ):
            if widget is not None:
                try:
                    widget.pack_forget()
                except Exception:
                    pass
        for attr in ("_cadran_rail", "_cadran_host"):
            widget = getattr(self, attr, None)
            if widget is not None:
                try:
                    widget.destroy()
                except Exception:
                    pass
        self._cadran_rail = c.CTkFrame(
            self,
            fg_color=pal["rail"],
            corner_radius=0,
            width=cadran.RAIL_WIDTH,
        )
        self._cadran_rail.pack(side="left", fill="y")
        try:
            self._cadran_rail.pack_propagate(False)
        except Exception:
            pass
        self._cadran_host = c.CTkFrame(self, fg_color=pal["bg"], corner_radius=0)
        self._cadran_host.pack(side="left", fill="both", expand=True)
        try:
            self._cadran_rail.bind("<Configure>", self._cadran_rail_configured)
        except Exception:
            pass

        motion = self._cadran_motion_on
        self._cadran_rail_buttons = {}
        self._cadran_rail_geo = {}
        for tab in cadran.TABS:
            tab_id = tab["id"]
            if tab_id == "activity":
                text = "GE"
                label = self._tr("cadran.tab.activity")
                font = self._cadran_canvas_font("body", 11, "bold")
            else:
                text = tab["icon"]
                label = self._tr(tab["label_key"])
                font = self._cadran_canvas_font("body", 17, "bold")

            def hover(active, value=tab_id):
                self._cadran_rail_hover(value, active)

            button = cw.CadranButton(
                self._cadran_rail,
                text,
                command=lambda value=tab_id: self._cadran_show_tab(value),
                width=cadran.RAIL_BUTTON_WIDTH,
                height=120,
                bg=pal["rail"],
                fg=pal["accent"] if tab_id == "activity" else pal["muted"],
                hover_bg=pal["surface_2"],
                radius=12,
                font=font,
                base_bg=pal["rail"],
                motion=motion,
                on_hover=hover,
                a11y_name=label,
            )
            self._cadran_rail_buttons[tab_id] = button
            try:
                ui_module = getattr(self, "_cadran_ui", None)
                if ui_module is not None:
                    ui_module.describe_widget(button, label, label)
            except Exception:
                pass

        theme_label = self._tr("cadran.theme.light" if not self._cadran_light else "cadran.theme.dark")
        self._cadran_theme_btn = cw.CadranButton(
            self._cadran_rail,
            "☀" if not getattr(self, "_cadran_light", False) else "☾",
            command=self._cadran_toggle_theme,
            width=cadran.RAIL_BUTTON_WIDTH,
            height=cadran.RAIL_THEME_HEIGHT,
            bg=pal["rail"],
            fg=pal["muted"],
            hover_bg=pal["surface_2"],
            radius=10,
            font=self._cadran_canvas_font("body", 13, "bold"),
            base_bg=pal["rail"],
            motion=motion,
            on_hover=lambda active: self._cadran_rail_hover("theme", active),
            a11y_name=theme_label,
        )

        self._cadran_screens = {}
        self._cadran_build_activity()
        self._cadran_build_planner()
        self._cadran_build_farm()
        self._cadran_build_history()
        self._cadran_build_settings()
        self._cadran_build_support()

        self._cadran_tooltip = c.CTkLabel(
            self._cadran_host,
            text="",
            text_color=pal["text"],
            fg_color=pal["tooltip_bg"],
            corner_radius=7,
            height=26,
            font=self._cadran_font("body", 9),
        )
        self._cadran_toast_label = c.CTkLabel(
            self._cadran_host,
            text="",
            text_color=cadran.ACCENT_ON_YELLOW,
            fg_color=cadran.ACCENT_YELLOW,
            corner_radius=10,
            height=38,
            padx=16,
            font=self._cadran_font("body", 10, "bold"),
        )
        self._cadran_toast_token = 0
        self._cadran_guard_update(getattr(self, "_cadran_guard_alert", None))
        try:
            self.bind("<Left>", lambda event: self._cadran_arrow_key(-1, event))
            self.bind("<Right>", lambda event: self._cadran_arrow_key(1, event))
        except Exception:
            pass
        self._cadran_bind_shortcuts()

        self._cadran_tab = None
        target = start_tab or getattr(self, "_cadran_last_tab_requested", None) or "activity"
        self._cadran_show_tab(target, animate=False, force=True)
        total_height = self._cadran_total_height()
        self._cadran_rail_heights = None
        self._cadran_layout_rail(animate=False, total_height=total_height)
        try:
            self.after(60, lambda g=gen: self._cadran_after_mount_rail(g))
            self._cadran_tick_job = self.after(120, lambda g=gen: self._cadran_tick(g))
        except Exception:
            self._cadran_tick_job = None
        return gen

    def _cadran_total_height(self):
        try:
            height = float(self._cadran_rail.winfo_height())
            try:
                from . import ui

                scale = ui.window_scale(self)
            except Exception:
                scale = 1.0
            logical = int(round(height / max(0.5, scale)))
            if logical > 120:
                return logical
        except Exception:
            pass
        try:
            return int(getattr(self, "_full_size", (1120, 760))[1])
        except Exception:
            return 760

    def _cadran_rebuild(self, tab=None):
        target = tab or getattr(self, "_cadran_tab", None) or "activity"
        self._cadran_last_tab_requested = target
        try:
            self._cadran_mount(start_tab=target)
        finally:
            self._cadran_last_tab_requested = None

    def _cadran_after_mount_rail(self, gen):
        if gen != getattr(self, "_cadran_gen", 0) or getattr(self, "_closed", False):
            return
        self._cadran_layout_rail(animate=True)

    def _cadran_toggle_theme(self):
        self._cadran_light = not bool(getattr(self, "_cadran_light", False))
        try:
            self.settings["appearance"] = "light" if self._cadran_light else "dark"
            self._save_settings_now()
        except Exception:
            pass
        target = getattr(self, "_cadran_tab", None) or "activity"
        self._cadran_rebuild(tab=target)
        if self._cadran_light:
            self._cadran_toast(self._tr("cadran.theme.toast"))

    def _cadran_set_language(self, language):
        current = i18n.get_language()
        if str(language).lower() == current:
            return
        target = getattr(self, "_cadran_tab", None) or "activity"
        self.set_language_choice("en" if str(language).lower() == "en" else "fr")
        self._cadran_rebuild(tab=target)

    # -- rail layout, tooltip and transitions ----------------------------
    def _cadran_rail_configured(self, _event=None):
        gen = getattr(self, "_cadran_gen", 0)
        job = getattr(self, "_cadran_rail_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        try:
            self._cadran_rail_job = self.after(
                60, lambda: self._cadran_rail_layout_after(gen)
            )
        except Exception:
            self._cadran_rail_job = None

    def _cadran_rail_layout_after(self, gen):
        self._cadran_rail_job = None
        if gen != getattr(self, "_cadran_gen", 0) or getattr(self, "_closed", False):
            return
        self._cadran_layout_rail(animate=True)

    def _cadran_layout_rail(self, animate=False, total_height=None):
        if not hasattr(self, "_cadran_rail_buttons"):
            return
        total = int(total_height or self._cadran_total_height())
        heights = cadran.rail_heights(total, len(cadran.RAIL_NAV_IDS))
        top = cadran.RAIL_PADDING
        logo_h = cadran.RAIL_LOGO_HEIGHT
        gap = cadran.RAIL_GAP
        ys = {}
        y = top + logo_h + gap
        for tab_id, height in zip(cadran.RAIL_NAV_IDS, heights):
            ys[tab_id] = (y, height)
            y += height + gap
        ys["activity"] = (top, logo_h)
        theme_y = max(top + logo_h + gap, total - cadran.RAIL_PADDING - cadran.RAIL_THEME_HEIGHT)
        ys["theme"] = (theme_y, cadran.RAIL_THEME_HEIGHT)
        current = getattr(self, "_cadran_rail_heights", None)
        if not animate or not self._cadran_motion_on or not current:
            self._cadran_rail_heights = {key: value[1] for key, value in ys.items()}
            self._cadran_rail_geo = dict(ys)
            self._cadran_place_rail(ys, self._cadran_rail_heights)
            return
        start_heights = dict(current)
        start_ys = dict(getattr(self, "_cadran_rail_geo", {}) or ys)
        gen = getattr(self, "_cadran_gen", 0)
        token = getattr(self, "_cadran_rail_token", 0) + 1
        self._cadran_rail_token = token
        started = time.monotonic()

        def step():
            if (
                token != getattr(self, "_cadran_rail_token", 0)
                or gen != getattr(self, "_cadran_gen", 0)
                or getattr(self, "_closed", False)
            ):
                return
            k = min(1.0, (time.monotonic() - started) * 1000.0 / 180.0)
            eased = cadran.ease_out_cubic(k)
            blended_ys = {}
            blended_h = {}
            for key, (target_y, target_h) in ys.items():
                base_y, base_h = start_ys.get(key, (target_y, target_h))
                base_h = start_heights.get(key, base_h)
                height = int(round(cadran.lerp(base_h, target_h, eased)))
                yy = int(round(cadran.lerp(base_y, target_y, eased)))
                blended_ys[key] = (yy, height)
                blended_h[key] = height
            self._cadran_rail_geo = blended_ys
            self._cadran_rail_heights = blended_h
            self._cadran_place_rail(blended_ys, blended_h)
            if k < 1.0:
                try:
                    self.after(16, step)
                except Exception:
                    pass

        step()

    def _cadran_place_rail(self, geometry, heights):
        buttons = getattr(self, "_cadran_rail_buttons", {})
        for tab_id, button in buttons.items():
            y, height = geometry.get(tab_id, (cadran.RAIL_PADDING, 120))
            try:
                button.set_height(height)
                button.place(x=cadran.RAIL_PADDING, y=y, width=cadran.RAIL_BUTTON_WIDTH, height=height)
            except Exception:
                pass
        theme_btn = getattr(self, "_cadran_theme_btn", None)
        if theme_btn is not None:
            y, height = geometry.get("theme", (0, cadran.RAIL_THEME_HEIGHT))
            try:
                theme_btn.place(x=cadran.RAIL_PADDING, y=y, width=cadran.RAIL_BUTTON_WIDTH, height=height)
            except Exception:
                pass

    def _cadran_rail_hover(self, target_id, active):
        tooltip = getattr(self, "_cadran_tooltip", None)
        if tooltip is None:
            return
        if not active:
            try:
                tooltip.place_forget()
            except Exception:
                pass
            return
        labels = {
            tab["id"]: tab["label_key"] for tab in cadran.TABS
        }
        if target_id == "theme":
            key = "cadran.theme.light" if not getattr(self, "_cadran_light", False) else "cadran.theme.dark"
            tip = self._tr(key)
        else:
            key = labels.get(target_id, "cadran.tab.activity")
            tip = self._tr(key)
            if target_id in cadran.TAB_IDS:
                tip += f"  Ctrl+{cadran.TAB_IDS.index(target_id) + 1}"
        geometry = getattr(self, "_cadran_rail_geo", {}) or {}
        y, height = geometry.get(target_id, (40, 60))
        center = y + height / 2.0
        try:
            tooltip.configure(text=tip)
            tooltip.place(x=6, y=int(center), anchor="w")
            tooltip.lift()
        except Exception:
            pass

    def _cadran_update_nav(self):
        pal = self._cadran_pal
        active_tab = getattr(self, "_cadran_tab", "activity")
        for tab_id, button in getattr(self, "_cadran_rail_buttons", {}).items():
            active = tab_id == active_tab
            try:
                clear_state = getattr(button, "clear_state", None)
                if callable(clear_state):
                    clear_state()
                if tab_id == "activity":
                    button.set_colors(
                        bg=cadran.ACCENT_YELLOW if active else pal["rail"],
                        fg=cadran.ACCENT_ON_YELLOW if active else pal["accent"],
                        hover_bg=cadran.ACCENT_YELLOW if active else pal["surface_2"],
                    )
                else:
                    button.set_colors(
                        bg=cadran.ACCENT_YELLOW if active else pal["rail"],
                        fg=cadran.ACCENT_ON_YELLOW if active else pal["muted"],
                        hover_bg=cadran.ACCENT_YELLOW if active else pal["surface_2"],
                    )
            except Exception:
                pass

    def _cadran_cycle_tab(self, step):
        ids = list(cadran.TAB_IDS)
        current = getattr(self, "_cadran_tab", "activity")
        try:
            index = ids.index(current)
        except ValueError:
            index = 0
        new_index = index + int(step)
        if 0 <= new_index < len(ids):
            self._cadran_show_tab(ids[new_index])

    def _cadran_text_focus(self, event=None):
        widget = getattr(event, "widget", None) if event is not None else None
        if widget is None:
            try:
                widget = self.focus_get()
            except Exception:
                widget = None
        if widget is None:
            return False
        text_classes = {
            "Entry",
            "TEntry",
            "Text",
            "Spinbox",
            "TSpinbox",
            "TCombobox",
            "CTkEntry",
            "CTkTextbox",
            "CTkComboBox",
            "CTkOptionMenu",
            "CTkSpinbox",
        }
        current = widget
        for _ in range(4):
            if current is None:
                break
            try:
                name = str(current.winfo_class())
            except Exception:
                name = current.__class__.__name__
            if name in text_classes:
                return True
            current = getattr(current, "master", None)
        return False

    def _cadran_arrow_key(self, step, event=None):
        if self._cadran_text_focus(event):
            return None
        self._cadran_cycle_tab(step)
        return "break"

    def _cadran_bind_shortcuts(self):
        for index, tab_id in enumerate(cadran.TAB_IDS, start=1):
            for sequence in (
                f"<Control-Key-{index}>",
                f"<Command-Key-{index}>",
            ):
                def on_shortcut(event, target=tab_id):
                    # Typing a number in an entry must stay in that entry.
                    if self._cadran_text_focus(event):
                        return None
                    self._cadran_show_tab(target)
                    return "break"

                try:
                    self.bind(sequence, on_shortcut)
                except Exception:
                    pass

    def _cadran_show_tab(self, name, animate=True, from_down=False, force=False):
        screens = getattr(self, "_cadran_screens", {}) or {}
        if name not in screens:
            return
        previous = getattr(self, "_cadran_tab", None)
        if not force and name == previous:
            self._cadran_on_tab_enter(name, animate=False)
            return
        if self._cadran_busy and animate:
            return
        self._cadran_tab = name
        self._cadran_update_nav()
        self._cadran_on_tab_enter(name, animate=animate)
        old = screens.get(previous) if previous and previous != name else None
        new = screens.get(name)
        motion = self._cadran_motion_on
        if old is None or not animate or not motion:
            for tab_name, frame in screens.items():
                try:
                    if tab_name == name:
                        frame.place(x=0, y=0, relwidth=1, relheight=1)
                        frame.lift()
                    else:
                        frame.place_forget()
                except Exception:
                    pass
            return
        old_dx, old_dy, new_dx, new_dy = cadran.transition_offsets(
            previous, name, from_down=from_down
        )
        try:
            old.place(x=0, y=0, relwidth=1, relheight=1)
            old.lift()
            new.place(x=new_dx, y=new_dy, relwidth=1, relheight=1)
            new.lift()
        except Exception:
            pass
        self._cadran_busy = True
        gen = getattr(self, "_cadran_gen", 0)
        token = getattr(self, "_cadran_tab_token", 0) + 1
        self._cadran_tab_token = token
        started = time.monotonic()
        duration = float(cadran.TRANSITION_MS)

        def step():
            if (
                token != getattr(self, "_cadran_tab_token", 0)
                or gen != getattr(self, "_cadran_gen", 0)
                or getattr(self, "_closed", False)
            ):
                return
            k = min(1.0, (time.monotonic() - started) * 1000.0 / duration)
            eased = cadran.ease_out_cubic(k)
            try:
                old.place(
                    x=int(round(cadran.lerp(0, old_dx, eased))),
                    y=int(round(cadran.lerp(0, old_dy, eased))),
                    relwidth=1,
                    relheight=1,
                )
                new.place(
                    x=int(round(cadran.lerp(new_dx, 0, eased))),
                    y=int(round(cadran.lerp(new_dy, 0, eased))),
                    relwidth=1,
                    relheight=1,
                )
            except Exception:
                pass
            if k < 1.0:
                try:
                    self.after(16, step)
                except Exception:
                    self._cadran_busy = False
                    return
            else:
                try:
                    old.place_forget()
                    new.place(x=0, y=0, relwidth=1, relheight=1)
                    new.lift()
                except Exception:
                    pass
                self._cadran_busy = False

        step()

    def _cadran_on_tab_enter(self, name, animate=False):
        if name == "activity":
            self._cadran_arch_started = time.monotonic()
            self._cadran_arch_anim = True
            self._cadran_update_activity(force_draw=True)
        elif name == "planner":
            self._cadran_refresh_planner(animate=animate)
        elif name == "farm":
            self._cadran_refresh_farm()
        elif name == "history":
            self._cadran_refresh_history(animate=animate)
        elif name == "settings":
            self._cadran_refresh_account_state()
        elif name == "support":
            self._cadran_tickets_loading = True
            self._cadran_refresh_tickets()
            refresher = getattr(self, "refresh_my_tickets", None)
            if callable(refresher):
                try:
                    refresher()
                except Exception:
                    pass
            gen = getattr(self, "_cadran_gen", 0)
            try:
                self.after(700, lambda g=gen: self._cadran_tickets_loaded_timeout(g))
            except Exception:
                pass

    def _cadran_tickets_loaded_timeout(self, gen):
        if gen != getattr(self, "_cadran_gen", 0) or getattr(self, "_closed", False):
            return
        if getattr(self, "_cadran_tickets_loading", False):
            self._cadran_tickets_loading = False
            self._cadran_refresh_tickets()

    # -- toast -----------------------------------------------------------
    def _cadran_toast(self, text):
        toast = getattr(self, "_cadran_toast_label", None)
        if toast is None:
            return
        self._cadran_toast_token = int(getattr(self, "_cadran_toast_token", 0)) + 1
        token = self._cadran_toast_token
        try:
            toast.configure(text=str(text))
            toast.place(relx=0.5, rely=1.0, x=0, y=-18, anchor="s")
            toast.lift()
        except Exception:
            return
        gen = getattr(self, "_cadran_gen", 0)

        def slide(step):
            if (
                token != getattr(self, "_cadran_toast_token", 0)
                or gen != getattr(self, "_cadran_gen", 0)
                or getattr(self, "_closed", False)
            ):
                return
            try:
                toast.place(relx=0.5, rely=1.0, x=0, y=-34, anchor="s")
            except Exception:
                pass

        def hide():
            if (
                token != getattr(self, "_cadran_toast_token", 0)
                or gen != getattr(self, "_cadran_gen", 0)
                or getattr(self, "_closed", False)
            ):
                return
            try:
                toast.place_forget()
            except Exception:
                pass

        try:
            if self._cadran_motion_on:
                self.after(15, lambda: slide(0))
            else:
                slide(0)
            self.after(cadran.TOAST_MS, hide)
        except Exception:
            pass

    # -- Activity screen -------------------------------------------------
    def _cadran_build_activity(self):
        c = self._cadran_ctk
        cw = self._cadran_widgets
        pal = self._cadran_pal
        motion = self._cadran_motion_on
        frame = c.CTkFrame(self._cadran_host, fg_color=pal["bg"], corner_radius=0)
        content = self._cadran_screen_content(c, frame, pal)
        name = str(getattr(self, "username", "") or "").strip()
        display = (name[:1].upper() + name[1:]) if name else ""
        self._cadran_welcome = c.CTkLabel(
            content,
            text=self._tr("cadran.welcome", name=display),
            text_color=pal["muted"],
            font=self._cadran_font("body", 13),
        )
        self._cadran_welcome.pack(pady=(4, 10))

        bottom = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=cadran.CARD_RADIUS)
        bottom.pack(side="bottom", fill="x", pady=(16, 0))
        for column in range(3):
            bottom.grid_columnconfigure(column, weight=1, uniform="activity")
        self._cadran_bottom_values = {}
        specs = (
            ("status", "cadran.status.caption"),
            ("batch", "cadran.batch.caption"),
            ("log", "cadran.log.caption"),
        )
        for column, (key, caption_key) in enumerate(specs):
            cell = c.CTkFrame(bottom, fg_color="transparent")
            cell.grid(row=0, column=column, sticky="nsew", padx=16, pady=12)
            c.CTkLabel(
                cell,
                text=self._tr(caption_key),
                text_color=pal["muted"],
                font=self._cadran_font("mono", 8, "bold"),
                anchor="w",
            ).pack(anchor="w")
            value = c.CTkLabel(
                cell,
                text="—",
                text_color=pal["text"],
                font=self._cadran_font("body", 10, "bold"),
                anchor="w",
                justify="left",
                wraplength=280,
            )
            value.pack(anchor="w", pady=(4, 0))
            self._cadran_bottom_values[key] = value

        center = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        center.pack(expand=True, fill="both")
        self._cadran_activity_content = content
        self._cadran_activity_center = center
        self._cadran_arch = cw.CadranArch(
            center,
            width=cadran.ARCH_WIDTH,
            height=cadran.ARCH_HEIGHT,
            palette=pal,
            base_bg=pal["bg"],
            motion=motion,
        )
        self._cadran_arch.pack(pady=(4, 0))
        self._cadran_arch_summary = c.CTkLabel(
            center,
            text="",
            text_color=pal["muted"],
            font=self._cadran_font("body", 11),
        )
        self._cadran_arch_summary.pack(pady=(12, 14))
        actions = c.CTkFrame(center, fg_color=pal["bg"], corner_radius=0)
        actions.pack()
        self._cadran_primary_btn = self._cadran_button(
            actions,
            self._tr("start"),
            self._cadran_primary_action,
            primary=True,
            width=180,
            height=44,
            size=12,
        )
        self._cadran_primary_btn.pack(side="left", padx=(0, 10))
        self._cadran_live_btn = self._cadran_button(
            actions,
            self._tr("cadran.live"),
            lambda: getattr(self, "open_live_screen", lambda: None)(),
            width=160,
            height=44,
            size=11,
        )
        self._cadran_live_btn.pack(side="left")
        self._cadran_guard_card = c.CTkFrame(
            content,
            fg_color=pal["surface"],
            corner_radius=12,
            border_width=1,
            border_color=cadran.ACCENT_YELLOW,
        )
        guard_left = c.CTkFrame(self._cadran_guard_card, fg_color=pal["surface"], corner_radius=0)
        guard_left.pack(side="left", fill="x", expand=True, padx=16, pady=12)
        self._cadran_guard_title = c.CTkLabel(
            guard_left,
            text="",
            text_color=pal["accent"],
            font=self._cadran_font("body", 10, "bold"),
            anchor="w",
        )
        self._cadran_guard_title.pack(anchor="w")
        self._cadran_guard_body = c.CTkLabel(
            guard_left,
            text="",
            text_color=pal["text"],
            font=self._cadran_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=560,
        )
        self._cadran_guard_body.pack(anchor="w", pady=(3, 0))
        self._cadran_guard_btn = self._cadran_button(
            self._cadran_guard_card,
            "",
            self._cadran_guard_action,
            primary=True,
            width=150,
            height=38,
            size=10,
        )
        self._cadran_guard_btn.pack(side="right", padx=16, pady=12)
        self._cadran_guard_card.pack_forget()
        self._cadran_arch_number = ""
        self._cadran_arch_caption = ""
        self._cadran_arch_activity = ""
        self._cadran_primary_mode = None
        self._cadran_arch_started = time.monotonic()
        self._cadran_arch_anim = True
        self._cadran_screens["activity"] = frame

    def _cadran_primary_action(self):
        if isinstance(getattr(self, "_cadran_guard_alert", None), dict):
            self._cadran_guard_action()
            return
        bot = getattr(self, "bot", None)
        if getattr(bot, "running", False):
            stopper = getattr(self, "stop_bot", None)
            if callable(stopper):
                stopper()
        else:
            starter = getattr(self, "start_bot", None)
            if callable(starter):
                starter()
        self._cadran_update_activity(force_draw=True)

    def _cadran_snapshot(self):
        now = time.monotonic()
        payload = getattr(self, "_live_progress_payload", None) or {}
        tracker = getattr(self, "_live_progress_tracker", None)
        if tracker is not None and payload:
            try:
                return tracker.snapshot(now)
            except Exception:
                pass
        bot = getattr(self, "bot", None)
        running = bool(getattr(bot, "running", False))
        target = int(getattr(bot, "target_activities", 0) or 0)
        completed = int(getattr(bot, "completed_activities", 0) or 0)
        if not running and not target:
            try:
                saved_batch = self._cadran_saved_batch()
            except Exception:
                saved_batch = None
            if saved_batch:
                try:
                    target = int(saved_batch.get("target", 0) or 0)
                    completed = int(saved_batch.get("completed", 0) or 0)
                except (TypeError, ValueError):
                    pass
        try:
            default_questions = int(getattr(self, "question_count", 20) or 20)
        except (TypeError, ValueError):
            default_questions = 20
        base = {
            "running": running,
            "state": "in_progress" if running else "idle",
            "completed": completed,
            "target": target,
            "question": 0,
            "questions": 0,
            "activity": "",
            "answers": int(getattr(bot, "answers_given", 0) or 0),
            "correct": int(getattr(bot, "score_correct", 0) or 0),
            "score_total": int(getattr(bot, "score_total", 0) or 0),
            "score_available": bool(getattr(bot, "score_available", False)),
            "elapsed_seconds": 0.0,
            "pause_seconds": 0.0,
        }
        try:
            snapshot = progress.build_snapshot(base)
        except Exception:
            snapshot = {
                "state": base["state"],
                "activity": "",
                "question": 0,
                "questions": 0,
                "completed": completed,
                "target": target,
                "remaining_seconds": 0.0,
            }
        snapshot["_default_questions"] = default_questions
        return snapshot

    def _cadran_saved_batch(self):
        from . import state as orbit_state

        try:
            return orbit_state.load_batch(config.BATCH_STATE_PATH)
        except Exception:
            return None

    def _cadran_update_activity(self, force_draw=False):
        arch = getattr(self, "_cadran_arch", None)
        if arch is None:
            return
        bot = getattr(self, "bot", None)
        running = bool(getattr(bot, "running", False))
        snapshot = self._cadran_snapshot()
        questions = int(snapshot.get("questions") or 0)
        question = int(snapshot.get("question") or 0)
        completed = int(snapshot.get("completed") or 0)
        target = int(snapshot.get("target") or 0)
        if questions > 0:
            ratio = cadran.arch_progress(question, questions)
            number = f"{question} / {questions}"
            left_num = question
        else:
            default_questions = int(snapshot.get("_default_questions") or 20)
            total = target or int(getattr(self, "question_count", default_questions) or default_questions)
            ratio = cadran.arch_progress(completed, total)
            number = f"{completed} / {total}"
            left_num = completed
        error = bool(getattr(bot, "engine_error", None) or getattr(self, "_status_error", False))
        if error:
            caption = self._tr("cadran.state.error")
        elif running:
            caption = self._tr("cadran.state.running")
        elif getattr(bot, "browser_ready", False):
            caption = self._tr("cadran.state.idle")
        else:
            caption = self._tr("cadran.state.waiting")
        activity = str(snapshot.get("activity") or "").strip()
        if not activity:
            if running and target:
                try:
                    activity = self._tr(
                        "progress.activity_name", number=min(target, completed + 1)
                    )
                except Exception:
                    activity = ""
            if not activity:
                activity = self._tr("cadran.activity.idle")
        remaining = snapshot.get("remaining_seconds")
        if running and questions > 0 and remaining is not None:
            summary = self._tr(
                "cadran.activity.summary",
                questions=questions,
                time=cadran.remaining_text(remaining, self._tr),
            )
        elif running and target > 0 and remaining is not None:
            summary = self._tr(
                "cadran.activity.summary",
                questions=target,
                time=cadran.remaining_text(remaining, self._tr),
            )
        else:
            summary = self._tr("cadran.activity.ready")

        # Intro animation: the arch fills from zero during the first 1.1 s.
        now = time.monotonic()
        started = getattr(self, "_cadran_arch_started", now)
        animating = bool(getattr(self, "_cadran_arch_anim", False)) and self._cadran_motion_on
        if animating:
            k = min(1.0, (now - started) * 1000.0 / float(cadran.INTRO_MS))
            eased = cadran.ease_out_cubic(k)
            ratio_draw = ratio * eased
            number = f"{int(round(left_num * eased))} / {number.split(' / ')[-1]}"
            if k >= 1.0:
                self._cadran_arch_anim = False
        else:
            ratio_draw = ratio
        arch.set_state(ratio_draw, caption, number, activity)
        try:
            self._cadran_arch_summary.configure(text=summary)
        except Exception:
            pass
        mode = "pause" if running else "start"
        if mode != getattr(self, "_cadran_primary_mode", None) or force_draw:
            self._cadran_primary_mode = mode
            try:
                self._cadran_primary_btn.set_text(self._tr("pause" if running else "start"))
            except Exception:
                pass
        values = getattr(self, "_cadran_bottom_values", {})
        try:
            if "status" in values:
                status_text = getattr(self, "_last_status", "") or self._tr(
                    "cadran.state.running" if running else "cadran.state.idle"
                )
                values["status"].configure(text=self._tr("status.prefix") + " " + status_text)
            if "batch" in values:
                total = target or int(getattr(self, "question_count", 0) or 0)
                if total:
                    values["batch"].configure(
                        text=self._tr("cadran.batch.value", done=completed, target=total)
                    )
                else:
                    values["batch"].configure(text="—")
            if "log" in values:
                values["log"].configure(
                    text=getattr(self, "_cadran_last_action", "") or "—"
                )
        except Exception:
            pass
        # While the tab is still animating in, keep ticking the intro quickly.

    # -- Oeil de garde card ----------------------------------------------
    def _cadran_guard_action(self):
        alert = getattr(self, "_cadran_guard_alert", None)
        if not isinstance(alert, dict):
            alert = {}
        reason = str(alert.get("reason") or guard.STUCK)
        if reason not in guard.REASONS:
            reason = guard.STUCK
        self._cadran_guard_alert = None
        self._cadran_guard_update(None)
        self._cadran_guard_resume(reason)
        try:
            self._cadran_toast(self._tr("cadran.guard.resumed"))
        except Exception:
            pass
        return reason

    def _cadran_guard_event(self, payload):
        """Keep one guard alert; called from the Tk thread."""
        if not isinstance(payload, dict) or not payload:
            return
        alert = dict(payload)
        reason = str(alert.get("reason") or guard.STUCK)
        if reason not in guard.REASONS:
            reason = guard.STUCK
        alert["reason"] = reason
        alert.setdefault("action", guard.action_for(reason))
        self._cadran_guard_alert = alert
        self._cadran_guard_update(alert)
        if hasattr(self, "_cadran_screens") and "activity" in self._cadran_screens:
            try:
                self._cadran_show_tab("activity")
            except Exception:
                pass

    def _cadran_guard_update(self, alert=None):
        card = getattr(self, "_cadran_guard_card", None)
        if card is None:
            return
        if not isinstance(alert, dict) or not alert:
            try:
                card.pack_forget()
            except Exception:
                pass
            return
        pal = getattr(self, "_cadran_pal", cadran.palette("dark"))
        reason = str(alert.get("reason") or guard.STUCK)
        if reason not in guard.REASONS:
            reason = guard.STUCK
        title_key = "cadran.guard." + reason + ".title"
        body_key = "cadran.guard." + reason + ".body"
        action_key = "cadran.guard." + reason + ".action"
        try:
            self._cadran_guard_title.configure(
                text=self._tr(title_key), text_color=pal["accent"]
            )
            self._cadran_guard_body.configure(text=self._tr(body_key))
            self._cadran_guard_btn.set_text(self._tr(action_key))
            self._cadran_guard_card.configure(
                fg_color=pal["surface"], border_color=pal["accent"]
            )
        except Exception:
            pass
        try:
            center = getattr(self, "_cadran_activity_center", None)
            if center is not None:
                card.pack(fill="x", pady=(8, 0), before=center)
            else:
                card.pack(fill="x", pady=(8, 0))
        except Exception:
            try:
                card.pack(fill="x", pady=(8, 0))
            except Exception:
                pass

    def _cadran_guard_resume(self, reason):
        """Resume the saved batch after the user picks the guard action."""
        bot = getattr(self, "bot", None)
        if bot is None:
            return
        if reason == guard.UNKNOWN_POPUP:
            try:
                bot.guard_dismiss_popup = True
            except Exception:
                pass
        resetter = getattr(bot, "reset_guard", None)
        if callable(resetter):
            try:
                resetter()
            except Exception:
                pass
        if getattr(bot, "running", False):
            return
        self._cadran_guard_waiting = True
        # A signed-out page must go through a fresh engine launch so the saved
        # GlobalExam login runs again.  Retry/close can resume in place when
        # the browser is still alive.
        can_resume_in_place = (
            reason != guard.LOGGED_OUT
            and getattr(bot, "browser_ready", False)
            and getattr(bot, "engine_alive", False)
        )
        if can_resume_in_place:
            self._cadran_guard_start_batch()
            return
        restarter = getattr(self, "restart_engine", None)
        if callable(restarter):
            try:
                restarter()
            except Exception:
                pass
        self._cadran_guard_wait_ticks = 0
        try:
            self.after(500, self._cadran_guard_wait_resume)
        except Exception:
            pass

    def _cadran_guard_start_batch(self):
        bot = getattr(self, "bot", None)
        starter = getattr(self, "_start_batch_now", None)
        if callable(starter):
            try:
                starter()
                self._cadran_guard_waiting = False
                return True
            except Exception:
                pass
        if bot is not None:
            try:
                bot.running = True
            except Exception:
                pass
        self._cadran_guard_waiting = False
        return bot is not None

    def _cadran_guard_wait_resume(self):
        if getattr(self, "_closed", False) or not getattr(self, "_cadran_guard_waiting", False):
            self._cadran_guard_waiting = False
            return
        bot = getattr(self, "bot", None)
        if bot is None:
            self._cadran_guard_waiting = False
            return
        if getattr(bot, "running", False):
            self._cadran_guard_waiting = False
            return
        if getattr(bot, "browser_ready", False) and getattr(bot, "engine_alive", False):
            self._cadran_guard_start_batch()
            return
        ticks = int(getattr(self, "_cadran_guard_wait_ticks", 0)) + 1
        self._cadran_guard_wait_ticks = ticks
        if ticks > 120:
            self._cadran_guard_waiting = False
            try:
                self._cadran_toast(self._tr("cadran.guard.resumed"))
            except Exception:
                pass
            return
        try:
            self.after(500, self._cadran_guard_wait_resume)
        except Exception:
            self._cadran_guard_waiting = False

    # -- Planner screen --------------------------------------------------
    def _cadran_build_planner(self):
        c = self._cadran_ctk
        cw = self._cadran_widgets
        pal = self._cadran_pal
        motion = self._cadran_motion_on
        frame = c.CTkFrame(self._cadran_host, fg_color=pal["bg"], corner_radius=0)
        content = self._cadran_screen_content(c, frame, pal)
        header = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        header.pack(fill="x")
        c.CTkLabel(
            header,
            text=self._tr("cadran.tab.planner"),
            text_color=pal["text"],
            font=self._cadran_font("display", 21, "bold"),
            anchor="w",
        ).pack(side="left")
        self._cadran_week_lbl = c.CTkLabel(
            header,
            text=cadran.week_label(datetime.now(), i18n.get_language()),
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="e",
        )
        self._cadran_week_lbl.pack(side="right")

        days = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        days.pack(fill="x", pady=(12, 8))
        self._cadran_plan_days = []
        for index in range(7):
            days.grid_columnconfigure(index, weight=1, uniform="day")
            caption = cadran.weekday_short(index, i18n.get_language(), upper=True)
            button = cw.CadranButton(
                days,
                "0 h",
                command=lambda value=index: self._cadran_select_day(value),
                width=90,
                height=92,
                bg=pal["surface"],
                fg=pal["text"],
                hover_bg=pal["surface_2"],
                radius=10,
                font=self._cadran_canvas_font("body", 13, "bold"),
                caption=caption,
                caption_color=pal["muted"],
                base_bg=pal["bg"],
                layout="card",
                motion=motion,
                a11y_name=caption,
            )
            button.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 4, 0 if index == 6 else 4))
            self._cadran_plan_days.append(button)

        self._cadran_hours_heading = c.CTkLabel(
            content,
            text="",
            text_color=pal["accent"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        )
        self._cadran_hours_heading.pack(fill="x", pady=(6, 4))
        hours = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        hours.pack(fill="x", pady=(0, 8))
        self._cadran_hour_buttons = {}
        for column in range(12):
            hours.grid_columnconfigure(column, weight=1, uniform="hour")
        for hour in range(6, 24):
            position = hour - 6
            row, column = divmod(position, 12)
            button = cw.CadranButton(
                hours,
                f"{hour:02d}",
                command=lambda value=hour: self._cadran_hour_clicked(value),
                width=48,
                height=40,
                bg=pal["surface"],
                fg=pal["muted"],
                hover_bg=pal["surface_2"],
                radius=6,
                font=self._cadran_canvas_font("body", 10, "bold"),
                base_bg=pal["bg"],
                motion=motion,
                a11y_name=f"{hour:02d}:00",
            )
            button.grid(row=row, column=column, sticky="ew", padx=3, pady=3)
            self._cadran_hour_buttons[hour] = button

        form = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        form.pack(fill="x", pady=(6, 8))
        self._cadran_planner_entries = {}
        state = getattr(self, "_planner_state", None)
        if not isinstance(state, dict):
            state = planner.default_state()
        fields = (
            ("deadline", "cadran.planner.deadline", self._tr("planner.deadline.hint"), str(state.get("deadline") or "")),
            (
                "needed",
                "cadran.planner.hours_goal",
                self._tr("planner.needed.hint"),
                ("%g" % (float(state.get("needed_minutes") or 0) / 60.0)) if state.get("needed_minutes") else "",
            ),
            (
                "activities",
                "cadran.planner.activities_goal",
                self._tr("planner.goal.activities_hint"),
                str(state.get("goal_activities") or "") if state.get("goal_activities") else "",
            ),
            (
                "score",
                "cadran.planner.score_goal",
                self._tr("planner.goal.score_hint"),
                ("%g" % float(state.get("target_score_percent") or 0.0)) if state.get("target_score_percent") else "",
            ),
        )
        for column, (key, caption_key, placeholder, initial) in enumerate(fields):
            form.grid_columnconfigure(column, weight=1, uniform="form")
            cell = c.CTkFrame(form, fg_color=pal["bg"], corner_radius=0)
            cell.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 9, 0))
            c.CTkLabel(
                cell,
                text=self._tr(caption_key),
                text_color=pal["muted"],
                font=self._cadran_font("mono", 7, "bold"),
                anchor="w",
            ).pack(anchor="w")
            entry = c.CTkEntry(
                cell,
                height=34,
                corner_radius=10,
                border_width=0,
                fg_color=pal["field"],
                text_color=pal["text"],
                placeholder_text=placeholder,
                placeholder_text_color=pal["faint"],
                font=self._cadran_font("body", 10),
            )
            entry.pack(fill="x", pady=(3, 0))
            if initial:
                try:
                    entry.insert(0, initial)
                except Exception:
                    pass
            self._cadran_planner_entries[key] = entry

        cards = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        cards.pack(fill="x", pady=(2, 6))
        cards.grid_columnconfigure(0, weight=1, uniform="card")
        cards.grid_columnconfigure(1, weight=1, uniform="card")
        self._cadran_goal_act_card = c.CTkFrame(cards, fg_color=pal["surface"], corner_radius=12, height=124)
        self._cadran_goal_act_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self._cadran_goal_score_card = c.CTkFrame(cards, fg_color=pal["surface"], corner_radius=12, height=124)
        self._cadran_goal_score_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        for card, prefix in ((self._cadran_goal_act_card, "act"), (self._cadran_goal_score_card, "score")):
            try:
                card.grid_propagate(False)
            except Exception:
                pass
            inner = c.CTkFrame(card, fg_color=pal["surface"], corner_radius=0)
            inner.pack(fill="both", expand=True, padx=18, pady=12)
            c.CTkLabel(
                inner,
                text=self._tr("cadran.planner.objective" if prefix == "act" else "cadran.planner.score_goal").upper(),
                text_color=pal["muted"],
                font=self._cadran_font("mono", 8, "bold"),
                anchor="w",
            ).pack(anchor="w")
            value = c.CTkLabel(
                inner,
                text="—",
                text_color=pal["text"],
                font=self._cadran_font("display", 18, "bold"),
                anchor="w",
            )
            value.pack(anchor="w", pady=(6, 6))
            sub = c.CTkLabel(
                inner,
                text="",
                text_color=pal["muted"],
                font=self._cadran_font("body", 9),
                anchor="w",
            )
            sub.pack(anchor="w")
            bar = cw.CadranBar(
                inner,
                height=8,
                width=280,
                track=pal["track"],
                accent=cadran.ACCENT_YELLOW,
                base_bg=pal["surface"],
                motion=motion,
            )
            bar.pack(fill="x", pady=(8, 0))
            if prefix == "act":
                self._cadran_goal_act_value = value
                self._cadran_goal_act_sub = sub
                self._cadran_goal_act_bar = bar
            else:
                self._cadran_goal_score_value = value
                self._cadran_goal_score_sub = sub
                self._cadran_goal_score_bar = bar

        self._cadran_catchup_card = c.CTkFrame(
            content,
            fg_color=pal["surface"],
            corner_radius=12,
            border_width=1,
            border_color=pal["accent"],
        )
        catchup_left = c.CTkFrame(
            self._cadran_catchup_card, fg_color=pal["surface"], corner_radius=0
        )
        catchup_left.pack(side="left", fill="x", expand=True, padx=16, pady=10)
        self._cadran_catchup_title = c.CTkLabel(
            catchup_left,
            text=self._tr("cadran.catchup.title"),
            text_color=pal["accent"],
            font=self._cadran_font("body", 10, "bold"),
            anchor="w",
        )
        self._cadran_catchup_title.pack(anchor="w")
        self._cadran_catchup_body = c.CTkLabel(
            catchup_left,
            text="",
            text_color=pal["text"],
            font=self._cadran_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=520,
        )
        self._cadran_catchup_body.pack(anchor="w", pady=(3, 0))
        catchup_actions = c.CTkFrame(
            self._cadran_catchup_card, fg_color=pal["surface"], corner_radius=0
        )
        catchup_actions.pack(side="right", padx=14, pady=10)
        self._cadran_catchup_now_btn = self._cadran_button(
            catchup_actions,
            self._tr("cadran.catchup.now"),
            self._cadran_catchup_now,
            primary=True,
            width=150,
            height=36,
            size=10,
        )
        self._cadran_catchup_now_btn.pack(side="left", padx=(0, 8))
        self._cadran_catchup_move_btn = self._cadran_button(
            catchup_actions,
            self._tr("cadran.catchup.move"),
            self._cadran_catchup_move,
            width=170,
            height=36,
            size=9,
        )
        self._cadran_catchup_move_btn.pack(side="left", padx=(0, 8))
        self._cadran_catchup_dismiss_btn = self._cadran_button(
            catchup_actions,
            self._tr("cadran.catchup.dismiss"),
            self._cadran_catchup_dismiss,
            width=82,
            height=36,
            size=9,
        )
        self._cadran_catchup_dismiss_btn.pack(side="left")
        self._cadran_catchup_card.pack_forget()

        footer = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=12)
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        self._cadran_plan_footer = footer
        footer_left = c.CTkFrame(footer, fg_color="transparent")
        footer_left.pack(side="left", fill="x", expand=True, padx=18, pady=10)
        auto_row = c.CTkFrame(footer_left, fg_color="transparent")
        auto_row.pack(anchor="w")
        c.CTkLabel(
            auto_row,
            text=self._tr("cadran.planner.auto"),
            text_color=pal["text"],
            font=self._cadran_font("body", 9, "bold"),
        ).pack(side="left")
        self._cadran_plan_enabled = cw.CadranSwitch(
            auto_row,
            value=bool(state.get("enabled")),
            command=self._cadran_planner_enabled_changed,
            base_bg=pal["surface"],
            track_on=cadran.ACCENT_YELLOW,
            track_off=pal["track"],
            knob_on=cadran.ACCENT_ON_YELLOW,
            knob_off=pal["muted"],
            motion=motion,
            a11y_name=self._tr("cadran.planner.auto"),
            focus_color=pal["accent"],
        )
        self._cadran_plan_enabled.pack(side="left", padx=(10, 0))
        self._cadran_plan_deadline_foot = c.CTkLabel(
            footer_left,
            text="",
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="w",
        )
        self._cadran_plan_deadline_foot.pack(anchor="w", pady=(4, 0))
        self._cadran_plan_catchup_lbl = c.CTkLabel(
            footer_left,
            text="",
            text_color=pal["accent"],
            font=self._cadran_font("body", 9, "bold"),
            anchor="w",
        )
        self._cadran_plan_catchup_lbl.pack(anchor="w", pady=(2, 0))
        self._cadran_plan_save_btn = self._cadran_button(
            footer,
            self._tr("cadran.save"),
            self._cadran_save_planner,
            primary=True,
            width=150,
            height=40,
            size=11,
        )
        self._cadran_plan_save_btn.pack(side="right", padx=16, pady=12)
        self._cadran_planner_status = c.CTkLabel(
            content,
            text="",
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="w",
        )
        self._cadran_planner_status.pack(side="bottom", fill="x", pady=(4, 0))
        self._cadran_screens["planner"] = frame

    def _cadran_select_day(self, index):
        self._cadran_plan_day = int(index) % 7
        self._cadran_refresh_planner(animate=False)

    def _cadran_hour_clicked(self, hour):
        day = int(getattr(self, "_cadran_plan_day", 0))
        selected_map = getattr(self, "_planner_selected_hours", None)
        if not isinstance(selected_map, dict):
            selected_map = {}
            self._planner_selected_hours = selected_map
        day_set = selected_map.get(day)
        if day_set is None:
            day_set = set()
            selected_map[day] = day_set
        old_buttons = getattr(self, "planner_hour_buttons", {}) or {}
        if day in old_buttons and hour in (old_buttons.get(day) or {}):
            toggler = getattr(self, "toggle_planner_hour", None)
            if callable(toggler):
                try:
                    toggler(day, hour)
                except Exception:
                    pass
                active = hour in selected_map.get(day, set())
            else:
                active = hour not in day_set
                if active:
                    day_set.add(hour)
                else:
                    day_set.discard(hour)
        else:
            active = hour not in day_set
            if active:
                day_set.add(hour)
            else:
                day_set.discard(hour)
        if active:
            try:
                self._cadran_hour_buttons[hour].pop()
            except Exception:
                pass
        self._cadran_refresh_planner(animate=False)

    def _cadran_planner_enabled_changed(self, value):
        old_switch = getattr(self, "planner_enabled_switch", None)
        if old_switch is not None:
            try:
                if value:
                    old_switch.select()
                else:
                    old_switch.deselect()
            except Exception:
                pass
        handler = getattr(self, "on_planner_enabled_toggle", None)
        if callable(handler):
            try:
                handler()
            except Exception:
                pass
        self._cadran_refresh_planner(animate=False)

    def _cadran_catchup_state(self):
        state = getattr(self, "_planner_state", None)
        if not isinstance(state, dict):
            state = planner.default_state()
        return state

    def _cadran_catchup_save(self, state):
        self._planner_state = state
        try:
            planner.save_state(config.PLANNER_STATE_PATH, state)
        except Exception:
            pass
        self._cadran_refresh_planner(animate=False)
        ticker = getattr(self, "_planner_tick", None)
        if callable(ticker):
            try:
                ticker(reschedule=False)
            except TypeError:
                try:
                    ticker()
                except Exception:
                    pass
            except Exception:
                pass

    def _cadran_catchup_now(self):
        state, entry = planner.start_catchup(
            self._cadran_catchup_state(), now=datetime.now()
        )
        status = getattr(self, "_cadran_planner_status", None)
        if entry is None:
            if status is not None:
                try:
                    status.configure(
                        text=self._tr("cadran.catchup.unavailable"),
                        text_color=self._cadran_pal["danger"],
                    )
                except Exception:
                    pass
            return False
        self._cadran_catchup_save(state)
        count = int(entry.get("count") or 1)
        text = self._tr(
            "cadran.catchup.done_now_many" if count > 1 else "cadran.catchup.done_now",
            count=count,
        )
        if status is not None:
            try:
                status.configure(
                    text=text,
                    text_color=self._cadran_pal["accent"],
                )
            except Exception:
                pass
        self._cadran_toast(text)
        return True

    def _cadran_catchup_move(self):
        state, entry = planner.move_catchup(
            self._cadran_catchup_state(), now=datetime.now()
        )
        status = getattr(self, "_cadran_planner_status", None)
        if entry is None:
            if status is not None:
                try:
                    status.configure(
                        text=self._tr("cadran.catchup.unavailable"),
                        text_color=self._cadran_pal["danger"],
                    )
                except Exception:
                    pass
            return False
        self._cadran_catchup_save(state)
        count = int(entry.get("count") or 1)
        text = self._tr(
            "cadran.catchup.done_move_many" if count > 1 else "cadran.catchup.done_move",
            count=count,
            date=entry.get("date", ""),
            start=entry.get("start", ""),
            end=entry.get("end", ""),
        )
        if status is not None:
            try:
                status.configure(text=text, text_color=self._cadran_pal["accent"])
            except Exception:
                pass
        self._cadran_toast(text)
        return True

    def _cadran_catchup_dismiss(self):
        state = planner.dismiss_catchup(self._cadran_catchup_state())
        self._cadran_catchup_save(state)
        status = getattr(self, "_cadran_planner_status", None)
        if status is not None:
            try:
                status.configure(
                    text=self._tr("cadran.catchup.dismissed"),
                    text_color=self._cadran_pal["muted"],
                )
            except Exception:
                pass
        self._cadran_toast(self._tr("cadran.catchup.dismissed"))
        return True

    def _cadran_refresh_planner(self, animate=False):
        if not hasattr(self, "_cadran_plan_days"):
            return
        pal = self._cadran_pal
        language = i18n.get_language()
        state = getattr(self, "_planner_state", None)
        if not isinstance(state, dict):
            state = planner.default_state()
        selected_map = getattr(self, "_planner_selected_hours", None)
        if not isinstance(selected_map, dict):
            selected_map = {}
        day = int(getattr(self, "_cadran_plan_day", datetime.now().weekday())) % 7
        for index, button in enumerate(self._cadran_plan_days):
            hours = selected_map.get(index) or set()
            active = index == day
            try:
                button.set_text(
                    text=cadran.hours_label(len(hours)),
                    caption=cadran.weekday_short(index, language, upper=True),
                )
                button.set_colors(
                    bg=cadran.ACCENT_YELLOW if active else pal["surface"],
                    fg=cadran.ACCENT_ON_YELLOW if active else pal["text"],
                    hover_bg=cadran.ACCENT_YELLOW if active else pal["surface_2"],
                    caption_color=pal["accent_soft"] if active else pal["muted"],
                )
            except Exception:
                pass
        day_hours = selected_map.get(day) or set()
        for hour, button in getattr(self, "_cadran_hour_buttons", {}).items():
            active = hour in day_hours
            try:
                button.set_colors(
                    bg=cadran.ACCENT_YELLOW if active else pal["surface"],
                    fg=cadran.ACCENT_ON_YELLOW if active else pal["muted"],
                    hover_bg=cadran.ACCENT_YELLOW if active else pal["surface_2"],
                    caption_color=cadran.ACCENT_ON_YELLOW if active else pal["muted"],
                )
            except Exception:
                pass
        try:
            self._cadran_hours_heading.configure(
                text=self._tr(
                    "cadran.planner.hours",
                    day=cadran.weekday_title(day, language).upper(),
                )
            )
        except Exception:
            pass
        cards = cadran.planner_cards(state)
        try:
            if cards["goal_activities"] > 0:
                act_text = self._tr(
                    "cadran.planner.activities_value",
                    done=cards["activities_done"],
                    goal=cards["goal_activities"],
                )
            else:
                act_text = self._tr(
                    "cadran.planner.activities_none", done=cards["activities_done"]
                )
            self._cadran_goal_act_value.configure(text=act_text)
            self._cadran_goal_act_sub.configure(
                text=self._tr(
                    "cadran.planner.time_progress",
                    done=planner.format_duration(cards["done_minutes"]),
                    needed=planner.format_duration(cards["needed_minutes"]),
                )
            )
            self._cadran_goal_act_bar.set(cards["activities_ratio"], animate=animate)
            target = cards["target_score"]
            current = cards["score_percent"]
            if target > 0:
                if current is not None:
                    score_text = self._tr(
                        "cadran.planner.score_target",
                        target=("%g" % target),
                        current=("%g" % float(current)),
                    )
                else:
                    score_text = self._tr(
                        "cadran.planner.score_target_none", target=("%g" % target)
                    )
            elif current is not None:
                score_text = self._tr(
                    "cadran.planner.score_only", current=("%g" % float(current))
                )
            else:
                score_text = self._tr("cadran.planner.score_none")
            self._cadran_goal_score_value.configure(text=score_text)
            self._cadran_goal_score_sub.configure(text="")
            self._cadran_goal_score_bar.set(cards["score_ratio"], animate=animate)
            if cards["deadline"] and cards["days_left"] is not None:
                foot = self._tr(
                    "cadran.planner.deadline_foot",
                    date=cards["deadline"],
                    days=cards["days_left"],
                )
            else:
                foot = self._tr("cadran.planner.deadline_foot_none")
            self._cadran_plan_deadline_foot.configure(text=foot)
            catchup_info = planner.catchup_summary(state)
            catchup_label = getattr(self, "_cadran_plan_catchup_lbl", None)
            if catchup_label is not None:
                if catchup_info["planned"] or catchup_info["done"]:
                    catchup_label.configure(
                        text=self._tr(
                            "cadran.planner.catchup_summary",
                            planned=catchup_info["planned"],
                            done=catchup_info["done"],
                            minutes=planner.format_duration(
                                catchup_info["planned_minutes"]
                                + int(round(catchup_info["done_minutes"]))
                            ),
                        )
                    )
                else:
                    catchup_label.configure(text="")
            self._cadran_week_lbl.configure(text=cadran.week_label(datetime.now(), language))
            switch = getattr(self, "_cadran_plan_enabled", None)
            if switch is not None and bool(switch.get()) != bool(state.get("enabled")):
                switch.set(bool(state.get("enabled")), notify=False)
            catchup = state.get("catchup")
            card = getattr(self, "_cadran_catchup_card", None)
            if card is not None:
                if isinstance(catchup, dict) and int(catchup.get("count") or 0) > 0:
                    self._cadran_catchup_body.configure(
                        text=self._tr(
                            "cadran.catchup.body",
                            count=int(catchup.get("count") or 0),
                            minutes=planner.format_duration(int(catchup.get("minutes") or 0)),
                        )
                    )
                    footer = getattr(self, "_cadran_plan_footer", None)
                    try:
                        if footer is not None:
                            card.pack(fill="x", pady=(8, 0), before=footer)
                        else:
                            card.pack(fill="x", pady=(8, 0))
                    except Exception:
                        try:
                            card.pack(fill="x", pady=(8, 0))
                        except Exception:
                            pass
                else:
                    try:
                        card.pack_forget()
                    except Exception:
                        pass
        except Exception:
            pass

    def _cadran_sync_planner_entries_to_old(self):
        mapping = (
            ("deadline", "planner_deadline_entry"),
            ("needed", "planner_needed_entry"),
            ("activities", "planner_activities_entry"),
            ("score", "planner_score_entry"),
        )
        for key, attr in mapping:
            cadran_entry = getattr(self, "_cadran_planner_entries", {}).get(key)
            old_entry = getattr(self, attr, None)
            if cadran_entry is None or old_entry is None:
                continue
            try:
                value = str(cadran_entry.get() or "")
            except Exception:
                value = ""
            try:
                old_entry.delete(0, "end")
                if value:
                    old_entry.insert(0, value)
            except Exception:
                pass

    def _cadran_save_planner(self):
        self._cadran_sync_planner_entries_to_old()
        reader = getattr(self, "_read_planner_form", None)
        status = getattr(self, "_cadran_planner_status", None)
        if callable(reader):
            try:
                _payload, error = reader()
            except Exception:
                error = None
            if error is not None:
                try:
                    key, kwargs = error
                    status.configure(
                        text=self._tr(key, **kwargs),
                        text_color=self._cadran_pal["danger"],
                    )
                except Exception:
                    pass
                return False
        saver = getattr(self, "save_planner", None)
        saved = False
        if callable(saver):
            try:
                saved = bool(saver(silent=True))
            except Exception:
                saved = False
        if not saved:
            try:
                if status is not None:
                    status.configure(
                        text=self._tr("planner.save_failed"),
                        text_color=self._cadran_pal["danger"],
                    )
            except Exception:
                pass
            return False
        try:
            if status is not None:
                status.configure(
                    text=self._tr("planner.saved"),
                    text_color=self._cadran_pal["accent"],
                )
        except Exception:
            pass
        self._cadran_refresh_planner(animate=False)
        self._cadran_toast(self._tr("cadran.plan_saved"))
        gen = getattr(self, "_cadran_gen", 0)

        def back_to_activity():
            if gen != getattr(self, "_cadran_gen", 0) or getattr(self, "_closed", False):
                return
            if getattr(self, "_cadran_tab", "") == "planner":
                self._cadran_show_tab("activity", from_down=True)

        try:
            self.after(650, back_to_activity)
        except Exception:
            pass
        return True

    # -- Farm screen -----------------------------------------------------
    def _cadran_build_farm(self):
        c = self._cadran_ctk
        cw = self._cadran_widgets
        pal = self._cadran_pal
        motion = self._cadran_motion_on
        frame = c.CTkFrame(self._cadran_host, fg_color=pal["bg"], corner_radius=0)
        content = self._cadran_screen_content(c, frame, pal)
        header = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        header.pack(fill="x")
        c.CTkLabel(
            header,
            text=self._tr("cadran.tab.farm"),
            text_color=pal["text"],
            font=self._cadran_font("display", 21, "bold"),
            anchor="w",
        ).pack(side="left")
        c.CTkLabel(
            header,
            text=self._tr("cadran.farm.sub"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="e",
        ).pack(side="right")

        form = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        form.pack(fill="x", pady=(14, 6))
        stored = getattr(self, "_cadran_farm_fields", {}) or {}
        fields = (
            ("activities", "cadran.farm.activities", "5"),
            ("score", "cadran.farm.score", "80"),
            ("minutes", "cadran.farm.time", "30"),
        )
        self._cadran_farm_entries = {}
        for column, (key, caption_key, placeholder) in enumerate(fields):
            form.grid_columnconfigure(column, weight=1, uniform="farm_form")
            cell = c.CTkFrame(form, fg_color=pal["bg"], corner_radius=0)
            cell.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 9, 0))
            c.CTkLabel(
                cell,
                text=self._tr(caption_key),
                text_color=pal["muted"],
                font=self._cadran_font("mono", 7, "bold"),
                anchor="w",
            ).pack(anchor="w")
            entry = c.CTkEntry(
                cell,
                height=36,
                corner_radius=10,
                border_width=0,
                fg_color=pal["field"],
                text_color=pal["text"],
                placeholder_text=placeholder,
                placeholder_text_color=pal["faint"],
                font=self._cadran_font("body", 10),
            )
            entry.pack(fill="x", pady=(3, 0))
            initial = str(stored.get(key) or "")
            if initial:
                try:
                    entry.insert(0, initial)
                except Exception:
                    pass
            try:
                entry.bind("<KeyRelease>", lambda _event: self._cadran_farm_preview())
            except Exception:
                pass
            self._cadran_farm_entries[key] = entry

        c.CTkLabel(
            content,
            text=self._tr("cadran.farm.hint"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=900,
        ).pack(fill="x", pady=(2, 10))

        panel = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=12)
        panel.pack(fill="x", pady=(0, 8))
        inner = c.CTkFrame(panel, fg_color=pal["surface"], corner_radius=0)
        inner.pack(fill="x", padx=18, pady=12)
        c.CTkLabel(
            inner,
            text=self._tr("cadran.farm.target_caption"),
            text_color=pal["accent"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        ).pack(anchor="w")
        target_lbl = c.CTkLabel(
            inner,
            text=self._tr("cadran.farm.target_empty"),
            text_color=pal["text"],
            font=self._cadran_font("body", 13, "bold"),
            anchor="w",
            justify="left",
            wraplength=820,
        )
        target_lbl.pack(anchor="w", pady=(2, 0))
        total_lbl = c.CTkLabel(
            inner,
            text="",
            text_color=pal["accent"],
            font=self._cadran_font("body", 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=820,
        )
        total_lbl.pack(anchor="w", pady=(2, 0))
        overall_bar = cw.CadranBar(
            inner,
            height=10,
            width=420,
            track=pal["track"],
            accent=cadran.ACCENT_YELLOW,
            base_bg=pal["surface"],
            motion=motion,
        )
        overall_bar.pack(fill="x", pady=(8, 0))
        status_lbl = c.CTkLabel(
            inner,
            text="",
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=820,
        )
        status_lbl.pack(anchor="w", pady=(6, 0))

        rows = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        rows.pack(fill="x")
        row_keys = (
            ("activities", "cadran.farm.progress_activities"),
            ("score", "cadran.farm.score"),
            ("minutes", "cadran.farm.progress_time"),
        )
        self._cadran_farm_rows = {}
        for key, caption_key in row_keys:
            row = c.CTkFrame(rows, fg_color=pal["bg"], corner_radius=0)
            row.pack(fill="x", pady=(6, 0))
            caption = c.CTkLabel(
                row,
                text=self._tr(caption_key),
                text_color=pal["muted"],
                font=self._cadran_font("mono", 7, "bold"),
                anchor="w",
            )
            caption.pack(side="left")
            value = c.CTkLabel(
                row,
                text="—",
                text_color=pal["text"],
                font=self._cadran_font("body", 9, "bold"),
                anchor="e",
            )
            value.pack(side="right")
            bar = cw.CadranBar(
                rows,
                height=8,
                width=300,
                track=pal["track"],
                accent=cadran.ACCENT_YELLOW,
                base_bg=pal["bg"],
                motion=motion,
            )
            bar.pack(fill="x", pady=(3, 0))
            self._cadran_farm_rows[key] = {
                "caption": caption,
                "value": value,
                "bar": bar,
            }

        action = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        action.pack(fill="x", pady=(12, 0))
        button = self._cadran_button(
            action,
            self._tr("cadran.farm.start"),
            self._cadran_farm_primary,
            primary=True,
            width=180,
            height=42,
            a11y_name=self._tr("cadran.farm.start"),
        )
        button.pack(side="left")
        self._cadran_farm_btn = button
        self._cadran_farm_target_lbl = target_lbl
        self._cadran_farm_total_lbl = total_lbl
        self._cadran_farm_status_lbl = status_lbl
        self._cadran_farm_bar = overall_bar
        self._cadran_screens["farm"] = frame
        self._cadran_refresh_farm()

    def _cadran_farm_entry_values(self):
        entries = getattr(self, "_cadran_farm_entries", {}) or {}
        values = {}
        for key in ("activities", "score", "minutes"):
            entry = entries.get(key)
            try:
                text = entry.get() if entry is not None else ""
            except Exception:
                text = ""
            values[key] = str(text or "").strip()
        self._cadran_farm_fields = values
        return values

    def _cadran_farm_preview(self):
        self._cadran_refresh_farm()
        return True

    def _cadran_farm_apply_live(self, target):
        """Push a changed time per activity (and score goal) to the running batch.

        The batch size chosen at start stays fixed: typing a new activity
        count must not stop the batch halfway. The new time per activity is
        used from now on, including the next activity.
        """
        bot = getattr(self, "bot", None)
        if bot is None or not isinstance(target, dict):
            return False
        if not getattr(self, "_farm_active", False) or not bool(
            getattr(bot, "running", False)
        ):
            return False
        # A cleared field while typing must not remove the limit: keep the
        # last valid time per activity until a new valid value is typed.
        if not int(target.get("minutes") or 0) and not float(target.get("score") or 0):
            return False
        applied = getattr(self, "_cadran_farm_applied", None)
        if isinstance(applied, dict) and (
            applied.get("score") == target.get("score")
            and applied.get("minutes") == target.get("minutes")
        ):
            return False
        current = getattr(self, "_farm_target", None)
        activities = int(
            (current or {}).get("activities")
            or getattr(bot, "farm_activity_target", 0)
            or 0
        )
        setter = getattr(bot, "set_farm_target", None)
        if callable(setter):
            setter(activities, target["score"], target["minutes"])
        else:
            bot.farm_activity_target = activities
            bot.farm_score_target = float(target["score"])
            bot.farm_time_target_seconds = int(target["minutes"]) * 60
        if isinstance(current, dict):
            current["score"] = float(target["score"])
            current["minutes"] = int(target["minutes"])
        else:
            self._farm_target = {
                "activities": activities,
                "score": float(target["score"]),
                "minutes": int(target["minutes"]),
            }
        self._cadran_farm_applied = dict(target)
        self.append_log(
            self._tr(
                "farm.log.time_changed",
                minutes=int(target["minutes"]),
            )
        )
        return True

    def _cadran_farm_set_status(self, text, tone="muted"):
        label = getattr(self, "_cadran_farm_status_lbl", None)
        if label is None:
            return
        pal = self._cadran_pal
        try:
            label.configure(
                text=str(text or ""),
                text_color=pal.get(tone, pal["muted"]),
            )
        except Exception:
            pass

    def _normal_activity_target(self):
        """The activity target chosen for normal batches and the planner."""
        try:
            slider = getattr(self, "act_slider", None)
            if slider is not None:
                value = int(round(float(slider.get())))
                if value > 0:
                    return value
        except Exception:
            pass
        settings = getattr(self, "settings", None)
        if isinstance(settings, dict):
            try:
                value = int(settings.get("activities") or 0)
            except (TypeError, ValueError):
                value = 0
            if value > 0:
                return value
        return 5

    def _restore_normal_activity_target(self):
        """Undo the Farm safety limit on the engine activity target."""
        bot = getattr(self, "bot", None)
        if bot is None:
            return
        try:
            bot.target_activities = self._normal_activity_target()
        except Exception:
            pass

    def _clear_farm_batch(self):
        """Clear the active Farm target on the engine (keeps the last target)."""
        bot = getattr(self, "bot", None)
        clearer = getattr(bot, "clear_farm_target", None)
        if callable(clearer):
            try:
                clearer()
            except Exception:
                pass
        elif bot is not None:
            for name in ("farm_activity_target", "farm_score_target", "farm_time_target_seconds"):
                try:
                    setattr(bot, name, 0)
                except Exception:
                    pass
        self._farm_active = False
        self._farm_start_requested = False
        self._cadran_farm_applied = None
        restore = getattr(self, "_restore_normal_activity_target", None)
        if callable(restore):
            restore()

    def _cadran_farm_primary(self):
        bot = getattr(self, "bot", None)
        if bool(getattr(bot, "running", False)) and getattr(self, "_farm_active", False):
            return self._cadran_stop_farm()
        return self._cadran_start_farm()

    def _cadran_start_farm(self):
        bot = getattr(self, "bot", None)
        if bool(getattr(bot, "running", False)) or getattr(
            self, "_preflight_running", False
        ):
            self._cadran_farm_set_status(
                self._tr("cadran.farm.error.running"), "danger"
            )
            return False
        values = self._cadran_farm_entry_values()
        target, error = farm.parse_target(
            values.get("activities", ""),
            values.get("score", ""),
            values.get("minutes", ""),
        )
        if error or target is None:
            self._cadran_farm_set_status(self._tr(error or "cadran.farm.error.empty"), "danger")
            return False
        self._farm_target = dict(target)
        self._cadran_farm_applied = dict(target)
        self._farm_active = True
        self._farm_start_requested = True
        self._farm_completed = False
        self._farm_last_payload = None
        setter = getattr(bot, "set_farm_target", None)
        if callable(setter):
            setter(target["activities"], target["score"], target["minutes"])
        elif bot is not None:
            bot.farm_activity_target = int(target["activities"])
            bot.farm_score_target = float(target["score"])
            bot.farm_time_target_seconds = int(target["minutes"]) * 60
        if bot is not None:
            try:
                bot.target_activities = farm.activity_limit(target)
            except Exception:
                pass
        self._cadran_refresh_farm()
        starter = getattr(self, "start_bot", None)
        if callable(starter):
            starter()
        self._cadran_refresh_farm()
        return True

    def _cadran_stop_farm(self):
        stopper = getattr(self, "stop_bot", None)
        if callable(stopper):
            stopper()
        self._clear_farm_batch()
        self._farm_completed = False
        self._cadran_refresh_farm()
        return True

    def _cadran_refresh_farm(self):
        if "farm" not in (getattr(self, "_cadran_screens", {}) or {}):
            return
        from . import ui

        values = self._cadran_farm_entry_values()
        preview, error = farm.parse_target(
            values.get("activities", ""),
            values.get("score", ""),
            values.get("minutes", ""),
        )
        any_text = any(values.get(key) for key in ("activities", "score", "minutes"))
        apply_live = getattr(self, "_cadran_farm_apply_live", None)
        if preview and not error and callable(apply_live):
            # A changed time per activity applies to a running Farm batch at
            # once (current activity and next ones), without a new Start.
            apply_live(preview)
        display_target = preview if (preview or any_text or error) else getattr(
            self, "_farm_target", None
        )
        if display_target:
            parts = []
            if display_target.get("activities"):
                parts.append(
                    self._tr(
                        "cadran.farm.part_activities",
                        count=int(display_target["activities"]),
                    )
                )
            if display_target.get("score"):
                parts.append(
                    self._tr(
                        "cadran.farm.part_score",
                        score=("%g" % float(display_target["score"])),
                    )
                )
            if display_target.get("minutes"):
                parts.append(
                    self._tr(
                        "cadran.farm.part_time",
                        minutes=int(display_target["minutes"]),
                    )
                )
            target_text = self._tr(
                "cadran.farm.target_summary", parts=" · ".join(parts)
            )
        else:
            target_text = self._tr("cadran.farm.target_empty")
        try:
            self._cadran_farm_target_lbl.configure(text=target_text)
        except Exception:
            pass

        total_text = ""
        if display_target and display_target.get("activities") and display_target.get("minutes"):
            total_text = self._tr(
                "cadran.farm.total",
                activities=int(display_target["activities"]),
                minutes=int(display_target["minutes"]),
                total=farm.format_total(farm.total_time_seconds(display_target)),
            )
        total_lbl = getattr(self, "_cadran_farm_total_lbl", None)
        if total_lbl is not None:
            try:
                total_lbl.configure(text=total_text)
            except Exception:
                pass

        bot = getattr(self, "bot", None)
        running = bool(getattr(bot, "running", False))
        farm_active = bool(getattr(self, "_farm_active", False))
        completed_flag = bool(getattr(self, "_farm_completed", False))
        last_payload = getattr(self, "_farm_last_payload", None) or {}
        snapshot = self._cadran_snapshot()
        completed = int(snapshot.get("completed") or 0)
        bot_completed = int(getattr(bot, "completed_activities", 0) or 0)
        if bot_completed > completed and running:
            completed = bot_completed
        score = snapshot.get("score")
        score_available = bool(snapshot.get("score_available", False))
        elapsed = float(snapshot.get("elapsed_seconds") or 0.0)
        if running:
            activity_elapsed = getattr(bot, "farm_activity_elapsed", None)
            if callable(activity_elapsed):
                try:
                    elapsed = float(activity_elapsed())
                except Exception:
                    pass
        if completed_flag:
            farm_payload = last_payload.get("farm") or {}
            completed = max(completed, int(last_payload.get("completed") or 0))
            if farm_payload.get("score_available"):
                score = farm_payload.get("score")
                score_available = True
            elapsed = float(farm_payload.get("elapsed_seconds") or 0.0)
        prog = farm.progress(
            display_target or {},
            completed=completed,
            score_percent=score,
            score_available=score_available,
            elapsed_seconds=elapsed,
        )
        chosen = prog["chosen"]
        rows = getattr(self, "_cadran_farm_rows", {}) or {}
        elapsed_text = ui.format_duration(elapsed)
        if chosen["activities"]:
            act_text = self._tr(
                "cadran.farm.progress_activities",
                done=completed,
                target=int(prog["target"]["activities"]),
            )
        else:
            act_text = self._tr(
                "cadran.farm.progress_activities_none", done=completed
            )
        if chosen["score"]:
            if score_available and score is not None:
                score_text = self._tr(
                    "cadran.farm.progress_score",
                    current=("%g" % round(float(score), 1)),
                    target=("%g" % float(prog["target"]["score"])),
                )
            else:
                score_text = self._tr(
                    "cadran.farm.progress_score_waiting",
                    target=("%g" % float(prog["target"]["score"])),
                )
        elif score_available and score is not None:
            score_text = self._tr(
                "cadran.farm.progress_score_none", current=("%g" % round(float(score), 1))
            )
        else:
            score_text = self._tr("cadran.farm.progress_score_none_waiting")
        if chosen["minutes"]:
            target_seconds = float(prog["target"]["minutes"]) * 60.0
            time_text = self._tr(
                "cadran.farm.progress_time",
                elapsed=elapsed_text,
                target=ui.format_duration(target_seconds),
            )
        else:
            time_text = self._tr(
                "cadran.farm.progress_time_none", elapsed=elapsed_text
            )
        texts = {"activities": act_text, "score": score_text, "minutes": time_text}
        ratios = prog["ratios"]
        for key, row in rows.items():
            try:
                row["value"].configure(text=texts[key])
            except Exception:
                pass
            try:
                bar = row["bar"]
                ratio = ratios.get(key, 0.0)
                if hasattr(bar, "set"):
                    bar.set(ratio, animate=False)
            except Exception:
                pass
        overall = 1.0 if completed_flag else prog["overall_ratio"]
        try:
            self._cadran_farm_bar.set(overall, animate=False)
        except Exception:
            pass

        error_text = ""
        if any_text and (error or preview is None):
            error_text = self._tr(error or "cadran.farm.error.empty")
        if error_text:
            status_text = error_text
            tone = "danger"
        elif completed_flag:
            status_text = self._tr("cadran.farm.status.reached")
            tone = "ok"
        elif farm_active and running:
            status_text = self._tr("cadran.farm.status.running")
            tone = "accent"
        elif farm_active or getattr(self, "_farm_start_requested", False):
            status_text = self._tr("cadran.farm.status.starting")
            tone = "accent"
        elif getattr(self, "_farm_target", None) and any_text:
            status_text = self._tr("cadran.farm.status.idle")
            tone = "muted"
        else:
            status_text = self._tr("cadran.farm.status.idle")
            tone = "muted"
        self._cadran_farm_set_status(status_text, tone)

        button = getattr(self, "_cadran_farm_btn", None)
        if button is not None:
            if farm_active and running:
                label = self._tr("cadran.farm.pause")
            else:
                label = self._tr("cadran.farm.start")
            try:
                button.set_text(label)
            except Exception:
                try:
                    button.configure(text=label)
                except Exception:
                    pass

    # -- History screen --------------------------------------------------
    def _cadran_build_history(self):
        c = self._cadran_ctk
        cw = self._cadran_widgets
        pal = self._cadran_pal
        motion = self._cadran_motion_on
        frame = c.CTkFrame(self._cadran_host, fg_color=pal["bg"], corner_radius=0)
        content = self._cadran_screen_content(c, frame, pal)
        header = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        header.pack(fill="x")
        c.CTkLabel(
            header,
            text=self._tr("cadran.tab.history"),
            text_color=pal["text"],
            font=self._cadran_font("display", 21, "bold"),
            anchor="w",
        ).pack(side="left")
        c.CTkLabel(
            header,
            text=self._tr("cadran.this_week"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="e",
        ).pack(side="right")
        self._cadran_history_catchup_lbl = c.CTkLabel(
            header,
            text="",
            text_color=pal["accent"],
            font=self._cadran_font("body", 9, "bold"),
            anchor="e",
        )
        self._cadran_history_catchup_lbl.pack(side="right", padx=(0, 14))
        charts_holder = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        charts_holder.pack(fill="both", expand=True, pady=(12, 0))
        self._cadran_charts = {}
        for kind in ("time", "score", "activity"):
            card = c.CTkFrame(charts_holder, fg_color=pal["surface"], corner_radius=12)
            card.pack(fill="both", expand=True, pady=(0, 8))
            inner = c.CTkFrame(card, fg_color=pal["surface"], corner_radius=0)
            inner.pack(fill="both", expand=True, padx=16, pady=(10, 8))
            top = c.CTkFrame(inner, fg_color=pal["surface"], corner_radius=0)
            top.pack(fill="x")
            c.CTkLabel(
                top,
                text=self._tr("cadran.chart." + kind),
                text_color=pal["muted"],
                font=self._cadran_font("mono", 8, "bold"),
                anchor="w",
            ).pack(side="left")
            value_lbl = c.CTkLabel(
                top,
                text="—",
                text_color=pal["accent"],
                font=self._cadran_font("body", 9, "bold"),
                anchor="e",
            )
            value_lbl.pack(side="right")
            plot = cw.CadranPlot(
                inner,
                height=cadran.PLOT_HEIGHT,
                width=660,
                palette=pal,
                base_bg=pal["surface"],
                motion=motion,
            )
            plot.pack(fill="both", expand=True, pady=(2, 0))
            self._cadran_charts[kind] = {
                "card": card,
                "value": value_lbl,
                "plot": plot,
            }
        self._cadran_screens["history"] = frame

    def _cadran_refresh_history(self, animate=True):
        if not hasattr(self, "_cadran_charts"):
            return
        loader = getattr(self, "_history_entries", None)
        try:
            entries = loader() if callable(loader) else history.load_entries(config.HISTORY_PATH)
        except Exception:
            entries = []
        language = i18n.get_language()
        try:
            model = cadran.chart_models(
                entries,
                getattr(self, "_planner_state", None) or {},
                now=datetime.now().astimezone(),
                language=language,
            )
        except Exception:
            return
        summary = model["summary"]
        values = {
            "time": self._tr(
                "cadran.chart.value_time",
                value=cadran.format_minutes_short(summary["time_minutes"]),
            ),
            "score": (
                self._tr("cadran.chart.value_score", value=summary["score_average"])
                if summary["score_average"] is not None
                else self._tr("cadran.chart.value_score_none")
            ),
            "activity": self._tr(
                "cadran.chart.value_activity", count=summary["activities"]
            ),
        }
        goals = {
            "time": self._tr(
                "cadran.chart.goal_time",
                value=cadran.format_minutes_short(summary["time_goal"]),
            ),
            "score": self._tr(
                "cadran.chart.goal_score", value=("%g" % summary["score_goal"])
            ),
            "activity": self._tr(
                "cadran.chart.goal_activity", value=("%g" % summary["activity_goal"])
            ),
        }
        catchup_label = getattr(self, "_cadran_history_catchup_lbl", None)
        if catchup_label is not None:
            try:
                if int(summary.get("catchup_sessions") or 0) > 0:
                    catchup_text = self._tr(
                        "cadran.history.catchup",
                        count=int(summary.get("catchup_sessions") or 0),
                        minutes=cadran.format_minutes_short(
                            summary.get("catchup_minutes") or 0
                        ),
                    )
                else:
                    catchup_text = self._tr("cadran.history.catchup_none")
                catchup_label.configure(text=catchup_text)
            except Exception:
                pass
        for chart in model["charts"]:
            kind = chart["kind"]
            slot = self._cadran_charts.get(kind)
            if slot is None:
                continue
            try:
                slot["value"].configure(text=values.get(kind, "—"))
                slot["plot"].set_data(
                    chart["ratios"],
                    chart["goal_ratio"],
                    goals.get(kind, ""),
                    chart["day_labels"],
                    animate=animate,
                    catchup_flags=chart.get("catchup_flags"),
                )
            except Exception:
                pass

    # -- Settings screen -------------------------------------------------
    def _cadran_build_settings(self):
        c = self._cadran_ctk
        cw = self._cadran_widgets
        pal = self._cadran_pal
        motion = self._cadran_motion_on
        frame = c.CTkFrame(self._cadran_host, fg_color=pal["bg"], corner_radius=0)
        content = self._cadran_screen_content(c, frame, pal)
        header = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        header.pack(fill="x")
        c.CTkLabel(
            header,
            text=self._tr("cadran.tab.settings"),
            text_color=pal["text"],
            font=self._cadran_font("display", 21, "bold"),
            anchor="w",
        ).pack(side="left")
        c.CTkLabel(
            header,
            text=self._tr("cadran.settings.sub"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="e",
        ).pack(side="right")

        account = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=12)
        account.pack(fill="x", pady=(12, 0))
        account_inner = c.CTkFrame(account, fg_color=pal["surface"], corner_radius=0)
        account_inner.pack(fill="x", padx=18, pady=8)
        c.CTkLabel(
            account_inner,
            text=self._tr("cadran.settings.account"),
            text_color=pal["muted"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        ).pack(anchor="w")
        self._cadran_email_entry = c.CTkEntry(
            account_inner,
            height=44,
            corner_radius=10,
            border_width=0,
            fg_color=pal["field"],
            text_color=pal["text"],
            placeholder_text="email@example.com",
            placeholder_text_color=pal["faint"],
            font=self._cadran_font("body", 11),
        )
        self._cadran_email_entry.pack(fill="x", pady=(4, 2))
        self._cadran_describe(self._cadran_email_entry, "globalexam.email")
        if getattr(self, "_globalexam_email", ""):
            try:
                self._cadran_email_entry.insert(0, self._globalexam_email)
            except Exception:
                pass
        self._cadran_account_tick_email = c.CTkLabel(
            account_inner,
            text="",
            text_color=pal["accent"],
            font=self._cadran_font("body", 10, "bold"),
            anchor="e",
            width=24,
        )

        password_row = c.CTkFrame(account_inner, fg_color=pal["field"], corner_radius=10)
        password_row.pack(fill="x", pady=(0, 2))
        self._cadran_password_entry = c.CTkEntry(
            password_row,
            height=44,
            corner_radius=10,
            border_width=0,
            fg_color=pal["field"],
            text_color=pal["text"],
            placeholder_text="••••••••",
            placeholder_text_color=pal["faint"],
            font=self._cadran_font("body", 11),
            show="" if getattr(self, "_globalexam_show_password", False) else "*",
        )
        self._cadran_password_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._cadran_describe(self._cadran_password_entry, "globalexam.password")
        if getattr(self, "_globalexam_password", ""):
            try:
                self._cadran_password_entry.insert(0, self._globalexam_password)
            except Exception:
                pass
        self._cadran_account_tick_password = c.CTkLabel(
            password_row,
            text="",
            text_color=pal["accent"],
            font=self._cadran_font("body", 10, "bold"),
            anchor="e",
            width=24,
        )
        self._cadran_account_tick_password.pack(side="left")
        self._cadran_show_btn = cw.CadranButton(
            password_row,
            self._tr("login.hide_short" if getattr(self, "_globalexam_show_password", False) else "login.show_short"),
            self._cadran_toggle_password,
            width=74,
            height=32,
            bg=pal["field"],
            fg=pal["accent"],
            hover_bg=pal["surface_2"],
            radius=8,
            font=self._cadran_canvas_font("body", 9, "bold"),
            base_bg=pal["field"],
            motion=motion,
        )
        self._cadran_show_btn.pack(side="right", padx=6, pady=6)
        self._cadran_edit_btn = cw.CadranButton(
            password_row,
            self._tr("cadran.settings.modify"),
            lambda: getattr(self, "_cadran_email_entry", None) and self._cadran_email_entry.focus_set(),
            width=74,
            height=32,
            bg=pal["field"],
            fg=pal["accent"],
            hover_bg=pal["surface_2"],
            radius=8,
            font=self._cadran_canvas_font("body", 9, "bold"),
            base_bg=pal["field"],
            motion=motion,
        )
        self._cadran_edit_btn.pack(side="right", padx=(0, 4), pady=6)

        remember_row = c.CTkFrame(account_inner, fg_color=pal["surface"], corner_radius=0)
        remember_row.pack(fill="x", pady=(2, 0))
        self._cadran_remember_switch = cw.CadranSwitch(
            remember_row,
            value=bool(getattr(self, "_cadran_remember", True)),
            command=self._cadran_remember_changed,
            base_bg=pal["surface"],
            track_on=cadran.ACCENT_YELLOW,
            track_off=pal["track"],
            knob_on=cadran.ACCENT_ON_YELLOW,
            knob_off=pal["muted"],
            motion=motion,
            a11y_name=self._tr("cadran.settings.remember"),
            focus_color=pal["accent"],
        )
        self._cadran_remember_switch.pack(side="left")
        c.CTkLabel(
            remember_row,
            text=self._tr("cadran.settings.remember"),
            text_color=pal["text"],
            font=self._cadran_font("body", 9),
        ).pack(side="left", padx=(10, 0))
        self._cadran_saved_cap = c.CTkLabel(
            remember_row,
            text="",
            text_color=pal["accent"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="e",
        )
        self._cadran_saved_cap.pack(side="right")
        self._cadran_account_status = c.CTkLabel(
            account_inner,
            text="",
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=640,
        )
        self._cadran_account_status.pack(anchor="w", pady=(4, 0))

        live_row = c.CTkFrame(account_inner, fg_color=pal["surface"], corner_radius=0)
        live_row.pack(fill="x", pady=(6, 0))
        self._cadran_live_test_btn = cw.CadranButton(
            live_row,
            self._tr("cadran.live_test.button"),
            lambda: self._cadran_live_test(),
            width=214,
            height=36,
            bg=pal["field"],
            fg=pal["accent"],
            hover_bg=pal["surface_2"],
            radius=8,
            font=self._cadran_canvas_font("body", 9, "bold"),
            base_bg=pal["surface"],
            motion=motion,
            a11y_name=self._tr("cadran.live_test.button"),
        )
        self._cadran_live_test_btn.pack(side="left")
        live_info = c.CTkFrame(live_row, fg_color=pal["surface"], corner_radius=0)
        live_info.pack(side="left", fill="x", expand=True, padx=(12, 0))
        live_line = c.CTkFrame(live_info, fg_color=pal["surface"], corner_radius=0)
        live_line.pack(fill="x")
        self._cadran_live_test_stage = c.CTkLabel(
            live_line,
            text=self._tr("cadran.live_test.stage", stage="—"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 8, "bold"),
            anchor="w",
        )
        self._cadran_live_test_stage.pack(side="left")
        self._cadran_live_test_last = c.CTkLabel(
            live_line,
            text=self._tr(
                "cadran.live_test.last", time=self._tr("cadran.live_test.never")
            ),
            text_color=pal["muted"],
            font=self._cadran_font("body", 8),
            anchor="w",
        )
        self._cadran_live_test_last.pack(side="left", padx=(12, 0))
        self._cadran_live_test_result = c.CTkLabel(
            live_info,
            text=self._tr("cadran.live_test.idle"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 8),
            anchor="w",
            justify="left",
            wraplength=420,
        )
        self._cadran_live_test_result.pack(anchor="w", pady=(2, 0))
        render_live = getattr(self, "_cadran_live_test_render", None)
        if callable(render_live):
            try:
                previous_live = live_check.load_last_result()
            except Exception:
                previous_live = None
            try:
                render_live(previous_live)
            except Exception:
                pass

        app_panel = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=12)
        app_panel.pack(fill="x", pady=(8, 0))
        app_inner = c.CTkFrame(app_panel, fg_color=pal["surface"], corner_radius=0)
        app_inner.pack(fill="x", padx=18, pady=8)
        c.CTkLabel(
            app_inner,
            text=self._tr("cadran.settings.app"),
            text_color=pal["muted"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 4))
        self._cadran_switches = {}
        switch_specs = (
            ("startup", "cadran.settings.startup", self._cadran_switch_startup, bool(getattr(self, "settings", {}).get("auto_start", False))),
            ("tray", "cadran.settings.tray", self._cadran_switch_tray, bool(getattr(self, "_cadran_minimize_to_tray", True))),
            ("autoupdate", "cadran.settings.autoupdate", self._cadran_switch_autoupdate, bool(getattr(self, "_cadran_auto_update", True))),
        )
        for key, label_key, handler, value in switch_specs:
            row = c.CTkFrame(app_inner, fg_color=pal["field"], corner_radius=10, height=44)
            row.pack(fill="x", pady=(0, 6))
            try:
                row.pack_propagate(False)
            except Exception:
                pass
            c.CTkLabel(
                row,
                text=self._tr(label_key),
                text_color=pal["text"],
                font=self._cadran_font("body", 10),
                anchor="w",
            ).pack(side="left", padx=12, pady=10)
            switch = cw.CadranSwitch(
                row,
                value=value,
                command=handler,
                base_bg=pal["field"],
                track_on=cadran.ACCENT_YELLOW,
                track_off=pal["track"],
                knob_on=cadran.ACCENT_ON_YELLOW,
                knob_off=pal["muted"],
                motion=motion,
                a11y_name=self._tr(label_key),
                focus_color=pal["accent"],
            )
            switch.pack(side="right", padx=12, pady=10)
            self._cadran_switches[key] = switch

        language_panel = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=12)
        language_panel.pack(fill="x", pady=(8, 0))
        language_inner = c.CTkFrame(language_panel, fg_color=pal["surface"], corner_radius=0)
        language_inner.pack(fill="x", padx=18, pady=8)
        c.CTkLabel(
            language_inner,
            text=self._tr("settings.language"),
            text_color=pal["muted"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 6))
        lang_row = c.CTkFrame(language_inner, fg_color=pal["surface"], corner_radius=0)
        lang_row.pack(fill="x")
        self._cadran_lang_buttons = {}
        current_lang = i18n.get_language()
        for code, label in (("fr", "Français"), ("en", "English")):
            active = code == current_lang
            button = cw.CadranButton(
                lang_row,
                label,
                command=lambda value=code: self._cadran_set_language(value),
                width=104,
                height=36,
                bg=cadran.ACCENT_YELLOW if active else pal["field"],
                fg=cadran.ACCENT_ON_YELLOW if active else pal["muted"],
                hover_bg=cadran.ACCENT_YELLOW if active else pal["surface_2"],
                radius=8,
                font=self._cadran_canvas_font("body", 10, "bold"),
                base_bg=pal["surface"],
                motion=motion,
            )
            button.pack(side="left", padx=(0, 8))
            self._cadran_lang_buttons[code] = button

        backup_panel = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=12)
        backup_panel.pack(fill="x", pady=(8, 0))
        backup_inner = c.CTkFrame(backup_panel, fg_color=pal["surface"], corner_radius=0)
        backup_inner.pack(fill="x", padx=18, pady=8)
        backup_text = c.CTkFrame(backup_inner, fg_color=pal["surface"], corner_radius=0)
        backup_text.pack(side="left", fill="x", expand=True)
        c.CTkLabel(
            backup_text,
            text=self._tr("cadran.settings.backup"),
            text_color=pal["muted"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        ).pack(anchor="w")
        c.CTkLabel(
            backup_text,
            text=self._tr("cadran.settings.backup_hint"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 8),
            anchor="w",
            justify="left",
            wraplength=430,
        ).pack(anchor="w", pady=(2, 0))
        backup_buttons = c.CTkFrame(backup_inner, fg_color=pal["surface"], corner_radius=0)
        backup_buttons.pack(side="right")
        self._cadran_backup_export_btn = self._cadran_button(
            backup_buttons,
            self._tr("cadran.backup.export"),
            lambda: self._cadran_backup_export(),
            width=126,
            height=34,
            size=9,
        )
        self._cadran_backup_export_btn.pack(side="left", padx=(0, 8))
        self._cadran_backup_restore_btn = self._cadran_button(
            backup_buttons,
            self._tr("cadran.backup.restore"),
            lambda: self._cadran_backup_restore(),
            width=126,
            height=34,
            size=9,
        )
        self._cadran_backup_restore_btn.pack(side="left")

        footer = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        try:
            footer.pack(fill="x", pady=(8, 0), side="bottom", before=account)
        except Exception:
            footer.pack(fill="x", pady=(8, 0), side="bottom")
        c.CTkLabel(
            footer,
            text=self._tr("cadran.settings.version", version=getattr(self, "version", config.CURRENT_VERSION)),
            text_color=pal["muted"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        ).pack(side="left")
        self._cadran_save_btn = self._cadran_button(
            footer,
            self._tr("cadran.save"),
            self._cadran_save_settings,
            primary=True,
            width=150,
            height=40,
            size=11,
        )
        self._cadran_save_btn.pack(side="right")
        self._cadran_update_btn = cw.CadranButton(
            footer,
            self._tr("cadran.settings.updates"),
            self._cadran_check_updates,
            width=190,
            height=36,
            bg=pal["surface"],
            fg=pal["muted"],
            hover_bg=pal["surface_2"],
            radius=8,
            font=self._cadran_canvas_font("body", 9, "bold"),
            base_bg=pal["bg"],
            motion=motion,
        )
        self._cadran_update_btn.pack(side="right", padx=(0, 10))
        self._cadran_refresh_account_state()
        self._cadran_screens["settings"] = frame

    def _cadran_describe(self, widget, key):
        ui_module = getattr(self, "_cadran_ui", None)
        if ui_module is None:
            return
        try:
            label = self._tr(key)
            ui_module.describe_widget(widget, label, label)
        except Exception:
            pass

    def _cadran_backup_error_text(self, exc):
        if isinstance(exc, backup.BackupError):
            text = self._tr(exc.key)
            if exc.detail:
                text += f" ({exc.detail})"
            return text
        return str(exc) or exc.__class__.__name__

    def _cadran_backup_show_error(self, key, exc):
        text = self._tr(key, detail=self._cadran_backup_error_text(exc))
        try:
            from tkinter import messagebox

            messagebox.showerror(
                self._tr("cadran.settings.backup"), text, parent=self
            )
        except Exception:
            pass
        try:
            self._cadran_toast(text)
        except Exception:
            pass

    def _cadran_backup_export(self):
        try:
            from tkinter import filedialog

            path = filedialog.asksaveasfilename(
                parent=self,
                title=self._tr("cadran.backup.export"),
                defaultextension=".json",
                initialfile=(
                    "orbitautopilot-backup-"
                    + datetime.now().strftime("%Y-%m-%d")
                    + ".json"
                ),
                filetypes=[("JSON", "*.json"), ("All files", "*.*")],
            )
        except Exception as exc:
            self._cadran_backup_show_error("cadran.backup.failed", exc)
            return False
        if not path:
            return False
        try:
            backup.export_backup(
                path,
                settings_path=config.SETTINGS_PATH,
                planner_path=config.PLANNER_STATE_PATH,
                history_path=config.HISTORY_PATH,
                version=getattr(self, "version", config.CURRENT_VERSION),
            )
        except Exception as exc:
            self._cadran_backup_show_error("cadran.backup.failed", exc)
            return False
        text = self._tr("cadran.backup.exported")
        try:
            self._cadran_toast(text)
        except Exception:
            pass
        return True

    def _cadran_backup_restore(self):
        try:
            from tkinter import filedialog, messagebox

            path = filedialog.askopenfilename(
                parent=self,
                title=self._tr("cadran.backup.restore"),
                filetypes=[("JSON", "*.json"), ("All files", "*.*")],
            )
        except Exception as exc:
            self._cadran_backup_show_error("cadran.backup.restore_failed", exc)
            return False
        if not path:
            return False
        try:
            payload = backup.load_backup(path)
            info = backup.preview(payload)
        except Exception as exc:
            self._cadran_backup_show_error("cadran.backup.restore_failed", exc)
            return False
        body = self._tr(
            "cadran.backup.confirm_body",
            date=(info["created_at"] or "?")[:10],
            version=info["app_version"] or "?",
            history=info["history"],
            sessions=info["planner_sessions"],
            slots=info["weekly_slots"],
        )
        try:
            confirmed = messagebox.askyesno(
                self._tr("cadran.backup.confirm_title"), body, parent=self
            )
        except Exception:
            confirmed = False
        if not confirmed:
            return False
        try:
            restored = backup.restore_backup(
                payload,
                settings_path=config.SETTINGS_PATH,
                planner_path=config.PLANNER_STATE_PATH,
                history_path=config.HISTORY_PATH,
            )
        except Exception as exc:
            self._cadran_backup_show_error("cadran.backup.restore_failed", exc)
            return False
        self._cadran_apply_restored_backup(restored)
        text = self._tr("cadran.backup.restored")
        try:
            self._cadran_toast(text)
        except Exception:
            pass
        return True

    def _cadran_apply_restored_backup(self, restored):
        self.settings = dict(restored["settings"])
        self._planner_state = restored["planner"]
        appearance = str(self.settings.get("appearance") or "").lower()
        if appearance in ("light", "dark"):
            self._cadran_light = appearance == "light"
        language = str(self.settings.get("language") or "auto").lower()
        try:
            i18n.set_language(i18n.resolve_language(language))
        except Exception:
            pass
        rebuild = getattr(self, "_cadran_rebuild", None)
        if callable(rebuild) and hasattr(self, "_cadran_ctk"):
            try:
                rebuild(tab="settings")
                return
            except Exception:
                pass
        refresher = getattr(self, "_refresh_planner_ui", None)
        if callable(refresher):
            try:
                refresher(self._planner_state)
            except Exception:
                pass

    def _cadran_refresh_account_state(self):
        pal = getattr(self, "_cadran_pal", cadran.palette("dark"))
        saved = bool(getattr(self, "_globalexam_password_saved", False))
        try:
            self._cadran_account_tick_email.configure(text="✓" if saved else "")
            self._cadran_account_tick_password.configure(text="✓" if saved else "")
            self._cadran_saved_cap.configure(
                text=self._tr(
                    "cadran.settings.saved" if saved else "cadran.settings.not_saved"
                ),
                text_color=pal["accent"] if saved else pal["muted"],
            )
        except Exception:
            pass

    def _cadran_live_test_render(self, result, checked_at=None):
        pal = getattr(self, "_cadran_pal", cadran.palette("dark"))
        data = result if isinstance(result, dict) else {}
        if not data:
            stage_text = self._tr("cadran.live_test.stage", stage="—")
            result_text = self._tr("cadran.live_test.idle")
            color = pal["muted"]
        else:
            stage = str(data.get("stage") or "launch")
            key = "live_check.stage." + stage
            label = self._tr(key)
            if label == key:
                label = stage
            stage_text = self._tr("cadran.live_test.stage", stage=label)
            if data.get("ok"):
                result_text = self._tr("cadran.live_test.result.ok")
                color = pal["accent"]
            elif stage == "account":
                result_text = self._tr("live_check.no_account")
                color = pal["muted"]
            else:
                detail = str(data.get("detail") or self._tr("cadran.live_test.unknown"))
                result_text = self._tr(
                    "cadran.live_test.result.failed", detail=detail
                )
                color = pal["danger"]
        stamp = checked_at or data.get("checked_at")
        if stamp:
            self._cadran_live_test_checked_at = str(stamp)
        last = getattr(self, "_cadran_live_test_checked_at", None)
        if last:
            try:
                moment = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
                time_text = moment.astimezone().strftime("%Y-%m-%d %H:%M")
            except Exception:
                time_text = str(last)
            last_text = self._tr("cadran.live_test.last", time=time_text)
        else:
            last_text = self._tr(
                "cadran.live_test.last", time=self._tr("cadran.live_test.never")
            )
        for attr, text, text_color in (
            ("_cadran_live_test_stage", stage_text, pal["muted"]),
            ("_cadran_live_test_last", last_text, pal["muted"]),
            ("_cadran_live_test_result", result_text, color),
        ):
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            try:
                widget.configure(text=text, text_color=text_color)
            except Exception:
                pass
        return result_text

    def _cadran_live_test(self):
        if getattr(self, "_cadran_live_testing", False):
            return False
        self._cadran_live_testing = True
        pal = getattr(self, "_cadran_pal", cadran.palette("dark"))
        button = getattr(self, "_cadran_live_test_btn", None)
        try:
            if button is not None:
                button.set_enabled(False)
                button.set_text(self._tr("cadran.live_test.running"))
            stage = getattr(self, "_cadran_live_test_stage", None)
            if stage is not None:
                stage.configure(
                    text=self._tr(
                        "cadran.live_test.stage",
                        stage=self._tr("cadran.live_test.stage.running"),
                    ),
                    text_color=pal["muted"],
                )
            result_lbl = getattr(self, "_cadran_live_test_result", None)
            if result_lbl is not None:
                result_lbl.configure(
                    text=self._tr("cadran.live_test.running"),
                    text_color=pal["muted"],
                )
        except Exception:
            pass

        def worker():
            try:
                outcome = live_check.check_saved_account()
            except Exception as exc:
                outcome = {
                    "ok": False,
                    "stage": "launch",
                    "detail": live_check._first_line(exc),
                    "answered": False,
                }
            payload = dict(outcome or {})
            payload.pop("log", None)
            payload["checked_at"] = None
            if payload.get("stage") != "account":
                try:
                    saved = live_check.save_last_result(outcome)
                    payload["checked_at"] = saved.get("checked_at")
                except Exception:
                    pass
            scheduler = getattr(self, "_cadran_schedule", None)
            if callable(scheduler):
                scheduler(self, self._cadran_live_test_done, payload)
            else:
                try:
                    self.after(0, lambda: self._cadran_live_test_done(payload))
                except Exception:
                    self._cadran_live_test_done(payload)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _cadran_live_test_done(self, result):
        self._cadran_live_testing = False
        if getattr(self, "_closed", False):
            return
        button = getattr(self, "_cadran_live_test_btn", None)
        try:
            if button is not None:
                button.set_enabled(True)
                button.set_text(self._tr("cadran.live_test.button"))
        except Exception:
            pass
        text = self._cadran_live_test_render(result)
        try:
            self._cadran_toast(text)
        except Exception:
            pass

    def _cadran_toggle_password(self):
        self._globalexam_show_password = not bool(
            getattr(self, "_globalexam_show_password", False)
        )
        try:
            self._cadran_password_entry.configure(
                show="" if self._globalexam_show_password else "*"
            )
            self._cadran_show_btn.set_text(
                self._tr(
                    "login.hide_short"
                    if self._globalexam_show_password
                    else "login.show_short"
                )
            )
        except Exception:
            pass

    def _cadran_remember_changed(self, value):
        self._cadran_remember = bool(value)
        old_label = getattr(self, "globalexam_password_saved_lbl", None)
        if not value:
            store = getattr(self, "_globalexam_store", None)
            if store is not None:
                try:
                    store.clear()
                except Exception:
                    pass
            self._globalexam_password_saved = False
            if old_label is not None:
                try:
                    old_label.configure(text="")
                except Exception:
                    pass
        self._cadran_refresh_account_state()

    def _cadran_switch_startup(self, value):
        settings = getattr(self, "settings", None)
        if isinstance(settings, dict):
            settings["auto_start"] = bool(value)
        for attr in ("_auto_start_switch", "planner_login_switch"):
            switch = getattr(self, attr, None)
            if switch is not None:
                try:
                    if value:
                        switch.select()
                    else:
                        switch.deselect()
                except Exception:
                    pass
        try:
            self._save_settings_now()
        except Exception:
            pass
        apply_auto = getattr(self, "_apply_auto_start", None)
        if callable(apply_auto):
            try:
                apply_auto(bool(value))
            except Exception:
                pass

    def _cadran_switch_tray(self, value):
        self._cadran_minimize_to_tray = bool(value)

    def _cadran_switch_autoupdate(self, value):
        self._cadran_auto_update = bool(value)

    def _cadran_copy_credentials_to_old(self):
        try:
            email = str(self._cadran_email_entry.get() or "").strip()
        except Exception:
            email = ""
        try:
            password = str(self._cadran_password_entry.get() or "")
        except Exception:
            password = ""
        for attr, value in (
            ("globalexam_email_entry", email),
            ("globalexam_password_entry", password),
        ):
            entry = getattr(self, attr, None)
            if entry is None:
                continue
            try:
                entry.delete(0, "end")
                if value:
                    entry.insert(0, value)
            except Exception:
                pass
        return email, password

    def _cadran_save_settings(self):
        email, password = self._cadran_copy_credentials_to_old()
        status = getattr(self, "_cadran_account_status", None)
        pal = getattr(self, "_cadran_pal", cadran.palette("dark"))
        if not email or not password:
            self._globalexam_password_saved = False
            if status is not None:
                try:
                    status.configure(
                        text=self._tr("globalexam.missing"),
                        text_color=pal["danger"],
                    )
                except Exception:
                    pass
            self._cadran_refresh_account_state()
            return False
        if getattr(self, "_cadran_remember", True):
            saver = getattr(self, "save_globalexam_account", None)
            if callable(saver):
                try:
                    saver()
                except Exception:
                    pass
        else:
            self._globalexam_email = email
            self._globalexam_password = password
            self._globalexam_password_saved = False
            store = getattr(self, "_globalexam_store", None)
            if store is not None:
                try:
                    store.clear()
                except Exception:
                    pass
            setter = getattr(getattr(self, "bot", None), "set_globalexam_credentials", None)
            if callable(setter):
                try:
                    setter(email, password)
                except Exception:
                    pass
        if status is not None:
            if getattr(self, "_globalexam_password_saved", False):
                try:
                    status.configure(
                        text=self._tr("globalexam.saved"),
                        text_color=pal["accent"],
                    )
                except Exception:
                    pass
            elif getattr(self, "_cadran_remember", True):
                try:
                    status.configure(
                        text=self._tr("globalexam.save_failed"),
                        text_color=pal["danger"],
                    )
                except Exception:
                    pass
            else:
                try:
                    status.configure(
                        text=self._tr("cadran.settings.not_saved"),
                        text_color=pal["muted"],
                    )
                except Exception:
                    pass
        try:
            self._save_settings_now()
        except Exception:
            pass
        self._cadran_refresh_account_state()
        self._cadran_toast(self._tr("cadran.settings_saved"))
        return True

    def _cadran_check_updates(self):
        checker = getattr(self, "check_for_updates", None)
        if callable(checker):
            try:
                checker()
            except Exception:
                pass

    # -- Support screen --------------------------------------------------
    def _cadran_build_support(self):
        c = self._cadran_ctk
        pal = self._cadran_pal
        frame = c.CTkFrame(self._cadran_host, fg_color=pal["bg"], corner_radius=0)
        content = self._cadran_screen_content(c, frame, pal)
        header = c.CTkFrame(content, fg_color=pal["bg"], corner_radius=0)
        header.pack(fill="x")
        c.CTkLabel(
            header,
            text=self._tr("cadran.tab.support"),
            text_color=pal["text"],
            font=self._cadran_font("display", 21, "bold"),
            anchor="w",
        ).pack(side="left")
        c.CTkLabel(
            header,
            text=self._tr("cadran.support.sub"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="e",
        ).pack(side="right")

        form = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=12)
        form.pack(fill="x", pady=(12, 0))
        form_inner = c.CTkFrame(form, fg_color=pal["surface"], corner_radius=0)
        form_inner.pack(fill="x", padx=18, pady=14)
        c.CTkLabel(
            form_inner,
            text=self._tr("cadran.support.new"),
            text_color=pal["muted"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        ).pack(anchor="w")
        self._cadran_ticket_subject = c.CTkEntry(
            form_inner,
            height=40,
            corner_radius=10,
            border_width=0,
            fg_color=pal["field"],
            text_color=pal["text"],
            placeholder_text=self._tr("cadran.support.subject_placeholder"),
            placeholder_text_color=pal["faint"],
            font=self._cadran_font("body", 10),
        )
        self._cadran_ticket_subject.pack(fill="x", pady=(8, 8))
        self._cadran_ticket_message = c.CTkTextbox(
            form_inner,
            height=110,
            corner_radius=10,
            border_width=0,
            fg_color=pal["field"],
            text_color=pal["text"],
            font=self._cadran_font("body", 10),
        )
        self._cadran_ticket_message.pack(fill="x")
        try:
            self._cadran_ticket_message.configure(wrap="word")
        except Exception:
            pass
        form_footer = c.CTkFrame(form_inner, fg_color=pal["surface"], corner_radius=0)
        form_footer.pack(fill="x", pady=(10, 0))
        c.CTkLabel(
            form_footer,
            text=self._tr("cadran.support.discord_note"),
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="w",
        ).pack(side="left")
        self._cadran_ticket_send_btn = self._cadran_button(
            form_footer,
            self._tr("cadran.support.send"),
            self._cadran_send_ticket,
            primary=True,
            width=140,
            height=40,
            size=11,
        )
        self._cadran_ticket_send_btn.pack(side="right")
        self._cadran_support_status = c.CTkLabel(
            form_inner,
            text="",
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="w",
            justify="left",
            wraplength=640,
        )
        self._cadran_support_status.pack(anchor="w", pady=(6, 0))

        tickets_panel = c.CTkFrame(content, fg_color=pal["surface"], corner_radius=12)
        tickets_panel.pack(fill="both", expand=True, pady=(12, 0))
        tickets_inner = c.CTkFrame(tickets_panel, fg_color=pal["surface"], corner_radius=0)
        tickets_inner.pack(fill="both", expand=True, padx=18, pady=14)
        c.CTkLabel(
            tickets_inner,
            text=self._tr("cadran.support.your_tickets"),
            text_color=pal["muted"],
            font=self._cadran_font("mono", 8, "bold"),
            anchor="w",
        ).pack(anchor="w", pady=(0, 8))
        self._cadran_ticket_list = c.CTkFrame(
            tickets_inner, fg_color=pal["surface"], corner_radius=0
        )
        self._cadran_ticket_list.pack(fill="both", expand=True)
        support_footer = c.CTkLabel(
            content,
            text=self._tr(
                "cadran.support.footer", version=getattr(self, "version", config.CURRENT_VERSION)
            ),
            text_color=pal["muted"],
            font=self._cadran_font("body", 9),
            anchor="w",
        )
        try:
            support_footer.pack(fill="x", pady=(10, 0), side="bottom", before=form)
        except Exception:
            support_footer.pack(fill="x", pady=(10, 0), side="bottom")
        self._cadran_ticket_rows_sig = None
        self._cadran_tickets_loading = False
        self._cadran_screens["support"] = frame

    def _cadran_refresh_tickets(self, fresh_number=None):
        holder = getattr(self, "_cadran_ticket_list", None)
        if holder is None:
            return
        pal = self._cadran_pal
        c = self._cadran_ctk
        try:
            for child in list(holder.winfo_children()):
                child.destroy()
        except Exception:
            pass
        if getattr(self, "_cadran_tickets_loading", False):
            try:
                c.CTkLabel(
                    holder,
                    text=self._tr("cadran.support.loading"),
                    text_color=pal["muted"],
                    font=self._cadran_font("body", 9),
                    anchor="w",
                ).pack(anchor="w", pady=(4, 0))
            except Exception:
                pass
            return
        rows = cadran.ticket_rows(getattr(self, "_support_ticket_rows", []) or [], limit=3)
        if not rows:
            try:
                c.CTkLabel(
                    holder,
                    text=self._tr("cadran.support.empty"),
                    text_color=pal["muted"],
                    font=self._cadran_font("body", 9),
                    anchor="w",
                ).pack(anchor="w", pady=(4, 0))
            except Exception:
                pass
            return
        for row in rows:
            card = c.CTkFrame(holder, fg_color=pal["field"], corner_radius=10)
            card.pack(fill="x", pady=(0, 8))
            left = c.CTkFrame(card, fg_color=pal["field"], corner_radius=0)
            left.pack(side="left", fill="x", expand=True, padx=14, pady=10)
            title = f"#{row['number']} · {row['description'][:72]}"
            c.CTkLabel(
                left,
                text=title,
                text_color=pal["text"],
                font=self._cadran_font("body", 10, "bold"),
                anchor="w",
            ).pack(anchor="w")
            c.CTkLabel(
                left,
                text=row["date"],
                text_color=pal["faint"],
                font=self._cadran_font("body", 8),
                anchor="w",
            ).pack(anchor="w", pady=(2, 0))
            status_key = "cadran.support.status." + row["status"]
            status_text = self._tr(status_key)
            if status_text == status_key:
                status_text = row["status"]
            is_open = row["status"] in ("open", "new", "seen", "pending")
            status_lbl = c.CTkLabel(
                card,
                text=status_text,
                text_color=pal["accent"] if is_open else pal["faint"],
                font=self._cadran_font("body", 9, "bold"),
                anchor="e",
            )
            status_lbl.pack(side="right", padx=14)
            try:
                card.bind("<Enter>", lambda _e, w=card, l=left, p=pal["ticket_hover"]: (w.configure(fg_color=p), l.configure(fg_color=p)))
                card.bind("<Leave>", lambda _e, w=card, l=left, p=pal["field"]: (w.configure(fg_color=p), l.configure(fg_color=p)))
            except Exception:
                pass

    def _cadran_send_ticket(self):
        if getattr(self, "_support_ticket_sending", False):
            return
        try:
            subject = str(self._cadran_ticket_subject.get() or "").strip()[:120]
        except Exception:
            subject = ""
        try:
            message = str(self._cadran_ticket_message.get("1.0", "end-1c") or "").strip()[:1800]
        except Exception:
            message = ""
        status = getattr(self, "_cadran_support_status", None)
        pal = self._cadran_pal
        if not subject or not message:
            if status is not None:
                try:
                    status.configure(
                        text=self._tr("cadran.support.missing"),
                        text_color=pal["danger"],
                    )
                except Exception:
                    pass
            return
        self._support_ticket_sending = True
        try:
            self._cadran_ticket_send_btn.set_enabled(False)
            self._cadran_ticket_send_btn.set_text(self._tr("cadran.support.sending"))
        except Exception:
            pass
        if status is not None:
            try:
                status.configure(text=self._tr("cadran.support.sending"), text_color=pal["muted"])
            except Exception:
                pass

        def worker():
            try:
                path, report_text = support.write_support_report(
                    data_dir=config.DATA_DIR,
                    log_path=config.LOG_PATH,
                    settings_path=config.SETTINGS_PATH,
                    batch_path=config.BATCH_STATE_PATH,
                    version=getattr(self, "version", config.CURRENT_VERSION),
                    language=i18n.get_language(),
                    return_text=True,
                )
                report = support.build_ticket_report(path, report_text)
            except Exception as exc:
                result = {
                    "ok": False,
                    "error": "report_failed",
                    "detail": f"{exc.__class__.__name__}: {exc}",
                }
            else:
                try:
                    from .hwid import candidate_hwids

                    hwids = candidate_hwids()
                    hwid = hwids[0] if hwids else ""
                except Exception:
                    hwid = ""
                result = support.create_ticket(
                    getattr(self, "supabase", None),
                    username=getattr(self, "username", ""),
                    license_key=getattr(self, "license_key", ""),
                    hwid=hwid,
                    version=getattr(self, "version", config.CURRENT_VERSION),
                    os_name=support.system_label(),
                    description=f"{subject}\n\n{message}"[:500],
                    report=report,
                )
            scheduler = getattr(self, "_cadran_schedule", None)
            if callable(scheduler):
                scheduler(self, self._cadran_ticket_done, result)
            else:
                try:
                    self.after(0, lambda: self._cadran_ticket_done(result))
                except Exception:
                    self._cadran_ticket_done(result)

        threading.Thread(target=worker, daemon=True).start()

    def _cadran_ticket_done(self, result):
        self._support_ticket_sending = False
        if getattr(self, "_closed", False):
            return
        pal = self._cadran_pal
        status = getattr(self, "_cadran_support_status", None)
        try:
            self._cadran_ticket_send_btn.set_enabled(True)
            self._cadran_ticket_send_btn.set_text(self._tr("cadran.support.send"))
        except Exception:
            pass
        if isinstance(result, dict) and result.get("ok") is True:
            number = result.get("ticket_number")
            try:
                self._cadran_ticket_subject.delete(0, "end")
                self._cadran_ticket_message.delete("1.0", "end")
            except Exception:
                pass
            if status is not None:
                try:
                    status.configure(
                        text=self._tr("cadran.support.sent", number=number),
                        text_color=pal["accent"],
                    )
                except Exception:
                    pass
            self._cadran_toast(self._tr("cadran.support.sent", number=number))
            refresher = getattr(self, "refresh_my_tickets", None)
            if callable(refresher):
                try:
                    refresher()
                except Exception:
                    pass
            gen = getattr(self, "_cadran_gen", 0)

            def back_home():
                if gen != getattr(self, "_cadran_gen", 0) or getattr(self, "_closed", False):
                    return
                if getattr(self, "_cadran_tab", "") == "support":
                    self._cadran_show_tab("activity", from_down=True)

            try:
                self.after(900, back_home)
            except Exception:
                pass
            return
        message = ""
        try:
            message = self._support_ticket_error_text(result)
        except Exception:
            message = self._tr("support.ticket.error.server_error")
        if status is not None:
            try:
                status.configure(text=message, text_color=pal["danger"])
            except Exception:
                pass

    # -- periodic sync ---------------------------------------------------
    def _cadran_tick(self, gen=None):
        if gen is not None and gen != getattr(self, "_cadran_gen", 0):
            return
        if getattr(self, "_closed", False):
            return
        try:
            self._cadran_update_activity()
        except Exception:
            pass
        if getattr(self, "_cadran_tab", None) == "farm" or getattr(
            self, "_farm_active", False
        ):
            try:
                self._cadran_refresh_farm()
            except Exception:
                pass
        if getattr(self, "_cadran_tab", None) == "support":
            rows = getattr(self, "_support_ticket_rows", []) or []
            try:
                signature = tuple(
                    (
                        row.get("ticket_number"),
                        row.get("status"),
                        row.get("description"),
                    )
                    for row in rows
                    if isinstance(row, dict)
                )
            except Exception:
                signature = None
            if signature != getattr(self, "_cadran_ticket_rows_sig", None):
                self._cadran_ticket_rows_sig = signature
                if getattr(self, "_cadran_tickets_loading", False) and rows:
                    self._cadran_tickets_loading = False
                self._cadran_refresh_tickets()
        if getattr(self, "_cadran_busy", False) or getattr(self, "_cadran_arch_anim", False):
            delay = 60
        elif getattr(self, "_cadran_tab", None) == "activity":
            delay = 180
        else:
            delay = 300
        try:
            self._cadran_tick_job = self.after(delay, lambda g=gen: self._cadran_tick(g))
        except Exception:
            self._cadran_tick_job = None
