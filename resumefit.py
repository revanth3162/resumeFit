import argparse
import re
import sys
from datetime import date
from pathlib import Path

from src.bank import load_bank, save_bank
from src.confirm import review_gaps
from src.document import build_fit, verify_text
from src.extract import extract_jd
from src.ingest import ingest_resume
from src.latex import build_fit_tex
from src.models import Variant
from src.parse import read_resume_text
from src.profile import load_profile
from src.rewrite import advise_gaps, rewrite_selection
from src.scoring import match
from src.selection import Layout, bullet_lines, select_bullets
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
    if not rewrites:
        print("  none")
    for rewrite in rewrites:
        if rewrite.changed:
            print(
                f"[{rewrite.id}]\n  before: {rewrite.original}\n"
                f"  after:  {rewrite.rewritten}"
            )
        else:
            print(f"[{rewrite.id}] unchanged: {rewrite.note}")
    print("\nMISSING:", result.missing)
    print("WEAK (evidence exists, wording could be stronger):", result.weak)
    print("\nWHAT TO DO ABOUT THE GAPS")
    for item in advice:
        print(f"- {item.requirement} [{item.action}]: {item.suggestion}")
    if left_out:
        print("\nIn your bank but did not fit on the page:", left_out)


def review_rewrites(bank, path: str, rewrites) -> tuple[dict[str, str], bool]:
    by_id = {bullet.id: bullet for bullet in bank.bullets}
    approved: dict[str, str] = {}
    bank_changed = False

    for rewrite in rewrites:
        if not rewrite.changed:
            continue

        print(
            f"\n[{rewrite.id}] suggested rewrite\n"
            f"  before: {rewrite.original}\n"
            f"  after:  {rewrite.rewritten}"
        )
        try:
            choice = input(
                "  Save as a variant and use it in this resume? [y/N] "
            ).strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\nRewrite review stopped.")
            break

        if choice not in {"y", "yes"}:
            continue

        bullet = by_id.get(rewrite.id)
        if bullet is None:
            raise ValueError(f"Rewrite refers to unknown bullet id: {rewrite.id}")

        if not any(variant.text == rewrite.rewritten for variant in bullet.variants):
            skills = dict.fromkeys(rewrite.wording_used + rewrite.emphasized)
            bullet.variants.append(
                Variant(
                    text=rewrite.rewritten,
                    origin="rewrite",
                    skill=", ".join(skills) or None,
                    added=date.today().isoformat(),
                )
            )
            bank_changed = True
        approved[rewrite.id] = rewrite.rewritten
        print("  saved; this wording will be used in the resume")

    if bank_changed:
        save_bank(bank, path)
    return approved, bank_changed


def collect_extra_context(
    sel,
    effective,
    bank,
    path: str,
    asked: set[str],
    input_fn=None,
) -> dict[str, str]:
    if input_fn is None:
        input_fn = input
    effective_by_id = {bullet.id: bullet for bullet in effective.bullets}
    bank_by_id = {bullet.id: bullet for bullet in bank.bullets}
    extra_context: dict[str, str] = {}
    bank_changed = False

    for selected in sel.chosen:
        if selected.id in asked:
            continue
        asked.add(selected.id)
        bullet = effective_by_id.get(selected.id)
        stored = bank_by_id.get(selected.id)
        if bullet is None or stored is None:
            raise ValueError(f"Selected bullet id not found in bank: {selected.id}")

        print(f"\n[{bullet.id}] {bullet.text}")
        try:
            note = input_fn(
                "  Any additional context or work completed? "
                "(leave blank if none) "
            ).strip()
        except (KeyboardInterrupt, EOFError):
            print("\nContext entry stopped.")
            break
        if not note or note.lower() in {"n", "no", "none", "nothing", "n/a"}:
            continue

        extra_context[bullet.id] = note
        if note not in stored.context_notes:
            stored.context_notes.append(note)
            bank_changed = True

    if bank_changed:
        save_bank(bank, path)
        print("Saved the new context to the bullet bank.")
    return extra_context


def make_resume(a, jd, bank, layout, sel, approved_rewrites) -> None:
    profile = load_profile(a.profile)
    eff = effective_bank(bank, jd, a.cpl, layout.max_lines_per_bullet)
    by_id = {bullet.id: bullet for bullet in eff.bullets}
    fixed = set(sel.fixed_ids)
    ids = [chosen.id for chosen in sel.chosen] + [
        bullet.id for bullet in eff.bullets if bullet.id in fixed
    ]
    bullets = [
        by_id[bullet_id].model_copy(
            update={
                "text": approved_rewrites.get(
                    bullet_id, by_id[bullet_id].text
                )
            }
        )
        for bullet_id in ids
    ]
    gains = dict(sel.initial_gains)
    gains.update({chosen.id: chosen.gain for chosen in sel.chosen})
    gains.update({bullet_id: 0.0 for bullet_id in fixed})
    selected_ids = set(ids)
    bank_order = {bullet.id: index for index, bullet in enumerate(eff.bullets)}
    candidate_ids = sorted(
        (
            bullet_id
            for bullet_id in sel.initial_gains
            if bullet_id not in selected_ids
            and bullet_id in by_id
            and by_id[bullet_id].section in layout.budgets
        ),
        key=lambda bullet_id: (
            -sel.initial_gains[bullet_id],
            bank_order.get(bullet_id, 10**9),
        ),
    )
    candidates = [by_id[bullet_id] for bullet_id in candidate_ids]
    jd_terms = [*jd.required_skills, *jd.preferred_skills]
    slug = re.sub(r"[^a-z0-9]+", "-", jd.title.lower()).strip("-")[:40] or "resume"

    # Only approved rewrites, saved as variants, are applied.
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
        try:
            pages, dropped, final = build_fit_tex(
                profile,
                bullets,
                eff,
                jd_terms,
                out,
                gains,
                max_pages=a.pages,
                page=a.page,
                candidates=candidates,
                max_bullets=layout.max_bullets,
            )
        except RuntimeError as error:
            sys.exit(str(error))
        tool = "Tectonic or pdflatex"

    print(f"\nWrote {out}")
    added = [bullet.id for bullet in final if bullet.id not in selected_ids]
    if added:
        print("Added to use available page space:", added)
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
        default=None,
        help="experience line budget (default: fill all available resume space)",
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
    if args.lines is None:
        effective_for_layout = effective_bank(bank, jd, args.cpl, 3)
        experience_lines = sum(
            bullet_lines(
                bullet.text,
                args.cpl,
            )
            for bullet in effective_for_layout.bullets
            if bullet.selectable
            and bullet.section == "experience"
            and bullet_lines(bullet.text, args.cpl)
            <= 3
        )
        experience_budget = max(experience_lines, 1)
        print(
            f"Experience line budget: automatic ({experience_budget} lines "
            "available across selectable bullets)"
        )
    else:
        experience_budget = args.lines
    layout = Layout(
        budgets={"experience": experience_budget},
        chars_per_line=args.cpl,
    )
    previous = None
    approved_rewrites: dict[str, str] = {}
    asked_context: set[str] = set()
    while True:
        extra_context: dict[str, str] = {}
        while True:
            effective = effective_bank(
                bank, jd, args.cpl, layout.max_lines_per_bullet
            )
            result = match(jd, effective)
            selection = select_bullets(result, effective, layout)
            new_context = collect_extra_context(
                selection,
                effective,
                bank,
                str(bank_path),
                asked_context,
            )
            extra_context.update(new_context)
            if not new_context:
                break
            print("\nRechecking the JD fit with the added context.")

        rewrites = rewrite_selection(
            jd,
            result,
            selection,
            bank,
            chars_per_line=args.cpl,
            max_lines_per_bullet=layout.max_lines_per_bullet,
            extra_context=extra_context,
            rewrite_all_selected=True,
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
        approved, rewrites_changed = review_rewrites(
            bank, str(bank_path), rewrites
        )
        approved_rewrites.update(approved)
        gaps_changed = review_gaps(
            bank,
            str(bank_path),
            result,
            args.cpl,
            layout.max_lines_per_bullet,
            jd,
        )
        if not rewrites_changed and not gaps_changed:
            break
        if input("\nRe-run with the updated bank? [Y/n] ").strip().lower() == "n":
            break
    make_resume(args, jd, bank, layout, selection, approved_rewrites)


if __name__ == "__main__":
    main()
