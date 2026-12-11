"""EAAI portal copy and cover letter. Portal text = the NMI portal copy with the journal fields, the availability statements
(anonymised wording, as in the manuscript) and Elsevier's extra fields changed; the cover letter is built from cover_letter_portal.txt."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

HERE = Path(__file__).resolve().parent
PORTAL, LETTER = HERE / "portal", HERE / "cover_letter"
SPRINGER_COPY = HERE.parent / "springer_nature" / "portal" / "portal_copy.txt"

import make_eaai as e  # wording, highlights, funding and AI statement shared with the manuscript build


def plain(tex: str) -> str:
    tex = re.sub(r"\\href\{[^{}]*\}\{([^{}]*)\}", r"\1", tex)
    return re.sub(r"\s+", " ", tex.replace("\\", "")).strip()


def portal() -> None:
    text = SPRINGER_COPY.read_text()
    text = text.replace("== TARGET JOURNAL ==\nNature Machine Intelligence", "== TARGET JOURNAL ==\nEngineering Applications of Artificial Intelligence")
    text = text.replace("== PROPOSED ARTICLE TYPE ==\nReusability Report", "== PROPOSED ARTICLE TYPE ==\nResearch article")
    text = text.replace("Submission portal copy from the current reusability report.", "Submission portal copy (EAAI) from the current reusability report.")
    for heading, blind in (("DATA AVAILABILITY", e.blind.DATA_BLIND), ("CODE AVAILABILITY", e.blind.CODE_BLIND)):
        text = re.sub(rf"(== {heading} ==\n)[^\n]+", lambda m: m.group(1) + plain(blind), text)
    text = text.replace("== COMPETING INTERESTS ==\nThe authors declare no competing interests.",
                        "== COMPETING INTERESTS ==\n" + e.INTERESTS)
    text = text.rstrip("\n") + (
        "\n\n== HIGHLIGHTS (3-5 bullets, at most 85 characters each) ==\n" + "\n".join(e.HIGHLIGHTS) +
        "\n\n== FUNDING AND ACKNOWLEDGEMENTS ==\n" + e.FUNDING +
        "\n\n== DECLARATION OF GENERATIVE AI ==\n" + e.GENAI + "\n")
    (PORTAL / "portal_copy.txt").write_text(text)
    (PORTAL / "highlights.txt").write_text("\n".join(e.HIGHLIGHTS) + "\n")
    leftovers = [s for s in ("Nature Machine", "Reusability Report", "tab-r1", "GitHub") if s in text.split("== DATA AVAILABILITY ==")[1]]
    assert not leftovers, leftovers


def letter() -> None:
    document = Document()
    for s in document.sections:
        s.page_width, s.page_height = Inches(8.27), Inches(11.69)      # A4, as for the Elsevier submission
        s.top_margin = s.bottom_margin = Inches(0.8)
        s.left_margin = s.right_margin = Inches(1.0)
    style = document.styles["Normal"]
    style.font.name, style.font.size = "Arial", Pt(10)
    style.font.color.rgb = RGBColor(0, 0, 0)
    style.paragraph_format.space_after = Pt(6)
    style.paragraph_format.line_spacing = 1.08
    blocks = (LETTER / "cover_letter_portal.txt").read_text().strip().split("\n\n")
    for i, block in enumerate(blocks):
        p = document.add_paragraph()
        if i == 0:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if i >= len(blocks) - 3 or block.startswith("Re: "):
            p.paragraph_format.keep_with_next = i < len(blocks) - 1
        if i == len(blocks) - 1:
            p.paragraph_format.space_before = Pt(14)
        for j, line in enumerate(block.splitlines()):
            if j:
                p.add_run().add_break()
            run = p.add_run(line)
            run.bold = block.startswith("Re: ")
    document.core_properties.title = "Cover letter for the cancer multiomics reusability report"
    document.core_properties.author = "Vatsal Pravinbhai Patel"
    document.save(LETTER / "cover_letter.docx")
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "cover_letter.docx"], cwd=LETTER, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    portal()
    letter()
    print("portal_copy.txt, highlights.txt and cover letter written")
