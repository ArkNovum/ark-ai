"""Generadores de documentos reales (DOCX, PPTX, XLSX, PDF) a partir de texto con formato Markdown sencillo.

Formato de entrada que entiende el asistente (lo mismo para todos los formatos):
    # Título               -> título del documento / diapositiva de portada
    ## Sección             -> encabezado de sección / nueva diapositiva / nueva hoja de cálculo
    ### Subsección
    - viñeta   1. numerada -> listas
    | a | b |              -> tabla
    **negrita** *cursiva*  -> énfasis
    ---                    -> separador (en PPTX: nueva diapositiva)
    > texto                -> en PPTX, notas del orador

Cada generador usa su biblioteca profesional si está instalada (python-docx, python-pptx, openpyxl,
reportlab). Sin ellas, DOCX/PDF/ODT usan el escritor mínimo de `documents.py` y PPTX/XLSX piden instalarlas.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import dataclass, field

GOLD = "D4AF37"
INK = "15151A"
GREY = "5A5F6B"


class MissingLibrary(ValueError):
    """Falta una biblioteca opcional; el mensaje dice cómo instalarla."""


@dataclass
class Block:
    kind: str  # h | p | ul | ol | table | code | hr | note
    level: int = 0
    text: str = ""
    items: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)


_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def parse(content: str) -> list[Block]:
    blocks: list[Block] = []
    lines = content.replace("\r\n", "\n").split("\n")
    i = 0
    para: list[str] = []

    def flush() -> None:
        if para:
            blocks.append(Block("p", text=" ".join(x.strip() for x in para)))
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            flush()
        elif s.startswith("```"):
            flush()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            blocks.append(Block("code", text="\n".join(code)))
        elif re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            flush()
            blocks.append(Block("hr"))
        elif m := re.match(r"^(#{1,4})\s+(.*)$", s):
            flush()
            blocks.append(Block("h", level=len(m.group(1)), text=m.group(2).strip()))
        elif s.startswith(">"):
            flush()
            blocks.append(Block("note", text=s.lstrip("> ").strip()))
        elif s.startswith("|") and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            flush()
            rows = [_cells(s)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            i -= 1
            blocks.append(Block("table", rows=rows))
        elif re.match(r"^[-*•]\s+", s):
            flush()
            items = []
            while i < len(lines) and re.match(r"^\s*[-*•]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*•]\s+", "", lines[i]).strip())
                i += 1
            i -= 1
            blocks.append(Block("ul", items=items))
        elif re.match(r"^\d+[.)]\s+", s):
            flush()
            items = []
            while i < len(lines) and re.match(r"^\s*\d+[.)]\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+[.)]\s+", "", lines[i]).strip())
                i += 1
            i -= 1
            blocks.append(Block("ol", items=items))
        else:
            para.append(line)
        i += 1
    flush()
    return blocks


_INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`)")


def runs(text: str) -> list[tuple[str, str]]:
    """Divide en (texto, estilo) con estilo '', 'b', 'i' o 'c' (código)."""
    out: list[tuple[str, str]] = []
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append((part[2:-2], "b"))
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            out.append((part[1:-1], "c"))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append((part[1:-1], "i"))
        else:
            out.append((part, ""))
    return out


def plain(text: str) -> str:
    return "".join(t for t, _ in runs(text))


def _clean(value: str) -> str:
    """Quita caracteres de control que rompen el XML de los documentos."""
    return "".join(ch for ch in value if ch in "\t\n\r" or ord(ch) >= 32)


# ------------------------------------------------------------------- DOCX
def docx_bytes(content: str) -> bytes:
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml.ns import qn
        from docx.shared import Pt, RGBColor
    except ImportError as e:
        raise MissingLibrary("MISSING-DOCX") from e
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
    for name, size in (("Title", 26), ("Heading 1", 18), ("Heading 2", 14), ("Heading 3", 12)):
        st = doc.styles[name]
        st.font.name = "Calibri"
        st.font.size = Pt(size)
        st.font.color.rgb = RGBColor.from_string(INK)

    def add_runs(par, text: str) -> None:
        for t, style in runs(_clean(text)):
            r = par.add_run(t)
            r.bold = style == "b"
            r.italic = style == "i"
            if style == "c":
                r.font.name = "Consolas"

    blocks = parse(content)
    first_h1 = True
    for b in blocks:
        if b.kind == "h":
            if b.level == 1 and first_h1:
                p = doc.add_paragraph(style="Title")
                add_runs(p, b.text)
                first_h1 = False
            else:
                doc.add_heading(plain(_clean(b.text)), level=min(b.level, 3) if b.level > 1 else 1)
        elif b.kind == "p":
            add_runs(doc.add_paragraph(), b.text)
        elif b.kind in ("ul", "ol"):
            for item in b.items:
                add_runs(doc.add_paragraph(style="List Bullet" if b.kind == "ul" else "List Number"), item)
        elif b.kind == "table" and b.rows:
            width = max(len(r) for r in b.rows)
            t = doc.add_table(rows=len(b.rows), cols=width)
            t.style = "Table Grid"
            for ri, row in enumerate(b.rows):
                for ci in range(width):
                    cell = t.cell(ri, ci)
                    cell.text = ""
                    par = cell.paragraphs[0]
                    add_runs(par, row[ci] if ci < len(row) else "")
                    if ri == 0:
                        for r in par.runs:
                            r.bold = True
            doc.add_paragraph()
        elif b.kind == "code":
            p = doc.add_paragraph()
            r = p.add_run(_clean(b.text))
            r.font.name = "Consolas"
            r.font.size = Pt(9.5)
        elif b.kind == "note":
            p = doc.add_paragraph()
            add_runs(p, b.text)
            for r in p.runs:
                r.italic = True
            p.paragraph_format.left_indent = Pt(18)
        elif b.kind == "hr":
            doc.add_paragraph("─" * 40).alignment = WD_ALIGN_PARAGRAPH.CENTER
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# ------------------------------------------------------------------- PPTX
def pptx_bytes(content: str) -> bytes:
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.enum.text import PP_ALIGN
        from pptx.util import Inches, Pt
    except ImportError as e:
        raise MissingLibrary("MISSING-PPTX") from e

    gold, ink, grey = (RGBColor.from_string(c) for c in (GOLD, INK, GREY))
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    # --- agrupar bloques en diapositivas -------------------------------------------------
    blocks = parse(content)
    deck_title, subtitle = "", ""
    slides: list[dict] = []
    cur: dict | None = None
    for b in blocks:
        if b.kind == "h" and b.level == 1 and not deck_title and not slides:
            deck_title = plain(b.text)
            continue
        if b.kind == "h" and b.level <= 2 or (b.kind == "hr"):
            if b.kind == "hr":
                cur = {"title": "", "bullets": [], "tables": [], "notes": []}
                slides.append(cur)
                continue
            cur = {"title": plain(b.text), "bullets": [], "tables": [], "notes": []}
            slides.append(cur)
            continue
        if cur is None:
            if b.kind == "p" and deck_title and not subtitle:
                subtitle = plain(b.text)
                continue
            cur = {"title": "", "bullets": [], "tables": [], "notes": []}
            slides.append(cur)
        if b.kind == "h":
            cur["bullets"].append(("sub", plain(b.text)))
        elif b.kind == "p":
            cur["bullets"].append(("p", b.text))
        elif b.kind in ("ul", "ol"):
            cur["bullets"] += [("li", t) for t in b.items]
        elif b.kind == "table":
            cur["tables"].append(b.rows)
        elif b.kind == "code":
            cur["bullets"].append(("p", b.text))
        elif b.kind == "note":
            cur["notes"].append(b.text)
    slides = [s for s in slides if s["title"] or s["bullets"] or s["tables"]]
    if not deck_title and slides and not slides[0]["bullets"] and not slides[0]["tables"]:
        deck_title = slides.pop(0)["title"]

    def textbox(slide, x, y, w, h):
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = tb.text_frame
        tf.word_wrap = True
        return tf

    def fill_runs(par, text: str, size: int, color) -> None:
        for t, style in runs(_clean(text)):
            r = par.add_run()
            r.text = t
            r.font.size = Pt(size)
            r.font.bold = style == "b"
            r.font.italic = style == "i"
            r.font.name = "Consolas" if style == "c" else "Calibri"
            r.font.color.rgb = color

    def bar(slide, x, y, w, h, color) -> None:
        shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        shp.fill.solid()
        shp.fill.fore_color.rgb = color
        shp.line.fill.background()

    if deck_title:  # portada
        s = prs.slides.add_slide(blank)
        bg = s.background.fill
        bg.solid()
        bg.fore_color.rgb = ink
        bar(s, 0.9, 2.6, 1.6, 0.08, gold)
        tf = textbox(s, 0.9, 2.8, 11.5, 2.0)
        fill_runs(tf.paragraphs[0], deck_title, 46, RGBColor(255, 255, 255))
        if subtitle:
            p = tf.add_paragraph()
            fill_runs(p, subtitle, 22, gold)

    MAX_LINES = 7
    for data in slides:
        bullets = data["bullets"]
        chunks = [bullets[i:i + MAX_LINES] for i in range(0, len(bullets), MAX_LINES)] or [[]]
        for ci, chunk in enumerate(chunks):
            s = prs.slides.add_slide(blank)
            title = data["title"] + (f" ({ci + 1})" if ci else "")
            bar(s, 0, 0, 13.333, 0.18, gold)
            tf = textbox(s, 0.8, 0.5, 11.7, 1.0)
            fill_runs(tf.paragraphs[0], title or " ", 32, ink)
            bar(s, 0.8, 1.45, 1.2, 0.06, gold)
            body_top = 1.8
            if chunk:
                height = 5.2 if not data["tables"] or ci else 2.6
                tf = textbox(s, 0.8, body_top, 11.7, height)
                first = True
                for kind, text in chunk:
                    par = tf.paragraphs[0] if first else tf.add_paragraph()
                    first = False
                    par.space_after = Pt(10)
                    if kind == "li":
                        fill_runs(par, "•  " + text, 22, ink)
                    elif kind == "sub":
                        fill_runs(par, text, 24, grey)
                        for r in par.runs:
                            r.font.bold = True
                    else:
                        fill_runs(par, text, 20, grey)
            if ci == 0:
                y = body_top + (2.7 if chunk else 0)
                for rows in data["tables"]:
                    if not rows:
                        continue
                    cols = max(len(r) for r in rows)
                    shape = s.shapes.add_table(len(rows), cols, Inches(0.8), Inches(y),
                                               Inches(11.7), Inches(0.45 * len(rows)))
                    for ri, row in enumerate(rows):
                        for cj in range(cols):
                            cell = shape.table.cell(ri, cj)
                            cell.text = ""
                            par = cell.text_frame.paragraphs[0]
                            fill_runs(par, row[cj] if cj < len(row) else "", 16, RGBColor(255, 255, 255) if ri == 0 else ink)
                            if ri == 0:
                                cell.fill.solid()
                                cell.fill.fore_color.rgb = ink
                    y += 0.5 * len(rows) + 0.3
            if data["notes"] and ci == 0:
                s.notes_slide.notes_text_frame.text = _clean("\n".join(data["notes"]))
    if not prs.slides:
        s = prs.slides.add_slide(blank)
        fill_runs(textbox(s, 0.8, 0.8, 11, 1).paragraphs[0], plain(content)[:200] or " ", 28, ink)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


# ------------------------------------------------------------------- XLSX
_FORMULA_OK = re.compile(r"^=[A-Z0-9$+\-*/().,:;\s<>=\"]+$")
_FORMULA_BAD = re.compile(r"(HYPERLINK|WEBSERVICE|IMPORT|CMD|EXEC|DDE|CALL|REGISTER|SHELL|FILTERXML|\bEXTERNAL)", re.I)


def formula_is_safe(text: str) -> bool:
    """Solo se permiten fórmulas de cálculo (SUMA, PROMEDIO...). Nada que abra enlaces, red o programas."""
    return bool(_FORMULA_OK.match(text)) and not _FORMULA_BAD.search(text) and "!" not in text


def _to_number(v: str):
    s = v.strip()
    if re.fullmatch(r"-?(0|[1-9]\d*)", s) and len(s) < 16:
        return int(s)
    if re.fullmatch(r"-?(0|[1-9]\d*)\.\d+", s):
        return float(s)
    return v


def _sheets_from(content: str) -> list[tuple[str, list[list[str]]]]:
    text = content.strip()
    if text[:1] in "[{":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict) and all(isinstance(v, list) for v in data.values()):
            return [(k[:31], _json_rows(v)) for k, v in data.items()]
        if isinstance(data, list):
            return [("Hoja1", _json_rows(data))]
    sheets: list[tuple[str, list[list[str]]]] = []
    name, buf = "Hoja1", []
    for line in text.splitlines():
        if re.match(r"^#{1,2}\s+", line.strip()):
            if buf:
                sheets.append((name, _rows_from_text("\n".join(buf))))
            name, buf = re.sub(r"^#+\s+", "", line.strip())[:31] or "Hoja", []
        else:
            buf.append(line)
    if buf or not sheets:
        sheets.append((name, _rows_from_text("\n".join(buf))))
    return [(n, r) for n, r in sheets if r] or [("Hoja1", [[""]])]


def _json_rows(items: list) -> list[list[str]]:
    if items and all(isinstance(i, dict) for i in items):
        keys = list(dict.fromkeys(k for i in items for k in i))
        return [keys] + [[i.get(k, "") for k in keys] for i in items]
    return [list(i) if isinstance(i, (list, tuple)) else [i] for i in items]


def _rows_from_text(text: str) -> list[list[str]]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    if lines[0].strip().startswith("|"):
        return [_cells(ln) for ln in lines if not _TABLE_SEP.match(ln)]
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines[:5]), delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [row for row in csv.reader(lines, dialect)]


def xlsx_bytes(content: str) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as e:
        raise MissingLibrary("MISSING-XLSX") from e
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for name, rows in _sheets_from(content):
        title = re.sub(r"[\\/*?:\[\]]", "_", name) or "Hoja"
        while title.lower() in used:
            title = (title[:28] + "_2")[:31]
        used.add(title.lower())
        ws = wb.create_sheet(title)
        for r, row in enumerate(rows, 1):
            for c, raw in enumerate(row, 1):
                v = _to_number(raw) if isinstance(raw, str) else raw
                if isinstance(v, str):
                    v = _clean(v)
                cell = ws.cell(row=r, column=c)
                if isinstance(v, str) and v.startswith("=") and not formula_is_safe(v):
                    cell.value = v
                    cell.data_type = "s"  # se guarda como texto: nunca se ejecuta
                else:
                    cell.value = v
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=INK)
            cell.alignment = Alignment(vertical="center")
        ws.freeze_panes = "A2"
        for c in range(1, (ws.max_column or 0) + 1):
            width = max((len(str(ws.cell(row=r, column=c).value or "")) for r in range(1, ws.max_row + 1)), default=8)
            ws.column_dimensions[get_column_letter(c)].width = min(max(width + 3, 10), 60)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def csv_safe(content: str) -> str:
    """Neutraliza «inyección de fórmulas» en CSV: celdas que Excel/LibreOffice ejecutarían al abrirlas."""
    if not any(ch in content for ch in "=@+-"):
        return content
    try:
        dialect = csv.Sniffer().sniff(content[:2000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(content), dialect))

    def fix(cell: str) -> str:
        if re.match(r"^[=@]", cell) or re.match(r"^[+\-][A-Za-z(@=]", cell):
            return "'" + cell
        return cell

    out = io.StringIO()
    w = csv.writer(out, dialect, lineterminator="\n")
    for row in rows:
        w.writerow([fix(c) for c in row])
    return out.getvalue()


# -------------------------------------------------------------------- PDF
_FONT_CANDIDATES = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/dejavu/DejaVuSans-Oblique.ttf", "/usr/share/fonts/dejavu/DejaVuSansMono.ttf"),
    ("/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/TTF/DejaVuSans-Oblique.ttf", "/usr/share/fonts/TTF/DejaVuSansMono.ttf"),
)


def pdf_bytes(content: str) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import (HRFlowable, ListFlowable, ListItem, Paragraph, Preformatted,
                                        SimpleDocTemplate, Spacer, Table, TableStyle)
    except ImportError as e:
        raise MissingLibrary("MISSING-PDF") from e

    regular, bold, italic, mono = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Courier"
    for files in _FONT_CANDIDATES:  # DejaVu da soporte completo de acentos, ñ y símbolos
        if all(os.path.exists(f) for f in files):
            for fname, path in zip(("ArkSans", "ArkSans-B", "ArkSans-I", "ArkMono"), files):
                if fname not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(fname, path))
            regular, bold, italic, mono = "ArkSans", "ArkSans-B", "ArkSans-I", "ArkMono"
            break
    from reportlab.lib.fonts import addMapping
    if regular == "ArkSans":
        addMapping("ArkSans", 0, 0, "ArkSans"); addMapping("ArkSans", 1, 0, "ArkSans-B")
        addMapping("ArkSans", 0, 1, "ArkSans-I"); addMapping("ArkSans", 1, 1, "ArkSans-B")

    ink = colors.HexColor("#" + INK)
    gold = colors.HexColor("#" + GOLD)
    base = ParagraphStyle("b", fontName=regular, fontSize=10.5, leading=15, textColor=ink, alignment=TA_LEFT, spaceAfter=6)
    styles = {1: ParagraphStyle("h1", parent=base, fontName=bold, fontSize=22, leading=27, spaceBefore=6, spaceAfter=10),
              2: ParagraphStyle("h2", parent=base, fontName=bold, fontSize=16, leading=20, spaceBefore=12, spaceAfter=6),
              3: ParagraphStyle("h3", parent=base, fontName=bold, fontSize=13, leading=17, spaceBefore=8, spaceAfter=4)}

    def esc(t: str) -> str:
        return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def markup(text: str) -> str:
        out = []
        for t, st in runs(_clean(text)):
            t = esc(t)
            out.append({"b": f"<b>{t}</b>", "i": f"<i>{t}</i>", "c": f'<font name="{mono}">{t}</font>'}.get(st, t))
        return "".join(out)

    story: list = []
    for b in parse(content):
        if b.kind == "h":
            story.append(Paragraph(markup(b.text), styles[min(b.level, 3)]))
            if b.level == 1:
                story.append(HRFlowable(width="25%", thickness=2, color=gold, hAlign="LEFT", spaceAfter=8))
        elif b.kind in ("p", "note"):
            story.append(Paragraph(markup(b.text), base if b.kind == "p" else ParagraphStyle("n", parent=base, fontName=italic, leftIndent=14)))
        elif b.kind in ("ul", "ol"):
            story.append(ListFlowable([ListItem(Paragraph(markup(t), base)) for t in b.items],
                                      bulletType="bullet" if b.kind == "ul" else "1", leftIndent=16,
                                      bulletFontName=regular))
        elif b.kind == "table" and b.rows:
            width = max(len(r) for r in b.rows)
            data = [[Paragraph(markup(r[i] if i < len(r) else ""), ParagraphStyle("c", parent=base, fontSize=9.5, leading=12,
                                                                                  textColor=colors.white if ri == 0 else ink,
                                                                                  fontName=bold if ri == 0 else regular))
                     for i in range(width)] for ri, r in enumerate(b.rows)]
            t = Table(data, repeatRows=1)
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), ink), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B8B8C0")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
            story += [t, Spacer(1, 8)]
        elif b.kind == "code":
            story.append(Preformatted(_clean(b.text), ParagraphStyle("code", parent=base, fontName=mono, fontSize=8.5, leading=11,
                                                                     backColor=colors.HexColor("#F2F2F4"), borderPadding=6)))
            story.append(Spacer(1, 6))
        elif b.kind == "hr":
            story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#B8B8C0"), spaceBefore=6, spaceAfter=6))
    out = io.BytesIO()

    def footer(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont(regular, 8.5)
        canvas.setFillColor(colors.HexColor("#" + GREY))
        canvas.drawCentredString(A4[0] / 2, 1.1 * cm, f"{doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(out, pagesize=A4, leftMargin=2.2 * cm, rightMargin=2.2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
                      title=plain(next((b.text for b in parse(content) if b.kind == "h"), "Documento"))[:100]
                      ).build(story or [Paragraph(" ", base)], onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
