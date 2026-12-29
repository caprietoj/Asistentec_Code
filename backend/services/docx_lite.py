"""Leer y crear .docx sencillos sin bibliotecas compiladas. Se usa en el teléfono, donde python-docx no está."""
import zipfile
from xml.etree import ElementTree
from xml.sax.saxutils import escape

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX = 50_000_000  # un documento con más texto que esto no es normal: podría ser una trampa comprimida

TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')


def read(path) -> str:
    with zipfile.ZipFile(path) as z:
        if z.getinfo("word/document.xml").file_size > MAX:
            raise ValueError("documento demasiado grande")
        root = ElementTree.fromstring(z.read("word/document.xml"))
    lines = []
    for par in root.iter(f"{W}p"):
        lines.append("".join(n.text or "" if n.tag == f"{W}t" else "\t" if n.tag == f"{W}tab" else "\n" if n.tag == f"{W}br" else "" for n in par.iter()))
    return "\n".join(lines)


def write(path, text: str) -> None:
    body = []
    for line in text.split("\n"):
        level = len(line) - len(line.lstrip("#"))
        style = ""
        if 0 < level <= 6 and line[level:level + 1] == " ":
            line, style = line[level + 1:], f'<w:rPr><w:b/><w:sz w:val="{max(24, 40 - level * 4)}"/></w:rPr>'
        elif line.startswith(("- ", "* ")):
            line = "• " + line[2:]
        body.append(f'<w:p><w:r>{style}<w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>')
    document = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W[1:-1]}"><w:body>{"".join(body)}</w:body></w:document>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", document)
