from src.extract import extract_jd
from src.bank import load_bank
from src.scoring import match
from src.selection import Layout, select_bullets


bank = load_bank()
with open("data/sample_jd.txt", encoding="utf-8") as f:
    jd = extract_jd(f.read())

result = match(jd, bank)

print(
    f"Overall: {result.score}  Required: {result.required_score}  "
    f"Preferred: {result.preferred_score}\n"
)

for m in result.matches:
    print(f"[{m.coverage:7}] ({m.importance}) {m.requirement} -> {m.evidence_bullet_ids}")
    print(f"           {m.reasoning}")

print("\nMissing:", result.missing)

print("Weak (could be reworded):", result.weak)

print("\nFundamentals to prepare for interviews:", jd.fundamentals)

sel = select_bullets(result, bank, Layout(slots={"experience": 6}))
print(
    f"\nFull bank score: {sel.full_bank_score} -> "
    f"resume score: {sel.projected_score}"
)
for i, c in enumerate(sel.chosen, 1):
    print(f"{i}. [{c.id}] ({c.section}, +{c.gain}) covers: {c.covers}")
    print(f" {c.text}")
print("Always shown (fixed sections):", sel.fixed_ids)
print("Not shown on resume:", sel.uncovered)
print("Only partially shown:", sel.weak)
if sel.skipped_long:
    print("Skipped (too long):", sel.skipped_long)
