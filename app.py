import streamlit as st

from coach import llm
from coach.analysis import (analyse, build_quiz, evaluate, match_score, recommendations,
                            summary, to_learn)
from coach.documents import ats_cv, cv_docx, read_file, report_pdf

st.set_page_config(page_title="Skill Gap Coach", page_icon="🎯", layout="centered")
st.markdown("""<style>
.block-container {max-width: 820px; padding-top: 3.5rem;}
h1, .intro {text-align: center;}
.intro {color: #5b6272; font-size: 1.1rem; margin-bottom: 2rem;}
</style>""", unsafe_allow_html=True)

state = st.session_state
state.setdefault("step", "home")


def go(step):
    state.step = step
    st.rerun()


def restart():
    st.session_state.clear()
    st.rerun()


def home():
    st.title("🎯 Skill Gap Coach")
    st.markdown('<p class="intro">Compare your CV with a job, check your skills with a quick quiz, '
                'and get a learning plan and an ATS-friendly CV.</p>', unsafe_allow_html=True)
    left, right = st.columns(2)
    types = ["pdf", "docx", "txt"]
    cv_file = left.file_uploader("Your CV", type=types)
    jd_file = right.file_uploader("Job description", type=types)
    if not st.button("Analyse", type="primary", width="stretch", disabled=not (cv_file and jd_file)):
        return
    try:
        cv = read_file(cv_file.name, cv_file.getvalue())
        jd = read_file(jd_file.name, jd_file.getvalue())
    except Exception:  # damaged or password-protected files raise many different errors
        st.error("A file could not be opened. Try saving it again as PDF or DOCX.")
        return
    if len(cv) < 80 or len(jd) < 40:
        st.error("Not enough text found. Scanned images are not supported; use a text-based file.")
        return
    with st.spinner("Analysing…"):
        model = llm.chat_model()
        skills = analyse(cv, jd, model)
    if not skills:
        st.error("No skills were recognised in the job description. Use one that lists the required skills.")
        return
    state.update(cv=cv, skills=skills, model=model)
    go("confirm")


def confirm():
    st.title("Your skill match")
    have = [s["name"] for s in state.skills if s["in_cv"]]
    missing = [s["name"] for s in state.skills if not s["in_cv"]]
    left, right = st.columns(2)
    with left.container(border=True):
        st.subheader("On your CV")
        st.markdown("\n".join(f"- {n}" for n in have) or "None found")
    with right.container(border=True):
        st.subheader("Not on your CV")
        st.markdown("\n".join(f"- {n}" for n in missing) or "Nothing missing")
    claimed = []
    if missing:
        claimed = st.multiselect("Which missing skills do you already have? (up to 6)", missing,
                                 max_selections=6)
    if st.button("Start quiz", type="primary", width="stretch"):
        with st.spinner("Preparing your quiz…"):
            state.quiz = build_quiz(state.skills, claimed, state.model)
        state.claimed = claimed
        go("quiz" if state.quiz else "report")


def quiz():
    st.title("Quick quiz")
    with st.form("quiz_form"):
        answers = []
        for i, q in enumerate(state.quiz):
            st.caption(q["skill"] + (" · AI-written question" if q["generated"] else ""))
            st.markdown(f"**{i + 1}. {q['q']}**")
            answers.append(st.radio(q["q"], q["options"], index=None, key=f"q{i}",
                                    label_visibility="collapsed"))
        if st.form_submit_button("Submit", type="primary", width="stretch"):
            if None in answers:
                st.warning("Please answer every question.")
            else:
                state.answers = answers
                go("report")


def report():
    if "results" not in state:
        with st.spinner("Writing your report…"):
            state.results = evaluate(state.skills, state.claimed, state.quiz, state.get("answers", []))
            state.summary = summary(state.results, state.model)
            state.plan = [(r["name"], recommendations(r["name"])) for r in to_learn(state.results)]
    results = state.results
    before, after = match_score(results, False), match_score(results, True)

    st.title("Your report")
    left, right = st.columns(2)
    left.metric("Job match now", f"{before}%", border=True)
    right.metric("With verified skills", f"{after}%", f"+{after - before}%" if after > before else None,
                 border=True)
    st.write(state.summary)
    st.dataframe([{"Skill": r["name"], "Importance": r["importance"], "Quiz": r["score"],
                   "Status": r["status"]} for r in results], hide_index=True, width="stretch")
    st.download_button("Download report (PDF)",
                       report_pdf(results, before, after, state.summary, state.plan),
                       "skill_gap_report.pdf", "application/pdf")

    if state.plan:
        st.header("Where to learn")
        for name, rec in state.plan:
            with st.expander(name):
                if rec["related"]:
                    st.caption(f"Closest topic in library: {rec['related']}")
                st.write(rec["notes"])
                for r in rec["resources"]:
                    st.markdown(f"- [{r['title']}]({r['url']}) · {r['type']}")

    st.header("Your ATS-friendly CV")
    added = [r["name"] for r in results if r["status"] == "Verified, add to CV"]
    unverified = [r["name"] for r in results if r["status"] == "Unverified"]
    if unverified:
        added += st.multiselect("These could not be quizzed. Add only those you really have:", unverified)
    if state.get("cv_added") != added:
        with st.spinner("Building your CV…"):
            state.cv_text = ats_cv(state.cv, state.skills, added, state.model)
        state.cv_added = added
    text = st.text_area("Review and edit before downloading", state.cv_text, height=420)
    st.download_button("Download CV (DOCX)", cv_docx(text), "ATS_CV.docx",
                       "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       type="primary")
    st.divider()
    st.caption(f"Processed on this computer · {state.model or 'offline rules and library (no model running)'}")
    if st.button("Start over"):
        restart()


{"home": home, "confirm": confirm, "quiz": quiz, "report": report}[state.step]()
