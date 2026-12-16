"""Design B: the owner-approved layout and colours.

All screens use this one grid: a 64 px icon strip, a page padding of 24 px,
fixed-width cards and a 64 px language switch.  The values live here so the
UI, the tests and the support scripts read the same source.
"""

# Colours from the owner's design B board.
BG = "#eef1f4"
STRIP = "#16212b"
RAIL = STRIP
CARD = "#ffffff"
INK = "#16212b"
MUTED = "#5b6875"
SOFT = "#e2e8ee"
FIELD = "#f1f4f7"
ACCENT = "#1f7a6b"
ACCENT_PRESS = "#186355"
ACCENT_TEXT = "#ffffff"
ON_DARK = "#ffffff"
SUB_INK = "#3d4a57"
STRIP_MUTED = "#8fa0ad"
STRIP_ORANGE = "#f2a93b"
OVERLAY = "#4a5560"
DANGER = "#c84535"
OK = "#1f7a6b"

# Grid and spacing.
STRIP_WIDTH = 64
RAIL_WIDTH = STRIP_WIDTH
SIDEBAR_WIDTH = STRIP_WIDTH
STRIP_PADDING = 14
STRIP_GAP = 16
PAGE_PADDING = 24
PAGE_GAP = 16
CARD_RADIUS = 14
CARD_PADDING = 18
CARD_PADDING_LARGE = 20
CARD_GAP = 12
DIALOG_RADIUS = 16
BUTTON_RADIUS = 10
INPUT_RADIUS = 10
LOGIN_CARD_RADIUS = 16
LOGIN_CARD_WIDTH = 520
LOGIN_CARD_PADDING = 26
LOGIN_GAP = 14
UPDATE_CARD_WIDTH = 620
UPDATE_CARD_PADDING = 26
UPDATE_GAP = 12
UPDATE_LEFT_WIDTH = 600
UPDATE_RIGHT_WIDTH = 340
UPDATE_ROW_GAP = 16
UPDATE_STEP_ROW_WIDTH = 560
UPDATE_BAR_HEIGHT = 14

# Screen card widths.
CONSOLE_LEFT_WIDTH = 600
CONSOLE_RIGHT_WIDTH = 340
CONSOLE_GAP = 16
ACTIVITIES_ROW_WIDTH = 640
SETTINGS_CARD_WIDTH = 640
HISTORY_STAT_WIDTH = 200
HISTORY_CHART_WIDTH = 640
MULTI_CARD_WIDTH = 600
MULTI_ROW_WIDTH = 560
OWNER_CARD_WIDTH = 600
OWNER_ROW_WIDTH = 560

# Control widths.
LANGUAGE_SWITCH_WIDTH = 64
LANGUAGE_TOTAL_WIDTH = LANGUAGE_SWITCH_WIDTH
LANGUAGE_HALF_WIDTH = LANGUAGE_SWITCH_WIDTH // 2
QUESTION_BUTTON_WIDTH = 170
RHYTHM_BUTTON_WIDTH = 180
START_BUTTON_WIDTH = 240
STOP_BUTTON_WIDTH = 140
SAVE_BUTTON_WIDTH = 220
MULTI_BUTTON_WIDTH = 260
MULTI_ACTION_WIDTH = 170
UPDATE_LATER_WIDTH = 170
UPDATE_NOW_WIDTH = 260
OWNER_ACTION_WIDTH = 150

# Window sizing: wide enough for the 600 + 16 + 340 console grid.
WINDOW_WIDTH = 1120
WINDOW_HEIGHT = 760
WINDOW_MIN_WIDTH = 1080
WINDOW_MIN_HEIGHT = 620

# Icon strip glyphs and accessible names.
RAIL_ICONS = {
    "logo": "O",
    "console": "▣",
    "activities": "☰",
    "settings": "⚙",
    "history": "◷",
    "multi": "⧉",
    "update": "↻",
    "owner": "★",
}
RAIL_PAGES = ("console", "activities", "settings", "history", "multi", "update")
RAIL_LABEL_KEYS = {
    "console": "nav.console",
    "activities": "nav.activities",
    "settings": "nav.settings",
    "history": "nav.history",
    "multi": "nav.multi",
    "update": "nav.update",
    "owner": "nav.owner",
}

# Console right column and update popup labels.
STATUS_TITLE_KEY = "console.status"
LICENCE_TITLE_KEY = "console.licence"
HISTORY_CHART_DAYS = 14
HISTORY_CHART_BARS = 14
