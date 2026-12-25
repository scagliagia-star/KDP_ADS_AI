"""Scrittura minima di un file .xlsx (Office Open XML) con la sola libreria standard: nessuna dipendenza aggiuntiva. Le celle di testo sono «inline string»:
un testo che inizia con «=» resta testo, non diventa mai una formula. Numeri come numeri, intestazione in grassetto e bloccata, filtro automatico."""
import io
import math
import re
import zipfile
from xml.sax.saxutils import escape

MAX_CELL = 32767                                  # limite di Excel per una cella di testo
_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")
_HEAD, _WRAP, _NUM = 1, 2, 3
_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"
MIME = _CT + ".sheet"

_STYLES = (_XML + f'<styleSheet xmlns="{_MAIN}">'
           '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
           '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
           '<fill><patternFill patternType="solid"><fgColor rgb="FFD9E1F2"/></patternFill></fill></fills>'
           '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
           '<cellXfs count="4"><xf xfId="0"/>'
           '<xf xfId="0" fontId="1" fillId="2" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
           '<xf xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
           '<xf xfId="0" numFmtId="2" applyNumberFormat="1" applyAlignment="1"><alignment vertical="top"/></xf>'
           '</cellXfs></styleSheet>')


def column_name(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref, v, style):
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if not math.isfinite(v):
            return ""
        return f'<c r="{ref}" s="{_NUM if isinstance(v, float) else _WRAP}"><v>{v!r}</v></c>'
    text = _ILLEGAL.sub("", str(v))
    if len(text) > MAX_CELL:
        text = text[:MAX_CELL - 20] + " … [testo troncato]"
    return f'<c r="{ref}" t="inlineStr" s="{style}"><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def _sheet(columns, rows):
    """columns = [(titolo, larghezza)]; rows = [lista di valori]."""
    out = [_XML, f'<worksheet xmlns="{_MAIN}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                 '</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/><cols>']
    out += [f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, (_t, w) in enumerate(columns, 1)]
    out.append("</cols><sheetData>")
    for n, row in enumerate([[t for t, _w in columns], *rows], 1):
        out.append(f'<row r="{n}">' + "".join(_cell(f"{column_name(i)}{n}", v, _HEAD if n == 1 else _WRAP) for i, v in enumerate(row)) + "</row>")
    out.append("</sheetData>")
    out.append(f'<autoFilter ref="A1:{column_name(len(columns) - 1)}{len(rows) + 1}"/>')
    out.append("</worksheet>")
    return "".join(out)


def workbook(sheets: list) -> bytes:
    """sheets = [(nome, columns, rows)] -> contenuto del file .xlsx."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        ids = range(1, len(sheets) + 1)
        z.writestr("[Content_Types].xml", _XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   f'<Override PartName="/xl/workbook.xml" ContentType="{_CT}.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="{_CT}.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{_CT}.worksheet+xml"/>' for i in ids) + "</Types>")
        z.writestr("_rels/.rels", _XML + f'<Relationships xmlns="{_PKG}"><Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        names = "".join(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>' for i, (name, _c, _r) in enumerate(sheets, 1))
        defined = "".join(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">\'{escape(name)}\'!$A$1:${column_name(len(c) - 1)}${len(r) + 1}</definedName>'
                          for i, (name, c, r) in enumerate(sheets))
        z.writestr("xl/workbook.xml", _XML + f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets>{names}</sheets><definedNames>{defined}</definedNames></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", _XML + f'<Relationships xmlns="{_PKG}">'
                   + "".join(f'<Relationship Id="rId{i}" Type="{_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in ids)
                   + f'<Relationship Id="rId{len(sheets) + 1}" Type="{_REL}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", _STYLES)
        for i, (_name, columns, rows) in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet(columns, rows))
    return buf.getvalue()
