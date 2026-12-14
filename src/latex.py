import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from pypdf import PdfReader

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
            r"\input{glyphtounicode}",
            r"\pdfgentounicode=1",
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


def _contact(profile: Profile) -> str:
    parts = [esc(item) for item in (profile.location, profile.phone) if item]
    if profile.email:
        parts.append(_href("mailto:" + profile.email, profile.email))
    parts.extend(_href(link) for link in profile.links)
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


def count_pages_tex(tex_path: str) -> int | None:
    executable = shutil.which("pdflatex")
    if not executable:
        return None
    try:
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    executable,
                    "-interaction=nonstopmode",
                    "-halt-on-error",
                    "-output-directory",
                    directory,
                    tex_path,
                ],
                check=True,
                capture_output=True,
                timeout=120,
            )
            pdf_path = Path(directory) / (Path(tex_path).stem + ".pdf")
            return len(PdfReader(str(pdf_path)).pages)
    except Exception as error:
        print(f"  could not measure pages ({type(error).__name__})")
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
):
    """Build and measure the resume, removing the lowest-gain bullet until it fits."""
    current, dropped = list(bullets), []
    while True:
        build_tex(profile, current, bank, jd_terms, out, page=page)
        pages = count_pages_tex(out)
        if pages is None or pages <= max_pages:
            return pages, dropped, current
        removable = [
            bullet
            for bullet in current
            if bullet.id in gains and bullet.id not in locked
        ]
        if not removable:
            return pages, dropped, current
        victim = min(
            removable,
            key=lambda bullet: (gains[bullet.id], -len(bullet.text)),
        )
        current.remove(victim)
        dropped.append(victim.id)
