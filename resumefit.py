import argparse
import sys
from pathlib import Path

from src.bank import load_bank, save_bank
from src.confirm import review_gaps
from src.extract import extract_jd
from src.ingest import ingest_resume
from src.parse import read_resume_text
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


if __name__ == "__main__":
    main()
