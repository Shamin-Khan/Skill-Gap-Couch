# Skill Gap Coach

Upload a CV and a job description, take a short quiz, get a gap report, learning sources and an
ATS-friendly CV. Everything is processed on your computer.

## Setup (once, with internet)
1. Install Python 3.10 or newer (on Windows tick "Add python.exe to PATH").
2. Install Ollama from https://ollama.com (a recent version).
3. Windows: double-click `setup.bat`. macOS/Linux: `sh setup.sh`.
   This downloads the packages and the model (several GB).

## Run (offline)
Make sure Ollama is running, then double-click `run.bat` (or `sh run.sh`).
The app opens at http://localhost:8501. Try the two files in `samples/`.

The line at the bottom of the report names the model used. If Ollama is not running, the app still
works using its built-in rules and question bank.

Low on RAM (8 GB or less, or slow)? Use `ollama pull qwen3.5:2b` and set `SGC_MODEL=qwen3.5:2b`.

## Before showing your professor
Turn Wi-Fi off and do one full run with the sample files.

## How it works (for your viva)
| Step | Method |
|---|---|
| Read CV and job | pypdf / python-docx |
| Find skills | Keyword matching against the library, plus the SLM for skills the library lacks (kept only if the words appear in the job text) |
| RAG | Retrieves library entries with BM25, combined with local embeddings (nomic-embed-text). The entries supply learning advice and ground the SLM's quiz questions |
| Quiz | 3 questions per missing skill you claim; 2 of 3 correct verifies it. 1 question for skills on your CV |
| Match score | Required skills weigh 1, preferred skills 0.5 |
| New CV | Original content in standard ATS headings. Only verified skills are added (or ones you explicitly confirm when no quiz is possible). The SLM summary is discarded if it adds new skills or numbers |

Files: `app.py` (screens), `coach/` (logic), `data/skills.json` (library: edit to add skills).

## Limits
- English, text-based files only (no scanned images).
- Opening the learning links needs internet; the advice and report work offline.
- A short quiz is a quick check, not proof of expertise.
- Review the new CV before sending it, especially if your original had columns or a complex layout.
