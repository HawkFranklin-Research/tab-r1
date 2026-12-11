"""Convert the Springer Nature submission manuscript into the Elsevier CAS (single-column) layout for EAAI.

Reads  ../springer_nature/submission/manuscript.tex  (the single source of text; nothing is rewritten except the front matter,
the bibliography call and the closing declarations that Elsevier asks for) and writes, in manuscript/:
    manuscript.tex / .pdf               anonymised ("manuscript without author details"), the file to upload for review
    manuscript_with_authors.tex / .pdf  same text with authors, affiliations and credit statements, for the record
    manuscript_source.zip               LaTeX source of the anonymised manuscript
and title_page.docx / .pdf and declaration_of_competing_interests.docx next to this script.
The anonymised file is checked for names, affiliations and repository links, in the source and in the PDF.
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

HERE = Path(__file__).resolve().parent
MS = HERE / "manuscript"
SPRINGER = HERE.parent / "springer_nature"
SOURCE = SPRINGER / "submission" / "manuscript.tex"

# Reuse the wording and the leak list of the Springer double-blind version so both anonymised files say the same thing.
spec = importlib.util.spec_from_file_location("make_double_blind", SPRINGER / "make_double_blind.py")
blind = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blind)

TITLE = "Reusability report: Tabular foundation models lead in cancer survival prediction"
SHORT_TITLE = "Tabular foundation models in cancer survival prediction"
HIGHLIGHTS = [
    "TabPFN's benchmark advantage reproduces on its own datasets under a simpler protocol",
    "Four TabPFN versions and TabFM were tested on 3,238 patients across 400 test sets",
    "Within single cancers, no two nonlinear models differed significantly",
    "Pooling raised ROC AUC, but tree ensembles and cancer-type controls matched it",
    "Within a cancer, pooled training gave no consistent benefit to any model",
]
AFFILIATIONS = {
    1: ("HawkFranklin Research", "", "", "", "", "India"),
    2: ("Department of Zoology, The University of Burdwan", "", "Purba Bardhaman", "713104", "West Bengal", "India"),
    3: ("Primary Health Centre Dehri", "", "Valsad", "396170", "Gujarat", "India"),
    4: ("Medical College Baroda and SSG Hospital", "", "Vadodara", "390001", "Gujarat", "India"),
    5: ("Department of Zoology, Bethune College", "", "Kolkata", "700006", "West Bengal", "India"),
}
# (given names, surname, affiliation numbers, CRediT roles taken from the Author contributions paragraph of the manuscript)
AUTHORS = [
    ("Vatsal Pravinbhai", "Patel", [1], ["Conceptualization", "Investigation", "Formal analysis", "Writing - original draft"]),
    ("Satya Prakash", "Mohanty", [1], ["Conceptualization", "Investigation", "Formal analysis", "Writing - original draft"]),
    ("Bikram", "Bhakat", [2], ["Visualization", "Writing - review & editing"]),
    ("AbhijeetKumar Pravinkumar", "Patel", [1, 3], ["Visualization", "Writing - review & editing"]),
    ("Yash Jayeshbhai", "Patel", [1, 4], ["Visualization", "Writing - review & editing"]),
    ("Ananya", "Pal", [1, 5], ["Visualization", "Writing - review & editing", "Funding acquisition"]),
]
EMAIL = "vatsal1@hawkfranklin.in"
FUNDING = ("This work was funded entirely by internal resources of the authors' institution, with no external funding. "
           "There are no further acknowledgements.")
GENAI = ("During the preparation of this work the authors used language-model assistance for code development, editing and "
         "reproducibility checks. After using it, the authors reviewed and edited the content as needed and take full "
         "responsibility for the content of the publication.")
INTERESTS = "The authors declare that they have no known competing financial interests or personal relationships that could have appeared to influence the work reported in this paper."


def argument(text: str, command: str) -> str:
    start = index = re.search(re.escape(command) + r"\{", text).end()
    depth = 1
    while depth:
        depth += (text[index] == "{" and text[index - 1] != "\\") - (text[index] == "}" and text[index - 1] != "\\")
        index += 1
    return text[start:index - 1]


def body_of(text: str, anonymise: bool) -> str:
    body = text.split(r"\maketitle", 1)[1].replace(r"\raggedbottom", "", 1)
    # drop the inlined reference list; the .bib file and the Elsevier style produce it
    body = re.sub(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}\n?", "", body, flags=re.S)
    # Elsevier author-year citations belong before the full stop: "...model.\citep{x}" -> "...model \citep{x}."
    body = re.sub(r"([.,;])(\\citep\{[^}]*\})", r" \2\1", body)
    body = body.replace(r"\begin{figure}[p]" + "\n" + r"\section*{Figures and legends}", r"\begin{figure}[p]" + "\n" + r"\section*{Figures and legends}")
    contributions = re.search(r"\\section\*\{Author contributions\}\n[^\n]+\n\n?", body)
    body = body.replace(contributions.group(0), "")
    body = re.sub(r"\\section\*\{Competing interests\}\n[^\n]+",
                  lambda m: r"\section*{Declaration of competing interest}" + "\n" + INTERESTS + "\n\n"
                  r"\section*{Declaration of generative AI and AI-assisted technologies in the manuscript preparation process}" + "\n" + GENAI + "\n\n"
                  r"\bibliographystyle{cas-model2-names}" + "\n" + r"\bibliography{references}", body)
    if anonymise:
        if len(blind.METHODS_LINK.findall(body)) != 1:
            raise SystemExit("the Methods repository sentence changed; update make_double_blind.METHODS_LINK")
        body = blind.METHODS_LINK.sub(blind.METHODS_BLIND, body)
        body = blind.replace_section(body, "Data availability", blind.DATA_BLIND)
        body = blind.replace_section(body, "Code availability", blind.CODE_BLIND)
    return body


def front(text: str, anonymise: bool) -> str:
    title = argument(text, r"\title")
    assert title == TITLE, "title changed in the source manuscript; update TITLE"
    abstract = argument(text, r"\abstract")
    keywords = " \\sep ".join(k.strip() for k in argument(text, r"\keywords").split(";"))
    out = [r"\documentclass[a4paper,fleqn]{cas-sc}",
           r"\usepackage[authoryear,longnamesfirst]{natbib}",
           r"\usepackage{placeins}", r"\usepackage{url}", r"\setlength{\emergencystretch}{3em}", r"\raggedbottom"]
    if anonymise:
        out.append(r"\hypersetup{hidelinks,pdfauthor={},pdfcreator={},pdfsubject={}}")
    else:
        out.append(r"\hypersetup{hidelinks}")
    out += [r"\begin{document}", r"\let\WriteBookmarks\relax", r"\def\floatpagepagefraction{1}", r"\def\textpagefraction{.001}",
            rf"\shorttitle{{{SHORT_TITLE}}}", r"\shortauthors{}" if anonymise else r"\shortauthors{Patel et al.}",
            rf"\title [mode = title]{{{title}}}"]
    if not anonymise:
        for number, (given, surname, affs, roles) in enumerate(AUTHORS, start=1):
            out.append(rf"\author[{','.join(map(str, affs))}]{{{given} {surname}}}")
            if number == 1:
                out += [r"\cormark[1]", rf"\ead{{{EMAIL}}}"]
            out.append(rf"\credit{{{', '.join(roles)}}}")
        for n, (org, line, city, post, state, country) in AFFILIATIONS.items():
            out.append(rf"\affiliation[{n}]{{organization={{{org}}}, city={{{city}}}, postcode={{{post}}}, state={{{state}}}, country={{{country}}}}}")
        out.append(r"\cortext[1]{Corresponding author}")
    out += [r"\begin{abstract}", abstract, r"\end{abstract}", r"\begin{highlights}",
            *[rf"\item {h}" for h in HIGHLIGHTS], r"\end{highlights}", r"\begin{keywords}", keywords, r"\end{keywords}", r"\maketitle"]
    return "\n".join(out) + "\n"


def compile_tex(name: str) -> None:
    subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", f"{name}.tex"], cwd=MS, check=True,
                   stdout=subprocess.DEVNULL)


def title_page() -> None:
    doc = Document()
    for s in doc.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Pt(72)
    doc.styles["Normal"].font.name, doc.styles["Normal"].font.size = "Arial", Pt(10.5)

    def para(text: str, bold: bool = False, size: float | None = None, align=None) -> None:
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        if size:
            run.font.size = Pt(size)
        if align is not None:
            p.alignment = align

    para("Title page", True, 9)
    para(TITLE, True, 15)
    names = ", ".join(f"{g} {s}" + "".join(f"{'ᵃᵇᶜᵈᵉ'[n - 1]}" for n in a) + ("*" if i == 0 else "")
                      for i, (g, s, a, _) in enumerate(AUTHORS))
    para(names, False, 11)
    for n, (org, line, city, post, state, country) in AFFILIATIONS.items():
        parts = [org, ", ".join(x for x in (city, state) if x), post, country]
        para(f"{'ᵃᵇᶜᵈᵉ'[n - 1]} " + ", ".join(p for p in parts if p))
    para(f"* Corresponding author: Vatsal Pravinbhai Patel, {EMAIL}", False)
    para("CRediT authorship contribution statement", True)
    for g, s, _, roles in AUTHORS:
        para(f"{g} {s}: {'; '.join(roles)}.")
    para("Declaration of competing interest", True)
    para(INTERESTS)
    para("Funding and acknowledgements", True)
    para(FUNDING)
    para("Declaration of generative AI and AI-assisted technologies in the manuscript preparation process", True)
    para(GENAI)
    doc.core_properties.title = "Title page"
    doc.core_properties.author = "Vatsal Pravinbhai Patel"
    doc.save(HERE / "title_page.docx")

    declaration = Document()
    declaration.styles["Normal"].font.name, declaration.styles["Normal"].font.size = "Arial", Pt(11)
    declaration.add_heading("Declaration of interests", level=1)
    declaration.add_paragraph("☒ " + INTERESTS)
    declaration.add_paragraph("☐ The authors declare the following financial interests/personal relationships which may be considered as "
                              "potential competing interests:")
    declaration.core_properties.author = "Vatsal Pravinbhai Patel"
    declaration.save(HERE / "declaration_of_competing_interests.docx")
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "title_page.docx"], cwd=HERE, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    for highlight in HIGHLIGHTS:
        assert len(highlight) <= 85, (len(highlight), highlight)
    text = SOURCE.read_text()
    for given, surname, *_ in AUTHORS:
        assert surname in text and given.split()[0] in text, (given, surname)

    (MS / "manuscript_with_authors.tex").write_text(front(text, False) + body_of(text, False))
    anonymous = front(text, True) + body_of(text, True)
    leaks = [s for s in blind.IDENTIFYING if s in anonymous] + [m.group(0) for m in re.finditer(r"\bPatel\b|\bPal\b", anonymous)]
    if leaks:
        raise SystemExit(f"identifying strings remain in the anonymised manuscript: {sorted(set(leaks))}")
    (MS / "manuscript.tex").write_text(anonymous)

    used = set(re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", anonymous))
    for pdf in MS.glob("figures/*/*.pdf"):
        if str(pdf.relative_to(MS)) not in used:
            pdf.unlink()
    for name in ("manuscript", "manuscript_with_authors"):
        compile_tex(name)
    info = subprocess.run(["pdfinfo", "manuscript.pdf"], cwd=MS, capture_output=True, text=True).stdout
    shown = subprocess.run(["pdftotext", "manuscript.pdf", "-"], cwd=MS, capture_output=True, text=True).stdout
    pdf_leaks = [s for s in blind.IDENTIFYING[:24] if s in info or s in shown]
    if pdf_leaks:
        raise SystemExit(f"identifying strings remain in manuscript.pdf: {pdf_leaks}")

    with zipfile.ZipFile(MS / "manuscript_source.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("manuscript.tex", "cas-sc.cls", "cas-common.sty", "cas-model2-names.bst", "references.bib", "manuscript.bbl"):
            z.write(MS / name, name)
        for figure in sorted(used):
            z.write(MS / figure, figure)
    title_page()
    print("EAAI manuscript, title page and declaration written; anonymised files passed the leak checks")


if __name__ == "__main__":
    main()
