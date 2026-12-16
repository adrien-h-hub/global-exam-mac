"""Adaptive control resolver for GlobalExam pages.

The resolver tries a saved CSS selector first, then text, role, aria-label,
title and nearest-container fallbacks. When a fallback wins it stores that
selector for the next runs. When nothing is found it writes a screenshot and a
short JSON report to the app data support folder.
"""

import inspect
import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone

from . import config, i18n

STRATEGY_ORDER = (
    "saved",
    "text_exact",
    "text_partial",
    "role_name",
    "aria_label",
    "title",
    "container_text",
)
INFO_LOGGER_NAME = "orbitautopilot"
DEFAULT_FIELD_LABELS = ("Réponse", "Answer", "Votre réponse", "Your answer")
DEFAULT_SLOT_LABELS = ("Choisir", "Sélectionner", "Select", "Choose")


def normalize_text(value):
    text = str(value or "")
    text = text.replace("’", "'").replace("‘", "'").replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def clean_labels(labels):
    if isinstance(labels, str):
        labels = [labels]
    cleaned = []
    for label in labels or []:
        value = normalize_text(label)
        if value and value not in cleaned:
            cleaned.append(value)
    return tuple(cleaned)


def step_name(labels, hint=None):
    """Stable step key used by the saved selector map."""
    if hint:
        return str(hint)
    values = [item.lower() for item in clean_labels(labels)]
    if not values:
        return "control"
    first = values[0]
    if first in ("valider", "vérifier", "validez", "submit", "validate"):
        return "validate"
    if first in ("commencer", "démarrer", "commencez", "start"):
        return "start"
    if first == "plus tard":
        return "later"
    if first in (
        "module suivant",
        "terminer le module",
        "retour aux modules",
        "aller au module suivant",
        "passer à la suite",
        "activité suivante",
        "exercice suivant",
        "prochaine activité",
    ):
        return "next_activity"
    if first in ("suivant", "passage", "question suivante", "suiv.", "continuer", "next", "next question"):
        return "next"
    slug = re.sub(r"[^a-z0-9]+", "-", first).strip("-")[:40]
    return "label:" + (slug or "control")


def selector_map_path(data_dir=None):
    base = config.DATA_DIR if data_dir is None else data_dir
    return os.path.join(str(base), "selector_map.json")


def support_directory(data_dir=None):
    base = config.DATA_DIR if data_dir is None else data_dir
    directory = os.path.join(str(base), "support")
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        restrict = getattr(config, "restrict_permissions", None)
        if callable(restrict):
            restrict(directory, 0o700)
    except OSError:
        pass
    return directory


def load_selector_map(path=None, data_dir=None):
    target = path or selector_map_path(data_dir)
    try:
        with open(target, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in data.items()
        if isinstance(key, str) and isinstance(value, str) and value.strip()
    }


def save_selector_map(mapping, path=None, data_dir=None):
    target = path or selector_map_path(data_dir)
    directory = os.path.dirname(target) or "."
    os.makedirs(directory, mode=0o700, exist_ok=True)
    payload = {
        str(key): str(value)
        for key, value in dict(mapping or {}).items()
        if isinstance(key, str) and isinstance(value, str) and value.strip()
    }
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=directory, prefix=".selector-map-", delete=False
    )
    temporary = handle.name
    try:
        with handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        restrict = getattr(config, "restrict_permissions", None)
        if callable(restrict):
            restrict(temporary, 0o600)
        os.replace(temporary, target)
    except Exception:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise
    return payload


def remember_selector(step, selector, path=None, data_dir=None):
    mapping = load_selector_map(path=path, data_dir=data_dir)
    mapping[str(step)] = str(selector)
    save_selector_map(mapping, path=path, data_dir=data_dir)
    return mapping


def log_info(message, log=None):
    text = f"[RESOLVE] {message}"
    try:
        logging.getLogger(INFO_LOGGER_NAME).info(text)
    except Exception:
        pass
    if callable(log):
        try:
            log(text)
        except Exception:
            pass


def _tried_list(step, labels, saved_selector, allow_links, field_kind):
    return [
        {
            "strategy": "saved",
            "selector": saved_selector or "",
            "found": False,
        },
        {
            "strategy": "text_exact",
            "labels": list(labels),
            "field_kind": field_kind or "",
            "found": False,
        },
        {
            "strategy": "text_partial",
            "labels": list(labels),
            "field_kind": field_kind or "",
            "found": False,
        },
        {
            "strategy": "role_name",
            "labels": list(labels),
            "allow_links": bool(allow_links),
            "found": False,
        },
        {
            "strategy": "aria_label",
            "labels": list(labels),
            "found": False,
        },
        {
            "strategy": "title",
            "labels": list(labels),
            "found": False,
        },
        {
            "strategy": "container_text",
            "labels": list(labels),
            "field_kind": field_kind or "",
            "found": False,
        },
    ]


_RESOLVE_SCRIPT = r"""
({ savedSelector, labels, allowLinks, fieldKind, fieldIndex }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const wanted = (labels || []).map((label) => norm(label).toLowerCase()).filter(Boolean);
    const fieldMode = !!fieldKind;
    const fieldSelector = fieldKind === 'select'
        ? 'select'
        : fieldKind === 'slot'
            ? '[role="combobox"], [aria-haspopup="listbox"], [aria-haspopup="true"], .vs__dropdown-toggle, .multiselect'
            : fieldKind === 'text'
                ? 'input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]), textarea, [contenteditable="true"], [role="textbox"]'
                : null;
    const clickSelector = "button, a, [role='button'], [role='link'], input[type='submit'], input[type='button'], [onclick]";
    const esc = (value) => (window.CSS && CSS.escape)
        ? CSS.escape(String(value))
        : String(value).replace(/[^a-zA-Z0-9_-]/g, '\\$&');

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
        const style = window.getComputedStyle(el);
        if (style.pointerEvents === 'none') return false;
        const cls = String(el.className || '');
        return !/(^|\s)(disabled|opacity-50|pointer-events-none)(\s|$)/.test(cls);
    };
    const isLink = (el) => el.tagName === 'A'
        || String(el.getAttribute('role') || '').toLowerCase() === 'link';
    const clickTarget = (el) => {
        if (!el) return null;
        if (fieldMode) return el;
        return el.closest('button, a, [role="button"], [role="link"], label, input[type="submit"], input[type="button"], [onclick]')
            || (window.getComputedStyle(el).cursor === 'pointer' ? el : null);
    };
    const visibleText = (el) => {
        if (fieldMode && ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) {
            return norm(el.value || el.getAttribute('placeholder') || '');
        }
        return norm(el.innerText || el.value || el.textContent || '');
    };
    const accessibleName = (el) => {
        let name = el.getAttribute('aria-label') || '';
        const labelledby = el.getAttribute('aria-labelledby');
        if (labelledby) {
            name += ' ' + labelledby.split(/\s+/).map((id) => {
                const node = document.getElementById(id);
                return node ? (node.innerText || node.textContent || '') : '';
            }).join(' ');
        }
        let value = norm(name);
        if (!value) value = norm(el.getAttribute('title') || '');
        if (!value && !fieldMode) value = norm(el.innerText || el.value || '');
        if (!value && fieldMode) value = norm(el.getAttribute('placeholder') || '');
        return value;
    };
    const allowsSkip = wanted.some((label) => /^(passer|skip)(\s|$)/.test(label));
    const isSkipText = (value) => /^(passer|skip)(\s|$)/.test(norm(value).toLowerCase());
    const skipSafe = (el) => fieldMode || allowsSkip
        || (!isSkipText(visibleText(el)) && !isSkipText(accessibleName(el)));
    const chromeSelector = 'header, nav, footer, [role="banner"], [role="navigation"], [role="contentinfo"], [role="dialog"], .cookie, [class*="cookie"], [id*="cookie"], .modal, [class*="modal"], [class*="navbar"]';
    const inChrome = (el) => !!(el && el.closest && el.closest(chromeSelector));
    const questionScope = () => {
        const roots = [
            '[data-question-id]', '[data-question]', '.question', '.question-container',
            '.exam-question', '.quiz-question', '[class*="question"]',
            '[class*="answer"]', 'form', 'main', '[role="main"]'
        ];
        for (const selector of roots) {
            const nodes = Array.from(document.querySelectorAll(selector));
            for (const node of nodes) {
                if (!visible(node) || inChrome(node)) continue;
                return node;
            }
        }
        return document.querySelector('#app') || document.body || document.documentElement;
    };
    const fields = () => {
        if (!fieldSelector) return [];
        const scope = questionScope();
        if (!scope) return [];
        return Array.from(scope.querySelectorAll(fieldSelector)).filter((el) =>
            !inChrome(el) && !el.closest('[role="dialog"]')
        );
    };
    const clickables = () => Array.from(document.querySelectorAll(clickSelector))
        .concat(Array.from(document.querySelectorAll('#app *')).filter((el) => {
            if (el.closest(clickSelector)) return false;
            const style = window.getComputedStyle(el);
            return style.cursor === 'pointer';
        }));
    const candidates = () => fieldMode ? fields() : clickables();
    const areaOf = (el) => {
        const rect = el.getBoundingClientRect();
        return Math.max(1, rect.width * rect.height);
    };
    const pick = (items, predicate) => {
        const found = [];
        for (const raw of items) {
            const el = clickTarget(raw) || raw;
            if (!usable(el)) continue;
            if (!fieldMode && !allowLinks && isLink(el)) continue;
            if (!predicate(el, raw)) continue;
            found.push(el);
        }
        found.sort((a, b) => areaOf(a) - areaOf(b));
        return found.length ? found[0] : null;
    };
    const labelExact = (el) => {
        const value = visibleText(el).toLowerCase();
        return !!value && wanted.includes(value);
    };
    const labelPartial = (el) => {
        const value = visibleText(el).toLowerCase();
        return !!value && wanted.some((label) => value.includes(label));
    };
    const nameMatch = (el) => {
        const value = accessibleName(el).toLowerCase();
        return !!value && wanted.some((label) => value === label || value.includes(label));
    };
    const attrMatch = (attr) => (el) => {
        const value = norm(el.getAttribute(attr) || '').toLowerCase();
        return !!value && wanted.some((label) => value === label || value.includes(label));
    };

    let match = null;
    const saved = norm(savedSelector);
    if (saved) {
        try {
            const node = document.querySelector(saved);
            if (usable(node)) {
                const target = clickTarget(node) || node;
                if (usable(target) && skipSafe(target)
                    && (fieldMode || allowLinks || !isLink(target))) match = target;
            }
        } catch (error) {
            match = null;
        }
        if (match) return serialize('saved', match);
    }

    match = pick(candidates(), (el) => skipSafe(el) && labelExact(el));
    if (match) return serialize('text_exact', match);

    match = pick(candidates(), (el) => skipSafe(el) && labelPartial(el));
    if (match) return serialize('text_partial', match);

    const roleCandidates = Array.from(document.querySelectorAll('[role]'))
        .concat(Array.from(document.querySelectorAll('button, a, input[type="submit"], input[type="button"]')))
        .concat(fieldMode ? fields() : []);
    match = pick(roleCandidates, (el) => skipSafe(el) && nameMatch(el));
    if (match) return serialize('role_name', match);

    match = pick(Array.from(document.querySelectorAll('[aria-label]')), (el) => skipSafe(el) && attrMatch('aria-label')(el));
    if (match) return serialize('aria_label', match);

    match = pick(Array.from(document.querySelectorAll('[title]')), (el) => skipSafe(el) && attrMatch('title')(el));
    if (match) return serialize('title', match);

    // Same text in the nearest container, exact first then partial.
    if (!fieldMode) {
        const nodes = Array.from(document.querySelectorAll('#app *, button, a, label, [role]'));
        const matches = [];
        for (const node of nodes) {
            if (['SCRIPT', 'STYLE', 'SVG', 'PATH'].includes(node.tagName)) continue;
            const text = visibleText(node);
            if (!text || text.length > 120) continue;
            const lower = text.toLowerCase();
            const exact = wanted.includes(lower);
            const partial = wanted.some((label) => lower.includes(label));
            if (!exact && !partial) continue;
            const target = clickTarget(node);
            if (!usable(target)) continue;
            if (!skipSafe(target)) continue;
            if (!allowLinks && isLink(target)) continue;
            matches.push({ el: target, exact, area: areaOf(target) });
        }
        matches.sort((a, b) => {
            if (a.exact !== b.exact) return a.exact ? -1 : 1;
            return a.area - b.area;
        });
        if (matches.length) return serialize('container_text', matches[0].el);
    } else {
        const containers = Array.from(document.querySelectorAll('label, div, p, span, section, article, li, td, form'));
        const fieldNodes = fields().filter((el) => usable(el));
        let selected = null;
        for (const container of containers) {
            const text = norm(container.innerText || container.textContent || '').toLowerCase();
            if (!text || text.length > 160) continue;
            if (!wanted.some((label) => text === label || text.includes(label))) continue;
            const inside = fieldNodes.filter((el) => container.contains(el));
            if (inside.length) {
                selected = inside[0];
                break;
            }
            const labelFor = container.getAttribute && container.getAttribute('for');
            if (labelFor) {
                const linked = fieldNodes.find((el) => el.id === labelFor);
                if (linked) {
                    selected = linked;
                    break;
                }
            }
        }
        if (!selected && fieldNodes.length) {
            const blank = fieldNodes.find((el) => {
                if (el.tagName === 'SELECT') return true;
                if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') return !norm(el.value);
                return !norm(el.innerText || el.textContent || '');
            });
            const index = Number.isInteger(fieldIndex) && fieldIndex >= 0 ? fieldIndex : 0;
            selected = blank || fieldNodes[index] || fieldNodes[0];
        }
        if (selected) return serialize('container_text', selected);
    }
    return { found: false, strategies: ['saved', 'text_exact', 'text_partial', 'role_name', 'aria_label', 'title', 'container_text'] };

    function serialize(strategy, el) {
        let selector = '';
        if (el.id) {
            const idSelector = '#' + esc(el.id);
            try {
                if (document.querySelectorAll(idSelector).length === 1) selector = idSelector;
            } catch (error) {
                selector = '';
            }
        }
        if (!selector) {
            for (const attr of ['data-testid', 'data-test', 'data-cy', 'name']) {
                const value = el.getAttribute && el.getAttribute(attr);
                if (!value) continue;
                const attributeSelector = '[' + attr + '="' + String(value).replace(/"/g, '\\"') + '"]';
                try {
                    if (document.querySelectorAll(attributeSelector).length === 1) {
                        selector = attributeSelector;
                        break;
                    }
                } catch (error) {
                    // Ignore an invalid selector and keep the path fallback.
                }
            }
        }
        if (!selector) {
            const parts = [];
            let node = el;
            while (node && node.nodeType === 1 && node !== document.documentElement) {
                let tag = node.tagName.toLowerCase();
                const parent = node.parentElement;
                if (!parent) {
                    parts.unshift(tag);
                    break;
                }
                const siblings = Array.from(parent.children).filter((child) => child.tagName === node.tagName);
                if (siblings.length > 1) tag += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
                parts.unshift(tag);
                if (node.id) {
                    parts[0] = '#' + esc(node.id);
                    break;
                }
                node = parent;
            }
            selector = parts.join(' > ');
        }
        el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
        const rect = el.getBoundingClientRect();
        const text = (visibleText(el) || accessibleName(el) || el.getAttribute('placeholder') || '')
            .replace(/\s+/g, ' ')
            .trim()
            .slice(0, 80);
        return {
            found: true,
            strategy,
            selector,
            text,
            x: rect.left + rect.width / 2,
            y: rect.top + rect.height / 2,
        };
    }
}
"""


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


async def resolve(
    page,
    step,
    labels,
    *,
    allow_links=False,
    field_kind=None,
    field_index=0,
    log=None,
    map_path=None,
    data_dir=None,
    save_fallback=True,
):
    """Resolve one control. Returns a dict with ``found`` and strategy data."""
    labels = clean_labels(labels)
    target_map = map_path or selector_map_path(data_dir)
    saved = load_selector_map(target_map).get(str(step), "")
    payload = {
        "savedSelector": saved,
        "labels": list(labels),
        "allowLinks": bool(allow_links),
        "fieldKind": field_kind or "",
        "fieldIndex": int(field_index or 0),
    }
    result = None
    error = ""
    if page is not None:
        try:
            result = await _maybe_await(page.evaluate(_RESOLVE_SCRIPT, payload))
        except Exception as exc:
            error = str(exc)[:200]
    if isinstance(result, dict) and result.get("found") and result.get("strategy"):
        strategy = str(result.get("strategy"))
        selector = str(result.get("selector") or "")
        result["strategy"] = strategy
        result["selector"] = selector
        result["step"] = str(step)
        result["labels"] = list(labels)
        if strategy != "saved" and selector and save_fallback:
            try:
                remember_selector(step, selector, path=target_map)
            except Exception as exc:
                log_info(f"Could not save selector for step '{step}': {exc}", log=log)
        log_info(
            i18n.t(
                "resolver.worked",
                step=step,
                strategy=strategy,
                selector=selector or "?",
            ),
            log=log,
        )
        return result
    tried = _tried_list(step, labels, saved, allow_links, field_kind)
    result = {
        "found": False,
        "step": str(step),
        "labels": list(labels),
        "saved_selector": saved,
        "strategies": list(STRATEGY_ORDER),
        "tried": tried,
        "error": error,
    }
    log_info(i18n.t("resolver.missing", step=step, labels=", ".join(labels) or "-"), log=log)
    return result


async def has_visible(page, field_kind):
    """True when at least one visible control of a field kind exists."""
    if page is None:
        return False
    selector = {
        "select": "select",
        "text": "input:not([type=\"hidden\"]):not([type=\"checkbox\"]):not([type=\"radio\"]):not([type=\"submit\"]):not([type=\"button\"]), textarea, [contenteditable=\"true\"], [role=\"textbox\"]",
        "slot": "[role=\"combobox\"], [aria-haspopup=\"listbox\"], [aria-haspopup=\"true\"], .vs__dropdown-toggle, .multiselect",
    }.get(str(field_kind or ""))
    if not selector:
        return False
    script = """(selector) => {
        const chromeSelector = 'header, nav, footer, [role="banner"], [role="navigation"], [role="contentinfo"], [role="dialog"], .cookie, [class*="cookie"], [id*="cookie"], .modal, [class*="modal"], [class*="navbar"]';
        const visible = (el) => {
            if (!el) return false;
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            return rect.width >= 8 && rect.height >= 8
                && style.display !== 'none' && style.visibility !== 'hidden';
        };
        const inChrome = (el) => !!(el && el.closest && el.closest(chromeSelector));
        const roots = [
            '[data-question-id]', '[data-question]', '.question', '.question-container',
            '.exam-question', '.quiz-question', '[class*="question"]',
            '[class*="answer"]', 'form', 'main', '[role="main"]'
        ];
        let scope = null;
        for (const rootSelector of roots) {
            for (const node of Array.from(document.querySelectorAll(rootSelector))) {
                if (!visible(node) || inChrome(node)) continue;
                scope = node;
                break;
            }
            if (scope) break;
        }
        if (!scope) scope = document.querySelector('#app');
        if (!scope) return false;
        return Array.from(scope.querySelectorAll(selector)).some((el) => {
            if (inChrome(el) || el.closest('[role="dialog"]')) return false;
            return visible(el);
        });
    }"""
    try:
        return bool(await _maybe_await(page.evaluate(script, selector)))
    except Exception:
        return False


async def report_page_change(
    page,
    step,
    labels=None,
    *,
    tried=None,
    field_kind=None,
    data_dir=None,
    support_dir=None,
    timestamp=None,
    log=None,
):
    """Write a screenshot and a short JSON report, and return their paths."""
    directory = support_dir or support_directory(data_dir)
    labels = clean_labels(labels)
    saved_selector = ""
    if isinstance(tried, list) and tried:
        first = tried[0]
        if isinstance(first, dict):
            saved_selector = str(first.get("selector") or "")
    if not saved_selector:
        try:
            saved_selector = load_selector_map(
                path=os.path.join(str(data_dir), "selector_map.json") if data_dir else None,
                data_dir=data_dir,
            ).get(str(step), "")
        except Exception:
            saved_selector = ""
    tried_items = tried if isinstance(tried, list) and tried else _tried_list(
        step, labels, saved_selector, False, field_kind
    )
    moment = timestamp if isinstance(timestamp, datetime) else datetime.now(timezone.utc)
    stamp = moment.strftime("%Y%m%d-%H%M%S")
    safe_step = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(step or "step")).strip("-")[:40] or "step"
    base_name = f"page-change-{stamp}-{safe_step}"
    candidate = base_name
    counter = 2
    while os.path.exists(os.path.join(directory, candidate + ".json")) or os.path.exists(
        os.path.join(directory, candidate + ".png")
    ):
        candidate = f"{base_name}-{counter}"
        counter += 1
    screenshot_path = os.path.join(directory, candidate + ".png")
    report_path = os.path.join(directory, candidate + ".json")
    screenshot_error = ""
    screenshot_saved = False
    if page is not None and callable(getattr(page, "screenshot", None)):
        try:
            shot = page.screenshot(path=screenshot_path, full_page=True)
            await _maybe_await(shot)
            screenshot_saved = os.path.exists(screenshot_path)
            if screenshot_saved:
                restrict = getattr(config, "restrict_permissions", None)
                if callable(restrict):
                    restrict(screenshot_path, 0o600)
        except Exception as exc:
            screenshot_error = str(exc)[:200]
            try:
                if os.path.exists(screenshot_path):
                    os.remove(screenshot_path)
            except OSError:
                pass
    else:
        screenshot_error = "screenshot unavailable"
    url = ""
    try:
        url = str(getattr(page, "url", "") or "")[:300]
    except Exception:
        url = ""
    report = {
        "when": moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "step": str(step or ""),
        "url": url,
        "labels": list(labels),
        "saved_selector": saved_selector,
        "tried": tried_items,
        "screenshot": os.path.basename(screenshot_path) if screenshot_saved else "",
        "screenshot_error": screenshot_error,
    }
    temporary = report_path + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
        restrict = getattr(config, "restrict_permissions", None)
        if callable(restrict):
            restrict(temporary, 0o600)
        os.replace(temporary, report_path)
    except Exception as exc:
        try:
            os.remove(temporary)
        except OSError:
            pass
        log_info(f"Could not write the page-change report: {exc}", log=log)
    log_info(
        i18n.t(
            "resolver.report_saved",
            step=step,
            screenshot=os.path.basename(screenshot_path) if screenshot_saved else "-",
            report=os.path.basename(report_path),
        ),
        log=log,
    )
    return {
        "screenshot": screenshot_path if screenshot_saved else "",
        "report": report_path if os.path.exists(report_path) else "",
        "tried": tried_items,
    }
