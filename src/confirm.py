import re
import traceback
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from pydantic import BaseModel, Field

from .bank import save_bank
from .llm import generate_structured
from .models import Bullet, BulletBank, Confirmation, Variant
from .rewrite import check
from .scoring import MatchResult
from .selection import bullet_lines
from .versions import has_term


NUM = re.compile(r"\d+(?:[.,]\d+)?")


class Pending(BaseModel):
    bullet_id: str
    skill: str
    detail: str = ""


class PendingList(BaseModel):
    items: list[Pending] = Field(default_factory=list)


class Item(BaseModel):
    id: str
    text: str


class BatchOut(BaseModel):
    items: list[Item] = Field(default_factory=list)


SYSTEM = (
    "You rewrite resume bullets. For each bullet you get the original text, the skills the "
    "candidate confirmed they used there, the candidate's own notes, and the target role with "
    "what it asks for. Write a new bullet from scratch, as if drafting it fresh from the facts. "
    "Do not keep the original sentence and add to it, and do not tack clauses onto the end. "
    "Structure: one strong past-tense action verb, then what was built or changed, then how "
    "(the technologies and approach, drawing on the notes), then the outcome if the facts "
    "include one. Lead with the part most relevant to the target role. Fold every confirmed "
    "skill into the sentence where it naturally belongs, using its exact wording. Facts you may "
    "use: the original bullet and the candidate's notes, nothing else. Never add a tool, number, "
    "team size, scale or outcome that is not in those facts, and keep every number from the "
    "original. No first person, no filler such as 'responsible for', 'worked on' or 'helped'. "
    "One sentence, plus a short clause at most, within the line limit. If the facts are too thin "
    "to write a better bullet without inventing, return the original text unchanged. "
    "Example of the change in structure (made-up facts): original 'Worked on services that "
    "process payment events using Kafka.' with notes 'consumers partitioned by account id; "
    "failed messages go to a dead-letter queue' becomes 'Engineered Kafka consumers for payment "
    "events, partitioning by account id and routing failed messages to a dead-letter queue.' "
    "Return one item per bullet, using its id."
)


def _pending_path(path: str) -> Path:
    return Path(str(path) + ".pending.json")


def _load_pending(path: str) -> list[Pending]:
    pending_path = _pending_path(path)
    if not pending_path.exists():
        return []
    try:
        return PendingList.model_validate_json(
            pending_path.read_text(encoding="utf-8")
        ).items
    except Exception:
        print("  (could not read the pending file, ignoring it)")
        return []


def _save_pending(path: str, items: list[Pending]) -> None:
    pending_path = _pending_path(path)
    if items:
        pending_path.write_text(
            PendingList(items=items).model_dump_json(indent=2),
            encoding="utf-8",
        )
    elif pending_path.exists():
        pending_path.unlink()


def _handled(bank: BulletBank, pending: list[Pending]) -> set[str]:
    done = {
        confirmation.skill.lower()
        for bullet in bank.bullets
        for confirmation in bullet.confirmations
    }
    return done | {item.skill.lower() for item in pending}


def _candidates(m, bank: BulletBank, k: int = 3) -> list[str]:
    cited = [i for i in m.evidence_bullet_ids if i != "skills"]
    words = set(re.findall(r"[a-z0-9+#]+", m.requirement.lower()))
    scored = []
    for bullet in bank.bullets:
        if bullet.selectable and bullet.id not in cited:
            tokens = set(
                re.findall(
                    r"[a-z0-9+#]+",
                    (bullet.text + " " + " ".join(bullet.skills)).lower(),
                )
            )
            if words & tokens:
                scored.append((len(words & tokens), bullet.id))
    scored.sort(reverse=True)
    return cited + [bullet_id for _, bullet_id in scored[:k]]


def _add_inventory(bank: BulletBank, skill: str) -> None:
    if not any(item.lower() == skill.lower() for item in bank.skills_inventory):
        bank.skills_inventory.append(skill)


def _store(
    bullet: Bullet,
    text: str,
    origin: str,
    skills: list[str],
    details: dict[str, str],
) -> None:
    today = date.today().isoformat()
    if text != bullet.text and text not in [variant.text for variant in bullet.variants]:
        bullet.variants.append(
            Variant(
                text=text,
                origin=origin,
                skill=", ".join(skills),
                added=today,
            )
        )
    for skill in skills:
        bullet.confirmations.append(
            Confirmation(
                skill=skill,
                detail=details.get(skill, ""),
                added=today,
            )
        )


def _too_close(original: str, new: str, limit: float = 0.6) -> bool:
    a, b = original.lower().split(), new.lower().split()
    return SequenceMatcher(None, a, b).ratio() >= limit


def _role_context(jd) -> str:
    if jd is None:
        return ""
    return (
        f"Target role: {jd.title}\n"
        f"Required: {', '.join(jd.required_skills[:12])}\n"
        f"Preferred: {', '.join(jd.preferred_skills[:8])}\n\n"
    )


def _verify(
    bullet: Bullet,
    new: str,
    skills: list[str],
    details: dict[str, str],
    cpl: int,
    max_lines: int,
) -> list[str]:
    detail_text = " ".join(details.values())
    detail_numbers = set(NUM.findall(detail_text))
    issues = []
    for issue in check(bullet, new, [*skills, detail_text], cpl):
        if issue == "longer than the original":
            continue
        match = re.match(r"new number '(.+)'", issue)
        if match and match.group(1) in detail_numbers:
            continue
        issues.append(issue)
    if len(new) < 10:
        issues.append("too short")
    if bullet_lines(new, cpl) > max_lines:
        issues.append(f"longer than {max_lines} lines")
    for skill in skills:
        if not has_term(skill, new):
            issues.append(f"does not mention '{skill}'")
    if _too_close(bullet.text, new):
        issues.append(
            "too close to the original wording; write the whole bullet "
            "fresh instead of adding to it"
        )
    return issues


def _editable_issues(issues: list[str], max_lines: int) -> list[str]:
    return [
        issue
        for issue in issues
        if issue != f"longer than {max_lines} lines"
    ]


def _collect_one(
    bank: BulletBank,
    by_id: dict,
    m,
    n: int,
    total: int,
    cpl: int,
    max_lines: int,
    pending: list[Pending],
) -> str:
    print(f"\n[{n}/{total}] {m.requirement} ({m.importance}, {m.coverage})")
    ids = [bullet_id for bullet_id in _candidates(m, bank) if bullet_id in by_id]
    if not ids:
        print("  (no obvious bullets; press l to list all)")
    while True:
        for k, bullet_id in enumerate(ids, 1):
            print(f"  {k}) {bullet_id}: {by_id[bullet_id].text[:90]}")
        answer = input(
            "  Used in which bullet? number/id, l=list all, Enter=skip, q=stop: "
        ).strip()
        if answer.lower() == "l":
            ids = [bullet.id for bullet in bank.bullets if bullet.selectable]
            continue
        break
    if answer.lower() == "q":
        return "quit"
    if not answer:
        return "skipped"
    bullet_id = (
        ids[int(answer) - 1]
        if answer.isdigit() and 0 < int(answer) <= len(ids)
        else answer
    )
    if bullet_id not in by_id:
        print("  unknown bullet, skipped")
        return "skipped"
    bullet = by_id[bullet_id]
    detail = input(
        f"  Tell me about it: what you did with {m.requirement}, how, and "
        "any result (your words, Enter to skip): "
    ).strip()
    choice = input(
        "  Enter=AI suggests wording later, e=write it yourself, "
        "k=Skills section only, n=skip: "
    ).strip().lower()
    if choice == "":
        pending.append(
            Pending(bullet_id=bullet_id, skill=m.requirement, detail=detail)
        )
        return "queued"
    if choice == "e":
        text = " ".join(input("  Your version: ").split())
        issues = _verify(
            bullet, text, [m.requirement], {m.requirement: detail}, cpl, max_lines
        )
        other_issues = _editable_issues(issues, max_lines)
        if other_issues:
            print("  your version failed checks: " + "; ".join(other_issues))
            return "skipped"
        if issues:
            print(
                f"  note: over {max_lines} lines, so the selector will ignore "
                "this version"
            )
        _store(
            bullet,
            text,
            "user_edit",
            [m.requirement],
            {m.requirement: detail},
        )
        print("  saved")
        return "saved"
    if choice == "k":
        _add_inventory(bank, m.requirement)
        bullet.confirmations.append(
            Confirmation(
                skill=m.requirement,
                detail=detail,
                added=date.today().isoformat(),
            )
        )
        print(f"  added '{m.requirement}' to your Skills section")
        return "saved"
    return "skipped"


def propose_batch(
    by_id: dict,
    groups: dict[str, list[Pending]],
    cpl: int,
    max_lines: int,
    jd=None,
) -> tuple[dict[str, str], dict[str, str]]:
    def prompt_for(ids: list[str], notes: dict[str, str]) -> str:
        blocks = []
        for bid in ids:
            skills = "\n".join(
                f"  - {item.skill}: {item.detail or '(no note)'}"
                for item in groups[bid]
            )
            extra = (
                f"\n  Previous attempt was rejected: {notes[bid]}"
                if bid in notes
                else ""
            )
            blocks.append(
                f"[{bid}] {by_id[bid].text}\n"
                f"  Skills to show, with the candidate's notes:\n{skills}{extra}"
            )
        return (
            _role_context(jd)
            + f"Line limit: {max_lines} lines of about {cpl} characters "
            "(aim for 2 to 3 unless the notes carry real detail).\n\n"
            + "\n\n".join(blocks)
        )

    proposals: dict[str, str] = {}
    failures: dict[str, str] = {}
    notes: dict[str, str] = {}
    todo = list(groups)
    for _ in range(3):
        if not todo:
            break
        output = generate_structured(
            prompt_for(todo, notes),
            SYSTEM,
            BatchOut,
            seed=1,
        )
        returned = {
            item.id: " ".join(item.text.split()) for item in output.items
        }
        retry = []
        for bullet_id in todo:
            bullet = by_id[bullet_id]
            new = returned.get(bullet_id)
            skills = [item.skill for item in groups[bullet_id]]
            details = {item.skill: item.detail for item in groups[bullet_id]}
            if new is None:
                notes[bullet_id] = "no result returned"
                retry.append(bullet_id)
            elif new == bullet.text:
                failures[bullet_id] = "no safe wording change found"
            else:
                issues = _verify(
                    bullet, new, skills, details, cpl, max_lines
                )
                if issues:
                    notes[bullet_id] = "; ".join(issues)
                    retry.append(bullet_id)
                else:
                    proposals[bullet_id] = new
        todo = retry
    for bullet_id in todo:
        failures[bullet_id] = notes.get(bullet_id, "failed checks")
    return proposals, failures


def _approve(
    bank: BulletBank,
    by_id: dict,
    groups: dict[str, list[Pending]],
    proposals: dict[str, str],
    failures: dict[str, str],
    cpl: int,
    max_lines: int,
) -> tuple[bool, set[str]]:
    changed, resolved = False, set()
    for bullet_id, group in groups.items():
        bullet = by_id[bullet_id]
        skills = [item.skill for item in group]
        details = {item.skill: item.detail for item in group}
        print(f"\n[{bullet_id}] shows: {', '.join(skills)}")
        if bullet_id in proposals:
            print(f"  before: {bullet.text}\n  after:  {proposals[bullet_id]}")
            choice = input(
                "  Enter=save, e=edit it, k=Skills section only, n=drop: "
            ).strip().lower()
        else:
            print(
                f"  no safe AI wording ({failures.get(bullet_id, 'unknown')})\n"
                f"  current: {bullet.text}"
            )
            choice = input(
                "  e=write it yourself, k=Skills section only, n=drop, "
                "Enter=decide later: "
            ).strip().lower()
        if choice == "k":
            for item in group:
                _add_inventory(bank, item.skill)
                bullet.confirmations.append(
                    Confirmation(
                        skill=item.skill,
                        detail=item.detail,
                        added=date.today().isoformat(),
                    )
                )
            resolved.add(bullet_id)
            changed = True
        elif choice == "e":
            text = " ".join(input("  Your version: ").split())
            issues = _verify(bullet, text, skills, details, cpl, max_lines)
            other_issues = _editable_issues(issues, max_lines)
            if other_issues:
                print("  your version failed checks: " + "; ".join(other_issues))
                continue
            if issues:
                print(
                    f"  note: over {max_lines} lines, so the selector will "
                    "ignore this version"
                )
            _store(bullet, text, "user_edit", skills, details)
            resolved.add(bullet_id)
            changed = True
        elif choice == "" and bullet_id in proposals:
            _store(bullet, proposals[bullet_id], "rewrite", skills, details)
            resolved.add(bullet_id)
            changed = True
        elif choice == "n":
            resolved.add(bullet_id)
    return changed, resolved


def _finish(
    bank: BulletBank,
    path: str,
    pending: list[Pending],
    cpl: int,
    max_lines: int,
    jd=None,
) -> bool:
    by_id = {bullet.id: bullet for bullet in bank.bullets}
    confirmed = {
        confirmation.skill.lower()
        for bullet in bank.bullets
        for confirmation in bullet.confirmations
    }
    pending = [
        item
        for item in pending
        if item.bullet_id in by_id and item.skill.lower() not in confirmed
    ]
    groups: dict[str, list[Pending]] = {}
    for item in pending:
        groups.setdefault(item.bullet_id, []).append(item)
    if not groups:
        _save_pending(path, [])
        return False
    print(
        f"\nAll answers collected. Asking the model for wording on "
        f"{len(groups)} bullet(s) in one request..."
    )
    try:
        proposals, failures = propose_batch(
            by_id, groups, cpl, max_lines, jd
        )
    except Exception as error:
        print(
            f"  could not reach the model ({type(error).__name__}). "
            "Your answers are kept and will be offered again next run."
        )
        return False
    changed, resolved = _approve(
        bank, by_id, groups, proposals, failures, cpl, max_lines
    )
    if changed:
        save_bank(bank, path)
    _save_pending(
        path,
        [item for item in pending if item.bullet_id not in resolved],
    )
    return changed


def review_gaps(
    bank: BulletBank,
    path: str,
    result: MatchResult,
    cpl: int = 100,
    max_lines: int = 3,
    jd=None,
) -> bool:
    pending = _load_pending(path)
    changed = False
    if pending:
        print(
            f"\n{len(pending)} confirmed skill(s) from an earlier session "
            "are waiting for wording."
        )
    seen = _handled(bank, pending)
    todo = [
        match
        for match in result.matches
        if match.coverage != "strong"
        and match.requirement.lower() not in seen
    ]
    todo.sort(
        key=lambda match: (
            match.importance != "required",
            match.coverage != "none",
        )
    )
    if todo:
        print(
            f"\nREVIEW GAPS ({len(todo)} to go through). "
            "Only confirm work you could explain in an interview."
        )
        by_id = {bullet.id: bullet for bullet in bank.bullets}
        for n, match in enumerate(todo, 1):
            try:
                outcome = _collect_one(
                    bank,
                    by_id,
                    match,
                    n,
                    len(todo),
                    cpl,
                    max_lines,
                    pending,
                )
            except (KeyboardInterrupt, EOFError):
                print("\n  stopped")
                break
            except Exception:
                traceback.print_exc()
                print("  this gap failed, moving on to the next one")
                continue
            if outcome == "quit":
                break
            if outcome == "queued":
                _save_pending(path, pending)
            elif outcome == "saved":
                changed = True
                save_bank(bank, path)
        print(f"\nReview done. {len(pending)} skill(s) queued for AI wording.")
    if pending:
        changed |= _finish(bank, path, pending, cpl, max_lines, jd)
    return changed
