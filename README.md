# Resume Matcher

Resume Matcher compares a job description with a candidate's evidence-based experience bullets using Google's Gemini API. It extracts the JD's skills and qualifications, judges each requirement against the candidate's resume evidence, and produces weighted match scores.

The project is intentionally lightweight and currently exposes its workflow through a Python script rather than a web or desktop interface.

## What It Does

1. Loads a candidate bullet bank from `data/bullet_bank.json`.
2. Reads every `.txt` job description in `data/jds/`.
3. Extracts required skills, preferred skills, fundamentals, responsibilities, and experience requirements with Gemini.
4. Matches each extracted requirement against the candidate bullets in three independent scoring runs.
5. Uses a median-style merge to reduce variation between runs.
6. Selects experience bullets within the configured layout, keeps non-slot sections fixed, and estimates resume coverage.
7. Prints overall and projected scores, evidence citations, missing requirements, weak matches, and interview fundamentals.

## Scoring

- **Strong:** Clear direct evidence from an experience bullet or the skills inventory.
- **Partial:** Related or indirect evidence, or a skill mentioned only in the skills inventory.
- **None:** No meaningful evidence found.

Required requirements carry twice the weight of preferred requirements. The weighted overall score is calculated from 0 to 100.

Each requirement in the output includes:

- Coverage level: `strong`, `partial`, or `none`
- Importance: `required` or `preferred`
- Supporting bullet IDs
- A short explanation

## Project Structure

```text
.
├── src/
│   ├── main.py       # Example entry point and result display
│   ├── extract.py    # Job-description extraction and JD cache
│   ├── bank.py       # Bullet-bank loader
│   ├── llm.py        # Gemini API and structured-output helpers
│   ├── models.py     # Pydantic data models
│   ├── scoring.py    # Evidence matching and score calculation
│   ├── selection.py  # Selects bullets for resume space and estimates coverage
│   └── config.py     # Environment configuration
├── data/
│   ├── bullet_bank.json
│   ├── jds/          # Local job descriptions, one UTF-8 text file per JD
│   └── cache/       # Cached extracted job descriptions
├── .env               # Local API configuration
└── .gitignore
```

## Prerequisites

- Python 3.10 or newer
- A Google Gemini API key

## Setup

Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the runtime dependencies:

```bash
python -m pip install --upgrade pip
python -m pip install google-genai pydantic pydantic-settings
```

Create a `.env` file in the repository root:

```dotenv
GEMINI_API_KEY=your-api-key

# Optional overrides
LLM_MODEL=gemini-3.6-flash
FALLBACK_MODEL=gemini-3.5-flash-lite
CHARS_PER_LINE=100
EXPERIENCE_LINE_BUDGET=15
```

`GEMINI_API_KEY` is required. The model names are optional and default to the values shown above.
Both defaults support free-tier usage; rate limits still depend on your project and can return 429 responses.
`CHARS_PER_LINE` and `EXPERIENCE_LINE_BUDGET` calibrate bullet layout for
your resume template. Set `CHARS_PER_LINE` to the character width of one
full-width bullet line and `EXPERIENCE_LINE_BUDGET` to the number of lines
your Experience section has available. Both values must be positive integers.

Do not commit `.env`. It is already excluded by `.gitignore`.

## Usage

Place one or more UTF-8 job description text files in `data/jds/`, then run:

```bash
python -m src.main
```

Run the command from the repository root so relative data paths resolve correctly.

To extract a resume into a draft bullet bank for review, run:

```bash
python ingest_resume.py path/to/resume.pdf
```

PDF, DOCX, TXT, and Markdown files are supported. The script writes
`data/bullet_bank.draft.json`; review it before using it as the candidate's
bullet bank.

Example output:

```text
Overall: 62.5  Required: 60.0  Preferred: 66.7

[strong ] (required) Java -> [b010]
           Clear Java and Spring Boot evidence is provided.

Missing: System Design
Weak (could be reworded): Cloud Architecture
```

## Data Files

### `data/bullet_bank.json`

Contains the candidate's self-declared skills and achievement bullets.

Each bullet should include:

```json
{
  "id": "b001",
  "company": "Example Company",
  "role": "Software Engineer",
  "project": "Project name",
  "text": "Describe the action, implementation, and measurable result.",
  "skills": ["Python", "REST APIs"],
  "metrics": ["30% faster"]
}
```

Bullet IDs must be unique. Only bullets and the `skills_inventory` entry are accepted as evidence citations.

### `data/jds/`

Contains the source job descriptions, one `.txt` file per job. The runner analyzes each file and labels its output by filename. This directory is excluded from Git. Extracted results are cached by job-description text hash in `data/cache/`.

Delete a cache JSON file when you want to force re-extraction of that exact JD.

## Development Notes

- Structured LLM responses are validated against Pydantic models.
- JD extraction is cached to avoid repeated Gemini calls for identical text.
- Matching runs three times with a fixed seed and temperature of `0.3`; the coverage decisions are merged deterministically.
- Gemini server errors are retried up to three times with exponential backoff before trying the configured fallback model.
- Invalid structured responses receive one additional validation/retry prompt.

Before changing matching behavior, verify:

- The same JD and bullet bank produce stable results.
- Invalid bullet IDs are rejected or removed from evidence.
- Required and preferred score weighting remains explicit.
- Pydantic validation errors remain visible rather than being silently ignored.
