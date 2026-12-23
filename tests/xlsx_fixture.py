"""Write a minimal INFORM Severity workbook (one sheet, inline strings) for the tests. Standard library only."""
from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

HEADER = ["CRISIS", "CRISIS ID", "COUNTRY", "ISO3", "DRIVERS", "INFORM Severity Index", "INFORM Severity category",
          "INFORM Severity category", "Trend (last 3 months)", "Reliability", "Regions", "Last updated"]
NAMES = ("", "Very Low", "Low", "Medium", "High", "Very High")


def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref: str, v) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"><v>{v}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>'


def workbook(month_title: str, rows: list[dict], scale: str = "1-10",
             sheet: str = "INFORM Severity - country") -> bytes:
    """rows: [{crisis_id, name, country_name, iso3, drivers, score, category, trend, reliability, last_updated}];
    last_updated is an Excel day number."""
    grid = [[f"INFORM Severity Index - all countries. Release: {month_title}"], HEADER, ["Weights"],
            ["(a-z)", "", "", "(a-z)", "", f"({scale})", "(1-5)", "(Very Low-Very High)",
             "(Decreasing-Stable-Increasing)", "(Very Low-Very High)"]]
    for r in rows:
        cat = r.get("category")
        grid.append([r.get("name"), r["crisis_id"], r.get("country_name"), r["iso3"], r.get("drivers"), r.get("score"),
                     cat, NAMES[cat] if cat else None, r.get("trend"), r.get("reliability"), r.get("region"),
                     r.get("last_updated")])
    xml_rows = "".join(f'<row r="{n}">' + "".join(_cell(f"{_col(i)}{n}", v) for i, v in enumerate(row)) + "</row>"
                       for n, row in enumerate(grid, 1))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/'
                               'package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/>'
                               '</Types>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8"?><workbook {ns} {rns}><sheets>'
                           f'<sheet name="About" sheetId="1" r:id="rId1"/>'
                           f'<sheet name="{escape(sheet)}" sheetId="2" r:id="rId2"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.'
                                      'openxmlformats.org/package/2006/relationships">'
                                      '<Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/>'
                                      '<Relationship Id="rId2" Type="worksheet" Target="worksheets/sheet2.xml"/>'
                                      '</Relationships>',
        "xl/worksheets/sheet1.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet {ns}><sheetData><row r="1">'
                                    f'{_cell("A1", "INFORM SEVERITY INDEX")}</row></sheetData></worksheet>',
        "xl/worksheets/sheet2.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet {ns}><sheetData>{xml_rows}'
                                    f'</sheetData></worksheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()
