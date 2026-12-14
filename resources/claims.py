"""Turn the paper's prose into the four things a talk is built from.

A paper is continuous and a deck is discrete, so the conversion is not
"split paragraphs into lines": it is deciding which sentences carry the
argument.  This module scores each sentence against the cues that mark the
problem, the approach, the evidence and the limits, and keeps the sentence
itself as the unit of evidence -- every bullet on every slide can be traced to
exactly one of these sentences, with its locator.

Nothing here paraphrases a result.  A slide title may drop a lead-in ("We found
that") because a page claim is a claim, but the numbers, units, comparisons and
hedges are carried through verbatim, and the original sentence is stored beside
them so a reviewer can see what was kept and what was trimmed.
"""

import re

ABBREV = ("et al", "e.g", "i.e", "vs", "approx", "fig", "figs", "ref", "no",
          "dr", "prof", "eq", "ca", "resp", "suppl", "tab", "sec")

# Chinese sentences end without a following space, so the split cannot require
# whitespace after the terminator.  Latin punctuation still does: "Fig. 2" and
# "p = 0.01" must not become two sentences.
SPLIT = re.compile(r"(?<=[。！？；])\s*|(?<=[\.!?;])\s+|\n+")

QUESTION_CUES = ("we asked", "we ask", "remains unknown", "remains unclear",
                 "it is unknown", "unclear whether", "poorly understood",
                 "not known whether", "open question", "whether ", "challenge",
                 "we sought", "we aimed", "aim of this study", "hypothesis",
                 "问题", "未知", "尚不清楚", "是否存在", "本研究旨在",
                 "本研究评估", "本研究考察", "本研究探讨", "旨在", "预测价值")
APPROACH_CUES = ("we used", "we use", "we developed", "we performed", "we generated",
                 "we established", "we combined", "we applied", "we measured",
                 "we cultured", "we treated", "mice were", "cells were",
                 "samples were", "animals were", "was performed", "were performed",
                 "was defined as", "were defined as", "采用", "构建", "我们使用", "通过")
RESULT_CUES = ("we found", "we show", "we observed", "we demonstrate", "showed",
               "increased", "decreased", "reduced", "elevated", "lowered",
               "was associated", "were associated", "correlated", "compared with",
               "compared to", "fold", "significant", "no difference", "resulted in",
               "发现", "增加", "降低", "升高", "相关", "相比")
LIMIT_CUES = ("limitation", "limitations", "cannot", "could not", "does not",
              "do not", "did not", "remains to be", "future studies", "further work",
              "not examined", "not tested", "should be interpreted", "caveat",
              "局限", "不能", "未检验", "有待", "不足")
CONCLUDE_CUES = ("we conclude", "in conclusion", "together", "these results suggest",
                 "our results suggest", "in summary", "taken together", "we propose",
                 "conclusion", "综上", "结论", "因此", "不替代", "可作为", "提示")

# A signpost announces structure without saying anything: it is never a claim.
SIGNPOST = re.compile(
    r"^\s*(?:this (?:study|paper|work|report) (?:has|had|suffers)|here (?:we|i)|"
    r"in this (?:study|paper|review)|the (?:following|remaining) (?:sections?|part)|"
    r"we next|next, we|in summary, we|本研究存在局限|本文存在局限|"
    r"本节|如下所述)\b", re.I)

# Ordered strongest-first: the first rule that fires decides the role, and the
# cue score only ranks sentences inside that role.  A cascade beats a raw argmax
# because "We did not test whether X" mentions both a limit and a question and is
# a limit.
CASCADE = (
    ("limitation", ("we did not", "did not test", "not examined", "not tested",
                    "untested", "remains to be", "limited to", "only tested",
                    "limitations", "limitation", "cannot", "could not",
                    "should be interpreted", "caveat", "未检验", "局限",
                    "不能证明", "无法证明", "不能确定", "需谨慎", "须谨慎",
                    "外推", "偏短", "观察性", "仅能")),
    ("conclusion", ("we conclude", "in conclusion", "together, these findings",
                    "these results suggest", "our results suggest", "taken together",
                    "in summary", "our results show", "our data show",
                    "our findings show", "我们得出结论", "这些结果表明", "综上", "结论")),
    ("question", ("we asked", "we ask", "open question", "unanswered",
                  "remains unclear", "remains unknown", "is unknown",
                  "unclear whether", "we sought", "we aimed",
                  "has not been tested", "本研究旨在", "是否存在")),
    ("approach", ("we used", "we developed", "we performed", "we generated",
                  "we established", "we measured", "we prepared", "we synthesized",
                  "we synthesised", "we fabricated", "we deposited", "we characterized",
                  "we characterised", "was prepared", "were prepared",
                  "mice were", "cells were",
                  "animals were", "was performed", "were performed", "采用", "构建",
                  "我们使用", "我们采用", "我们制备", "我们对", "进行")),
)

NUMBER = re.compile(
    r"(?<![\w.])(-?\d+(?:[.,]\d+)?)\s*"
    r"(fold|%|percent|per cent|倍|个百分点|"
    r"(?:n|N)\s*=|p\s*[<>=]\s*\d|"
    r"(?:µ|μ|u)?(?:m|g|L|M|mol|s|h|d|min|sec|nm|mm|cm|kg|mg|ng|pg|mL|µL|μL|°C|K)\b|"
    r"[A-Za-zµμ]{1,4}/[A-Za-zµμ]{1,4})?")

LEAD_IN = re.compile(
    r"^(?:(?:and|but|so|however|moreover|furthermore|therefore|thus|in addition|"
    r"importantly|notably|interestingly|consistent with this|similarly|"
    r"together|overall|collectively)[\s,，:：]+)*"
    r"(?:(?:these|our|the present|this study's|our own)\s+"
    r"(?:findings|results|data|observations|experiments|measurements)\s+"
    r"(?:suggest|suggests|suggested|show|shows|showed|indicate|indicates|"
    r"indicated|demonstrate|demonstrates|demonstrated|reveal|revealed|provide|provided)\s+"
    r"that[\s,，:：]*)?"
    r"(?:(?:we|here we|we here)\s+(?:found|find|show|showed|observe|observed|"
    r"demonstrate|demonstrated|report|reported|conclude|concluded|propose|proposed)\s+"
    r"that[\s,，:：]*)?" 
    r"(?:(?:these|our)\s+(?:findings|results|data)\s+(?:suggest|suggested|show|showed)"
    r"[\s,，:：]*)?"
    r"(?:(?:this|it)\s+(?:shows|suggests|indicates|demonstrates)\s+that[\s,，:：]*)?"
    r"(?:(?:结果表明|研究发现|我们发现|这表明|由此可见)[\s,，:：]*)?", re.I)


def sentences(text):
    """Sentence-ish units, with abbreviations and decimals protected."""
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    if not flat:
        return []
    protected = flat
    for index, abbr in enumerate(ABBREV):
        protected = re.sub(r"\b%s\." % re.escape(abbr), "«%d»." % index, protected,
                           flags=re.I)
    protected = re.sub(r"(\d)\.(\d)", r"\1«dec»\2", protected)
    parts = [p for p in SPLIT.split(protected) if p and p.strip()]
    out = []
    for part in parts:
        restored = part
        for index, abbr in enumerate(ABBREV):
            restored = restored.replace("«%d»." % index, abbr + ".")
        restored = restored.replace("«dec»", ".")
        restored = restored.strip(" \t-—")
        if len(restored) >= 18:
            out.append(restored)
    return out


def score(sentence):
    low = sentence.lower()
    hits = {}
    for role, cues in (("question", QUESTION_CUES), ("approach", APPROACH_CUES),
                       ("result", RESULT_CUES), ("limitation", LIMIT_CUES),
                       ("conclusion", CONCLUDE_CUES)):
        weight = sum(1.0 for cue in cues if cue in low)
        if weight:
            hits[role] = weight
    if NUMBER.search(sentence):
        hits["result"] = hits.get("result", 0) + 1.5
    if re.search(r"\d", sentence) and (r"p\s*[<>=]" in low or "%" in low):
        hits["result"] = hits.get("result", 0) + 0.8
    return hits


def is_signpost(sentence):
    return bool(SIGNPOST.match(sentence or ""))


COMPARATIVE = ("increased", "decreased", "reduced", "elevated", "lowered", "fold",
               "percent", "%", "higher", "lower", "compared with", "compared to",
               "associated", "correlated", "no difference", "showed", "reached",
               "rescued", "增加", "减少", "增多", "降低", "升高", "下降", "增大",
               "缩短", "倍", "相比", "达到", "表明", "提示", "抑制", "促进")


def primary_role(sentence):
    """Role by cascade, then by cue score; empty when the sentence is filler."""
    low = (sentence or "").lower()
    if is_signpost(sentence):
        return "", 0.0
    for role, cues in CASCADE:
        for cue in cues:
            if cue in low:
                return role, 2.5
    hits = score(sentence)
    if not hits:
        return "", 0.0
    cue_weight = sum(1.0 for cue in RESULT_CUES if cue in low)
    # A sentence is not a finding just because it contains a number.  "The 8 week
    # follow-up may be too short" carries a number and no comparison: it is a
    # caveat, and putting it on an evidence page would dress a limitation as
    # data.
    if cue_weight == 0 and not any(token in low for token in COMPARATIVE):
        hits.pop("result", None)
    if not hits:
        return "", 0.0
    role, weight = max(hits.items(), key=lambda kv: kv[1])
    if weight < 1.4:
        return "", 0.0
    return role, weight


def numbers_in(sentence):
    """Every measured quantity in the sentence, with its unit as written."""
    out = []
    for match in NUMBER.finditer(sentence or ""):
        value = match.group(1)
        unit = (match.group(2) or "").strip()
        if len(value.replace("-", "").replace(".", "").replace(",", "")) > 6:
            continue
        out.append({"value": value, "unit": unit,
                    "text": re.sub(r"\s+", " ", match.group(0)).strip()})
    return out


def strip_lead_in(sentence):
    return LEAD_IN.sub("", sentence or "").strip() or (sentence or "").strip()


def claim_title(sentence, max_chars=72, max_words=13):
    """A page claim: the assertion, without the reporting clause.

    If the result does not fit a title it is cut at a clause boundary -- never
    mid-phrase, and never with a number removed, because a title that keeps the
    verb and drops the number would misstate the finding.
    """
    text = strip_lead_in(sentence)
    text = re.sub(r"\s*\((?:Fig(?:ure)?|Table)\.?\s*[^)]*\)", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip(" .;,")
    if not text:
        return ""
    if len(text) <= max_chars and len(text.split()) <= max_words:
        return _tidy(text)
    whole = text
    clauses = re.split(r"\s*(?:,|;|，|；|\bbut\b|\bwhereas\b|\bwhile\b|\bwhich\b|\band that\b)\s*", text)
    cut = clauses[0]
    if len(cut) < 24 and len(clauses) > 1:
        cut = clauses[0] + ", " + clauses[1]
    if len(cut) > max_chars:
        words = cut.split()
        cut = " ".join(words[:max_words])
    # a title that ends in "in" or "of" is not a title: drop the trailing
    # function words left by the cut
    words = cut.split()
    while words and words[-1].lower().strip(",;:") in (
            "in", "of", "to", "for", "with", "by", "on", "at", "and", "or", "that",
            "the", "a", "an", "from", "as", "which", "while", "but", "than",
            "cured", "printed", "measured", "prepared", "tested", "used", "shown"):
        words.pop()
    tidied = _tidy(" ".join(words).strip(" .;,"))
    # a claim cut out of a longer sentence says so; otherwise "… and cured"
    # reads as a statement the paper never made
    if tidied and not tidied.endswith("…") and len(_title_key_free(whole)) > len(_title_key_free(tidied)):
        tidied += "…"
    return tidied


def _title_key_free(text):
    return re.sub(r"\s+", "", str(text or ""))


def _tidy(text):
    """A claim title starts with a capital; the sentence it came from did, and
    the only thing removed was the reporting clause in front of it."""
    if text[:1].islower() and not text.startswith("**"):
        return text[:1].upper() + text[1:]
    return text


def keyword_emphasis(title, numbers):
    """Mark the measured quantity in a title for emphasis.

    Purely typographic: the text is unchanged, only wrapped in `**` so the
    renderer can bold it.  Emphasising the number is what makes a claim title
    readable from the back of a room -- but bolding a bare "0" or a "7" that
    means "day 7" is noise, so only quantities that carry a unit, a decimal, or
    a magnitude worth pointing at are marked.
    """
    marked = title
    for item in numbers:
        token = item["text"]
        if not token or "**" in marked:
            continue
        unit = item.get("unit") or ""
        value = item.get("value") or ""
        interesting = bool(unit) or ("." in value) or (value.lstrip("-").isdigit()
                                                       and len(value) >= 2)
        if not interesting:
            continue
        if token in marked:
            marked = marked.replace(token, "**%s**" % token, 1)
            break
    return marked


def pick(sentences_pool, role, limit=1, min_score=0.0):
    """Sentences that best serve a role, in document order."""
    scored = []
    for index, sentence in enumerate(sentences_pool):
        hits = score(sentence)
        weight = hits.get(role, 0.0)
        if weight <= min_score:
            continue
        scored.append((weight, index, sentence))
    scored.sort(key=lambda item: (-item[0], item[1]))
    chosen = sorted(scored[:limit], key=lambda item: item[1])
    return [{"text": item[2], "score": item[0], "index": item[1]} for item in chosen]


def section_of_keyword(blocks, keywords):
    for block in blocks:
        section = (block.get("section") or "").lower()
        if any(key in section for key in keywords):
            return block.get("section")
    return ""
