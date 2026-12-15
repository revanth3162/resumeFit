# ResumeFit

ResumeFit matches your experience to a job description (JD), helps tailor your resume, and checks whether the final document fits the requested page limit. Matching and wording suggestions use Anthropic's Claude API; selection and saved-variant ranking are deterministic.

## Setup

Requirements: Python 3.10+, an Anthropic API key, and Tectonic or `pdflatex` for verified TeX page fitting.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install anthropic pydantic pydantic-settings pypdf python-docx
```

Create `.env` in the repository root:

```dotenv
ANTHROPIC_API_KEY=your-api-key
```

Optional model overrides: `CLAUDE_MODEL` and `CLAUDE_FALLBACK_MODEL`. Never commit `.env`.

## Create your experience bank

Generate a draft from a PDF, DOCX, TXT, or Markdown resume:

```bash
python ingest_resume.py path/to/resume.pdf
```

Review `data/bullet_bank.draft.json`, then copy the approved content to `data/bullet_bank.json`. Alternatively, the main command can build a bank on its first run with `--resume`; review that bank before using it.

Your profile is `data/profile.json`. Links can be URL strings or objects with `url` and an optional `label`. Labels for common sites are generated automatically; use `"link_style": "url"` to show URL text in TeX.

## Run interactively

```bash
python resumefit.py --jd path/to/job-description.txt
```

Supported JD formats: PDF, DOCX, TXT, and Markdown. If needed, create the bank during the first run:

```bash
python resumefit.py --jd path/to/job-description.txt --resume path/to/resume.pdf
```

Common options:

| Option | Default | Purpose |
| --- | --- | --- |
| `--bank` | `data/bullet_bank.json` | Experience bank |
| `--profile` | `data/profile.json` | Contact details and resume sections |
| `--format` | `tex` | Output format: `tex` or `docx` |
| `--pages` | `1` | Maximum output pages |
| `--page` | `A4` | Paper size: `A4` or `LETTER` |
| `--lines` | automatic | Experience preselection budget |
| `--cpl` | `100` | Approximate characters per line |
| `--out` | JD-specific path in `output/` | Output file path |

ResumeFit compares JD requirements with your evidence, selects relevant bullets, asks for additional context, and offers checked rewrites for approval. Good notes explain what you did, how you did it, and any factual result. AI wording may be retried up to three times when a proposal is missing or fails checks. Original bullets are preserved; approved wording is saved as a variant.

The experience line budget is only a preselection estimate. For TeX output, ResumeFit compiles draft resumes and adjusts experience bullets to fit the actual page limit. It writes the final TeX only after page fit is verified. Install Tectonic or `pdflatex`; if compilation fails or fixed content cannot fit, the run stops without writing an unverified resume. DOCX page measurement requires LibreOffice.

## Other commands

Run the batch matcher on `.txt` files in `data/jds/`:

```bash
python -m src.main
```

Check API connectivity without sending resume data:

```bash
python check_llm.py
```

Run workflow tests:

```bash
python3 -m unittest discover -s tests -p 'test_resume_workflow.py'
```

## Data and privacy

`data/bullet_bank.json` contains your experience, notes, confirmations, and approved variants. JD and resume content sent for extraction, matching, or rewriting goes to Anthropic. Resume ingestion redacts email addresses and phone numbers, but does not anonymize other content. Review your provider's terms before use. Local banks, JDs, and caches are excluded from Git.
