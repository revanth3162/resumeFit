import shutil
import subprocess
import tempfile
import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Inches, Mm, Pt, RGBColor
from pypdf import PdfReader

from .models import Bullet, BulletBank
from .profile import EntryMeta, Profile
from .versions import has_term

SECTION_ORDER = ["experience", "project", "publication", "other"]
SECTION_TITLES = {
    "experience": "Experience",
    "project": "Projects",
    "publication": "Publications",
    "other": "Additional",
}
_PPR_AFTER_BORDER = (
    "w:shd",
    "w:tabs",
    "w:suppressAutoHyphens",
    "w:kinsoku",
    "w:wordWrap",
    "w:overflowPunct",
    "w:topLinePunct",
    "w:autoSpaceDE",
    "w:autoSpaceDN",
    "w:bidi",
    "w:adjustRightInd",
    "w:snapToGrid",
    "w:spacing",
    "w:ind",
    "w:contextualSpacing",
    "w:mirrorIndents",
    "w:suppressOverlap",
    "w:jc",
    "w:textDirection",
    "w:textAlignment",
    "w:textboxTightWrap",
    "w:outlineLvl",
    "w:divId",
    "w:cnfStyle",
    "w:rPr",
    "w:sectPr",
    "w:pPrChange",
)


def _set_font(style, font: str, size: float) -> None:
    style.font.name = font
    style.font.size = Pt(size)
    rf = style.element.rPr.rFonts
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        rf.attrib.pop(qn(attr), None)
    rf.set(qn("w:eastAsia"), font)


def _plain_black(style) -> None:
    style.font.color.rgb = RGBColor(0, 0, 0)
    color = style.element.rPr.find(qn("w:color"))
    if color is not None:
        for attr in ("w:themeColor", "w:themeShade", "w:themeTint"):
            color.attrib.pop(qn(attr), None)


def _bottom_border(paragraph) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (
        ("w:val", "single"),
        ("w:sz", "6"),
        ("w:space", "1"),
        ("w:color", "000000"),
    ):
        bottom.set(qn(key), value)
    border.append(bottom)
    p_pr.insert_element_before(border, *_PPR_AFTER_BORDER)


def _heading(doc, text: str) -> None:
    _bottom_border(doc.add_paragraph(text, style="Heading 1"))


def _entry_header(doc, left: str, right: str, width: int) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.tab_stops.add_tab_stop(
        Emu(width), WD_TAB_ALIGNMENT.RIGHT
    )
    paragraph.add_run(left).bold = True
    if right:
        paragraph.add_run("\t" + right)


def _gkey(bullet: Bullet) -> tuple[str, str]:
    if bullet.section == "experience":
        return bullet.company, bullet.role
    return bullet.project or bullet.company, bullet.role


def _meta(profile: Profile, bullet: Bullet) -> EntryMeta | None:
    key = (
        f"{bullet.company}|{bullet.role}"
        if bullet.section == "experience"
        else bullet.project or bullet.company
    )
    return next((entry for entry in profile.entries if entry.key == key), None)


def _header_text(bullet: Bullet, meta: EntryMeta | None) -> str:
    if meta and meta.title:
        return meta.title
    if bullet.section == "experience":
        return f"{bullet.role} | {bullet.company}"
    name = bullet.project or bullet.company
    return f"{name} | {meta.subtitle}" if meta and meta.subtitle else name


def _skill_lines(
    profile: Profile, bank: BulletBank, jd_terms: list[str]
) -> list[tuple[str, list[str]]]:
    def rank(skill: str) -> int:
        return 0 if any(has_term(term, skill) for term in jd_terms) else 1

    def classify(skill: str) -> str:
        skill_tokens = set(re.findall(r"[a-z0-9+#]+", skill.lower()))

        normalized = skill.lower()
        families = [
            (
                ("devops", "observability"),
                (
                    "docker", "kubernetes", "helm", "terraform", "ansible",
                    "jenkins", "ci/cd", "ci cd", "grafana", "monitor",
                    "aws", "azure", "gcp", "ecs", "vault", "deploy",
                    "teamcity", "autosys", "linux",
                ),
            ),
            (
                ("database", "data"),
                (
                    "sql", "postgres", "mysql", "oracle", "mongo",
                    "redis", "cassandra", "dynamo", "liquibase",
                    "database", "parquet", "trino", "warehouse",
                ),
            ),
            (
                ("backend", "technology", "framework"),
                (
                    "spring", "kafka", "rest", "api", "microservice",
                    "server", "event", "cache", "grpc", "graphql",
                    "node", "django", "flask", "react",
                ),
            ),
            (
                ("programming", "language"),
                (
                    "java", "kotlin", "python", "typescript", "javascript",
                    "scala", "golang", "go ", "c++", "c#", "ruby",
                    "rust", "php", "swift",
                ),
            ),
        ]
        for labels, terms in families:
            if any(term in normalized for term in terms):
                for keyword in labels:
                    for label in profile.skill_groups:
                        if keyword in label.lower():
                            return label

        existing_labels = list(profile.skill_groups)
        if not existing_labels:
            return "Skills"
        return max(
            existing_labels,
            key=lambda label: sum(
                1
                for item in profile.skill_groups[label]
                if any(
                    token in skill_tokens
                    for token in re.findall(r"[a-z0-9+#]+", item.lower())
                )
            ),
        )

    if not profile.skill_groups:
        return (
            [("Skills", sorted(bank.skills_inventory, key=rank))]
            if bank.skills_inventory
            else []
        )
    lines = [
        (label, sorted(items, key=rank))
        for label, items in profile.skill_groups.items()
    ]
    flat = [
        item.lower()
        for items in profile.skill_groups.values()
        for item in items
    ]
    classified = {label: set(items) for label, items in lines}
    for skill in bank.skills_inventory:
        if any(has_term(skill, item) for item in flat):
            continue
        label = classify(skill)
        if label not in classified:
            classified[label] = set()
        classified[label].add(skill)

    lines = [
        (label, sorted(classified[label], key=rank))
        for label in profile.skill_groups
        if classified.get(label)
    ]
    return lines


def build_docx(
    profile: Profile,
    bullets: list[Bullet],
    bank: BulletBank,
    jd_terms: list[str],
    out: str,
    page: str = "A4",
    font: str = "Arial",
    size: float = 10.0,
) -> None:
    doc = Document()
    section = doc.sections[0]
    if page.upper() == "LETTER":
        section.page_width, section.page_height = Inches(8.5), Inches(11)
    else:
        section.page_width, section.page_height = Mm(210), Mm(297)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Inches(0.75))
    width = int(section.page_width - section.left_margin - section.right_margin)

    normal = doc.styles["Normal"]
    _set_font(normal, font, size)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0
    heading_style = doc.styles["Heading 1"]
    _set_font(heading_style, font, size + 1.5)
    heading_style.font.bold = True
    heading_style.font.all_caps = True
    _plain_black(heading_style)
    heading_style.paragraph_format.space_before = Pt(8)
    heading_style.paragraph_format.space_after = Pt(3)
    heading_style.paragraph_format.keep_with_next = True
    bullet_style = doc.styles["List Bullet"]
    _set_font(bullet_style, font, size)
    bullet_style.paragraph_format.space_after = Pt(1.5)

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    name_run = paragraph.add_run(profile.name)
    name_run.bold = True
    name_run.font.size = Pt(size + 8)
    contact = " | ".join(
        item
        for item in [
            profile.location,
            profile.phone,
            profile.email,
            *(link.url for link in profile.links),
        ]
        if item
    )
    contact_paragraph = doc.add_paragraph(contact)
    contact_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    if profile.summary:
        _heading(doc, "Summary")
        doc.add_paragraph(profile.summary)

    lines = _skill_lines(profile, bank, jd_terms)
    if lines:
        _heading(doc, "Technical Skills")
        for label, items in lines:
            skill_paragraph = doc.add_paragraph()
            skill_paragraph.add_run(f"{label}: ").bold = True
            skill_paragraph.add_run(", ".join(items))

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
        _heading(doc, SECTION_TITLES[section_name])
        current = None
        for bullet in items:
            group = _gkey(bullet)
            if group != current:
                current = group
                meta = _meta(profile, bullet)
                if meta is None and group not in warned:
                    warned.add(group)
                    print(
                        f"  note: no profile entry for {group}, "
                        "using a default header with no dates"
                    )
                _entry_header(
                    doc,
                    _header_text(bullet, meta),
                    meta.dates if meta else "",
                    width,
                )
            doc.add_paragraph(bullet.text, style="List Bullet")

    if profile.education:
        _heading(doc, "Education")
        for education in profile.education:
            _entry_header(doc, education.institution, education.dates, width)
            doc.add_paragraph(
                education.degree
                + (f" | {education.detail}" if education.detail else "")
            )

    doc.core_properties.author = profile.name
    doc.core_properties.title = f"{profile.name} - Resume"
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)


def _soffice() -> str | None:
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for path in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ):
        if Path(path).exists():
            return path
    return None


def count_pages(docx_path: str) -> int | None:
    executable = _soffice()
    if not executable:
        return None
    try:
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    executable,
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    directory,
                    docx_path,
                ],
                check=True,
                capture_output=True,
                timeout=120,
            )
            pdf_path = Path(directory) / (Path(docx_path).stem + ".pdf")
            return len(PdfReader(str(pdf_path)).pages)
    except Exception as error:
        print(f"  could not measure pages ({type(error).__name__})")
        return None


def build_fit(
    profile,
    bullets,
    bank,
    jd_terms,
    out,
    gains: dict[str, float],
    locked=(),
    max_pages: int = 1,
    page: str = "A4",
):
    """Build and measure the resume, removing the lowest-gain bullet until it fits."""
    current, dropped = list(bullets), []
    while True:
        build_docx(profile, current, bank, jd_terms, out, page=page)
        pages = count_pages(out)
        if pages is None or pages <= max_pages:
            return pages, dropped, current
        removable = [
            bullet
            for bullet in current
            if bullet.id in gains and bullet.id not in locked
        ]
        if not removable:
            return pages, dropped, current
        victim = min(removable, key=lambda bullet: (gains[bullet.id], -len(bullet.text)))
        current.remove(victim)
        dropped.append(victim.id)


def verify_text(out: str, bullets: list[Bullet]) -> list[str]:
    text = "\n".join(paragraph.text for paragraph in Document(out).paragraphs)
    return [bullet.id for bullet in bullets if bullet.text not in text]
