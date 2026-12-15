# ResumeFit

ResumeFit compares a candidate's evidence-based experience with a job description (JD), estimates how well the evidence fits within a resume layout, and suggests safe wording improvements. It uses Anthropic's Claude API for JD extraction and evidence matching; layout selection and saved-variant selection are deterministic.

The main workflow is `resumefit.py`. It analyzes one JD, reports the match, selects candidate bullets, interactively collects additional experience context, suggests rewrites, and for TeX output uses compilation to fit the final resume to the requested page limit.

## Features

- Extracts required skills, preferred skills, fundamentals, responsibilities, and experience requirements from a JD.
- Judges each requirement as `strong`, `partial`, or `none`, with evidence bullet IDs and a short explanation.
- Runs three independent matching votes and merges their coverage decisions using the median level.
- Scores required requirements twice as heavily as preferred ones. Strong, partial, and none coverage count as 1, 0.5, and 0 respectively.
- Uses the experience line budget as a preselection limit; by default it is derived from eligible experience bullets. Other selectable sections are fixed on the resume; the Skills inventory is considered present regardless of bullet selection.
- For TeX output, compiles draft versions and adds or removes experience bullets according to actual page space. An overflowing candidate is skipped while lower-ranked candidates are tested, and the final file is written only after the requested page limit is verified.
- Reports the full-bank score and estimated score of the selected resume, along with missing, weak, and left-out requirements.
- Asks about additional context or work for each selected experience bullet. New notes are saved to the bullet bank, included in JD evidence matching, and can support a concise rewrite.
- Suggests constrained rewrites for selected bullets to improve grammar, clarity, or technical precision. Suggestions may only rephrase facts already in the bullet or saved user context, preserve original numbers and technology terms, and stay within that bullet's current line budget (at most three lines).
- Offers an interactive review for weak or missing requirements. You choose a likely bullet, record how you used the skill, and can request AI wording, enter your own wording, add the skill to the Skills inventory, or skip.
- Checks proposed and user-edited wording against the original bullet and your note. The checks flag wording too close to the original, unsupported technology-like terms and numbers, dropped original technology terms or numbers, missing confirmed skills, and variants over the line limit. AI proposals may be retried up to three times when a result is missing or fails checks. Review proposals yourself; automated checks cannot establish whether a claim is true. Nothing is saved as a variant until you approve it.
- Saves approved versions alongside the original bullet. For each later JD, plain code picks the version containing the most JD requirement terms (required terms count twice); ties prefer shorter text. Variants exceeding the bullet line limit are ignored.
- Keeps pending confirmations across runs if model wording could not be completed, and saves bank changes with a backup and atomic file replacement.
- Can create a reviewable draft bullet bank from a PDF, DOCX, TXT, or Markdown resume.

## Requirements and setup

- Python 3.10 or newer
- An Anthropic API key
- Tectonic or `pdflatex` to generate TeX resumes with verified page fit; LibreOffice for DOCX page measurement

Create and activate a virtual environment, then install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install anthropic pydantic pydantic-settings pypdf python-docx
```

Create a `.env` file in the repository root:

```dotenv
ANTHROPIC_API_KEY=your-api-key

# Optional model overrides
CLAUDE_MODEL=claude-haiku-5-5
CLAUDE_FALLBACK_MODEL=claude-sonnet-5-5
```

The model defaults are defined in `src/config.py`. Model availability and quotas depend on your Anthropic account; rate limits can still apply. Do not commit `.env` or your API key.

## Build a bullet bank

The safest way to create a bank is to generate a draft and review it:

```bash
python ingest_resume.py path/to/resume.pdf
```

PDF, DOCX, TXT, and Markdown files are supported. The extractor aims to copy bullet text rather than rewrite it, validates extracted text against the source, and reports items it rejected or may have missed. Email addresses and phone numbers are redacted before the resume is sent for extraction. DOCX tables are not read, and scanned PDFs need OCR before ingestion. Review `data/bullet_bank.draft.json`, then copy the approved content to `data/bullet_bank.json`.

Alternatively, if no bank exists, the main CLI can create one directly from a resume:

```bash
python resumefit.py --jd path/to/job-description.txt --resume path/to/resume.pdf
```

This writes `data/bullet_bank.json` immediately. Review it before relying on its contents.

The default profile is `data/profile.json`. Its `links` field accepts either URL strings (for example, `"https://github.com/example"`) or objects with `url` and an optional `label`. Labels for common sites such as LinkedIn and GitHub are filled in automatically; other links use their site domain. Set `"link_style": "url"` to show URL text instead of labels in TeX output.

Each bullet has a unique ID and retains its original text. A typical entry is:

```json
{
  "id": "b001",
  "section": "experience",
  "selectable": true,
  "company": "Example Company",
  "role": "Software Engineer",
  "project": "Project name",
  "text": "Describe the action, implementation, and measurable result.",
  "skills": ["Python", "REST APIs"],
  "metrics": ["30% faster"],
  "confirmations": [],
  "context_notes": [],
  "variants": []
}
```

`confirmations` records skills you have confirmed using and your notes about that work. `context_notes` stores additional work details entered during an interactive run. `variants` stores approved wording alternatives with their origin and date. These fields default to empty lists, so older bank files continue to load. Keep the bank truthful: only confirm work you could explain in an interview.

## Analyze a job description

Run the main workflow from the repository root:

```bash
python resumefit.py --jd path/to/job-description.txt
```

The JD can be PDF, DOCX, TXT, or Markdown. The default bank path is `data/bullet_bank.json`. The CLI options are:

```text
--jd      Job description file (required)
--resume  Resume file; used to build the bank only when it does not exist
--bank    Bullet-bank path (default: data/bullet_bank.json)
--lines   Optional experience-section preselection budget (default: automatic)
--cpl     Approximate characters per line (default: 100)
--format  Output format: tex or docx (default: tex)
--profile Profile JSON path (default: data/profile.json)
--out     Output path (default: output/resume_<job-title>.<format>)
--pages   Maximum output pages (default: 1)
--page    Paper size: A4 or LETTER (default: A4)
```

For example:

```bash
python resumefit.py --jd data/jds/backend-role.pdf --bank data/bullet_bank.json --lines 18 --cpl 100 --format tex
```

The report includes the full-bank fit, estimated fit of the initial selection, selected bullet text, suggested rewrites (including reasons a rewrite was left unchanged), missing and weak requirements, and advice for addressing gaps. Before rewriting, ResumeFit asks for additional context for each selected bullet, then re-runs JD matching and selection with the saved context. The model may use only the selected wording, saved confirmations, and your context notes. Each rewrite can synthesize the original and context into up to three lines; if a draft exceeds that limit, ResumeFit asks the model to compress it before offering it for approval. ResumeFit asks whether to save each changed rewrite as a variant and use it in the current resume. The interactive gap review then asks whether a non-strong requirement is represented by existing work. For AI wording, include what you did, how you did it, and any factual result in your notes; thin notes may not support a safe rewrite. You can:

- Choose a likely bullet (or list all selectable bullets).
- Add a note explaining how you used the skill.
- Request a checked AI proposal for later approval, write and validate your own version, add the skill to the Skills inventory only, or skip.
- Accept, edit, or reject an AI proposal. Approved wording is stored as a variant; the original is never overwritten.

Skills added to the inventory are treated as present in the Skills section, but do not count as demonstrated by an experience bullet. Pending notes are stored next to the bank in a `.pending.json` file so they can be revisited after a failed model call. Bank saves keep a `.bak` copy of the previous file.

After the review, ResumeFit writes a resume from the selected and fixed bullets. For TeX output, Tectonic (preferred) or `pdflatex` compiles draft versions while ResumeFit removes or adds experience bullets to fit the available page space. An overflowing candidate is skipped while lower-ranked candidates are tested. TeX output is written only after the page limit is verified; if no compiler is installed, compilation fails, or the fixed content cannot fit, ResumeFit stops without writing an unverified resume. DOCX output can be measured with LibreOffice.

## Scoring and selection

JD extraction is cached by the JD text. Matching asks the model to cite only IDs in the bank (or `skills` for the Skills inventory); unsupported IDs are removed. A skills-inventory-only match can be at most partial. If all three judging calls fail, the run stops with an error instead of presenting a fabricated score.

Before matching, each bullet is represented by its best eligible saved version for that JD. Variant selection uses exact term boundaries against extracted required and preferred skills. A required term is worth two hits and a preferred term one; the highest hit count wins, with shorter text breaking ties. Variants longer than the configured maximum of three lines are not considered.

Experience bullets compete for the preselection line budget. By default, sections outside the budget (such as projects or publications) remain fixed, while experience bullets are selected to maximize requirement coverage. Bullets over three lines are skipped for budgeted sections. For TeX output, the final compiled-page pass then adjusts experience bullets to fit the actual page limit; this pass requires Tectonic or `pdflatex`. The projected score estimates coverage from the text selected for the page, including fixed sections and the Skills inventory; it is not a guarantee of how an employer or ATS will score the resume.

## Data and privacy

- `data/bullet_bank.json` is your personal evidence bank and is excluded from Git.
- `data/bullet_bank.json.bak` is the previous bank created by a save.
- `data/bullet_bank.json.pending.json` stores confirmations awaiting wording decisions.
- `data/jds/` and `data/cache/` are local working data and are excluded from Git. JD extraction and valid structured LLM responses are cached to reduce repeat calls.
- JD text and resume bullet content used for extraction, matching, rewriting, or advice are sent to the configured Anthropic Claude API. The resume-ingestion step redacts email addresses and phone numbers, but does not anonymize other content. Review your data and API provider's terms before use.

## Other commands

The earlier batch runner remains available for analyzing every `.txt` file in `data/jds/` against the bank:

```bash
python -m src.main
```

Add `--compare` to that command to compare the selected original wording with the proposed rewritten wording. The batch runner does not use the interactive JD-specific variant workflow; use `resumefit.py` for that.

To send a generic connectivity check to Claude without resume data:

```bash
python check_llm.py
```

This makes a live API request and uses the configured API key.
