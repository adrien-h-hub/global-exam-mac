"""GlobalExam page selectors and automatic sign-in / activity navigation.

Every URL, CSS selector and button label that depends on the real GlobalExam
site lives here, so tests can cover the flow now and the owner can update one
small file after checking the site with a real account.

The helpers only use the Playwright page surface also implemented by the test
fakes: ``url``, ``goto``, ``wait_for_load_state``, ``locator`` and
``evaluate``.  They never log a password.
"""

import asyncio
import inspect
import json
import re
import time
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# SITE CONFIGURATION -- confirmed on the live site with the owner's account.
# ---------------------------------------------------------------------------
LOGIN_URL = "https://auth.global-exam.com/login"
HOME_URL = "https://general.global-exam.com/"
LEVELS_URL = "https://general.global-exam.com/levels/content"
GLOBALEXAM_DOMAINS = ("global-exam.com",)
LOGIN_PATH_MARKERS = ("/login", "/signin", "/sign-in", "/connexion", "/auth")
LEVELS_PATH_MARKERS = ("/levels/content",)
ACTIVITY_PATH_MARKERS = ("/activity/",)
RESULT_PATH_MARKERS = ("/result",)
AUTH_HOST_PREFIXES = ("auth.", "login.", "accounts.", "id.")

LOGIN_EMAIL_SELECTORS = (
    'input[name="email"]',
    'input[type="email"]',
)
LOGIN_PASSWORD_SELECTORS = (
    'input[name="password"]',
    'input[type="password"]',
)
LOGIN_SUBMIT_SELECTORS = (
    'button[data-testid="login-button"]',
    'form button[type="submit"]',
)
LOGIN_SUBMIT_LABELS = ("Se connecter",)
LOGIN_ERROR_SELECTORS = (
    '[role="alert"]',
    ".error",
    ".error-message",
    ".alert-danger",
    ".invalid-feedback",
    ".form-error",
    "[data-testid*='error' i]",
)

# Home page link to the active parcours.
HOME_CONTINUE_SELECTORS = (
    'a[href="/levels/content"]',
    'a[href*="/levels/content"]',
)
HOME_CONTINUE_LABELS = ("Continuer",)

# Active parcours page (/levels/content).
PAGE_DATA_SCRIPT_SELECTOR = 'script[data-page="app"]'
CURRENT_ACTIVITY_CONTINUE_SELECTORS = (
    'button:has-text("Continuer")',
)
CURRENT_ACTIVITY_CONTINUE_LABELS = ("Continuer",)
ACTIVITY_ROW_SELECTOR = 'div[id^="ge-flow-item-"]'
ACTIVITY_ROW_ID_TEMPLATE = 'div[id="ge-flow-item-{mode_item_id}-{activity_id}"]'
ACTIVITY_BOARD_CLICK_SELECTOR = "div.cursor-pointer"
ACTIVITY_ROW_ACTION_LABELS = ("Lancer", "Continuer")
ACTIVITY_SELECTABLE_STATES = ("IN_PROGRESS", "TODO", "NOT_STARTED")
ACTIVITY_LOCKED_STATES = ("LOCKED", "A_DEBLOQUER", "À_DÉBLOQUER")
MODULE_SELECTOR_BUTTON = 'button[aria-label="Sélectionner un module du parcours"]'
MODULE_SELECTOR_LABELS = ("Sélectionner un module du parcours",)
MODULE_HEADER_TEXT_PREFIX = "MODULE"

# Activity page.
ACTIVITY_MEDIA_NEXT_LABELS = ("Suivant",)
ACTIVITY_CORRECTION_NEXT_LABELS = ("Suivant",)
ACTIVITY_CORRECTION_TABS = ("Vos réponses", "Correction", "Explication")
ACTIVITY_SKIP_LABELS = ("Passer",)
ACTIVITY_READY_SELECTORS = (
    "button",
    'input[type="radio"]',
    'input[type="checkbox"]',
    "textarea",
    '[role="radio"]',
)

# Pop-ups to close in a loop on every page and whenever they appear.
COOKIE_ACCEPT_SELECTOR = "#axeptio_btn_acceptAll"
POPUP_SELECTORS = (
    "#axeptio_btn_acceptAll",
    'button[aria-label="Fermer le guide"]',
    ".pt-close",
    '[data-testid="popin-tuto-skip"]',
    '[data-testid="popin-tuto-close"]',
    '[data-testid="close-button-desktop"]',
    '[data-testid="close-button-mobile"]',
    'button[aria-label="Fermer la pop-in"]',
)
POPUP_DIALOG_SELECTOR = '[role="dialog"]'
# Result page: the "Information Overload" guide pop-in has a "Passer à la
# suite" skip button.  Click it inside a pop-in so the result page is not
# treated as blocked by an unknown pop-up.
RESULT_POPUP_LABELS = (
    "Passer à la suite",
    "Passer la suite",
    "Passer",
    "Skip",
    "Suivant",
    "Continuer",
    "Fermer",
    "Close",
    "Terminer",
    "J'ai compris",
    "Got it",
    "OK",
    "Next",
)
RESULT_RETURN_LABELS = (
    "Retour au parcours",
    "Retour au parcour",
    "Back to course",
    "Back to path",
)
# End-of-activity page: the last "Valider" becomes one of these buttons (or
# the end-of-activity page shows them next to "Retour au parcours").
RESULT_END_LABELS = (
    "Activité suivante",
    "Prochaine activité",
    "Exercice suivant",
    "Questionnaire suivant",
    "Terminer l'activité",
    "Fin de l'activité",
    "Voir mes résultats",
    "Voir les résultats",
    "Mes résultats",
    "Next activity",
    "Next exercise",
    "Finish activity",
    "See my results",
    "View results",
)
# These generic close controls also match the activity page's own X button.
# They are only safe inside a real pop-up/dialog container on activity pages.
POPUP_GENERIC_CLOSE_SELECTORS = (
    ".pt-close",
    '[data-testid="close-button-desktop"]',
    '[data-testid="close-button-mobile"]',
)
ACTIVITY_POPUP_SELECTORS = tuple(
    selector
    for selector in POPUP_SELECTORS
    if selector
    not in ('[data-testid="close-button-desktop"]', '[data-testid="close-button-mobile"]')
)
GUIDE_CLOSE_SELECTORS = (
    'button[aria-label="Fermer le guide"]',
    ".pt-close",
)

# JSON question types confirmed in the live page data.
QUESTION_TYPE_SINGLE_SELECTION = "SINGLE_SELECTION"
QUESTION_TYPE_FILL_BLANK_SELECT = "FILL_BLANK_SELECT"
QUESTION_TYPE_ASSOCIATE = "ASSOCIATE"
QUESTION_TYPE_FILL_BLANK_RECON = "FILL_BLANK_RECON"
QUESTION_TYPE_SORTING = "SORTING"
JSON_ANSWER_TYPES = (
    QUESTION_TYPE_SINGLE_SELECTION,
    QUESTION_TYPE_FILL_BLANK_SELECT,
    QUESTION_TYPE_ASSOCIATE,
    QUESTION_TYPE_FILL_BLANK_RECON,
    QUESTION_TYPE_SORTING,
)

# Markers that usually mean a headless browser was blocked by a challenge.
HEADLESS_BLOCK_MARKERS = (
    "just a moment",
    "attention required",
    "access denied",
    "captcha",
    "cf-chl",
    "challenge-platform",
    "verify you are human",
    "vérifiez que vous êtes humain",
    "accès refusé",
    "cloudflare",
)

SELECTORS = {
    "login_url": LOGIN_URL,
    "home_url": HOME_URL,
    "levels_url": LEVELS_URL,
    "login_email": LOGIN_EMAIL_SELECTORS,
    "login_password": LOGIN_PASSWORD_SELECTORS,
    "login_submit": LOGIN_SUBMIT_SELECTORS,
    "login_errors": LOGIN_ERROR_SELECTORS,
    "home_continue": HOME_CONTINUE_SELECTORS,
    "levels_continue_labels": HOME_CONTINUE_LABELS,
    "page_data_script": PAGE_DATA_SCRIPT_SELECTOR,
    "current_activity_continue": CURRENT_ACTIVITY_CONTINUE_SELECTORS,
    "activity_rows": ACTIVITY_ROW_SELECTOR,
    "activity_board_click": ACTIVITY_BOARD_CLICK_SELECTOR,
    "activity_row_actions": ACTIVITY_ROW_ACTION_LABELS,
    "activity_selectable_states": ACTIVITY_SELECTABLE_STATES,
    "module_selector": MODULE_SELECTOR_BUTTON,
    "module_selector_labels": MODULE_SELECTOR_LABELS,
    "module_header_prefix": MODULE_HEADER_TEXT_PREFIX,
    "popups": POPUP_SELECTORS,
    "cookie_accept": COOKIE_ACCEPT_SELECTOR,
    "guide_close": GUIDE_CLOSE_SELECTORS,
    "popup_dialog": POPUP_DIALOG_SELECTOR,
    "activity_media_next": ACTIVITY_MEDIA_NEXT_LABELS,
    "activity_correction_next": ACTIVITY_CORRECTION_NEXT_LABELS,
    "activity_skip": ACTIVITY_SKIP_LABELS,
    "activity_ready": ACTIVITY_READY_SELECTORS,
    "json_answer_types": JSON_ANSWER_TYPES,
}

# JavaScript used when CSS selectors miss (for example a translated label).
_CLICK_CONTROL_SCRIPT = r"""
({ selectors, labels }) => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const wanted = (labels || []).map(norm).filter(Boolean);
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none' && style.visibility !== 'hidden';
    };
    for (const selector of selectors || []) {
        let nodes = [];
        try { nodes = Array.from(document.querySelectorAll(selector)); } catch (e) {}
        for (const el of nodes) {
            if (visible(el) && !el.disabled) {
                el.scrollIntoView({ block: 'center', inline: 'center' });
                el.click();
                return { clicked: true, text: norm(el.innerText || el.value || selector), selector };
            }
        }
    }
    const nodes = Array.from(document.querySelectorAll(
        'a, button, [role="button"], input[type="submit"], input[type="button"]'
    ));
    for (const el of nodes) {
        if (!visible(el) || el.disabled) continue;
        const text = norm(el.innerText || el.value || el.getAttribute('aria-label') || '');
        if (!text || text.length > 100) continue;
        if (!wanted.some((label) => text === label || text.includes(label))) continue;
        el.scrollIntoView({ block: 'center', inline: 'center' });
        el.click();
        return { clicked: true, text, selector: '' };
    }
    return { clicked: false };
}
"""

_ERROR_TEXT_SCRIPT = r"""
(selectors) => {
    for (const selector of selectors || []) {
        let nodes = [];
        try { nodes = Array.from(document.querySelectorAll(selector)); } catch (e) {}
        for (const el of nodes) {
            const text = String(el.innerText || el.textContent || '').trim();
            if (text) return text.slice(0, 200);
        }
    }
    return '';
}
"""

_POPUP_CLOSE_SCRIPT = r"""
({ selectors, protectActivity, genericSelectors, resultPage }) => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const popupRoot = (el) => el.closest(
        '[role="dialog"], [aria-modal="true"], [class*="modal" i], '
        + '[class*="popin" i], [class*="popup" i], [class*="overlay" i], '
        + '[data-testid*="modal" i], [data-testid*="popin" i]'
    );
    const generic = new Set((genericSelectors || []).map((item) => String(item || '').toLowerCase()));
    const activityChrome = (el) => el.closest(
        '[data-testid="activity-header"], [data-testid="activity-footer"], '
        + '[class*="activity-header" i], [class*="activityHeader" i], header, nav'
    );
    const isActivityClose = (el, selector) => {
        const testid = String(el.getAttribute('data-testid') || '');
        return testid === 'close-button-desktop'
            || testid === 'close-button-mobile'
            || generic.has(String(selector || '').toLowerCase())
            || generic.has(String(el.getAttribute('data-testid') || '').toLowerCase());
    };
    for (const selector of selectors || []) {
        let nodes = [];
        try { nodes = Array.from(document.querySelectorAll(selector)); } catch (e) {}
        for (const el of nodes) {
            if (!visible(el) || el.disabled) continue;
            if (protectActivity && isActivityClose(el, selector)) {
                if (!popupRoot(el) || activityChrome(el)) continue;
            }
            const label = norm(el.innerText || el.textContent
                || el.getAttribute('aria-label') || selector).slice(0, 60);
            el.scrollIntoView({ block: 'center', inline: 'center' });
            el.click();
            return { closed: true, selector, label };
        }
    }
    const closePattern = /^(fermer|close|skip|passer|plus tard|later|non merci|\u00d7|\u2715|\u2716)$/i;
    const fold = (value) => norm(value)
        .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .replace(/\s*[\u2192>\u00bb]+\s*$/, '')
        .trim();
    const skipLabels = new Set([
        'passer a la suite', 'passer la suite', 'passer', 'skip',
        'skip tutorial', 'fermer', 'close', 'plus tard', 'later',
        'non merci', '\u00d7', '\u2715', '\u2716',
    ]);
    const resultLabels = new Set([
        'continuer', 'continue', 'suivant', 'next', 'terminer', 'finish',
    ]);
    const skipText = (value) => {
        const text = fold(value);
        if (skipLabels.has(text) || text.startsWith('passer a la suite')) return true;
        return Boolean(resultPage) && resultLabels.has(text);
    };
    const dialogLooksLikePopup = (dialog) => {
        const marker = norm(
            dialog.getAttribute('data-testid') || ''
        ) + ' ' + norm(
            typeof dialog.className === 'string' ? dialog.className : ''
        ).toLowerCase();
        if (dialog.getAttribute('aria-modal') === 'true') return true;
        return /(modal|popin|popup|overlay|tuto|guide|cookie|consent|coach)/.test(marker);
    };
    const popinRootSelector = '[role="dialog"], [aria-modal="true"], '
        + '[class*="popin" i], [class*="popup" i], [class*="tuto" i], '
        + '[class*="coach" i], [class*="modal" i], '
        + '[data-testid*="popin" i], [data-testid*="tuto" i]';
    const roots = Array.from(document.querySelectorAll(popinRootSelector)).filter(visible);
    for (const root of roots) {
        if (protectActivity && (activityChrome(root) || !dialogLooksLikePopup(root))) continue;
        const controls = Array.from(root.querySelectorAll('button, [role="button"], a'))
            .filter((el) => visible(el) && !el.disabled);
        let target = null;
        for (const el of controls) {
            const testid = String(el.getAttribute('data-testid') || '').toLowerCase();
            if (protectActivity && (testid === 'close-button-desktop' || testid === 'close-button-mobile')) continue;
            if (activityChrome(el)) continue;
            const text = fold(el.innerText || el.textContent || '');
            const aria = fold(el.getAttribute('aria-label') || '');
            if (/question/.test(text) || /question/.test(aria)) continue;
            if (text.startsWith('passer a la suite') || aria.startsWith('passer a la suite')
                || /(popin-tuto-skip|tuto-skip)/.test(testid)) {
                target = el;
                break;
            }
            if (!target && (/(close|skip|fermer|passer)/.test(testid)
                || skipText(text) || skipText(aria))) {
                target = el;
            }
        }
        if (!target) continue;
        target.scrollIntoView({ block: 'center', inline: 'center' });
        target.click();
        const label = fold(target.innerText || target.getAttribute('aria-label') || '')
            || String(target.getAttribute('data-testid') || 'popin');
        return { closed: true, selector: '[role="dialog"]', label: label.slice(0, 60) };
    }
    // On a result page the guide card can be a plain floating block.  The
    // "Passer à la suite" button is safe there: it only skips the guide.
    if (resultPage) {
        const nodes = Array.from(document.querySelectorAll('button, [role="button"], a'))
            .filter((el) => visible(el) && !el.disabled);
        for (const el of nodes) {
            if (activityChrome(el)) continue;
            const testid = String(el.getAttribute('data-testid') || '').toLowerCase();
            if (testid === 'close-button-desktop' || testid === 'close-button-mobile') continue;
            const text = fold(el.innerText || el.textContent || '');
            const aria = fold(el.getAttribute('aria-label') || '');
            if (!text.startsWith('passer a la suite') && !aria.startsWith('passer a la suite')) continue;
            el.scrollIntoView({ block: 'center', inline: 'center' });
            el.click();
            return { closed: true, selector: 'result-skip', label: (text || aria).slice(0, 60) };
        }
    }
    return { closed: false };
}
"""

_PAGE_PROPS_SCRIPT = r"""
() => {
    const el = document.querySelector('script[data-page="app"]');
    if (!el) return null;
    return el.textContent || el.getAttribute('data-page') || '';
}
"""

_LIST_ACTIVITY_ROWS_SCRIPT = r"""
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
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none' && style.visibility !== 'hidden';
    };
    return Array.from(document.querySelectorAll('div[id^="ge-flow-item-"]'))
        .filter(visible)
        .map((row) => {
            const circle = row.querySelector('button[aria-label]');
            const title = circle ? norm(circle.getAttribute('aria-label') || '') : '';
            const text = norm(row.innerText || row.textContent || '');
            return { row_id: row.id || '', title, text };
        })
        .filter((item) => item.row_id || item.title);
}
"""

_PREPARE_ACTIVITY_ROW_SCRIPT = r"""
({ rowId, title }) => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const findRow = () => {
        const rows = Array.from(document.querySelectorAll('div[id^="ge-flow-item-"]'));
        if (rowId) {
            const byId = document.getElementById(rowId);
            if (byId) return byId;
        }
        const wanted = norm(title);
        if (!wanted) return null;
        return rows.find((row) => {
            const button = row.querySelector('button[aria-label]');
            return button && norm(button.getAttribute('aria-label') || '') === wanted;
        }) || rows.find((row) => {
            const button = row.querySelector('button[aria-label]');
            return button && norm(button.getAttribute('aria-label') || '').includes(wanted);
        }) || rows.find((row) => norm(row.innerText || row.textContent || '').includes(wanted)) || null;
    };
    const row = findRow();
    if (!row) return { found: false, reason: 'row-not-found' };
    let target = row.querySelector('button[aria-label]');
    let kind = 'button';
    if (!target) {
        target = row.querySelector('div.cursor-pointer')
            || row.querySelector('[class*="cursor-pointer"]');
        kind = 'div';
    }
    if (!target) {
        target = row.querySelector('button');
        kind = 'button';
    }
    if (!target) return { found: false, reason: 'circle-not-found' };
    target.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
    return {
        found: true,
        kind,
        row_id: row.id || '',
        label: norm(target.getAttribute('aria-label') || target.innerText || title || ''),
    };
}
"""

_ACTIVITY_ROW_BOX_SCRIPT = r"""
({ rowId, title }) => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const findRow = () => {
        const rows = Array.from(document.querySelectorAll('div[id^="ge-flow-item-"]'));
        if (rowId) {
            const byId = document.getElementById(rowId);
            if (byId) return byId;
        }
        const wanted = norm(title);
        if (!wanted) return null;
        return rows.find((row) => {
            const button = row.querySelector('button[aria-label]');
            return button && norm(button.getAttribute('aria-label') || '') === wanted;
        }) || rows.find((row) => {
            const button = row.querySelector('button[aria-label]');
            return button && norm(button.getAttribute('aria-label') || '').includes(wanted);
        }) || rows.find((row) => norm(row.innerText || row.textContent || '').includes(wanted)) || null;
    };
    const row = findRow();
    if (!row) return { found: false, reason: 'row-not-found' };
    let target = row.querySelector('button[aria-label]');
    let kind = 'button';
    if (!target) {
        target = row.querySelector('div.cursor-pointer')
            || row.querySelector('[class*="cursor-pointer"]');
        kind = 'div';
    }
    if (!target) {
        target = row.querySelector('button');
        kind = 'button';
    }
    if (!target) return { found: false, reason: 'circle-not-found' };
    const rect = target.getBoundingClientRect();
    const style = window.getComputedStyle(target);
    if (rect.width < 4 || rect.height < 4 || style.display === 'none'
        || style.visibility === 'hidden' || parseFloat(style.opacity || '1') < 0.2) {
        return { found: false, reason: 'circle-hidden' };
    }
    return {
        found: true,
        kind,
        x: rect.left + rect.width / 2,
        y: rect.top + rect.height / 2,
        width: rect.width,
        height: rect.height,
        row_id: row.id || '',
    };
}
"""

_CLICK_ROW_ACTION_SCRIPT = r"""
({ rowId, title, labels }) => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none' && style.visibility !== 'hidden';
    };
    const rows = Array.from(document.querySelectorAll('div[id^="ge-flow-item-"]'));
    let row = rowId ? document.getElementById(rowId) : null;
    const wanted = norm(title);
    if (!row && wanted) {
        row = rows.find((candidate) => {
            const button = candidate.querySelector('button[aria-label]');
            return button && norm(button.getAttribute('aria-label') || '') === wanted;
        }) || rows.find((candidate) => {
            const button = candidate.querySelector('button[aria-label]');
            return button && norm(button.getAttribute('aria-label') || '').includes(wanted);
        }) || rows.find((candidate) => norm(candidate.innerText || candidate.textContent || '').includes(wanted)) || null;
    }
    if (!row) return { clicked: false, reason: 'row-not-found' };
    const wantedLabels = (labels || []).map(norm).filter(Boolean);
    const controls = Array.from(row.querySelectorAll('button, a, [role="button"]'));
    for (const el of controls) {
        if (!visible(el) || el.disabled) continue;
        const text = norm(el.innerText || el.textContent || el.getAttribute('aria-label') || '');
        if (!text) continue;
        if (!wantedLabels.some((label) => text === label || text.includes(label))) continue;
        el.scrollIntoView({ block: 'center', inline: 'center' });
        el.click();
        return { clicked: true, text: el.innerText || el.textContent || '' };
    }
    return { clicked: false, reason: 'action-not-found' };
}
"""

_CLICK_CURRENT_CONTINUE_SCRIPT = r"""
() => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none' && style.visibility !== 'hidden';
    };
    const labelOf = (el) => norm(el.innerText || el.textContent || el.getAttribute('aria-label') || '');
    const isContinue = (el) => {
        const text = labelOf(el);
        return text === 'continuer' || text === 'reprendre'
            || text === 'continue' || text === 'resume'
            || text.startsWith('continuer ') || text.startsWith('reprendre ');
    };
    const isActivityLink = (el) => {
        const href = String(el.getAttribute('href') || el.getAttribute('data-href') || '');
        return href.includes('/activity/');
    };
    const inCurrentCard = (button) => {
        let parent = button.parentElement;
        for (let depth = 0; depth < 8 && parent; depth += 1, parent = parent.parentElement) {
            const text = norm(parent.innerText || parent.textContent || '');
            if (text.includes('en cours') || text.includes('in progress')) return true;
        }
        return false;
    };
    const click = (button, label) => {
        button.scrollIntoView({ block: 'center', inline: 'center' });
        button.click();
        return { clicked: true, text: label };
    };
    const buttons = Array.from(document.querySelectorAll('button, a, [role="button"]'))
        .filter((el) => visible(el) && !el.disabled);
    const candidates = buttons.filter((el) => isContinue(el) || isActivityLink(el));
    const current = candidates.find((el) => inCurrentCard(el));
    if (current) return click(current, labelOf(current) || 'Continuer');
    const link = candidates.find((el) => isActivityLink(el) && isContinue(el));
    if (link) return click(link, labelOf(link) || 'Continuer');
    const fallback = candidates.find((el) => isContinue(el));
    if (fallback) return click(fallback, labelOf(fallback) || 'Continuer');
    return { clicked: false };
}
"""

_CLICK_MODULE_HEADER_SCRIPT = r"""
({ moduleTitle, moduleNumber }) => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none' && style.visibility !== 'hidden';
    };
    const wantedTitle = norm(moduleTitle);
    const number = parseInt(moduleNumber, 10);
    const headerWords = 'module|partie|part|unité|unite|séquence|sequence|chapitre|chapter|section|thème|theme';
    const headerStart = new RegExp('^(?:' + headerWords + ')[ ]*[0-9]+', 'i');
    const headerText = (el) => norm(el.innerText || el.textContent || el.getAttribute('aria-label') || '');
    const headers = Array.from(document.querySelectorAll('button, [role="button"]'))
        .filter((el) => visible(el) && headerStart.test(headerText(el)));
    let target = null;
    if (Number.isFinite(number) && number > 0) {
        const pattern = new RegExp('^(?:' + headerWords + ')[ ]*' + number + '($|[^0-9])', 'i');
        target = headers.find((el) => pattern.test(headerText(el))) || null;
    }
    if (!target && wantedTitle) {
        target = headers.find((el) => headerText(el).includes(wantedTitle))
            || headers.find((el) => norm(el.getAttribute('aria-expanded')) === 'true') || null;
    }
    if (!target) return { clicked: false, reason: 'module-header-not-found' };
    const label = norm(target.innerText || target.textContent || '');
    if (String(target.getAttribute('aria-expanded') || '').toLowerCase() === 'true') {
        return { clicked: true, text: label, already_expanded: true };
    }
    target.scrollIntoView({ block: 'center', inline: 'center' });
    target.click();
    return { clicked: true, text: label };
}
"""

_HEADLESS_BLOCK_SCRIPT = r"""
() => {
    const title = document.title || '';
    const url = location.href || '';
    const body = document.body ? (document.body.innerText || '') : '';
    return (title + ' ' + url + ' ' + body.slice(0, 3000)).slice(0, 4000);
}
"""


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


def host_of(url):
    try:
        return (urlparse(str(url or "").strip()).hostname or "").lower()
    except ValueError:
        return ""


def is_globalexam_url(url):
    host = host_of(url)
    if not host:
        return False
    return any(host == domain or host.endswith("." + domain) for domain in GLOBALEXAM_DOMAINS)


def is_login_url(url):
    text = str(url or "").strip().lower()
    if not text:
        return False
    path = (urlparse(text).path or "").lower()
    host = host_of(text)
    if any(marker in path for marker in LOGIN_PATH_MARKERS):
        return True
    return bool(host and any(host.startswith(prefix) for prefix in AUTH_HOST_PREFIXES))


def is_levels_page(url):
    text = str(url or "").strip().lower()
    if not text or is_login_url(text):
        return False
    path = (urlparse(text).path or "").lower()
    return any(marker in path for marker in LEVELS_PATH_MARKERS)


def is_activity_page(url):
    text = str(url or "").strip().lower()
    if not text or is_login_url(text):
        return False
    path = (urlparse(text).path or "").lower()
    if any(marker in path for marker in RESULT_PATH_MARKERS):
        return False
    return any(marker in path for marker in ACTIVITY_PATH_MARKERS)


def is_result_page(url):
    text = str(url or "").strip().lower()
    if not text:
        return False
    path = (urlparse(text).path or "").lower()
    return any(marker in path for marker in RESULT_PATH_MARKERS)


_RESULT_PAGE_TEXT_SCRIPT = r"""
() => {
    const norm = (value) => String(value || '')
        .normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const body = norm(document.body ? (document.body.innerText || document.body.textContent) : '');
    const bravo = /bravo pour ce (resultat|score)/.test(body);
    // End-of-activity page text, or the last question whose footer button
    // turned into "Activité suivante" / "Voir mes résultats".
    const finished = /(activite (bien )?terminee|fin de l'activite|resultats? de l'activite|activity (is )?(completed|finished)|quiz (is )?completed)/.test(body);
    const back = body.includes('retour au parcours')
        || body.includes('back to course')
        || body.includes('back to path');
    const endPattern = /^(activites? suivantes?|prochaines? activites?|exercices? suivants?|questionnaires? suivants?|terminer l'activite|fin de l'activite|voir (mes |les )?resultats?|mes resultats|passer a la suite|next activit(y|ies)|next exercise|finish (the )?activity|see (my )?results|view results)($|[^a-z])/;
    const answerControls = Array.from(document.querySelectorAll(
        'input[type="radio"], input[type="checkbox"], textarea, select'
    )).some((el) => {
        const rect = el.getBoundingClientRect();
        return !el.disabled && rect.width >= 4 && rect.height >= 4;
    });
    const controls = Array.from(document.querySelectorAll(
        'button, [role="button"], input[type="submit"], input[type="button"]'
    )).filter((el) => {
        if (el.disabled) return false;
        const rect = el.getBoundingClientRect();
        return rect.width >= 8 && rect.height >= 8;
    });
    const controlText = (el) => norm(el.innerText || el.value || el.getAttribute('aria-label') || '');
    const endControl = controls.some((el) => endPattern.test(controlText(el)));
    // Only the controls that submit or finish an answer block a result page.
    // "Suivant" / "Continuer" / end-of-activity CTAs do not.
    const activeControl = controls.some((el) => {
        const text = controlText(el);
        if (endPattern.test(text)) return false;
        return /^(valider|verifier|validate|submit|terminer|finish)($|[^a-z])/.test(text);
    });
    return {
        bravo: bravo,
        finished: finished,
        back: back,
        answer_controls: answerControls,
        active_control: activeControl,
        end_control: endControl,
    };
}
"""


def result_signature_is_result(info):
    """True when the page text signature shows the end-of-activity result page."""
    if not isinstance(info, dict):
        return False
    if info.get("bravo") or info.get("finished"):
        return True
    if not info.get("back"):
        return False
    if info.get("answer_controls"):
        return False
    if info.get("end_control"):
        return True
    return not info.get("active_control")


async def page_shows_result(page):
    """True when the result page is shown, by URL or by its visible text."""
    if page is None:
        return False
    try:
        url = str(getattr(page, "url", "") or "")
    except Exception:
        url = ""
    if is_result_page(url):
        return True
    evaluate = getattr(page, "evaluate", None)
    if not callable(evaluate):
        return False
    try:
        info = await _maybe_await(evaluate(_RESULT_PAGE_TEXT_SCRIPT))
    except Exception:
        return False
    return result_signature_is_result(info)


def is_home_page(url):
    return is_globalexam_url(url) and not is_login_url(url) and not is_activity_page(url)


def entry_url_for(url):
    """Never open an activity URL directly; enter through the parcours."""
    text = str(url or "").strip()
    if is_activity_page(text) or is_result_page(text):
        return HOME_URL
    return text


def is_logged_in(page):
    """URL-level check: a GlobalExam page outside the login/auth forms."""
    url = str(getattr(page, "url", "") or "")
    if not is_globalexam_url(url):
        return False
    if is_login_url(url):
        return False
    return True


def parse_page_data(raw):
    """Return the ``props`` object from a ``script[data-page=app]`` payload."""
    if isinstance(raw, dict):
        data = raw
    else:
        text = str(raw or "").strip()
        if not text:
            return None
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            return None
    if not isinstance(data, dict):
        return None
    props = data.get("props")
    if isinstance(props, dict):
        return props
    if any(
        key in data
        for key in (
            "examPart",
            "examQuestions",
            "modeItems",
            "currentActivity",
            "activity",
            "activityPagination",
        )
    ):
        return data
    return None


def props_from_html(html):
    """Fallback parser for the app JSON script in a raw HTML page."""
    pattern = r'<script[^>]*\bdata-page\s*=\s*["\']app["\'][^>]*>(.*?)</script>'
    match = re.search(pattern, str(html or ""), re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    props = parse_page_data(match.group(1))
    if props is not None:
        return props
    try:
        import html as html_lib

        return parse_page_data(html_lib.unescape(match.group(1)))
    except Exception:
        return None


async def read_page_props(page):
    """Read the fresh page JSON from the script tag (HTML fallback)."""
    if page is None:
        return None
    try:
        raw = await _maybe_await(page.evaluate(_PAGE_PROPS_SCRIPT))
    except Exception:
        raw = None
    props = parse_page_data(raw)
    if props is not None:
        return props
    try:
        html = await _maybe_await(page.content())
    except Exception:
        html = None
    if html:
        return props_from_html(html)
    return None


async def _first_visible(page, selectors):
    for selector in selectors or ():
        try:
            locator = page.locator(selector)
            count = await _maybe_await(locator.count())
            if not count:
                continue
            candidate = locator.first
            visible = True
            if hasattr(candidate, "is_visible"):
                visible = await _maybe_await(candidate.is_visible())
            if visible is False:
                continue
            return candidate, selector
        except Exception:
            continue
    return None, ""


async def _wait_for_fields(page, selectors, timeout, sleep=asyncio.sleep):
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        field, selector = await _first_visible(page, selectors)
        if field is not None:
            return field, selector
        if time.monotonic() >= deadline:
            return None, ""
        await _sleep(sleep, 0.35)


async def _sleep(sleep, seconds):
    try:
        result = sleep(seconds)
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


async def _fill_field(field, value):
    try:
        await _maybe_await(field.fill(str(value)))
        return True
    except Exception:
        try:
            await _maybe_await(field.click())
            await _maybe_await(field.type(str(value)))
            return True
        except Exception:
            return False


async def _click_control(page, selectors, labels, log=None):
    control, selector = await _first_visible(page, selectors)
    if control is not None:
        try:
            await _maybe_await(control.click())
            if log:
                log(f"[GLOBALEXAM] Clicked control {selector}.")
            return "selector"
        except Exception:
            pass
    try:
        result = await _maybe_await(
            page.evaluate(
                _CLICK_CONTROL_SCRIPT,
                {"selectors": list(selectors or ()), "labels": list(labels or ())},
            )
        )
    except Exception:
        result = None
    if isinstance(result, dict) and result.get("clicked"):
        if log:
            label = str(result.get("text") or result.get("selector") or "control")[:60]
            log(f"[GLOBALEXAM] Clicked control '{label}'.")
        return "text"
    return ""


async def _page_error_text(page):
    try:
        text = await _maybe_await(
            page.evaluate(_ERROR_TEXT_SCRIPT, list(LOGIN_ERROR_SELECTORS))
        )
    except Exception:
        return ""
    return " ".join(str(text or "").split())[:200]


async def close_popups(
    page, *, log=None, sleep=asyncio.sleep, max_rounds=12, allow_result_skip=False
):
    """Close all known GlobalExam pop-ups, repeatedly, until none is visible.

    On an activity (or result) page the generic X/close selectors are guarded:
    the activity's own close button must never be clicked, or the bot leaves the
    activity immediately.  Only explicit pop-up controls, or generic controls
    inside a real dialog/pop-up container, are allowed there.
    """
    if page is None:
        return 0
    try:
        url = str(getattr(page, "url", "") or "")
    except Exception:
        url = ""
    on_result = bool(url and is_result_page(url))
    if allow_result_skip and not on_result:
        # The result page can keep an activity-like address and be recognised
        # only by its text; the guide pop-in must still be dismissed there.
        try:
            on_result = await page_shows_result(page)
        except Exception:
            on_result = False
    on_activity = bool(url and (is_activity_page(url) or on_result))
    closed_count = 0
    last_key = None
    repeated = 0
    for _ in range(max(1, int(max_rounds))):
        payload = {
            "selectors": list(
                ACTIVITY_POPUP_SELECTORS if on_activity else POPUP_SELECTORS
            )
        }
        if on_activity:
            payload["protectActivity"] = True
            payload["genericSelectors"] = list(POPUP_GENERIC_CLOSE_SELECTORS)
        if allow_result_skip and on_result:
            payload["resultPage"] = True
        try:
            result = await _maybe_await(page.evaluate(_POPUP_CLOSE_SCRIPT, payload))
        except Exception:
            break
        if not isinstance(result, dict) or not result.get("closed"):
            break
        label = str(result.get("label") or result.get("selector") or "popup").strip()[:60]
        key = f"{result.get('selector') or ''}|{label}"
        if key == last_key:
            repeated += 1
        else:
            repeated = 0
            last_key = key
        if repeated >= 3:
            break
        closed_count += 1
        if log:
            log(f"[POPUP] Closed popup: '{label}'.")
        await _sleep(sleep, 0.25)
    return closed_count


async def dismiss_result_popups(page, *, log=None, sleep=asyncio.sleep):
    """Clear the result page guide pop-in ("Passer à la suite").

    Only runs on a result page, so question-page "Passer" controls are never
    touched.  Returns the number of pop-in controls clicked.
    """
    if page is None:
        return 0
    if not await page_shows_result(page):
        return 0
    return await close_popups(
        page, log=log, sleep=sleep, allow_result_skip=True
    )


_UNKNOWN_POPUP_SCRIPT = r"""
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
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const roots = Array.from(document.querySelectorAll(
        '[role="dialog"], [aria-modal="true"]'
    )).filter(visible);
    for (const el of roots) {
        if (el.closest(
            '[data-testid="activity-header"], [data-testid="activity-footer"], '
            + '[class*="activity-header" i], [class*="activityHeader" i], header, nav'
        )) continue;
        const marker = (norm(el.getAttribute('data-testid') || '') + ' '
            + (typeof el.className === 'string' ? norm(el.className) : '')).toLowerCase();
        const modal = el.getAttribute('aria-modal') === 'true';
        if (!modal && !/(modal|popin|popup|overlay|tuto|guide|cookie|consent|survey|feedback|alert)/.test(marker)) {
            continue;
        }
        const text = norm(el.innerText || el.textContent || '').slice(0, 120);
        return {
            unknown: true,
            selector: el.getAttribute('role') === 'dialog' ? '[role="dialog"]' : '[aria-modal="true"]',
            text,
        };
    }
    return { unknown: false };
}
"""

_LOGIN_FORM_SCRIPT = r"""
() => {
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none' && style.visibility !== 'hidden';
    };
    const password = Array.from(document.querySelectorAll('input[type="password"]')).some(visible);
    const account = Array.from(document.querySelectorAll(
        'input[type="email"], input[name="email"], input[name="username"], input[autocomplete="username"]'
    )).some(visible);
    return Boolean(password && account);
}
"""

_DISMISS_UNKNOWN_POPUP_SCRIPT = r"""
() => {
    const norm = (value) => String(value || '')
        .replace(/[\u2019\u2018]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const roots = Array.from(document.querySelectorAll(
        '[role="dialog"], [aria-modal="true"]'
    )).filter(visible);
    const fold = (value) => norm(value)
        .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .replace(/\s*[\u2192>\u00bb]+\s*$/, '')
        .trim();
    const wanted = /^(fermer|close|ok|d'accord|compris|continuer|continue|j'ai compris|got it|skip|passer|passer a la suite|passer la suite|plus tard|later|×|✕|✖)$/i;
    for (const root of roots) {
        const controls = Array.from(root.querySelectorAll('button, [role="button"], a')).filter(visible);
        const target = controls.find((el) => {
            if (el.disabled) return false;
            const text = fold(el.innerText || el.textContent || '');
            const aria = fold(el.getAttribute('aria-label') || '');
            const testid = norm(el.getAttribute('data-testid') || '');
            if (/question/.test(text) || /question/.test(aria)) return false;
            return wanted.test(text) || wanted.test(aria)
                || /(close|fermer|ok|dismiss|skip)/.test(testid);
        }) || (controls.length === 1 ? controls[0] : null);
        if (target && !target.disabled) {
            target.click();
            return { closed: true, label: norm(target.innerText || target.getAttribute('aria-label') || 'popup').slice(0, 60) };
        }
    }
    return { closed: false };
}
"""


async def detect_unknown_popup(page):
    """Return ``{selector, text}`` for a visible pop-up that is still open."""
    if page is None:
        return None
    try:
        result = await _maybe_await(page.evaluate(_UNKNOWN_POPUP_SCRIPT))
    except Exception:
        return None
    if isinstance(result, dict) and result.get("unknown"):
        return {
            "selector": str(result.get("selector") or '[role="dialog"]'),
            "text": str(result.get("text") or "").strip()[:120],
        }
    return None


async def looks_logged_out(page):
    """True when the page shows a login URL or a visible sign-in form."""
    if page is None:
        return False
    url = str(getattr(page, "url", "") or "")
    if is_login_url(url):
        return True
    try:
        result = await _maybe_await(page.evaluate(_LOGIN_FORM_SCRIPT))
    except Exception:
        return False
    return bool(result)


async def dismiss_unknown_popup(page, *, log=None, sleep=asyncio.sleep):
    """Try to close an unknown pop-up with a safe button or Escape."""
    if page is None:
        return False
    closed = False
    label = "popup"
    try:
        result = await _maybe_await(page.evaluate(_DISMISS_UNKNOWN_POPUP_SCRIPT))
    except Exception:
        result = None
    if isinstance(result, dict) and result.get("closed"):
        closed = True
        label = str(result.get("label") or "popup").strip()[:60]
    if not closed:
        keyboard = getattr(page, "keyboard", None)
        press = getattr(keyboard, "press", None)
        if callable(press):
            try:
                await _maybe_await(press("Escape"))
                closed = True
                label = "Escape"
            except Exception:
                closed = False
    if closed:
        if log:
            log(f"[GUARD] Closed unknown pop-up: '{label}'.")
        await _sleep(sleep, 0.25)
    return closed


async def looks_like_headless_block(page):
    """True when the page shows a bot challenge instead of the real site."""
    if page is None:
        return False
    try:
        text = await _maybe_await(page.evaluate(_HEADLESS_BLOCK_SCRIPT))
    except Exception:
        return False
    if isinstance(text, dict):
        text = " ".join(str(value) for value in text.values())
    haystack = str(text or "").lower()
    if not haystack:
        return False
    return any(marker in haystack for marker in HEADLESS_BLOCK_MARKERS)


def _translated_title(item):
    if not isinstance(item, dict):
        return ""
    translations = item.get("translations")
    if isinstance(translations, dict):
        title = translations.get("title")
        if isinstance(title, str) and title.strip():
            return title.strip()
    if isinstance(item.get("translations.title"), str) and item["translations.title"].strip():
        return item["translations.title"].strip()
    for key in ("title", "name"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _activity_state(activity):
    stats = activity.get("stats") if isinstance(activity, dict) else None
    state = ""
    if isinstance(stats, dict):
        state = str(stats.get("state") or "")
    if not state and isinstance(activity, dict):
        state = str(activity.get("state") or "")
    return state.strip().upper()


def _activity_done_state(activity):
    normalized = _activity_state(activity)
    if not normalized:
        return False
    return (
        normalized.startswith("DONE")
        or normalized.startswith("COMPLETED")
        or normalized.startswith("FINISHED")
        or normalized.startswith("TERMINE")
        or normalized.startswith("TERMINÉ")
    )


def _activity_locked_state(activity):
    normalized = _activity_state(activity)
    if not normalized:
        return False
    return any(
        normalized.startswith(marker) for marker in ACTIVITY_LOCKED_STATES
    )


def _activity_selectable(activity):
    """True only for TODO or IN_PROGRESS activities; never DONE or LOCKED."""
    if _activity_done_state(activity) or _activity_locked_state(activity):
        return False
    normalized = _activity_state(activity)
    if not normalized:
        return True
    return any(
        normalized.startswith(marker) for marker in ACTIVITY_SELECTABLE_STATES
    )


def _activity_priority(activity_or_entry):
    if isinstance(activity_or_entry, dict) and "state" in activity_or_entry:
        state = str(activity_or_entry.get("state") or "").upper()
    else:
        state = _activity_state(activity_or_entry)
    if "IN_PROGRESS" in state:
        return 0
    if state.startswith("TODO") or state.startswith("NOT_STARTED"):
        return 1
    return 2


def _activity_entry(activity, module, module_index):
    if not isinstance(activity, dict):
        return None
    activity_id = (
        activity.get("id")
        or activity.get("activity_id")
        or activity.get("activityId")
    )
    mode_item_id = (
        activity.get("mode_item_id")
        or activity.get("modeItemId")
        or activity.get("mode_item")
        or (module or {}).get("mode_item_id")
        or (module or {}).get("modeItemId")
        or (module or {}).get("id")
    )
    title = _translated_title(activity)
    name = str(activity.get("name") or "").strip() or title
    row_id = str(activity.get("row_id") or "").strip()
    if not row_id and mode_item_id is not None and activity_id is not None:
        row_id = f"ge-flow-item-{mode_item_id}-{activity_id}"
    stats = activity.get("stats") if isinstance(activity.get("stats"), dict) else {}
    state = str(stats.get("state") or activity.get("state") or "").strip().upper()
    return {
        "id": activity_id,
        "activity_id": activity_id,
        "mode_item_id": mode_item_id,
        "row_id": row_id,
        "name": name,
        "title": title or name,
        "state": state,
        "module_index": module_index,
        "module_id": (module or {}).get("id"),
        "module_title": _translated_title(module) if isinstance(module, dict) else "",
        "raw": activity,
    }


def iter_mode_activities(props):
    """Yield (module, module_index, activity) from the parcours page props."""
    if not isinstance(props, dict):
        return []
    mode_items = props.get("modeItems")
    data = mode_items.get("data") if isinstance(mode_items, dict) else mode_items
    if isinstance(data, dict):
        data = data.get("data") or data.get("items") or []
    if not isinstance(data, list):
        return []
    rows = []
    for fallback_index, module in enumerate(data, start=1):
        if not isinstance(module, dict):
            continue
        module_index = fallback_index
        raw_order = module.get("order")
        if raw_order is None:
            raw_order = module.get("position")
        try:
            order_number = int(raw_order)
            if order_number > 0:
                module_index = order_number
        except (TypeError, ValueError):
            pass
        activities = module.get("activities")
        if not isinstance(activities, list):
            activities = module.get("items") if isinstance(module.get("items"), list) else []
        for activity in activities:
            if isinstance(activity, dict):
                rows.append((module, module_index, activity))
    return rows


def current_activity_id(props):
    if not isinstance(props, dict):
        return None
    current = props.get("currentActivity")
    if isinstance(current, dict):
        if isinstance(current.get("data"), dict):
            current = current["data"]
        value = current.get("id") or current.get("activity_id") or current.get("activityId")
        return str(value) if value is not None else None
    if current is not None and not isinstance(current, (list, dict)):
        return str(current)
    return None


def pick_next_activity(props, skip_ids=None, skip_titles=None):
    """Pick a not-DONE activity from props.modeItems.data, in-progress first.

    A counted activity id is always skipped.  A title is only skipped while
    another candidate stays available: several activities of one parcours can
    share the same title (for example the same part name), and a repeated
    title must never leave the batch with no activity to open.
    """
    skip_ids = {str(item) for item in (skip_ids or ()) if item is not None}
    skip_titles = {
        str(item).strip().lower()
        for item in (skip_titles or ())
        if str(item or "").strip()
    }

    def _title_skipped(entry):
        title = str(entry.get("title") or "").strip().lower()
        return bool(title and title in skip_titles)

    base = []
    seen_ids = set()
    for module, module_index, activity in iter_mode_activities(props):
        if not _activity_selectable(activity):
            continue
        entry = _activity_entry(activity, module, module_index)
        if not entry:
            continue
        if entry["id"] is not None and str(entry["id"]) in skip_ids:
            continue
        if entry["id"] is not None:
            if str(entry["id"]) in seen_ids:
                continue
            seen_ids.add(str(entry["id"]))
        base.append(entry)
    current = props.get("currentActivity") if isinstance(props, dict) else None
    if isinstance(current, dict):
        if isinstance(current.get("data"), dict):
            current = current["data"]
        if _activity_selectable(current):
            current_raw_id = current.get("id") or current.get("activity_id") or current.get("activityId")
            if current_raw_id is None or str(current_raw_id) not in skip_ids:
                if current_raw_id is None or str(current_raw_id) not in seen_ids:
                    entry = _activity_entry(current, None, 0)
                    if entry and (entry["title"] or entry["id"] is not None):
                        base.append(entry)
    candidates = [entry for entry in base if not _title_skipped(entry)]
    if not candidates:
        # Every remaining activity has a skipped title: keep the id-safe list
        # so the batch still moves to the next activity.
        candidates = base
    if not candidates:
        return None
    # Pick the first IN_PROGRESS activity, else the first TODO, in module order.
    candidates.sort(key=_activity_priority)
    return candidates[0]


async def _wait_for_url(page, predicate, timeout, sleep=asyncio.sleep):
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        if predicate(str(getattr(page, "url", "") or "")):
            return True
        if time.monotonic() >= deadline:
            return False
        await _sleep(sleep, 0.35)


async def login(
    page,
    email,
    password,
    *,
    log=None,
    set_status=None,
    sleep=asyncio.sleep,
    timeout=20.0,
):
    """Fill and submit the GlobalExam login form.  Never logs the password."""
    email = str(email or "").strip()
    password = str(password or "")
    if not email or not password:
        if log:
            log("[GLOBALEXAM] Login skipped: email or password is missing.")
        return False
    if page is None:
        return False
    if is_logged_in(page):
        if log:
            log("[GLOBALEXAM] Already signed in.")
        return True
    if set_status:
        try:
            set_status("logging_in")
        except Exception:
            pass
    if log:
        log("[GLOBALEXAM] Opening the sign-in page...")
    if not is_login_url(getattr(page, "url", "")):
        try:
            await _maybe_await(
                page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
            )
        except Exception as exc:
            if log:
                log(f"[GLOBALEXAM] Sign-in page load warning: {exc.__class__.__name__}")
    try:
        await _maybe_await(page.wait_for_load_state("domcontentloaded", timeout=10000))
    except Exception:
        pass
    await _sleep(sleep, 0.5)
    await close_popups(page, log=log, sleep=sleep)

    if log:
        log("[GLOBALEXAM] Waiting for the email and password fields...")
    email_field, _ = await _wait_for_fields(
        page, LOGIN_EMAIL_SELECTORS, min(10.0, float(timeout)), sleep=sleep
    )
    password_field, _ = await _wait_for_fields(
        page, LOGIN_PASSWORD_SELECTORS, min(10.0, float(timeout)), sleep=sleep
    )
    if email_field is None or password_field is None:
        if log:
            log("[GLOBALEXAM] Sign-in form not found on the page.")
        return False

    filled_email = await _fill_field(email_field, email)
    filled_password = await _fill_field(password_field, password)
    if not filled_email or not filled_password:
        if log:
            log("[GLOBALEXAM] Could not fill the sign-in form.")
        return False
    if log:
        log("[GLOBALEXAM] Submitting the sign-in form...")

    clicked = await _click_control(
        page, LOGIN_SUBMIT_SELECTORS, LOGIN_SUBMIT_LABELS, log=None
    )
    if not clicked:
        try:
            await _maybe_await(password_field.press("Enter"))
        except Exception:
            if log:
                log("[GLOBALEXAM] No sign-in button was found.")
            return False

    deadline = time.monotonic() + max(1.0, float(timeout))
    while True:
        if is_logged_in(page):
            await close_popups(page, log=log, sleep=sleep)
            if log:
                log("[GLOBALEXAM] Signed in successfully.")
            return True
        error_text = await _page_error_text(page)
        if error_text:
            if log:
                log(f"[GLOBALEXAM] Sign-in refused: {error_text}")
            return False
        if time.monotonic() >= deadline:
            break
        await _sleep(sleep, 0.45)
    if log:
        log("[GLOBALEXAM] Sign-in timed out before the account page appeared.")
    return False


async def _open_levels_page(page, *, log=None, sleep=asyncio.sleep, timeout=15.0):
    """Go from home (or any page) to /levels/content, closing pop-ups."""
    if is_levels_page(getattr(page, "url", "")):
        await close_popups(page, log=log, sleep=sleep)
        return True
    nav_before = str(getattr(page, "url", "") or "")
    clicked_link = ""
    if await page_shows_result(page):
        # The result page has a "Retour au parcours" link back to /levels/content.
        clicked_link = await _click_control(
            page, (), RESULT_RETURN_LABELS, log=log
        )
        if clicked_link:
            if log:
                log("[GLOBALEXAM] Result page 'Retour au parcours' link clicked.")
            await _sleep(sleep, 1.0)
            try:
                await _maybe_await(page.wait_for_load_state("domcontentloaded", timeout=10000))
            except Exception:
                pass
            await _wait_for_url(
                page, is_levels_page, min(5.0, max(1.0, float(timeout))), sleep=sleep
            )
            await close_popups(page, log=log, sleep=sleep)
        # End-of-activity page: the footer CTA is "Activité suivante" (or
        # "Voir mes résultats", "Terminer l'activité"...).  Use it when the
        # "Retour au parcours" link did not leave the page.
        if not is_levels_page(getattr(page, "url", "")) and await page_shows_result(page):
            clicked_next = await _click_control(
                page, (), RESULT_END_LABELS, log=log
            )
            if clicked_next:
                if log:
                    log("[GLOBALEXAM] Result page 'next activity' button clicked.")
                await _sleep(sleep, 1.0)
                try:
                    await _maybe_await(page.wait_for_load_state("domcontentloaded", timeout=10000))
                except Exception:
                    pass
                await _wait_for_url(
                    page,
                    lambda url: is_levels_page(url) or is_activity_page(url),
                    min(5.0, max(1.0, float(timeout))),
                    sleep=sleep,
                )
                await close_popups(page, log=log, sleep=sleep)
    if is_activity_page(getattr(page, "url", "")) and not await page_shows_result(page):
        # The end-of-activity button opened the next activity directly.
        await close_popups(page, log=log, sleep=sleep)
        return False
    if not is_levels_page(getattr(page, "url", "")) and is_globalexam_url(nav_before) and not is_login_url(nav_before):
        clicked_link = await _click_control(
            page, HOME_CONTINUE_SELECTORS, HOME_CONTINUE_LABELS, log=log
        )
        if clicked_link:
            if log:
                log("[GLOBALEXAM] Home 'Continuer' link clicked; opening the parcours...")
            await _sleep(sleep, 1.0)
            try:
                await _maybe_await(page.wait_for_load_state("domcontentloaded", timeout=10000))
            except Exception:
                pass
            await _wait_for_url(
                page, is_levels_page, min(5.0, max(1.0, float(timeout))), sleep=sleep
            )
            await close_popups(page, log=log, sleep=sleep)
    if not is_levels_page(getattr(page, "url", "")):
        try:
            if log:
                log("[GLOBALEXAM] Opening the active parcours page...")
            await _maybe_await(
                page.goto(LEVELS_URL, wait_until="domcontentloaded", timeout=30000)
            )
        except Exception as exc:
            if log:
                log(f"[GLOBALEXAM] Parcours page load warning: {exc.__class__.__name__}")
        try:
            await _maybe_await(page.wait_for_load_state("domcontentloaded", timeout=10000))
        except Exception:
            pass
        await _close_popups_until_clear(page, log=log, sleep=sleep)
    return is_levels_page(getattr(page, "url", ""))


async def _close_popups_until_clear(page, *, log=None, sleep=asyncio.sleep, rounds=2):
    """Run the pop-up loop a few times as new overlays appear while loading."""
    total = 0
    for _ in range(max(1, int(rounds))):
        closed = await close_popups(page, log=log, sleep=sleep)
        total += closed
        if not closed:
            break
        await _sleep(sleep, 0.3)
    return total


async def _list_dom_rows(page):
    try:
        rows = await _maybe_await(page.evaluate(_LIST_ACTIVITY_ROWS_SCRIPT))
    except Exception:
        return []
    return rows if isinstance(rows, list) else []


def pick_dom_activity(rows, skip_ids=None, skip_titles=None):
    """Fallback picker when the page JSON is missing: first selectable row.

    Row ids of counted activities are always skipped.  A title is only
    skipped while another row stays available, because several activities
    can share the same title.
    """
    skip_ids = {str(item) for item in (skip_ids or ()) if item is not None}
    skip_titles = {
        str(item).strip().lower()
        for item in (skip_titles or ())
        if str(item or "").strip()
    }
    base = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "").lower()
        if "terminé" in text or "termine" in text or "terminée" in text:
            continue
        if "débloquer" in text or "debloquer" in text or "locked" in text:
            continue
        if "voir" in text and "lancer" not in text and "continuer" not in text:
            continue
        title = str(row.get("title") or "").strip()
        row_id = str(row.get("row_id") or "").strip()
        if row_id and any(
            row_id == item or row_id.endswith(f"-{item}") for item in skip_ids
        ):
            continue
        if title or row_id:
            base.append(
                {"title": title, "row_id": row_id, "module_index": 0, "module_title": ""}
            )
    choices = [
        item for item in base if not (item["title"] and item["title"].lower() in skip_titles)
    ] or base
    return choices[0] if choices else None


async def _click_module_header(page, target):
    payload = {
        "moduleTitle": target.get("module_title") or "",
        "moduleNumber": target.get("module_index") or 0,
    }
    try:
        result = await _maybe_await(page.evaluate(_CLICK_MODULE_HEADER_SCRIPT, payload))
    except Exception:
        result = None
    return result if isinstance(result, dict) else {}


async def _open_module_for(page, target, *, log=None, sleep=asyncio.sleep):
    """Expand the module that holds the activity.

    Rows are rendered only for the expanded module.  Click the module header
    button first; use the module selector only as a fallback when the header
    is not on the page yet.
    """
    if not isinstance(target, dict):
        return False
    result = await _click_module_header(page, target)
    if result.get("clicked"):
        label = str(result.get("text") or "module")[:60]
        if log:
            log(f"[GLOBALEXAM] Module selected: '{label}'.")
        if not result.get("already_expanded"):
            await _sleep(sleep, 0.9)
        else:
            await _sleep(sleep, 0.2)
        return True
    clicked_selector = await _click_control(
        page, (MODULE_SELECTOR_BUTTON,), MODULE_SELECTOR_LABELS, log=None
    )
    if clicked_selector:
        if log:
            log("[GLOBALEXAM] Module selector opened.")
        await _sleep(sleep, 0.6)
        result = await _click_module_header(page, target)
        if result.get("clicked"):
            label = str(result.get("text") or "module")[:60]
            if log:
                log(f"[GLOBALEXAM] Module selected: '{label}'.")
            await _sleep(sleep, 0.9)
            return True
    return False


async def _click_row_circle(page, target, *, log=None, sleep=asyncio.sleep):
    """Click the activity circle with a real mouse click in both layouts.

    Board layout uses a div.cursor-pointer: JS click does not navigate.  List
    layout uses a button[aria-label].  Scroll first, wait for smooth scrolling,
    then read a fresh box and click its center with page.mouse.click.
    """
    payload = {
        "rowId": target.get("row_id") or "",
        "title": target.get("title") or target.get("name") or "",
    }
    try:
        prepared = await _maybe_await(
            page.evaluate(_PREPARE_ACTIVITY_ROW_SCRIPT, payload)
        )
    except Exception:
        prepared = None
    if not isinstance(prepared, dict) or not prepared.get("found"):
        return False
    await _sleep(sleep, 0.6)
    try:
        box = await _maybe_await(page.evaluate(_ACTIVITY_ROW_BOX_SCRIPT, payload))
    except Exception:
        box = None
    if not isinstance(box, dict) or not box.get("found"):
        return False
    x, y = box.get("x"), box.get("y")
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return False
    mouse = getattr(page, "mouse", None)
    click = getattr(mouse, "click", None)
    if not callable(click):
        return False
    try:
        await _maybe_await(click(x, y))
    except Exception:
        return False
    label = str(prepared.get("label") or payload["title"] or "activity")[:70]
    kind = str(prepared.get("kind") or box.get("kind") or "element")
    if log:
        log(f"[GLOBALEXAM] Clicked the activity circle ({kind}): '{label}'.")
    await _sleep(sleep, 0.35)
    return True


async def _click_row_action(page, target, *, log=None):
    payload = {
        "rowId": target.get("row_id") or "",
        "title": target.get("title") or target.get("name") or "",
        "labels": list(ACTIVITY_ROW_ACTION_LABELS),
    }
    try:
        result = await _maybe_await(page.evaluate(_CLICK_ROW_ACTION_SCRIPT, payload))
    except Exception:
        result = None
    if isinstance(result, dict) and result.get("clicked"):
        label = str(result.get("text") or "Lancer").strip()[:40]
        if log:
            log(f"[GLOBALEXAM] Clicked activity action '{label}'.")
        return True
    return False


async def open_activity(
    page,
    *,
    log=None,
    set_status=None,
    sleep=asyncio.sleep,
    timeout=25.0,
    skip_ids=None,
    skip_titles=None,
):
    """Open the next TODO or IN_PROGRESS activity from the active parcours.

    Handles both the board layout (div.cursor-pointer, real mouse click) and
    the list layout (button[aria-label] plus Lancer/Continuer).  Never opens
    an /activity/ URL directly: it always enters through /levels/content.
    """
    if page is None:
        return False
    if is_activity_page(getattr(page, "url", "")) and not await page_shows_result(page):
        return True
    if is_login_url(getattr(page, "url", "")):
        if log:
            log("[GLOBALEXAM] Cannot open activities: the account is not signed in.")
        return False
    if set_status:
        try:
            set_status("opening_activities")
        except Exception:
            pass

    if not is_globalexam_url(getattr(page, "url", "")):
        try:
            if log:
                log("[GLOBALEXAM] Opening the GlobalExam home page...")
            await _maybe_await(
                page.goto(HOME_URL, wait_until="domcontentloaded", timeout=30000)
            )
        except Exception as exc:
            if log:
                log(f"[GLOBALEXAM] Home page load warning: {exc.__class__.__name__}")
        try:
            await _maybe_await(page.wait_for_load_state("domcontentloaded", timeout=10000))
        except Exception:
            pass
        await _sleep(sleep, 0.7)

    if log:
        log("[GLOBALEXAM] Opening the active parcours...")
    await _open_levels_page(page, log=log, sleep=sleep, timeout=timeout)
    await _close_popups_until_clear(page, log=log, sleep=sleep, rounds=2)
    if is_activity_page(getattr(page, "url", "")) and not await page_shows_result(page):
        # The end-of-activity CTA ("Activité suivante") opened an activity directly.
        await _sleep(sleep, 0.4)
        await close_popups(page, log=log, sleep=sleep)
        if log:
            log("[GLOBALEXAM] Activity page opened from the result page button.")
        return True

    # Read the fresh parcours JSON to pick the next not-DONE activity.
    deadline = time.monotonic() + max(1.0, min(10.0, float(timeout)))
    props = await read_page_props(page)
    target = pick_next_activity(props, skip_ids=skip_ids, skip_titles=skip_titles)
    has_parcours_json = bool(list(iter_mode_activities(props)))
    dom_rows = []
    # The page rows carry no state.  When the parcours JSON is present it is
    # the authority: a finished or locked parcours must report why instead of
    # clicking a DONE row for 25 seconds.
    while target is None and not has_parcours_json:
        dom_rows = await _list_dom_rows(page)
        target = pick_dom_activity(
            dom_rows, skip_ids=skip_ids, skip_titles=skip_titles
        )
        if target is not None:
            if log:
                log("[GLOBALEXAM] Page JSON was missing; picked a non-done row from the page.")
            break
        if time.monotonic() >= deadline:
            break
        await _sleep(sleep, 0.5)
        await close_popups(page, log=log, sleep=sleep)
        props = await read_page_props(page)
        target = pick_next_activity(props, skip_ids=skip_ids, skip_titles=skip_titles)
        has_parcours_json = bool(list(iter_mode_activities(props)))

    if target is None:
        if props:
            all_states = [
                str((activity.get("stats") or {}).get("state") or "")
                for _module, _index, activity in iter_mode_activities(props)
            ]
            if all_states and all(
                _activity_done_state({"stats": {"state": state}}) for state in all_states
            ):
                if log:
                    log("[GLOBALEXAM] Every activity in the active parcours is already DONE.")
                return False
            if all_states and all(
                _activity_done_state({"stats": {"state": state}})
                or _activity_locked_state({"stats": {"state": state}})
                for state in all_states
            ):
                if log:
                    log(
                        "[GLOBALEXAM] No TODO or IN_PROGRESS activity is available (DONE or LOCKED)."
                    )
                return False
        if log:
            log("[GLOBALEXAM] No available activity was found in the active parcours.")
        return False

    title = str(target.get("title") or target.get("name") or target.get("id") or "activity")
    if log:
        log(f"[GLOBALEXAM] Selected activity: '{title[:80]}'.")

    if set_status:
        try:
            set_status("starting_activity")
        except Exception:
            pass

    # Current activity "EN COURS" card has a direct "Continuer" button.
    state = str(target.get("state") or "").upper()
    current_id = current_activity_id(props) if props else None
    target_id = str(target.get("id")) if target.get("id") is not None else None
    if state and "IN_PROGRESS" in state or (current_id and target_id and current_id == target_id):
        try:
            result = await _maybe_await(page.evaluate(_CLICK_CURRENT_CONTINUE_SCRIPT))
        except Exception:
            result = None
        if isinstance(result, dict) and result.get("clicked"):
            if log:
                log("[GLOBALEXAM] Clicked 'Continuer' on the current activity card.")
            if await _wait_for_url(
                page, is_activity_page, min(6.0, max(1.0, float(timeout))), sleep=sleep
            ):
                await _sleep(sleep, 0.4)
                await close_popups(page, log=log, sleep=sleep)
                if log:
                    log("[GLOBALEXAM] Activity page opened.")
                return True

    row_deadline = time.monotonic() + max(1.0, float(timeout))
    module_attempted = False
    clicked_circle = False
    while True:
        clicked_circle = await _click_row_circle(page, target, log=log)
        if clicked_circle:
            break
        if not module_attempted:
            module_attempted = True
            if await _open_module_for(page, target, log=log, sleep=sleep):
                await _sleep(sleep, 0.5)
                continue
        dom_rows = await _list_dom_rows(page)
        dom_target = pick_dom_activity(
            dom_rows, skip_ids=skip_ids, skip_titles=skip_titles
        )
        if dom_target and (
            not target.get("title")
            or str(dom_target.get("title") or "").strip().lower()
            == str(target.get("title") or "").strip().lower()
            or not target.get("row_id")
        ):
            target = {**target, **{k: v for k, v in dom_target.items() if v}}
            clicked_circle = await _click_row_circle(page, target, log=log)
            if clicked_circle:
                break
        if time.monotonic() >= row_deadline:
            break
        await _sleep(sleep, 0.5)
        await close_popups(page, log=log, sleep=sleep)

    if not clicked_circle:
        if log:
            log("[GLOBALEXAM] Could not find the activity circle in the parcours.")
        return False

    await _sleep(sleep, 0.8)
    if is_activity_page(getattr(page, "url", "")):
        await _sleep(sleep, 0.4)
        await close_popups(page, log=log, sleep=sleep)
        if log:
            log("[GLOBALEXAM] Activity page opened.")
        return True
    await _click_row_action(page, target, log=log)

    if await _wait_for_url(page, is_activity_page, float(timeout), sleep=sleep):
        await _sleep(sleep, 0.4)
        await close_popups(page, log=log, sleep=sleep)
        if log:
            log("[GLOBALEXAM] Activity page opened.")
        return True
    clicked_again = await _click_control(
        page,
        (),
        ("Continuer", "Reprendre", "Continuer l'activité", "Reprendre l'activité"),
        log=log,
    )
    if clicked_again and await _wait_for_url(page, is_activity_page, min(8.0, max(1.0, float(timeout))), sleep=sleep):
        await _sleep(sleep, 0.4)
        await close_popups(page, log=log, sleep=sleep)
        if log:
            log("[GLOBALEXAM] Activity page opened with the 'Continuer' button.")
        return True
    if log:
        log("[GLOBALEXAM] The activity page did not open in time.")
    return False
