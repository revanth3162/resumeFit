import argparse
import re
import sys
from pathlib import Path

from src.bank import load_bank, save_bank
from src.confirm import review_gaps
from src.document import build_fit, verify_text
from src.extract import extract_jd
from src.ingest import ingest_resume
from src.latex import build_fit_tex
from src.parse import read_resume_text
from src.profile import load_profile
from src.rewrite import advise_gaps, rewrite_selection
from src.scoring import match
from src.selection import Layout, select_bullets
from src.versions import effective_bank


def report(jd, result, sel, rewrites, advice, left_out):
    print(f"\n=== {jd.title} ===")
    print(
        f"Fit with your full bank: {result.score} "
        f"(required {result.required_score}, preferred {result.preferred_score})"
    )
    print(f"Fit of the selected one-page resume: {sel.projected_score}")
    print("\nSELECTED BULLETS")
    for i, bullet in enumerate(sel.chosen, 1):
        print(f"{i}. [{bullet.id}] {bullet.text}")
    print("\nSUGGESTED REWRITES")
    shown = [rewrite for rewrite in rewrites if rewrite.changed]
    for rewrite in shown:
        print(
            f"[{rewrite.id}]\n  before: {rewrite.original}\n"
            f"  after:  {rewrite.rewritten}"
        )
    if not shown:
        print("  none")
    print("\nMISSING:", result.missing)
    print("WEAK (evidence exists, wording could be stronger):", result.weak)
    print("\nWHAT TO DO ABOUT THE GAPS")
    for item in advice:
        print(f"- {item.requirement} [{item.action}]: {item.suggestion}")
    if left_out:
        print("\nIn your bank but did not fit on the page:", left_out)


def make_resume(a, jd, bank, layout, sel, rewrites) -> None:
    profile = load_profile(a.profile)
    eff = effective_bank(bank, jd, a.cpl, layout.max_lines_per_bullet)
    by_id = {bullet.id: bullet for bullet in eff.bullets}
    fixed = set(sel.fixed_ids)
    ids = [chosen.id for chosen in sel.chosen] + [
        bullet.id for bullet in eff.bullets if bullet.id in fixed
    ]
    bullets = [by_id[bullet_id] for bullet_id in ids]
    gains = {chosen.id: chosen.gain for chosen in sel.chosen}
    jd_terms = [*jd.required_skills, *jd.preferred_skills]
    slug = re.sub(r"[^a-z0-9]+", "-", jd.title.lower()).strip("-")[:40] or "resume"

    # Rewrite suggestions are review-only; only saved variants are rendered.
    if a.format == "docx":
        out = a.out or f"output/resume_{slug}.docx"
        pages, dropped, final = build_fit(
            profile,
            bullets,
            eff,
            jd_terms,
            out,
            gains,
            max_pages=a.pages,
            page=a.page,
        )
        tool = "LibreOffice"
    else:
        out = a.out or f"output/resume_{slug}.tex"
        pages, dropped, final = build_fit_tex(
            profile,
            bullets,
            eff,
            jd_terms,
            out,
            gains,
            max_pages=a.pages,
            page=a.page,
        )
        tool = "pdflatex"

    print(f"\nWrote {out}")
    if pages is None:
        hint = (
            "Paste the .tex into Overleaf and check the page count there."
            if a.format == "tex"
            else "Open the file and check it fits."
        )
        print(f"Page count not measured ({tool} missing or failed). {hint}")
    else:
        print(f"Pages: {pages}")
        if pages > a.pages:
            print(
                "Still over the limit and nothing left to drop. "
                "Lower --lines or mark bullets unselectable."
            )
    if dropped:
        print("Dropped to fit the page (lowest value first):", dropped)
    if a.format == "docx":
        missing = verify_text(out, final)
        if missing:
            print("WARNING: these bullets are not in the document text:", missing)


def main():
    ap = argparse.ArgumentParser(description="resumeFit")
    ap.add_argument(
        "--jd", required=True, help="job description file (.txt, .pdf, .docx)"
    )
    ap.add_argument(
        "--resume",
        help="resume file; only used to build the bank the first time",
    )
    ap.add_argument("--bank", default="data/bullet_bank.json")
    ap.add_argument(
        "--lines",
        type=int,
        default=15,
        help="line budget for the experience section",
    )
    ap.add_argument(
        "--cpl", type=int, default=100, help="characters per line"
    )
    ap.add_argument(
        "--format", default="tex", choices=["tex", "docx"], help="resume output format"
    )
    ap.add_argument(
        "--profile", default="data/profile.json", help="profile JSON path"
    )
    ap.add_argument("--out", help="output path; defaults to a JD-specific file")
    ap.add_argument("--pages", type=int, default=1, help="maximum output pages")
    ap.add_argument(
        "--page", default="A4", choices=["A4", "LETTER"], help="paper size"
    )
    args = ap.parse_args()

    bank_path = Path(args.bank)
    if not bank_path.exists():
        if not args.resume:
            sys.exit("No bank found. Pass --resume once to build it.")
        bank, notes = ingest_resume(args.resume)
        bank_path.parent.mkdir(parents=True, exist_ok=True)
        save_bank(bank, str(bank_path))
        print(
            f"Built {bank_path} with {len(bank.bullets)} bullets. "
            "Review it when you can."
        )
        for note in notes:
            print("  ", note)
    bank = load_bank(str(bank_path))

    jd = extract_jd(read_resume_text(args.jd))
    layout = Layout(budgets={"experience": args.lines}, chars_per_line=args.cpl)
    previous = None
    while True:
        effective = effective_bank(
            bank, jd, args.cpl, layout.max_lines_per_bullet
        )
        result = match(jd, effective)
        selection = select_bullets(result, effective, layout)
        rewrites = rewrite_selection(
            jd,
            result,
            selection,
            effective,
            chars_per_line=args.cpl,
        )
        advice, left_out = advise_gaps(jd, result, selection)
        report(jd, result, selection, rewrites, advice, left_out)
        print(
            "Starting gains per bullet:",
            dict(
                sorted(
                    selection.initial_gains.items(),
                    key=lambda item: -item[1],
                )
            ),
        )
        if previous is not None:
            print(
                f"\nSelected-resume fit: {previous} -> "
                f"{selection.projected_score}"
            )
        previous = selection.projected_score
        if not review_gaps(
            bank,
            str(bank_path),
            result,
            args.cpl,
            layout.max_lines_per_bullet,
        ):
            break
        if input("\nRe-run with the updated bank? [Y/n] ").strip().lower() == "n":
            break
    make_resume(args, jd, bank, layout, selection, rewrites)


if __name__ == "__main__":
    main()
