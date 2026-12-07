import os
import sys
import asyncio
import json
import random
import re
import socket
import subprocess
import tempfile
import threading
import uuid
import base64
import hashlib
import time
import platform
import tkinter as tk
from tkinter import messagebox as tk_messagebox
from datetime import datetime, timezone
from urllib.parse import urlparse
import customtkinter as ctk
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright
from supabase import create_client, Client

CURRENT_VERSION = "3.4.8"
APP_NAME = "OrbitAutoPilot"
IS_MAC = platform.system() == "Darwin"
# "Consolas" only ships with Windows: Tk silently substitutes a proportional font on macOS.
MONOSPACE_FONT_FAMILY = "Menlo" if IS_MAC else "Consolas"


def emit(line=""):
    """Write a diagnostic line when a console is attached (a --windowed .app has none)."""
    stream = getattr(sys, "stdout", None)
    if stream is not None:
        stream.write(line + "\n")
        stream.flush()


def resolve_app_dir():
    """Directory of the executable when frozen, of this script when run from source."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.realpath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = resolve_app_dir()


def resolve_resource_path(filename):
    """Locate a read-only resource bundled with the app.

    PyInstaller 6 splits a macOS .app into Contents/Frameworks (sys._MEIPASS) and
    Contents/Resources (where --add-data files land), so both are checked before
    falling back to the executable/script directory used when running from source.
    """
    search_dirs = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        search_dirs.append(meipass)
        search_dirs.append(os.path.join(os.path.dirname(meipass), "Resources"))
    search_dirs.append(APP_DIR)
    search_dirs.append(os.path.join(os.path.dirname(APP_DIR), "Resources"))

    for directory in search_dirs:
        candidate = os.path.join(directory, filename)
        if os.path.isfile(candidate):
            return candidate
    return None


def candidate_data_dirs():
    """Writable locations for the keystore and the browser profile, best first."""
    if not IS_MAC:
        return [APP_DIR]
    home = os.path.expanduser("~")
    return [
        os.path.join(home, "Library", "Application Support", APP_NAME),
        os.path.join(home, "Library", "Preferences", APP_NAME),
        os.path.join(home, ".orbitautopilot"),
        os.path.join(tempfile.gettempdir(), APP_NAME),
    ]


def pick_writable_dir(candidates):
    """First candidate that can really be created and written to.

    A macOS app can run translocated from a read-only DMG mount, so a path
    existing is not enough: the directory has to accept a write.
    """
    for path in candidates:
        if not path:
            continue
        try:
            os.makedirs(path, mode=0o700, exist_ok=True)
            probe_path = os.path.join(path, ".write_probe")
            with open(probe_path, "w", encoding="utf-8") as probe:
                probe.write("ok")
            os.remove(probe_path)
        except OSError:
            continue
        return path
    return None


def restrict_permissions(path, mode):
    """Best-effort owner-only hardening for paths holding credentials or cookies."""
    if os.name != "posix" or not path:
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def initialise_data_dir():
    if not IS_MAC:
        return APP_DIR
    chosen = pick_writable_dir(candidate_data_dirs())
    if chosen is None:
        chosen = tempfile.mkdtemp(prefix=f"{APP_NAME}-")
    restrict_permissions(chosen, 0o700)
    return chosen


DATA_DIR = initialise_data_dir()

KEYSTORE_PATH = os.path.join(DATA_DIR, "ge_keystore.json")
PROFILE_DIR = os.path.join(DATA_DIR, "bot_browser_profile")


def read_macos_platform_uuid():
    """Stable hardware identifier from the macOS I/O registry."""
    if not IS_MAC:
        return None
    try:
        completed = subprocess.run(
            ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', completed.stdout or "")
    return match.group(1) if match else None


def compute_hwid():
    """Machine fingerprint used for licence locking.

    uuid.getnode() silently falls back to a random value (flagged by the
    multicast bit) when no MAC address can be read, which happens on Macs that
    only have Wi-Fi active or run inside a VM. That value changes on every
    reboot, so the licence looked bound to another machine; fall back to the
    platform UUID instead, which is stable.
    """
    node = uuid.getnode()
    if not IS_MAC:
        return str(node)
    if not (node & (1 << 40)):
        return str(node)
    platform_uuid = read_macos_platform_uuid()
    if platform_uuid:
        return "mac-" + hashlib.sha256(platform_uuid.encode("utf-8")).hexdigest()[:16]
    return str(node)


HWID_RAW = compute_hwid()

# =====================================================================
# SECURITY & ENCRYPTION PROTOCOLS (SELF-HEALING KEYSTORE)
# =====================================================================
def secure_encrypt(data_str):
    if not data_str:
        return ""
    encoded = ''.join(chr(ord(c) ^ ord(HWID_RAW[i % len(HWID_RAW)])) for i, c in enumerate(data_str))
    return base64.b64encode(encoded.encode('utf-8')).decode('utf-8')


def secure_decrypt(b64_str):
    if not b64_str:
        return ""
    try:
        decoded = base64.b64decode(b64_str.encode('utf-8')).decode('utf-8')
        return ''.join(chr(ord(c) ^ ord(HWID_RAW[i % len(HWID_RAW)])) for i, c in enumerate(decoded))
    except Exception:
        return ""


def load_keystore():
    if os.path.exists(KEYSTORE_PATH):
        try:
            with open(KEYSTORE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                u_dec = secure_decrypt(data.get("u", "")).strip()
                k_dec = secure_decrypt(data.get("k", "")).strip()
                if not u_dec or not k_dec:
                    raise ValueError("Corrupted or empty keystore fields")
                return u_dec, k_dec
        except Exception:
            try:
                os.remove(KEYSTORE_PATH)
            except Exception:
                pass
            return "", ""
    return "", ""


def save_keystore(username, license_key):
    """Persist credentials atomically so a crash cannot leave a truncated file."""
    tmp_path = f"{KEYSTORE_PATH}.tmp"
    try:
        os.makedirs(os.path.dirname(KEYSTORE_PATH), exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump({
                "u": secure_encrypt(username.strip()),
                "k": secure_encrypt(license_key.strip())
            }, f)
            f.flush()
            os.fsync(f.fileno())
        restrict_permissions(tmp_path, 0o600)
        os.replace(tmp_path, KEYSTORE_PATH)
        return True
    except OSError:
        return False
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# =====================================================================
# BROWSER ENGINE HELPERS
# =====================================================================
def _process_is_alive(pid):
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _singleton_lock_owner(path):
    """Chromium stores `<hostname>-<pid>` as the SingletonLock symlink target."""
    try:
        target = os.readlink(path)
    except OSError:
        return None
    host, separator, pid_text = target.rpartition("-")
    if not separator:
        return None
    try:
        return host, int(pid_text)
    except ValueError:
        return None


def clear_singleton_locks(profile_dir):
    """Remove Chromium profile locks left behind by an earlier crash.

    On macOS and Linux Chrome writes SingletonLock/SingletonCookie/SingletonSocket
    as symlinks. os.path.exists() follows them, so the dangling link left by a
    crash was invisible and Chrome refused to reuse the profile. A lock owned by
    a live process on this host is kept so a running session is never corrupted.
    """
    removed = []
    hostname = socket.gethostname()
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
        path = os.path.join(profile_dir, name)
        if not os.path.lexists(path):
            continue
        owner = _singleton_lock_owner(path)
        if owner and owner[0] == hostname and _process_is_alive(owner[1]):
            continue
        try:
            os.unlink(path)
        except OSError:
            continue
        removed.append(name)
    return removed


def playwright_driver_command():
    """argv prefix that runs Playwright's CLI, including inside a frozen bundle."""
    try:
        from playwright._impl._driver import compute_driver_executable
    except ImportError:
        return None
    try:
        driver = compute_driver_executable()
    except (OSError, ValueError, RuntimeError):
        return None
    if isinstance(driver, (tuple, list)):
        argv = [str(part) for part in driver if part]
    else:
        argv = [str(driver)] if driver else []
    if argv and os.name == "posix" and os.path.isfile(argv[0]) and not os.access(argv[0], os.X_OK):
        # PyInstaller ships the driver's node binary as package data and does not
        # always keep its executable bit inside the .app bundle.
        try:
            os.chmod(argv[0], 0o755)
        except OSError:
            return None
    return argv or None


def install_playwright_chromium(log_callback, timeout=900):
    """One-time Chromium download for Macs without Google Chrome installed."""
    argv = playwright_driver_command()
    if not argv:
        log_callback("[WARNING] Playwright CLI introuvable. Installe Google Chrome, "
                     "ou lance: python -m playwright install chromium")
        return False
    log_callback("[SYSTEM] Moteur Chromium absent — téléchargement automatique (une seule fois)...")
    try:
        completed = subprocess.run(
            argv + ["install", "chromium"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log_callback(f"[WARNING] Téléchargement Chromium impossible: {exc}")
        return False
    if completed.returncode != 0:
        lines = (completed.stderr or completed.stdout or "").strip().splitlines()
        details = " | ".join(lines[-2:]) if lines else f"code {completed.returncode}"
        log_callback(f"[WARNING] Téléchargement Chromium échoué: {details}")
        return False
    log_callback("[SYSTEM] Chromium installé.")
    return True


# =====================================================================
# GLOBAL CONFIGURATION
# =====================================================================
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")


# =====================================================================
# PLAYWRIGHT ENGINE CONTROLLER
# =====================================================================
class BotController:
    def __init__(self, log_callback, status_callback, progress_callback, telemetry_callback):
        self.log = log_callback
        self.set_status = status_callback
        self.set_progress = progress_callback
        self.update_telemetry = telemetry_callback

        self.current_props = None
        self.current_url = ""
        self.browser_ready = False
        self.running = False
        self.shutdown_requested = False

        self.target_activities = 5
        self.target_accuracy = 85
        self.time_per_activity_mins = 15
        self.authorized_email = ""
        self.auto_chain = True

        self.loop = None
        self.page = None
        self.context = None
        self.browser = None

    async def handle_response(self, response):
        content_type = response.headers.get("content-type", "").lower()
        if "json" in content_type:
            try:
                url = response.url
                if "/activity/" in url and "/content/" in url:
                    data = await response.json()
                    if "props" in data:
                        self.current_props = data["props"]
                        self.current_url = url
                        q_num = self.current_props.get("activityPagination", {}).get("meta", {}).get("current_question_number", 0)
                        part_id = self.current_props.get("examPart", {}).get("data", {}).get("id")
                        self.log(f"[SYNC] Slide ID: {part_id} | Question {q_num}")
            except Exception:
                pass

    async def extract_initial_props(self):
        try:
            live_props = await self.page.evaluate(
                """() => {
                    const app = document.getElementById('app');
                    if (app && app.__vue_app__) {
                        const pageProps = app.__vue_app__.config?.globalProperties?.$page?.props;
                        if (pageProps) return JSON.parse(JSON.stringify(pageProps));
                    }
                    if (app && app.dataset && app.dataset.page) {
                        return JSON.parse(app.dataset.page).props || null;
                    }
                    return null;
                }"""
            )
            if live_props and ("examPart" in live_props or "examQuestions" in live_props):
                return live_props
        except Exception:
            pass

        try:
            raw_html = await self.page.content()
            soup = BeautifulSoup(raw_html, "html.parser")
            app_div = soup.find(id="app")
            if app_div and app_div.get("data-page"):
                return json.loads(app_div["data-page"]).get("props", {})
        except Exception:
            pass
        return None

    async def scroll_page_down(self):
        await self.page.evaluate(
            """() => {
                window.scrollBy({ top: 550, behavior: 'instant' });
                const scrollables = Array.from(document.querySelectorAll('#app div, #app main, #app section')).filter(el => {
                    const style = window.getComputedStyle(el);
                    return (style.overflowY === 'auto' || style.overflowY === 'scroll') && el.scrollHeight > el.clientHeight;
                });
                for (const el of scrollables) {
                    el.scrollTop = el.scrollHeight;
                }
            }"""
        )
        await asyncio.sleep(0.2)

    async def real_click_button_or_link(self, text_list, allow_links=False):
        selector_prefix = "button, a, [role='button']" if allow_links else "button"
        for attempt in range(2):
            for text in text_list:
                for tag in selector_prefix.split(", "):
                    loc = self.page.locator(f"{tag}:has-text('{text}')")
                    count = await loc.count()
                    for i in range(count):
                        el = loc.nth(i)
                        if await el.is_visible() and await el.is_enabled():
                            await el.evaluate("node => node.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' })")
                            await asyncio.sleep(0.2)
                            box = await el.bounding_box()
                            self.log(f"   [CLICK] '{text}'")
                            if box and 0 <= box["y"] <= 800:
                                await self.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                            else:
                                await el.click(force=True)
                            return text
            if attempt == 0:
                await self.scroll_page_down()
        return None

    async def wait_for_slide_change(self, old_part_id, timeout=6.5):
        elapsed = 0.0
        step = 0.3
        while elapsed < timeout:
            await asyncio.sleep(step)
            elapsed += step
            if "/result" in self.page.url:
                return True
            live = await self.extract_initial_props()
            if live and "examPart" in live:
                self.current_props = live
            new_id = self.current_props.get("examPart", {}).get("data", {}).get("id") if self.current_props else None
            if new_id and new_id != old_part_id:
                await asyncio.sleep(0.8)
                return True
        return False

    @staticmethod
    def clean_text(val):
        if not val:
            return ""
        text = re.sub(r"<[^>]+>", "", str(val))
        text = text.replace("’", "'").replace("‘", "'").replace("\u00a0", " ")
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def is_right_flag(a):
        val = a.get("is_right_answer")
        return val is True or val == 1 or str(val).lower() == "true"

    @staticmethod
    def extract_image_slug(ans_dict):
        raw_sources = []
        for key in ["name", "value", "content", "label"]:
            val = str(ans_dict.get(key) or "")
            match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', val, re.IGNORECASE)
            if match:
                raw_sources.append(match.group(1))

        for key in ["image", "media", "illustration", "picture", "file", "url", "src"]:
            item = ans_dict.get(key)
            if isinstance(item, str) and item:
                raw_sources.append(item)
            elif isinstance(item, dict):
                for subkey in ["url", "src", "path", "original_url", "file_name", "name"]:
                    if isinstance(item.get(subkey), str) and item.get(subkey):
                        raw_sources.append(item[subkey])
                if isinstance(item.get("data"), dict):
                    for subkey in ["url", "src", "path", "file_name"]:
                        if isinstance(item["data"].get(subkey), str):
                            raw_sources.append(item["data"][subkey])

        for src in raw_sources:
            parsed_path = urlparse(src).path
            filename = parsed_path.split("/")[-1]
            if filename:
                return filename
        return None

    def extract_answer_objects(self, q, sabotage=False):
        answers = q.get("exam_answers", [])
        if not answers:
            direct = self.clean_text(q.get("answer") or q.get("solution") or q.get("right_answer"))
            if sabotage and direct:
                direct = direct + "x"
            return [{"text": direct, "id": None, "index": 0, "img_slug": None}] if direct else []

        indexed = []
        for idx, a in enumerate(answers):
            raw_text = a.get("name") or a.get("value") or a.get("content") or a.get("label") or ""
            indexed.append({
                "raw": a,
                "index": idx,
                "id": a.get("id"),
                "text": self.clean_text(raw_text),
                "img_slug": self.extract_image_slug(a),
                "is_right": self.is_right_flag(a),
                "order": a.get("order") if a.get("order") is not None else a.get("position")
            })

        if any(item["order"] is not None for item in indexed):
            sorted_ans = sorted(indexed, key=lambda x: x["order"] if x["order"] is not None else 999)
            if any(item["is_right"] for item in sorted_ans):
                sorted_ans = [item for item in sorted_ans if item["is_right"]]
            if sabotage and len(sorted_ans) >= 2:
                return list(reversed(sorted_ans))
            return sorted_ans

        right = [item for item in indexed if item["is_right"]]
        wrong = [item for item in indexed if not item["is_right"]]

        if sabotage:
            if wrong:
                return [random.choice(wrong)]
            elif len(right) == 1 and right[0]["text"]:
                mutated = dict(right[0])
                if " " in mutated["text"]:
                    words = mutated["text"].split()
                    words.reverse()
                    mutated["text"] = " ".join(words)
                else:
                    mutated["text"] = mutated["text"] + "s"
                return [mutated]

        if right:
            return right
        if sabotage and len(indexed) >= 2:
            return list(reversed(indexed))
        return indexed

    async def real_click_word_on_screen(self, target_text):
        if not target_text:
            return False

        for attempt in range(2):
            coords = await self.page.evaluate(
                """(word) => {
                    const norm = s => (s || '').replace(/[’‘]/g, "'").replace(/\\u00a0/g, ' ').replace(/\\s+/g, ' ').trim();
                    const target = norm(word);
                    const targetLower = target.toLowerCase();
                    const all = Array.from(document.querySelectorAll('#app *'));
                    const matches = [];

                    for (const el of all) {
                        if (el.dataset.botUsed === 'true') continue;
                        if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) continue;

                        const btnParent = el.closest('button, [role="button"], label');
                        if (btnParent) {
                            if (btnParent.dataset.botUsed === 'true') continue;
                            if (btnParent.disabled || btnParent.getAttribute('aria-disabled') === 'true') continue;
                            const cls = btnParent.className || '';
                            if (typeof cls === 'string' && (cls.includes('disabled') || cls.includes('opacity-50') || cls.includes('pointer-events-none'))) continue;
                        }

                        const rect = el.getBoundingClientRect();
                        if (rect.width < 5 || rect.height < 5) continue;
                        const style = window.getComputedStyle(el);
                        if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) < 0.2) continue;

                        const text = norm(el.innerText || el.textContent || '');
                        if (text === target || text.toLowerCase() === targetLower) {
                            matches.push({ el, btnParent, area: rect.width * rect.height, y: rect.top, exactCase: text === target });
                        }
                    }

                    if (matches.length === 0) return null;
                    matches.sort((a, b) => {
                        if (a.exactCase !== b.exactCase) return a.exactCase ? -1 : 1;
                        if (Math.abs(a.area - b.area) > 50) return a.area - b.area;
                        return b.y - a.y;
                    });

                    const best = matches[0];
                    const clickTarget = best.btnParent || best.el;
                    best.el.dataset.botUsed = 'true';
                    if (best.btnParent) best.btnParent.dataset.botUsed = 'true';

                    clickTarget.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                    const finalRect = best.el.getBoundingClientRect();
                    return { x: finalRect.left + finalRect.width / 2, y: finalRect.top + finalRect.height / 2 };
                }""",
                target_text
            )

            if coords:
                await asyncio.sleep(0.15)
                self.log(f"   [CLICK WORD] '{target_text}'")
                await self.page.mouse.move(coords["x"], coords["y"])
                await asyncio.sleep(0.06)
                await self.page.mouse.down()
                await asyncio.sleep(0.06)
                await self.page.mouse.up()
                await asyncio.sleep(0.42)
                return True

            if attempt == 0:
                try:
                    await self.page.evaluate("() => document.querySelectorAll('[data-bot-used]').forEach(el => delete el.dataset.botUsed)")
                except Exception:
                    pass

        return False

    async def click_image_or_indexed_option(self, ans_obj, total_options, q_idx=0):
        coords = await self.page.evaluate(
            """({ ansId, imgSlug, optionIndex, totalOptions, qIdx }) => {
                let targetEl = null;
                if (ansId) {
                    const idStr = String(ansId);
                    targetEl = document.querySelector(`input[value="${idStr}"], [data-id="${idStr}"], [id$="-${idStr}"], [id="${idStr}"], label[for*="${idStr}"]`);
                    if (targetEl) targetEl = targetEl.closest('label, button, [role="button"]') || targetEl;
                }
                if (!targetEl && imgSlug) {
                    const allNodes = Array.from(document.querySelectorAll('#app *'));
                    const matchedNode = allNodes.find(el => {
                        if (el.tagName === 'IMG' && (el.src || '').includes(imgSlug)) return true;
                        const style = window.getComputedStyle(el);
                        if (style.backgroundImage !== 'none' && style.backgroundImage.includes(imgSlug)) return true;
                        return false;
                    });
                    if (matchedNode) targetEl = matchedNode.closest('label, button, [role="button"], .cursor-pointer') || matchedNode;
                }
                if (!targetEl && optionIndex !== null && optionIndex !== undefined) {
                    const allLabels = Array.from(document.querySelectorAll('#app label')).filter(el => {
                        const r = el.getBoundingClientRect();
                        return r.width > 15 && r.height > 15;
                    });
                    if (allLabels.length >= totalOptions && totalOptions > 0) {
                        const idx = (qIdx * totalOptions) + optionIndex;
                        targetEl = allLabels[idx] || allLabels[optionIndex];
                    } else {
                        const imgCards = Array.from(document.querySelectorAll('#app button:has(img), #app [role="button"]:has(img), #app .cursor-pointer:has(img)')).filter(el => {
                            const r = el.getBoundingClientRect();
                            return r.width > 30 && r.height > 30;
                        });
                        if (imgCards.length >= totalOptions && totalOptions > 0) targetEl = imgCards[optionIndex];
                    }
                }
                if (!targetEl) return null;
                targetEl.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                const rect = targetEl.getBoundingClientRect();
                return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
            }""",
            {"ansId": ans_obj.get("id"), "imgSlug": ans_obj.get("img_slug"), "optionIndex": ans_obj.get("index"), "totalOptions": total_options, "qIdx": q_idx}
        )

        if coords:
            await asyncio.sleep(0.15)
            self.log(f"   [IMAGE/OPTION CLICK] Option #{ans_obj.get('index', 0) + 1}")
            await self.page.mouse.click(coords["x"], coords["y"])
            await asyncio.sleep(0.45)
            return True
        return False

    async def try_open_blank_slot(self, q_idx=0):
        slot_coords = await self.page.evaluate(
            """(idx) => {
                const selectors = ['[role="combobox"]', '[aria-haspopup="listbox"]', '[aria-haspopup="true"]', '.vs__dropdown-toggle', '.multiselect', 'button:has(svg)'];
                const candidates = Array.from(document.querySelectorAll(selectors.join(','))).filter(el => {
                    const r = el.getBoundingClientRect();
                    const t = (el.innerText || '').trim();
                    if (['Valider', 'Suivant', 'Terminer', 'Continuer'].some(w => t.includes(w))) return false;
                    return r.width > 20 && r.height > 15;
                });
                if (candidates.length === 0) return null;
                const target = candidates[idx] || candidates[0];
                target.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                const r = target.getBoundingClientRect();
                return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
            }""",
            q_idx
        )
        if slot_coords:
            await asyncio.sleep(0.15)
            await self.page.mouse.click(slot_coords["x"], slot_coords["y"])
            await asyncio.sleep(0.4)
            return True
        return False

    async def try_type_into_input(self, ans_text, q_idx=0):
        inputs = self.page.locator("input:not([type='hidden']):not([type='checkbox']):not([type='radio']):not([type='submit']):not([type='button']):visible, textarea:visible, [contenteditable='true']:visible")
        count = await inputs.count()
        if count == 0:
            return False

        target_input = None
        for i in range(count):
            candidate = inputs.nth(i)
            try:
                val = await candidate.input_value()
            except Exception:
                val = await candidate.inner_text()
            if not val.strip():
                target_input = candidate
                break

        if target_input is None:
            target_input = inputs.nth(q_idx) if count > q_idx else inputs.first
        await target_input.evaluate("el => el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' })")
        await asyncio.sleep(0.15)
        box = await target_input.bounding_box()
        if not box:
            return False

        self.log(f"   [KEYBOARD TYPE] -> '{ans_text}'")
        await self.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        await asyncio.sleep(0.15)
        select_all_shortcut = "Meta+A" if IS_MAC else "Control+A"
        await self.page.keyboard.press(select_all_shortcut)
        await self.page.keyboard.press("Backspace")
        await self.page.keyboard.type(ans_text, delay=28)
        await asyncio.sleep(0.15)
        await self.page.keyboard.press("Tab")
        await asyncio.sleep(0.35)
        return True

    async def try_native_select(self, ans_text, q_idx=0):
        selects = self.page.locator("select:visible")
        count = await selects.count()
        if count == 0:
            return False
        target_select = selects.nth(q_idx) if count > q_idx else selects.first
        await target_select.evaluate("el => el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' })")
        await asyncio.sleep(0.15)
        try:
            await target_select.select_option(label=ans_text)
            await asyncio.sleep(0.35)
            return True
        except Exception:
            return False

    async def solve_question(self, q, q_idx=0, sabotage=False):
        q_type = (q.get("exam_question_type_code") or "").upper()
        total_options = len(q.get("exam_answers", []))
        ans_objects = self.extract_answer_objects(q, sabotage=sabotage)
        mode_tag = "SABOTAGE (Intentional Error)" if sabotage else "ACCURATE"
        summary = [a["text"] or f"Image#{a['index']+1}" for a in ans_objects]
        self.log(f"[Q#{q_idx + 1} | {mode_tag}] {q_type} -> {summary}")

        if not ans_objects:
            return False
        if await self.page.locator("select:visible").count() > 0:
            for ans in ans_objects:
                if ans["text"]:
                    await self.try_native_select(ans["text"], q_idx)
            return True

        visible_text_inputs = await self.page.locator("input:not([type='hidden']):not([type='checkbox']):not([type='radio']):not([type='submit']):not([type='button']):visible, textarea:visible, [contenteditable='true']:visible").count()
        if visible_text_inputs > 0:
            for ans in ans_objects:
                if ans["text"]:
                    await self.try_type_into_input(ans["text"], q_idx)
            return True

        clicked_all = True
        for ans in ans_objects:
            ans_text = ans["text"]
            ok = False
            if ans_text:
                ok = await self.real_click_word_on_screen(ans_text)
                if not ok and len(ans_objects) == 1:
                    if await self.try_open_blank_slot(q_idx):
                        ok = await self.real_click_word_on_screen(ans_text)
                if not ok and " " in ans_text:
                    words = ans_text.split()
                    if sabotage and len(words) >= 2:
                        words = list(reversed(words))
                    split_ok = True
                    for w in words:
                        w_ok = await self.real_click_word_on_screen(w)
                        if not w_ok:
                            w_clean = w.strip(".,!?;:")
                            if w_clean and w_clean != w:
                                w_ok = await self.real_click_word_on_screen(w_clean)
                        if not w_ok:
                            split_ok = False
                    ok = split_ok
            if not ok:
                ok = await self.click_image_or_indexed_option(ans, total_options, q_idx)
            if not ok:
                clicked_all = False
        return clicked_all

    def build_sabotage_set(self, total_slides=10):
        exact_wrong = total_slides * (1.0 - (self.target_accuracy / 100.0))
        base_wrong = int(exact_wrong)
        remainder = exact_wrong - base_wrong
        num_wrong = base_wrong + (1 if random.random() < remainder else 0)
        num_wrong = max(0, min(total_slides, num_wrong))
        slides = list(range(1, total_slides + 1))
        sabotage_slides = set(random.sample(slides, num_wrong))
        self.log(f"[ACCURACY PLAN] Target: {self.target_accuracy}% -> Will intentionally miss {num_wrong}/{total_slides} slide(s).")
        return sabotage_slides

    async def _launch_browser_context(self, p, browser_args, allow_install=True):
        profile_suffix = "_mac" if IS_MAC else "_win"
        active_profile_dir = PROFILE_DIR + profile_suffix
        try:
            os.makedirs(active_profile_dir, mode=0o700, exist_ok=True)
        except OSError:
            active_profile_dir = tempfile.mkdtemp(prefix=f"orbit_browser_profile{profile_suffix}-")
        restrict_permissions(active_profile_dir, 0o700)

        removed_locks = clear_singleton_locks(active_profile_dir)
        if removed_locks:
            self.log(f"[SYSTEM] Cleared stale browser lock(s): {', '.join(removed_locks)}")

        if IS_MAC:
            launch_plan = [
                ("Google Chrome (macOS Persistent)", {"user_data_dir": active_profile_dir, "channel": "chrome", "headless": False, "viewport": {"width": 1280, "height": 800}, "args": browser_args, "timeout": 12000}, True),
                ("Playwright Chromium (macOS Persistent)", {"user_data_dir": active_profile_dir, "headless": False, "viewport": {"width": 1280, "height": 800}, "args": browser_args, "timeout": 12000}, True),
                ("Playwright Chromium (macOS Clean)", {"headless": False, "args": browser_args, "timeout": 15000}, False),
            ]
        else:
            launch_plan = [
                ("Microsoft Edge (Persistent Profile)", {"user_data_dir": active_profile_dir, "channel": "msedge", "headless": False, "viewport": {"width": 1280, "height": 800}, "args": browser_args, "timeout": 12000}, True),
                ("Microsoft Edge (Clean Instance)", {"channel": "msedge", "headless": False, "args": browser_args, "timeout": 15000}, False),
                ("Google Chrome (Persistent Profile)", {"user_data_dir": active_profile_dir, "channel": "chrome", "headless": False, "viewport": {"width": 1280, "height": 800}, "args": browser_args, "timeout": 12000}, True),
                ("Playwright Chromium (Clean Instance)", {"headless": False, "args": browser_args, "timeout": 15000}, False),
            ]

        missing_engine = False
        for label, opts, is_persistent in launch_plan:
            try:
                self.log(f"[SYSTEM] Launching {label}...")
                if is_persistent:
                    ctx = await p.chromium.launch_persistent_context(**opts)
                    return ctx, None
                else:
                    launch_opts = {k: v for k, v in opts.items() if k != "viewport"}
                    br = await p.chromium.launch(**launch_opts)
                    ctx = await br.new_context(viewport={"width": 1280, "height": 800})
                    return ctx, br
            except Exception as err:
                message = str(err)
                if "Executable doesn't exist" in message or "playwright install" in message:
                    missing_engine = True
                first_line = message.strip().splitlines()[0] if message.strip() else err.__class__.__name__
                self.log(f"[WARNING] {label} unavailable: {first_line[:160]}")

        if missing_engine and allow_install:
            if await asyncio.to_thread(install_playwright_chromium, self.log):
                return await self._launch_browser_context(p, browser_args, allow_install=False)

        self.log("[FATAL] Aucun navigateur compatible. Installe Google Chrome, "
                 "ou lance: python -m playwright install chromium")
        return None, None

    async def main_loop(self):
        try:
            await self._run_engine()
        except Exception as exc:
            self.log(f"[FATAL] Engine stopped unexpectedly: {exc}")
            self.set_status("Error: engine stopped — see logs.")
        finally:
            self.update_telemetry("ENG", False)

    async def _run_engine(self):
        async with async_playwright() as p:
            self.log("[SYSTEM] Preparing Browser environment...")

            browser_args = [
                "--disable-background-timer-throttling",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions"
            ]

            self.context, self.browser = await self._launch_browser_context(p, browser_args)
            if not self.context:
                self.log("[FATAL] No compatible browser could be launched.")
                self.set_status("Error: Browser failed to launch. See logs.")
                return

            self.update_telemetry("ENG", True)

            self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
            self.page.on("response", self.handle_response)

            self.log("[SYSTEM] Navigating to GlobalExam login...")
            try:
                await self.page.goto("https://auth.global-exam.com/login", wait_until="domcontentloaded", timeout=20000)
            except Exception as nav_err:
                self.log(f"[WARNING] Initial page load slow, continuing anyway: {nav_err}")

            self.browser_ready = True

            self.set_status("En attente de connexion manuelle...")
            self.log(f"\n[ATTENTION] Connecte-toi MANUELLEMENT avec le compte : {self.authorized_email}")
            self.log("Ouvre ta première activité, ferme les pop-ups, puis clique sur 'START BOT'.\n")

            while not self.shutdown_requested:
                if not self.running:
                    await asyncio.sleep(0.4)
                    continue

                completed_activities = 0
                target_total = self.target_activities
                self.set_progress(0.0, f"Activity 0 / {target_total}")

                self.current_props = await self.extract_initial_props()
                if not self.current_props or "examPart" not in self.current_props:
                    self.log("[SYNC] Reloading page to capture Inertia state...")
                    try:
                        await self.page.reload(wait_until="domcontentloaded", timeout=15000)
                    except Exception:
                        pass
                    await asyncio.sleep(2.0)
                    self.current_props = await self.extract_initial_props()

                last_solved_part_id = None
                slide_counter = 0

                total_q = self.current_props.get("activityPagination", {}).get("meta", {}).get("total", 10) if self.current_props else 10
                if not isinstance(total_q, int) or total_q <= 0:
                    total_q = 10
                sabotage_slides = self.build_sabotage_set(total_q)

                while self.running and completed_activities < target_total:
                    await asyncio.sleep(1.3)

                    if "/result" in self.page.url:
                        completed_activities += 1
                        prog = completed_activities / max(1, target_total)
                        self.set_progress(prog, f"Activity {completed_activities} / {target_total}")
                        self.log(f"\n[COMPLETED] Activity {completed_activities}/{target_total} finished!")

                        if completed_activities >= target_total:
                            self.log("[BATCH DONE] All requested activities completed!")
                            self.set_status(f"Completed {completed_activities}/{target_total} Activities!")
                            self.running = False
                            break

                        self.log("[NEXT ACTIVITY] Checking for module transition...")
                        await asyncio.sleep(2.0)

                        await self.real_click_button_or_link(["Plus tard"])
                        await asyncio.sleep(1.0)

                        if not self.auto_chain:
                            self.log("[PAUSE] Auto-chain is OFF. Bot paused.")
                            self.set_status("Paused — Click START BOT for next activity")
                            self.running = False
                            continue

                        next_act_btn = await self.real_click_button_or_link([
                            "Module suivant",
                            "Terminer le module",
                            "Retour aux modules",
                            "Aller au module suivant",
                            "Passer à la suite",
                            "Activité suivante",
                            "Exercice suivant",
                            "Prochaine activité",
                            "Suivant",
                            "Continuer",
                            "Next activity",
                            "Next"
                        ], allow_links=True)

                        if next_act_btn:
                            for _ in range(25):
                                await asyncio.sleep(0.5)
                                if "/result" not in self.page.url and "/activity/" in self.page.url:
                                    break
                            await asyncio.sleep(1.5)
                            self.current_props = await self.extract_initial_props()
                            last_solved_part_id = None
                            slide_counter = 0

                            total_q = self.current_props.get("activityPagination", {}).get("meta", {}).get("total", 10) if self.current_props else 10
                            if not isinstance(total_q, int) or total_q <= 0:
                                total_q = 10
                            sabotage_slides = self.build_sabotage_set(total_q)
                        else:
                            self.log("[!] Could not find transition button. Pausing.")
                            self.running = False
                        continue

                    live_props = await self.extract_initial_props()
                    if live_props and "examPart" in live_props:
                        self.current_props = live_props
                    if not self.current_props:
                        continue

                    exam_part = self.current_props.get("examPart", {}).get("data", {})
                    part_id = exam_part.get("id")
                    is_scorable = exam_part.get("is_scorable", False)
                    questions = self.current_props.get("examQuestions", {}).get("data", [])

                    if "/correction" in self.current_url or "/correction" in self.page.url:
                        clicked = await self.real_click_button_or_link(["Suivant", "Terminer", "Voir mes résultats", "Continuer"])
                        if clicked:
                            await self.wait_for_slide_change(part_id, timeout=6.0)
                        continue

                    if not is_scorable and len(questions) == 0:
                        self.log(f"[INTRO SLIDE] Advancing past intro ({part_id})...")
                        clicked = await self.real_click_button_or_link(["Suivant", "Continuer", "Commencer", "Démarrer"])
                        if clicked:
                            await self.wait_for_slide_change(part_id, timeout=6.0)
                        continue

                    if len(questions) > 0:
                        q_num = self.current_props.get("activityPagination", {}).get("meta", {}).get("current_question_number", slide_counter)
                        current_slide_key = f"{part_id}_Q{q_num}"

                        if current_slide_key != last_solved_part_id:
                            slide_counter += 1

                            meta_total = self.current_props.get("activityPagination", {}).get("meta", {}).get("total")
                            if isinstance(meta_total, int) and meta_total > 0 and meta_total != total_q:
                                total_q = meta_total
                                sabotage_slides = self.build_sabotage_set(total_q)

                            self.set_status(f"Activity {completed_activities + 1}/{target_total} — Solving Slide #{q_num}/{total_q}")

                            try:
                                await self.page.evaluate("() => document.querySelectorAll('[data-bot-used]').forEach(el => delete el.dataset.botUsed)")
                            except Exception:
                                pass

                            should_sabotage = (q_num in sabotage_slides) or (slide_counter in sabotage_slides)
                            all_handled = True
                            for q_idx, q in enumerate(questions):
                                sab_this = should_sabotage and (q_idx == 0)
                                ok = await self.solve_question(q, q_idx, sabotage=sab_this)
                                if not ok:
                                    all_handled = False

                            last_solved_part_id = current_slide_key

                            target_delay_per_slide = (self.time_per_activity_mins * 60) / float(total_q)
                            actual_sleep = max(1.2, target_delay_per_slide - 10)

                            self.log(f"[PACING] Q#{q_num}/{total_q} solved. Waiting {int(actual_sleep)}s before validation...")
                            await asyncio.sleep(actual_sleep)

                            if all_handled:
                                val_clicked = await self.real_click_button_or_link(["Valider"])
                                if val_clicked:
                                    await asyncio.sleep(1.8)
                                next_clicked = await self.real_click_button_or_link(["Suivant", "Terminer", "Voir mes résultats", "Continuer"])
                                if next_clicked:
                                    await self.wait_for_slide_change(part_id, timeout=7.0)

            try:
                if self.context:
                    await self.context.close()
                if self.browser:
                    await self.browser.close()
            except Exception as exc:
                emit(f"[!] Browser shutdown error: {exc}")


def fit_window_size(width, height, screen_width, screen_height, top_margin=28, bottom_margin=90):
    """Keep the window inside the usable screen area (1280x800 MacBook displays)."""
    max_width = max(320, int(screen_width) - 40)
    max_height = max(420, int(screen_height) - top_margin - bottom_margin)
    return min(int(width), max_width), min(int(height), max_height)


def schedule_ui(widget, callback, *args):
    """Run callback on the Tk thread, tolerating a window that is already gone.

    The browser engine and the heartbeat run in daemon threads and keep notifying
    the UI while the window closes, which raised TclError / "main thread is not in
    main loop" tracebacks on macOS.
    """
    if getattr(widget, "_closed", False):
        return

    def runner():
        if getattr(widget, "_closed", False):
            return
        callback(*args)

    try:
        widget.after(0, runner)
    except (tk.TclError, RuntimeError):
        pass


class AuthError(Exception):
    """Licence verification failure; the message is shown to the user as-is."""


def parse_expiry(value):
    """Parse a Supabase timestamp into an aware UTC datetime, or None."""
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def authenticate_license(client, username, password, license_key, hwid):
    """Validate credentials against Supabase; raise AuthError on failure.

    Returns the licence row on success and binds the HWID when it is still free.
    """
    blacklist = client.table("hwid_blacklist").select("*").eq("hwid", hwid).execute()
    if blacklist.data:
        raise AuthError("ACCÈS RÉVOQUÉ (HWID BANNED)")

    response = (
        client.table("licenses")
        .select("*")
        .eq("license_key", license_key)
        .eq("app_username", username)
        .eq("app_password", password)
        .execute()
    )
    if not response.data:
        raise AuthError("Identifiants ou clé invalides.")

    license_data = response.data[0]

    expires_at = parse_expiry(license_data.get("expires_at"))
    if expires_at is None:
        raise AuthError("Date d'expiration de licence invalide.")
    if datetime.now(timezone.utc) > expires_at:
        raise AuthError("Cette licence a expiré.")

    db_hwid = license_data.get("hwid")
    if not db_hwid:
        client.table("licenses").update({"hwid": hwid}).eq("license_key", license_key).execute()
    elif db_hwid != hwid:
        raise AuthError("Clé verrouillée sur un autre ordinateur.")

    return license_data


# =====================================================================
# SUPABASE LOGIN GATEWAY
# =====================================================================
class LoginWindow(ctk.CTk):
    def __init__(self, supabase_url, supabase_key):
        super().__init__()
        self.title(f"Auto-Pilot Auth (v{CURRENT_VERSION})")
        self.geometry("380x440")
        self.resizable(False, False)

        self.authenticated = False
        self.authorized_email = ""
        self.logged_username = ""
        self.show_pass = False
        self._closed = False
        self._verify_inflight = False

        try:
            self.supabase: Client = create_client(supabase_url, supabase_key)
            self.db_connected = True
        except Exception:
            # A missing/invalid endpoint must not prevent the login UI from opening.
            self.supabase = None
            self.db_connected = False

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        container = ctk.CTkFrame(self, corner_radius=12)
        container.pack(fill="both", expand=True, padx=25, pady=25)

        ctk.CTkLabel(container, text="RESTRICTED ACCESS", font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(20, 15))

        saved_user, saved_key = load_keystore()

        self.user_entry = ctk.CTkEntry(container, placeholder_text="Username", height=40)
        self.user_entry.pack(fill="x", padx=30, pady=(0, 12))
        if saved_user:
            self.user_entry.insert(0, saved_user)

        pass_row = ctk.CTkFrame(container, fg_color="transparent")
        pass_row.pack(fill="x", padx=30, pady=(0, 12))

        self.pass_entry = ctk.CTkEntry(pass_row, placeholder_text="Password", show="*", height=40)
        self.pass_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.eye_btn = ctk.CTkButton(pass_row, text="👁", width=40, height=40, command=self.toggle_password_visibility)
        self.eye_btn.pack(side="right")

        self.key_entry = ctk.CTkEntry(container, placeholder_text="License Key", height=40)
        self.key_entry.pack(fill="x", padx=30, pady=(0, 20))
        if saved_key:
            self.key_entry.insert(0, saved_key)

        self.login_btn = ctk.CTkButton(container, text="AUTHENTICATE", height=40, font=ctk.CTkFont(weight="bold"), command=self.verify_license)
        self.login_btn.pack(fill="x", padx=30, pady=(0, 15))

        self.error_lbl = ctk.CTkLabel(container, text="", text_color="#EF4444", font=ctk.CTkFont(size=12))
        self.error_lbl.pack()

    def toggle_password_visibility(self):
        self.show_pass = not self.show_pass
        if self.show_pass:
            self.pass_entry.configure(show="")
            self.eye_btn.configure(text="🔒")
        else:
            self.pass_entry.configure(show="*")
            self.eye_btn.configure(text="👁")

    def verify_license(self):
        if self._closed or self._verify_inflight:
            return
        if not self.supabase:
            self.error_lbl.configure(text="Erreur de connexion serveur.", text_color="#EF4444")
            return

        username = self.user_entry.get().strip()
        password = self.pass_entry.get().strip()
        license_key = self.key_entry.get().strip()

        if not username or not password or not license_key:
            self.error_lbl.configure(text="Veuillez remplir tous les champs.", text_color="#EF4444")
            return

        self._verify_inflight = True
        self.error_lbl.configure(text="")
        self.login_btn.configure(state="disabled", text="VERIFICATION...")

        def worker():
            # Network calls run off the Tk thread; on macOS a blocking call here
            # freezes the window into the spinning-beachball state.
            try:
                license_data = authenticate_license(
                    self.supabase, username, password, license_key, HWID_RAW
                )
            except AuthError as exc:
                schedule_ui(self, self._finish_error, str(exc))
            except Exception as exc:
                emit(f"[!] Licence check failed: {exc}")
                schedule_ui(self, self._finish_error, "Erreur réseau ou base de données.")
            else:
                schedule_ui(self, self._finish_success, license_data, username, license_key)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_error(self, message):
        self._verify_inflight = False
        self.error_lbl.configure(text=message, text_color="#EF4444")
        self.login_btn.configure(state="normal", text="AUTHENTICATE")

    def _finish_success(self, license_data, username, license_key):
        self.authenticated = True
        self.authorized_email = license_data.get("ge_email") or ""
        self.logged_username = username
        if save_keystore(username, license_key):
            self.destroy()
            return
        self._verify_inflight = False
        self.error_lbl.configure(
            text="Connecté, mais identifiants non mémorisés.", text_color="#FBBF24"
        )
        self.login_btn.configure(state="normal", text="AUTHENTICATE")
        self.after(1500, self._close_after_keystore_warning)

    def _close_after_keystore_warning(self):
        self._closed = True
        self.destroy()

    def on_close(self):
        self._closed = True
        self.destroy()


# =====================================================================
# MAIN DASHBOARD UI
# =====================================================================
class GlobalExamDashboard(ctk.CTk):
    def __init__(self, authorized_email, supabase_client, username, db_connected=False):
        super().__init__()
        self.supabase = supabase_client
        self.username = username
        self.title(f"GlobalExam Automation Suite v{CURRENT_VERSION}")
        self.resizable(False, False)

        self.stealth_active = False
        self.db_status = db_connected

        self.countdown_active = False
        self.remaining_seconds = 0

        self.bot = BotController(
            log_callback=self.append_log,
            status_callback=self.update_status,
            progress_callback=self.update_progress,
            telemetry_callback=self.update_telemetry
        )
        self.bot.authorized_email = authorized_email

        self._closed = False
        self._full_size = fit_window_size(
            680, 780, self.winfo_screenwidth(), self.winfo_screenheight()
        )
        self.geometry(f"{self._full_size[0]}x{self._full_size[1]}")
        # Keep the log readable without pushing the buttons off a 13" MacBook screen.
        self._log_box_height = min(190, max(90, self._full_size[1] - 580))

        self._build_ui()
        self._start_background_thread()
        self._start_heartbeat()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        self.header_frame = ctk.CTkFrame(self, corner_radius=12)
        self.header_frame.pack(fill="x", padx=20, pady=(18, 10))

        top_bar = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        top_bar.pack(fill="x", padx=18, pady=(12, 0))

        title_lbl = ctk.CTkLabel(top_bar, text="GLOBALEXAM AUTO-PILOT", font=ctk.CTkFont(size=20, weight="bold"))
        title_lbl.pack(side="left")

        self.tel_db = ctk.CTkLabel(top_bar, text="DB: 🟢" if self.db_status else "DB: 🔴", font=ctk.CTkFont(size=12))
        self.tel_db.pack(side="right", padx=5)
        self.tel_lic = ctk.CTkLabel(top_bar, text="LIC: 🟢", font=ctk.CTkFont(size=12))
        self.tel_lic.pack(side="right", padx=5)
        self.tel_eng = ctk.CTkLabel(top_bar, text="ENG: 🔴", font=ctk.CTkFont(size=12))
        self.tel_eng.pack(side="right", padx=5)

        email_lbl = ctk.CTkLabel(self.header_frame, text=f"Licence verrouillée sur : {self.bot.authorized_email}", text_color="#34D399", font=ctk.CTkFont(size=12))
        email_lbl.pack(anchor="w", padx=18, pady=(0, 2))

        self.status_lbl = ctk.CTkLabel(self.header_frame, text="Status: Starting Browser...", text_color="#60A5FA", font=ctk.CTkFont(size=13))
        self.status_lbl.pack(anchor="w", padx=18, pady=(0, 12))

        self.controls_frame = ctk.CTkFrame(self, corner_radius=12)
        self.controls_frame.pack(fill="x", padx=20, pady=8)

        act_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        act_row.pack(fill="x", padx=18, pady=(14, 6))
        ctk.CTkLabel(act_row, text="Activities to Complete:", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.act_val_lbl = ctk.CTkLabel(act_row, text="5 Activities", text_color="#34D399", font=ctk.CTkFont(size=14, weight="bold"))
        self.act_val_lbl.pack(side="right")
        self.act_slider = ctk.CTkSlider(self.controls_frame, from_=1, to=25, number_of_steps=24, command=self.on_settings_change)
        self.act_slider.set(5)
        self.act_slider.pack(fill="x", padx=18, pady=(0, 12))

        time_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        time_row.pack(fill="x", padx=18, pady=(6, 6))
        ctk.CTkLabel(time_row, text="Time per Activity (minutes):", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.time_val_lbl = ctk.CTkLabel(time_row, text="15 mins", text_color="#60A5FA", font=ctk.CTkFont(size=14, weight="bold"))
        self.time_val_lbl.pack(side="right")
        self.time_slider = ctk.CTkSlider(self.controls_frame, from_=5, to=60, number_of_steps=55, command=self.on_settings_change)
        self.time_slider.set(15)
        self.time_slider.pack(fill="x", padx=18, pady=(0, 12))

        acc_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        acc_row.pack(fill="x", padx=18, pady=(6, 6))
        ctk.CTkLabel(acc_row, text="Target Accuracy (75% – 95%):", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.acc_val_lbl = ctk.CTkLabel(acc_row, text="85%", text_color="#FBBF24", font=ctk.CTkFont(size=14, weight="bold"))
        self.acc_val_lbl.pack(side="right")
        self.acc_slider = ctk.CTkSlider(self.controls_frame, from_=75, to=95, number_of_steps=20, command=self.on_settings_change)
        self.acc_slider.set(85)
        self.acc_slider.pack(fill="x", padx=18, pady=(0, 16))

        switch_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        switch_row.pack(fill="x", padx=18, pady=(0, 12))
        self.auto_chain_switch = ctk.CTkSwitch(switch_row, text="Auto-Chain Activities", font=ctk.CTkFont(size=13, weight="bold"), command=self.on_settings_change)
        self.auto_chain_switch.select()
        self.auto_chain_switch.pack(side="left")

        est_row = ctk.CTkFrame(self.controls_frame, fg_color="transparent")
        est_row.pack(fill="x", padx=18, pady=(0, 14))
        ctk.CTkLabel(est_row, text="Estimated Time Remaining:", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        self.est_val_lbl = ctk.CTkLabel(est_row, text="1h 15m", text_color="#F87171", font=ctk.CTkFont(size=15, weight="bold"))
        self.est_val_lbl.pack(side="right")

        self.prog_frame = ctk.CTkFrame(self, corner_radius=12)
        self.prog_frame.pack(fill="x", padx=20, pady=8)
        self.prog_lbl = ctk.CTkLabel(self.prog_frame, text="Batch Progress: 0 / 5", font=ctk.CTkFont(size=13, weight="bold"))
        self.prog_lbl.pack(anchor="w", padx=18, pady=(10, 4))
        self.prog_bar = ctk.CTkProgressBar(self.prog_frame)
        self.prog_bar.set(0.0)
        self.prog_bar.pack(fill="x", padx=18, pady=(0, 14))

        self.btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.btn_frame.pack(fill="x", padx=20, pady=8)

        self.start_btn = ctk.CTkButton(self.btn_frame, text="▶  START BOT", fg_color="#10B981", hover_color="#059669", height=42, font=ctk.CTkFont(size=15, weight="bold"), command=self.start_bot)
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))
        self.stop_btn = ctk.CTkButton(self.btn_frame, text="⏹  PAUSE", fg_color="#EF4444", hover_color="#DC2626", height=42, font=ctk.CTkFont(size=15, weight="bold"), command=self.stop_bot)
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=(8, 8))
        self.stealth_btn = ctk.CTkButton(self.btn_frame, text="👁 STEALTH", fg_color="#4B5563", hover_color="#374151", height=42, font=ctk.CTkFont(size=15, weight="bold"), command=self.toggle_stealth)
        self.stealth_btn.pack(side="right", expand=True, fill="x", padx=(8, 0))

        self.log_box = ctk.CTkTextbox(
            self,
            height=self._log_box_height,
            corner_radius=10,
            font=ctk.CTkFont(family=MONOSPACE_FONT_FAMILY, size=12),
        )
        self.log_box.pack(fill="both", expand=True, padx=20, pady=(6, 18))
        self.log_box.configure(state="disabled")

        self.on_settings_change()

    def toggle_stealth(self):
        self.stealth_active = not self.stealth_active
        if self.stealth_active:
            self.controls_frame.pack_forget()
            self.prog_frame.pack_forget()
            self.log_box.pack_forget()
            self.geometry("500x200")
            self.attributes("-topmost", True)
            self.stealth_btn.configure(text="🔍 EXPAND")
        else:
            self.controls_frame.pack(fill="x", padx=20, pady=8, before=self.btn_frame)
            self.prog_frame.pack(fill="x", padx=20, pady=8, before=self.btn_frame)
            self.log_box.pack(fill="both", expand=True, padx=20, pady=(6, 18), after=self.btn_frame)
            self.geometry(f"{self._full_size[0]}x{self._full_size[1]}")
            self.attributes("-topmost", False)
            self.stealth_btn.configure(text="👁 STEALTH")

    def update_telemetry(self, sensor, active):
        if sensor == "ENG":
            schedule_ui(self, lambda: self.tel_eng.configure(text="ENG: 🟢" if active else "ENG: 🔴"))

    def on_settings_change(self, val=None):
        acts = int(round(self.act_slider.get()))
        acc = int(round(self.acc_slider.get()))
        mins = int(round(self.time_slider.get()))

        self.act_val_lbl.configure(text=f"{acts} {'Activity' if acts == 1 else 'Activities'}")
        self.acc_val_lbl.configure(text=f"{acc}%")
        self.time_val_lbl.configure(text=f"{mins} mins")

        if not self.bot.running:
            self.prog_lbl.configure(text=f"Batch Progress: 0 / {acts}")
            total_mins = acts * mins
            self.remaining_seconds = total_mins * 60
            hours = total_mins // 60
            leftover_mins = total_mins % 60
            self.est_val_lbl.configure(text=f"{hours}h {leftover_mins}m 0s" if hours > 0 else f"{leftover_mins}m 0s")

        self.bot.target_activities = acts
        self.bot.target_accuracy = acc
        self.bot.time_per_activity_mins = mins
        self.bot.auto_chain = self.auto_chain_switch.get() == 1

    def _tick_timer(self):
        if self._closed or not self.countdown_active or not self.bot.running:
            return

        if self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            hours = self.remaining_seconds // 3600
            leftover_mins = (self.remaining_seconds % 3600) // 60
            secs = self.remaining_seconds % 60

            if hours > 0:
                time_str = f"{hours}h {leftover_mins}m {secs}s"
            elif leftover_mins > 0:
                time_str = f"{leftover_mins}m {secs}s"
            else:
                time_str = f"{secs}s"

            self.est_val_lbl.configure(text=time_str)
            self.after(1000, self._tick_timer)
        else:
            self.est_val_lbl.configure(text="0m 0s")

    def start_bot(self):
        if not self.bot.browser_ready:
            self.append_log("[!] Wait for the browser to finish launching first.")
            return
        self.bot.running = True

        if not self.countdown_active:
            self.countdown_active = True
            self._tick_timer()

        self.update_status("Running Auto-Pilot...")
        self.append_log(f"\n[STARTED] Queue: {self.bot.target_activities} activities")

    def stop_bot(self):
        self.bot.running = False
        self.countdown_active = False
        self.update_status("Paused — Click START BOT to resume")
        self.append_log("[PAUSED] Bot paused by user.")

    def append_log(self, msg):
        def _write():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        schedule_ui(self, _write)

    def update_status(self, text):
        schedule_ui(self, lambda: self.status_lbl.configure(text=f"Status: {text}"))

    def update_progress(self, ratio, label_text):
        def _upd():
            self.prog_bar.set(max(0.0, min(1.0, ratio)))
            self.prog_lbl.configure(text=f"Batch Progress: {label_text}")
            if ratio >= 1.0:
                self.remaining_seconds = 0
                self.est_val_lbl.configure(text="0m 0s")
        schedule_ui(self, _upd)

    def _start_heartbeat(self):
        def ping():
            while not self.bot.shutdown_requested:
                if self.supabase:
                    try:
                        self.supabase.table("active_sessions").upsert({
                            "app_username": self.username,
                            "hwid": HWID_RAW,
                            "current_status": "FARMING" if self.bot.running else "IDLE",
                            "last_heartbeat": datetime.now(timezone.utc).isoformat()
                        }).execute()
                    except Exception:
                        pass
                time.sleep(60)

        t = threading.Thread(target=ping, daemon=True)
        t.start()

    def _start_background_thread(self):
        def _runner():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self.bot.loop = loop
            try:
                loop.run_until_complete(self.bot.main_loop())
            except Exception as e:
                self.append_log(f"\n[CRITICAL ENGINE ERROR] {e}")
                self.update_status("Engine crashed — Restart App")
        t = threading.Thread(target=_runner, daemon=True)
        t.start()

    def on_close(self):
        self._closed = True
        self.bot.running = False
        self.bot.shutdown_requested = True
        # Report offline in the background: a network round trip here froze the
        # window on quit (macOS shows the spinning beachball until it times out).
        threading.Thread(target=self._report_offline_status, daemon=True).start()
        self.destroy()

    def _report_offline_status(self):
        if not self.supabase:
            return
        try:
            self.supabase.table("active_sessions").upsert({
                "app_username": self.username,
                "hwid": HWID_RAW,
                "current_status": "OFFLINE",
                "last_heartbeat": datetime.now(timezone.utc).isoformat()
            }).execute()
        except Exception as exc:
            emit(f"[!] Could not report offline status: {exc}")


# =====================================================================
# APPLICATION ENTRY POINT
# =====================================================================
def load_secrets(filename="ge_secrets.json"):
    """Read the bundled Supabase credentials; return (data, error)."""
    path = resolve_resource_path(filename)
    if not path:
        return None, f"{filename} introuvable dans le bundle."
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        return None, f"{filename} illisible: {exc}"
    if not isinstance(data, dict):
        return None, f"{filename} invalide: objet JSON attendu."
    missing = [key for key in ("SUPABASE_URL", "SUPABASE_KEY") if not data.get(key)]
    if missing:
        return None, f"{filename} incomplet: {', '.join(missing)} manquant(s)."
    return data, None


def show_fatal_error(message):
    """Surface a startup failure: a --windowed .app has no console to print to."""
    emit(f"[!] FATAL: {message}")
    try:
        tk_messagebox.showerror(f"{APP_NAME} v{CURRENT_VERSION}", message)
    except (tk.TclError, RuntimeError):
        pass


def self_test():
    """`--self-test`: prove a built bundle can import its dependencies and read its secrets."""
    failures = []
    emit(f"{APP_NAME} v{CURRENT_VERSION} self-test")
    emit(f"frozen={getattr(sys, 'frozen', False)} platform={platform.platform()}")
    emit(f"app_dir={APP_DIR}")
    emit(f"data_dir={DATA_DIR}")

    try:
        interpreter = tk.Tcl()
        emit(f"tcl={interpreter.eval('info patchlevel')}")
    except (tk.TclError, RuntimeError) as exc:
        failures.append(f"Tk/Tcl unavailable: {exc}")

    emit(f"customtkinter={getattr(ctk, '__version__', 'unknown')}")

    secrets, error = load_secrets()
    if error:
        failures.append(error)
    else:
        emit("secrets=OK")

    driver = playwright_driver_command()
    if driver and os.path.isfile(driver[0]):
        emit("playwright_driver=OK")
    else:
        failures.append("Playwright driver missing from the bundle")

    if pick_writable_dir([DATA_DIR]) == DATA_DIR:
        emit("data_dir_writable=True")
    else:
        failures.append(f"{DATA_DIR} is not writable")

    if failures:
        for problem in failures:
            emit(f"FAIL {problem}")
        return 1
    emit("OK")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in argv:
        return self_test()
    if "--version" in argv:
        emit(f"{APP_NAME} v{CURRENT_VERSION}")
        return 0

    secrets, error = load_secrets()
    if error:
        show_fatal_error(error)
        return 1

    login = LoginWindow(secrets["SUPABASE_URL"], secrets["SUPABASE_KEY"])
    login.mainloop()
    if not login.authenticated:
        return 0

    dashboard = GlobalExamDashboard(
        login.authorized_email, login.supabase, login.logged_username, login.db_connected
    )
    dashboard.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())