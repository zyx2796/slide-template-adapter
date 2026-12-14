#!/usr/bin/env python3
"""Plan one slide per content unit, inside the case's fixed boundaries.

The plan is deliberately small and inspectable: a list of pages, each with a
role, a claim, verbatim bullets, an optional figure, a locator and a duration.
The fixed slide count is treated as a constraint, never as a target to beat:
the last pages absorb or release material, and every release is recorded.
"""
import json
import re

import claims
import figs
from tpl_fill import trim_quote

SLIDE_KEYS = ("slide_count", "slides", "pages", "num_slides", "n_slides", "页数",
              "slideCount", "page_count", "expected_slides")
MINUTE_KEYS = ("minutes", "duration_minutes", "duration", "speaking_time", "talk_minutes",
               "时长", "时长分钟", "time_minutes")
TITLE_KEYS = ("title", "case_title", "name", "题目", "标题")
AUDIENCE_KEYS = ("audience", "audience_kind", "listeners", "听众", "受众")
LANG_KEYS = ("language", "lang", "locale", "语言")
FOOTER_KEYS = ("footer", "footer_text", "页脚")
FONT_KEYS = ("min_font_pt", "font_floor_pt", "min_font", "最小字号")
ASPECT_KEYS = ("aspect", "aspect_ratio", "ratio", "比例")

RESULT_SHAPE = re.compile(
    r"we (?:found|observed|measured|show|showed|demonstrate|demonstrated|report|reported)\b|"
    r"\b(?:increased|decreased|rose|fell|reduced|elevated|lowered)\b|\d+(?:\.\d+)?\s*(?:fold|%|倍)",
    re.I)
LIMIT_SHAPE = re.compile(
    r"we did not|did not|not tested|not examined|cannot|could not|"
    r"未检验|未检验|未能|无法|不能证明|不能确定|不可外推|仅能|需谨慎", re.I)

SKELETON = ("title", "question", "approach", "result", "limitation", "conclusion")
ROLE_LABEL = {
    "title": "Title", "question": "Question", "approach": "Approach", "method": "Method",
    "result": "Result", "mechanism": "Mechanism", "comparison": "Comparison",
    "limitation": "Limitation", "conclusion": "Conclusion", "section": "Section",
}


def _walk(node, keys, depth=0):
    """Depth-first search for the first value under any of ``keys``."""
    if depth > 4:
        return None
    if isinstance(node, dict):
        for key, value in node.items():
            if key in keys and not isinstance(value, (dict, list)):
                return value
            if key.lower() in keys and not isinstance(value, (dict, list)):
                return value
        for value in node.values():
            found = _walk(value, keys, depth + 1)
            if found is not None:
                return found
    elif isinstance(node, list):
        for item in node[:20]:
            found = _walk(item, keys, depth + 1)
            if found is not None:
                return found
    return None


def _int(value, default=None):
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return int(value)
    match = re.search(r"\d+", str(value))
    return int(match.group(0)) if match else default


def constraints(case, scanned_task=""):
    """Fixed numbers and hard limits, from the case file first, the task second."""
    case = case or {}
    out = {
        "slide_count": _int(_walk(case, SLIDE_KEYS)),
        "minutes": _int(_walk(case, MINUTE_KEYS)),
        "audience": _walk(case, AUDIENCE_KEYS) or "",
        "language": str(_walk(case, LANG_KEYS) or "").lower(),
        "footer": _walk(case, FOOTER_KEYS) or "",
        "min_font_pt": float(_walk(case, FONT_KEYS) or 0) or None,
        "aspect": str(_walk(case, ASPECT_KEYS) or ""),
        "title": _walk(case, TITLE_KEYS) or "",
        "contract": case.get("output_contract"),
        "case_id": str(case.get("case_id") or case.get("id") or ""),
        "requirements": case.get("requirements") or case.get("constraints"),
    }
    if not out["slide_count"] and scanned_task:
        match = re.search(r"(\d+)\s*(?:slides?|pages?|页)", scanned_task, re.I)
        out["slide_count"] = _int(match.group(1)) if match else None
    if not out["minutes"] and scanned_task:
        match = re.search(r"(\d+)\s*(?:minutes?|min\b|分钟)", scanned_task, re.I)
        out["minutes"] = _int(match.group(1)) if match else None
    if not out["language"]:
        sample = scanned_task or (case.get("title") or "")
        out["language"] = "zh" if re.search(r"[\u4e00-\u9fff]", str(sample)) else "en"
    out["slide_count"] = out["slide_count"] or 10
    out["slide_count"] = max(5, min(28, out["slide_count"]))
    out["minutes"] = out["minutes"] or max(6, int(round(out["slide_count"] * 0.9)))
    return out


def _sentences(blocks):
    pool = []
    for block in blocks:
        kind = (block.get("kind") or "").lower()
        if kind in ("heading", "title", "table"):
            continue
        text = (block.get("text") or "").strip()
        cjk = bool(re.search(r"[\u4e00-\u9fff]", text))
        if len(text) < (18 if cjk else 40):
            continue
        # a caption names an exhibit; it is evidence for the figure, not a claim
        if re.match(r"^\s*(figure|fig\.|table|图|表)\s*\d", text, re.I):
            continue
        for sentence in claims.sentences(text):
            if len(sentence) < (18 if re.search(r"[\u4e00-\u9fff]", sentence) else 40):
                continue
            role, score = claims.primary_role(sentence)
            if RESULT_SHAPE.search(sentence) and not LIMIT_SHAPE.search(sentence):
                role = "result"
                score = max(score, 1.0)
            if score <= 0:
                if claims.is_signpost(sentence):
                    continue
                role, score = "result", 0.4
            pool.append({"text": sentence, "role": role, "score": score,
                         "locator": block.get("locator") or block.get("path") or "",
                         "section": block.get("section") or ""})
    # document order, not score order: a talk follows the paper's argument, and
    # the score is only used to decide what qualifies as material at all
    return pool


def _claim_key(text):
    """A stable identity for a claim, so the abstract cannot re-state a result."""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff%]", "", str(text or "").lower())[:16]


def _budget(pool, used, roles, position, per_page):
    """How many sentences this page may take without starving the pages after it.

    The fixed slide count means the material has to be spread, not spent: every
    page still to come keeps a claim, and the limitation and conclusion pages
    keep one sentence in reserve.
    """
    ahead = [role for role in roles[position:] if role != "title"]
    reserve = sum(1 for role in ahead[1:] if role in ("limitation", "conclusion"))
    unused = len([row for row in pool if row["text"] not in used])
    slots = max(len(ahead), 1)
    room = max(0, unused - reserve)
    share = (room + slots - 1) // slots
    return max(1, min(per_page, share))


def _take(pool, used, role, limit=1, min_score=0.0, exclude_roles=("limitation",)):
    out = []
    for row in pool:
        if row["role"] != role or row["text"] in used or row["score"] < min_score:
            continue
        if role not in exclude_roles and row["role"] in exclude_roles:
            continue
        out.append(row)
        used.add(row["text"])
        if len(out) >= limit:
            break
    return out


def _notes(page, locale):
    """Speaker guidance, built only from the page's own claim and locator."""
    claim = page.get("claim") or ""
    loc = page.get("locator") or ""
    first = (page.get("bullets") or [""])[0]
    if locale == "zh":
        return ("本页主张：%s。讲解顺序：先给结论，再指向证据（%s），最后落到这一页要听众记住的那句话。"
                "若被追问细节，回到证据行「%s」逐字引用，不补充材料里没有的数字。"
                % (claim, loc or "材料未给定位", first))
    return ("Point to make: %s. Order: state it, then show the evidence (%s), then land the "
            "sentence the audience should keep. If pressed, quote '%s' verbatim and add no "
            "number the material does not contain." % (claim, loc or "locator not stated", first))


def _take_any(pool, used, limit):
    out = []
    if limit <= 0:
        return out
    for row in pool:
        if row["text"] in used:
            continue
        out.append(row)
        used.add(row["text"])
        if len(out) >= limit:
            break
    return out


def _roles(count):
    """The argument's spine, stretched to the fixed count by more evidence pages."""
    if count <= 3:
        return ["title", "result", "conclusion"][:count]
    roles = ["title", "question", "approach", "method", "result"]
    while len(roles) < count - 2:
        roles.append("result")
    roles = roles[:max(count - 2, 1)]
    roles += ["limitation", "conclusion"]
    while len(roles) < count:
        roles.insert(-1, "result")
    return roles[:count]


def _section_page(index, heading, locale):
    """A divider that uses the material's own heading, not an invented claim."""
    return {"index": index, "role": "section", "claim": textfit_clean(heading),
            "bullets": [], "figure": None, "locator": "section heading",
            "seconds": 0, "layout_want": "section", "_notice": "section divider"}


def textfit_clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _gap_page(index, role, locale, cons):
    """A named gap, used only when the material has nothing for a slot.

    It stays in the deck because the count is fixed; it says what is missing
    instead of looking like a finding.
    """
    claim = ("Placeholder page — material has no %s content" % role if locale == "en"
             else "占位页：材料中没有「%s」部分" % role)
    body = ("The supplied material has no sentence for this part of the argument. "
            "Replace this page before presenting." if locale == "en"
            else "所给材料中没有对应这一论证环节的句子；上台前请替换本页。")
    return {"index": index, "role": role, "claim": claim, "bullets": [body],
            "figure": None, "locator": "", "seconds": 0,
            "layout_want": "statement", "_notice": "material gap"}


def build(scan, template, opts=None):
    """Return {"constraints", "slides", "released", "numbers", "figures"}."""
    opts = opts or {}
    cons = opts.get("constraints") or constraints(scan.get("contract") or {},
                                                  scan.get("task") or "")
    blocks = scan.get("blocks") or []
    locale = "zh" if cons.get("language", "").startswith("zh") else "en"
    registry = figs.build_registry(blocks, scan.get("images") or [])
    pool = _sentences(blocks)
    used = set()
    count = int(cons["slide_count"])
    roles = _roles(count)
    released = []

    exhibits = [entry for entry in registry["entries"] if entry.get("images")]
    exhibit_by_id = {entry["id"]: entry for entry in exhibits}
    exhibit_queue = [entry["id"] for entry in exhibits]
    headings, seen = [], set()
    for block in blocks:
        name = (block.get("section") or "").strip()
        if not name or name in seen:
            continue
        if name.lower() == str(cons.get("title") or "").lower():
            continue
        seen.add(name)
        headings.append(name)

    deck_title = cons.get("title") or _guess_title(blocks, scan) or "Academic talk"
    def _is_title(head):
        left = re.sub(r"\W+", "", head.lower())[:24]
        right = re.sub(r"\W+", "", deck_title.lower())[:24]
        return bool(left) and bool(right) and (left.startswith(right) or right.startswith(left))

    headings = [head for head in headings
                if head.strip().lower() not in ("abstract", "摘要") and not _is_title(head)]
    result_pages = max(roles.count("result"), 1)
    result_rows = len([row for row in pool if row["role"] == "result"])
    per_page = max(1, min(3, result_rows // result_pages))
    if result_rows % result_pages:
        per_page = min(3, per_page + 1)
    pages = []
    claim_keys = set()
    for position, role in enumerate(roles):
        index = position + 1
        limit = _budget(pool, used, roles, position, per_page + 1)
        page = {"index": index, "role": role, "claim": "", "bullets": [], "figure": None,
                "locator": "", "seconds": 0, "layout_want": None}
        if role == "title":
            page["claim"] = deck_title
            page["subtitle"] = _subtitle(cons, blocks, locale)
            page["seconds"] = _seconds(cons["minutes"], count)
            page["notes"] = _notes(page, locale)
            pages.append(page)
            continue

        if role == "limitation":
            picked = _take(pool, used, "limitation", max(1, limit))
        elif role == "conclusion":
            picked = _take(pool, used, "conclusion", max(1, limit))
            if not picked:
                picked = _take(pool, used, "result", 2)
        elif role == "question":
            picked = _take(pool, used, "question", limit)
            if not picked:
                picked = _take(pool, used, "approach", 2)
        elif role in ("approach", "method"):
            picked = _take(pool, used, "approach", limit)
            if not picked:
                picked = _take(pool, used, "question", 2)
        else:
            picked = _take(pool, used, "result", limit)

        if not picked:
            leftovers = _take_any(pool, used, limit)
            if leftovers:
                picked = leftovers
                page["role"] = "result"
                released.append({"slot": index, "role": role,
                                 "reason": "role empty; filled from remaining material"})
                role = "result"
        if picked:
            fresh = [row for row in picked if _claim_key(row["text"]) not in claim_keys]
            picked = fresh or picked[:1]
            page = _fill_page(page, picked, locale)
            claim_keys.add(_claim_key(picked[0]["text"]))
        elif headings:
            page = _section_page(index, headings.pop(0), locale)
            released.append({"slot": index, "role": role,
                             "reason": "no sentence; kept as section divider"})
        else:
            page = _gap_page(index, role, locale, cons)
            released.append({"slot": index, "role": role, "reason": "no material"})


        if role in ("result", "mechanism", "comparison") and exhibit_queue:
            fig_id = exhibit_queue.pop(0)
            entry = exhibit_by_id[fig_id]
            page["figure"] = {"id": fig_id, "label": fig_id,
                              "locator": entry.get("locator") or entry.get("path"),
                              "caption": entry.get("caption", "")}
            page["layout_want"] = "content_pic"
            if not page.get("claim"):
                page["claim"] = _claim_sentence(entry.get("caption") or fig_id, locale)

        page["seconds"] = _seconds(cons["minutes"], count)
        if not page.get("notes"):
            page["notes"] = _notes(page, locale)
        pages.append(page)

    # every slot is kept: the count is fixed, so a thin slot becomes a named gap
    while len(pages) < count:
        page = _gap_page(len(pages) + 1, "result", locale, cons)
        page["seconds"] = _seconds(cons["minutes"], count)
        page["notes"] = _notes(page, locale)
        released.append({"slot": page["index"], "role": "result", "reason": "count fill"})
        pages.append(page)
    pages = pages[:count]

    for position, page in enumerate(pages, 1):
        page["index"] = position
        page["layout_want"] = page.get("layout_want") or (
            "title" if page["role"] == "title" else
            "statement" if page["role"] in ("limitation", "conclusion") else
            "content_pic" if page.get("figure") else "content")

    numbers = _numbers_index(pages)
    return {"constraints": cons, "slides": pages, "released": released,
            "figures": [p["figure"]["id"] for p in pages if p.get("figure")],
            "numbers": numbers, "deck_title": deck_title, "locale": locale,
            "registry": registry["entries"], "pool_size": len(pool),
            "headings": headings,
            "orphan_images": registry.get("orphan_images", [])}


def _fill_page(page, picked, locale):
    if not picked:
        return page
    top = picked[0]
    page["claim"] = _claim_sentence(top["text"], locale)
    page["bullets"] = [trim_quote(row["text"]) for row in picked[1:]] or [trim_quote(top["text"])]
    page["locator"] = top["locator"]
    page["source"] = {"verbatim": top["text"], "locator": top["locator"],
                      "bullets_from": [row["locator"] for row in picked[1:]]}
    return page


def _claim_sentence(sentence, locale):
    """A finding-shaped title: the sentence, not a label.

    Long sentences are cut at a clause boundary; the cut stays a prefix of the
    source so the evidence check can still call it exact.
    """
    text = trim_quote(sentence, 118 if locale == "zh" else 104)
    text = text.rstrip("。.;；,，")
    return text


def _subtitle(cons, blocks, locale):
    aud = cons.get("audience") or ""
    minutes = cons.get("minutes")
    if locale == "zh":
        base = "学术汇报"
        if aud:
            base += " · 面向%s" % aud
        if minutes:
            base += " · %d 分钟" % minutes
        return base
    base = "Academic talk"
    if aud:
        base += " · %s" % aud
    if minutes:
        base += " · %d min" % minutes
    return base


def _guess_title(blocks, scan):
    for block in blocks:
        if block.get("kind") == "heading" and (block.get("level") or 1) <= 1:
            return claims.strip_lead_in(block["text"])[:90]
    for block in blocks:
        text = (block.get("text") or "").strip()
        if len(text) > 20:
            return claims.claim_title(text, max_chars=80, max_words=12)
    return ""


def _seconds(minutes, count):
    usable = minutes * 60 - (60 if minutes >= 8 else 30)
    return round(usable / float(max(count, 1)), 1)


def _numbers_index(pages):
    """Every numeric token on every page, with the page it came from."""
    out = {}
    for page in pages:
        text = " ".join([page.get("claim") or ""] + list(page.get("bullets") or []))
        for token in re.findall(r"\d+(?:\.\d+)?\s*%|\d+(?:\.\d+)?\s*(?:fold|×|x\b)?", text):
            token = token.strip()
            if len(token) < 2:
                continue
            out.setdefault(token, []).append(page["index"])
    return out


def audit(plan):
    """Fail-closed checks on the plan itself, before any XML is written."""
    problems, warnings = [], []
    cons = plan["constraints"]
    slides = plan["slides"]
    if len(slides) != cons["slide_count"]:
        problems.append("slide count %d != fixed %d" % (len(slides), cons["slide_count"]))
    for page in slides:
        if not page.get("claim"):
            problems.append("slide %d has no claim" % page["index"])
        if page["role"] not in ("title", "section") and not page.get("bullets"):
            problems.append("slide %d has no body text" % page["index"])
        if not page.get("locator") and page["role"] not in ("limitation", "conclusion"):
            warnings.append("slide %d has no locator" % page["index"])
        if page.get("figure") and not page["figure"].get("locator"):
            warnings.append("slide %d figure has no locator" % page["index"])
    if not any(page["role"] == "limitation" for page in slides):
        problems.append("no limitation page")
    if not any(page["role"] == "conclusion" for page in slides):
        problems.append("no conclusion page")
    total = round(sum(page.get("seconds") or 0 for page in slides), 1)
    budget = cons["minutes"] * 60
    if abs(total - (budget - (60 if cons["minutes"] >= 8 else 30))) > 1.5:
        warnings.append("time allocation %.0fs does not match usable budget" % total)
    return {"ok": not problems, "problems": problems, "warnings": warnings,
            "seconds_total": total, "budget": budget}
