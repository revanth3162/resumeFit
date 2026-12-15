import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .document import (
    SECTION_ORDER,
    SECTION_TITLES,
    _gkey,
    _header_text,
    _meta,
    _skill_lines,
)
from .models import Bullet, BulletBank
from .profile import Profile

_MAP = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "–": "--",
    "—": "---",
    "‘": "`",
    "’": "'",
    "“": "``",
    "”": "''",
    "∼": r"$\sim$",
    "→": r"$\rightarrow$",
    "≥": r"$\geq$",
    "≤": r"$\leq$",
    "×": r"$\times$",
    "•": r"\textbullet{}",
    "…": r"\ldots{}",
    "\u00a0": "~",
}


def esc(text: str) -> str:
    out = []
    for char in text:
        if char in _MAP:
            out.append(_MAP[char])
        elif ord(char) < 128 or "\u00a1" <= char <= "\u00ff":
            out.append(char)
        else:
            alt = (
                unicodedata.normalize("NFKD", char)
                .encode("ascii", "ignore")
                .decode()
            )
            out.append(alt or "?")
    return "".join(out)


def _preamble(page: str, pt: int) -> str:
    paper = "letterpaper" if page.upper() == "LETTER" else "a4paper"
    return "\n".join(
        [
            rf"\documentclass[{pt}pt,{paper}]{{article}}",
            r"\usepackage[T1]{fontenc}",
            r"\usepackage[utf8]{inputenc}",
            r"\usepackage[scaled]{helvet}",
            r"\renewcommand{\familydefault}{\sfdefault}",
            r"\usepackage[margin=0.75in]{geometry}",
            r"\usepackage{enumitem}",
            r"\usepackage{titlesec}",
            r"\usepackage[hidelinks]{hyperref}",
            r"\usepackage{iftex}",
            r"\ifPDFTeX",
            r"\input{glyphtounicode}",
            r"\pdfgentounicode=1",
            r"\fi",
            r"\pagestyle{empty}",
            r"\setlength{\parindent}{0pt}",
            r"\setlength{\parskip}{0pt}",
            r"\raggedright",
            r"\hyphenpenalty=10000",
            r"\exhyphenpenalty=10000",
            r"\titleformat{\section}{\large\bfseries}{}{0em}{\MakeUppercase}[\titlerule]",
            r"\titlespacing*{\section}{0pt}{8pt}{4pt}",
            r"\setlist[itemize]{leftmargin=1.2em,itemsep=1pt,topsep=2pt,parsep=0pt}",
        ]
    )


def _href(url: str, text: str | None = None) -> str:
    target = url if re.match(r"^(https?|mailto):", url) else "https://" + url
    return rf"\href{{{esc(target)}}}{{{esc(text or url)}}}"


def _contact(p: Profile) -> str:
    parts = [esc(x) for x in (p.location, p.phone) if x]
    if p.email:
        parts.append(_href("mailto:" + p.email, p.email))
    for link in p.links:
        shown = (
            link.label
            if p.link_style == "label"
            else re.sub(r"^[a-z]+://", "", link.url)
        )
        parts.append(_href(link.url, shown))
    return " | ".join(parts)


def _entry(left: str, right: str) -> str:
    entry = rf"\vspace{{3pt}}\textbf{{{esc(left)}}}"
    if right:
        entry += rf"\hfill {esc(right)}"
    return entry + r"\par\nopagebreak[4]"


def build_tex(
    profile: Profile,
    bullets: list[Bullet],
    bank: BulletBank,
    jd_terms: list[str],
    out: str,
    page: str = "A4",
    pt: int = 10,
) -> None:
    lines = [
        _preamble(page, pt),
        r"\begin{document}",
        r"\begin{center}",
        rf"{{\LARGE\bfseries {esc(profile.name)}}}\\[3pt]",
        _contact(profile),
        r"\end{center}",
    ]

    def section(title: str) -> None:
        lines.append(rf"\section*{{{esc(title)}}}")

    if profile.summary:
        section("Summary")
        lines.append(esc(profile.summary) + r"\par")

    skill_lines = _skill_lines(profile, bank, jd_terms)
    if skill_lines:
        section("Technical Skills")
        for label, items in skill_lines:
            lines.append(rf"\textbf{{{esc(label)}:}} {esc(', '.join(items))}\par")

    order: dict[tuple[str, tuple[str, str]], int] = {}
    for bullet in bank.bullets:
        order.setdefault(
            (bullet.section, _gkey(bullet)),
            len(order),
        )
    ordered = sorted(
        bullets,
        key=lambda bullet: order.get((bullet.section, _gkey(bullet)), 10**6),
    )

    warned: set[tuple[str, str]] = set()
    for section_name in SECTION_ORDER:
        items = [bullet for bullet in ordered if bullet.section == section_name]
        if not items:
            continue
        section(SECTION_TITLES[section_name])
        current: tuple[str, str] | None = None
        open_list = False
        for bullet in items:
            group = _gkey(bullet)
            if group != current:
                if open_list:
                    lines.append(r"\end{itemize}")
                current = group
                meta = _meta(profile, bullet)
                if meta is None and group not in warned:
                    warned.add(group)
                    print(
                        f"  note: no profile entry for {group}, "
                        "using a default header with no dates"
                    )
                lines.append(
                    _entry(
                        _header_text(bullet, meta),
                        meta.dates if meta else "",
                    )
                )
                lines.append(r"\begin{itemize}")
                open_list = True
            text = esc(bullet.text)
            lines.append(r"\item " + ("{}" + text if text.startswith("[") else text))
        if open_list:
            lines.append(r"\end{itemize}")

    if profile.education:
        section("Education")
        for education in profile.education:
            lines.append(_entry(education.institution, education.dates))
            detail = (
                f" | {education.detail}" if education.detail else ""
            )
            lines.append(esc(education.degree + detail) + r"\par")

    lines.append(r"\end{document}")
    output = Path(out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _tex_compiler() -> tuple[str, str] | None:
    tectonic = shutil.which("tectonic")
    if not tectonic:
        local_tectonic = Path.home() / ".local" / "bin" / "tectonic"
        if local_tectonic.is_file():
            tectonic = str(local_tectonic)
    if tectonic:
        return "tectonic", tectonic
    pdflatex = shutil.which("pdflatex")
    if pdflatex:
        return "pdflatex", pdflatex
    return None


def count_pages_tex(tex_path: str) -> int | None:
    compiler = _tex_compiler()
    if compiler is None:
        print("  page count unavailable: install Tectonic or pdflatex")
        return None
    engine, executable = compiler
    try:
        with tempfile.TemporaryDirectory() as directory:
            command = (
                [
                    executable,
                    "-interaction=nonstopmode",
                    "-halt-on-error",
                    "-output-directory",
                    directory,
                    tex_path,
                ]
                if engine == "pdflatex"
                else [
                    executable,
                    "--untrusted",
                    "--outdir",
                    directory,
                    tex_path,
                ]
            )
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                timeout=180,
            )
            pdf_path = Path(directory) / (Path(tex_path).stem + ".pdf")
            return len(PdfReader(str(pdf_path)).pages)
    except subprocess.CalledProcessError as error:
        output = error.stderr or error.stdout or b""
        if isinstance(output, bytes):
            output = output.decode(errors="replace")
        diagnostic = next(
            (line.strip() for line in reversed(output.splitlines()) if line.strip()),
            "",
        )
        suffix = f": {diagnostic[-300:]}" if diagnostic else ""
        print(f"  {engine} compilation failed{suffix}")
        return None
    except (OSError, subprocess.SubprocessError, PdfReadError) as error:
        print(f"  could not measure pages ({type(error).__name__}: {error})")
        return None


def build_fit_tex(
    profile: Profile,
    bullets: list[Bullet],
    bank: BulletBank,
    jd_terms: list[str],
    out: str,
    gains: dict[str, float],
    locked=(),
    max_pages: int = 1,
    page: str = "A4",
    candidates: list[Bullet] | None = None,
    max_bullets: dict[str, int] | None = None,
):
    """Measure the resume, then add priority bullets that still fit."""
    if _tex_compiler() is None:
        raise RuntimeError(
            "Cannot verify the resume page count. Install Tectonic or "
            "pdflatex; no resume file was written."
        )

    current, dropped = list(bullets), []

    with tempfile.TemporaryDirectory() as directory:
        trial_out = str(Path(directory) / Path(out).name)

        def measure(items: list[Bullet]) -> int:
            build_tex(profile, items, bank, jd_terms, trial_out, page=page)
            pages = count_pages_tex(trial_out)
            if pages is None:
                raise RuntimeError(
                    "Could not verify the resume page count; no resume "
                    "file was written."
                )
            return pages

        pages = measure(current)
        while pages > max_pages:
            removable = [
                bullet
                for bullet in current
                if bullet.id in gains and bullet.id not in locked
            ]
            if not removable:
                raise RuntimeError(
                    f"Resume content cannot fit within {max_pages} page(s); "
                    "no resume file was written."
                )
            victim = min(
                removable,
                key=lambda bullet: (gains[bullet.id], -len(bullet.text)),
            )
            current.remove(victim)
            dropped.append(victim.id)
            pages = measure(current)

        counts: dict[str, int] = {}
        for bullet in current:
            counts[bullet.section] = counts.get(bullet.section, 0) + 1
        included = {bullet.id for bullet in current}
        for candidate in candidates or []:
            if candidate.id in included:
                continue
            cap = (max_bullets or {}).get(candidate.section)
            if cap is not None and counts.get(candidate.section, 0) >= cap:
                continue
            trial = [*current, candidate]
            trial_pages = measure(trial)
            if trial_pages <= max_pages:
                current = trial
                included.add(candidate.id)
                counts[candidate.section] = counts.get(candidate.section, 0) + 1
            else:
                print(
                    f"  skipped [{candidate.id}]: it would exceed the "
                    f"{max_pages}-page limit"
                )

        pages = measure(current)
        if pages > max_pages:
            raise RuntimeError(
                f"Resume content cannot fit within {max_pages} page(s); "
                "no resume file was written."
            )

    build_tex(profile, current, bank, jd_terms, out, page=page)
    return pages, dropped, current
