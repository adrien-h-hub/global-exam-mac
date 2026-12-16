"""Read-only page analyzer for the "Analyser cette page" dry run.

This module never clicks, types, selects an answer or navigates. It reads the
current page once with ``page.evaluate`` (plus the cached Inertia props) and
returns a structured report for the dashboard.
"""

import asyncio
import re

from . import resolver, validation

_ANALYZE_SCRIPT = r"""
({ labels }) => {
    const norm = (value) => String(value || '')
        .replace(/[’‘]/g, "'")
        .replace(/\u00a0/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    const wanted = (labels || []).map((label) => norm(label).toLowerCase()).filter(Boolean);
    const visible = (el) => {
        if (!el) return false;
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        return rect.width >= 8 && rect.height >= 8
            && style.display !== 'none'
            && style.visibility !== 'hidden'
            && parseFloat(style.opacity || '1') >= 0.2;
    };
    const enabled = (el) => !(
        el.disabled
        || el.getAttribute('aria-disabled') === 'true'
        || /(^|\s)(disabled|opacity-50|pointer-events-none)(\s|$)/.test(String(el.className || ''))
    );
    const cssPath = (el) => {
        if (!el || el.nodeType !== 1) return '';
        if (el.id) return '#' + (window.CSS && CSS.escape ? CSS.escape(el.id) : el.id);
        const testId = el.getAttribute('data-testid') || el.getAttribute('data-test');
        if (testId) return el.tagName.toLowerCase() + '[data-testid="' + testId.replace(/"/g, '\\"') + '"]';
        const parts = [];
        let node = el;
        for (let depth = 0; node && node.nodeType === 1 && depth < 5; depth++) {
            let part = node.tagName.toLowerCase();
            const parent = node.parentElement;
            if (parent) {
                const peers = Array.from(parent.children).filter((child) => child.tagName === node.tagName);
                if (peers.length > 1) part += ':nth-of-type(' + (peers.indexOf(node) + 1) + ')';
            }
            parts.unshift(part);
            if (node.id) { parts[0] = '#' + node.id; break; }
            node = parent;
        }
        return parts.join(' > ');
    };

    const skipChrome = (el) => !!el.closest('header, nav, footer, [role="banner"], [role="navigation"], [id*="cookie" i], [class*="cookie" i]');

    // Valider state: read only, no click.
    const controls = Array.from(document.querySelectorAll(
        'button, a, [role="button"], input[type="submit"], input[type="button"]'
    ));
    const validationHits = [];
    for (const el of controls) {
        const text = norm(el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('title') || '');
        if (!text || text.length > 80) continue;
        const lower = text.toLowerCase();
        const matches = wanted.some((label) => lower === label || lower.startsWith(label + ' '));
        if (!matches) continue;
        validationHits.push({
            text,
            visible: visible(el),
            enabled: enabled(el),
            selector: cssPath(el),
        });
    }
    validationHits.sort((a, b) => {
        const aRank = (a.visible ? 0 : 100) + (a.enabled ? 0 : 10);
        const bRank = (b.visible ? 0 : 100) + (b.enabled ? 0 : 10);
        return aRank - bRank;
    });
    const bestValidation = validationHits[0] || null;

    // Question and answer area: keep away from the header, navigation and cookie widgets.
    const preferred = [
        '[data-question]',
        '.question',
        '.question-container',
        '[class*="question" i]',
        'main form',
        'form',
        'main',
    ];
    let area = null;
    for (const selector of preferred) {
        const nodes = Array.from(document.querySelectorAll(selector));
        const candidate = nodes.find((el) => !skipChrome(el) && visible(el)) || nodes[0];
        if (candidate) { area = candidate; break; }
    }
    if (!area) area = document.querySelector('#app') || document.body;

    const optionTexts = [];
    const optionSelectors = [];
    const addOption = (text, el) => {
        const value = norm(text);
        if (!value || value.length > 500) return;
        if (optionTexts.some((existing) => existing.toLowerCase() === value.toLowerCase())) return;
        optionTexts.push(value);
        if (el) optionSelectors.push(cssPath(el));
    };
    if (area) {
        const inputs = Array.from(area.querySelectorAll('input[type="radio"], input[type="checkbox"]'));
        for (const input of inputs) {
            let label = null;
            if (input.id) label = document.querySelector('label[for="' + (window.CSS && CSS.escape ? CSS.escape(input.id) : input.id) + '"]');
            if (!label) label = input.closest('label');
            if (!label) label = input.closest('li, [class*="answer" i], [class*="option" i], [role="radio"], [role="checkbox"]');
            if (!label) label = input.parentElement;
            if (label && visible(label)) addOption(label.innerText || label.textContent || input.value || '', label);
        }
        const roles = Array.from(area.querySelectorAll('[role="radio"], [role="checkbox"], [data-answer-id], .answer-item, .answer'));
        for (const el of roles) {
            if (!visible(el)) continue;
            const text = norm(el.innerText || el.textContent || '');
            if (text && text.length <= 400) addOption(text, el);
        }
        const labelled = Array.from(area.querySelectorAll('label'));
        for (const el of labelled) {
            if (!visible(el)) continue;
            if (el.querySelector('input[type="radio"], input[type="checkbox"]')) continue;
            const text = norm(el.innerText || el.textContent || '');
            if (text && text.length <= 400) addOption(text, el);
        }
        const select = area.querySelector('select');
        if (select && visible(select)) {
            for (const option of Array.from(select.options || [])) {
                if (option.value || option.textContent) addOption(option.textContent || option.value || '', select);
            }
        }
    }

    return {
        url: String((window.location && window.location.href) || ''),
        validation: {
            found: validationHits.length > 0,
            visible: !!(bestValidation && bestValidation.visible),
            enabled: !!(bestValidation && bestValidation.enabled),
            disabled: !!(bestValidation && bestValidation.visible && !bestValidation.enabled),
            text: bestValidation ? bestValidation.text : '',
            selector: bestValidation ? bestValidation.selector : '',
            count: validationHits.length,
        },
        question_area_selector: area ? cssPath(area) : '',
        dom_options: optionTexts.map((text, index) => ({
            text,
            index,
            selector: optionSelectors[index] || '',
        })),
    };
}
"""


def _clean_text(value):
    text = re.sub(r"<[^>]+>", "", str(value or ""))
    return re.sub(r"\s+", " ", text.replace("’", "'").replace("‘", "'")).strip()


def _truthy_flag(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "oui")
    return False


def _is_right_answer(item):
    if not isinstance(item, dict):
        return False
    return any(
        _truthy_flag(item.get(key))
        for key in ("is_right_answer", "is_correct", "correct", "is_right")
    )


def _current_question(props):
    if not isinstance(props, dict):
        return None, None, None
    questions = (props.get("examQuestions") or {}).get("data")
    if not isinstance(questions, list) or not questions:
        return None, None, None
    meta = (props.get("activityPagination") or {}).get("meta") or {}
    number = meta.get("current_question_number")
    try:
        index = max(0, int(number or 1) - 1)
    except (TypeError, ValueError):
        index = 0
    if index >= len(questions):
        index = 0
    question = questions[index]
    if not isinstance(question, dict):
        return None, None, None
    q_type = str(
        question.get("exam_question_type_code")
        or question.get("question_type_code")
        or question.get("type")
        or question.get("question_type")
        or ""
    ).strip()
    return question, q_type, index


def _options_from_props(question):
    raw = question.get("exam_answers") if isinstance(question, dict) else None
    if not isinstance(raw, list):
        return []
    options = []
    for index, item in enumerate(raw):
        if isinstance(item, dict):
            text = _clean_text(
                item.get("name")
                or item.get("value")
                or item.get("content")
                or item.get("label")
                or ""
            )
            options.append(
                {
                    "index": index,
                    "text": text,
                    "is_right": _is_right_answer(item) or None,
                }
            )
        else:
            options.append({"index": index, "text": _clean_text(item), "is_right": None})
    return [item for item in options if item["text"]]


def _saved_selectors():
    try:
        mapping = resolver.load_selector_map()
    except Exception:
        mapping = {}
    return {
        str(step): str(selector)
        for step, selector in (mapping or {}).items()
        if str(selector or "").strip()
    }


def _result_template(url=""):
    return {
        "ok": False,
        "url": str(url or ""),
        "question_type": "",
        "question_number": None,
        "options": [],
        "options_source": "none",
        "validation": {
            "found": False,
            "visible": False,
            "enabled": False,
            "disabled": False,
            "text": "",
            "selector": "",
            "count": 0,
        },
        "selectors": {
            "saved": {},
            "matched": {
                "question_area": "",
                "validation": "",
                "options": [],
            },
        },
        "missing": [],
    }


async def analyze_page(page, props=None, saved_selectors=None):
    """Inspect the current page without clicking, typing or navigating."""
    result = _result_template(getattr(page, "url", "") if page is not None else "")
    result["selectors"]["saved"] = (
        dict(saved_selectors) if isinstance(saved_selectors, dict) else _saved_selectors()
    )
    if page is None:
        result["missing"] = ["page"]
        return result

    question, q_type, q_index = _current_question(props)
    if q_type:
        result["question_type"] = q_type
    if q_index is not None:
        result["question_number"] = q_index + 1

    try:
        dom = await page.evaluate(
            _ANALYZE_SCRIPT,
            {"labels": list(validation.VALIDATION_LABELS)},
        )
    except Exception:
        dom = {}
    if not isinstance(dom, dict):
        dom = {}

    if not result["url"]:
        result["url"] = str(dom.get("url") or getattr(page, "url", "") or "")
    dom_validation = dom.get("validation") if isinstance(dom.get("validation"), dict) else {}
    result["validation"] = {
        "found": bool(dom_validation.get("found")),
        "visible": bool(dom_validation.get("visible")),
        "enabled": bool(dom_validation.get("enabled")),
        "disabled": bool(dom_validation.get("disabled"))
        or (
            bool(dom_validation.get("visible"))
            and not bool(dom_validation.get("enabled"))
        ),
        "text": str(dom_validation.get("text") or ""),
        "selector": str(dom_validation.get("selector") or ""),
        "count": int(dom_validation.get("count") or 0),
    }

    prop_options = _options_from_props(question)
    dom_options = []
    raw_dom_options = dom.get("dom_options")
    if isinstance(raw_dom_options, list):
        for index, item in enumerate(raw_dom_options):
            if isinstance(item, dict):
                text = _clean_text(item.get("text") or "")
                selector = str(item.get("selector") or "")
            else:
                text = _clean_text(item)
                selector = ""
            if text:
                dom_options.append(
                    {
                        "index": index,
                        "text": text,
                        "is_right": None,
                        "selector": selector,
                    }
                )
    if prop_options:
        result["options"] = prop_options
        result["options_source"] = "props"
    elif dom_options:
        result["options"] = [
            {"index": item["index"], "text": item["text"], "is_right": None}
            for item in dom_options
        ]
        result["options_source"] = "dom"
    result["selectors"]["matched"] = {
        "question_area": str(dom.get("question_area_selector") or ""),
        "validation": result["validation"]["selector"],
        "options": [
            item.get("selector", "") for item in dom_options if item.get("selector")
        ],
    }

    if not result["question_type"]:
        result["missing"].append("question_type")
    if not result["options"]:
        result["missing"].append("answer_options")
    if not result["validation"]["found"]:
        result["missing"].append("validation_button")
    elif not result["validation"]["visible"]:
        result["missing"].append("validation_hidden")
    elif result["validation"]["disabled"]:
        result["missing"].append("validation_disabled")
    result["ok"] = not result["missing"]
    return result


def analyze_bot_page(bot, timeout=20.0):
    """Run ``analyze_page`` for a BotController from the dashboard thread."""
    page = getattr(bot, "page", None)
    props = getattr(bot, "current_props", None)
    if page is None:
        return _result_template()
    loop = getattr(bot, "loop", None)
    coro = analyze_page(page, props=props)
    if loop is not None and getattr(loop, "is_running", lambda: False)():
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if current is loop:
            # Already on the engine loop; the caller can await analyze_page.
            return _result_template()
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        return future.result(timeout=timeout)
    try:
        return asyncio.run(coro)
    except RuntimeError:
        # A loop is already running in this thread: run in a small helper loop.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result(timeout=timeout)


MISSING_LABELS = {
    "page": "No page is open.",
    "question_type": "Question type not found.",
    "answer_options": "No answer options found.",
    "validation_button": "Valider button not found.",
    "validation_hidden": "Valider button is hidden.",
    "validation_disabled": "Valider button is disabled.",
}


def format_analysis_report(result):
    """Plain-text report for the Copy and Save buttons."""
    data = result if isinstance(result, dict) else _result_template()
    validation_state = data.get("validation") or {}
    options = data.get("options") or []
    selectors = data.get("selectors") or {}
    matched = selectors.get("matched") or {}
    saved = selectors.get("saved") or {}
    lines = [
        "PAGE ANALYSIS",
        "URL: " + str(data.get("url") or "-"),
        "Question type: " + (str(data.get("question_type") or "-")),
        "Answer options (" + str(data.get("options_source") or "none") + "):",
    ]
    if options:
        for index, option in enumerate(options, 1):
            marker = " [right]" if option.get("is_right") else ""
            lines.append(f"  {index}. {option.get('text') or ''}{marker}")
    else:
        lines.append("  (none)")
    if validation_state.get("found"):
        state = "enabled" if validation_state.get("enabled") else "disabled"
        if not validation_state.get("visible"):
            state = "hidden"
        lines.append(
            "Valider: " + str(validation_state.get("text") or "Valider") + " (" + state + ")"
        )
    else:
        lines.append("Valider: not found")
    lines.append("Matched selectors:")
    lines.append("  question area: " + (str(matched.get("question_area") or "-")))
    lines.append("  valider: " + (str(matched.get("validation") or "-")))
    option_selectors = matched.get("options") or []
    lines.append(
        "  options: " + (", ".join(str(item) for item in option_selectors) or "-")
    )
    if saved:
        lines.append("Saved selectors:")
        for step, selector in sorted(saved.items()):
            lines.append(f"  {step}: {selector}")
    missing = data.get("missing") or []
    lines.append("Missing:")
    if missing:
        for item in missing:
            lines.append("  - " + MISSING_LABELS.get(str(item), str(item)))
    else:
        lines.append("  (none)")
    return "\n".join(lines)
