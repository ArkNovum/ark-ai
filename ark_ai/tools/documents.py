"""Serializadores locales para documentos comunes, sin ejecutar conversores externos."""
from __future__ import annotations

import html
import textwrap
import zipfile
from io import BytesIO
from pathlib import Path

from ark_ai.tools import docbuilder


_TEXT_FORMATS = {".txt", ".md", ".csv", ".json", ".html", ".htm", ".xml", ".yaml", ".yml"}
_PACKAGED_FORMATS = {".docx", ".odt", ".pdf", ".pptx", ".xlsx"}
_LEGACY = {".ppt": ".pptx", ".doc": ".docx", ".xls": ".xlsx", ".pps": ".pptx", ".ppsx": ".pptx"}
_INSTALL_HINT = {"MISSING-PPTX": "python-pptx", "MISSING-XLSX": "openpyxl",
                 "MISSING-DOCX": "python-docx", "MISSING-PDF": "reportlab"}


def _xml_text(value: str) -> str:
    clean = "".join(ch for ch in value if ch in "\t\n\r" or ord(ch) >= 32)
    return html.escape(clean, quote=False)


def supported(path: Path) -> bool:
    return path.suffix.lower() in _TEXT_FORMATS | _PACKAGED_FORMATS


def check_extension(path: Path) -> None:
    """Falla ANTES de pedir confirmación si el formato no se puede generar bien."""
    ext = path.suffix.lower()
    if ext in _LEGACY:
        raise ValueError(f"El formato {ext} es antiguo y no se puede generar. Usa {_LEGACY[ext]} (se abre igual en "
                         "PowerPoint, Word, Excel y LibreOffice).")
    if not ext:
        raise ValueError("El nombre debe incluir la extensión (por ejemplo informe.docx).")


def render(path: Path, content: str) -> bytes:
    suffix = path.suffix.lower()
    check_extension(path)
    if suffix == ".csv":
        return docbuilder.csv_safe(content).encode("utf-8")
    if suffix in _TEXT_FORMATS:
        return content.encode("utf-8")
    try:
        if suffix == ".docx":
            try:
                return docbuilder.docx_bytes(content)
            except docbuilder.MissingLibrary:
                return _docx(content)  # escritor mínimo sin dependencias
        if suffix == ".pdf":
            try:
                return docbuilder.pdf_bytes(content)
            except docbuilder.MissingLibrary:
                return _pdf(content)
        if suffix == ".pptx":
            return docbuilder.pptx_bytes(content)
        if suffix == ".xlsx":
            return docbuilder.xlsx_bytes(content)
    except docbuilder.MissingLibrary as e:
        lib = _INSTALL_HINT.get(str(e), "la biblioteca necesaria")
        raise ValueError(f"Falta {lib} para crear archivos {suffix}. Instálala con: "
                         f"~/.local/share/ark-ai/venv/bin/pip install {lib}") from e
    if suffix == ".odt":
        return _odt(content)
    return content.encode("utf-8")


def _docx(content: str) -> bytes:
    paras = []
    for line in content.splitlines() or [""]:
        text = _xml_text(line)
        paras.append(f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>')
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>' + "".join(paras) +
                '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
                '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
                '</w:sectPr></w:body></w:document>')
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '</Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                   '</Relationships>')
        z.writestr("word/document.xml", document)
    return out.getvalue()


def _odt(content: str) -> bytes:
    paragraphs = "".join(f"<text:p>{_xml_text(line)}</text:p>"
                         for line in (content.splitlines() or [""]))
    body = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.3">'
            f'<office:body><office:text>{paragraphs}</office:text></office:body></office:document-content>')
    manifest = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
                'manifest:version="1.3"><manifest:file-entry manifest:full-path="/" '
                'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                '</manifest:manifest>')
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", body, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("META-INF/manifest.xml", manifest, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def _pdf(content: str) -> bytes:
    lines: list[str] = []
    for line in content.splitlines() or [""]:
        lines.extend(textwrap.wrap(line, width=88, replace_whitespace=False, drop_whitespace=False) or [""])
    pages = [lines[i:i + 45] for i in range(0, len(lines), 45)] or [[""]]
    objects: list[bytes] = [b"", b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [] /Count 0 >>",
                            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    page_ids = []
    for page_lines in pages:
        page_id = len(objects)
        content_id = page_id + 1
        page_ids.append(page_id)
        commands = ["BT", "/F1 11 Tf", "50 750 Td", "15 TL"]
        for line in page_lines:
            encoded = line.encode("cp1252", "replace").hex().upper()
            commands.append(f"<{encoded}> Tj")
            commands.append("T*")
        commands.append("ET")
        stream = "\n".join(commands).encode("ascii")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                       f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii"))
        objects.append(b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream")
    objects[2] = ("<< /Type /Pages /Kids [" + " ".join(f"{i} 0 R" for i in page_ids) +
                  f"] /Count {len(page_ids)} >>").encode("ascii")
    result = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, obj in enumerate(objects[1:], 1):
        offsets.append(len(result))
        result.extend(f"{number} 0 obj\n".encode("ascii"))
        result.extend(obj)
        result.extend(b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(objects)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        result.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    result.extend(f"trailer\n<< /Size {len(objects)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return bytes(result)
