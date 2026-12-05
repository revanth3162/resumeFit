import sys
from collections import Counter
from pathlib import Path

from src.ingest import ingest_resume


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python ingest_resume.py <resume-path>")

    bank, report = ingest_resume(sys.argv[1])

    output = Path("data/bullet_bank.draft.json")
    output.write_text(bank.model_dump_json(indent=2), encoding="utf-8")
    print(
        f"Wrote {output}: {len(bank.bullets)} bullets, "
        f"{len(bank.skills_inventory)} inventory skills"
    )

    counts = Counter(
        (bullet.section, bullet.company, bullet.role) for bullet in bank.bullets
    )
    for (section, company, role), count in counts.items():
        print(f"  {section:11} {company} | {role}: {count}")

    print("\nReview notes:")
    print("\n".join(report) if report else "  none")


if __name__ == "__main__":
    main()
