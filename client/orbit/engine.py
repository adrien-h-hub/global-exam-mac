"""Playwright engine: browser discovery, first-run Chromium bootstrap and the solver.

Playwright is imported lazily so that ``--self-test`` and the UI can start (and
report problems) even when the driver is missing.
"""

import asyncio
import hashlib
import json
import os
import random
import re
import socket
import subprocess
import tempfile
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from . import farm
from . import globalexam
from . import guard
from . import i18n
from . import pacing
from . import proc
from . import progress
from . import resolver
from . import state as orbit_state
from . import validation
from .config import (
    BATCH_STATE_PATH,
    CURRENT_VERSION,
    ENGINE_ERROR_PATH,
    IS_MAC,
    IS_WINDOWS,
    PROFILE_DIR,
    restrict_permissions,
)

# =====================================================================
# BROWSER DISCOVERY
# =====================================================================
MAC_BROWSER_BUNDLES = (
    ("Google Chrome", "Google Chrome", "channel", "chrome"),
    ("Microsoft Edge", "Microsoft Edge", "channel", "msedge"),
    ("Brave Browser", "Brave Browser", "executable", "Brave Browser"),
)
APPLICATIONS_DIR = "/Applications"
WINDOWS_CHROME_PATHS = (
    r"Google\Chrome\Application\chrome.exe",
)
WINDOWS_EDGE_PATHS = (
    r"Microsoft\Edge\Application\msedge.exe",
)
WINDOWS_BRAVE_PATHS = (
    r"BraveSoftware\Brave-Browser\Application\brave.exe",
)

CHROMIUM_BUNDLE_PREFIXES = ("chromium-", "chromium_headless_shell-")

# =====================================================================
# SLIDE VALIDATION
# =====================================================================
# The account language can change the labels. GlobalExam has rendered the
# validation control as a <button>, a link, a role=button and an input submit;
# a <button>-only lookup made the engine wait, then silently never validate.
# The match ignores case, accents and the non-breaking space.
VALIDATION_BUTTON_LABELS = validation.VALIDATION_LABELS
# On the last question the footer button no longer says "next question": it
# opens the result page or the next activity.  Accept those labels too so the
# activity ends cleanly instead of waiting for a next-question button.
END_OF_ACTIVITY_LABELS = (
    "Activité suivante",
    "Prochaine activité",
    "Exercice suivant",
    "Questionnaire suivant",
    "Terminer l'activité",
    "Fin de l'activité",
    "Voir les résultats",
    "Voir le résultat",
    "Mes résultats",
    "Next activity",
    "Next exercise",
    "Finish activity",
    "See my results",
    "View results",
)
NEXT_BUTTON_LABELS = (
    "Suivant",
    "Passage",
    "Question suivante",
    "Suiv.",
    "Terminer",
    "Voir mes résultats",
    "Continuer",
    "Next question",
    "Next",
    "Finish",
) + END_OF_ACTIVITY_LABELS
# On the last question the footer button says "Terminer" (or "Finish") and
# acts as the validation control.  It is clicked only after the answer is
# complete; incomplete answers never press it.
LAST_QUESTION_VALIDATION_LABELS = ("Terminer", "Finish")
# Controls that end the activity.  They must never be used to skip a question
# while words or blanks are still missing.
INCOMPLETE_ANSWER_NEXT_LABELS = tuple(
    label
    for label in NEXT_BUTTON_LABELS
    if label not in END_OF_ACTIVITY_LABELS
    and label
    not in ("Terminer", "Finish", "Voir mes résultats", "See my results")
)
VALIDATION_MAX_ATTEMPTS = 3
PLACEMENT_FILL_MAX_ATTEMPTS = 2
WORD_ORDER_MAX_STEPS = 24
PLACEMENT_INCOMPLETE_LOOP_RETRIES = 3
# Match-the-phrases slides: left phrases, dashed boxes and a pool of tiles.
MATCHING_MAX_ROUNDS = 3
MATCHING_INTERACTION_MODES = (
    "left_then_tile",
    "tile_then_box",
    "box_then_tile",
    "drag_tile_box",
)
ANSWER_READY_TIMEOUT = 8.0
ANSWER_READY_POLL = 0.3

# A consent banner can cover the validation footer, and a page can render its
# validation button below the fold. The engine closes the banner and makes a
# short top-to-bottom pass before it reports that no button was found.
SCROLL_STEPS = 8
SCROLL_STEP_PX = 520
COOKIE_BANNER_ROOTS = (
    "#didomi-host",
    "#didomi-notice",
    "#onetrust-consent-sdk",
    "#CybotCookiebotDialog",
    "#tarteaucitronRoot",
    "#axeptio_overlay",
    ".cky-consent-container",
    "#cookie-banner",
)
COOKIE_BANNER_SELECTORS = COOKIE_BANNER_ROOTS + (
    "[id*='cookie' i]",
    "[class*='cookie' i]",
    "[id*='consent' i]",
    "[class*='consent' i]",
    "[aria-label*='cookie' i]",
    "[aria-label*='consent' i]",
)
COOKIE_ACCEPT_SELECTORS = (
    "#didomi-notice-agree-button",
    "#onetrust-accept-btn-handler",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "#tarteaucitronAllAllowed",
    "#axeptio_btn_acceptAll",
    ".cky-btn-accept",
)
COOKIE_ACCEPT_ALL_LABELS = (
    "Tout accepter",
    "Accepter tout",
    "Accepter et fermer",
    "Accepter & fermer",
    "Accept all",
    "Allow all",
)
COOKIE_ACCEPT_LABELS = COOKIE_ACCEPT_ALL_LABELS + (
    "J'accepte",
    "Accepter",
    "Accept",
    "I agree",
    "OK",
    "D'accord",
)
COOKIE_CLOSE_LABELS = ("Fermer", "Close", "×", "✕", "X")
# Off-screen fallback when a site blocks headless Chromium.  The window is
# still non-headless, but placed far outside the visible desktop.
DESKTOP_VIEWPORT = {"width": 1440, "height": 900}
HIDDEN_WINDOW_ARGS = (
    "--window-position=-32000,-32000",
    "--window-size=1440,900",
)

# Wait until the slide really shows its answer choices before clicking.
_ANSWER_READY_SCRIPT = r"""
({ texts }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const wanted = (texts || []).map(norm).filter(Boolean);
    const wantedParts = wanted.concat(
        wanted.flatMap((item) => item.split(/\s+/).filter((word) => word.length >= 3))
    );
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 4 && rect.height >= 4
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const inputs = Array.from(document.querySelectorAll(
        'input[type="radio"], input[type="checkbox"]'
    ));
    if (inputs.some((el) => !el.disabled)) return true;
    const fields = Array.from(document.querySelectorAll(
        'select, textarea, input:not([type="hidden"]):not([type="radio"]):not([type="checkbox"])'
    ));
    if (fields.some(visible)) return true;
    for (const el of Array.from(document.querySelectorAll('#app *'))) {
        if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) continue;
        if (!visible(el)) continue;
        const text = norm(el.innerText || el.textContent || '');
        if (text && wantedParts.some((item) => text === item)) return true;
    }
    return false;
}"""

# True when the page still shows enabled radio/checkbox answer controls.
_ANSWER_CONTROLS_SCRIPT = r"""
() => {
    const inputs = Array.from(document.querySelectorAll(
        'input[type="radio"], input[type="checkbox"]'
    ));
    return inputs.some((el) => !el.disabled);
}"""

# Last-resort lookup for a control rendered as a styled div/span. It must have
# a real control ancestor or a pointer cursor; plain question text is skipped.
_TEXT_CONTROL_SCRIPT = r"""
({ labels, allowLinks }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const wanted = (labels || []).map((label) => norm(label).toLowerCase()).filter(Boolean);
    if (!wanted.length) return null;
    const allowsSkip = wanted.some((label) => /^(passer|skip)(\s|$)/.test(label));
    const nodes = Array.from(document.querySelectorAll(
        '#app *, button, a, [role="button"], input[type="submit"], input[type="button"]'
    ));
    const matches = [];
    for (const el of nodes) {
        if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) continue;
        const rect = el.getBoundingClientRect();
        if (rect.width < 8 || rect.height < 8) continue;
        const style = window.getComputedStyle(el);
        if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) < 0.2) continue;
        const text = norm(el.innerText || el.value || el.getAttribute('aria-label') || '');
        if (!text || text.length > 80) continue;
        const lower = text.toLowerCase();
        if (!allowsSkip && /^(passer|skip)(\s|$)/.test(lower)) continue;
        if (!wanted.some((label) => lower.includes(label))) continue;
        const clickable = el.closest('button, a, [role="button"], label, [onclick]')
            || (style.cursor === 'pointer' ? el : null);
        if (!clickable) continue;
        if (!allowLinks && clickable.tagName === 'A') continue;
        const className = String(clickable.className || '');
        const disabled = !!(clickable.disabled
            || clickable.getAttribute('aria-disabled') === 'true'
            || /(^|\s)(disabled|opacity-50|pointer-events-none)(\s|$)/.test(className));
        if (disabled) continue;
        const clickRect = clickable.getBoundingClientRect();
        if (clickRect.width < 8 || clickRect.height < 8) continue;
        matches.push({ el: clickable, text, area: clickRect.width * clickRect.height });
    }
    if (!matches.length) return null;
    matches.sort((a, b) => a.area - b.area);
    const best = matches[0];
    best.el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
    const finalRect = best.el.getBoundingClientRect();
    if (finalRect.width < 8 || finalRect.height < 8) return null;
    return {
        x: finalRect.left + finalRect.width / 2,
        y: finalRect.top + finalRect.height / 2,
        text: best.text,
    };
}"""

# Report the matching validation control even when it is disabled. A disabled
# Valider is the signature of an answer click that did not register.
_VALIDATION_STATUS_SCRIPT = r"""
({ labels }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const wanted = (labels || []).map((label) => norm(label).toLowerCase()).filter(Boolean);
    if (!wanted.length) return null;
    const allowsSkip = wanted.some((label) => /^(passer|skip)(\s|$)/.test(label));
    const nodes = Array.from(document.querySelectorAll(
        '#app *, button, a, [role="button"], input[type="submit"], input[type="button"]'
    ));
    const matches = [];
    for (const el of nodes) {
        if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) continue;
        const rect = el.getBoundingClientRect();
        if (rect.width < 8 || rect.height < 8) continue;
        const style = window.getComputedStyle(el);
        if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) < 0.2) continue;
        const text = norm(el.innerText || el.value || el.getAttribute('aria-label') || '');
        if (!text || text.length > 80) continue;
        const lower = text.toLowerCase();
        if (!allowsSkip && /^(passer|skip)(\s|$)/.test(lower)) continue;
        if (!wanted.some((label) => lower.includes(label))) continue;
        const clickable = el.closest('button, a, [role="button"], input[type="submit"], input[type="button"], [onclick]')
            || (style.cursor === 'pointer' ? el : null);
        if (!clickable) continue;
        const className = String(clickable.className || '');
        const disabled = !!(clickable.disabled
            || clickable.getAttribute('aria-disabled') === 'true'
            || /(^|\s)(disabled|opacity-50|pointer-events-none)(\s|$)/.test(className));
        const clickRect = clickable.getBoundingClientRect();
        matches.push({
            text,
            tag: clickable.tagName.toLowerCase(),
            disabled,
            area: clickRect.width * clickRect.height,
        });
    }
    if (!matches.length) return null;
    matches.sort((a, b) => a.area - b.area);
    return { text: matches[0].text, tag: matches[0].tag, disabled: matches[0].disabled };
}"""

# Scan every frame for a control whose role and visible text match a
# validation label. The best match is tagged so a later call can click it.
_VALIDATION_SCAN_SCRIPT = r"""
({ labels, token }) => {
    const norm = (value) => String(value || '')
        .normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/[\u00a0\u202f]/g, ' ')
        .replace(/\s+/g, ' ')
        .replace(/^[\s:;,.!?…·\-–—]+|[\s:;,.!?…·\-–—]+$/g, '')
        .toLowerCase();
    const wanted = (labels || []).map(norm).filter(Boolean);
    const matches = (text) => {
        const value = norm(text);
        if (!value) return false;
        return wanted.some((label) => value === label || value.startsWith(label + ' '));
    };
    const selector = 'button, a, [role="button"], [role="link"], input[type="submit"], input[type="button"], [onclick], [tabindex]';
    const found = [];
    for (const el of Array.from(document.querySelectorAll(selector))) {
        if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) continue;
        const text = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
        if (!text || text.length > 80) continue;
        if (!matches(text)) continue;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        const visible = rect.width >= 8 && rect.height >= 8
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
        const className = String(el.className || '');
        const enabled = !(el.disabled
            || el.getAttribute('aria-disabled') === 'true'
            || /(^|\s)(disabled|opacity-50|pointer-events-none)(\s|$)/.test(className));
        found.push({
            el,
            text,
            role: el.getAttribute('role') || el.tagName.toLowerCase(),
            box: { x: rect.left, y: rect.top, width: rect.width, height: rect.height },
            visible,
            enabled,
        });
    }
    if (!found.length) return { count: 0, best: null };
    // A usable control wins; then the smallest box, because a footer button is
    // smaller than a card that happens to contain the same words.
    const rank = (item) => (item.visible && item.enabled ? 0 : 1e9)
        + item.box.width * item.box.height;
    found.sort((a, b) => rank(a) - rank(b));
    const best = found[0];
    document.querySelectorAll('[data-orbit-validation]').forEach((el) => {
        el.removeAttribute('data-orbit-validation');
    });
    best.el.setAttribute('data-orbit-validation', token);
    return {
        count: found.length,
        best: {
            text: best.text,
            role: best.role,
            box: best.box,
            visible: best.visible,
            enabled: best.enabled,
        },
    };
}"""

# Scroll the tagged control to the middle of the viewport and return its box.
_VALIDATION_SCROLL_SCRIPT = r"""
(token) => {
    const el = document.querySelector('[data-orbit-validation="' + token + '"]');
    if (!el) return null;
    el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
    const rect = el.getBoundingClientRect();
    return { x: rect.left, y: rect.top, width: rect.width, height: rect.height };
}"""

_VALIDATION_JS_CLICK_SCRIPT = r"""
(token) => {
    const el = document.querySelector('[data-orbit-validation="' + token + '"]');
    if (!el) return false;
    el.click();
    return true;
}"""

# A small page signature: URL, activity part, question number and whether a
# validation control is still on screen.
_PAGE_SIGNATURE_SCRIPT = r"""
({ labels }) => {
    const norm = (value) => String(value || '')
        .normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/[\u00a0\u202f]/g, ' ')
        .replace(/\s+/g, ' ')
        .replace(/^[\s:;,.!?…·\-–—]+|[\s:;,.!?…·\-–—]+$/g, '')
        .toLowerCase();
    const wanted = (labels || []).map(norm).filter(Boolean);
    const matches = (text) => {
        const value = norm(text);
        if (!value) return false;
        return wanted.some((label) => value === label || value.startsWith(label + ' '));
    };
    const controls = Array.from(document.querySelectorAll(
        'button, a, [role="button"], [role="link"], input[type="submit"], input[type="button"]'
    ));
    const validation = controls.some((el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        if (rect.width < 8 || rect.height < 8) return false;
        if (style.display === 'none' || style.visibility === 'hidden') return false;
        return matches((el.innerText || el.value || el.getAttribute('aria-label') || '').trim());
    });
        const text = document.body ? document.body.innerText : '';
    const counter = text.match(/(?:^|\s)(\d{1,2})\s*\/\s*(\d{1,3})(?:\s|$)/);
    const question = (counter ? counter[1] : '')
        || (text.match(/(?:question|slide)\s*(\d+)/i) || [])[1] || '';
    const part = (String(location.href).match(/\/activity\/(\d+)/) || [])[1] || '';
    return { url: location.href, part, question, validation };
}
"""

# Text of the visible question, without header, footer, buttons or pop-ups.
# The engine hashes it to tell a new question from the same question even when
# the pagination JSON lags behind the page.
_SLIDE_FINGERPRINT_SCRIPT = r"""
() => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 2 && rect.height >= 2
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const chrome = 'header, nav, footer, button, [role="button"], [role="navigation"], [role="banner"], [role="contentinfo"], [role="dialog"], .cookie, [class*="cookie"], .modal, [class*="modal"]';
    const scope = document.querySelector('main')
        || document.querySelector('#app')
        || document.body;
    if (!scope) return '';
    const text = Array.from(scope.querySelectorAll('h1, h2, h3, h4, h5, p, li, span, div, legend, label, td, th, strong, em, blockquote'))
        .filter((el) => visible(el) && !el.closest(chrome))
        .filter((el) => !Array.from(el.children || []).some((child) => norm(child.innerText || child.textContent || '')))
        .map((el) => norm(el.innerText || el.textContent || ''))
        .filter((value) => value && value.length <= 160)
        .join(' ');
    return text.replace(/\d+/g, '#').slice(0, 400).toLowerCase();
}
"""

_VISIBLE_DETAILS_SCRIPT = r"""
(limit) => Array.from(document.querySelectorAll(
    "button, a, [role='button'], input[type='submit'], input[type='button'], [onclick]"
))
    .filter((el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.visibility !== 'hidden' && style.display !== 'none';
    })
    .map((el) => {
        const className = String(el.className || '');
        const disabled = !!(el.disabled
            || el.getAttribute('aria-disabled') === 'true'
            || /(^|\s)(disabled|opacity-50|pointer-events-none)(\s|$)/.test(className));
        return {
            tag: el.tagName.toLowerCase(),
            text: (el.innerText || el.value || el.getAttribute('aria-label') || '').trim(),
            disabled,
        };
    })
    .filter((item) => item.text)
    .slice(0, limit)
"""

_COOKIE_POPUP_SCRIPT = r"""
({ bannerSelectors, knownBannerSelectors, acceptSelectors, acceptLabels, strongAcceptLabels, closeLabels }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const wanted = (labels) => (labels || [])
        .map((label) => norm(label).toLowerCase())
        .filter(Boolean);
    const accept = wanted(acceptLabels);
    const strongAccept = wanted(strongAcceptLabels);
    const close = wanted(closeLabels);
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const usable = (el) => {
        if (!el || !visible(el)) return false;
        if (el.disabled || el.getAttribute('aria-disabled') === 'true') return false;
        if (window.getComputedStyle(el).pointerEvents === 'none') return false;
        const className = String(el.className || '');
        return !/(^|\s)(disabled|opacity-50|pointer-events-none)(\s|$)/.test(className);
    };
    const click = (el, label, action) => {
        const text = norm(label || el.innerText || el.value || el.getAttribute('aria-label'));
        el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
        document.querySelectorAll('[data-orbit-cookie-target="1"]')
            .forEach((node) => node.removeAttribute('data-orbit-cookie-target'));
        el.setAttribute('data-orbit-cookie-target', '1');
        const rect = el.getBoundingClientRect();
        if (rect.width < 8 || rect.height < 8) return null;
        return {
            text,
            action,
            x: rect.left + rect.width / 2,
            y: rect.top + rect.height / 2,
        };
    };
    const isOverlay = (el) => {
        if (el.getAttribute('role') === 'dialog' || el.getAttribute('aria-modal') === 'true') return true;
        const style = window.getComputedStyle(el);
        return style.position === 'fixed' || style.position === 'sticky';
    };
    const looksConsent = (el) => /(cookie|consent|t[ée]moin|traceur|privacy|confidentialit|donn[ée]es personnelles|personal data)/i
        .test(norm(el.innerText || '').slice(0, 1200));

    // Known consent-manager accept buttons are the most reliable.
    for (const selector of acceptSelectors || []) {
        let el = null;
        try { el = document.querySelector(selector); } catch (error) { continue; }
        if (usable(el)) return click(el, '', 'accept');
    }

    const containers = new Map();
    for (const selector of bannerSelectors || []) {
        const known = (knownBannerSelectors || []).includes(selector);
        let nodes = [];
        try { nodes = Array.from(document.querySelectorAll(selector)); } catch (error) { continue; }
        for (const el of nodes) {
            if (!visible(el)) continue;
            if (!containers.has(el)) containers.set(el, known);
            else if (known) containers.set(el, true);
        }
    }

    // Prefer an accept control inside a visible consent banner, then a close
    // control. A bare "Accepter" is only used inside a known consent manager;
    // a generic container must be an overlay that talks about consent.
    let best = null;
    for (const [container, known] of containers) {
        if (!known && (!isOverlay(container) || !looksConsent(container))) continue;
        const labels = known ? accept : strongAccept;
        const controls = Array.from(container.querySelectorAll(
            'button, a, [role="button"], input[type="button"], input[type="submit"]'
        ));
        for (const el of controls) {
            if (!usable(el)) continue;
            const label = norm(el.innerText || el.value || el.getAttribute('aria-label'));
            if (!label || label.length > 60) continue;
            const lower = label.toLowerCase();
            let score = 0;
            let action = '';
            if (labels.some((text) => lower === text)) { score = 4; action = 'accept'; }
            else if (labels.some((text) => text.length > 2 && lower.includes(text))) { score = 3; action = 'accept'; }
            else if (close.some((text) => lower === text)) { score = 2; action = 'close'; }
            else if (close.some((text) => text.length > 2 && lower.includes(text))) { score = 1; action = 'close'; }
            if (!score) continue;
            const rect = el.getBoundingClientRect();
            const area = rect.width * rect.height;
            if (!best || score > best.score || (score === best.score && area < best.area)) {
                best = { el, label, score, action, area };
            }
        }
    }
    if (best) return click(best.el, best.label, best.action);

    // Last resort: a close icon inside a known consent container.
    for (const [container, known] of containers) {
        if (!known && (!isOverlay(container) || !looksConsent(container))) continue;
        const controls = Array.from(container.querySelectorAll(
            'button, a, [role="button"], [aria-label], [title]'
        ));
        for (const el of controls) {
            if (!usable(el)) continue;
            const label = norm(el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('title'));
            const lower = label.toLowerCase();
            const isClose = close.some((text) => lower === text)
                || /(fermer|close|dismiss)/.test(lower)
                || ['×', '✕', 'x'].includes(lower);
            if (isClose) return click(el, label, 'close');
        }
    }

    // A consent manager can leave a full-page overlay with no button. Hide
    // only the known banner roots, never generic page content.
    let hidden = 0;
    for (const selector of knownBannerSelectors || []) {
        for (const el of document.querySelectorAll(selector)) {
            if (!visible(el)) continue;
            el.style.setProperty('display', 'none', 'important');
            hidden += 1;
        }
    }
    if (hidden) {
        document.body.style.removeProperty('overflow');
        document.documentElement.style.removeProperty('overflow');
        return { text: 'cookie banner', action: 'hidden' };
    }
    return null;
}"""

_COOKIE_HIDE_SCRIPT = r"""
(selectors) => {
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none'
            && style.visibility !== 'hidden';
    };
    let count = 0;
    for (const selector of selectors || []) {
        for (const el of document.querySelectorAll(selector)) {
            if (!visible(el)) continue;
            el.style.setProperty('display', 'none', 'important');
            count += 1;
        }
    }
    if (count) {
        document.body.style.removeProperty('overflow');
        document.documentElement.style.removeProperty('overflow');
    }
    return count;
}"""

_SCROLL_DOWN_SCRIPT = r"""
(step) => {
    const amount = Math.max(200, Number(step) || 520);
    const rootTop = () => window.scrollY
        || document.documentElement.scrollTop
        || document.body.scrollTop
        || 0;
    const before = rootTop();
    const inner = [];
    const nodes = Array.from(document.querySelectorAll('#app, #app div, #app main, #app section'));
    for (const el of nodes) {
        const style = window.getComputedStyle(el);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll')
                && el.scrollHeight > el.clientHeight + 10) {
            inner.push([el, el.scrollTop]);
            el.scrollBy({ top: amount, behavior: 'instant' });
        }
    }
    window.scrollBy({ top: amount, behavior: 'instant' });
    let moved = Math.abs(rootTop() - before) > 0.5;
    for (const [el, top] of inner) {
        if (Math.abs(el.scrollTop - top) > 0.5) moved = true;
    }
    return moved;
}
"""

_SCROLL_TOP_SCRIPT = r"""
() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' });
    const root = document.scrollingElement || document.documentElement;
    if (root) root.scrollTop = 0;
    if (document.body) document.body.scrollTop = 0;
    for (const el of document.querySelectorAll('#app, #app div, #app main, #app section')) {
        const style = window.getComputedStyle(el);
        if (style.overflowY === 'auto' || style.overflowY === 'scroll') el.scrollTop = 0;
    }
}
"""

# Read the real radio/checkbox state after a text click. A text click can land
# on a label or a card without selecting the input, leaving Valider disabled.
_ANSWER_STATE_SCRIPT = r"""
({ id, text }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const idStr = (id === null || id === undefined) ? '' : String(id);
    const target = norm(text).toLowerCase();
    const inputs = Array.from(document.querySelectorAll('input[type="radio"], input[type="checkbox"]'));
    let input = idStr ? inputs.find((item) => String(item.value) === idStr) : null;
    if (!input && target) {
        const cards = Array.from(document.querySelectorAll(
            '#app label, #app [role="radio"], #app [role="checkbox"], #app button'
        )).filter((card) => {
            const label = norm(card.innerText || '').toLowerCase();
            return label && (label === target || label.includes(target) || target.includes(label));
        });
        cards.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
        const match = cards[0];
        if (match) {
            const aria = match.getAttribute('aria-checked') || match.getAttribute('aria-selected');
            if (aria === 'true') return true;
            if (aria === 'false') return false;
            const cls = String(match.className || '').toLowerCase();
            if (/(^|\s)(selected|checked)(\s|$)/.test(cls)) return true;
            input = match.querySelector('input[type="radio"], input[type="checkbox"]');
            if (!input) return null;
        }
    }
    if (!input) return null;
    if (input.checked) return true;
    const holder = input.closest('label, [role="radio"], [role="checkbox"]');
    if (holder) {
        const aria = holder.getAttribute('aria-checked') || holder.getAttribute('aria-selected');
        if (aria === 'true') return true;
        if (aria === 'false') return false;
        const cls = String(holder.className || '').toLowerCase();
        if (/(^|\s)(selected|checked|active)(\s|$)/.test(cls)) return true;
    }
    return false;
}"""

# Count blank slots and how many hold an answer word. Fill-in-the-blank and
# sorting slides have no radio or checkbox inputs, so their answers are checked
# here instead of by selected_answer_count().
_FILLED_BLANKS_SCRIPT = r"""
({ words }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const wanted = (words || []).map((item) => norm(item).toLowerCase()).filter(Boolean);
    const placeholder = /^[_.\-\u2026()\[\]\s?]*$/;
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 4 && rect.height >= 4
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    // Real GlobalExam "Choose the corresponding term(s)" slides (seen live on
    // 3.7.40): each blank is a visible [data-name="user-answer-container"] span
    // and the word pool is [data-name="exam-answer-container"] with one
    // draggable button per word.  The generic dashed-border scan below also
    // caught decoy elements elsewhere on the page (11 "blanks" for 3 real
    // ones), so the answer never counted as complete.
    const siteBlanks = Array.from(document.querySelectorAll('[data-name="user-answer-container"]')).filter(visible);
    if (siteBlanks.length) {
        let filled = 0;
        const empty = [];
        const filledWords = [];
        for (let index = 0; index < siteBlanks.length; index += 1) {
            const el = siteBlanks[index];
            const text = norm(el.innerText || el.textContent || '');
            if (!text || placeholder.test(text)) {
                empty.push(index);
                continue;
            }
            filled += 1;
            filledWords.push(text.toLowerCase());
        }
        const poolButtons = Array.from(
            document.querySelectorAll('[data-name="exam-answer-container"] button')
        ).filter((el) => visible(el) && !el.closest('[data-name="user-answer-container"]'));
        return {
            detected: true,
            filled: filled,
            total: siteBlanks.length,
            empty: empty,
            filled_words: filledWords,
            pool: poolButtons.length,
            placed: filled,
            pool_words: poolButtons.map((el) => norm(el.innerText || el.textContent || '').toLowerCase()).filter(Boolean),
        };
    }
    const blankLike = (el) => {
        if (el.hasAttribute('data-blank') || el.hasAttribute('data-slot')) return true;
        if (el.getAttribute('contenteditable') === 'true') return true;
        const marker = (String(el.className || '') + ' '
            + String(el.id || '') + ' '
            + String(el.getAttribute('data-testid') || '')).toLowerCase();
        if (/(option|bank|choice|chip|token)/.test(marker)) return false;
        if (el.getAttribute('draggable') === 'true') return false;
        if (/(^|[^a-z])(blank|blanks|gap|slot|dropzone|drop-zone|drop_zone|answer-slot|answer_slot)([^a-z]|$)/.test(marker)) {
            return true;
        }
        const style = window.getComputedStyle(el);
        return [style.borderTopStyle, style.borderRightStyle, style.borderBottomStyle, style.borderLeftStyle]
            .some((value) => value === 'dashed' || value === 'dotted');
    };
    const scope = document.querySelector(
        '[data-question-id], [data-question], .question, .question-container, .exam-question, .quiz-question, [class*="question"]'
    ) || document.querySelector('#app') || document.body;
    if (!scope) return { detected: false, filled: 0, total: 0 };
    const candidates = Array.from(scope.querySelectorAll('*')).filter((el) => {
        if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) return false;
        if (!visible(el) || !blankLike(el)) return false;
        const raw = String(el.innerText || el.textContent || '');
        if (raw.length > 80) return false;
        return true;
    });
    const leaves = candidates.filter((el) => !candidates.some(
        (other) => other !== el && el.contains(other)
    ));
    let filled = 0;
    const empty = [];
    const filledWords = [];
    for (let index = 0; index < leaves.length; index += 1) {
        const el = leaves[index];
        const input = el.matches('input, textarea, select')
            ? el
            : el.querySelector('input:not([type="hidden"]), textarea, select');
        const text = norm(input ? (input.value || '') : (el.innerText || el.textContent || ''));
        if (!text || placeholder.test(text)) {
            empty.push(index);
            continue;
        }
        const lower = text.toLowerCase();
        if (wanted.length && !wanted.some((word) => lower === word || lower.includes(word) || word.includes(lower))) {
            empty.push(index);
            continue;
        }
        filled += 1;
        filledWords.push(lower);
    }
    return {
        detected: leaves.length > 0,
        filled,
        total: leaves.length,
        empty,
        filled_words: filledWords,
    };
}
"""

# Word-ordering / sentence-building slides: the dashed answer box holds the
# placed tiles and the word pool holds the tiles that remain to place.  A
# question is complete only when no pool tile remains and every word sits in
# the box in the sentence order.
_WORD_ORDER_STATE_SCRIPT = r"""
({ words }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const wanted = (words || [])
        .map((item) => norm(item).toLowerCase())
        .filter(Boolean);
    const stripTile = (value) => norm(value).replace(/^\d+\s*/, '').trim();
    const tileKey = (el) => stripTile(el.innerText || el.textContent || '').toLowerCase();
    const matchesWanted = (el) => wanted.includes(tileKey(el));
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 4 && rect.height >= 4
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const chrome = 'header, nav, footer, [role="banner"], [role="navigation"], [role="contentinfo"], [role="dialog"], .cookie, [class*="cookie"], .modal, [class*="modal"]';
    const scope = document.querySelector(
        '[data-question-id], [data-question], .question, .question-container, .exam-question, .quiz-question, [class*="question"]'
    ) || document.querySelector('#app') || document.body;
    const empty = {
        detected: false,
        box_found: false,
        placed: 0,
        placed_words: [],
        total: wanted.length,
        pool: 0,
        pool_words: [],
        order_ok: false,
    };
    if (!scope) return empty;
    // Real GlobalExam fill-in-the-blank slides use several (2+) small
    // [data-name="user-answer-container"] drop zones in the sentence (class
    // includes "drop-zone"). That is a term-placement slide, not one word-order
    // box: leave it to the placement solver. A word-order slide keeps a single
    // box, so it still goes through the box logic below (seen live on 3.7.40).
    const siteBlankNodes = Array.from(
        scope.querySelectorAll('[data-name="user-answer-container"]')
    ).filter(visible);
    if (siteBlankNodes.length >= 2) return empty;
    document.querySelectorAll('[data-orbit-word-zone]').forEach((el) => {
        delete el.dataset.orbitWordZone;
        delete el.dataset.orbitWordIndex;
    });
    const nodes = Array.from(scope.querySelectorAll('*')).filter((el) => {
        if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) return false;
        if (el.closest(chrome)) return false;
        if (el.getAttribute('draggable') === 'true') return false;
        return visible(el);
    });
    const dashed = (el) => {
        const style = window.getComputedStyle(el);
        return [style.borderTopStyle, style.borderRightStyle, style.borderBottomStyle, style.borderLeftStyle]
            .some((value) => value === 'dashed' || value === 'dotted');
    };
    const boxLike = (el) => {
        if (el.getAttribute('draggable') === 'true') return false;
        const marker = (String(el.className || '') + ' '
            + String(el.id || '') + ' '
            + String(el.getAttribute('data-testid') || '') + ' '
            + String(el.getAttribute('role') || '')).toLowerCase();
        if (/(dropzone|drop-zone|drop_zone|answer-zone|answer_zone|answer-box|answer_box|ordering-zone|sort-zone|zone-reponse|zone de reponse|target-zone)/.test(marker)) {
            return true;
        }
        const rect = el.getBoundingClientRect();
        return dashed(el) && rect.width >= 120 && rect.height >= 50;
    };
    let box = null;
    let boxArea = 0;
    for (const el of nodes) {
        if (!boxLike(el)) continue;
        const rect = el.getBoundingClientRect();
        const raw = norm(el.innerText || el.textContent || '');
        if (raw.length > 300) continue;
        const area = rect.width * rect.height;
        if (area > boxArea) {
            box = el;
            boxArea = area;
        }
    }
    if (!box) return empty;
    const leafTiles = (root) => {
        const matches = Array.from(root.querySelectorAll('*')).filter((el) => {
            if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) return false;
            if (el.closest(chrome)) return false;
            if (el.getAttribute('draggable') === 'true') return false;
            if (!visible(el)) return false;
            const text = norm(el.innerText || el.textContent || '');
            if (!text || text.length > 80) return false;
            return matchesWanted(el);
        });
        return matches.filter((el) => !matches.some((other) => other !== el && el.contains(other)));
    };
    const placedWords = [];
    leafTiles(box).forEach((el, index) => {
        el.dataset.orbitWordZone = 'box';
        el.dataset.orbitWordIndex = String(index);
        placedWords.push(tileKey(el));
    });
    const poolWords = [];
    leafTiles(scope).forEach((el) => {
        if (box.contains(el) || el.contains(box)) return;
        el.dataset.orbitWordZone = 'pool';
        el.dataset.orbitWordIndex = String(poolWords.length);
        poolWords.push(tileKey(el));
    });
    const orderOk = placedWords.length > 0
        && placedWords.every((word, index) => word === wanted[index]);
    return {
        detected: true,
        box_found: true,
        placed: placedWords.length,
        placed_words: placedWords,
        total: wanted.length,
        pool: poolWords.length,
        pool_words: poolWords,
        order_ok: orderOk,
    };
}
"""

_WORD_ORDER_CLICK_SCRIPT = r"""
({ word, zone, index }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const stripTile = (value) => norm(value).replace(/^\d+\s*/, '').trim();
    const target = norm(word).toLowerCase();
    const nodes = Array.from(
        document.querySelectorAll('[data-orbit-word-zone="' + zone + '"]')
    ).filter((el) => !el.dataset.botUsed);
    let matches = [];
    if (index !== null && index !== undefined) {
        matches = nodes.filter(
            (el) => Number(el.dataset.orbitWordIndex) === Number(index)
        );
    } else {
        matches = nodes.filter(
            (el) => stripTile(el.innerText || el.textContent || '').toLowerCase() === target
        );
    }
    if (!matches.length) return null;
    const exact = norm(word);
    matches.sort((a, b) => {
        const aText = norm(a.innerText || a.textContent || '');
        const bText = norm(b.innerText || b.textContent || '');
        const aExact = aText === exact;
        const bExact = bText === exact;
        if (aExact !== bExact) return aExact ? -1 : 1;
        return Number(a.dataset.orbitWordIndex || 0) - Number(b.dataset.orbitWordIndex || 0);
    });
    const best = matches[0];
    best.dataset.botUsed = 'true';
    best.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
    const rect = best.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) return null;
    return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
}
"""

# Match-the-phrases slides: each row has a left phrase, an arrow and a dashed
# answer box; a pool of tiles sits below.  The state script finds every box and
# its left phrase by position, so it works with any number of rows.
_MATCHING_STATE_SCRIPT = r"""
() => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const empty = {
        detected: false,
        boxes: [],
        left: [],
        tiles: [],
        total_boxes: 0,
        filled_count: 0,
        complete: false,
    };
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 2 && rect.height >= 2
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const chrome = 'header, nav, footer, [role="banner"], [role="navigation"], [role="contentinfo"], [role="dialog"], .cookie, [class*="cookie"], .modal, [class*="modal"]';
    const scope = document.querySelector(
        '[data-question-id], [data-question], .question, .question-container, .exam-question, .quiz-question, [class*="question"]'
    ) || document.querySelector('#app') || document.body;
    if (!scope) return empty;
    document.querySelectorAll('[data-orbit-match]').forEach((el) => {
        delete el.dataset.orbitMatch;
        delete el.dataset.orbitMatchIndex;
    });
    const nodes = Array.from(scope.querySelectorAll('*')).filter((el) => {
        if (['SCRIPT', 'STYLE', 'SVG', 'PATH', 'BR', 'HR'].includes(el.tagName)) return false;
        if (el.closest(chrome)) return false;
        return visible(el);
    });
    const dashed = (el) => {
        const style = window.getComputedStyle(el);
        return [style.borderTopStyle, style.borderRightStyle, style.borderBottomStyle, style.borderLeftStyle]
            .some((value) => value === 'dashed' || value === 'dotted');
    };
    const boxLike = (el) => {
        if (el.getAttribute('draggable') === 'true') return false;
        const marker = (String(el.className || '') + ' '
            + String(el.id || '') + ' '
            + String(el.getAttribute('data-testid') || '') + ' '
            + String(el.getAttribute('role') || '')).toLowerCase();
        if (/(dropzone|drop-zone|drop_zone|answer-box|answer_box|match-box|match_box|matching-box|target-zone|zone-reponse|emplacement)/.test(marker)) {
            return true;
        }
        const rect = el.getBoundingClientRect();
        return dashed(el) && rect.width >= 50 && rect.height >= 18;
    };
    let boxEls = nodes.filter(boxLike);
    // Keep the innermost dashed boxes so a wrapper around all rows is ignored.
    boxEls = boxEls.filter((el) => !boxEls.some((other) => other !== el && el.contains(other)));
    if (!boxEls.length) return empty;
    const rectOf = (el) => el.getBoundingClientRect();
    boxEls.sort((a, b) => {
        const ra = rectOf(a);
        const rb = rectOf(b);
        if (Math.abs(ra.top - rb.top) > 8) return ra.top - rb.top;
        return ra.left - rb.left;
    });
    const excluded = /^(passer|skip|valider|validate|soumettre|submit|suivant|next|continuer|continue|terminer|finish|précédent|precedent|previous|voir|résultats|resultats|results?)(\s|$|[>›»→])/i;
    const placeholder = /^[_.\-\u2026()\[\]\s?]*$/;
    const textEls = nodes.filter((el) => {
        if (boxEls.some((box) => box === el || box.contains(el))) return false;
        const text = norm(el.innerText || el.textContent || '');
        if (!text || text.length > 200) return false;
        if (/^[→←↔>-]+$/.test(text)) return false;
        if (excluded.test(text)) return false;
        return true;
    });
    const textKey = new Map(textEls.map((el) => [el, norm(el.innerText || el.textContent || '').toLowerCase()]));
    const leaves = textEls.filter((el) => !textEls.some(
        (other) => other !== el && el.contains(other) && textKey.get(other) === textKey.get(el)
    ));
    const items = leaves.map((el) => {
        const rect = rectOf(el);
        return {
            el,
            text: norm(el.innerText || el.textContent || ''),
            rect,
            cx: rect.left + rect.width / 2,
            cy: rect.top + rect.height / 2,
        };
    });
    const boxes = boxEls.map((el, index) => {
        const rect = rectOf(el);
        const raw = norm(el.innerText || el.textContent || '');
        const filled = raw && !placeholder.test(raw) ? raw : '';
        el.dataset.orbitMatch = 'box';
        el.dataset.orbitMatchIndex = String(index);
        return { el, index, rect, text: filled };
    });
    const used = new Set();
    const left = [];
    for (const box of boxes) {
        let best = null;
        let bestScore = Infinity;
        const boxCy = box.rect.top + box.rect.height / 2;
        for (const item of items) {
            if (used.has(item.el)) continue;
            if (item.rect.right > box.rect.left + 16) continue;
            if (item.cy < box.rect.top - 30 || item.cy > box.rect.bottom + 30) continue;
            const gap = Math.max(0, box.rect.left - item.rect.right);
            const score = gap + Math.abs(item.cy - boxCy) * 2;
            if (score < bestScore) {
                bestScore = score;
                best = item;
            }
        }
        if (!best) continue;
        used.add(best.el);
        best.el.dataset.orbitMatch = 'left';
        best.el.dataset.orbitMatchIndex = String(box.index);
        left.push({ index: box.index, text: best.text, box_index: box.index });
    }
    const boxesBottom = Math.max(...boxes.map((box) => box.rect.bottom));
    const tileItems = items
        .filter((item) => !used.has(item.el) && item.cy > boxesBottom - 4)
        .sort((a, b) => (Math.abs(a.cy - b.cy) > 8 ? a.cy - b.cy : a.cx - b.cx));
    const tiles = tileItems.map((item, index) => {
        item.el.dataset.orbitMatch = 'tile';
        item.el.dataset.orbitMatchIndex = String(index);
        return { index, text: item.text };
    });
    const boxList = boxes.map((box) => ({
        index: box.index,
        text: box.text,
        empty: !box.text,
    }));
    const filledCount = boxList.filter((box) => !box.empty).length;
    return {
        detected: boxList.length > 0 && left.length > 0,
        boxes: boxList,
        left,
        tiles,
        total_boxes: boxList.length,
        filled_count: filledCount,
        complete: boxList.length > 0 && filledCount >= boxList.length,
    };
}
"""

_MATCHING_POINT_SCRIPT = r"""
({ role, index }) => {
    const el = document.querySelector(
        '[data-orbit-match="' + role + '"][data-orbit-match-index="' + Number(index) + '"]'
    );
    if (!el) return null;
    el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) return null;
    return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
}
"""

_SCORE_PROBE_SCRIPT = r"""
() => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 4 && rect.height >= 4
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const cardOf = (el) => el.closest(
        '[data-answer-id], [data-id], li, label, [role="radio"], [role="checkbox"], .answer, .answer-item'
    ) || el;
    const seen = new Set();
    let correct = 0;
    let incorrect = 0;
    const mark = (el, wrong) => {
        if (!el || !visible(el)) return;
        const card = cardOf(el);
        if (!card || seen.has(card)) return;
        seen.add(card);
        if (wrong) incorrect += 1;
        else correct += 1;
    };
    const selectors = [
        '[data-correct="true"]', '[data-incorrect="true"]',
        '[data-result="correct"]', '[data-result="incorrect"]',
        '[data-answer-result="correct"]', '[data-answer-result="incorrect"]',
        '.correct', '.incorrect', '.is-correct', '.is-incorrect',
        '.right-answer', '.wrong-answer', '.answer-correct', '.answer-incorrect',
        '.bonne-reponse', '.mauvaise-reponse'
    ];
    for (const selector of selectors) {
        let nodes = [];
        try { nodes = Array.from(document.querySelectorAll(selector)); } catch (error) { continue; }
        for (const el of nodes) {
            const marker = (selector + ' ' + String(el.className || '') + ' ' + String(el.getAttribute('aria-label') || '')).toLowerCase();
            mark(el, /incorrect|wrong|mauvaise|faux|error/.test(marker));
        }
    }
    const correctWords = new Set(['correct', 'right', 'bonne réponse', 'bonne reponse', 'réussi', 'reussi']);
    const wrongWords = new Set(['incorrect', 'wrong', 'mauvaise réponse', 'mauvaise reponse', 'faux', 'raté', 'rate']);
    for (const el of document.querySelectorAll('#app [aria-label], #app [title], #app span, #app div')) {
        const label = norm(el.getAttribute('aria-label') || el.getAttribute('title') || '');
        const text = norm(el.innerText || el.textContent || '');
        if (correctWords.has(label) || correctWords.has(text)) mark(el, false);
        else if (wrongWords.has(label) || wrongWords.has(text)) mark(el, true);
    }
    const total = correct + incorrect;
    return { available: total > 0, correct, total };
}"""

_CLICK_ANSWER_INPUT_SCRIPT = r"""
({ id, text }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const idStr = (id === null || id === undefined) ? '' : String(id);
    const target = norm(text).toLowerCase();
    const inputs = Array.from(document.querySelectorAll('input[type="radio"], input[type="checkbox"]'));
    let input = idStr ? inputs.find((item) => String(item.value) === idStr) : null;
    if (!input && target) {
        const cards = Array.from(document.querySelectorAll(
            '#app label, #app [role="radio"], #app [role="checkbox"], #app button'
        )).filter((card) => {
            const label = norm(card.innerText || '').toLowerCase();
            return label && (label === target || label.includes(target) || target.includes(label));
        });
        cards.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
        const match = cards[0];
        if (match) input = match.querySelector('input[type="radio"], input[type="checkbox"]');
    }
    if (!input || input.disabled) return false;
    if (!input.checked) input.click();
    return true;
}"""


class BrowserCandidate:
    """An installed, Playwright-drivable browser."""

    def __init__(self, name, app_path, kind, value):
        self.name = name
        self.app_path = app_path
        self.kind = kind
        self.value = value

    @property
    def executable_path(self):
        if self.kind == "path":
            return self.app_path
        if self.kind != "executable":
            return None
        return os.path.join(self.app_path, "Contents", "MacOS", self.value)

    def launch_options(self):
        if self.kind == "channel":
            return {"channel": self.value}
        return {"executable_path": self.executable_path}

    def __repr__(self):
        return f"BrowserCandidate(name={self.name!r}, kind={self.kind!r})"


def mac_browser_candidates(applications_dir=APPLICATIONS_DIR):
    candidates = []
    for name, bundle, kind, value in MAC_BROWSER_BUNDLES:
        app_path = os.path.join(applications_dir, f"{bundle}.app")
        candidates.append(BrowserCandidate(name, app_path, kind, value))
    return candidates


def windows_browser_candidates(
    program_files=None, program_files_x86=None, local_appdata=None, home=None
):
    """Chrome, Edge and Brave install locations on Windows.

    The first existing path wins; every candidate is launched through
    ``executable_path`` so an unusual install folder still works when listed in
    one of the standard roots.
    """
    environ = os.environ
    home = os.path.expanduser("~") if home is None else str(home)
    roots = []
    for root in (
        program_files or environ.get("ProgramFiles"),
        program_files_x86 or environ.get("ProgramFiles(x86)"),
    ):
        if root:
            roots.append(root)
    local = local_appdata or environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
    roots.append(local)

    candidates = []
    for name, relatives in (
        ("Google Chrome", WINDOWS_CHROME_PATHS),
        ("Microsoft Edge", WINDOWS_EDGE_PATHS),
        ("Brave Browser", WINDOWS_BRAVE_PATHS),
    ):
        for root in roots:
            for relative in relatives:
                path = os.path.join(root, relative)
                candidates.append(BrowserCandidate(name, path, "path", None))
    return candidates


def detect_installed_browsers(exists=os.path.exists, candidates=None, is_mac=None, is_windows=None):
    """Installed supported browsers, in preference order.

    Channel-based browsers are probed through their .app bundle; Brave is launched
    by executable path, so the binary itself (not just the bundle) must exist.
    """
    is_mac = IS_MAC if is_mac is None else is_mac
    is_windows = IS_WINDOWS if is_windows is None else is_windows
    if candidates is None:
        if is_mac:
            candidates = mac_browser_candidates()
        elif is_windows:
            candidates = windows_browser_candidates()
        else:
            candidates = []
    installed = []
    seen = set()
    for candidate in candidates:
        probe = candidate.executable_path or candidate.app_path
        if candidate.name in seen or not exists(probe):
            continue
        seen.add(candidate.name)
        installed.append(candidate)
    return installed


def chromium_cache_dirs(environ=None, home=None, is_mac=None, is_windows=None):
    """Directories where Playwright keeps downloaded browsers."""
    environ = os.environ if environ is None else environ
    home = os.path.expanduser("~") if home is None else home
    is_mac = IS_MAC if is_mac is None else is_mac
    is_windows = IS_WINDOWS if is_windows is None else is_windows

    override = (environ.get("PLAYWRIGHT_BROWSERS_PATH") or "").strip()
    if override and override != "0":
        return [override]
    if override == "0":
        package_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        return [os.path.join(package_root, ".local-browsers")]
    if is_mac:
        return [os.path.join(home, "Library", "Caches", "ms-playwright")]
    if is_windows:
        local = environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        return [os.path.join(local, "ms-playwright")]
    return [os.path.join(home, ".cache", "ms-playwright")]


def playwright_chromium_installed(directories=None, listdir=os.listdir, isdir=os.path.isdir):
    directories = directories if directories is not None else chromium_cache_dirs()
    for directory in directories:
        try:
            entries = listdir(directory)
        except OSError:
            continue
        for entry in entries:
            if entry.startswith(CHROMIUM_BUNDLE_PREFIXES) and isdir(os.path.join(directory, entry)):
                return True
    return False


def browser_status_message(installed, chromium_ready):
    """User-facing status shown before the engine starts."""
    if installed:
        names = ", ".join(candidate.name for candidate in installed)
        return i18n.t("engine.browser_detected", names=names)
    if chromium_ready:
        return i18n.t("engine.chromium_ready")
    return i18n.t("engine.no_browser")


def select_browser_page(pages, start_url):
    """Pick the page matching the start URL instead of always pages[0]."""
    items = [page for page in (pages or []) if page is not None]
    if not items:
        return None
    wanted = str(start_url or "").strip().rstrip("/")
    if wanted:
        wanted_base = wanted.split("?", 1)[0].rstrip("/")
        for page in items:
            url = str(getattr(page, "url", "") or "").strip()
            if not url:
                continue
            clean = url.rstrip("/")
            if clean == wanted or clean.startswith(wanted + "/") or clean.split("?", 1)[0].rstrip("/") == wanted_base:
                return page
        wanted_origin = wanted.split("://", 1)[0] + "://" + wanted.split("://", 1)[1].split("/", 1)[0] if "://" in wanted else ""
        if wanted_origin:
            for page in items:
                url = str(getattr(page, "url", "") or "").strip()
                if url.startswith(wanted_origin):
                    return page
    for page in items:
        url = str(getattr(page, "url", "") or "").strip().lower()
        if url and not url.startswith(("about:", "chrome:", "chrome-error:", "devtools:")):
            return page
    return items[0]


def build_launch_plan(profile_dir, browser_args, installed, chromium_ready, headless=False):
    """Ordered launch attempts; hidden mode prefers Playwright Chromium."""
    viewport = dict(DESKTOP_VIEWPORT)
    hidden = bool(headless)
    plan = []
    for candidate in installed:
        options = {
            "user_data_dir": profile_dir,
            "headless": hidden,
            "viewport": viewport,
            "args": browser_args,
            "timeout": 15000,
        }
        options.update(candidate.launch_options())
        plan.append((f"{candidate.name} (persistent)", options, True))
    if chromium_ready:
        plan.append((
            "Playwright Chromium (persistent)",
            {
                "user_data_dir": profile_dir,
                "headless": hidden,
                "viewport": viewport,
                "args": browser_args,
                "timeout": 15000,
            },
            True,
        ))
        plan.append((
            "Playwright Chromium (clean)",
            {"headless": hidden, "args": browser_args, "timeout": 15000},
            False,
        ))
    if hidden:
        # Chromium's headless mode is the most reliable choice for an
        # invisible session; installed browsers stay as fallbacks.
        plan.sort(key=lambda item: 0 if "Chromium" in item[0] else 1)
    return plan


# =====================================================================
# PAGE SELECTOR HEALTH
# =====================================================================
# The solver depends on these stable anchors rather than on the current Vue
# markup. If GlobalExam ships a redesign, the setup log says which anchor is
# missing before a batch silently stops finding answers.
SELECTOR_ANCHORS = {
    "app": "#app",
    "buttons": "button, [role='button']",
    "answers": "label, input, select, textarea, [contenteditable='true']",
    "images": "#app img",
}


OPTIONAL_SELECTORS = ("images",)


def missing_selectors(report):
    """Names of required anchors that matched nothing in the last probe.

    Images are optional: text-only slides legitimately have none.
    """
    return [
        name
        for name, count in (report or {}).items()
        if not count and name not in OPTIONAL_SELECTORS
    ]


async def probe_selectors(page, anchors=None):
    """Count each anchor on the live page; a dead page gives an empty report."""
    anchors = dict(anchors or SELECTOR_ANCHORS)
    try:
        counts = await page.evaluate(
            """(selectors) => selectors.map((selector) => {
                try { return document.querySelectorAll(selector).length; }
                catch (error) { return 0; }
            })""",
            list(anchors.values()),
        )
    except Exception:
        return {}
    if not isinstance(counts, (list, tuple)):
        return {}
    return {
        name: max(0, int(count or 0))
        for name, count in zip(anchors.keys(), counts)
    }


# =====================================================================
# CHROMIUM BOOTSTRAP
# =====================================================================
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


def install_playwright_chromium(log_callback, timeout=1800, runner=subprocess.run):
    """One-time Chromium download for machines without a supported browser."""
    argv = playwright_driver_command()
    if not argv:
        log_callback("[WARNING] " + i18n.t("engine.driver_missing"))
        return False
    log_callback(i18n.t("engine.setup_installing"))
    try:
        completed = runner(
            argv + ["install", "chromium"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            **proc.hidden_kwargs(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log_callback("[WARNING] " + i18n.t("engine.chromium_impossible", error=exc))
        return False
    if getattr(completed, "returncode", 1) != 0:
        lines = (completed.stderr or completed.stdout or "").strip().splitlines()
        details = " | ".join(lines[-2:]) if lines else f"code {completed.returncode}"
        log_callback("[WARNING] " + i18n.t("engine.chromium_failed", detail=details))
        return False
    log_callback(i18n.t("engine.chromium_installed"))
    return True


def ensure_browser(log_callback, status_callback=None, is_mac=None, installer=None):
    """Return ``(installed, chromium_ready)``, installing Chromium when needed.

    Detection is platform-aware and runs on macOS and Windows; ``is_mac`` is
    accepted for older callers and no longer gates the probe.
    """
    installer = installer or install_playwright_chromium
    installed = detect_installed_browsers()
    chromium_ready = playwright_chromium_installed()
    if installed or chromium_ready:
        return installed, chromium_ready

    log_callback("[SETUP] " + browser_status_message(installed, chromium_ready))
    if status_callback:
        status_callback(i18n.t("engine.installing_status"))
    installer(log_callback)
    return installed, playwright_chromium_installed()


# =====================================================================
# PROFILE LOCKS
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


def profile_directory(base=None, is_mac=None):
    """Platform-specific Chromium profile, kept apart from the other OS family."""
    base = PROFILE_DIR if base is None else base
    is_mac = IS_MAC if is_mac is None else is_mac
    return base + ("_mac" if is_mac else "_win")


def write_engine_error(error, path=None, context=None):
    """Persist one unexpected engine failure so support can read it after a restart.

    The current process only holds ``engine_error`` in memory; if the user
    restarts the app or closes the window before exporting a support bundle, the
    cause was lost. This small JSON file is the durable copy. It never contains
    exam content.
    """
    destination = path or ENGINE_ERROR_PATH
    payload = {
        "format": 1,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "version": CURRENT_VERSION,
        "type": type(error).__name__ if not isinstance(error, str) else "EngineError",
        "message": str(error or "")[:2000],
        "traceback": "".join(traceback.format_exception(error))[-4000:]
        if isinstance(error, BaseException)
        else "",
    }
    if isinstance(context, dict):
        payload.update(
            {str(key): value for key, value in context.items() if isinstance(value, (str, int, float, bool, dict, list, type(None)))}
        )
    try:
        directory = os.path.dirname(destination) or "."
        os.makedirs(directory, exist_ok=True)
        temporary = destination + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    except OSError:
        return False
    return True


def read_engine_error(path=None):
    """Load the last persisted engine failure, or ``None``."""
    try:
        with open(path or ENGINE_ERROR_PATH, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def clear_engine_error(path=None):
    """Drop the durable failure once a new session starts cleanly or retries."""
    try:
        os.unlink(path or ENGINE_ERROR_PATH)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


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


# =====================================================================
# PLAYWRIGHT ENGINE CONTROLLER
# =====================================================================
ENGINE_MAX_RESTARTS = 2
ENGINE_RESTART_BASE_DELAY = 2.0
ENGINE_RESTART_MAX_DELAY = 10.0
# A browser that stayed usable for this long earns a fresh retry budget.
ENGINE_STABLE_SECONDS = 60.0
CDP_ATTACH_TIMEOUT = 12.0
CDP_ATTACH_POLL = 0.5
CDP_CONNECT_TIMEOUT_MS = 2500

# Playwright raises these when its Node driver process disappears (a temporary
# launch race, a killed helper, a sleeping Mac, a dropped pipe). They are safe to
# retry with a fresh driver; configuration and permission errors are not.
TRANSIENT_ENGINE_MARKERS = (
    "connection closed while reading from the driver",
    "connection closed",
    "playwright was closed",
    "target page, context or browser has been closed",
    "target closed",
    "browser has been closed",
    "browser closed",
    "websocket",
    "socket hang up",
    "econnreset",
    "epipe",
    "protocol error",
    "cdp endpoint",
    "debugging endpoint",
    # A navigation, reload or slow page must restart the session, not stop
    # the batch with a fatal error.
    "execution context was destroyed",
    "most likely because of a navigation",
    "frame was detached",
    "timeout",
    "timed out",
    "net::err",
    "err_connection",
    "err_timed_out",
    "err_aborted",
    "page crashed",
    "target crashed",
    "browser disconnected",
    "peerconnectionclosed",
    "cannot find context with specified id",
    "session closed",
)

# Automatic recovery before a batch is allowed to stop.
GUARD_RECOVERY_MAX_ATTEMPTS = 3
ACTIVITY_OPEN_RETRIES = 5
BATCH_RECOVERY_MAX_ATTEMPTS = 3
RECOVERY_WAIT_SECONDS = 3.0
RECOVERY_WAIT_MAX_SECONDS = 15.0

STOP_REASON_KEYS = {
    "activity": "engine.stop_reason.activity",
    "logged_out": "engine.stop_reason.logged_out",
    "stuck": "engine.stop_reason.stuck",
    "unknown_popup": "engine.stop_reason.unknown_popup",
    "answer": "engine.stop_reason.answer",
    "validation": "engine.stop_reason.validation",
    "selector": "engine.stop_reason.selector",
    "placement": "engine.stop_reason.placement",
    "engine": "engine.stop_reason.engine",
    "next_activity": "engine.stop_reason.next_activity",
    "requested": "engine.stop_reason.requested",
}


class EngineRestartRequested(Exception):
    """Raised inside ``_run_engine`` when the user asks for a fresh driver."""


def engine_error_is_transient(message):
    """True when a new Playwright driver can plausibly fix the failure."""
    text = str(message or "").lower()
    return any(marker in text for marker in TRANSIENT_ENGINE_MARKERS)


def engine_restart_delay(attempt):
    """Bounded backoff before automatic restart number ``attempt`` (1-based)."""
    try:
        attempt = max(1, int(attempt))
    except (TypeError, ValueError):
        attempt = 1
    return min(ENGINE_RESTART_MAX_DELAY, ENGINE_RESTART_BASE_DELAY * (2 ** (attempt - 1)))


def engine_session_was_stable(ready_at, now=None, threshold=ENGINE_STABLE_SECONDS):
    """True when a browser session survived long enough to reset retries."""
    if ready_at is None:
        return False
    now = time.monotonic() if now is None else now
    try:
        return float(now) - float(ready_at) >= float(threshold)
    except (TypeError, ValueError):
        return False


class BotController:
    def __init__(
        self,
        log_callback,
        status_callback,
        progress_callback,
        telemetry_callback,
        ready_callback=None,
        event_callback=None,
        account_number=1,
        profile_dir=None,
        browser_name=None,
        debug_port=None,
        batch_state_path=None,
        start_url=None,
        cdp_port=None,
    ):
        self.log = log_callback
        self.set_status = status_callback
        self.set_progress = progress_callback
        self.update_telemetry = telemetry_callback
        self.ready_callback = ready_callback
        self.event_callback = event_callback
        # Multi mode gives each account its own profile, browser and port.
        self.account_number = account_number
        self.profile_dir = profile_dir
        self.browser_name = browser_name
        self.debug_port = debug_port
        self.batch_state_path = batch_state_path or BATCH_STATE_PATH
        self.start_url = start_url or "https://auth.global-exam.com/login"
        self.cdp_port = cdp_port
        self.browser_process = None

        self.current_props = None
        self.current_url = ""
        self.browser_ready = False
        self.running = False
        self.shutdown_requested = False
        self.restart_requested = False
        self.engine_alive = False
        self.engine_error = None
        self.recovering = False
        self.engine_ready_at = None
        self.resume_after_reconnect = False
        self.resume_url = None
        self.last_result_url = None
        self.completed_activities = 0
        self.batch_target = 0
        self.batch_id = ""
        self.restart_count = 0

        # Exact-slide resume: the last question seen in the current activity.
        # ``resume_question`` is the slide the next launch should reopen.
        self.current_question = 0
        self.current_part_id = None
        self.current_total_questions = 0
        self.resume_question = 0
        self.resume_slide_attempts = 0
        self.selector_report = {}
        self.answers_given = 0
        self.score_correct = 0
        self.score_total = 0
        self.score_available = False
        self._score_recorded_question = None
        self._progress_started_at = None
        self._last_progress_signature = None
        self._selector_checked_url = ""

        # Single-account runs use a hidden browser: the GlobalExam account is
        # signed in automatically from the app settings.  Multi mode attaches
        # to its own browser through CDP and is not changed by this flag.
        self.headless = True
        self.globalexam_email = ""
        self.globalexam_password = ""
        self._globalexam_login_attempted = False
        self._hidden_window_fallback = False
        self._fresh_props_url = None
        self.live_lock = threading.Lock()
        self.live_frame = None
        self.live_frame_at = 0.0
        self.live_action = ""
        self.live_action_at = 0.0
        self.live_capture_enabled = False
        self._live_capture_future = None

        self.target_activities = 5
        self.target_accuracy = 85
        self.time_per_activity_mins = 15
        self.authorized_email = ""
        self.auto_chain = True
        # Farm tab targets: stop after the chosen activities / score.
        # The time target is a limit for each activity, not for the batch.
        self.farm_activity_target = 0
        self.farm_score_target = 0.0
        self.farm_time_target_seconds = 0
        self._activity_started_at = None
        self._farm_time_skipped_url = ""
        self._farm_force_next_activity = False
        # Activities already counted in the current batch: the parcours must
        # never reopen them (on a result page or after a Farm time limit).
        self._batch_skip_ids = set()
        self._batch_skip_titles = set()
        # Human rhythm: fast keeps the old pacing, normal and prudent pause.
        self.rhythm_name = pacing.DEFAULT_RHYTHM
        self.rhythm = pacing.Rhythm(self.rhythm_name)

        self.loop = None
        self.page = None
        self.context = None
        self.browser = None
        # Injectable so recovery tests do not sleep for real.
        self._sleep = asyncio.sleep
        self._selector_failure = False
        self._last_resolution = None
        self._last_change_report = {}
        self._validation_click_failed = False
        self._validation_before_url = ""
        # True after a confirmed answer, False after a failed solve, None before.
        self._answer_registered = None
        # "placement" for fill-in-the-blank / sorting slides with no radio input.
        self._answer_kind = ""
        # Stop, do not skip guard (default on, copied from Réglages).
        self.stop_on_missing_answer = True
        # "Oeil de garde": watches for logged-out pages, stuck pages and
        # unknown pop-ups while a batch runs.  It stops the batch once.
        self.guard = guard.GuardWatch()
        self.guard_alert = None
        self.guard_dismiss_popup = False
        # A stop asked by a helper during a batch is first retried with a page
        # recovery. These fields keep the pending stop and its retry budget.
        self._defer_stop = False
        self._pending_stop = None
        self._recovery_key = ""
        self._recovery_attempts = 0
        self._guard_recovery_reason = ""
        self._guard_recovery_attempts = 0
        # Slide progress tracking inside one batch loop.
        self._last_solved_slide_key = ""
        self._solved_key_repeats = 0
        self._batch_stop_logged = False
        self._dom_question = ""
        # Wrong answers in the current activity.  A skipped question counts
        # as a wrong answer, like an intentional miss from the accuracy plan,
        # so the plan never adds deliberate errors on top of skipped questions.
        self._activity_wrong_answers = 0

    def set_rhythm(self, name):
        """Change the human rhythm; the next pause uses it at once."""
        self.rhythm_name = pacing.normalise_rhythm(name)
        self.rhythm.set_rhythm(self.rhythm_name)
        return self.rhythm_name

    def set_farm_target(self, activities=0, score=0.0, minutes=0):
        """Set the Farm tab target; zero fields are ignored when it runs."""
        target = farm.normalise_target(
            {"activities": activities, "score": score, "minutes": minutes}
        )
        self.farm_activity_target = target["activities"]
        self.farm_score_target = target["score"]
        self.farm_time_target_seconds = target["minutes"] * 60
        return target

    def clear_farm_target(self):
        """Forget the Farm target so the next normal batch keeps its own stop."""
        self.farm_activity_target = 0
        self.farm_score_target = 0.0
        self.farm_time_target_seconds = 0
        self._farm_time_skipped_url = ""
        self._farm_force_next_activity = False

    def has_farm_target(self):
        return bool(
            self.farm_activity_target > 0
            or self.farm_score_target > 0
            or self.farm_time_target_seconds > 0
        )

    def farm_activity_elapsed(self):
        """Seconds spent on the current activity (Farm time row)."""
        if self._activity_started_at is None:
            return 0.0
        return max(0.0, time.monotonic() - self._activity_started_at)

    def farm_time_limit_reached(self):
        """True when the current activity used its Farm time limit."""
        if not self.has_farm_target() or self.farm_time_target_seconds <= 0:
            return False
        return self.farm_activity_elapsed() >= self.farm_time_target_seconds - 1e-9

    def _farm_batch_decision(self, completed_activities, target_total):
        """Return the batch stop decision at a result page, or None to continue."""
        farm_state = (
            self.farm_progress(completed_activities)
            if self.has_farm_target()
            else None
        )
        farm_reached = bool(farm_state and farm_state["reached"])
        farm_limit = bool(
            farm_state
            and not farm_reached
            and completed_activities >= target_total
        )
        if not (completed_activities >= target_total or farm_reached or farm_limit):
            return None
        reason = (
            "farm_reached"
            if farm_reached
            else ("farm_limit" if farm_limit else "completed")
        )
        reported_target = target_total
        if farm_state is not None:
            if self.farm_activity_target > 0:
                reported_target = max(completed_activities, self.farm_activity_target)
            else:
                reported_target = completed_activities
        return {
            "reason": reason,
            "farm": farm_state,
            "reported_target": reported_target,
        }

    def farm_progress(self, completed=None, elapsed_seconds=None):
        """Return Farm progress values for the current batch counters."""
        if completed is None:
            completed = self.completed_activities
        if elapsed_seconds is None:
            elapsed_seconds = self.farm_activity_elapsed()
        score = farm.score_percent_from_counts(
            self.score_correct, self.score_total, self.score_available
        )
        return farm.progress(
            {
                "activities": self.farm_activity_target,
                "score": self.farm_score_target,
                "minutes": self.farm_time_target_seconds / 60.0,
            },
            completed=completed,
            score_percent=score,
            score_available=self.score_available,
            elapsed_seconds=elapsed_seconds,
        )

    # -- GlobalExam account and live view -------------------------------
    def set_globalexam_credentials(self, email, password):
        """Keep the GlobalExam login in memory only; never write the password."""
        self.globalexam_email = str(email or "").strip()
        self.globalexam_password = str(password or "")
        self._globalexam_login_attempted = False
        return self.has_globalexam_credentials()

    def clear_globalexam_credentials(self):
        self.globalexam_email = ""
        self.globalexam_password = ""
        self._globalexam_login_attempted = False

    def has_globalexam_credentials(self):
        return bool(
            str(getattr(self, "globalexam_email", "") or "").strip()
            and str(getattr(self, "globalexam_password", "") or "")
        )

    def report_live_action(self, text):
        """Remember the one line shown in the live Bot screen popup."""
        line = " ".join(str(text or "").replace("\r", " ").replace("\n", " ").split())
        if len(line) > 160:
            line = line[:159] + "…"
        with self.live_lock:
            self.live_action = line
            self.live_action_at = time.time()

    def _cancel_live_capture(self):
        future = getattr(self, "_live_capture_future", None)
        self._live_capture_future = None
        if future is not None:
            try:
                future.cancel()
            except Exception:
                pass

    def set_live_view_active(self, active):
        """Capture frames every second only while the live popup is open."""
        active = bool(active)
        self.live_capture_enabled = active
        if not active:
            self._cancel_live_capture()
            return
        loop = getattr(self, "loop", None)
        page = getattr(self, "page", None)
        if loop is None or not loop.is_running() or page is None:
            return
        if self._live_capture_future is not None and not self._live_capture_future.done():
            return
        try:
            self._live_capture_future = asyncio.run_coroutine_threadsafe(
                self._live_capture_loop(), loop
            )
        except Exception:
            self._live_capture_future = None

    async def _live_capture_loop(self):
        try:
            while (
                getattr(self, "live_capture_enabled", False)
                and not getattr(self, "shutdown_requested", False)
                and getattr(self, "page", None) is not None
            ):
                await self.capture_live_frame()
                await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        finally:
            self._live_capture_future = None

    async def capture_live_frame(self, timeout=3.0):
        """Grab one full-resolution PNG frame from the bot page.

        The live view shows the real page pixels and only downscales them.
        PNG keeps small text edges crisp; JPEG at low quality made them blocky.
        """
        page = getattr(self, "page", None)
        if page is None:
            return False
        timeout_ms = int(float(timeout) * 1000)
        attempts = (
            {"type": "png", "timeout": timeout_ms},
            {"type": "jpeg", "quality": 92, "timeout": timeout_ms},
            {"timeout": timeout_ms},
        )
        for options in attempts:
            try:
                try:
                    shot = page.screenshot(**options)
                except TypeError:
                    shot = page.screenshot()
                if asyncio.iscoroutine(shot) or hasattr(shot, "__await__"):
                    shot = await asyncio.wait_for(shot, timeout=float(timeout))
                if isinstance(shot, (bytes, bytearray)) and shot:
                    with self.live_lock:
                        self.live_frame = bytes(shot)
                        self.live_frame_at = time.time()
                    return True
                return False
            except Exception:
                continue
        return False

    def live_view_snapshot(self):
        """Thread-safe copy for the Tk live popup timer."""
        with self.live_lock:
            frame = self.live_frame
            frame_at = self.live_frame_at
            action = self.live_action
            action_at = self.live_action_at
        return {
            "frame": frame,
            "frame_at": frame_at,
            "action": action,
            "action_at": action_at,
            "running": bool(getattr(self, "running", False)),
            "browser_ready": bool(getattr(self, "browser_ready", False)),
            "question": int(getattr(self, "current_question", 0) or 0),
            "total": int(getattr(self, "current_total_questions", 0) or 0),
        }

    async def _login_globalexam(self):
        """Automatic sign-in using the GlobalExam email and password from the UI."""
        if not self.has_globalexam_credentials() or self.page is None:
            return False
        self._globalexam_login_attempted = True
        self.report_live_action(i18n.t("live.screen.action_login"))
        self.set_status(i18n.t("globalexam.status.signing_in"))
        self.log("[GLOBALEXAM] Signing in automatically...")
        ok = await globalexam.login(
            self.page,
            self.globalexam_email,
            self.globalexam_password,
            log=self.log,
        )
        if ok:
            self.log("[GLOBALEXAM] Automatic sign-in succeeded.")
            self.report_live_action(i18n.t("live.screen.action_ready"))
        else:
            self.log(
                "[GLOBALEXAM] Automatic sign-in failed. Check the GlobalExam email and password."
            )
            self.set_status(i18n.t("globalexam.status.login_failed"))
            self.report_live_action(i18n.t("globalexam.status.login_failed"))
        return ok

    @staticmethod
    def _activity_key_from_url(url):
        match = re.search(r"/activity/([^/?#]+)", str(url or ""))
        return match.group(1) if match else None

    def _reset_batch_activity_skips(self):
        """Forget the activities already counted in the current batch."""
        self._batch_skip_ids = set()
        self._batch_skip_titles = set()

    def _seed_batch_activity_skips(self, saved):
        """Restore the counted activities so a resume never redoes them."""
        saved = saved if isinstance(saved, dict) else {}
        self._batch_skip_ids = {
            str(item)
            for item in (saved.get("visited") or [])
            if str(item or "").strip()
        }
        self._batch_skip_titles = set()
        key = self._activity_key_from_url(saved.get("last_result") or "")
        if key:
            self._batch_skip_ids.add(key)

    def _remember_activity_skip(self, url=None, title=None):
        """Never reopen this activity in the same batch."""
        target_url = url if url is not None else getattr(self.page, "url", "")
        key = self._activity_key_from_url(target_url)
        if key:
            self._batch_skip_ids.add(key)
        name = str(title if title is not None else self._activity_name()).strip()
        if name:
            self._batch_skip_titles.add(name)

    def _batch_skip_args(self):
        return sorted(self._batch_skip_ids), sorted(self._batch_skip_titles)

    async def _ensure_activity_page(self):
        """Make sure the page is on an activity, opening one from home if needed."""
        url = str(getattr(self.page, "url", "") or "")
        force_next = bool(getattr(self, "_farm_force_next_activity", False))
        on_result = False
        if globalexam.is_activity_page(url):
            on_result = await self.on_result_page(url)
            if not on_result and not force_next:
                return True
        else:
            on_result = globalexam.is_result_page(url)
        if on_result:
            # A finished activity is never reopened in the same batch.  Leave
            # the result page through the parcours so the site records the
            # activity, instead of returning "on an activity" and staying stuck.
            self._remember_activity_skip(url)
            self._farm_force_next_activity = False
            await self.dismiss_result_popups()
            await self.close_popups()
        elif force_next and globalexam.is_activity_page(url):
            # The Farm time limit for this activity is reached: leave it and
            # open another one from the parcours, skipping the current id.
            self._remember_activity_skip(url)
            self._farm_force_next_activity = False
            try:
                await self.page.goto(
                    globalexam.LEVELS_URL,
                    wait_until="domcontentloaded",
                    timeout=30000,
                )
            except Exception:
                pass
            await self._sleep(0.7)
            await self.close_popups()
        else:
            self._farm_force_next_activity = False
        if not globalexam.is_logged_in(self.page):
            if not self.has_globalexam_credentials():
                self.log(i18n.t("globalexam.log.no_account"))
                self.set_status(i18n.t("globalexam.status.no_account"))
                self.report_live_action(i18n.t("globalexam.log.no_account"))
                return False
            if not await self._login_globalexam():
                return False
        self.report_live_action(i18n.t("live.screen.action_activities"))
        self.set_status(i18n.t("globalexam.status.opening_activities"))
        self.log("[GLOBALEXAM] Looking for an available activity...")
        skip_ids, skip_titles = self._batch_skip_args()
        skip_kwargs = {}
        if skip_ids:
            skip_kwargs["skip_ids"] = skip_ids
        if skip_titles:
            skip_kwargs["skip_titles"] = skip_titles
        if skip_kwargs:
            opened = await globalexam.open_activity(
                self.page, log=self.log, sleep=self._sleep, **skip_kwargs
            )
        else:
            opened = await globalexam.open_activity(
                self.page, log=self.log, sleep=self._sleep
            )
        if opened and not (
            globalexam.is_activity_page(str(getattr(self.page, "url", "") or ""))
            and not await self.on_result_page()
        ):
            # A click reported as successful can still leave the result page on
            # screen.  Do not return "on an activity" in that case.
            self.log("[GLOBALEXAM] The activity page is still not shown after the click.")
            opened = False
        if not opened:
            self.log("[GLOBALEXAM] No activity could be opened automatically.")
            self.set_status(i18n.t("globalexam.status.activities_failed"))
            return False
        self.log("[GLOBALEXAM] Activity opened automatically.")
        await self.close_popups()
        self._reset_slide_tracking()
        self.resume_url = str(getattr(self.page, "url", "") or "") or None
        self.report_live_action(i18n.t("live.screen.action_activity_ready"))
        return True

    @staticmethod
    def _stop_reason_label(reason):
        key = STOP_REASON_KEYS.get(str(reason or ""), "engine.stop_reason.selector")
        return i18n.t(key)

    async def _page_state_summary(self):
        """Short page state and URL for the one-line [BATCH STOP] log."""
        page = getattr(self, "page", None)
        url = ""
        if page is not None:
            try:
                url = str(getattr(page, "url", "") or "")
            except Exception:
                url = ""
        url = url or str(getattr(self, "current_url", "") or "")
        yes = i18n.t("engine.page_state.yes")
        no = i18n.t("engine.page_state.no")
        controls = []
        answers = no
        matching = no
        result = no
        if page is not None:
            try:
                controls = await asyncio.wait_for(
                    self.visible_button_texts(), timeout=2.0
                )
            except Exception:
                controls = []
            try:
                if await asyncio.wait_for(self.has_answer_controls(), timeout=2.0):
                    answers = yes
            except Exception:
                answers = "?"
            try:
                state = await asyncio.wait_for(self.matching_state(), timeout=2.0)
                if isinstance(state, dict) and state.get("detected"):
                    matching = yes
            except Exception:
                matching = "?"
            try:
                if await asyncio.wait_for(self.on_result_page(), timeout=2.0):
                    result = yes
            except Exception:
                result = "?"
        control_text = ", ".join(
            str(item) for item in (controls or [])[:6]
        ) or i18n.t("engine.page_state.none")
        state_text = i18n.t(
            "engine.page_state",
            controls=control_text,
            answers=answers,
            matching=matching,
            result=result,
        )
        return state_text, url

    async def _log_batch_stop(self, reason, *, question=None, extra=""):
        """Log one [BATCH STOP] line: reason, question, URL and page state."""
        label = self._stop_reason_label(reason)
        state_text, url = await self._page_state_summary()
        if extra:
            state_text = f"{state_text}; {extra}"
        if question is None:
            question = getattr(self, "current_question", 0) or 0
        total = getattr(self, "current_total_questions", 0) or 0
        question_text = f"{question}/{total}" if total else str(question or 0)
        self.log(
            i18n.t(
                "engine.batch_stop_detail",
                reason=label,
                question=question_text,
                url=str(url or "-")[:200],
                state=state_text,
            )
        )
        self._batch_stop_logged = True
        return label

    async def _recover_activity_page_for_retry(self):
        """Reload the parcours page so the next open attempt starts clean.

        Closing pop-ups alone left a stale or half-loaded parcours page in
        place, so every retry failed the same way.  A fresh page load gives
        the activity opener a new document and fresh JSON.
        """
        page = getattr(self, "page", None)
        if page is None:
            return False
        try:
            await self.dismiss_cookie_popup()
        except Exception:
            pass
        try:
            await self.close_popups()
        except Exception:
            pass
        try:
            await globalexam.dismiss_unknown_popup(
                page, log=self.log, sleep=self._sleep
            )
        except Exception:
            pass
        try:
            if await globalexam.looks_logged_out(page):
                if self.has_globalexam_credentials():
                    await self._login_globalexam()
        except Exception:
            pass
        url = str(getattr(page, "url", "") or "")
        try:
            if globalexam.is_levels_page(url):
                reload = getattr(page, "reload", None)
                if callable(reload):
                    self.log(
                        i18n.t("engine.activity_reload_retry", url=url[:200])
                    )
                    await reload(wait_until="domcontentloaded", timeout=15000)
            else:
                goto = getattr(page, "goto", None)
                if callable(goto):
                    self.log(
                        i18n.t(
                            "engine.activity_reload_retry",
                            url=globalexam.LEVELS_URL,
                        )
                    )
                    await goto(
                        globalexam.LEVELS_URL,
                        wait_until="domcontentloaded",
                        timeout=30000,
                    )
        except Exception as exc:
            first_line = (
                str(exc).strip().splitlines()[0][:160]
                if str(exc).strip()
                else exc.__class__.__name__
            )
            self.log(f"[RECOVERY] Parcours reload failed: {first_line}")
        try:
            await self.dismiss_cookie_popup()
            await self.close_popups()
        except Exception:
            pass
        return True

    async def _full_page_reload_for_retry(self):
        """Fresh document: go to the site home, then open the parcours page."""
        page = getattr(self, "page", None)
        if page is None:
            return False
        self.log(i18n.t("engine.activity_full_reload"))
        try:
            await self.dismiss_cookie_popup()
        except Exception:
            pass
        try:
            await self.close_popups()
        except Exception:
            pass
        try:
            await globalexam.dismiss_unknown_popup(
                page, log=self.log, sleep=self._sleep
            )
        except Exception:
            pass
        goto = getattr(page, "goto", None)
        if callable(goto):
            for url in (globalexam.HOME_URL, globalexam.LEVELS_URL):
                try:
                    await goto(url, wait_until="domcontentloaded", timeout=30000)
                except Exception as exc:
                    first_line = (
                        str(exc).strip().splitlines()[0][:160]
                        if str(exc).strip()
                        else exc.__class__.__name__
                    )
                    self.log(f"[RECOVERY] Full page reload warning: {first_line}")
                await self._sleep(0.8)
                try:
                    await self.close_popups()
                except Exception:
                    pass
        try:
            if await globalexam.looks_logged_out(page):
                if not self.has_globalexam_credentials():
                    return True
                if not await self._login_globalexam():
                    return True
        except Exception:
            pass
        try:
            await self.dismiss_cookie_popup()
            await self.close_popups()
        except Exception:
            pass
        return True

    async def _ensure_activity_page_with_retry(self, attempts=ACTIVITY_OPEN_RETRIES):
        """Open the activity page.  During a batch, never give up on recovery.

        A short recovery budget closes pop-ups and reloads the parcours.  When
        that budget is used up, the bot does a full page reload (home, then
        parcours) and keeps trying until the activity opens, the batch is
        paused or the app quits.  A direct unit call with the batch stopped
        keeps the short bounded behaviour.
        """
        attempts = max(1, int(attempts))
        keep_going = bool(getattr(self, "running", False))
        retried = False

        def stopped():
            if self.shutdown_requested:
                return True
            return bool(keep_going and not self.running)

        while not stopped():
            for attempt in range(1, attempts + 1):
                if stopped():
                    return False
                try:
                    if await self._ensure_activity_page():
                        if retried:
                            self._recovery_key = ""
                            self._recovery_attempts = 0
                            self.log(
                                i18n.t(
                                    "engine.recovered",
                                    reason=self._stop_reason_label("activity"),
                                )
                            )
                            self.set_status(
                                i18n.t("engine.activity_recovered_status")
                            )
                        return True
                except Exception as exc:
                    first_line = (
                        str(exc).strip().splitlines()[0][:160]
                        if str(exc).strip()
                        else exc.__class__.__name__
                    )
                    self.log(f"[RECOVERY] Activity page not ready: {first_line}")
                if attempt >= attempts:
                    break
                retried = True
                self.log(
                    i18n.t(
                        "engine.activity_open_retry",
                        attempt=attempt,
                        max=attempts,
                    )
                )
                self.set_status(
                    i18n.t("engine.recovery_status", attempt=attempt, max=attempts)
                )
                self.report_live_action(i18n.t("live.screen.action_waiting_activity"))
                waited = await self._sleep(
                    min(RECOVERY_WAIT_MAX_SECONDS, RECOVERY_WAIT_SECONDS * attempt)
                )
                if waited is False or self.shutdown_requested:
                    return False
                if stopped():
                    return False
                try:
                    await self._recover_activity_page_for_retry()
                except Exception:
                    pass
            if not keep_going:
                return False
            if stopped():
                return False
            # The recovery budget is used up: full page reload, then continue.
            retried = True
            self.set_status(
                i18n.t("engine.recovery_status", attempt=attempts, max=attempts)
            )
            self.report_live_action(i18n.t("live.screen.action_waiting_activity"))
            waited = await self._sleep(
                min(RECOVERY_WAIT_MAX_SECONDS, RECOVERY_WAIT_SECONDS * attempts)
            )
            if waited is False or self.shutdown_requested:
                return False
            if stopped():
                return False
            try:
                await self._full_page_reload_for_retry()
            except Exception as exc:
                first_line = (
                    str(exc).strip().splitlines()[0][:160]
                    if str(exc).strip()
                    else exc.__class__.__name__
                )
                self.log(f"[RECOVERY] Full page reload failed: {first_line}")
        return False

    async def _recover_page_state(self, reason=""):
        """Wait was already done: close pop-ups, sign in and reload if needed."""
        page = getattr(self, "page", None)
        if page is None:
            return False
        reason = str(reason or "")
        try:
            await self.dismiss_cookie_popup()
        except Exception:
            pass
        try:
            await self.close_popups()
        except Exception:
            pass
        try:
            await globalexam.dismiss_unknown_popup(
                page, log=self.log, sleep=self._sleep
            )
        except Exception:
            pass
        try:
            if await globalexam.looks_logged_out(page):
                if not self.has_globalexam_credentials():
                    return False
                if not await self._login_globalexam():
                    return False
            url = str(getattr(page, "url", "") or "")
            reload = getattr(page, "reload", None)
            reloadable = globalexam.is_activity_page(url) or globalexam.is_result_page(url)
            if (
                reason in ("stuck", "selector", "validation", "answer", "placement")
                and reloadable
                and callable(reload)
            ):
                try:
                    await reload(wait_until="domcontentloaded", timeout=15000)
                except Exception:
                    pass
                await self._sleep(1.0)
                await self.dismiss_cookie_popup()
                await self.close_popups()
            self._last_solved_slide_key = ""
            self._solved_key_repeats = 0
            self._fresh_props_url = None
            return True
        except Exception:
            return False

    async def _recover_batch(self, reason, *, key="", attempts=BATCH_RECOVERY_MAX_ATTEMPTS):
        """Wait, close pop-ups and reopen the activity. Budget per failure key."""
        budget_key = f"{reason}|{key}"
        if getattr(self, "_recovery_key", "") != budget_key:
            self._recovery_key = budget_key
            self._recovery_attempts = 0
        self._recovery_attempts = int(getattr(self, "_recovery_attempts", 0) or 0) + 1
        attempt = self._recovery_attempts
        limit = max(1, int(attempts))
        if attempt > limit:
            return False
        label = self._stop_reason_label(reason)
        self.log(
            i18n.t(
                "engine.recovery_try",
                reason=label,
                attempt=attempt,
                max=limit,
            )
        )
        self.set_status(i18n.t("engine.recovery_status", attempt=attempt, max=limit))
        self.report_live_action(i18n.t("live.screen.action_recovering"))
        await self._sleep(
            min(RECOVERY_WAIT_MAX_SECONDS, RECOVERY_WAIT_SECONDS * attempt)
        )
        if self.shutdown_requested:
            return False
        await self._recover_page_state(reason)
        try:
            opened = await self._ensure_activity_page()
        except Exception:
            opened = False
        if not opened:
            return False
        self._recovery_key = ""
        self._recovery_attempts = 0
        self._pending_stop = None
        self._last_solved_slide_key = ""
        self._solved_key_repeats = 0
        self.log(i18n.t("engine.recovered", reason=label))
        return True

    async def _resolve_batch_stop(
        self, reason="selector", *, key="", slide=None, status_message=None
    ):
        """Recover from a deferred failure; stop with a clear log if it stays."""
        pending = self._pending_stop if isinstance(self._pending_stop, dict) else None
        actual = str((pending or {}).get("reason") or reason or "selector")
        self._pending_stop = None
        recovered = False
        while self.running and not self.shutdown_requested:
            if await self._recover_batch(actual, key=key or str(slide or "")):
                recovered = True
                break
            if int(getattr(self, "_recovery_attempts", 0) or 0) > BATCH_RECOVERY_MAX_ATTEMPTS:
                break
        if recovered:
            self._selector_failure = False
            self._answer_registered = None
            self._placement_incomplete = False
            self._fresh_props_url = None
            return True
        label = self._stop_reason_label(actual)
        self.log(
            i18n.t(
                "engine.recovery_gave_up",
                reason=label,
                max=BATCH_RECOVERY_MAX_ATTEMPTS,
            )
        )
        await self._log_batch_stop(actual, question=slide)
        self._defer_stop = False
        if pending:
            await self._finalize_pending_stop(pending)
            return False
        if actual == "placement":
            message = status_message or i18n.t("engine.placement_incomplete")
            self.set_status(message)
            self.report_live_action(message)
            self.running = False
            self._emit_event(
                "engine_paused", {"reason": "placement", "slide": slide}
            )
        elif actual == "answer":
            if getattr(self, "stop_on_missing_answer", True):
                await self._stop_missing_answer(slide)
            else:
                self.log(
                    "[ANSWER] " + i18n.t("engine.answer_not_registered")
                )
        elif actual == "validation":
            self.log(i18n.t("engine.validation_stuck", slide=slide or 0))
            self.set_status(
                i18n.t("engine.validation_stuck_status", slide=slide or 0)
            )
            self.running = False
            self._emit_event("engine_paused", {"reason": "validation"})
        else:
            message = i18n.t("engine.batch_stopped_status", reason=label)
            self.set_status(message)
            self.running = False
            self._emit_event("engine_paused", {"reason": "selector"})
        return False

    async def _finalize_pending_stop(self, pending):
        """Apply a stop recorded by a failure helper once recovery gave up."""
        reason = str(pending.get("reason") or "selector")
        info = {
            "screenshot": pending.get("screenshot", ""),
            "report": pending.get("report", ""),
            "tried": pending.get("tried", []),
        }
        self._last_change_report = info
        if reason == "answer":
            await self._stop_missing_answer(pending.get("slide"))
            return
        if reason == "validation":
            message = pending.get("message") or i18n.t(
                "engine.validation_no_response"
            )
            self.set_status(message)
            self.running = False
            self._selector_failure = True
            self._emit_progress("page_changed", force=True)
            payload = {"reason": "validation"}
            if pending.get("screenshot"):
                payload["screenshot"] = pending.get("screenshot")
            if pending.get("report"):
                payload["report"] = pending.get("report")
            self._emit_event("engine_paused", payload)
            return
        message = pending.get("message") or i18n.t("engine.page_changed")
        self.set_status(message)
        self.running = False
        self._selector_failure = True
        self._emit_progress("page_changed", force=True)
        self._emit_event(
            "engine_paused",
            {
                "reason": "selector",
                "step": str(pending.get("step") or ""),
                "report": info["report"],
                "screenshot": info["screenshot"],
            },
        )

    async def _human_pause(self, seconds):
        """Sleep in small steps so Stop and Restart act at once.

        Nothing is typed or clicked here. False means the batch was stopped.
        """
        remaining = max(0.0, float(seconds or 0))
        while remaining > 0:
            if self.shutdown_requested or not self.running:
                return False
            step = min(0.25, remaining)
            await self._sleep(step)
            remaining -= step
        return True

    def request_restart(self):
        """Ask a live engine loop to drop the browser and reconnect."""
        if self.shutdown_requested:
            return
        self.restart_requested = True
        self.recovering = True
        self.resume_after_reconnect = self.running
        self.running = False
        self.browser_ready = False

    def reset_for_restart(self, preserve_resume=False):
        """Reset a finished controller so it can be started on a new thread.

        ``preserve_resume`` keeps the auto-resume intent when the old loop died
        before it could consume a manual restart request.
        """
        resume_intent = self.resume_after_reconnect
        self.shutdown_requested = False
        self.restart_requested = False
        self.running = False
        self.browser_ready = False
        self.engine_error = None
        self.recovering = False
        self.engine_ready_at = None
        self.resume_after_reconnect = bool(resume_intent) if preserve_resume else False
        self.engine_alive = False
        self._fresh_props_url = None
        self._cancel_live_capture()
        self.page = None
        self.context = None
        self.browser = None
        self._selector_failure = False
        self._last_resolution = None
        self._last_change_report = {}

    def _check_restart(self):
        if self.restart_requested and not self.shutdown_requested:
            # Consume the request before unwinding: otherwise the supervisor
            # catches the exception and immediately raises again forever.
            self.restart_requested = False
            raise EngineRestartRequested()

    async def _close_browser(self):
        """Best-effort cleanup after a dead driver; never mask the real error."""
        self._cancel_live_capture()
        context, browser = self.context, self.browser
        self.context = self.browser = self.page = None
        for resource in (context, browser):
            if resource is None:
                continue
            try:
                await asyncio.wait_for(resource.close(), timeout=3)
            except Exception:
                pass

    def _same_saved_batch(self, saved, target_total):
        """True when the saved batch state continues the batch in memory."""
        return bool(
            isinstance(saved, dict)
            and saved.get("target") == target_total
            and str(saved.get("batch_id") or "")
            and str(saved.get("batch_id") or "") == str(self.batch_id or "")
            and int(self.completed_activities or 0) == int(saved.get("completed") or 0)
        )

    def _reset_batch_score(self):
        """Start the score, the answers and the clock of a new batch."""
        self.answers_given = 0
        self.score_correct = 0
        self.score_total = 0
        self.score_available = False
        self._score_recorded_question = None
        self._progress_started_at = time.monotonic()

    def reset_guard(self):
        """Forget a previous alert before a new or resumed batch."""
        self.guard = guard.GuardWatch()
        self.guard_alert = None
        self._guard_recovery_reason = ""
        self._guard_recovery_attempts = 0

    async def _guard_observe(self):
        """Check the three signs and return one alert dict or ``None``."""
        page = getattr(self, "page", None)
        if page is None:
            return None
        url = str(getattr(page, "url", "") or "")
        try:
            logged_out = await globalexam.looks_logged_out(page)
            popup = await globalexam.detect_unknown_popup(page)
        except Exception:
            logged_out = False
            popup = None
        props = self.current_props if isinstance(self.current_props, dict) else {}
        part_id = ""
        question = getattr(self, "current_question", 0)
        try:
            if props:
                part_id = self._part_id_from_props(props, url)
                meta = (props.get("activityPagination") or {}).get("meta") or {}
                if meta.get("current_question_number") is not None:
                    question = meta.get("current_question_number")
        except Exception:
            pass
        extra = ""
        try:
            sig_info = await self._page_signature()
            extra = "{}|{}".format(
                sig_info.get("dom_question") or "",
                await self.slide_fingerprint(),
            )
        except Exception:
            extra = ""
        signature = guard.page_signature(url, part_id, question, extra)
        return self.guard.observe(
            now=time.monotonic(),
            url=url,
            signature=signature,
            logged_out=logged_out,
            popup=popup,
        )

    def _handle_guard_alert(self, alert):
        """Stop the batch cleanly on one watchdog sign and tell the UI."""
        if not isinstance(alert, dict):
            return
        reason = str(alert.get("reason") or guard.STUCK)
        action = guard.action_for(reason)
        payload = dict(alert)
        payload["reason"] = reason
        payload["action"] = action
        self.guard_alert = payload
        self.running = False
        self.log(i18n.t("guard.log." + reason))
        self.set_status(i18n.t("guard.status." + reason))
        self._emit_event("guard_alert", payload)

    async def _recover_from_guard_alert(self, alert):
        """Try to recover from a watchdog sign before the batch stops.

        Returns "recovered", "retry" or "stop". Only a sign that stays after
        several recovery tries stops the batch through ``_handle_guard_alert``.
        """
        if not isinstance(alert, dict):
            return "stop"
        reason = str(alert.get("reason") or guard.STUCK)
        if reason != getattr(self, "_guard_recovery_reason", ""):
            self._guard_recovery_reason = reason
            self._guard_recovery_attempts = 0
        self._guard_recovery_attempts = (
            int(getattr(self, "_guard_recovery_attempts", 0) or 0) + 1
        )
        attempt = self._guard_recovery_attempts
        limit = GUARD_RECOVERY_MAX_ATTEMPTS
        label = self._stop_reason_label(reason)
        if attempt > limit:
            self.log(
                i18n.t("engine.recovery_gave_up", reason=label, max=limit)
            )
            self._pending_stop = None
            self._defer_stop = False
            await self._log_batch_stop(reason)
            self._handle_guard_alert(alert)
            return "stop"
        self.log(
            i18n.t(
                "engine.recovery_try",
                reason=label,
                attempt=attempt,
                max=limit,
            )
        )
        self.set_status(i18n.t("engine.recovery_status", attempt=attempt, max=limit))
        self.report_live_action(i18n.t("live.screen.action_recovering"))
        await self._sleep(
            min(RECOVERY_WAIT_MAX_SECONDS, RECOVERY_WAIT_SECONDS * attempt)
        )
        if self.shutdown_requested or self.page is None:
            return "retry"
        recovered = False
        try:
            if reason == guard.UNKNOWN_POPUP:
                await globalexam.dismiss_unknown_popup(
                    self.page, log=self.log, sleep=self._sleep
                )
                still_open = await globalexam.detect_unknown_popup(self.page)
                recovered = still_open is None
            elif reason == guard.LOGGED_OUT:
                await self._recover_page_state(reason)
                still_out = await globalexam.looks_logged_out(self.page)
                recovered = not still_out and await self._ensure_activity_page()
            else:
                await self._recover_page_state(reason)
                url = str(getattr(self.page, "url", "") or "")
                if globalexam.is_activity_page(url) or globalexam.is_result_page(url):
                    recovered = True
                else:
                    recovered = await self._ensure_activity_page()
        except Exception:
            recovered = False
        if recovered:
            self.guard.reset()
            self.guard_alert = None
            self._guard_recovery_reason = ""
            self._guard_recovery_attempts = 0
            self._fresh_props_url = None
            self._last_solved_slide_key = ""
            self._solved_key_repeats = 0
            self.log(i18n.t("engine.recovered", reason=label))
            return "recovered"
        return "retry"

    def _record_engine_error(self, exc, first_line):
        """Write the durable failure record; a broken disk must not mask the stop."""
        try:
            write_engine_error(
                exc,
                context={
                    "first_line": first_line,
                    "selector_report": dict(self.selector_report or {}),
                    "page_url": str(getattr(self.page, "url", "") or "")[:300],
                    "batch_target": int(self.batch_target or 0),
                    "completed": int(self.completed_activities or 0),
                    "running": bool(self.running),
                },
            )
        except Exception:
            pass

    def consume_resume_intent(self):
        """Return and clear the one-shot auto-resume request for the UI."""
        intent = self.resume_after_reconnect
        self.resume_after_reconnect = False
        return intent

    def _emit_event(self, name, payload=None):
        """Tell the UI about a batch or engine event; never break the engine."""
        if not self.event_callback:
            return
        try:
            self.event_callback(name, dict(payload or {}))
        except Exception as exc:
            self.log(f"[WARNING] Event callback failed: {exc}")

    @staticmethod
    def _part_id_from_props(props, url=""):
        if isinstance(props, dict):
            exam_part = props.get("examPart")
            data = exam_part.get("data") if isinstance(exam_part, dict) else None
            if isinstance(data, dict) and data.get("id") is not None:
                return data.get("id")
        match = re.search(r"/content/([^/?#]+)", str(url or ""))
        return match.group(1) if match else None

    def _activity_name(self, exam_part=None):
        data = exam_part
        props = self.current_props or {}
        if not isinstance(data, dict) or not data:
            exam_data = props.get("examPart")
            data = (
                exam_data.get("data")
                if isinstance(exam_data, dict)
                else None
            )
        if not isinstance(data, dict) or not data:
            activity = props.get("activity")
            data = activity if isinstance(activity, dict) and activity else {}
        if not isinstance(data, dict) or not data:
            return ""
        translations = data.get("translations")
        if isinstance(translations, dict) and translations.get("title"):
            return str(translations["title"]).strip()[:80]
        for key in ("name", "title", "label", "code", "slug"):
            value = data.get(key)
            if value:
                return str(value).strip()[:80]
        return ""

    def _progress_payload(self, state=None, total_q=None):
        target = max(0, int(self.batch_target or self.target_activities or 0))
        completed = max(0, int(self.completed_activities or 0))
        question = max(0, int(self.current_question or 0))
        questions = max(0, int(total_q if total_q is not None else self.current_total_questions or 0))
        activity = self._activity_name()
        if not activity and target:
            activity = i18n.t(
                "progress.activity_name",
                number=min(target, completed + 1),
            )
        elapsed = 0.0
        if self._progress_started_at is not None:
            elapsed = max(0.0, time.monotonic() - self._progress_started_at)
        return {
            "running": bool(self.running),
            "state": state or ("running" if self.running else "paused"),
            "completed": completed,
            "target": target,
            "question": question,
            "questions": questions,
            "activity": activity,
            "answers": max(0, int(self.answers_given or 0)),
            "correct": max(0, int(self.score_correct or 0)),
            "score_total": max(0, int(self.score_total or 0)),
            "score_available": bool(self.score_available),
            "elapsed_seconds": elapsed,
            "pause_seconds": pacing.average_pause(self.rhythm_name),
            "batch_id": self.batch_id,
            "restarts": max(0, int(self.restart_count or 0)),
        }

    def _emit_progress(self, state=None, total_q=None, force=False):
        """Send one small progress snapshot; never poll the browser for it."""
        payload = self._progress_payload(state=state, total_q=total_q)
        signature = tuple(
            (key, payload[key])
            for key in (
                "running",
                "state",
                "completed",
                "target",
                "question",
                "questions",
                "activity",
                "answers",
                "correct",
                "score_total",
                "score_available",
                "batch_id",
                "restarts",
            )
        )
        if not force and signature == self._last_progress_signature:
            return
        self._last_progress_signature = signature
        self._emit_event("progress", payload)

    async def probe_score(self):
        """Read right/wrong markers only when the page shows them."""
        if self.page is None:
            return None
        try:
            result = await self.page.evaluate(_SCORE_PROBE_SCRIPT)
        except Exception:
            return None
        if not isinstance(result, dict) or not result.get("available"):
            return None
        try:
            correct = max(0, int(result.get("correct") or 0))
            total = max(0, int(result.get("total") or 0))
        except (TypeError, ValueError):
            return None
        if total <= 0:
            return None
        return {"correct": min(correct, total), "total": total}

    async def _record_score(self, q_num=None):
        marker = q_num if q_num is not None else self.current_question
        if self._score_recorded_question == marker:
            return
        result = await self.probe_score()
        if not result:
            return
        self._score_recorded_question = marker
        self.score_correct += result["correct"]
        self.score_total += result["total"]
        self.score_available = True

    def _persist_position(self):
        """Save the current activity page and slide so a later launch can reopen it."""
        if self.batch_target < 1 or self.completed_activities >= self.batch_target:
            return
        orbit_state.save_batch(
            self.batch_state_path,
            self.batch_target,
            self.completed_activities,
            url=self.resume_url or "",
            last_result=self.last_result_url or "",
            # The highest of the two is the next unsolved slide: after a slide is
            # validated ``resume_question`` points past it, while ``current_question``
            # still names the slide that was just answered.
            question=max(self.current_question, self.resume_question),
            part_id=self.current_part_id,
            batch_id=self.batch_id,
            visited=sorted(self._batch_skip_ids),
        )

    def should_fast_forward(self, q_num):
        """True when the saved slide is later than the current question."""
        try:
            current = int(q_num)
            target = int(self.resume_question)
        except (TypeError, ValueError):
            return False
        return 0 < current < target

    def mark_slide_advanced(self, q_num):
        """Remember that the slide ``q_num`` is done; resume at the next one."""
        try:
            next_slide = int(q_num) + 1
        except (TypeError, ValueError):
            next_slide = 0
        self.resume_question = next_slide if next_slide > 0 else 0
        self.current_question = max(0, next_slide - 1)

    def _reset_slide_tracking(self):
        """Forget per-activity slide state before the next activity starts."""
        self.resume_question = 0
        self.current_question = 0
        self.current_part_id = None
        self.resume_slide_attempts = 0
        self._score_recorded_question = None
        self._last_solved_slide_key = ""
        self._solved_key_repeats = 0
        self._activity_wrong_answers = 0

    async def check_selectors(self):
        """Probe the live page anchors once per activity and log the result."""
        report = await probe_selectors(self.page)
        self.selector_report = report
        missing = missing_selectors(report)
        if report and not missing:
            self.log(i18n.t("engine.selector_ok"))
        elif missing:
            self.log(i18n.t("engine.selector_missing", names=", ".join(missing)))
        return report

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
                        try:
                            self.current_question = max(0, int(q_num or 0))
                        except (TypeError, ValueError):
                            self.current_question = 0
                        self.current_part_id = part_id
                        page_url = getattr(self.page, "url", "")
                        if "/activity/" in page_url and "/result" not in page_url:
                            self.resume_url = page_url
                            self._persist_position()
                        self.log(f"[SYNC] Slide ID: {part_id} | Question {q_num}")
            except Exception:
                pass

    async def extract_initial_props(self):
        """Read fresh page props from the app JSON script (and old fallbacks)."""
        try:
            live_props = await self.page.evaluate(
                """() => {
                    const script = document.querySelector('script[data-page="app"]');
                    if (script) {
                        try {
                            const raw = script.textContent || script.getAttribute('data-page') || '';
                            const data = JSON.parse(raw);
                            if (data && data.props) return data.props;
                        } catch (e) {}
                    }
                    const app = document.getElementById('app');
                    if (app && app.__vue_app__) {
                        const pageProps = app.__vue_app__.config?.globalProperties?.$page?.props;
                        if (pageProps) return JSON.parse(JSON.stringify(pageProps));
                    }
                    if (app && app.dataset && app.dataset.page) {
                        try {
                            const data = JSON.parse(app.dataset.page);
                            return (data && data.props) || null;
                        } catch (e) {}
                    }
                    return null;
                }"""
            )
            if live_props and (
                "examPart" in live_props
                or "examQuestions" in live_props
                or "modeItems" in live_props
            ):
                return live_props
        except Exception:
            pass

        try:
            raw_html = await self.page.content()
            props = globalexam.props_from_html(raw_html)
            if props:
                return props
            soup = BeautifulSoup(raw_html, "html.parser")
            app_div = soup.find(id="app")
            if app_div and app_div.get("data-page"):
                return json.loads(app_div["data-page"]).get("props", {})
        except Exception:
            pass
        return None

    async def close_popups(self):
        """Close every known GlobalExam pop-up, in a loop."""
        if self.page is None:
            return 0
        return await globalexam.close_popups(
            self.page, log=self.log, sleep=self._sleep
        )

    async def on_result_page(self, url=None):
        """True when the result page is shown, by URL or by its visible text."""
        if self.page is None:
            return False
        current_url = (
            url if url is not None else str(getattr(self.page, "url", "") or "")
        )
        if globalexam.is_result_page(current_url):
            return True
        return await globalexam.page_shows_result(self.page)

    async def dismiss_result_popups(self):
        """Clear result-page guide pop-ins ("Passer à la suite") before moving on."""
        if self.page is None:
            return 0
        if not await self.on_result_page():
            return 0
        self.report_live_action(i18n.t("live.screen.action_next_activity"))
        return await globalexam.dismiss_result_popups(
            self.page, log=self.log, sleep=self._sleep
        )

    async def refresh_question_props(self):
        """Reload the activity page so the JSON shows the current question."""
        if self.page is None or not callable(getattr(self.page, "reload", None)):
            return None
        try:
            await self.page.reload(wait_until="domcontentloaded", timeout=15000)
        except Exception:
            pass
        await self._sleep(1.0)
        await self.dismiss_cookie_popup()
        await self.close_popups()
        props = await self.extract_initial_props()
        if props and "examPart" in props:
            self.current_props = props
            self.current_url = str(getattr(self.page, "url", "") or "")
            meta = (props.get("activityPagination") or {}).get("meta") or {}
            try:
                self.current_question = max(
                    0, int(meta.get("current_question_number") or 0)
                )
            except (TypeError, ValueError):
                pass
            part_id = self._part_id_from_props(
                props, str(getattr(self.page, "url", "") or "")
            )
            if part_id is not None:
                self.current_part_id = part_id
            return props
        return None

    async def _switch_to_hidden_window_if_blocked(self):
        """Use an off-screen non-headless window if the site blocks headless."""
        if not getattr(self, "headless", True):
            return False
        if getattr(self, "_hidden_window_fallback", False):
            return False
        if self.page is None:
            return False
        if not await globalexam.looks_like_headless_block(self.page):
            return False
        self._hidden_window_fallback = True
        self.log(
            "[GLOBALEXAM] The site blocked the headless browser; retrying in a hidden off-screen window."
        )
        return True

    async def dismiss_cookie_popup(self):
        """Accept or close a visible cookie banner before it blocks a click."""
        if self.page is None:
            return None
        payload = {
            "bannerSelectors": list(COOKIE_BANNER_SELECTORS),
            "knownBannerSelectors": list(COOKIE_BANNER_ROOTS),
            "acceptSelectors": list(COOKIE_ACCEPT_SELECTORS),
            "acceptLabels": list(COOKIE_ACCEPT_LABELS),
            "strongAcceptLabels": list(COOKIE_ACCEPT_ALL_LABELS),
            "closeLabels": list(COOKIE_CLOSE_LABELS),
        }
        try:
            result = await self.page.evaluate(_COOKIE_POPUP_SCRIPT, payload)
        except Exception:
            return None
        if not isinstance(result, dict):
            return None
        label = str(result.get("text") or "cookie banner").strip()[:40] or "cookie banner"
        action = result.get("action")
        if action == "hidden":
            self.log("[COOKIE] Hid the cookie popup so it cannot block the page.")
            await self._sleep(0.3)
            return label
        x = result.get("x")
        y = result.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return None
        try:
            await self.page.mouse.click(x, y)
        except Exception:
            return None
        await self._sleep(0.45)
        if await self._cookie_target_is_visible():
            if await self.hide_cookie_popup():
                return label
            # The real Didomi dialog (seen live on 3.7.40) sometimes ignores the
            # mouse click and keeps its "OK pour moi" button; the general pop-up
            # closer handles it, so try it before giving up.
            try:
                await globalexam.close_popups(
                    self.page, log=self.log, sleep=self._sleep
                )
            except Exception:
                pass
            if not await self._cookie_target_is_visible():
                self.log(f"[COOKIE] Closed the cookie popup: '{label}'.")
                return label
            self.log("[COOKIE] The cookie popup is still visible after the click.")
            return None
        if action == "close":
            self.log(f"[COOKIE] Closed the cookie popup: '{label}'.")
        else:
            self.log(f"[COOKIE] Accepted the cookie popup: '{label}'.")
        await self._sleep(0.25)
        return label

    async def _cookie_target_is_visible(self):
        """True while the consent control clicked last is still on screen."""
        if self.page is None:
            return False
        try:
            visible = await self.page.evaluate(
                """() => {
                    const el = document.querySelector('[data-orbit-cookie-target="1"]');
                    if (!el) return false;
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    const shown = rect.width >= 8 && rect.height >= 8
                        && style.display !== 'none' && style.visibility !== 'hidden';
                    el.removeAttribute('data-orbit-cookie-target');
                    return shown;
                }"""
            )
        except Exception:
            return False
        return bool(visible)

    async def hide_cookie_popup(self):
        """Hide a known consent-manager root when its button did not close it."""
        if self.page is None:
            return False
        try:
            count = await self.page.evaluate(
                _COOKIE_HIDE_SCRIPT, list(COOKIE_BANNER_ROOTS)
            )
        except Exception:
            return False
        if not isinstance(count, int) or count < 1:
            return False
        self.log("[COOKIE] Hid the cookie popup because the click did not close it.")
        await self._sleep(0.2)
        return True

    async def scroll_page_to_top(self):
        """Return to the top before a full-page search."""
        if self.page is None:
            return
        try:
            await self.page.evaluate(_SCROLL_TOP_SCRIPT)
        except Exception:
            return
        await self._sleep(0.1)

    async def scroll_page_down(self, step=SCROLL_STEP_PX):
        """Move the page and its inner panels down; False when nothing moved."""
        if self.page is None:
            return False
        try:
            moved = await self.page.evaluate(_SCROLL_DOWN_SCRIPT, step)
        except Exception:
            return False
        await self._sleep(0.2)
        return moved if isinstance(moved, bool) else True

    async def _click_control(self, element, label):
        """Click a located control with a real mouse click when possible."""
        await element.evaluate(
            "node => node.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' })"
        )
        await asyncio.sleep(0.2)
        box = await element.bounding_box()
        if box and 0 <= box["y"] <= 800:
            await self.page.mouse.click(
                box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            )
        else:
            await element.click(force=True)
        return label

    async def _find_and_click_control(self, text_list, allow_links=False):
        """Resolve and click a control with adaptive fallbacks."""
        labels = list(text_list) if not isinstance(text_list, str) else [text_list]
        step = resolver.step_name(labels)
        result = await resolver.resolve(
            self.page,
            step,
            labels,
            allow_links=allow_links,
            log=self.log,
        )
        self._last_resolution = result
        if not isinstance(result, dict) or not result.get("found"):
            return None
        if not validation.labels_allow_skip(labels):
            candidate_text = str(result.get("text") or "")
            if validation.is_skip_label(candidate_text):
                self.log(
                    f"   [CLICK] Refused skip control '{candidate_text[:40]}' for {step}."
                )
                return None
        text = labels[0] if labels else "control"
        selector = str(result.get("selector") or "")
        if selector:
            try:
                loc = self.page.locator(selector)
                if await loc.count() > 0:
                    element = loc.first
                    if await element.is_visible() and await element.is_enabled():
                        self.log(f"   [CLICK] '{text}'")
                        return await self._click_control(element, text)
            except Exception:
                pass
        x, y = result.get("x"), result.get("y")
        mouse = getattr(self.page, "mouse", None)
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) and mouse is not None:
            await asyncio.sleep(0.15)
            self.log(f"   [CLICK] '{text}'")
            await mouse.click(x, y)
            return text
        return None

    async def real_click_button_or_link(self, text_list, allow_links=False, scroll=False):
        clicked = await self._find_and_click_control(
            text_list, allow_links=allow_links
        )
        if clicked:
            return clicked

        if scroll:
            self.log("[SCROLL] Control not found; scrolling down to look for it.")
            await self.scroll_page_to_top()
            clicked = await self._find_and_click_control(
                text_list, allow_links=allow_links
            )
            if clicked:
                return clicked
            for _ in range(SCROLL_STEPS):
                moved = await self.scroll_page_down()
                clicked = await self._find_and_click_control(
                    text_list, allow_links=allow_links
                )
                if clicked:
                    return clicked
                if moved is False:
                    break

        # A styled div can be the real button. Only use this fallback after the
        # normal controls were absent, and require a clickable ancestor or a
        # pointer cursor so question text is never clicked.
        coords = await self.page.evaluate(
            _TEXT_CONTROL_SCRIPT,
            {"labels": list(text_list), "allowLinks": bool(allow_links)},
        )
        if isinstance(coords, dict) and isinstance(coords.get("x"), (int, float)) and isinstance(coords.get("y"), (int, float)):
            await asyncio.sleep(0.15)
            label = str(coords.get("text") or text_list[0])[:40]
            self.log(f"   [CLICK TEXT] '{label}'")
            await self.page.mouse.click(coords["x"], coords["y"])
            return text_list[0]
        return None

    async def wait_for_slide_change(self, old_part_id, timeout=6.5, old_question=None):
        elapsed = 0.0
        step = 0.3
        baseline_url = self.page.url
        baseline_sig = await self._page_signature()
        while elapsed < timeout:
            await asyncio.sleep(step)
            elapsed += step
            current_url = self.page.url
            if "/result" in current_url or await self.on_result_page(current_url):
                return True
            if current_url != baseline_url and "/activity/" in current_url:
                return True
            live = await self.extract_initial_props()
            if live and "examPart" in live:
                self.current_props = live
            new_id = self.current_props.get("examPart", {}).get("data", {}).get("id") if self.current_props else None
            if new_id and new_id != old_part_id:
                await asyncio.sleep(0.8)
                return True
            if old_question is not None and self.current_props:
                new_question = (
                    self.current_props.get("activityPagination", {})
                    .get("meta", {})
                    .get("current_question_number")
                )
                if new_question is not None and str(new_question) != str(old_question):
                    await asyncio.sleep(0.8)
                    return True
            # The visible counter can move before the JSON question number:
            # that is still a new slide, not a stuck page.
            if self._signature_moved(baseline_sig, await self._page_signature()):
                await asyncio.sleep(0.5)
                return True
        return False

    async def visible_button_texts(self, limit=8):
        """Short labels of visible controls, for a validation-failure log."""
        try:
            texts = await self.page.evaluate(
                """(limit) => Array.from(
                        document.querySelectorAll("button, [role='button'], input[type='submit'], input[type='button']")
                    ).concat(Array.from(document.querySelectorAll("a")))
                    .filter((el) => {
                        const rect = el.getBoundingClientRect();
                        const style = window.getComputedStyle(el);
                        return rect.width >= 8 && rect.height >= 8
                            && style.visibility !== "hidden" && style.display !== "none";
                    })
                    .map((el) => (el.innerText || el.value || "").trim())
                    .filter((text) => text)
                    .slice(0, limit)""",
                limit,
            )
        except Exception:
            return []
        if not isinstance(texts, list):
            return []
        cleaned = []
        for text in texts:
            if not isinstance(text, str):
                continue
            short = (text.splitlines() or [""])[0].strip()[:40]
            if short and short not in cleaned:
                cleaned.append(short)
        return cleaned

    async def visible_controls_details(self, limit=12):
        """Tag and disabled state for visible controls, for support logs."""
        try:
            items = await self.page.evaluate(_VISIBLE_DETAILS_SCRIPT, limit)
        except Exception:
            return []
        if not isinstance(items, list):
            return []
        details = []
        for item in items:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            text = text.splitlines()[0].strip()[:40]
            if not text:
                continue
            detail = f'{item.get("tag") or "control"} "{text}"'
            if item.get("disabled"):
                detail += " [disabled]"
            if detail not in details:
                details.append(detail)
        return details

    async def validation_control_status(self):
        """Return the matching validation control and whether it is disabled."""
        try:
            status = await self.page.evaluate(
                _VALIDATION_STATUS_SCRIPT, {"labels": list(VALIDATION_BUTTON_LABELS)}
            )
        except Exception:
            return None
        return status if isinstance(status, dict) else None

    async def selected_answer_count(self):
        """How many radio or checkbox answers are selected on the page."""
        try:
            count = await self.page.evaluate(
                "() => document.querySelectorAll('input[type=\"radio\"]:checked, input[type=\"checkbox\"]:checked').length"
            )
        except Exception:
            return None
        return count if isinstance(count, int) else None

    @staticmethod
    def _frame_name(frame):
        """A short name for a frame, for logs and the click test."""
        name = str(getattr(frame, "name", "") or "").strip()
        if name:
            return name[:60]
        url = str(getattr(frame, "url", "") or "").strip()
        return url[:60] if url else "main"

    async def _frame_offset(self, frame):
        """Top-left corner of an iframe in the main viewport."""
        if self.page is None or frame is getattr(self.page, "main_frame", None):
            return 0.0, 0.0
        try:
            element = await frame.frame_element()
            box = await element.bounding_box()
        except Exception:
            return 0.0, 0.0
        if not box:
            return 0.0, 0.0
        return float(box.get("x") or 0), float(box.get("y") or 0)

    async def _scan_validation_candidates(self, labels=None):
        """Every matching control on the page, in every frame."""
        if self.page is None:
            return []
        wanted = list(labels or VALIDATION_BUTTON_LABELS)
        candidates = []
        for frame in list(getattr(self.page, "frames", []) or []):
            try:
                result = await frame.evaluate(
                    _VALIDATION_SCAN_SCRIPT,
                    {"labels": wanted, "token": "1"},
                )
            except Exception:
                continue
            if not isinstance(result, dict):
                continue
            best = result.get("best")
            if not isinstance(best, dict):
                continue
            candidate = dict(best)
            candidate["frame"] = self._frame_name(frame)
            candidate["frame_ref"] = frame
            candidate["count"] = int(result.get("count") or 1)
            candidates.append(candidate)
        return candidates

    @staticmethod
    def _best_candidate(candidates):
        """The smallest usable candidate, or the smallest one at all."""
        usable = [item for item in candidates if validation.is_clickable(item)]
        pool = usable or list(candidates)
        if not pool:
            return None

        def area(item):
            box = item.get("box") or {}
            try:
                return float(box.get("width") or 0) * float(box.get("height") or 0)
            except (TypeError, ValueError):
                return 0.0

        return min(pool, key=area)

    async def wait_for_clickable_validation(
        self, timeout=validation.CLICK_TIMEOUT, labels=None
    ):
        """Wait until one control is visible, enabled and still for two checks."""
        deadline = time.monotonic() + timeout
        samples = []
        while time.monotonic() < deadline:
            best = self._best_candidate(
                await self._scan_validation_candidates(labels=labels)
            )
            if best is None:
                samples = []
            else:
                if samples and samples[-1].get("frame") != best.get("frame"):
                    samples = []
                samples.append(best)
                if validation.ready_to_click(samples):
                    return best
            await self._sleep(validation.CLICK_POLL)
        return None

    async def _page_signature(self):
        """A small snapshot used to tell whether the click changed the page."""
        signature = {"url": "", "part": "", "question": "", "validation": False}
        if self.page is not None:
            try:
                live = await self.page.evaluate(
                    _PAGE_SIGNATURE_SCRIPT, {"labels": list(VALIDATION_BUTTON_LABELS)}
                )
            except Exception:
                live = None
            if isinstance(live, dict):
                signature.update(live)
                dom_question = str(live.get("question") or "")
                if dom_question:
                    signature["dom_question"] = dom_question
                    self._dom_question = dom_question
        props = self.current_props or {}
        question = (
            (props.get("activityPagination") or {}).get("meta") or {}
        ).get("current_question_number")
        if question is not None:
            signature["question"] = str(question)
        return signature

    @staticmethod
    def _signature_moved(before, after):
        """True when the page moved, by URL, JSON question or visible counter."""
        if validation.answer_accepted(before, after):
            return True
        if isinstance(before, dict) and isinstance(after, dict):
            return before.get("dom_question") != after.get("dom_question")
        return False

    async def slide_fingerprint(self):
        """Short hash of the visible question text, to detect a new slide."""
        if self.page is None:
            return ""
        try:
            text = await self.page.evaluate(_SLIDE_FINGERPRINT_SCRIPT)
        except Exception:
            return ""
        if not isinstance(text, str) or not text.strip():
            return ""
        return hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()[:12]

    async def _wait_for_answer_change(self, before, timeout=validation.ACCEPT_TIMEOUT):
        """True when the page moved within the timeout."""
        elapsed = 0.0
        while elapsed < timeout:
            await self._sleep(0.25)
            elapsed += 0.25
            try:
                live = await self.extract_initial_props()
            except Exception:
                live = None
            if live and "examPart" in live:
                self.current_props = live
            if self._signature_moved(before, await self._page_signature()):
                return True
        return False

    async def _click_candidate(self, candidate, method):
        """Click one candidate with the mouse or with JavaScript."""
        frame = candidate.get("frame_ref")
        if frame is None:
            return False
        try:
            await frame.evaluate(_VALIDATION_SCROLL_SCRIPT, "1")
        except Exception:
            return False
        await self._sleep(0.2)
        if method == "javascript":
            try:
                return bool(await frame.evaluate(_VALIDATION_JS_CLICK_SCRIPT, "1"))
            except Exception:
                return False
        try:
            box = await frame.evaluate(_VALIDATION_SCROLL_SCRIPT, "1")
        except Exception:
            box = None
        if not isinstance(box, dict):
            return False
        offset_x, offset_y = await self._frame_offset(frame)
        try:
            x = offset_x + float(box.get("x") or 0) + float(box.get("width") or 0) / 2
            y = offset_y + float(box.get("y") or 0) + float(box.get("height") or 0) / 2
        except (TypeError, ValueError):
            return False
        mouse = getattr(self.page, "mouse", None)
        if mouse is None:
            return False
        await mouse.click(x, y)
        return True

    async def wait_for_answer_options(self, ans_objects, timeout=ANSWER_READY_TIMEOUT):
        """Wait a little for the slide to render its answer choices."""
        if self.page is None:
            return True
        texts = [
            str(item.get("text") or "").strip()
            for item in (ans_objects or [])
            if str(item.get("text") or "").strip()
        ]
        if not texts:
            return True
        evaluate = getattr(self.page, "evaluate", None)
        if not callable(evaluate):
            return True
        try:
            ready = await evaluate(_ANSWER_READY_SCRIPT, {"texts": texts})
        except Exception:
            return True
        if not isinstance(ready, bool) or ready:
            return True
        attempts = max(1, int(max(0.0, float(timeout)) / ANSWER_READY_POLL))
        for _ in range(attempts):
            if self.shutdown_requested or not self.running:
                return False
            await self._sleep(ANSWER_READY_POLL)
            try:
                ready = await evaluate(_ANSWER_READY_SCRIPT, {"texts": texts})
            except Exception:
                return True
            if not isinstance(ready, bool) or ready:
                return True
        return False

    async def has_answer_controls(self):
        """True while an enabled radio or checkbox answer control is shown."""
        if self.page is None:
            return False
        try:
            return bool(await self.page.evaluate(_ANSWER_CONTROLS_SCRIPT))
        except Exception:
            return False

    async def answer_is_registered(self):
        """True when an answer is confirmed, False when none is, None if unknown."""
        if self._answer_registered is True:
            return True
        count = await self.selected_answer_count()
        if isinstance(count, int):
            return count > 0
        return self._answer_registered

    async def _stop_missing_answer(self, q_num=None):
        """Log a clear reason and pause instead of skipping the question."""
        message = i18n.t("engine.answer_not_registered")
        self.log("[ANSWER] " + message)
        self.set_status(message)
        if getattr(self, "_defer_stop", False):
            self._pending_stop = {"reason": "answer", "slide": q_num}
            return
        self.running = False
        self._selector_failure = True
        self._emit_event("engine_paused", {"reason": "answer", "slide": q_num})

    async def _try_skip_to_next_slide(
        self, part_id, q_num, timeout=5.0, next_labels=None
    ):
        """Click Suivant, then Passer, to leave a slide whose answer cannot move."""
        allowed = list(next_labels if next_labels is not None else NEXT_BUTTON_LABELS)
        for labels in (allowed, list(validation.SKIP_LABELS)):
            clicked = await self.real_click_button_or_link(labels, allow_links=True)
            if clicked and await self._slide_advanced(part_id, q_num, timeout=timeout):
                self.log(
                    "   [ANSWER] "
                    + i18n.t("engine.placement_advanced", button=clicked)
                )
                self._mark_validated(q_num)
                return clicked
        return None

    async def _skip_unanswered_question(self, part_id, q_num, timeout=5.0):
        """Click Passer (skip) so an unrecognised question never blocks."""
        if getattr(self, "shutdown_requested", False):
            return None
        for labels in (list(validation.SKIP_LABELS), list(INCOMPLETE_ANSWER_NEXT_LABELS)):
            clicked = await self.real_click_button_or_link(labels, allow_links=True)
            if clicked and await self._slide_advanced(part_id, q_num, timeout=timeout):
                self.log(
                    "   [ANSWER] "
                    + i18n.t("engine.placement_advanced", button=clicked)
                )
                self._mark_validated(q_num)
                self._emit_progress(
                    "running", total_q=self.current_total_questions, force=True
                )
                return clicked
        return None

    async def _advance_past_missing_answer(self, part_id, q_num):
        """Try Valider, then Suivant or Passer, so a missing answer cannot freeze."""
        if getattr(self, "shutdown_requested", False):
            return False
        message = i18n.t("engine.answer_skipped_after_retry")
        self.log("[ANSWER] " + message)
        self.set_status(message)
        clicked = await self.click_validation_control()
        if clicked and await self._slide_advanced(
            part_id, q_num, timeout=4.0, before_url=self._validation_before_url
        ):
            self.log("[VALIDATE] Validation advanced the slide.")
            self._mark_validated(q_num)
            self._emit_progress(
                "running", total_q=self.current_total_questions, force=True
            )
            return True
        # A missing answer must never press "Terminer" or another end-of-activity
        # control: that would finish the activity with an incomplete answer.
        if await self._try_skip_to_next_slide(
            part_id, q_num, next_labels=INCOMPLETE_ANSWER_NEXT_LABELS
        ):
            self._emit_progress(
                "running", total_q=self.current_total_questions, force=True
            )
            return True
        return False

    async def click_validation_control(self):
        """Find Valider on the whole page, wait for it, then click it once.

        The mouse click comes first. When the page does not move within two
        seconds, one JavaScript click follows. A second fast click could answer
        twice, so the two methods are never fired together.
        """
        self._validation_click_failed = False
        self._validation_before_url = ""
        await self.dismiss_cookie_popup()
        candidate = await self.wait_for_clickable_validation()
        labels_used = VALIDATION_BUTTON_LABELS
        if candidate is None and await self.answer_is_registered() is True:
            # Last question: the footer shows "Terminer" instead of "Valider".
            # It is the validation control there, never a skip control.
            candidate = await self.wait_for_clickable_validation(
                timeout=2.0, labels=LAST_QUESTION_VALIDATION_LABELS
            )
            labels_used = LAST_QUESTION_VALIDATION_LABELS
        if candidate is None:
            return None
        text = str(candidate.get("text") or labels_used[0])[:40]
        before = await self._page_signature()
        self._validation_before_url = str(
            before.get("url") or getattr(self.page, "url", "") or ""
        )
        mouse_changed = await self._click_candidate(candidate, "mouse")
        if mouse_changed:
            mouse_changed = await self._wait_for_answer_change(before)
        javascript_changed = False
        if not mouse_changed:
            self.log(
                "[VALIDATE] The mouse click changed nothing; trying a JavaScript click."
            )
            javascript_changed = await self._click_candidate(candidate, "javascript")
            if javascript_changed:
                javascript_changed = await self._wait_for_answer_change(before)
        method = validation.click_outcome(mouse_changed, javascript_changed)
        if method is None:
            self.log(f"[VALIDATE] '{text}' did not answer with either click method.")
            self._validation_click_failed = True
            return None
        self.log(f"[VALIDATE] '{text}' accepted the click with the {method} method.")
        return text

    async def _stop_validation_no_response(self):
        """Stop the batch when the Valider button does not answer."""
        info = {"screenshot": "", "report": ""}
        if self.page is not None:
            try:
                info = await resolver.report_page_change(
                    self.page, "validate", list(VALIDATION_BUTTON_LABELS), log=self.log
                )
            except Exception as exc:
                self.log(f"[VALIDATE] Could not save the screenshot: {exc}")
        message = i18n.t("engine.validation_no_response")
        screenshot = str(info.get("screenshot") or "")
        if screenshot:
            message = f"{message} {i18n.t('engine.validation_screenshot', path=screenshot)}"
        self.log(message)
        self.set_status(message)
        if getattr(self, "_defer_stop", False):
            self._last_change_report = info
            self._pending_stop = {
                "reason": "validation",
                "message": message,
                "screenshot": screenshot,
                "report": info.get("report", ""),
                "tried": info.get("tried", []),
            }
            return
        self.running = False
        self._selector_failure = True
        self._last_change_report = info
        self._emit_progress("page_changed", force=True)
        self._emit_event(
            "engine_paused",
            {
                "reason": "validation",
                "screenshot": screenshot,
                "report": info.get("report", ""),
            },
        )

    async def test_validation_click(self):
        """One detection pass for the 'Test click' button."""
        if self.page is None:
            return {"found": False, "count": 0, "reason": "no_page"}
        candidates = await self._scan_validation_candidates()
        count = sum(int(item.get("count") or 1) for item in candidates)
        best = self._best_candidate(candidates)
        if best is None:
            return {"found": False, "count": count, "reason": "not_found"}
        return {
            "found": True,
            "count": count,
            "frame": str(best.get("frame") or "main"),
            "text": str(best.get("text") or "")[:40],
            "box": dict(best.get("box") or {}),
            "visible": bool(best.get("visible")),
            "enabled": bool(best.get("enabled")),
            "clickable": validation.is_clickable(best),
            "reason": "",
        }

    def probe_validation_click(self, timeout=20.0):
        """Run one detection pass from the UI thread."""
        loop = getattr(self, "loop", None)
        if loop is None or self.page is None or not self.engine_alive:
            return {"found": False, "count": 0, "reason": "no_page"}
        try:
            future = asyncio.run_coroutine_threadsafe(self.test_validation_click(), loop)
            result = future.result(timeout=timeout)
        except Exception as exc:
            return {"found": False, "count": 0, "reason": str(exc)[:200]}
        if not isinstance(result, dict):
            return {"found": False, "count": 0, "reason": "no_result"}
        return result

    def _mark_validated(self, q_num):
        """Record a slide only after the page really moved past validation."""
        self.mark_slide_advanced(q_num)
        self.resume_slide_attempts = 0
        self._persist_position()

    async def _slide_advanced(self, part_id, q_num, timeout, before_url=None):
        """True when the page moved, either by Inertia state or by URL."""
        changed = await self.wait_for_slide_change(
            part_id, timeout=timeout, old_question=q_num
        )
        if not changed and before_url is not None:
            current_url = str(getattr(self.page, "url", "") or "")
            changed = (
                current_url != str(before_url)
                and ("/correction" in current_url or "/result" in current_url)
            )
        return changed

    async def _advance_special_slide(self, part_id, labels, step, allow_links=False):
        """Click an intro/correction next control, retry once, then report failure."""
        for _attempt in range(2):
            await self.close_popups()
            clicked = await self.real_click_button_or_link(
                labels, allow_links=allow_links
            )
            if clicked and await self.wait_for_slide_change(part_id, timeout=6.0):
                return True
        await self._page_changed_failure(step, labels)
        return False

    async def _page_changed_failure(self, step="control", labels=(), tried=None):
        """Save a screenshot/report and stop the batch without crashing."""
        clean = list(labels or [])
        last = self._last_resolution if isinstance(self._last_resolution, dict) else None
        if tried is None and last and not last.get("found"):
            tried = last.get("tried")
            if not clean:
                clean = list(last.get("labels") or [])
        info = {"screenshot": "", "report": "", "tried": tried or []}
        if self.page is not None and (
            callable(getattr(self.page, "screenshot", None))
            or callable(getattr(self.page, "evaluate", None))
        ):
            try:
                info = await resolver.report_page_change(
                    self.page, step, clean, tried=tried, log=self.log
                )
            except Exception as exc:
                self.log(f"[RESOLVE] Could not save the page-change report: {exc}")
        message = i18n.t("engine.page_changed")
        self.log(message)
        if info.get("screenshot"):
            self.log(f"[RESOLVE] Screenshot: {info['screenshot']}")
        if info.get("report"):
            self.log(f"[RESOLVE] Report: {info['report']}")
        self.set_status(message)
        if getattr(self, "_defer_stop", False):
            self._last_change_report = info
            self._pending_stop = {
                "reason": "selector",
                "step": str(step or ""),
                "message": message,
                "report": info.get("report", ""),
                "screenshot": info.get("screenshot", ""),
                "tried": info.get("tried", []),
            }
            return False
        self.running = False
        self._selector_failure = True
        self._last_change_report = info
        self._emit_progress("page_changed", force=True)
        self._emit_event(
            "engine_paused",
            {
                "reason": "selector",
                "step": str(step or ""),
                "report": info.get("report", ""),
                "screenshot": info.get("screenshot", ""),
            },
        )
        return False

    async def validate_and_advance(self, part_id, q_num):
        """Validate the current slide and move on, retrying a stalled click.

        A single missed click used to leave the loop on the same slide forever:
        the slide was marked solved before validation was confirmed, so no later
        pass tried again. Returns True only after the page really moved.
        """
        validation_clicked = False
        last_clicked = None
        last_next_clicked = None
        last_already_validated = False
        if getattr(self, "_matching_auto_advanced", False):
            # All pairs were matched and the site validated the question by
            # itself, without a Valider click.
            self._matching_auto_advanced = False
            self.log("[VALIDATE] " + i18n.t("engine.matching_auto_validated"))
            self._mark_validated(q_num)
            self._emit_progress(
                "running", total_q=self.current_total_questions, force=True
            )
            return True
        # Never click Valider or a next/skip control until an answer is on record.
        already_validated_page = (
            ("/correction" in self.page.url or "/result" in self.page.url)
            and not await self.has_answer_controls()
        )
        if not already_validated_page and await self.answer_is_registered() is False:
            if getattr(self, "_answer_kind", "") == "placement":
                if await self._advance_past_missing_answer(part_id, q_num):
                    self.note_wrong_answer(skipped=True)
                    return True
            if getattr(self, "stop_on_missing_answer", True):
                await self._stop_missing_answer(q_num)
            else:
                self.log("[ANSWER] " + i18n.t("engine.answer_not_registered"))
            return False
        for attempt in range(1, VALIDATION_MAX_ATTEMPTS + 1):
            # A correction URL already shows the result of the last validation,
            # so a next-only click is safe there. Elsewhere a validation click
            # must happen first: advancing on a next-only click was how a slide
            # could be marked done without ever being validated.
            already_validated = (
                ("/correction" in self.page.url or "/result" in self.page.url)
                and not await self.has_answer_controls()
            )
            last_already_validated = already_validated
            before_validation_url = str(getattr(self.page, "url", "") or "")
            clicked = await self.click_validation_control()
            validation_before_url = self._validation_before_url or before_validation_url
            last_clicked = clicked
            terminer_clicked = bool(
                clicked
                and validation.label_matches(clicked, LAST_QUESTION_VALIDATION_LABELS)
                and not validation.label_matches(clicked, VALIDATION_BUTTON_LABELS)
            )
            if clicked is None and self._validation_click_failed:
                # The button was found and clicked twice, and the page did not
                # move. Looping here only stalls the batch: stop and report.
                await self._stop_validation_no_response()
                return False
            if (
                clicked is None
                and getattr(self, "_answer_kind", "") == "matching"
                and not already_validated
            ):
                # Matching slides often have no Valider button: validation can
                # happen by itself when the last pair lands.
                live_match = await self.matching_state()
                if not live_match.get("detected"):
                    self.log(
                        "[VALIDATE] The matching question advanced after the pairs were matched."
                    )
                    self._mark_validated(q_num)
                    self._emit_progress(
                        "running",
                        total_q=self.current_total_questions,
                        force=True,
                    )
                    return True
                self.log(
                    "[VALIDATE] No Valider button on this matching question; checking the next control."
                )
                break
            if clicked:
                validation_clicked = True
                self.log(
                    f"[VALIDATE] Clicked '{clicked}' (attempt {attempt}/{VALIDATION_MAX_ATTEMPTS})."
                )
                await self._sleep(1.8)
                await self.close_popups()
                await self._record_score(q_num)

            # The last question can open the result page at once.  Record the
            # end of the activity and let the main loop run the result flow.
            if await self.on_result_page():
                self.log("[VALIDATE] End of activity reached: result page shown.")
                self._mark_validated(q_num)
                await self._record_score(q_num)
                self._emit_progress(
                    "running",
                    total_q=self.current_total_questions,
                    force=True,
                )
                return True

            next_clicked = None
            before_next_url = str(getattr(self.page, "url", "") or "")
            if (validation_clicked or already_validated) and not terminer_clicked:
                next_clicked = await self.real_click_button_or_link(
                    NEXT_BUTTON_LABELS, allow_links=True
                )
            elif terminer_clicked:
                # "Terminer" was the validation control and already moved the
                # page; do not click it a second time as a next control.
                self.log("[VALIDATE] 'Terminer' was clicked as the validation control.")
            last_next_clicked = next_clicked
            if next_clicked:
                if clicked:
                    self.log(f"[VALIDATE] Clicked '{next_clicked}' after validation.")
                else:
                    self.log(
                        f"[VALIDATE] Clicked '{next_clicked}' on a correction page."
                    )
                if await self._slide_advanced(
                    part_id, q_num, timeout=7.0, before_url=before_next_url
                ):
                    self.log("[VALIDATE] Slide advanced.")
                    self._mark_validated(q_num)
                    await self._record_score(q_num)
                    self._emit_progress(
                        "running",
                        total_q=self.current_total_questions,
                        force=True,
                    )
                    return True
                self.log("[VALIDATE] The next control did not change the slide.")
            elif clicked:
                # Validation can be slow: give the correction or the next step
                # time to appear before clicking the same control again.
                if await self._slide_advanced(
                    part_id,
                    q_num,
                    timeout=7.0 if terminer_clicked else 3.0,
                    before_url=validation_before_url,
                ):
                    self.log("[VALIDATE] Validation advanced the slide.")
                    self._mark_validated(q_num)
                    await self._record_score(q_num)
                    self._emit_progress(
                        "running",
                        total_q=self.current_total_questions,
                        force=True,
                    )
                    return True
                self.log(f"[VALIDATE] '{clicked}' did not open the next step.")
            elif validation_clicked or already_validated:
                self.log("[VALIDATE] No next control after validation.")
            else:
                self.log("[VALIDATE] No enabled validation button found.")
            if attempt < VALIDATION_MAX_ATTEMPTS:
                await self._sleep(1.2)

        status = await self.validation_control_status()
        if status:
            text = str(status.get("text") or "Valider")[:40]
            if status.get("disabled"):
                selected = await self.selected_answer_count()
                extra = (
                    f" Selected answer inputs: {selected}."
                    if selected is not None
                    else ""
                )
                self.log(
                    f"[VALIDATE] '{text}' is present but disabled. "
                    f"The answer may not be registered.{extra}"
                )
            else:
                self.log(f"[VALIDATE] '{text}' is present but could not be clicked.")
        buttons = await self.visible_button_texts()
        if buttons:
            self.log("[VALIDATE] Visible controls: " + " | ".join(buttons))
        else:
            self.log("[VALIDATE] No visible controls found on the page.")
        details = await self.visible_controls_details()
        if details:
            self.log("[VALIDATE] Control details: " + " | ".join(details))
        # Valider did not move the slide after every attempt: leave it so a
        # single slide can never freeze or end the batch.  After an accepted
        # validation Suivant or Passer is used; without one only Passer is
        # used, never a plain next control that would skip an unanswered slide.
        if validation_clicked or already_validated:
            if await self._try_skip_to_next_slide(part_id, q_num, timeout=4.0):
                self._emit_progress(
                    "running", total_q=self.current_total_questions, force=True
                )
                return True
        elif await self._skip_unanswered_question(part_id, q_num, timeout=4.0):
            self.note_wrong_answer(skipped=True)
            self._emit_progress(
                "running", total_q=self.current_total_questions, force=True
            )
            return True
        control_missing = (
            (not last_clicked and not last_already_validated)
            or bool(last_next_clicked is None and (last_clicked or last_already_validated))
        )
        if control_missing:
            await self._page_changed_failure(
                "validate" if not last_clicked and not last_already_validated else "next",
                VALIDATION_BUTTON_LABELS if not last_clicked and not last_already_validated else NEXT_BUTTON_LABELS,
            )
        return False

    @staticmethod
    def clean_text(val):
        if not val:
            return ""
        text = re.sub(r"<[^>]+>", "", str(val))
        text = text.replace("’", "'").replace("‘", "'").replace("\u00a0", " ")
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def is_choice_question_type(q_type):
        """True for choice questions where header fields are not answer fields."""
        text = str(q_type or "").upper()
        return any(
            marker in text
            for marker in (
                "SINGLE",
                "MULTIPLE",
                "CHECKBOX",
                "RADIO",
                "QCM",
                "MCQ",
                "TRUE_FALSE",
                "TRUE/FALSE",
                "VRAI_FAUX",
                "VRAI/FAUX",
                "FILL_BLANK_SELECT",
                "ASSOCIATE",
                "SORTING",
            )
        )

    @staticmethod
    def is_checkbox_question_type(q_type):
        """True for checkbox/multi-select questions that must not be word-split."""
        text = str(q_type or "").upper()
        return any(
            marker in text
            for marker in ("CHECKBOX", "MULTIPLE", "MULTI_SELECT", "MULTI-SELECT")
        )

    @staticmethod
    def is_right_flag(a):
        if not isinstance(a, dict):
            return False
        for key in ("is_right_answer", "is_correct", "correct"):
            if key not in a:
                continue
            val = a.get(key)
            if val is True or val == 1 or str(val).strip().lower() in ("true", "1", "yes"):
                return True
        return False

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

    @staticmethod
    def _order_key(item, fallback):
        raw = item.get("order") if isinstance(item, dict) else None
        if raw is None:
            raw = item.get("position") if isinstance(item, dict) else None
        try:
            return (0, float(raw), fallback)
        except (TypeError, ValueError):
            return (1, 0.0, fallback)

    def _indexed_answers(self, q):
        answers = q.get("exam_answers", [])
        if not isinstance(answers, list):
            return []
        indexed = []
        for idx, a in enumerate(answers):
            if not isinstance(a, dict):
                continue
            raw_text = (
                a.get("name")
                or a.get("value")
                or a.get("content")
                or a.get("label")
                or ""
            )
            indexed.append(
                {
                    "raw": a,
                    "index": idx,
                    "id": a.get("id"),
                    "text": self.clean_text(raw_text),
                    "img_slug": self.extract_image_slug(a),
                    "is_right": self.is_right_flag(a),
                    "order": a.get("order")
                    if a.get("order") is not None
                    else a.get("position"),
                }
            )
        return indexed

    @staticmethod
    def _mutate_answer_text(text):
        text = str(text or "")
        if " " in text:
            return " ".join(reversed(text.split()))
        return text + "s"

    def json_answer_objects(self, q, sabotage=False):
        """Read the right answer from the live page JSON for the known types.

        Returns None when the type or fields are not handled here, so the
        existing analyzer fallback can answer the question.
        """
        if not isinstance(q, dict):
            return None
        q_type = str(q.get("exam_question_type_code") or "").strip().upper()
        if q_type not in globalexam.JSON_ANSWER_TYPES:
            return None
        indexed = self._indexed_answers(q)
        if not indexed:
            return None
        ordered = sorted(
            enumerate(indexed), key=lambda pair: self._order_key(pair[1], pair[0])
        )
        ordered_items = [item for _index, item in ordered]

        if q_type == globalexam.QUESTION_TYPE_SINGLE_SELECTION:
            right = [item for item in indexed if item["is_right"]]
            if not right:
                return None
            if sabotage:
                wrong = [item for item in indexed if not item["is_right"]]
                if wrong:
                    return [random.choice(wrong)]
                mutated = dict(right[0])
                mutated["text"] = self._mutate_answer_text(mutated["text"])
                return [mutated]
            return right

        if q_type == globalexam.QUESTION_TYPE_FILL_BLANK_RECON:
            chosen = [dict(indexed[0])]
            if sabotage:
                chosen[0]["text"] = self._mutate_answer_text(chosen[0]["text"])
            return chosen

        if q_type in (
            globalexam.QUESTION_TYPE_FILL_BLANK_SELECT,
            globalexam.QUESTION_TYPE_SORTING,
            globalexam.QUESTION_TYPE_ASSOCIATE,
        ):
            chosen = ordered_items
            if sabotage and len(chosen) >= 2:
                chosen = list(reversed(chosen))
            return chosen
        return None

    def extract_answer_objects(self, q, sabotage=False):
        json_answers = self.json_answer_objects(q, sabotage=sabotage)
        if json_answers is not None:
            return json_answers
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
                    const chromeSelector = 'header, nav, footer, [role="banner"], [role="navigation"], [role="contentinfo"], [role="dialog"], .cookie, [class*="cookie"], [id*="cookie"], .modal, [class*="modal"], [class*="navbar"]';
                    const excluded = /^(valider|validate|soumettre|submit|suivant|next|passer|skip|continuer|continue|terminer|finish|précédent|precedent|previous)$/i;
                    const roots = ['[data-question-id]', '[data-question]', '.question', '.question-container', '.exam-question', '.quiz-question', '[class*="question"]', '[class*="answer"]', 'form', 'main', '[role="main"]'];
                    let scope = null;
                    for (const selector of roots) {
                        for (const node of Array.from(document.querySelectorAll(selector))) {
                            const nodeRect = node.getBoundingClientRect();
                            const nodeStyle = window.getComputedStyle(node);
                            if (node.closest(chromeSelector) || nodeRect.width < 5 || nodeRect.height < 5 || nodeStyle.display === 'none' || nodeStyle.visibility === 'hidden') continue;
                            scope = node;
                            break;
                        }
                        if (scope) break;
                    }
                    if (!scope) scope = document.querySelector('#app');
                    if (!scope) return null;
                    const optionCandidates = Array.from(scope.querySelectorAll('label, [role="radio"], [role="checkbox"], [data-answer-id], [data-id], .answer, .answer-item, .option, [class*="answer"] li, li, button'));
                    const containers = [];
                    const seen = new Set();
                    for (const raw of optionCandidates) {
                        const container = raw.closest('label, [role="radio"], [role="checkbox"], [data-answer-id], [data-id], .answer, .answer-item, .option, [class*="answer"] li, li, button') || raw;
                        if (seen.has(container)) continue;
                        seen.add(container);
                        containers.push(container);
                    }
                    const matches = [];

                    for (const el of containers) {
                        if (el.dataset.botUsed === 'true') continue;
                        if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(el.tagName)) continue;
                        if (el.closest(chromeSelector)) continue;
                        if (el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
                        const cls = el.className || '';
                        if (typeof cls === 'string' && (cls.includes('disabled') || cls.includes('opacity-50') || cls.includes('pointer-events-none'))) continue;

                        const rect = el.getBoundingClientRect();
                        if (rect.width < 5 || rect.height < 5) continue;
                        const style = window.getComputedStyle(el);
                        if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) < 0.2) continue;

                        const text = norm(el.innerText || el.textContent || '');
                        if (!text || excluded.test(text)) continue;
                        if (text === target || text.toLowerCase() === targetLower) {
                            matches.push({ el, area: rect.width * rect.height, y: rect.top, exactCase: text === target });
                        }
                    }

                    if (matches.length === 0) return null;
                    matches.sort((a, b) => {
                        if (a.exactCase !== b.exactCase) return a.exactCase ? -1 : 1;
                        if (Math.abs(a.area - b.area) > 50) return a.area - b.area;
                        return b.y - a.y;
                    });

                    const best = matches[0];
                    const clickTarget = best.el;
                    clickTarget.dataset.botUsed = 'true';

                    clickTarget.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                    const finalRect = clickTarget.getBoundingClientRect();
                    return { x: finalRect.left + finalRect.width / 2, y: finalRect.top + finalRect.height / 2, container: true };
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
        option_text = ans_obj.get("text") or ""
        if option_text:
            resolved = await resolver.resolve(
                self.page,
                "answer_option",
                [option_text],
                allow_links=True,
                log=self.log,
                save_fallback=False,
            )
            self._last_resolution = resolved
            if isinstance(resolved, dict) and resolved.get("found"):
                selector = str(resolved.get("selector") or "")
                clicked_resolved = False
                if selector:
                    try:
                        loc = self.page.locator(selector)
                        if await loc.count() > 0 and await loc.first.is_visible():
                            await self._click_control(loc.first, option_text)
                            clicked_resolved = True
                    except Exception:
                        clicked_resolved = False
                if not clicked_resolved:
                    x, y = resolved.get("x"), resolved.get("y")
                    mouse = getattr(self.page, "mouse", None)
                    if isinstance(x, (int, float)) and isinstance(y, (int, float)) and mouse is not None:
                        await asyncio.sleep(0.15)
                        await mouse.click(x, y)
                        clicked_resolved = True
                if clicked_resolved:
                    self.log(f"   [OPTION CLICK] Option #{ans_obj.get('index', 0) + 1}")
                    await asyncio.sleep(0.45)
                    return True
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
                if (rect.width < 2 || rect.height < 2) return null;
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
        resolved = await resolver.resolve(
            self.page,
            "answer_slot",
            resolver.DEFAULT_SLOT_LABELS,
            field_kind="slot",
            field_index=q_idx,
            log=self.log,
        )
        self._last_resolution = resolved
        if isinstance(resolved, dict) and resolved.get("found"):
            x, y = resolved.get("x"), resolved.get("y")
            mouse = getattr(self.page, "mouse", None)
            if isinstance(x, (int, float)) and isinstance(y, (int, float)) and mouse is not None:
                await asyncio.sleep(0.15)
                await mouse.click(x, y)
                await asyncio.sleep(0.4)
                return True
            selector = str(resolved.get("selector") or "")
            if selector:
                try:
                    loc = self.page.locator(selector)
                    if await loc.count() > 0:
                        await self._click_control(loc.first, "slot")
                        await asyncio.sleep(0.4)
                        return True
                except Exception:
                    pass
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
        resolved = await resolver.resolve(
            self.page,
            "answer_field",
            resolver.DEFAULT_FIELD_LABELS,
            field_kind="text",
            field_index=q_idx,
            log=self.log,
        )
        self._last_resolution = resolved
        if not isinstance(resolved, dict) or not resolved.get("found"):
            return False
        selector = str(resolved.get("selector") or "")
        if not selector:
            return False
        try:
            target_input = self.page.locator(selector).first
            await target_input.evaluate("el => el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' })")
        except Exception:
            return False
        await asyncio.sleep(0.15)
        try:
            box = await target_input.bounding_box()
        except Exception:
            box = None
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
        resolved = await resolver.resolve(
            self.page,
            "answer_select",
            (),
            field_kind="select",
            field_index=q_idx,
            log=self.log,
        )
        self._last_resolution = resolved
        if not isinstance(resolved, dict) or not resolved.get("found"):
            return False
        selector = str(resolved.get("selector") or "")
        if not selector:
            return False
        try:
            target_select = self.page.locator(selector).first
            await target_select.evaluate("el => el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' })")
        except Exception:
            return False
        await asyncio.sleep(0.15)
        try:
            await target_select.select_option(label=ans_text)
            await asyncio.sleep(0.35)
            return True
        except Exception:
            return False

    async def answer_selected_state(self, ans_obj):
        """True/False when the answer is a radio or checkbox, None when unknown."""
        try:
            state = await self.page.evaluate(
                _ANSWER_STATE_SCRIPT,
                {"id": ans_obj.get("id"), "text": ans_obj.get("text") or ""},
            )
        except Exception:
            return None
        return state if state in (True, False) else None

    async def click_answer_input(self, ans_obj):
        """Click the real radio/checkbox so the site enables its Valider button."""
        try:
            clicked = await self.page.evaluate(
                _CLICK_ANSWER_INPUT_SCRIPT,
                {"id": ans_obj.get("id"), "text": ans_obj.get("text") or ""},
            )
        except Exception:
            return False
        return bool(clicked)

    async def ensure_answer_selected(self, ans_obj, total_options, q_idx=0):
        """A text click can miss the radio; make the input itself selected."""
        await asyncio.sleep(0.15)
        state = await self.answer_selected_state(ans_obj)
        if state is True:
            return True
        count = await self.selected_answer_count()
        if state is None and isinstance(count, int) and count > 0:
            return True
        index = ans_obj.get("index")
        fallback = f"Image#{(index + 1) if isinstance(index, int) else 1}"
        label = (ans_obj.get("text") or fallback)[:50]
        self.log(f"   [ANSWER] '{label}' is not selected yet; selecting its control.")
        if await self.click_answer_input(ans_obj):
            await asyncio.sleep(0.2)
            state = await self.answer_selected_state(ans_obj)
            if state is True:
                return True
            count = await self.selected_answer_count()
            if state is None and isinstance(count, int) and count > 0:
                return True
        if await self.click_image_or_indexed_option(ans_obj, total_options, q_idx):
            await asyncio.sleep(0.2)
            state = await self.answer_selected_state(ans_obj)
            if state is True:
                return True
            count = await self.selected_answer_count()
            if state is None and isinstance(count, int) and count > 0:
                return True
        final_state = await self.answer_selected_state(ans_obj)
        final_count = await self.selected_answer_count()
        if final_state is True or (
            final_state is None and isinstance(final_count, int) and final_count > 0
        ):
            return True
        self.log(
            f"   [ANSWER] Could not select '{label}'. No answer is registered; "
            "stopping this question."
        )
        return False

    @staticmethod
    def is_placement_question_type(q_type):
        """True for word-bank, sorting and pairing slides with no radio inputs."""
        return str(q_type or "").upper() in (
            globalexam.QUESTION_TYPE_FILL_BLANK_SELECT,
            globalexam.QUESTION_TYPE_SORTING,
            globalexam.QUESTION_TYPE_ASSOCIATE,
        )

    async def filled_blank_state(self, words=None):
        """Return blank slots {'detected','filled','total'} for placement slides."""
        empty = {"detected": False, "filled": 0, "total": 0}
        if self.page is None:
            return empty
        try:
            state = await self.page.evaluate(
                _FILLED_BLANKS_SCRIPT, {"words": list(words or [])}
            )
        except Exception:
            return empty
        if not isinstance(state, dict):
            return empty
        try:
            filled = int(state.get("filled") or 0)
            total = int(state.get("total") or 0)
        except (TypeError, ValueError):
            return empty
        raw_empty = state.get("empty")
        empty = []
        if isinstance(raw_empty, list):
            for item in raw_empty:
                try:
                    empty.append(int(item))
                except (TypeError, ValueError):
                    continue
        raw_filled_words = state.get("filled_words")
        filled_words = (
            [str(item) for item in raw_filled_words if str(item or "").strip()]
            if isinstance(raw_filled_words, list)
            else []
        )
        result = {
            "detected": bool(state.get("detected")),
            "filled": filled,
            "total": total,
            "empty": empty,
            "filled_words": filled_words,
        }
        # The real-site term-placement widget also reports how many word tiles
        # are still in the pool; placement_fill_complete needs that count.
        if "pool" in state:
            try:
                result["pool"] = int(state.get("pool") or 0)
            except (TypeError, ValueError):
                result["pool"] = 0
        if "placed" in state:
            try:
                result["placed"] = int(state.get("placed") or 0)
            except (TypeError, ValueError):
                result["placed"] = filled
        return result

    async def _click_choice_answer(
        self,
        ans,
        ans_objects,
        total_options,
        q_idx=0,
        checkbox_question=False,
        sabotage=False,
    ):
        """Click one answer word or option; True when a click landed."""
        ans_text = ans.get("text")
        ok = False
        if ans_text:
            ok = await self.real_click_word_on_screen(ans_text)
            if not ok and len(ans_objects) == 1:
                if await self.try_open_blank_slot(q_idx):
                    ok = await self.real_click_word_on_screen(ans_text)
            if not ok and " " in ans_text and not checkbox_question:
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
        return ok

    async def word_order_state(self, ans_objects):
        """Read the placed word tiles and the tiles left in the pool."""
        empty = {
            "detected": False,
            "box_found": False,
            "placed": 0,
            "placed_words": [],
            "total": 0,
            "pool": 0,
            "pool_words": [],
            "order_ok": False,
        }
        if self.page is None:
            return empty
        words = [
            str(item.get("text") or "").strip()
            for item in (ans_objects or [])
            if str(item.get("text") or "").strip()
        ]
        if not words:
            return empty
        try:
            state = await self.page.evaluate(
                _WORD_ORDER_STATE_SCRIPT, {"words": words}
            )
        except Exception:
            return empty
        if not isinstance(state, dict):
            return empty
        raw_placed = state.get("placed_words")
        placed_words = (
            [str(item) for item in raw_placed if str(item or "").strip()]
            if isinstance(raw_placed, list)
            else []
        )
        raw_pool = state.get("pool_words")
        pool_words = (
            [str(item) for item in raw_pool if str(item or "").strip()]
            if isinstance(raw_pool, list)
            else []
        )
        try:
            placed = int(state.get("placed") or len(placed_words) or 0)
            pool = int(state.get("pool") or len(pool_words) or 0)
            total = int(state.get("total") or len(words))
        except (TypeError, ValueError):
            return empty
        return {
            "detected": bool(state.get("detected") or state.get("box_found")),
            "box_found": bool(state.get("box_found") or state.get("detected")),
            "placed": placed,
            "placed_words": placed_words,
            "total": total,
            "pool": pool,
            "pool_words": pool_words,
            "order_ok": bool(state.get("order_ok")),
        }

    async def click_word_order_tile(self, word, zone="pool", index=None):
        """Click one placed tile (zone='box') or one pool tile (zone='pool')."""
        if self.page is None:
            return False
        try:
            coords = await self.page.evaluate(
                _WORD_ORDER_CLICK_SCRIPT,
                {"word": str(word or ""), "zone": zone, "index": index},
            )
        except Exception:
            return False
        if not isinstance(coords, dict):
            return False
        x, y = coords.get("x"), coords.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return False
        mouse = getattr(self.page, "mouse", None)
        if mouse is None:
            return False
        try:
            await self._sleep(0.15)
            await mouse.click(x, y)
            await self._sleep(0.35)
            return True
        except Exception:
            return False

    @staticmethod
    def placement_fill_complete(state, total_answers, placed, failed):
        """True only when every blank is filled and no pool tile remains."""
        if isinstance(state, dict) and "pool" in state:
            pool = int(state.get("pool") or 0)
            tiles = int(state.get("placed") or 0)
            total_slots = max(int(total_answers or 0), int(state.get("total") or 0))
            return pool == 0 and total_slots > 0 and tiles >= total_slots and not failed
        if isinstance(state, dict) and state.get("detected"):
            total_slots = int(state.get("total") or 0)
            filled = int(state.get("filled") or 0)
            return total_slots > 0 and filled >= total_slots
        return placed >= total_answers and not failed

    async def confirm_placement_fill(self):
        """Click the small in-question confirm control after all blanks are filled."""
        if self.page is None:
            return None
        try:
            clicked = await self.real_click_button_or_link(
                ("Validate", "Confirmer", "Confirm"), allow_links=False
            )
        except Exception:
            return None
        if clicked:
            await self._sleep(0.4)
        return clicked

    @staticmethod
    def matching_key(text):
        """Normalised text used to compare phrases and tiles."""
        return validation.normalise_label(text)

    async def matching_state(self):
        """Read left phrases, dashed boxes and pool tiles of a matching slide."""
        empty = {
            "detected": False,
            "boxes": [],
            "left": [],
            "tiles": [],
            "total_boxes": 0,
            "filled_count": 0,
            "complete": False,
        }
        if self.page is None:
            return empty
        try:
            state = await self.page.evaluate(_MATCHING_STATE_SCRIPT)
        except Exception:
            return empty
        if not isinstance(state, dict):
            return empty

        def items(value):
            if not isinstance(value, list):
                return []
            return [dict(item) for item in value if isinstance(item, dict)]

        boxes = items(state.get("boxes"))
        left = items(state.get("left"))
        tiles = items(state.get("tiles"))
        try:
            total = int(state.get("total_boxes") or len(boxes))
        except (TypeError, ValueError):
            total = len(boxes)
        try:
            filled = int(state.get("filled_count") or 0)
        except (TypeError, ValueError):
            filled = 0
        return {
            "detected": bool(state.get("detected")),
            "boxes": boxes,
            "left": left,
            "tiles": tiles,
            "total_boxes": total,
            "filled_count": filled,
            "complete": bool(state.get("complete")),
        }

    async def matching_click(self, role, index=None):
        """Click one left phrase, box or pool tile found by matching_state."""
        if self.page is None:
            return False
        try:
            coords = await self.page.evaluate(
                _MATCHING_POINT_SCRIPT,
                {"role": str(role), "index": index},
            )
        except Exception:
            return False
        if not isinstance(coords, dict):
            return False
        x, y = coords.get("x"), coords.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return False
        mouse = getattr(self.page, "mouse", None)
        if mouse is None:
            return False
        try:
            await self._sleep(0.12)
            await mouse.click(x, y)
            await self._sleep(0.25)
            return True
        except Exception:
            return False

    async def matching_drag(self, source_role, source_index, target_role, target_index):
        """Drag a pool tile onto a dashed box with the mouse."""
        if self.page is None:
            return False
        mouse = getattr(self.page, "mouse", None)
        if mouse is None:
            return False
        points = []
        for role, index in (
            (source_role, source_index),
            (target_role, target_index),
        ):
            try:
                point = await self.page.evaluate(
                    _MATCHING_POINT_SCRIPT,
                    {"role": str(role), "index": index},
                )
            except Exception:
                return False
            if not isinstance(point, dict):
                return False
            x, y = point.get("x"), point.get("y")
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                return False
            points.append((x, y))
        (sx, sy), (tx, ty) = points
        try:
            await self._sleep(0.12)
            await mouse.move(sx, sy)
            await mouse.down()
            for step in range(1, 9):
                await mouse.move(
                    sx + (tx - sx) * step / 8,
                    sy + (ty - sy) * step / 8,
                )
                await self._sleep(0.03)
            await self._sleep(0.08)
            await mouse.up()
            await self._sleep(0.3)
            return True
        except Exception:
            return False

    def matching_pairs(self, q, ans_objects, left_texts, tile_texts):
        """Map each left phrase to the right tile text from the answer data.

        Returns a dict keyed by ``matching_key(left phrase)``.  It handles
        answers grouped by order (two entries per pair), explicit partner
        fields and ordered answer lists (pairs one after another, left half
        then right half, or right tiles alone).
        """
        left_actual = {}
        for text in left_texts or []:
            key = self.matching_key(text)
            if key and key not in left_actual:
                left_actual[key] = str(text).strip()
        tile_actual = {}
        for text in tile_texts or []:
            key = self.matching_key(text)
            if key and key not in tile_actual:
                tile_actual[key] = str(text).strip()
        if not left_actual or not tile_actual:
            return {}

        def norm_order(value):
            if value is None:
                return None
            text = str(value).strip()
            if not text:
                return None
            try:
                return f"{float(text):g}"
            except ValueError:
                return text.lower()

        items = []
        for index, ans in enumerate(ans_objects or []):
            if not isinstance(ans, dict):
                continue
            text = str(ans.get("text") or "").strip()
            raw = ans.get("raw") if isinstance(ans.get("raw"), dict) else {}
            items.append(
                {
                    "key": self.matching_key(text),
                    "order": norm_order(ans.get("order")),
                    "raw": raw,
                    "index": index,
                }
            )
        mapping = {}

        # 1. Explicit partner fields on the raw answer objects.
        partner_fields = (
            "match",
            "matched",
            "matches",
            "matching",
            "right",
            "left",
            "pair",
            "paired_with",
            "corresponding",
            "association",
            "associate",
            "target",
            "partner",
        )
        for item in items:
            if item["key"] not in left_actual or not item["raw"]:
                continue
            for field in partner_fields:
                value = item["raw"].get(field)
                candidates = []
                if isinstance(value, str):
                    candidates.append(value)
                elif isinstance(value, dict):
                    for sub in ("name", "text", "label", "value", "content"):
                        if isinstance(value.get(sub), str):
                            candidates.append(value[sub])
                for candidate in candidates:
                    partner_key = self.matching_key(candidate)
                    if partner_key in tile_actual:
                        mapping[item["key"]] = tile_actual[partner_key]
                        break
                if item["key"] in mapping:
                    break

        # 2. Answers grouped by "order": two entries share one pair number.
        if not mapping:
            groups = {}
            for item in items:
                if item["order"] is None:
                    continue
                groups.setdefault(item["order"], []).append(item)
            for group in groups.values():
                if len(group) != 2:
                    continue
                left_items = [g for g in group if g["key"] in left_actual]
                tile_items = [g for g in group if g["key"] in tile_actual]
                if len(left_items) == 1 and len(tile_items) == 1:
                    mapping[left_items[0]["key"]] = tile_actual[
                        tile_items[0]["key"]
                    ]

        # 3. Ordered answer list: consecutive pairs, left half then right
        # half, or the right tiles alone in pair order.
        distinct = []
        seen = set()
        for item in items:
            if item["key"] and item["key"] not in seen:
                seen.add(item["key"])
                distinct.append(item["key"])
        left_count = len(left_actual)
        if not mapping and len(distinct) == 2 * left_count:
            candidate = {}
            valid = True
            for pos in range(0, 2 * left_count, 2):
                first, second = distinct[pos], distinct[pos + 1]
                if first in left_actual and second in tile_actual:
                    candidate[first] = tile_actual[second]
                elif second in left_actual and first in tile_actual:
                    candidate[second] = tile_actual[first]
                else:
                    valid = False
                    break
            if valid and len(candidate) == left_count:
                mapping = candidate
        if not mapping and len(distinct) == 2 * left_count:
            first_half = distinct[:left_count]
            second_half = distinct[left_count:]
            if all(k in left_actual for k in first_half) and all(
                k in tile_actual for k in second_half
            ):
                mapping = {
                    first_half[i]: tile_actual[second_half[i]]
                    for i in range(left_count)
                }
        if (
            not mapping
            and len(distinct) == left_count
            and all(k in tile_actual for k in distinct)
        ):
            left_order = [
                self.matching_key(text)
                for text in left_texts or []
                if self.matching_key(text)
            ]
            mapping = {
                left_order[i]: tile_actual[distinct[i]]
                for i in range(min(left_count, len(left_order)))
                if i < len(distinct)
            }
        return mapping

    def _matching_box_state(self, state, box_index):
        for box in state.get("boxes") or []:
            try:
                if int(box.get("index")) == int(box_index):
                    return box
            except (TypeError, ValueError):
                continue
        return None

    def _matching_left_text(self, state, box_index):
        for item in state.get("left") or []:
            try:
                linked = int(item.get("box_index", item.get("index")))
            except (TypeError, ValueError):
                continue
            if linked == int(box_index):
                return str(item.get("text") or "")
        return ""

    def _matching_tile_for(self, state, target_key):
        for tile in state.get("tiles") or []:
            if self.matching_key(tile.get("text")) == target_key:
                return tile
        return None

    def _matching_box_matches(self, state, box_index, target_key):
        box = self._matching_box_state(state, box_index)
        if box is None:
            return False
        text = str(box.get("text") or "").strip()
        if not text:
            return False
        key = self.matching_key(text)
        if key == target_key:
            return True
        shorter = min(len(key), len(target_key))
        return shorter >= 4 and (target_key in key or key in target_key)

    def _matching_complete(self, state, pairs):
        """True only when every box holds its correct right tile."""
        if not isinstance(state, dict) or not state.get("detected"):
            return False
        boxes = state.get("boxes") or []
        if not boxes:
            return False
        for box in boxes:
            index = box.get("index")
            if not str(box.get("text") or "").strip():
                return False
            left_text = self._matching_left_text(state, index)
            target = pairs.get(self.matching_key(left_text))
            if target is None:
                continue
            if not self._matching_box_matches(
                state, index, self.matching_key(target)
            ):
                return False
        return True

    async def _try_matching_mode(self, mode, box_index, target_text):
        """One click or drag pattern for one pair; True when the box fills."""
        target_key = self.matching_key(target_text)
        if mode == "left_then_tile":
            state = await self.matching_state()
            left_text = self._matching_left_text(state, box_index)
            left_key = self.matching_key(left_text)
            found = None
            for item in state.get("left") or []:
                if self.matching_key(item.get("text")) == left_key:
                    found = item
                    break
            if found is None:
                return False
            if not await self.matching_click("left", found.get("index")):
                return False
            await self._sleep(0.25)
            state = await self.matching_state()
            tile = self._matching_tile_for(state, target_key)
            if tile is None:
                return False
            if not await self.matching_click("tile", tile.get("index")):
                return False
        elif mode == "tile_then_box":
            state = await self.matching_state()
            tile = self._matching_tile_for(state, target_key)
            if tile is None:
                return False
            if not await self.matching_click("tile", tile.get("index")):
                return False
            await self._sleep(0.25)
            await self.matching_state()
            if not await self.matching_click("box", box_index):
                return False
        elif mode == "box_then_tile":
            if not await self.matching_click("box", box_index):
                return False
            await self._sleep(0.25)
            state = await self.matching_state()
            tile = self._matching_tile_for(state, target_key)
            if tile is None:
                return False
            if not await self.matching_click("tile", tile.get("index")):
                return False
        elif mode == "drag_tile_box":
            state = await self.matching_state()
            tile = self._matching_tile_for(state, target_key)
            if tile is None:
                return False
            if not await self.matching_drag(
                "tile", tile.get("index"), "box", box_index
            ):
                return False
        else:
            return False
        await self._sleep(0.35)
        after = await self.matching_state()
        return self._matching_box_matches(after, box_index, target_key)

    async def solve_matching_answers(self, q, ans_objects, sabotage=False):
        """Match every left phrase to its right tile, then check all boxes."""
        self._placement_incomplete = True
        self._matching_auto_advanced = False
        state = await self.matching_state()
        if not state.get("detected"):
            return False
        left_texts = [str(item.get("text") or "") for item in (state.get("left") or [])]
        tile_texts = [str(item.get("text") or "") for item in (state.get("tiles") or [])]
        pairs = self.matching_pairs(q, ans_objects, left_texts, tile_texts)
        if not pairs:
            if len(left_texts) == len(tile_texts) and left_texts:
                pairs = {
                    self.matching_key(left): tile
                    for left, tile in zip(left_texts, tile_texts)
                    if self.matching_key(left)
                }
                self.log("   [ANSWER] " + i18n.t("engine.matching_pair_fallback"))
            else:
                self.log("   [ANSWER] " + i18n.t("engine.matching_failed"))
                return False
        if sabotage and len(pairs) >= 2:
            keys = list(pairs)
            values = [pairs[key] for key in keys]
            pairs = {
                keys[i]: values[(i + 1) % len(values)]
                for i in range(len(keys))
            }
        total = int(state.get("total_boxes") or len(state.get("boxes") or []))
        self.log("   [ANSWER] " + i18n.t("engine.matching_start", total=total))
        self.report_live_action(i18n.t("live.screen.action_matching"))
        before_sig = await self._page_signature()
        modes = list(MATCHING_INTERACTION_MODES)
        for _round in range(MATCHING_MAX_ROUNDS):
            if getattr(self, "shutdown_requested", False):
                return False
            state = await self.matching_state()
            if not state.get("detected") or self._matching_complete(state, pairs):
                break
            progressed = False
            for box in state.get("boxes") or []:
                if getattr(self, "shutdown_requested", False):
                    break
                box_index = box.get("index")
                state = await self.matching_state()
                current = self._matching_box_state(state, box_index)
                if current is None:
                    continue
                left_text = self._matching_left_text(state, box_index)
                target = pairs.get(self.matching_key(left_text))
                if not target:
                    continue
                target_key = self.matching_key(target)
                if self._matching_box_matches(state, box_index, target_key):
                    continue
                if str(current.get("text") or "").strip():
                    # The box already holds another tile: leave it for the
                    # next round instead of stacking two tiles in one box.
                    continue
                if self._matching_tile_for(state, target_key) is None:
                    continue
                placed = False
                for mode in modes:
                    if await self._try_matching_mode(mode, box_index, target):
                        placed = True
                        if modes[0] != mode:
                            modes.remove(mode)
                            modes.insert(0, mode)
                        self.log(
                            "   [ANSWER] "
                            + i18n.t(
                                "engine.matching_pair",
                                left=left_text[:40],
                                right=target[:40],
                            )
                        )
                        break
                if placed:
                    progressed = True
            if self._matching_complete(await self.matching_state(), pairs):
                break
            if not progressed:
                self.log("   [ANSWER] " + i18n.t("engine.matching_retry"))
                await self._sleep(0.5)
        state = await self.matching_state()
        if not state.get("detected"):
            # The page moved after a pair landed, for example an automatic
            # validation after the last match.
            self._matching_auto_advanced = True
            self.answers_given += max(1, total)
            self._placement_incomplete = False
            self.log(
                "   [ANSWER] "
                + i18n.t("engine.matching_placed", placed=total, total=total)
            )
            self.log("   [ANSWER] " + i18n.t("engine.matching_auto_validated"))
            return True
        if not self._matching_complete(state, pairs):
            self._placement_incomplete = True
            self.log("   [ANSWER] " + i18n.t("engine.matching_failed"))
            return False
        placed_count = int(state.get("filled_count") or total)
        self.answers_given += placed_count
        self.log(
            "   [ANSWER] "
            + i18n.t("engine.matching_placed", placed=placed_count, total=total)
        )
        self._placement_incomplete = False
        await self._sleep(0.8)
        after_state = await self.matching_state()
        after_sig = await self._page_signature()
        if (not after_state.get("detected")) or self._signature_moved(
            before_sig, after_sig
        ):
            self._matching_auto_advanced = True
            self.log("   [ANSWER] " + i18n.t("engine.matching_auto_validated"))
        return True

    async def solve_word_order_answers(self, ans_objects, state):
        """Place every pool word in sentence order, cut wrong tiles, confirm."""
        expected = [
            str(item.get("text") or "").strip()
            for item in (ans_objects or [])
            if str(item.get("text") or "").strip()
        ]
        expected_lower = [word.lower() for word in expected]
        total = len(expected)
        self._placement_incomplete = True
        if total == 0:
            return False
        for _step in range(WORD_ORDER_MAX_STEPS):
            if getattr(self, "shutdown_requested", False):
                return False
            state = await self.word_order_state(ans_objects)
            if not state.get("detected"):
                break
            placed_words = [
                str(word or "").lower()
                for word in (state.get("placed_words") or [])
            ]
            placed = int(state.get("placed") or len(placed_words) or 0)
            pool = int(state.get("pool") or 0)
            if not placed_words and placed > 0:
                prefix_ok = bool(state.get("order_ok"))
            else:
                prefix_ok = placed_words == expected_lower[: len(placed_words)]
            if (
                pool == 0
                and placed == total
                and placed_words == expected_lower
            ):
                confirm = await self.confirm_placement_fill()
                if confirm:
                    self.log(
                        "   [ANSWER] "
                        + i18n.t("engine.placement_confirmed", button=confirm)
                    )
                self.answers_given += total
                self.log(
                    "   [ANSWER] "
                    + i18n.t("engine.placement_placed", placed=total, total=total)
                )
                self._placement_incomplete = False
                return True
            # A tile in the wrong place, or too many tiles in the box: cut it
            # back to the pool so the sentence can be built in order again.
            if placed_words and (not prefix_ok or len(placed_words) > total):
                cut_index = 0 if not prefix_ok else len(placed_words) - 1
                clicked = await self.click_word_order_tile(
                    "", zone="box", index=cut_index
                )
                if not clicked:
                    await self._sleep(0.3)
                continue
            if len(placed_words) < total:
                next_word = expected[len(placed_words)]
                clicked = await self.click_word_order_tile(next_word, zone="pool")
                if not clicked:
                    clicked = await self.real_click_word_on_screen(next_word)
                if not clicked:
                    self.log("   [ANSWER] " + i18n.t("engine.placement_retry"))
                    await self._sleep(0.4)
                continue
            # Words are in order but the pool still has extra tiles: do not
            # complete the question.
            if pool > 0:
                break
            await self._sleep(0.3)
        self._placement_incomplete = True
        self.log("   [ANSWER] " + i18n.t("engine.word_order_failed"))
        return False

    async def solve_placement_answers(
        self, ans_objects, total_options, q_idx=0, sabotage=False
    ):
        """Fill every blank with a chosen term, confirm the fill, then validate."""
        order_state = await self.word_order_state(ans_objects)
        if order_state.get("detected"):
            return await self.solve_word_order_answers(ans_objects, order_state)
        words = [
            str(item.get("text") or "").strip()
            for item in ans_objects
            if str(item.get("text") or "").strip()
        ]
        unique_words = list(dict.fromkeys(words))
        total = len(ans_objects)

        async def place(targets, open_slots=False):
            placed_count = 0
            failed = []
            for ans in targets:
                if getattr(self, "shutdown_requested", False):
                    break
                if open_slots:
                    # The term list closes after a choice; reopen the next empty
                    # blank so the next term lands in that blank.
                    try:
                        await self.try_open_blank_slot(q_idx)
                    except Exception:
                        pass
                if await self._click_choice_answer(
                    ans, ans_objects, total_options, q_idx, False, sabotage
                ):
                    placed_count += 1
                else:
                    failed.append(ans)
            return placed_count, failed

        placed, failed = await place(ans_objects)
        state = await self.filled_blank_state(unique_words)
        attempts = 1
        while attempts < PLACEMENT_FILL_MAX_ATTEMPTS and not self.placement_fill_complete(
            state, total, placed, failed
        ):
            attempts += 1
            detected = bool(state.get("detected"))
            filled_now = int(state.get("filled") or 0)
            self.log("   [ANSWER] " + i18n.t("engine.placement_retry"))
            try:
                await self.page.evaluate(
                    "() => document.querySelectorAll('[data-bot-used]').forEach(el => delete el.dataset.botUsed)"
                )
            except Exception:
                pass
            if detected and filled_now > 0:
                # Some blanks already hold a term: retry only the missing terms.
                done = [str(item).lower() for item in (state.get("filled_words") or [])]
                targets = [
                    a
                    for a in ans_objects
                    if str(a.get("text") or "").strip().lower() not in done
                ] or list(ans_objects)
                retry_placed, retry_failed = await place(targets, open_slots=True)
                placed += retry_placed
                failed = retry_failed
            elif detected or not failed:
                placed, failed = await place(ans_objects, open_slots=True)
            else:
                retry_placed, retry_failed = await place(failed, open_slots=True)
                placed += retry_placed
                failed = retry_failed
            state = await self.filled_blank_state(unique_words)
        filled = int(state.get("filled") or 0)
        detected = bool(state.get("detected"))
        confirmed = self.placement_fill_complete(state, total, placed, failed)
        if confirmed:
            if detected:
                confirm = await self.confirm_placement_fill()
                if confirm:
                    self.log(
                        "   [ANSWER] "
                        + i18n.t("engine.placement_confirmed", button=confirm)
                    )
            self.answers_given += min(placed, total)
            shown = filled if detected else placed
            total_slots = max(total, int(state.get("total") or 0))
            self.log(
                "   [ANSWER] "
                + i18n.t(
                    "engine.placement_placed",
                    placed=min(shown, total_slots),
                    total=total_slots,
                )
            )
            self._placement_incomplete = False
            return True
        self._placement_incomplete = True
        self.log("   [ANSWER] " + i18n.t("engine.placement_failed"))
        return False

    async def solve_question(self, q, q_idx=0, sabotage=False):
        await self.dismiss_cookie_popup()
        self._answer_registered = False
        self._answer_kind = ""
        self._placement_incomplete = False
        self._matching_auto_advanced = False
        self._unsupported_question = False
        q_type = (q.get("exam_question_type_code") or "").upper()
        checkbox_question = self.is_checkbox_question_type(q_type)
        field_detection = not self.is_choice_question_type(q_type)
        raw_answers = q.get("exam_answers", [])
        json_answers = self.json_answer_objects(q, sabotage=sabotage)
        if (
            not sabotage
            and json_answers is None
            and isinstance(raw_answers, list)
            and raw_answers
            and not any(self.is_right_flag(item) for item in raw_answers)
        ):
            self.log(
                "   [ANSWER] No correct answer is marked on this question; "
                "waiting and retrying instead of guessing."
            )
            return False
        total_options = len(q.get("exam_answers", []))
        ans_objects = (
            json_answers
            if json_answers is not None
            else self.extract_answer_objects(q, sabotage=sabotage)
        )
        if json_answers is not None:
            self.log("[ANSWER] Using the fresh page JSON answer.")
        else:
            self.log("[ANSWER] Using the page analyzer fallback.")
        mode_tag = "SABOTAGE (Intentional Error)" if sabotage else "ACCURATE"
        summary = [a["text"] or f"Image#{a['index']+1}" for a in ans_objects]
        self.log(f"[Q#{q_idx + 1} | {mode_tag}] {q_type} -> {summary}")

        if not ans_objects:
            self._unsupported_question = True
            return False
        if not await self.wait_for_answer_options(ans_objects):
            self.log("   [ANSWER] The answer choices did not appear; stopping this question.")
            return False
        if field_detection and await resolver.has_visible(self.page, "select"):
            selected = False
            for ans in ans_objects:
                if ans["text"]:
                    if await self.try_native_select(ans["text"], q_idx):
                        selected = True
            if not selected:
                await self._page_changed_failure("answer_select", ())
                return False
            self._answer_registered = True
            return True

        if field_detection and await resolver.has_visible(self.page, "text"):
            typed = False
            for ans in ans_objects:
                if ans["text"]:
                    if await self.try_type_into_input(ans["text"], q_idx):
                        typed = True
            if not typed:
                await self._page_changed_failure(
                    "answer_field", resolver.DEFAULT_FIELD_LABELS
                )
                return False
            self._answer_registered = True
            return True

        matching = {}
        if q_type not in (
            globalexam.QUESTION_TYPE_SORTING,
            globalexam.QUESTION_TYPE_FILL_BLANK_SELECT,
            globalexam.QUESTION_TYPE_FILL_BLANK_RECON,
        ):
            candidate_matching = await self.matching_state()
            if candidate_matching.get("detected") and int(
                candidate_matching.get("total_boxes") or 0
            ) >= 1:
                # A real matching layout wins over hidden radio/checkbox inputs
                # that some themes keep in the DOM for accessibility.
                matching = candidate_matching
        if matching.get("detected"):
            self._answer_kind = "matching"
            if await self.solve_matching_answers(q, ans_objects, sabotage=sabotage):
                self._answer_registered = True
                return True
            self._answer_registered = False
            return False

        placement_question = self.is_placement_question_type(q_type)
        if placement_question and q_type == globalexam.QUESTION_TYPE_ASSOCIATE:
            if await self.has_answer_controls():
                placement_question = False
        if placement_question:
            self._answer_kind = "placement"
            if await self.solve_placement_answers(
                ans_objects, total_options, q_idx, sabotage=sabotage
            ):
                self._answer_registered = True
                return True
            self._answer_registered = False
            return False

        clicked_all = True
        confirmed = 0
        for ans in ans_objects:
            ok = await self._click_choice_answer(
                ans, ans_objects, total_options, q_idx, checkbox_question, sabotage
            )
            if ok:
                ok = await self.ensure_answer_selected(ans, total_options, q_idx)
            if ok:
                confirmed += 1
                self.answers_given += 1
            else:
                clicked_all = False
        if not clicked_all or confirmed == 0:
            self._answer_registered = False
            if q_type not in (
                globalexam.QUESTION_TYPE_SINGLE_SELECTION,
                globalexam.QUESTION_TYPE_FILL_BLANK_SELECT,
                globalexam.QUESTION_TYPE_ASSOCIATE,
                globalexam.QUESTION_TYPE_FILL_BLANK_RECON,
                globalexam.QUESTION_TYPE_SORTING,
            ):
                # An unknown question type: let the batch press Passer and go on.
                self._unsupported_question = True
            self.log(
                "   [ANSWER] No answer was registered; stopping this question instead of skipping it."
            )
            return False
        checked = await self.selected_answer_count()
        if isinstance(checked, int) and checked <= 0:
            self._answer_registered = False
            self.log(
                "   [ANSWER] No radio or checkbox answer is checked; stopping this question instead of skipping it."
            )
            return False
        self._answer_registered = True
        return True

    def build_sabotage_set(self, total_slides=10):
        exact_wrong = total_slides * (1.0 - (self.target_accuracy / 100.0))
        base_wrong = int(exact_wrong)
        remainder = exact_wrong - base_wrong
        num_wrong = base_wrong + (1 if random.random() < remainder else 0)
        num_wrong = max(0, min(total_slides, num_wrong))
        slides = list(range(1, total_slides + 1))
        sabotage_slides = set(random.sample(slides, num_wrong))
        self.log(
            i18n.t(
                "engine.accuracy_plan",
                accuracy=self.target_accuracy,
                wrong=num_wrong,
                total=total_slides,
            )
        )
        return sabotage_slides

    def note_wrong_answer(self, *, skipped=False):
        """Count one wrong answer in the current activity.

        A skipped question counts as a wrong answer, the same as an
        intentional miss from the accuracy plan.  The plan reads this count,
        so it never adds deliberate errors on top of skipped questions.
        """
        self._activity_wrong_answers = (
            int(getattr(self, "_activity_wrong_answers", 0) or 0) + 1
        )
        if skipped:
            self.log(
                "[ANSWER] "
                + i18n.t(
                    "engine.skip_counted_wrong",
                    wrong=self._activity_wrong_answers,
                )
            )
        return self._activity_wrong_answers

    def accuracy_plan_allows_wrong(self, planned_wrong):
        """True while the activity still allows an intentional wrong answer."""
        wrong = int(getattr(self, "_activity_wrong_answers", 0) or 0)
        return wrong < int(planned_wrong or 0)

    def _prepare_profile(self):
        active_profile_dir = self.profile_dir or profile_directory()
        try:
            os.makedirs(active_profile_dir, mode=0o700, exist_ok=True)
        except OSError:
            suffix = "_mac" if IS_MAC else "_win"
            active_profile_dir = tempfile.mkdtemp(prefix=f"orbit_browser_profile{suffix}-")
        restrict_permissions(active_profile_dir, 0o700)

        removed_locks = clear_singleton_locks(active_profile_dir)
        if removed_locks:
            self.log(i18n.t("engine.stale_locks", names=", ".join(removed_locks)))
        return active_profile_dir

    def _cdp_browser_alive(self):
        """True while the launched multi-mode browser process is still alive."""
        process = getattr(self, "browser_process", None) or getattr(
            self, "_browser_process", None
        )
        if process is None:
            return True
        poll = getattr(process, "poll", None)
        if not callable(poll):
            return True
        try:
            return poll() is None
        except Exception:
            return False

    async def _launch_browser_context(self, playwright, browser_args, allow_install=True):
        cdp_port = getattr(self, "cdp_port", None)
        if cdp_port:
            # A multi-mode browser was already opened with its own profile and
            # debugging port. Attach to that window, retrying while the browser
            # process is still starting, instead of launching a second copy.
            endpoint = f"http://127.0.0.1:{cdp_port}"
            deadline = time.monotonic() + CDP_ATTACH_TIMEOUT
            last_error = ""
            self.log(f"[SYSTEM] Connecting to browser on port {cdp_port}...")
            while True:
                remaining = max(0.1, deadline - time.monotonic())
                timeout_ms = min(
                    CDP_CONNECT_TIMEOUT_MS, max(1000, int(remaining * 1000))
                )
                try:
                    browser = await playwright.chromium.connect_over_cdp(
                        endpoint, timeout=timeout_ms
                    )
                    if browser.contexts:
                        context = browser.contexts[0]
                    else:
                        context = await browser.new_context(
                            viewport=dict(DESKTOP_VIEWPORT)
                        )
                    return context, browser
                except Exception as err:
                    last_error = (
                        str(err).strip().splitlines()[0]
                        if str(err).strip()
                        else err.__class__.__name__
                    )
                    if not self._cdp_browser_alive():
                        self.log(
                            f"[WARNING] Browser on port {cdp_port} unavailable: {last_error[:160]}"
                        )
                        return None, None
                    if time.monotonic() >= deadline:
                        break
                    await self._sleep(
                        min(CDP_ATTACH_POLL, max(0.05, deadline - time.monotonic()))
                    )
            message = (
                f"CDP endpoint on port {cdp_port} not ready: {last_error[:140]}"
            )
            self.log(f"[WARNING] {message}")
            raise RuntimeError(message)
        active_profile_dir = self._prepare_profile()
        installed, chromium_ready = ensure_browser(self.log, self.set_status)
        forced_browser = getattr(self, "browser_name", None)
        if forced_browser:
            installed = [
                candidate
                for candidate in installed
                if getattr(candidate, "name", candidate) == forced_browser
            ]
            # A multi-mode account never silently switches to another browser.
            chromium_ready = False
        hidden_window = bool(getattr(self, "_hidden_window_fallback", False))
        launch_args = list(browser_args)
        if hidden_window:
            launch_args.extend(HIDDEN_WINDOW_ARGS)
        plan = build_launch_plan(
            active_profile_dir,
            launch_args,
            installed,
            chromium_ready,
            headless=bool(getattr(self, "headless", True)) and not hidden_window,
        )

        if not plan:
            self.log("[FATAL] " + browser_status_message(installed, chromium_ready))
            self.set_status(i18n.t("engine.no_browser_available"))
            return None, None

        missing_engine = False
        for label, opts, is_persistent in plan:
            try:
                self.log(f"[SYSTEM] Launching {label}...")
                if is_persistent:
                    context = await playwright.chromium.launch_persistent_context(**opts)
                    return context, None
                launch_opts = {key: value for key, value in opts.items() if key != "viewport"}
                browser = await playwright.chromium.launch(**launch_opts)
                context = await browser.new_context(viewport=dict(DESKTOP_VIEWPORT))
                return context, browser
            except Exception as err:
                message = str(err)
                if "Executable doesn't exist" in message or "playwright install" in message:
                    missing_engine = True
                first_line = message.strip().splitlines()[0] if message.strip() else err.__class__.__name__
                self.log(f"[WARNING] {label} unavailable: {first_line[:160]}")

        # A detected browser can still fail to start (policy, a broken install,
        # a locked profile). Install the bundled Chromium as a second path
        # instead of leaving Setup stuck on "browser detected".
        if allow_install and (missing_engine or not chromium_ready):
            self.log("[SETUP] Trying Playwright Chromium as a fallback...")
            if await asyncio.to_thread(install_playwright_chromium, self.log):
                return await self._launch_browser_context(playwright, browser_args, allow_install=False)

        self.log("[FATAL] " + i18n.t("engine.no_browser"))
        return None, None

    async def main_loop(self):
        """Keep the browser engine alive across transient driver disconnects.

        Playwright's driver is a separate Node process. If it exits during launch
        the first attempt raises "Connection closed while reading from the
        driver" and the old dashboard stayed dead forever. This supervisor opens
        a fresh driver, with bounded backoff, and also honours a manual restart.
        """
        self.engine_alive = True
        self.engine_error = None
        restarts = 0
        try:
            while not self.shutdown_requested:
                try:
                    self._check_restart()
                    await self._run_engine()
                    # ``_run_engine`` returns when it cannot launch any browser,
                    # or when the user quits; do not spin in that case. A browser
                    # launch failure is a real stop, so keep the same evidence as
                    # an exception path for the next support bundle.
                    if self.engine_error and not self.shutdown_requested:
                        message = str(self.engine_error).strip().splitlines()[0][:180]
                        self.log(f"[FATAL] EngineError: {message}")
                        self._record_engine_error(
                            RuntimeError(message), message
                        )
                        self._emit_event("engine_stopped", {"message": message})
                    break
                except EngineRestartRequested:
                    self.running = False
                    self.browser_ready = False
                    self.engine_ready_at = None
                    self.update_telemetry("ENG", False)
                    await self._close_browser()
                    if self.shutdown_requested:
                        break
                    self.log(i18n.t("engine.restart_requested"))
                    self.set_status(i18n.t("engine.restarting"))
                    self.recovering = True
                    restarts = 0
                    await self._sleep(0.4)
                except Exception as exc:
                    was_running = self.running
                    self.running = False
                    self.browser_ready = False
                    self.update_telemetry("ENG", False)
                    await self._close_browser()
                    if self.shutdown_requested:
                        break

                    message = str(exc).strip() or exc.__class__.__name__
                    first_line = message.splitlines()[0][:180]
                    self.engine_error = message
                    # A session that worked for a minute is a new incident, not
                    # the third failure of an already unhealthy launch.
                    if engine_session_was_stable(self.engine_ready_at):
                        restarts = 0
                    self.engine_ready_at = None
                    if not engine_error_is_transient(message):
                        self.log(i18n.t("engine.engine_stopped", message=first_line))
                        self.log(f"[FATAL] {exc.__class__.__name__}: {first_line}")
                        if was_running:
                            await self._log_batch_stop("engine")
                        self._record_engine_error(exc, first_line)
                        self.set_status(i18n.t("engine.error_stopped"))
                        self._emit_event("engine_stopped", {"message": first_line})
                        break

                    self.recovering = True
                    self.resume_after_reconnect = was_running
                    restarts += 1
                    self.restart_count = restarts
                    if restarts > ENGINE_MAX_RESTARTS:
                        self.log(
                            i18n.t(
                                "engine.engine_stopped_after",
                                count=ENGINE_MAX_RESTARTS,
                                message=first_line,
                            )
                        )
                        self.log(i18n.t("engine.restart_hint"))
                        self.log(f"[FATAL] {exc.__class__.__name__}: {first_line}")
                        if was_running:
                            await self._log_batch_stop("engine")
                        self._record_engine_error(exc, first_line)
                        self.set_status(i18n.t("engine.error_stopped"))
                        self._emit_event("engine_stopped", {"message": first_line})
                        break

                    delay = engine_restart_delay(restarts)
                    self.log(
                        i18n.t(
                            "engine.connection_lost",
                            message=first_line,
                            count=restarts,
                            max=ENGINE_MAX_RESTARTS,
                            delay=delay,
                        )
                    )
                    self.set_status(i18n.t("engine.restarting_auto"))
                    await self._sleep(delay)
        finally:
            self.engine_alive = False
            self.browser_ready = False
            # Keep the red STOP pill visible after a real failure; the status
            # line and the log already point at Restart Engine.
            if not self.engine_error:
                self.update_telemetry("ENG", False)

    async def _run_engine(self):
        self._selector_failure = False
        from playwright.async_api import async_playwright

        self._check_restart()
        async with async_playwright() as playwright:
            self.log(i18n.t("engine.launching_log"))
            self.set_status(i18n.t("engine.launching"))

            browser_args = [
                "--disable-background-timer-throttling",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions"
            ]
            if getattr(self, "debug_port", None):
                browser_args.append(f"--remote-debugging-port={self.debug_port}")

            self.context, self.browser = await self._launch_browser_context(playwright, browser_args)
            if not self.context:
                self.engine_error = "No compatible browser could be launched."
                self.log("[FATAL] No compatible browser could be launched.")
                self.set_status(i18n.t("engine.error_launch"))
                return
            # A restart may arrive while a slow browser is still starting.
            self._check_restart()

            self.update_telemetry("ENG", True)

            desired_page_url = globalexam.entry_url_for(
                self.resume_url
                or getattr(self, "start_url", "https://auth.global-exam.com/login")
            )
            self.page = select_browser_page(self.context.pages, desired_page_url)
            if self.page is None:
                self.page = await self.context.new_page()
            self.page.on("response", self.handle_response)

            # A restart can reopen the exact activity saved by the previous
            # run, not just the login page.
            saved_batch = orbit_state.load_batch(self.batch_state_path)
            if saved_batch and saved_batch["target"] == self.target_activities:
                self.batch_target = saved_batch["target"]
                self.completed_activities = saved_batch["completed"]
                self.last_result_url = saved_batch["last_result"] or None
                self.resume_question = saved_batch.get("question") or 0
                self.current_part_id = saved_batch.get("part_id")
                self.batch_id = saved_batch.get("batch_id") or ""
                if not self.resume_url:
                    self.resume_url = saved_batch["url"] or None

            target_url = globalexam.entry_url_for(
                self.resume_url
                or getattr(self, "start_url", "https://auth.global-exam.com/login")
            )
            if self.resume_url:
                self.log(i18n.t("engine.resume_open", url=self.resume_url))
                if self.resume_question:
                    self.log(i18n.t("engine.resume_slide", slide=self.resume_question))
                if target_url != self.resume_url:
                    self.log(
                        "[SYSTEM] Entering the activity from the parcours page instead of opening its URL directly."
                    )
            else:
                self.log("[SYSTEM] Navigating to GlobalExam login...")
            try:
                await self.page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
            except Exception as nav_err:
                self.log(f"[WARNING] Initial page load slow, continuing anyway: {nav_err}")
            await self.dismiss_cookie_popup()
            await self.close_popups()

            # Sign in with the GlobalExam account from the app settings.
            if self.has_globalexam_credentials() and not globalexam.is_logged_in(self.page):
                logged_in = await self._login_globalexam()
                if not logged_in and await self._switch_to_hidden_window_if_blocked():
                    raise EngineRestartRequested()
            elif not self.has_globalexam_credentials():
                self.log(i18n.t("globalexam.log.no_account"))
                self.report_live_action(i18n.t("globalexam.log.no_account"))

            self.browser_ready = True
            self.engine_error = None
            self.engine_ready_at = time.monotonic()
            if getattr(self, "live_capture_enabled", False):
                self._cancel_live_capture()
                self.set_live_view_active(True)
            if self.ready_callback:
                try:
                    self.ready_callback()
                except Exception as exc:  # a UI callback must not kill the engine
                    self.log(f"[WARNING] Ready callback failed: {exc}")

            if self.recovering:
                self.set_status(i18n.t("engine.reconnected"))
                self.recovering = False
            elif globalexam.is_logged_in(self.page):
                self.set_status(i18n.t("globalexam.status.signed_in"))
                if not self.live_action:
                    self.report_live_action(i18n.t("live.screen.action_ready"))
            else:
                self.set_status(i18n.t("engine.waiting_login"))

            last_cookie_check = 0.0
            while not self.shutdown_requested:
                self._check_restart()
                self._defer_stop = False
                self._pending_stop = None
                if not self.running:
                    if time.monotonic() - last_cookie_check >= 2.0:
                        await self.close_popups()
                        await self.dismiss_cookie_popup()
                        last_cookie_check = time.monotonic()
                    await asyncio.sleep(0.4)
                    continue

                target_total = self.target_activities
                saved = orbit_state.load_batch(self.batch_state_path)
                resumed_same_batch = self._same_saved_batch(saved, target_total)
                if saved and saved["target"] == target_total:
                    completed_activities = saved["completed"]
                    self.last_result_url = saved["last_result"] or None
                    self._seed_batch_activity_skips(saved)
                    if not self.resume_url:
                        self.resume_url = saved["url"] or None
                    self.resume_question = saved.get("question") or 0
                    self.batch_id = saved.get("batch_id") or self.batch_id or uuid.uuid4().hex
                    self.log(
                        i18n.t(
                            "engine.resume_continue",
                            completed=completed_activities,
                            target=target_total,
                        )
                    )
                else:
                    completed_activities = 0
                    self.last_result_url = None
                    self.resume_url = None
                    self.resume_question = 0
                    self.current_question = 0
                    self.current_part_id = None
                    self.batch_id = uuid.uuid4().hex
                    self._reset_batch_activity_skips()
                    orbit_state.save_batch(
                        self.batch_state_path, target_total, 0, batch_id=self.batch_id
                    )
                if not self.batch_id:
                    self.batch_id = uuid.uuid4().hex
                self.resume_slide_attempts = 0
                self.batch_target = target_total
                self.completed_activities = completed_activities
                self.restart_count = 0
                if not resumed_same_batch:
                    # Only a new batch starts the score and the clock from
                    # zero; a pause or a reconnect in the same batch keeps
                    # them, so a Farm score target and the elapsed time stay
                    # correct.
                    self._reset_batch_score()
                elif self._progress_started_at is None:
                    self._progress_started_at = time.monotonic()
                self._last_progress_signature = None
                self.set_progress(
                    completed_activities / max(1, target_total),
                    i18n.t(
                        "progress.status",
                        completed=completed_activities,
                        total=target_total,
                    ),
                )
                self._emit_progress("running", force=True)

                if not await self._ensure_activity_page_with_retry():
                    label = await self._log_batch_stop("activity")
                    message = i18n.t("engine.batch_stopped_status", reason=label)
                    self.set_status(message)
                    self.report_live_action(message)
                    self.running = False
                    self._emit_event("engine_paused", {"reason": "activity"})
                    continue
                self._fresh_props_url = None
                self._activity_started_at = time.monotonic()
                self._farm_time_skipped_url = ""
                self._farm_force_next_activity = False

                self.current_props = await self.extract_initial_props()
                if not self.current_props or "examPart" not in self.current_props:
                    self.log("[SYNC] Reloading page to capture Inertia state...")
                    try:
                        await self.page.reload(wait_until="domcontentloaded", timeout=15000)
                    except Exception:
                        pass
                    await asyncio.sleep(2.0)
                    await self.dismiss_cookie_popup()
                    await self.close_popups()
                    self.current_props = await self.extract_initial_props()
                    self._fresh_props_url = str(getattr(self.page, "url", "") or "")

                slide_counter = 0
                self._last_solved_slide_key = ""
                self._solved_key_repeats = 0
                self._activity_wrong_answers = 0

                meta_total_obj = (
                    (self.current_props.get("activityPagination") or {}).get("meta") or {}
                    if self.current_props
                    else {}
                )
                total_q = (
                    meta_total_obj.get("total")
                    or meta_total_obj.get("total_question_count")
                    or 10
                )
                if not isinstance(total_q, int) or total_q <= 0:
                    total_q = 10
                self.current_total_questions = total_q
                self._emit_progress("running", total_q=total_q, force=True)
                sabotage_slides = self.build_sabotage_set(total_q)
                self.reset_guard()
                self._defer_stop = True
                self._pending_stop = None
                self._batch_stop_logged = False

                while self.running and completed_activities < target_total:
                    self._check_restart()
                    await asyncio.sleep(1.3)
                    await self.dismiss_cookie_popup()
                    await self.close_popups()
                    if getattr(self, "guard_dismiss_popup", False):
                        self.guard_dismiss_popup = False
                        try:
                            await globalexam.dismiss_unknown_popup(
                                self.page, log=self.log, sleep=self._sleep
                            )
                        except Exception:
                            pass
                    alert = await self._guard_observe()
                    if alert:
                        outcome = await self._recover_from_guard_alert(alert)
                        if outcome == "stop":
                            break
                        continue

                    current_url = self.page.url
                    result_page = await self.on_result_page(current_url)
                    farm_time_up = (
                        not result_page
                        and self.farm_time_target_seconds > 0
                        and self.has_farm_target()
                        and current_url != self._farm_time_skipped_url
                        and self.farm_time_limit_reached()
                    )
                    # The app JSON is only fresh on a full page load.  Reload
                    # once per activity content URL before reading answers.
                    if (
                        callable(getattr(self.page, "reload", None))
                        and "/activity/" in current_url
                        and not result_page
                        and "/result" not in current_url
                        and "/correction" not in current_url
                        and getattr(self, "_fresh_props_url", None) != current_url
                    ):
                        fresh_props = await self.refresh_question_props()
                        if fresh_props:
                            self.current_props = fresh_props
                        self._fresh_props_url = str(
                            getattr(self.page, "url", "") or current_url
                        )
                    if not result_page:
                        self.last_result_url = None
                    new_result = bool(
                        result_page and current_url != self.last_result_url
                    )
                    if result_page or farm_time_up:
                        # Count each result page once; the loop can observe the
                        # same page more than once while it waits/scrolls, even
                        # after a pause or a relaunch.  An activity that used
                        # its Farm time limit also counts as one activity and
                        # the bot opens the next one.  A result page already
                        # counted must still leave for the next activity.
                        if result_page:
                            self.last_result_url = current_url
                        else:
                            self._farm_time_skipped_url = current_url
                            self._farm_force_next_activity = True
                        self._remember_activity_skip(current_url)
                        if new_result or farm_time_up:
                            if not result_page:
                                self.log(
                                    i18n.t(
                                        "farm.log.activity_time",
                                        minutes=max(
                                            1,
                                            int(
                                                round(
                                                    self.farm_time_target_seconds / 60.0
                                                )
                                            ),
                                        ),
                                    )
                                )
                            completed_activities += 1
                            self.completed_activities = completed_activities
                            if completed_activities < target_total:
                                orbit_state.save_batch(
                                    self.batch_state_path,
                                    target_total,
                                    completed_activities,
                                    url="" if farm_time_up else (self.resume_url or ""),
                                    last_result="" if farm_time_up else current_url,
                                    batch_id=self.batch_id,
                                    visited=sorted(self._batch_skip_ids),
                                )
                        # The saved slide belongs to the activity that just ended;
                        # carrying it into the next one made the engine skip slides.
                        self._reset_slide_tracking()
                        prog = completed_activities / max(1, target_total)
                        self.set_progress(
                            prog,
                            i18n.t(
                                "progress.status",
                                completed=completed_activities,
                                total=target_total,
                            ),
                        )
                        self._emit_progress("running", force=True)
                        if new_result:
                            self.log(f"\n[COMPLETED] Activity {completed_activities}/{target_total} finished!")

                        decision = self._farm_batch_decision(
                            completed_activities, target_total
                        )
                        if decision is not None:
                            farm_state = decision["farm"]
                            farm_reached = decision["reason"] == "farm_reached"
                            farm_limit = decision["reason"] == "farm_limit"
                            reason = decision["reason"]
                            reported_target = decision["reported_target"]
                            orbit_state.clear_batch(self.batch_state_path)
                            if farm_reached:
                                score_text = (
                                    f"{farm_state['score']:g} %"
                                    if farm_state["score_available"]
                                    else "-"
                                )
                                self.log(
                                    i18n.t(
                                        "farm.log.reached",
                                        activities=completed_activities,
                                        score=score_text,
                                        time=farm.format_time(
                                            farm_state["elapsed_seconds"]
                                        ),
                                    )
                                )
                            elif farm_limit:
                                if (
                                    self.farm_score_target > 0
                                    and not farm_state["score_available"]
                                ):
                                    self.log(i18n.t("farm.log.score_unavailable"))
                                self.log(
                                    i18n.t(
                                        "farm.log.limit",
                                        activities=completed_activities,
                                    )
                                )
                            else:
                                self.log("[BATCH DONE] All requested activities completed!")
                            self._emit_progress("finished", force=True)
                            self.set_status(
                                i18n.t(
                                    "engine.completed",
                                    completed=completed_activities,
                                    target=reported_target,
                                )
                            )
                            self._emit_event(
                                "batch_complete",
                                {
                                    "completed": completed_activities,
                                    "target": reported_target,
                                    "minutes": self.time_per_activity_mins,
                                    "accuracy": self.target_accuracy,
                                    "answers": max(0, int(self.answers_given or 0)),
                                    "score": progress.score_percentage(
                                        self.score_correct,
                                        self.score_total,
                                        self.score_available,
                                    ),
                                    "duration": (
                                        max(0, int(time.monotonic() - self._progress_started_at))
                                        if self._progress_started_at is not None
                                        else 0
                                    ),
                                    "restarts": max(0, int(self.restart_count or 0)),
                                    "batch_id": self.batch_id,
                                    "activity": self._activity_name(),
                                    "reason": reason,
                                    "farm": farm_state,
                                },
                            )
                            # Reset the batch counters only after the finished
                            # progress and the completion event carried the
                            # final numbers (completed/target, questions).
                            self.resume_url = None
                            self.last_result_url = None
                            self.batch_target = 0
                            self.completed_activities = 0
                            self.resume_question = 0
                            self.current_question = 0
                            self.current_part_id = None
                            self.current_total_questions = 0
                            self._batch_stop_logged = True
                            self._activity_started_at = None
                            self._farm_force_next_activity = False
                            self._reset_batch_activity_skips()
                            self.running = False
                            break

                        self.report_live_action(i18n.t("live.screen.action_next_activity"))
                        self.log("[NEXT ACTIVITY] Opening the next activity from the parcours...")
                        await asyncio.sleep(2.0)
                        await self.dismiss_result_popups()
                        await self.close_popups()

                        if not self.auto_chain and not self.has_farm_target():
                            self.log("[PAUSE] Auto-chain is OFF. Bot paused.")
                            self.set_status(i18n.t("engine.paused_next"))
                            self._batch_stop_logged = True
                            self.running = False
                            continue

                        # Same retry budget as the batch start: one slow
                        # parcours load must not pause the batch and force a
                        # new Start click after every activity.
                        if await self._ensure_activity_page_with_retry():
                            self._activity_started_at = time.monotonic()
                            self._farm_time_skipped_url = ""
                            self._farm_force_next_activity = False
                            self._fresh_props_url = None
                            self.current_props = await self.extract_initial_props()
                            slide_counter = 0
                            self._reset_slide_tracking()
                            meta_total_obj = (
                                (self.current_props.get("activityPagination") or {}).get("meta") or {}
                                if self.current_props
                                else {}
                            )
                            total_q = (
                                meta_total_obj.get("total")
                                or meta_total_obj.get("total_question_count")
                                or 10
                            )
                            if not isinstance(total_q, int) or total_q <= 0:
                                total_q = 10
                            self.current_total_questions = total_q
                            self._emit_progress("running", total_q=total_q, force=True)
                            sabotage_slides = self.build_sabotage_set(total_q)
                        else:
                            await self._page_changed_failure(
                                "next_activity",
                                ["Continuer", "Lancer", "Activité suivante"],
                            )
                            if self._pending_stop:
                                await self._resolve_batch_stop(
                                    "selector", key="next_activity"
                                )
                            self._fresh_props_url = None
                        continue

                    live_props = await self.extract_initial_props()
                    if live_props and (
                        "examPart" in live_props or "examQuestions" in live_props
                    ):
                        self.current_props = live_props
                    if not self.current_props:
                        continue

                    part_id = self._part_id_from_props(
                        self.current_props, str(self.page.url or "")
                    )
                    questions = self.current_props.get("examQuestions", {}).get("data", [])

                    if (
                        ("/correction" in self.current_url or "/correction" in self.page.url)
                        and not await self.has_answer_controls()
                    ):
                        await self._advance_special_slide(
                            part_id,
                            list(globalexam.ACTIVITY_CORRECTION_NEXT_LABELS)
                            + list(NEXT_BUTTON_LABELS),
                            "next",
                            allow_links=True,
                        )
                        if self._pending_stop:
                            await self._resolve_batch_stop(
                                "selector", key=f"{part_id}_correction"
                            )
                        self._fresh_props_url = None
                        continue

                    if len(questions) == 0:
                        self.log(f"[MEDIA SLIDE] Advancing past media/intro ({part_id})...")
                        intro_labels = [
                            "Suivant",
                            "Passage",
                            "Continuer",
                            "Commencer",
                            "Démarrer",
                            "Passer",
                        ]
                        await self._advance_special_slide(
                            part_id, intro_labels, "intro_next"
                        )
                        if self._pending_stop:
                            await self._resolve_batch_stop(
                                "selector", key=f"{part_id}_intro"
                            )
                        self._fresh_props_url = None
                        continue

                    if len(questions) > 0:
                        if self.page.url != self._selector_checked_url and "/activity/" in self.page.url:
                            await self.check_selectors()
                            self._selector_checked_url = self.page.url

                        q_num = self.current_props.get("activityPagination", {}).get("meta", {}).get("current_question_number", slide_counter)
                        current_slide_key = f"{part_id}_Q{q_num}"
                        dom_sig = await self._page_signature()
                        dom_q = str(dom_sig.get("dom_question") or "")
                        if dom_q and dom_q != str(q_num):
                            # The pagination JSON can lag behind the visible
                            # counter: the page text says it is another question.
                            current_slide_key = f"{part_id}_Q{q_num}_D{dom_q}"
                        if current_slide_key == self._last_solved_slide_key:
                            self._solved_key_repeats += 1
                            if self._solved_key_repeats > 2:
                                # The slide was marked done but the page still
                                # shows it. Try to answer or skip it again
                                # instead of waiting for the watchdog.
                                self.log(i18n.t("engine.slide_stuck_retry"))
                                self._last_solved_slide_key = ""
                                self._solved_key_repeats = 0
                        else:
                            self._solved_key_repeats = 0

                        # A saved slide can be far ahead of the reopened activity.
                        # The old three-click cap silently resumed in the wrong
                        # place; allow enough clicks for the whole activity while
                        # still stopping if the page stops advancing.
                        try:
                            saved_slide = int(self.resume_question)
                        except (TypeError, ValueError):
                            saved_slide = 0
                        # Cap by the activity length, not by a fixed 60: a
                        # saved slide past 60 must still resume in place.
                        slide_cap = max(1, int(total_q or 0)) + 2
                        fast_forward_limit = max(
                            3, min(saved_slide + 1, slide_cap)
                        )
                        if self.should_fast_forward(q_num) and self.resume_slide_attempts < fast_forward_limit:
                            self.resume_slide_attempts += 1
                            self.log(i18n.t("engine.fast_forward", slide=self.resume_question))
                            skipped = await self.real_click_button_or_link(
                                ["Suivant", "Passage", "Continuer", "Next"]
                            )
                            if skipped:
                                # Re-read the page on the next loop instead of
                                # waiting for a part change that may not happen
                                # when slides share the same part id.
                                await asyncio.sleep(1.2)
                                continue
                            self.log(
                                i18n.t("engine.fast_forward_failed", slide=self.resume_question)
                            )
                            self.resume_question = 0
                        elif self.should_fast_forward(q_num):
                            self.log(
                                i18n.t("engine.fast_forward_failed", slide=self.resume_question)
                            )
                            self.resume_question = 0

                        if current_slide_key != self._last_solved_slide_key:
                            slide_counter += 1

                            meta_obj = (self.current_props.get("activityPagination") or {}).get("meta") or {}
                            meta_total = meta_obj.get("total") or meta_obj.get("total_question_count")
                            if isinstance(meta_total, int) and meta_total > 0 and meta_total != total_q:
                                total_q = meta_total
                                sabotage_slides = self.build_sabotage_set(total_q)

                            self.set_status(
                                i18n.t(
                                    "engine.solving",
                                    activity=completed_activities + 1,
                                    target=target_total,
                                    slide=q_num,
                                    total=total_q,
                                )
                            )
                            self.report_live_action(
                                i18n.t(
                                    "live.screen.action_question",
                                    question=q_num,
                                    total=total_q,
                                )
                            )
                            try:
                                self.current_question = max(0, int(q_num or 0))
                            except (TypeError, ValueError):
                                self.current_question = 0
                            self.current_part_id = part_id
                            self.current_total_questions = total_q
                            self._emit_progress("running", total_q=total_q)
                            self._persist_position()

                            try:
                                await self.page.evaluate("() => document.querySelectorAll('[data-bot-used]').forEach(el => delete el.dataset.botUsed)")
                            except Exception:
                                pass

                            if self.rhythm_name == "fast":
                                target_delay_per_slide = (self.time_per_activity_mins * 60) / float(total_q)
                                actual_sleep = max(1.2, target_delay_per_slide - 10)
                                self.log(
                                    f"[PACING] Q#{q_num}/{total_q}: waiting {int(actual_sleep)}s "
                                    "before answering (time-per-activity pacing)..."
                                )
                                if not await self._human_pause(actual_sleep):
                                    self.running = False
                                    break
                            else:
                                pause = self.rhythm.pause()
                                if pause > 0:
                                    self.log(
                                        i18n.t(
                                            "pacing.log_pause",
                                            seconds=pacing.format_pause(pause),
                                        )
                                    )
                                    if not await self._human_pause(pause):
                                        self.running = False
                                        break

                            planned_wrong_slide = (
                                (q_num in sabotage_slides)
                                or (slide_counter in sabotage_slides)
                            )
                            # Skipped questions count as wrong answers, so the
                            # accuracy plan does not add deliberate errors on
                            # top of them.
                            should_sabotage = (
                                planned_wrong_slide
                                and self.accuracy_plan_allows_wrong(
                                    len(sabotage_slides)
                                )
                            )
                            if planned_wrong_slide and not should_sabotage:
                                self.log(
                                    "[ANSWER] "
                                    + i18n.t("engine.sabotage_cancelled_quota")
                                )
                            all_handled = True
                            for q_idx, q in enumerate(questions):
                                sab_this = should_sabotage and (q_idx == 0)
                                ok = await self.solve_question(q, q_idx, sabotage=sab_this)
                                if not ok:
                                    all_handled = False

                            if not all_handled:
                                self.log(i18n.t("engine.validation_partial"))
                            if not all_handled or await self.answer_is_registered() is False:
                                kind = getattr(self, "_answer_kind", "")
                                if kind == "placement" and getattr(
                                    self, "_placement_incomplete", False
                                ):
                                    if getattr(self, "_placement_retry_key", None) != current_slide_key:
                                        self._placement_retry_key = current_slide_key
                                        self._placement_retry_loops = 0
                                    self._placement_retry_loops = int(
                                        getattr(self, "_placement_retry_loops", 0) or 0
                                    ) + 1
                                    if self._placement_retry_loops <= PLACEMENT_INCOMPLETE_LOOP_RETRIES:
                                        self.report_live_action(
                                            i18n.t("live.screen.action_placing_words")
                                        )
                                        self.log(
                                            i18n.t("engine.placement_incomplete_retry")
                                        )
                                        await self._sleep(0.8)
                                        continue
                                # A question of any type that cannot be answered
                                # must never end the batch: click Passer and go on.
                                # "Terminer" is never pressed here.
                                if kind == "matching":
                                    message = i18n.t("engine.matching_failed")
                                elif getattr(self, "_unsupported_question", False):
                                    message = i18n.t("engine.unknown_question_skip")
                                else:
                                    message = i18n.t("engine.skip_after_failure")
                                self.log("[ANSWER] " + message)
                                self.report_live_action(
                                    i18n.t("live.screen.action_skipping")
                                )
                                skipped = await self._skip_unanswered_question(
                                    part_id, q_num
                                )
                                if not skipped:
                                    skipped = await self._advance_past_missing_answer(
                                        part_id, q_num
                                    )
                                if skipped:
                                    self.note_wrong_answer(skipped=True)
                                    self._last_solved_slide_key = current_slide_key
                                    self._solved_key_repeats = 0
                                    self._fresh_props_url = None
                                    continue
                                pending = (
                                    self._pending_stop
                                    if isinstance(self._pending_stop, dict)
                                    else None
                                )
                                reason = str(
                                    (pending or {}).get("reason")
                                    or (
                                        "placement"
                                        if kind == "placement"
                                        else "answer"
                                    )
                                )
                                if await self._resolve_batch_stop(
                                    reason,
                                    key=current_slide_key,
                                    slide=q_num,
                                ):
                                    continue
                                break
                            self._emit_progress("running", total_q=total_q)
                            if not await self.validate_and_advance(part_id, q_num):
                                pending = (
                                    self._pending_stop
                                    if isinstance(self._pending_stop, dict)
                                    else None
                                )
                                reason = str(
                                    (pending or {}).get("reason") or "validation"
                                )
                                if await self._resolve_batch_stop(
                                    reason, key=current_slide_key, slide=q_num
                                ):
                                    continue
                                break
                            if should_sabotage:
                                # This slide was answered with a deliberate
                                # error: count it as a wrong answer too.
                                self.note_wrong_answer()
                            self._last_solved_slide_key = current_slide_key
                            self._solved_key_repeats = 0
                            self._placement_retry_key = None
                            self._placement_retry_loops = 0
                            self._recovery_key = ""
                            self._recovery_attempts = 0
                            self._fresh_props_url = None

                # The batch loop ended: log one line if no stop was logged yet
                # (for example a pause requested by the user).
                if (
                    not self.shutdown_requested
                    and not self._batch_stop_logged
                    and completed_activities < target_total
                ):
                    await self._log_batch_stop("requested")

            try:
                if self.context:
                    await self.context.close()
                if self.browser:
                    await self.browser.close()
            except Exception as exc:
                self.log(f"[WARNING] Browser shutdown error: {exc}")
