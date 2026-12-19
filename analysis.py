"""Skill extraction, gap analysis, quiz building and scoring."""
import random
import re

from . import llm
from .rag import BY_NAME, KB, retrieve

PASS_MARK = 2 / 3
OPTIONAL = re.compile(r"nice[- ]to[- ]have|preferred|bonus|good to have|is a plus|an advantage|desirable", re.I)
HEADING = re.compile(r"^\W*(requirements|required|must[- ]have|responsibilities|qualifications|what you)", re.I)


def _pattern(alias, case_sensitive):
    body = re.escape(alias).replace(r"\ ", r"[\s-]+")
    pattern = rf"(?<![A-Za-z0-9+#]){body}(?![A-Za-z0-9+#])"
    if alias == "Excel":  # not the verb in "Excel at teamwork"
        pattern += r"(?!\s+(?:at|in)\b)"
    return re.compile(pattern, 0 if case_sensitive else re.I)


PATTERNS = {s["name"]: [_pattern(a, s["case_sensitive"]) for a in s["aliases"]] for s in KB}


def mentions(skill, text):
    patterns = PATTERNS.get(skill) or [_pattern(skill, False)]
    return any(p.search(text) for p in patterns)


def find_skills(text):
    return [name for name in PATTERNS if mentions(name, text)]


def _extra_skills(model, jd):
    """Ask the SLM for skills the library does not know; keep only words really in the JD."""
    schema = {"type": "object", "properties": {"skills": {"type": "array", "items": {"type": "string"}}},
              "required": ["skills"]}
    out = llm.ask_json(model, "List the concrete professional skills and tools this job description asks for. "
                       "Copy each one exactly as written, 1-3 words each, at most 12.\n\n" + jd[:5000], schema)
    extra = []
    for item in (out or {}).get("skills", []):
        item = str(item).strip(" .,;:-")
        if not (2 <= len(item) <= 40) or len(item.split()) > 4 or not mentions(item, jd):
            continue
        if find_skills(item) or item.lower() in [e.lower() for e in extra]:
            continue
        extra.append(item)
    return extra[:6]


def _importance(skill, jd):
    """'Preferred' only if every mention sits in a nice-to-have line or block."""
    optional_block, seen = False, []
    for line in jd.splitlines():
        if OPTIONAL.search(line) and len(line.split()) <= 7:
            optional_block = True
        elif HEADING.search(line) and len(line.split()) <= 7:
            optional_block = False
        if mentions(skill, line):
            seen.append(optional_block or bool(OPTIONAL.search(line)))
    return "Preferred" if seen and all(seen) else "Required"


def analyse(cv, jd, model=None):
    wanted = find_skills(jd) + _extra_skills(model, jd)
    skills = [{"name": n, "importance": _importance(n, jd), "in_cv": mentions(n, cv)} for n in wanted]
    skills.sort(key=lambda s: s["importance"] != "Required")
    return skills


def _generated_questions(model, skill):
    context = " ".join(e["notes"] for e in retrieve(skill))
    schema = {"type": "object", "required": ["questions"], "properties": {"questions": {
        "type": "array", "items": {"type": "object", "required": ["q", "answer", "wrong"], "properties": {
            "q": {"type": "string"}, "answer": {"type": "string"},
            "wrong": {"type": "array", "items": {"type": "string"}}}}}}}
    out = llm.ask_json(model, f"Write 3 practical multiple-choice questions testing the skill '{skill}'. "
                       "Each has one correct 'answer' and exactly 3 'wrong' options, all short and different."
                       + (f"\nReference notes: {context}" if context else ""), schema)
    good = []
    for q in (out or {}).get("questions", []):
        try:
            options = [str(q["answer"]).strip(), *[str(w).strip() for w in q["wrong"][:3]]]
            if q["q"] and all(options) and len({o.lower() for o in options}) == 4:
                good.append({"q": str(q["q"]), "answer": options[0], "wrong": options[1:]})
        except (KeyError, TypeError):
            continue
    return good[:3]


def build_quiz(skills, claimed, model=None, seed=None):
    """3 questions per claimed missing skill, 1 per skill already on the CV (max 5)."""
    rng = random.Random(seed)
    plan = [(name, 3) for name in claimed]
    plan += [(s["name"], 1) for s in skills if s["in_cv"]][:5]
    quiz = []
    for name, count in plan:
        bank = BY_NAME.get(name, {}).get("questions") or _generated_questions(model, name)
        for q in rng.sample(bank, min(count, len(bank))):
            options = [q["answer"], *q["wrong"]]
            rng.shuffle(options)
            quiz.append({"skill": name, "q": q["q"], "options": options, "answer": q["answer"],
                         "generated": name not in BY_NAME})
    return quiz


def evaluate(skills, claimed, quiz, answers):
    results = []
    for s in skills:
        asked = [(q, a) for q, a in zip(quiz, answers) if q["skill"] == s["name"]]
        right = sum(a == q["answer"] for q, a in asked)
        ratio = right / len(asked) if asked else None
        passed = ratio is not None and ratio >= PASS_MARK
        if s["in_cv"]:
            status = "On CV" if ratio is None else ("Strong" if passed else "On CV, revise")
        elif s["name"] in claimed:
            status = "Unverified" if ratio is None else ("Verified, add to CV" if passed else "Needs practice")
        else:
            status = "Missing"
        results.append({**s, "status": status, "score": f"{right}/{len(asked)}" if asked else "-"})
    return results


def match_score(results, include_verified):
    weight = lambda r: 1.0 if r["importance"] == "Required" else 0.5
    have = [r for r in results if r["in_cv"] or (include_verified and r["status"] == "Verified, add to CV")]
    total = sum(map(weight, results))
    return round(100 * sum(map(weight, have)) / total) if total else 0


def to_learn(results):
    return [r for r in results if r["status"] in ("Missing", "Needs practice", "On CV, revise", "Unverified")]


def recommendations(skill):
    entries = retrieve(skill, k=1)
    if not entries:
        return {"notes": "Not in the offline library. Start with the official documentation, "
                         "then build one small project that uses it.", "resources": [], "related": None}
    e = entries[0]
    return {"notes": e["notes"], "resources": e["resources"],
            "related": None if e["name"] == skill else e["name"]}


def summary(results, model=None):
    strong = [r["name"] for r in results if r["status"] in ("Strong", "On CV", "Verified, add to CV")]
    gaps = [r["name"] for r in to_learn(results)]
    out = llm.ask_json(model, "You are a career coach. In 3 short sentences, speak to the candidate as 'you'. "
                       f"Strengths: {', '.join(strong) or 'none yet'}. Skills to work on: {', '.join(gaps) or 'none'}. "
                       "Do not invent any other facts.",
                       {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})
    if out and str(out.get("text", "")).strip():
        return str(out["text"]).strip()
    text = f"Your strengths for this role: {', '.join(strong)}. " if strong else ""
    if gaps:
        return text + f"Focus next on {', '.join(gaps[:3])}."
    return text + "No major skill gaps were found."
