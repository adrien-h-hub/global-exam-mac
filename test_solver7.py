import os
import sys
import asyncio
import json
import random
import re
import threading
import uuid
import base64
import time
import platform
from datetime import datetime, timezone
from urllib.parse import urlparse
import customtkinter as ctk
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright
from supabase import create_client, Client

CURRENT_VERSION = "3.4.8"
HWID_RAW = str(uuid.getnode())
IS_MAC = platform.system() == "Darwin"

# Resolve absolute directory where the executable/script resides to prevent path bugs
if getattr(sys, 'frozen', False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

# Use a guaranteed writable user data directory on macOS to avoid AppTranslocation read-only errors
if IS_MAC:
    DATA_DIR = os.path.expanduser("~/Library/Application Support/OrbitAutoPilot")
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
    except OSError:
        DATA_DIR = "/tmp/OrbitAutoPilot"
        os.makedirs(DATA_DIR, exist_ok=True)
else:
    DATA_DIR = APP_DIR

KEYSTORE_PATH = os.path.join(DATA_DIR, "ge_keystore.json")
PROFILE_DIR = os.path.join(DATA_DIR, "bot_browser_profile")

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
    try:
        os.makedirs(os.path.dirname(KEYSTORE_PATH), exist_ok=True)
        with open(KEYSTORE_PATH, "w", encoding="utf-8") as f:
            json.dump({
                "u": secure_encrypt(username.strip()),
                "k": secure_encrypt(license_key.strip())
            }, f)
    except Exception:
        pass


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

    async def _launch_browser_context(self, p, browser_args):
        profile_suffix = "_mac" if IS_MAC else "_win"
        active_profile_dir = PROFILE_DIR + profile_suffix
        try:
            os.makedirs(active_profile_dir, exist_ok=True)
        except OSError:
            active_profile_dir = f"/tmp/orbit_browser_profile{profile_suffix}"
            os.makedirs(active_profile_dir, exist_ok=True)

        for lock_file in ["SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"]:
            lock_path = os.path.join(active_profile_dir, lock_file)
            if os.path.exists(lock_path):
                try:
                    os.remove(lock_path)
                except Exception:
                    pass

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
                self.log(f"[WARNING] {label} unavailable ({str(err)[:50]}...).")

        return None, None

    async def main_loop(self):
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
            except Exception:
                pass
            self.update_telemetry("ENG", False)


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

        try:
            self.supabase: Client = create_client(supabase_url, supabase_key)
            self.db_connected = True
        except Exception:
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
        if not self.supabase:
            self.error_lbl.configure(text="Erreur de connexion serveur.")
            return

        username = self.user_entry.get().strip()
        password = self.pass_entry.get().strip()
        license_key = self.key_entry.get().strip()

        if not username or not password or not license_key:
            self.error_lbl.configure(text="Veuillez remplir tous les champs.", text_color="#EF4444")
            return

        self.login_btn.configure(state="disabled", text="VERIFICATION...")
        self.update()

        try:
            bl_response = self.supabase.table("hwid_blacklist").select("*").eq("hwid", HWID_RAW).execute()
            if bl_response.data:
                self.error_lbl.configure(text="ACCÈS RÉVOQUÉ (HWID BANNED)", text_color="#EF4444")
                return

            response = self.supabase.table("licenses").select("*").eq("license_key", license_key).eq("app_username", username).eq("app_password", password).execute()

            if not response.data:
                self.error_lbl.configure(text="Identifiants ou clé invalides.", text_color="#EF4444")
                self.login_btn.configure(state="normal", text="AUTHENTICATE")
                return

            license_data = response.data[0]
            expires_at = datetime.fromisoformat(license_data['expires_at'].replace('Z', '+00:00'))

            if datetime.now(timezone.utc) > expires_at:
                self.error_lbl.configure(text="Cette licence a expiré.", text_color="#EF4444")
                self.login_btn.configure(state="normal", text="AUTHENTICATE")
                return

            db_hwid = license_data.get('hwid')
            if not db_hwid:
                self.supabase.table("licenses").update({"hwid": HWID_RAW}).eq("license_key", license_key).execute()
            elif db_hwid != HWID_RAW:
                self.error_lbl.configure(text="Clé verrouillée sur un autre ordinateur.", text_color="#EF4444")
                self.login_btn.configure(state="normal", text="AUTHENTICATE")
                return

            save_keystore(username, license_key)
            self.authenticated = True
            self.authorized_email = license_data['ge_email']
            self.logged_username = username
            self.destroy()

        except Exception:
            self.error_lbl.configure(text="Erreur réseau ou base de données.", text_color="#EF4444")
            self.login_btn.configure(state="normal", text="AUTHENTICATE")

    def on_close(self):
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
        self.geometry("680x780")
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

        self.log_box = ctk.CTkTextbox(self, height=190, corner_radius=10, font=ctk.CTkFont(family="Consolas", size=12))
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
            self.geometry("680x780")
            self.attributes("-topmost", False)
            self.stealth_btn.configure(text="👁 STEALTH")

    def update_telemetry(self, sensor, active):
        if sensor == "ENG":
            self.after(0, lambda: self.tel_eng.configure(text="ENG: 🟢" if active else "ENG: 🔴"))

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
        if not self.countdown_active or not self.bot.running:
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
        self.after(0, _write)

    def update_status(self, text):
        self.after(0, lambda: self.status_lbl.configure(text=f"Status: {text}"))

    def update_progress(self, ratio, label_text):
        def _upd():
            self.prog_bar.set(max(0.0, min(1.0, ratio)))
            self.prog_lbl.configure(text=f"Batch Progress: {label_text}")
            if ratio >= 1.0:
                self.remaining_seconds = 0
                self.est_val_lbl.configure(text="0m 0s")
        self.after(0, _upd)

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
        self.bot.running = False
        self.bot.shutdown_requested = True
        if self.supabase:
            try:
                self.supabase.table("active_sessions").upsert({
                    "app_username": self.username,
                    "hwid": HWID_RAW,
                    "current_status": "OFFLINE",
                    "last_heartbeat": datetime.now(timezone.utc).isoformat()
                }).execute()
            except Exception:
                pass
        self.destroy()


# =====================================================================
# APPLICATION ENTRY POINT
# =====================================================================
if __name__ == "__main__":
    secrets_path = os.path.join(sys._MEIPASS, "ge_secrets.json") if getattr(sys, 'frozen', False) else os.path.join(APP_DIR, "ge_secrets.json")

    if not os.path.exists(secrets_path):
        print("[!] FATAL: ge_secrets.json missing. Memory Scraping Protection active.")
        sys.exit(1)

    with open(secrets_path, "r", encoding="utf-8") as f:
        secrets = json.load(f)

    login = LoginWindow(secrets.get("SUPABASE_URL"), secrets.get("SUPABASE_KEY"))
    login.mainloop()

    if login.authenticated:
        app = GlobalExamDashboard(login.authorized_email, login.supabase, login.logged_username, login.db_connected)
        app.mainloop()