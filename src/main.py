import sys
from pathlib import Path

from src.extract import extract_jd
from src.bank import load_bank
from src.models import BulletBank
from src.scoring import match
from src.selection import select_bullets, Layout
from src.config import settings
from src.rewrite import rewrite_selection, advise_gaps
from src.compare import before_after
from src.stats import stage


def run_jd(jd_path: Path, bank: BulletBank) -> None:
    with stage("JD extraction"):
        jd = extract_jd(jd_path.read_text(encoding="utf-8"))
    with stage("match"):
        result = match(jd, bank)

    print(f"\n=== {jd_path.stem} ===")
    print(
        f"Overall: {result.score}  Required: {result.required_score}  "
        f"Preferred: {result.preferred_score}\n"
    )

    for item in result.matches:
        print(
            f"[{item.coverage:7}] ({item.importance}) "
            f"{item.requirement} -> {item.evidence_bullet_ids}"
        )
        print(f"           {item.reasoning}")

    print("\nMissing:", result.missing)
    print("Weak (could be reworded):", result.weak)
    print("\nFundamentals to prepare for interviews:", jd.fundamentals)

    layout = Layout(
        budgets={"experience": settings.experience_line_budget},
        chars_per_line=settings.chars_per_line,
    )
    with stage("selection"):
        sel = select_bullets(result, bank, layout)
    print(
        f"\nFull bank score: {sel.full_bank_score}  ->  "
        f"resume score: {sel.projected_score}"
    )
    print("Lines used:", sel.lines_used, "of", layout.budgets)
    for index, bullet in enumerate(sel.chosen, 1):
        print(
            f"{index}. [{bullet.id}] ({bullet.section}, {bullet.lines} lines, "
            f"+{bullet.gain}) covers: {bullet.covers}"
        )
        print(f"   {bullet.text}")
    print("Always shown (fixed sections):", sel.fixed_ids)
    print("Not shown on resume:", sel.uncovered)
    print("Only partially shown:", sel.weak)
    if sel.skipped_long:
        print("Skipped (too long):", sel.skipped_long)

    with stage("rewrite"):
        rewrites = rewrite_selection(
            jd,
            result,
            sel,
            bank,
            confirmed=(),
            chars_per_line=layout.chars_per_line,
            max_lines_per_bullet=layout.max_lines_per_bullet,
        )
    print("\nREWRITES")
    for rewrite in rewrites:
        print(f"[{rewrite.id}] {rewrite.note}")
        if rewrite.changed:
            print(f"  before: {rewrite.original}")
            print(f"  after:  {rewrite.rewritten}")

    with stage("gap advice"):
        advice, left_out = advise_gaps(jd, result, sel)
    print("\nWHAT TO DO ABOUT THE GAPS")
    for item in advice:
        print(f"- {item.requirement} [{item.action}]: {item.suggestion}")
    if left_out:
        print(
            "\nEvidence exists in your bank but did not fit on the page:",
            left_out,
        )

    if "--compare" in sys.argv:
        with stage("score comparison"):
            before, after = before_after(jd, sel, bank, rewrites)
        print("\nSCORE COMPARISON (text on the page only)")
        print(f"Full bank (with tags):        {result.score}")
        print(
            f"Selected, original wording:   {before.score}  "
            f"(required {before.required_score}, preferred {before.preferred_score})"
        )
        print(
            f"Selected, rewritten wording:  {after.score}  "
            f"(required {after.required_score}, preferred {after.preferred_score})"
        )

        before_coverage = {
            item.requirement: item.coverage for item in before.matches
        }
        for item in after.matches:
            if before_coverage.get(item.requirement) != item.coverage:
                print(
                    f"  {item.requirement}: "
                    f"{before_coverage.get(item.requirement)} -> {item.coverage}"
                )


def main() -> None:
    bank = load_bank()
    jd_directory = Path("data/jds")
    jd_files = sorted(jd_directory.glob("*.txt"))
    if not jd_files:
        raise FileNotFoundError(f"No .txt job descriptions found in {jd_directory}.")

    for jd_path in jd_files:
        run_jd(jd_path, bank)


if __name__ == "__main__":
    main()
