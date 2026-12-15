import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.bank import save_bank
from src.document import _skill_lines
from src.latex import _contact, build_fit_tex
from src.models import Bullet, BulletBank, JobDescription, Variant
from src.profile import Link, Profile
from src.rewrite import (
    NormalizedContext,
    NormalizedContextBatch,
    NormalizedContextItem,
    RewriteBatchOut,
    RewriteItemOut,
    RewrittenBullet,
    _batch_prompt,
    normalize_context_batch,
    rewrite_selection,
)
from src.scoring import MatchResult, _build_prompt
from src.selection import SelectedBullet, Selection, bullet_lines
from resumefit import collect_extra_context, report


def make_bullet(bullet_id: str, text: str) -> Bullet:
    return Bullet(
        id=bullet_id,
        company="Example",
        role="Engineer",
        text=text,
    )


class ResumeWorkflowTests(unittest.TestCase):
    def test_profile_coerces_legacy_urls_and_auto_labels_links(self):
        profile = Profile.model_validate(
            {
                "name": "Example",
                "links": [
                    "https://www.linkedin.com/in/example",
                    {"url": "https://people.example.org/me"},
                    {"url": "https://github.com/example", "label": "Code"},
                ],
            }
        )

        self.assertEqual(
            profile.links,
            [
                Link(
                    url="https://www.linkedin.com/in/example",
                    label="LinkedIn",
                ),
                Link(url="https://people.example.org/me", label="people.example.org"),
                Link(url="https://github.com/example", label="Code"),
            ],
        )

    def test_contact_renders_link_labels_or_urls_by_profile_style(self):
        profile = Profile(
            name="Example",
            links=["https://www.linkedin.com/in/example"],
        )

        self.assertEqual(
            _contact(profile),
            r"\href{https://www.linkedin.com/in/example}{LinkedIn}",
        )
        profile.link_style = "url"
        self.assertEqual(
            _contact(profile),
            r"\href{https://www.linkedin.com/in/example}{www.linkedin.com/in/example}",
        )

    def test_compression_retry_lists_original_terms_and_hard_limit(self):
        boot = make_bullet(
            "b007",
            "Led the Spring Boot 4 migration (javax to Jakarta, Jackson fixes) "
            "across 7 owned services and onboarded 4 engineers.",
        )
        reports = make_bullet(
            "b003",
            "Scaled VM report apps to ECS, producing 70K reports/day "
            "(PDF/CSV/XLS), with Grafana monitoring ahead of SLA.",
        )

        prompt = _batch_prompt(
            "Software Engineer",
            [(boot, [], [], []), (reports, [], [], [])],
            (),
            {"b007": 3, "b003": 3},
            100,
            {"b007": "longer than 3 lines", "b003": "dropped 'PDF'"},
        )

        self.assertIn("Approximate character limit: 285 characters", prompt)
        self.assertIn(
            "Original terms to preserve: Spring, Boot, Jakarta, Jackson",
            prompt,
        )
        self.assertIn(
            "Original terms to preserve: VM, ECS, 70K, PDF, CSV, XLS, "
            "Grafana, SLA",
            prompt,
        )
        self.assertIn("The line limit is mandatory", prompt)

    def test_resume_fit_project_bullet_fits_two_lines(self):
        bank = BulletBank.model_validate_json(
            Path("data/bullet_bank.json").read_text(encoding="utf-8")
        )
        bullet = next(
            item for item in bank.bullets if item.id == "b013"
        )

        self.assertEqual(bullet.section, "project")
        self.assertLessEqual(bullet_lines(bullet.text, 100), 2)
        self.assertIn("Anthropic Claude LLM", bullet.skills)
        self.assertIn("Anthropic Claude LLM", bullet.text)

    def test_project_and_publication_rewrites_use_two_line_budget(self):
        project = make_bullet(
            "p001",
            "Built an organization-wide observability dashboard "
            "that supports 50+ releases.",
        ).model_copy(update={"section": "project"})
        publication = make_bullet(
            "pub001",
            "Published research on EEG-based emotion recognition "
            "using multi-channel neural signal analysis.",
        ).model_copy(update={"section": "publication"})
        bank = BulletBank(bullets=[project, publication])
        selection = Selection(
            chosen=[],
            fixed_ids=["p001", "pub001"],
            lines_used={"experience": 0},
            full_bank_score=0,
            projected_score=0,
            uncovered=[],
            weak=[],
            skipped_long=[],
        )
        result = MatchResult(
            score=0,
            required_score=0,
            preferred_score=0,
            matches=[],
            missing=[],
            weak=[],
        )
        prompts = []

        def fake_generate(prompt, _system, _schema, seed):
            prompts.append(prompt)
            return RewriteBatchOut(
                items=[
                    RewriteItemOut(
                        id="p001",
                        text="Built an observability dashboard supporting 50+ releases.",
                    ),
                    RewriteItemOut(
                        id="pub001",
                        text="Published EEG-based emotion recognition research.",
                    ),
                ]
            )

        with patch("src.rewrite.generate_structured", side_effect=fake_generate):
            rewrites = rewrite_selection(
                JobDescription(title="Software Engineer"),
                result,
                selection,
                bank,
                chars_per_line=100,
                rewrite_all_selected=True,
            )

        self.assertIn("Line limit: 2 lines.", prompts[0])
        self.assertEqual({rewrite.id for rewrite in rewrites}, {"p001", "pub001"})

    def test_rewrite_uses_original_bullet_instead_of_jd_variant(self):
        original = (
            "Led the Spring Boot 4 migration (javax to Jakarta, Jackson fixes) "
            "across 7 owned services."
        )
        variant = "Led a Spring Boot 4 migration across 7 owned services."
        bullet = make_bullet("b007", original).model_copy(
            update={
                "variants": [
                    Variant(
                        text=variant,
                        origin="rewrite",
                        skill="Spring Boot 4",
                        added="2026-12-15",
                    )
                ]
            }
        )
        bank = BulletBank(bullets=[bullet])
        effective = BulletBank(
            bullets=[bullet.model_copy(update={"text": variant})]
        )
        selection = Selection(
            chosen=[
                SelectedBullet(
                    id="b007",
                    section="experience",
                    text=variant,
                    lines=2,
                    covers=[],
                    gain=1.0,
                )
            ],
            fixed_ids=[],
            lines_used={"experience": 2},
            full_bank_score=0,
            projected_score=0,
            uncovered=[],
            weak=[],
            skipped_long=[],
        )
        result = MatchResult(
            score=0,
            required_score=0,
            preferred_score=0,
            matches=[],
            missing=[],
            weak=[],
        )
        prompts = []

        def fake_generate(prompt, _system, _schema, seed):
            prompts.append(prompt)
            return RewriteBatchOut(
                items=[RewriteItemOut(id="b007", text=variant)]
            )

        with patch("src.rewrite.generate_structured", side_effect=fake_generate):
            rewrites = rewrite_selection(
                JobDescription(title="Software Engineer"),
                result,
                selection,
                bank,
                chars_per_line=100,
                rewrite_all_selected=True,
            )

        self.assertIn(original, prompts[0])
        self.assertEqual(rewrites[0].rewritten, original)

    def test_additional_skills_are_classified_into_existing_groups(self):
        profile = Profile(
            name="Example",
            skill_groups={
                "Programming Languages": ["Java", "Python"],
                "Backend Technologies": ["Spring Boot", "Apache Kafka"],
                "Cloud and Data": ["AWS S3", "Kubernetes"],
                "DevOps and Observability": ["Jenkins", "Grafana"],
                "Database Systems": ["MongoDB", "SQL Server"],
            },
        )
        bank = BulletBank(
            bullets=[],
            skills_inventory=[
                "Java",
                "Docker",
                "PostgreSQL",
                "REST APIs",
                "TypeScript",
            ],
        )

        lines = dict(_skill_lines(profile, bank, []))

        self.assertNotIn("Additional", lines)
        self.assertIn("Docker", lines["DevOps and Observability"])
        self.assertIn("PostgreSQL", lines["Database Systems"])
        self.assertIn("REST APIs", lines["Backend Technologies"])
        self.assertIn("TypeScript", lines["Programming Languages"])

    def test_context_normalization_canonicalizes_supported_terms(self):
        bullet = make_bullet(
            "b001",
            "Built payment microservices using Kafka.",
        )
        bank = BulletBank(
            bullets=[bullet],
            skills_inventory=["Apache Kafka", "Spring Boot"],
        )
        prompts = []

        def fake_generate(prompt, _system, schema, seed):
            prompts.append(prompt)
            self.assertIs(schema, NormalizedContextBatch)
            return NormalizedContextBatch(
                items=[
                    NormalizedContextItem(
                        id="b001",
                        normalized=(
                            "Migrated cache handling to Spring Boot caching "
                            "and reduced API response time."
                        ),
                        technologies=["Spring Boot", "Kafka"],
                        outcomes=["Reduced API response time"],
                    )
                ]
            )

        with patch("src.rewrite.generate_structured", side_effect=fake_generate):
            result = normalize_context_batch(
                bank,
                {"b001": "fixed the spring cache and api became faster"},
            )

        self.assertIn("Known resume terms", prompts[0])
        self.assertEqual(
            result["b001"].normalized,
            "Migrated cache handling to Spring Boot caching "
            "and reduced API response time.",
        )
        self.assertIn("Spring Boot", result["b001"].technologies)

    def test_saved_context_is_included_in_matching_prompt(self):
        note = "Owned the migration to Kafka"
        bank = BulletBank(
            bullets=[
                make_bullet(
                    "b001",
                    "Built a reliable payment workflow",
                ).model_copy(update={"context_notes": [note]})
            ]
        )

        prompt = _build_prompt(
            JobDescription(title="Software Engineer"),
            bank,
        )

        self.assertIn("user-confirmed context", prompt)
        self.assertIn(note, prompt)

    def test_report_shows_why_a_rewrite_was_not_applied(self):
        reason = "kept original, rewrite failed checks: longer than 3 lines"
        rewrite = RewrittenBullet(
            id="b001",
            original="Built a reliable payment workflow",
            rewritten="Built a reliable payment workflow",
            changed=False,
            wording_used=[],
            emphasized=[],
            note=reason,
        )
        output = io.StringIO()

        with redirect_stdout(output):
            report(
                SimpleNamespace(title="Software Engineer"),
                SimpleNamespace(
                    score=0,
                    required_score=0,
                    preferred_score=0,
                    missing=[],
                    weak=[],
                ),
                SimpleNamespace(projected_score=0, chosen=[]),
                [rewrite],
                [],
                [],
            )

        self.assertIn(reason, output.getvalue())

    def test_saving_bank_preserves_existing_backup(self):
        bullet = make_bullet("b001", "Built a reliable payment workflow")
        bank = BulletBank(bullets=[bullet])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bank.json"
            path.write_text("previous bank", encoding="utf-8")
            backup = Path(str(path) + ".bak")
            backup.write_text("user backup", encoding="utf-8")

            save_bank(bank, str(path))

            self.assertEqual(backup.read_text(encoding="utf-8"), "user backup")
            rotated = list(Path(directory).glob("bank.json.bak.*"))
            self.assertEqual(len(rotated), 1)
            self.assertEqual(
                rotated[0].read_text(encoding="utf-8"),
                "previous bank",
            )

    def test_tex_fit_skips_overflow_and_tests_lower_ranked_candidate(self):
        base = make_bullet("base", "Built the original service")
        overflowing = make_bullet("overflow", "Added a large project")
        fitting = make_bullet("fit", "Improved a separate service")
        bank = BulletBank(bullets=[base, overflowing, fitting])
        rendered_ids = []
        attempts = []

        def fake_build(_profile, bullets, _bank, _terms, _out, page):
            ids = [bullet.id for bullet in bullets]
            rendered_ids[:] = ids
            attempts.append(tuple(ids))

        def fake_count(_out):
            return 2 if "overflow" in rendered_ids else 1

        with (
            patch(
                "src.latex._tex_compiler",
                return_value=("tectonic", "/usr/bin/tectonic"),
            ),
            patch("src.latex.build_tex", side_effect=fake_build),
            patch("src.latex.count_pages_tex", side_effect=fake_count),
        ):
            pages, dropped, final = build_fit_tex(
                None,
                [base],
                bank,
                [],
                "resume.tex",
                {"base": 1.0},
                max_pages=1,
                candidates=[overflowing, fitting],
            )

        self.assertEqual(pages, 1)
        self.assertEqual(dropped, [])
        self.assertEqual([bullet.id for bullet in final], ["base", "fit"])
        self.assertIn(("base", "overflow"), attempts)
        self.assertIn(("base", "fit"), attempts)

    def test_tex_fit_requires_compiler_before_writing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "resume.tex"
            with (
                patch("src.latex._tex_compiler", return_value=None),
                patch("src.latex.build_tex") as build,
            ):
                with self.assertRaisesRegex(
                    RuntimeError, "Install Tectonic or pdflatex"
                ):
                    build_fit_tex(
                        None,
                        [],
                        BulletBank(bullets=[]),
                        [],
                        str(output),
                        {},
                    )

            self.assertFalse(output.exists())
            build.assert_not_called()

    def test_tex_fit_does_not_write_when_page_measurement_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "resume.tex"
            with (
                patch(
                    "src.latex._tex_compiler",
                    return_value=("tectonic", "/usr/bin/tectonic"),
                ),
                patch("src.latex.build_tex"),
                patch("src.latex.count_pages_tex", return_value=None),
            ):
                with self.assertRaisesRegex(
                    RuntimeError, "Could not verify the resume page count"
                ):
                    build_fit_tex(
                        None,
                        [],
                        BulletBank(bullets=[]),
                        [],
                        str(output),
                        {},
                    )

            self.assertFalse(output.exists())

    def test_rewrite_compresses_added_context_into_three_lines(self):
        text = "Built a reliable payment workflow"
        bullet = make_bullet("b001", text)
        bank = BulletBank(bullets=[bullet])
        selection = Selection(
            chosen=[
                SelectedBullet(
                    id="b001",
                    section="experience",
                    text=text,
                    lines=1,
                    covers=[],
                    gain=1.0,
                )
            ],
            fixed_ids=[],
            lines_used={"experience": 1},
            full_bank_score=0,
            projected_score=0,
            uncovered=[],
            weak=[],
            skipped_long=[],
        )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bank.json"
            path.write_text(bank.model_dump_json(), encoding="utf-8")
            notes = collect_extra_context(
                selection,
                bank,
                bank,
                str(path),
                set(),
                input_fn=lambda _prompt: "Owned the migration to Kafka",
            )
            saved = BulletBank.model_validate_json(
                path.read_text(encoding="utf-8")
            )

        self.assertEqual(notes, {"b001": "Owned the migration to Kafka"})
        self.assertEqual(
            saved.bullets[0].context_notes,
            ["Owned the migration to Kafka"],
        )

        prompts = []
        responses = [
            text,
            "Built a reliable payment workflow while leading the Kafka migration "
            "and improving deployment safety across multiple teams and regions",
            "Led the Kafka migration while improving the original payment workflow.",
        ]

        def fake_generate(prompt, _system, _schema, seed):
            prompts.append(prompt)
            return RewriteBatchOut(
                items=[RewriteItemOut(id="b001", text=responses.pop(0))]
            )

        effective = bank.model_copy(deep=True)
        result = MatchResult(
            score=0,
            required_score=0,
            preferred_score=0,
            matches=[],
            missing=[],
            weak=[],
        )
        normalized = {
            "b001": NormalizedContext(
                normalized=(
                    "Owned the migration to Kafka and improved "
                    "the payment workflow."
                ),
                technologies=["Kafka"],
            )
        }
        with (
            patch(
                "src.rewrite.normalize_context_batch",
                return_value=normalized,
            ),
            patch("src.rewrite.generate_structured", side_effect=fake_generate),
        ):
            rewrites = rewrite_selection(
                JobDescription(title="Software Engineer"),
                result,
                selection,
                effective,
                chars_per_line=40,
                extra_context=notes,
                rewrite_all_selected=True,
            )

        self.assertTrue(prompts)
        self.assertIn("Owned the migration to Kafka", prompts[0])
        self.assertIn("Line limit: 3 lines.", prompts[0])
        self.assertIn("returned unchanged despite supplied context", prompts[1])
        self.assertIn("longer than 3 lines", prompts[2])
        self.assertTrue(rewrites[0].changed)
        self.assertLessEqual(bullet_lines(rewrites[0].rewritten, 40), 3)


if __name__ == "__main__":
    unittest.main()
