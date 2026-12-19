"""Read CVs and job descriptions; write the ATS CV and the report."""
import io
import re
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import llm
from .analysis import PATTERNS, find_skills, mentions

SECTIONS = {
    "PROFESSIONAL SUMMARY": "summary|professional summary|profile|objective|career objective|about me",
    "SKILLS": "skills|technical skills|core skills|key skills|core competencies|skills and tools",
    "WORK EXPERIENCE": "experience|work experience|professional experience|employment|employment history|internships?|work history",
    "PROJECTS": "projects|academic projects|personal projects|key projects",
    "EDUCATION": "education|academic background|qualifications|academic qualifications",
    "CERTIFICATIONS": "certifications?|certificates|courses|training",
    "ACHIEVEMENTS": "achievements|awards|honou?rs|activities|extracurricular activities",
    "LANGUAGES": "languages",
    "ADDITIONAL INFORMATION": "interests|hobbies|volunteering|references|additional information",
}


def read_file(name, data):
    ext = name.rsplit(".", 1)[-1].lower()
    if ext == "pdf":
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    elif ext == "docx":
        doc = Document(io.BytesIO(data))
        lines = [p.text for p in doc.paragraphs]
        # Many CV templates keep content inside tables or the page header.
        for section in doc.sections:
            lines = [p.text for p in section.header.paragraphs if p.text.strip()] + lines
        for table in doc.tables:
            for row in table.rows:
                seen = []
                for cell in row.cells:
                    if cell.text not in seen:
                        seen.append(cell.text)
                lines += seen
        text = "\n".join(lines)
    else:
        text = data.decode("utf-8", errors="ignore")
    return text.strip()


def split_cv(text):
    header, sections, current = [], {}, None
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line:
            continue
        key = line.strip(" :-|•").lower().replace("&", "and")
        found = next((title for title, names in SECTIONS.items() if re.fullmatch(names, key)), None)
        if found:
            current = found
            sections.setdefault(current, [])
        elif current:
            sections[current].append(line)
        else:
            header.append(line)
    return header, sections


def _new_summary(model, cv, sections, skills):
    """SLM summary, rejected if it adds a skill or a number the candidate never gave."""
    out = llm.ask_json(model, "Write a 2-3 sentence CV professional summary without using 'I'. Use only facts from "
                       f"this CV. You may mention these skills: {', '.join(skills)}. No numbers or claims that are "
                       f"not in the CV.\n\nCV:\n{cv[:5000]}",
                       {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})
    text = str((out or {}).get("text", "")).strip()
    invented_skill = any(s not in skills and mentions(s, text) and not mentions(s, cv) for s in PATTERNS)
    invented_number = any(n not in cv for n in re.findall(r"\d+", text))
    return "" if invented_skill or invented_number else text


GENERIC = {"Cloud (AWS/Azure/GCP)": "Cloud Computing", "Django/Flask": "Python Web Frameworks",
           "Teamwork & Leadership": "Teamwork"}


def _label(skill, cv):
    """Name a skill the way the candidate's own CV supports it, never wider."""
    words = {}
    for pattern in PATTERNS.get(skill, []):
        for match in pattern.finditer(cv):
            word = match.group(0)
            words.setdefault(word.lower(), word[0].upper() + word[1:])
    if not words:  # verified by quiz (or confirmed) but not written in the CV
        return GENERIC.get(skill, skill)
    if any(mark in skill for mark in "&/("):  # grouped entry: list only what is there
        return ", ".join(words.values())
    if skill.lower() in words:
        return skill
    return f"{skill} ({', '.join(words.values())})"


def ats_cv(cv, jd_skills, added, model=None):
    """Return the new CV as editable text. `added` holds skills the user confirmed."""
    header, sections = split_cv(cv)
    relevant = [s["name"] for s in jd_skills if s["in_cv"] or s["name"] in added]
    everything = list(dict.fromkeys(relevant + find_skills(cv) + added))
    labels = {name: _label(name, cv) for name in everything}
    relevant = [labels[name] for name in relevant]
    extra = [labels[name] for name in added if labels[name] not in relevant]
    everything = list(labels.values())
    summary = _new_summary(model, cv, sections, everything)
    if summary:
        sections["PROFESSIONAL SUMMARY"] = [summary]
    original = sections.get("SKILLS", [])
    first = [f"Key skills for this role: {', '.join(relevant)}"] if relevant else []
    if extra:
        first.append(f"Also: {', '.join(extra)}")
    sections["SKILLS"] = first + original

    lines = list(header)
    for title in SECTIONS:
        if sections.get(title):
            lines += ["", title, *sections[title]]
    return "\n".join(lines).strip()


def _cv_blocks(text):
    name_done = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if not name_done:
            name_done = True
            yield "name", line
        elif line in SECTIONS:
            yield "heading", line
        elif re.match(r"^[•●▪‣\-–*]\s*", line):
            yield "bullet", re.sub(r"^[•●▪‣\-–*]\s*", "", line)
        else:
            yield "text", line


def cv_docx(text):
    """Single column, standard headings, no tables or graphics: easy for ATS to parse."""
    doc = Document()
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Inches(0.8)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    for kind, line in _cv_blocks(re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)):
        if kind == "name":
            doc.add_heading(line, 0)
        elif kind == "heading":
            doc.add_heading(line, 1)
        else:
            doc.add_paragraph(line, style="List Bullet" if kind == "bullet" else "Normal")
    for style in ("Title", "Heading 1"):
        doc.styles[style].font.name = "Calibri"
        doc.styles[style].font.color.rgb = RGBColor(0, 0, 0)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _safe(text):
    # The built-in PDF fonts cover Western European characters only.
    swaps = {"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "●": "•", "▪": "•"}
    for old, new in swaps.items():
        text = text.replace(old, new)
    return escape(text.encode("cp1252", "replace").decode("cp1252"))


def report_pdf(results, before, after, summary, plan):
    styles = getSampleStyleSheet()
    cell = styles["BodyText"]
    story = [Paragraph("Skill Gap Analysis Report", styles["Title"]),
             Paragraph(f"Job match: <b>{before}%</b> now, <b>{after}%</b> with verified skills added", cell),
             Spacer(1, 8), Paragraph(_safe(summary), cell), Spacer(1, 12)]
    rows = [["Skill", "Importance", "Quiz", "Status"]]
    rows += [[Paragraph(_safe(r["name"]), cell), r["importance"], r["score"], r["status"]] for r in results]
    table = Table(rows, colWidths=[170, 80, 45, 140], repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.lightgrey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EBFF")),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(table)
    if plan:
        story += [Spacer(1, 12), Paragraph("Learning plan", styles["Heading2"])]
    for name, rec in plan:
        story += [Paragraph(_safe(name), styles["Heading3"]), Paragraph(_safe(rec["notes"]), cell)]
        for r in rec["resources"]:
            story.append(Paragraph(f'• <a href="{escape(r["url"])}" color="blue">{_safe(r["title"])}</a> '
                                   f'({_safe(r["type"])}) - {_safe(r["url"])}', cell))
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=A4, title="Skill Gap Report").build(story)
    return out.getvalue()
