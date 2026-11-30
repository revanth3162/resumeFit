from src.extract import extract_jd
from src.bank import load_bank
from src.scoring import match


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
