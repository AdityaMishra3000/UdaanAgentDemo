"""Google-Sheets-compatible OOXML (.xlsx) workbook builder with formulas, styling, and charts."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from src.classification.crm_classifier import ClassifiedLead
from src.metrics.kpi_calculator import PortfolioMetrics

# Style IDs mapped to xl/styles.xml cellXfs indices
STYLE_DEFAULT = 0
STYLE_TITLE = 1
STYLE_SUBTITLE = 2
STYLE_SECTION_HDR = 3
STYLE_TBL_HDR = 4
STYLE_TEXT = 5
STYLE_TEXT_ALT = 6
STYLE_INT = 7
STYLE_INT_ALT = 8
STYLE_CURR_INT = 9
STYLE_CURR_INT_ALT = 10
STYLE_CURR_DEC = 11
STYLE_CURR_DEC_ALT = 12
STYLE_PCT = 13
STYLE_PCT_ALT = 14
STYLE_DEC = 15
STYLE_DEC_ALT = 16
STYLE_DATE = 17
STYLE_DATE_ALT = 18
STYLE_TOTAL_TEXT = 19
STYLE_TOTAL_INT = 20
STYLE_TOTAL_CURR_INT = 21
STYLE_TOTAL_CURR_DEC = 22
STYLE_TOTAL_PCT = 23
STYLE_TOTAL_DEC = 24
STYLE_KPI_LABEL = 25
STYLE_KPI_VAL_INT = 26
STYLE_KPI_VAL_CURR = 27
STYLE_KPI_VAL_DEC = 28
STYLE_BADGE_PASS = 29
STYLE_BADGE_FAIL = 30
STYLE_BADGE_WARN = 31
STYLE_WRAP = 32
STYLE_WRAP_ALT = 33
STYLE_WHATSAPP = 34


@dataclass
class CellSpec:
    value: Any = None
    formula: Optional[str] = None
    style: int = STYLE_TEXT
    is_numeric_formula: bool = True


def _col_letter(col_idx_1: int) -> str:
    res = ""
    n = col_idx_1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _cell_ref(row_1: int, col_1: int) -> str:
    return f"{_col_letter(col_1)}{row_1}"


def _crm_label_formula(row_num: int) -> str:
    """Build universal Excel/Google-Sheets formula implementing Junk -> Duplicate -> Valid."""
    cp = f'SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(TRIM(F{row_num}&""),"+91","")," ",""),"-","")'
    valid_phone = (
        f'AND(LEN({cp})=10,'
        f'OR(LEFT({cp},1)="6",LEFT({cp},1)="7",LEFT({cp},1)="8",LEFT({cp},1)="9"),'
        f'ISNUMBER(VALUE({cp})),'
        f'ISERROR(FIND(".",{cp})),'
        f'{cp}<>"9999999999",{cp}<>"9876543210",{cp}<>"8888888888",'
        f'{cp}<>"7777777777",{cp}<>"6666666666")'
    )
    nm = f'LOWER(TRIM(E{row_num}&""))'
    junk_name = (
        f'OR({nm}="",{nm}="test",{nm}="test lead",{nm}="test test",{nm}="asdf",'
        f'{nm}="qwerty",{nm}="hjkl",{nm}="xyz",{nm}="abc",{nm}="abc abc",'
        f'{nm}="aaa",{nm}="dummy",{nm}="fake",{nm}="sample",{nm}="demo")'
    )
    bad_course = f'AND(TRIM(I{row_num}&"")<>"MBA",TRIM(I{row_num}&"")<>"PGDM",TRIM(I{row_num}&"")<>"Executive MBA")'
    is_junk = f'OR(NOT({valid_phone}),{junk_name},{bad_course})'

    if row_num == 2:
        return f'IF({is_junk},"Junk","Valid")'

    prev_end = row_num - 1
    dup_check = f'COUNTIFS($F$2:F{prev_end},"*"&LEFT({cp},5)&"*"&RIGHT({cp},5)&"*",$K$2:K{prev_end},"<>Junk")>0'
    return f'IF({is_junk},"Junk",IF({dup_check},"Duplicate","Valid"))'


def _crm_interest_formula(row_num: int) -> str:
    """Build universal Excel/Google-Sheets formula for Hot/Warm/Cold on Valid leads only."""
    msg = f'J{row_num}'
    hot_cond = (
        f'OR(ISNUMBER(SEARCH("admission process",{msg})),'
        f'ISNUMBER(SEARCH("apply",{msg})),'
        f'ISNUMBER(SEARCH("pay",{msg})),'
        f'ISNUMBER(SEARCH("instalment",{msg})),'
        f'ISNUMBER(SEARCH("installment",{msg})),'
        f'ISNUMBER(SEARCH("call",{msg})),'
        f'ISNUMBER(SEARCH("visit",{msg})),'
        f'ISNUMBER(SEARCH("campus",{msg})))'
    )
    warm_cond = (
        f'OR(ISNUMBER(SEARCH("fee",{msg})),'
        f'ISNUMBER(SEARCH("placement",{msg})),'
        f'ISNUMBER(SEARCH("eligib",{msg})),'
        f'ISNUMBER(SEARCH("mah-cet",{msg})),'
        f'ISNUMBER(SEARCH("scholarship",{msg})),'
        f'ISNUMBER(SEARCH("hostel",{msg})),'
        f'ISNUMBER(SEARCH("batch",{msg})),'
        f'ISNUMBER(SEARCH("specialisation",{msg})),'
        f'ISNUMBER(SEARCH("specialization",{msg})))'
    )
    return f'IF(K{row_num}<>"Valid","",IF(TRIM({msg}&"")="","Cold",IF({hot_cond},"Hot",IF({warm_cond},"Warm","Cold"))))'


def _styles_xml() -> str:
    """Create complete OOXML styles.xml with typography, fills, borders, number formats, and badges."""
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="5">
    <numFmt numFmtId="164" formatCode="₹#,##0"/>
    <numFmt numFmtId="165" formatCode="₹#,##0.00"/>
    <numFmt numFmtId="166" formatCode="0.0%"/>
    <numFmt numFmtId="167" formatCode="0.00%"/>
    <numFmt numFmtId="168" formatCode="yyyy-mm-dd"/>
  </numFmts>
  <fonts count="10">
    <font><sz val="10"/><color rgb="FF1E293B"/><name val="Calibri"/></font>
    <font><b/><sz val="15"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><sz val="10"/><color rgb="FFE2E8F0"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><color rgb="FF1F3864"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF166534"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF991B1B"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF92400E"/><name val="Calibri"/></font>
    <font><sz val="10"/><color rgb="FF0F172A"/><name val="Calibri"/></font>
  </fonts>
  <fills count="10">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF1F3864"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF2F5597"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF8FAFC"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFE8EEF5"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFDCFCE7"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFEE2E2"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFEF3C7"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF1F5F9"/></patternFill></fill>
  </fills>
  <borders count="4">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFD9E2EC"/></left>
      <right style="thin"><color rgb="FFD9E2EC"/></right>
      <top style="thin"><color rgb="FFD9E2EC"/></top>
      <bottom style="thin"><color rgb="FFD9E2EC"/></bottom>
    </border>
    <border>
      <left style="thin"><color rgb="FFCBD5E1"/></left>
      <right style="thin"><color rgb="FFCBD5E1"/></right>
      <top style="medium"><color rgb="FF1F3864"/></top>
      <bottom style="double"><color rgb="FF1F3864"/></bottom>
    </border>
    <border>
      <left style="thin"><color rgb="FF94A3B8"/></left>
      <right style="thin"><color rgb="FF94A3B8"/></right>
      <top style="thin"><color rgb="FF94A3B8"/></top>
      <bottom style="thin"><color rgb="FF94A3B8"/></bottom>
    </border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="35">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="2" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="3" fillId="9" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="4" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="3" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="3" fontId="0" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="164" fontId="0" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="165" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="165" fontId="0" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="167" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="167" fontId="0" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="2" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="2" fontId="0" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="168" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="168" fontId="0" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="0" fontId="5" fillId="5" borderId="2" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="3" fontId="5" fillId="5" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="164" fontId="5" fillId="5" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="165" fontId="5" fillId="5" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="167" fontId="5" fillId="5" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="2" fontId="5" fillId="5" borderId="2" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="0" fontId="5" fillId="9" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="3" fontId="5" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="165" fontId="5" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="2" fontId="5" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="0" fontId="6" fillId="6" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="0" fontId="7" fillId="7" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="0" fontId="8" fillId="8" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" horizontal="left" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" horizontal="left" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="9" fillId="4" borderId="3" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" horizontal="left" wrapText="1"/></xf>
  </cellXfs>
  <dxfs count="3">
    <dxf><font><b/><color rgb="FF166534"/></font><fill><patternFill patternType="solid"><bgColor rgb="FFDCFCE7"/></patternFill></fill></dxf>
    <dxf><font><b/><color rgb="FF991B1B"/></font><fill><patternFill patternType="solid"><bgColor rgb="FFFEE2E2"/></patternFill></fill></dxf>
    <dxf><font><b/><color rgb="FF92400E"/></font><fill><patternFill patternType="solid"><bgColor rgb="FFFEF3C7"/></patternFill></fill></dxf>
  </dxfs>
</styleSheet>"""


def _render_cell(ref: str, spec: CellSpec) -> str:
    s_attr = f' s="{spec.style}"'
    if spec.formula is not None:
        f_xml = f"<f>{escape(spec.formula)}</f>"
        if spec.value is None or spec.value == "":
            return f'<c r="{ref}"{s_attr}>{f_xml}</c>'
        if spec.is_numeric_formula and isinstance(spec.value, (int, float)):
            return f'<c r="{ref}"{s_attr}>{f_xml}<v>{spec.value}</v></c>'
        return f'<c r="{ref}"{s_attr} t="str">{f_xml}<v>{escape(str(spec.value))}</v></c>'

    v = spec.value
    if v is None or v == "":
        return f'<c r="{ref}"{s_attr}/>'
    if isinstance(v, bool):
        return f'<c r="{ref}"{s_attr} t="b"><v>{1 if v else 0}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{s_attr}><v>{v}</v></c>'
    return f'<c r="{ref}"{s_attr} t="inlineStr"><is><t>{escape(str(v))}</t></is></c>'


def _render_sheet_xml(
    rows: Dict[int, Dict[int, CellSpec]],
    col_widths: Dict[int, float],
    row_heights: Optional[Dict[int, float]] = None,
    freeze_row: Optional[int] = None,
    auto_filter_ref: Optional[str] = None,
    merged_cells: Optional[List[str]] = None,
    conditional_rules: Optional[List[Tuple[str, str, int]]] = None,
    has_drawing: bool = False,
    landscape_fit_one_page: bool = False,
) -> str:
    cols_xml = ""
    if col_widths:
        cols_parts = []
        for c_idx, width in sorted(col_widths.items()):
            cols_parts.append(f'<col min="{c_idx}" max="{c_idx}" width="{width:.2f}" customWidth="1"/>')
        cols_xml = f"<cols>{''.join(cols_parts)}</cols>"

    sheet_pr_xml = '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>' if landscape_fit_one_page else ""
    page_setup_xml = (
        '<pageMargins left="0.3" right="0.3" top="0.4" bottom="0.4" header="0.2" footer="0.2"/>'
        '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="1"/>'
        if landscape_fit_one_page
        else ""
    )

    views_xml = '<sheetViews><sheetView workbookViewId="0"'
    if freeze_row:
        views_xml += f'><pane ySplit="{freeze_row}" topLeftCell="A{freeze_row + 1}" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
    else:
        views_xml += "/></sheetViews>"

    row_heights = row_heights or {}
    row_parts: List[str] = []
    for r_idx in sorted(rows.keys()):
        cells_dict = rows[r_idx]
        ht = row_heights.get(r_idx)
        ht_attr = f' ht="{ht:.1f}" customHeight="1"' if ht else ""
        cells_xml = "".join(
            _render_cell(_cell_ref(r_idx, c_idx), cells_dict[c_idx])
            for c_idx in sorted(cells_dict.keys())
        )
        row_parts.append(f'<row r="{r_idx}"{ht_attr}>{cells_xml}</row>')

    filter_xml = f'<autoFilter ref="{auto_filter_ref}"/>' if auto_filter_ref else ""

    merge_xml = ""
    if merged_cells:
        m_items = "".join(f'<mergeCell ref="{m}"/>' for m in merged_cells)
        merge_xml = f'<mergeCells count="{len(merged_cells)}">{m_items}</mergeCells>'

    cf_xml = ""
    if conditional_rules:
        cf_parts = []
        for idx, (sqref, formula_txt, dxf_id) in enumerate(conditional_rules, start=1):
            cf_parts.append(
                f'<conditionalFormatting sqref="{sqref}">'
                f'<cfRule type="expression" dxfId="{dxf_id}" priority="{idx}">'
                f'<formula>{escape(formula_txt)}</formula>'
                f'</cfRule></conditionalFormatting>'
            )
        cf_xml = "".join(cf_parts)

    drawing_xml = '<drawing r:id="rId1"/>' if has_drawing else ""

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"{sheet_pr_xml}"
        f"{views_xml}"
        '<sheetFormatPr defaultRowHeight="19"/>'
        f"{cols_xml}"
        f'<sheetData>{"".join(row_parts)}</sheetData>'
        f"{filter_xml}"
        f"{merge_xml}"
        f"{cf_xml}"
        f"{page_setup_xml}"
        f"{drawing_xml}"
        '</worksheet>'
    )


def _chart_xml(daily_start_row: int, daily_end_row: int) -> str:
    """Create a Combo Bar (Daily Spend) + Line (Daily Valid Leads) OOXML chart on Summary."""
    cat_ref = f"Summary!$A${daily_start_row}:$A${daily_end_row}"
    spend_ref = f"Summary!$B${daily_start_row}:$B${daily_end_row}"
    leads_ref = f"Summary!$E${daily_start_row}:$E${daily_end_row}"
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
              xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
              xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <c:roundedCorners val="0"/>
  <c:chart>
    <c:title>
      <c:tx><c:rich><a:bodyPr/><a:lstStyle/>
        <a:p><a:pPr><a:defRPr sz="1200" b="1"><a:solidFill><a:srgbClr val="1F3864"/></a:solidFill></a:defRPr></a:pPr>
          <a:r><a:t>Daily Advertising Spend (₹) vs Daily Valid CRM Leads</a:t></a:r>
        </a:p>
      </c:rich></c:tx>
      <c:overlay val="0"/>
    </c:title>
    <c:autoTitleDeleted val="0"/>
    <c:plotArea>
      <c:layout/>
      <c:barChart>
        <c:barDir val="col"/>
        <c:grouping val="clustered"/>
        <c:ser>
          <c:idx val="0"/>
          <c:order val="0"/>
          <c:tx><c:v>Daily Spend (₹)</c:v></c:tx>
          <c:spPr><a:solidFill><a:srgbClr val="2F5597"/></a:solidFill></c:spPr>
          <c:cat><c:numRef><c:f>{cat_ref}</c:f></c:numRef></c:cat>
          <c:val><c:numRef><c:f>{spend_ref}</c:f></c:numRef></c:val>
        </c:ser>
        <c:axId val="101"/>
        <c:axId val="102"/>
      </c:barChart>
      <c:lineChart>
        <c:grouping val="standard"/>
        <c:ser>
          <c:idx val="1"/>
          <c:order val="1"/>
          <c:tx><c:v>Daily Valid Leads</c:v></c:tx>
          <c:spPr><a:ln w="28575"><a:solidFill><a:srgbClr val="D97706"/></a:solidFill></a:ln></c:spPr>
          <c:marker><c:symbol val="circle"/><c:size val="6"/>
            <c:spPr><a:solidFill><a:srgbClr val="D97706"/></a:solidFill></c:spPr>
          </c:marker>
          <c:cat><c:numRef><c:f>{cat_ref}</c:f></c:numRef></c:cat>
          <c:val><c:numRef><c:f>{leads_ref}</c:f></c:numRef></c:val>
        </c:ser>
        <c:axId val="101"/>
        <c:axId val="103"/>
      </c:lineChart>
      <c:dateAx>
        <c:axId val="101"/>
        <c:scaling><c:orientation val="minMax"/></c:scaling>
        <c:delete val="0"/>
        <c:axPos val="b"/>
        <c:numFmt formatCode="dd-mmm" sourceLinked="0"/>
        <c:tickLblPos val="low"/>
        <c:crossAx val="102"/>
        <c:crosses val="autoZero"/>
      </c:dateAx>
      <c:valAx>
        <c:axId val="102"/>
        <c:scaling><c:orientation val="minMax"/><c:min val="0"/></c:scaling>
        <c:delete val="0"/>
        <c:axPos val="l"/>
        <c:majorGridlines/>
        <c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Daily Spend (₹)</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>
        <c:numFmt formatCode="₹#,##0" sourceLinked="0"/>
        <c:tickLblPos val="nextTo"/>
        <c:crossAx val="101"/>
        <c:crosses val="autoZero"/>
      </c:valAx>
      <c:valAx>
        <c:axId val="103"/>
        <c:scaling><c:orientation val="minMax"/><c:min val="0"/></c:scaling>
        <c:delete val="0"/>
        <c:axPos val="r"/>
        <c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Valid Leads</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>
        <c:numFmt formatCode="0" sourceLinked="0"/>
        <c:tickLblPos val="nextTo"/>
        <c:crossAx val="101"/>
        <c:crosses val="max"/>
      </c:valAx>
    </c:plotArea>
    <c:legend><c:legendPos val="b"/><c:overlay val="0"/></c:legend>
    <c:plotVisOnly val="1"/>
  </c:chart>
</c:chartSpace>"""


def _drawing_xml() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
          xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <xdr:twoCellAnchor>
    <xdr:from><xdr:col>8</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>16</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>
    <xdr:to><xdr:col>17</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>34</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>
    <xdr:graphicFrame macro="">
      <xdr:nvGraphicFramePr>
        <xdr:cNvPr id="2" name="DailySpendVsValidLeads"/>
        <xdr:cNvGraphicFramePr/>
      </xdr:nvGraphicFramePr>
      <xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm>
      <a:graphic>
        <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">
          <c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="rId1"/>
        </a:graphicData>
      </a:graphic>
    </xdr:graphicFrame>
    <xdr:clientData/>
  </xdr:twoCellAnchor>
</xdr:wsDr>"""


def _build_campaign_data_sheet(campaign_rows: List[Dict[str, Any]], headers: List[str]) -> str:
    rows: Dict[int, Dict[int, CellSpec]] = {1: {}}
    for c_idx, h in enumerate(headers, start=1):
        rows[1][c_idx] = CellSpec(value=h, style=STYLE_TBL_HDR)

    for r_offset, rec in enumerate(campaign_rows, start=2):
        alt = (r_offset % 2 == 1)
        rows[r_offset] = {}
        for c_idx, h in enumerate(headers, start=1):
            val = rec.get(h)
            if h == "Date":
                rows[r_offset][c_idx] = CellSpec(value=int(rec["Date_Serial"]), style=STYLE_DATE_ALT if alt else STYLE_DATE)
            elif h in ("Target CPA (₹)", "Max CPC (₹)", "Daily Budget (₹)", "Cost (₹)"):
                rows[r_offset][c_idx] = CellSpec(value=val, style=STYLE_CURR_INT_ALT if alt else STYLE_CURR_INT)
            elif h in ("Impressions", "Clicks", "Leads (platform)"):
                rows[r_offset][c_idx] = CellSpec(value=val, style=STYLE_INT_ALT if alt else STYLE_INT)
            elif h in ("Search Impr. Share (%)", "Impr. Share Lost – Budget (%)", "Impr. Share Lost – Rank (%)", "Frequency"):
                rows[r_offset][c_idx] = CellSpec(value=val, style=STYLE_DEC_ALT if alt else STYLE_DEC)
            else:
                rows[r_offset][c_idx] = CellSpec(value=val, style=STYLE_TEXT_ALT if alt else STYLE_TEXT)

    widths = {1: 13, 2: 13, 3: 32, 4: 33, 5: 15, 6: 13, 7: 16, 8: 13, 9: 10, 10: 12, 11: 16, 12: 20, 13: 24, 14: 23, 15: 12}
    last_row = len(campaign_rows) + 1
    return _render_sheet_xml(rows, widths, row_heights={1: 28}, freeze_row=1, auto_filter_ref=f"A1:O{last_row}")


def _build_crm_leads_sheet(
    crm_rows: List[Dict[str, Any]],
    classified_leads: List[ClassifiedLead],
    orig_headers: List[str],
) -> str:
    headers = list(orig_headers) + ["Label", "Interest"]
    rows: Dict[int, Dict[int, CellSpec]] = {1: {}}
    for c_idx, h in enumerate(headers, start=1):
        rows[1][c_idx] = CellSpec(value=h, style=STYLE_TBL_HDR)

    for idx, (rec, cl) in enumerate(zip(crm_rows, classified_leads)):
        r_num = idx + 2
        alt = (r_num % 2 == 1)
        rows[r_num] = {}
        for c_idx, h in enumerate(orig_headers, start=1):
            val = rec.get(h)
            if h == "Date":
                rows[r_num][c_idx] = CellSpec(value=int(rec["Date_Serial"]), style=STYLE_DATE_ALT if alt else STYLE_DATE)
            else:
                rows[r_num][c_idx] = CellSpec(value=val, style=STYLE_TEXT_ALT if alt else STYLE_TEXT)

        lbl_style = STYLE_BADGE_PASS if cl.label == "Valid" else (STYLE_BADGE_FAIL if cl.label == "Junk" else STYLE_BADGE_WARN)
        rows[r_num][11] = CellSpec(
            value=cl.label,
            formula=_crm_label_formula(r_num),
            style=lbl_style,
            is_numeric_formula=False,
        )
        intr_style = (
            STYLE_BADGE_FAIL if cl.interest == "Hot"
            else (STYLE_BADGE_WARN if cl.interest == "Warm" else (STYLE_TEXT_ALT if alt else STYLE_TEXT))
        )
        rows[r_num][12] = CellSpec(
            value=cl.interest,
            formula=_crm_interest_formula(r_num),
            style=intr_style,
            is_numeric_formula=False,
        )

    last_row = len(crm_rows) + 1
    widths = {1: 10, 2: 13, 3: 9, 4: 30, 5: 22, 6: 18, 7: 28, 8: 14, 9: 17, 10: 42, 11: 13, 12: 12}
    cf = [
        (f"K2:K{last_row}", 'K2="Valid"', 0),
        (f"K2:K{last_row}", 'K2="Junk"', 1),
        (f"K2:K{last_row}", 'K2="Duplicate"', 2),
        (f"L2:L{last_row}", 'L2="Hot"', 1),
        (f"L2:L{last_row}", 'L2="Warm"', 2),
    ]
    return _render_sheet_xml(rows, widths, row_heights={1: 28}, freeze_row=1, auto_filter_ref=f"A1:L{last_row}", conditional_rules=cf)


def _build_summary_sheet(
    metrics: PortfolioMetrics,
    camp_row_count: int,
    crm_row_count: int,
    whatsapp_text: str,
) -> str:
    camp_end = camp_row_count + 1
    crm_end = crm_row_count + 1
    rows: Dict[int, Dict[int, CellSpec]] = {}

    def put(r: int, c: int, spec: CellSpec) -> None:
        rows.setdefault(r, {})[c] = spec

    # Title banner (Rows 1-2)
    for c in range(1, 27):
        put(1, c, CellSpec(value="Nova Institute of Management, Pune — Paid Acquisition Performance Report" if c == 1 else "", style=STYLE_TITLE))
        put(2, c, CellSpec(value=f"Reporting Period: {metrics.date_range_start} to {metrics.date_range_end} ({metrics.num_days} Days) | Formula-Driven Summary" if c == 1 else "", style=STYLE_SUBTITLE))

    # Executive Target Check KPI Block (Rows 4-7)
    for c in range(1, 15):
        put(4, c, CellSpec(value="EXECUTIVE TARGET VERIFICATION (FORMULA-DRIVEN)" if c == 1 else "", style=STYLE_SECTION_HDR))

    # Row 5: Valid leads KPIs (A5:B5 label -> C5 val | D5:E5 label -> F5 val | G5:H5 label -> I5 val | J5:K5 label -> L5:M5 status)
    put(5, 1, CellSpec(value="Total Valid Leads (14d)", style=STYLE_KPI_LABEL))
    put(5, 2, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(5, 3, CellSpec(value=metrics.total_valid_leads, formula="I15", style=STYLE_KPI_VAL_INT))
    put(5, 4, CellSpec(value="Valid Leads / Day", style=STYLE_KPI_LABEL))
    put(5, 5, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(5, 6, CellSpec(value=round(metrics.valid_leads_per_day, 2), formula=f"I15/{metrics.num_days}", style=STYLE_KPI_VAL_DEC))
    put(5, 7, CellSpec(value="Target Min Valid / Day", style=STYLE_KPI_LABEL))
    put(5, 8, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(5, 9, CellSpec(value=metrics.target_valid_leads_per_day, style=STYLE_KPI_VAL_INT))
    put(5, 10, CellSpec(value="Volume Target Status", style=STYLE_KPI_LABEL))
    put(5, 11, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(5, 12, CellSpec(value="MET" if metrics.volume_target_met else "NOT MET", formula='IF(F5>=I5,"MET","NOT MET")', style=STYLE_BADGE_PASS if metrics.volume_target_met else STYLE_BADGE_FAIL, is_numeric_formula=False))
    put(5, 13, CellSpec(value="", style=STYLE_BADGE_PASS if metrics.volume_target_met else STYLE_BADGE_FAIL))

    # Row 6: Spend & CPVL KPIs
    put(6, 1, CellSpec(value="Total Ad Spend (14d)", style=STYLE_KPI_LABEL))
    put(6, 2, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(6, 3, CellSpec(value=metrics.total_spend, formula="F15", style=STYLE_KPI_VAL_CURR))
    put(6, 4, CellSpec(value="Overall CPVL", style=STYLE_KPI_LABEL))
    put(6, 5, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(6, 6, CellSpec(value=round(metrics.overall_cpvl, 2) if metrics.overall_cpvl else "No Valid Leads", formula='IF(C5>0,C6/C5,"No Valid Leads")', style=STYLE_KPI_VAL_CURR))
    put(6, 7, CellSpec(value="Target Max CPVL", style=STYLE_KPI_LABEL))
    put(6, 8, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(6, 9, CellSpec(value=metrics.target_max_cpvl, style=STYLE_KPI_VAL_CURR))
    put(6, 10, CellSpec(value="CPVL Target Status", style=STYLE_KPI_LABEL))
    put(6, 11, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(6, 12, CellSpec(value="MET" if metrics.cpvl_target_met else "NOT MET", formula='IF(ISNUMBER(F6),IF(F6<=I6,"MET","NOT MET"),"NOT MET")', style=STYLE_BADGE_PASS if metrics.cpvl_target_met else STYLE_BADGE_FAIL, is_numeric_formula=False))
    put(6, 13, CellSpec(value="", style=STYLE_BADGE_PASS if metrics.cpvl_target_met else STYLE_BADGE_FAIL))

    # Row 7: Combined status & budget utilisation
    put(7, 1, CellSpec(value="Combined Client Target (>=25 valid/day & <=₹800 CPVL)", style=STYLE_KPI_LABEL))
    for c_m in (2, 3):
        put(7, c_m, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(7, 4, CellSpec(value="TARGET MET" if metrics.overall_target_met else "TARGET NOT MET", formula='IF(AND(L5="MET",L6="MET"),"TARGET MET","TARGET NOT MET")', style=STYLE_BADGE_PASS if metrics.overall_target_met else STYLE_BADGE_FAIL, is_numeric_formula=False))
    for c_m in (5, 6):
        put(7, c_m, CellSpec(value="", style=STYLE_BADGE_PASS if metrics.overall_target_met else STYLE_BADGE_FAIL))
    put(7, 7, CellSpec(value="Configured Daily Budget", style=STYLE_KPI_LABEL))
    put(7, 8, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(7, 9, CellSpec(value=metrics.configured_daily_budget, formula="T15", style=STYLE_KPI_VAL_CURR))
    put(7, 10, CellSpec(value="Budget Utilisation", style=STYLE_KPI_LABEL))
    put(7, 11, CellSpec(value="", style=STYLE_KPI_LABEL))
    put(7, 12, CellSpec(value=(metrics.budget_utilisation_pct or 0) / 100.0, formula="U15", style=STYLE_PCT))
    put(7, 13, CellSpec(value="", style=STYLE_PCT))

    # Section 2: Campaign-Wise Summary (Rows 9-14)
    for c in range(1, 27):
        put(9, c, CellSpec(value="CAMPAIGN-WISE PERFORMANCE SUMMARY (ALL METRICS COMPUTED VIA FORMULAS)" if c == 1 else "", style=STYLE_SECTION_HDR))

    camp_headers = [
        "Campaign", "Platform", "Bid Strategy", "Impressions", "Clicks", "Total Spend (₹)",
        "Platform Leads", "CRM Enquiries", "Valid Leads", "Junk Leads", "Duplicate Leads",
        "Valid Lead Rate", "Hot Leads", "Warm Leads", "Cold Leads", "CTR", "Avg CPC (₹)",
        "Platform CPL (₹)", "CPVL (₹)", "Daily Budget (₹)", "Budget Utilisation",
        "Avg Search Impr. Share", "IS Lost – Budget", "IS Lost – Rank", "Meta Avg Frequency",
        "CPVL Target (<=₹800)",
    ]
    for c_idx, h in enumerate(camp_headers, start=1):
        put(10, c_idx, CellSpec(value=h, style=STYLE_TBL_HDR))

    for idx, cm in enumerate(metrics.campaigns):
        r = 11 + idx
        alt = (idx % 2 == 1)
        t_txt = STYLE_TEXT_ALT if alt else STYLE_TEXT
        t_int = STYLE_INT_ALT if alt else STYLE_INT
        t_ci = STYLE_CURR_INT_ALT if alt else STYLE_CURR_INT
        t_cd = STYLE_CURR_DEC_ALT if alt else STYLE_CURR_DEC
        t_pct = STYLE_PCT_ALT if alt else STYLE_PCT
        t_dec = STYLE_DEC_ALT if alt else STYLE_DEC

        put(r, 1, CellSpec(value=cm.campaign, style=t_txt))
        put(r, 2, CellSpec(value=cm.platform, style=t_txt))
        put(r, 3, CellSpec(value=cm.bid_strategy, style=t_txt))
        put(r, 4, CellSpec(value=cm.impressions, formula=f"SUMIFS('Campaign Data'!$H$2:$H${camp_end},'Campaign Data'!$C$2:$C${camp_end},A{r})", style=t_int))
        put(r, 5, CellSpec(value=cm.clicks, formula=f"SUMIFS('Campaign Data'!$I$2:$I${camp_end},'Campaign Data'!$C$2:$C${camp_end},A{r})", style=t_int))
        put(r, 6, CellSpec(value=cm.spend, formula=f"SUMIFS('Campaign Data'!$J$2:$J${camp_end},'Campaign Data'!$C$2:$C${camp_end},A{r})", style=t_ci))
        put(r, 7, CellSpec(value=cm.platform_leads, formula=f"SUMIFS('Campaign Data'!$K$2:$K${camp_end},'Campaign Data'!$C$2:$C${camp_end},A{r})", style=t_int))
        put(r, 8, CellSpec(value=cm.crm_leads, formula=f"COUNTIFS('CRM Leads'!$D$2:$D${crm_end},A{r})", style=t_int))
        put(r, 9, CellSpec(value=cm.valid_leads, formula=f"COUNTIFS('CRM Leads'!$D$2:$D${crm_end},A{r},'CRM Leads'!$K$2:$K${crm_end},\"Valid\")", style=t_int))
        put(r, 10, CellSpec(value=cm.junk_leads, formula=f"COUNTIFS('CRM Leads'!$D$2:$D${crm_end},A{r},'CRM Leads'!$K$2:$K${crm_end},\"Junk\")", style=t_int))
        put(r, 11, CellSpec(value=cm.duplicate_leads, formula=f"COUNTIFS('CRM Leads'!$D$2:$D${crm_end},A{r},'CRM Leads'!$K$2:$K${crm_end},\"Duplicate\")", style=t_int))
        put(r, 12, CellSpec(value=(cm.valid_lead_rate_pct or 0) / 100.0, formula=f'IF(H{r}>0,I{r}/H{r},"N/A")', style=t_pct))
        put(r, 13, CellSpec(value=cm.hot_leads, formula=f"COUNTIFS('CRM Leads'!$D$2:$D${crm_end},A{r},'CRM Leads'!$K$2:$K${crm_end},\"Valid\",'CRM Leads'!$L$2:$L${crm_end},\"Hot\")", style=t_int))
        put(r, 14, CellSpec(value=cm.warm_leads, formula=f"COUNTIFS('CRM Leads'!$D$2:$D${crm_end},A{r},'CRM Leads'!$K$2:$K${crm_end},\"Valid\",'CRM Leads'!$L$2:$L${crm_end},\"Warm\")", style=t_int))
        put(r, 15, CellSpec(value=cm.cold_leads, formula=f"COUNTIFS('CRM Leads'!$D$2:$D${crm_end},A{r},'CRM Leads'!$K$2:$K${crm_end},\"Valid\",'CRM Leads'!$L$2:$L${crm_end},\"Cold\")", style=t_int))
        put(r, 16, CellSpec(value=(cm.ctr_pct or 0) / 100.0, formula=f'IF(D{r}>0,E{r}/D{r},"N/A")', style=t_pct))
        put(r, 17, CellSpec(value=round(cm.avg_cpc, 2) if cm.avg_cpc is not None else "N/A", formula=f'IF(E{r}>0,F{r}/E{r},"N/A")', style=t_cd))
        put(r, 18, CellSpec(value=round(cm.platform_cpl, 2) if cm.platform_cpl is not None else "N/A", formula=f'IF(G{r}>0,F{r}/G{r},"N/A")', style=t_cd))
        put(r, 19, CellSpec(value=round(cm.cpvl, 2) if cm.cpvl is not None else "No Valid Leads", formula=f'IF(I{r}>0,F{r}/I{r},"No Valid Leads")', style=t_cd))
        put(r, 20, CellSpec(value=cm.configured_daily_budget, formula=f"AVERAGEIFS('Campaign Data'!$G$2:$G${camp_end},'Campaign Data'!$C$2:$C${camp_end},A{r})", style=t_ci))
        put(r, 21, CellSpec(value=(cm.budget_utilisation_pct or 0) / 100.0, formula=f'IF(SUMIFS(\'Campaign Data\'!$G$2:$G${camp_end},\'Campaign Data\'!$C$2:$C${camp_end},A{r})>0,F{r}/SUMIFS(\'Campaign Data\'!$G$2:$G${camp_end},\'Campaign Data\'!$C$2:$C${camp_end},A{r}),"N/A")', style=t_pct))

        sis_val = (cm.avg_search_impr_share_pct / 100.0) if cm.avg_search_impr_share_pct is not None else "N/A"
        isb_val = (cm.avg_impr_share_lost_budget_pct / 100.0) if cm.avg_impr_share_lost_budget_pct is not None else "N/A"
        isr_val = (cm.avg_impr_share_lost_rank_pct / 100.0) if cm.avg_impr_share_lost_rank_pct is not None else "N/A"
        frq_val = round(cm.avg_frequency, 2) if cm.avg_frequency is not None else "N/A"

        put(r, 22, CellSpec(value=sis_val, formula=f'IF(COUNTIFS(\'Campaign Data\'!$C$2:$C${camp_end},A{r},\'Campaign Data\'!$L$2:$L${camp_end},">0")>0,AVERAGEIFS(\'Campaign Data\'!$L$2:$L${camp_end},\'Campaign Data\'!$C$2:$C${camp_end},A{r})/100,"N/A")', style=t_pct, is_numeric_formula=isinstance(sis_val, float)))
        put(r, 23, CellSpec(value=isb_val, formula=f'IF(COUNTIFS(\'Campaign Data\'!$C$2:$C${camp_end},A{r},\'Campaign Data\'!$M$2:$M${camp_end},">=0")>0,AVERAGEIFS(\'Campaign Data\'!$M$2:$M${camp_end},\'Campaign Data\'!$C$2:$C${camp_end},A{r})/100,"N/A")', style=t_pct, is_numeric_formula=isinstance(isb_val, float)))
        put(r, 24, CellSpec(value=isr_val, formula=f'IF(COUNTIFS(\'Campaign Data\'!$C$2:$C${camp_end},A{r},\'Campaign Data\'!$N$2:$N${camp_end},">=0")>0,AVERAGEIFS(\'Campaign Data\'!$N$2:$N${camp_end},\'Campaign Data\'!$C$2:$C${camp_end},A{r})/100,"N/A")', style=t_pct, is_numeric_formula=isinstance(isr_val, float)))
        put(r, 25, CellSpec(value=frq_val, formula=f'IF(COUNTIFS(\'Campaign Data\'!$C$2:$C${camp_end},A{r},\'Campaign Data\'!$O$2:$O${camp_end},">0")>0,AVERAGEIFS(\'Campaign Data\'!$O$2:$O${camp_end},\'Campaign Data\'!$C$2:$C${camp_end},A{r}),"N/A")', style=t_dec, is_numeric_formula=isinstance(frq_val, float)))
        pass_cpvl = cm.cpvl is not None and cm.cpvl <= metrics.target_max_cpvl
        put(r, 26, CellSpec(value="PASS" if pass_cpvl else "BREACH", formula=f'IF(ISNUMBER(S{r}),IF(S{r}<=800,"PASS","BREACH"),"NO VALID LEADS")', style=STYLE_BADGE_PASS if pass_cpvl else STYLE_BADGE_FAIL, is_numeric_formula=False))

    # Row 15: Total / Portfolio row
    r_tot = 15

    put(r_tot, 1, CellSpec(value="Total / Portfolio", style=STYLE_TOTAL_TEXT))
    put(r_tot, 2, CellSpec(value="All Platforms", style=STYLE_TOTAL_TEXT))
    put(r_tot, 3, CellSpec(value="Portfolio Mix", style=STYLE_TOTAL_TEXT))
    for col_i, val in [(4, metrics.total_impressions), (5, metrics.total_clicks), (7, metrics.total_platform_leads), (8, metrics.total_crm_leads), (9, metrics.total_valid_leads), (10, metrics.total_junk_leads), (11, metrics.total_duplicate_leads), (13, metrics.hot_leads), (14, metrics.warm_leads), (15, metrics.cold_leads)]:
        col_let = _col_letter(col_i)
        put(r_tot, col_i, CellSpec(value=val, formula=f"SUM({col_let}11:{col_let}14)", style=STYLE_TOTAL_INT))
    put(r_tot, 6, CellSpec(value=metrics.total_spend, formula="SUM(F11:F14)", style=STYLE_TOTAL_CURR_INT))
    put(r_tot, 12, CellSpec(value=(metrics.valid_lead_rate_pct or 0) / 100.0, formula='IF(H15>0,I15/H15,"N/A")', style=STYLE_TOTAL_PCT))
    put(r_tot, 16, CellSpec(value=(metrics.overall_ctr_pct or 0) / 100.0, formula='IF(D15>0,E15/D15,"N/A")', style=STYLE_TOTAL_PCT))
    put(r_tot, 17, CellSpec(value=round(metrics.overall_avg_cpc or 0, 2), formula='IF(E15>0,F15/E15,"N/A")', style=STYLE_TOTAL_CURR_DEC))
    put(r_tot, 18, CellSpec(value=round(metrics.overall_platform_cpl or 0, 2), formula='IF(G15>0,F15/G15,"N/A")', style=STYLE_TOTAL_CURR_DEC))
    put(r_tot, 19, CellSpec(value=round(metrics.overall_cpvl or 0, 2) if metrics.overall_cpvl else "No Valid Leads", formula='IF(I15>0,F15/I15,"No Valid Leads")', style=STYLE_TOTAL_CURR_DEC))
    put(r_tot, 20, CellSpec(value=metrics.configured_daily_budget, formula="SUM(T11:T14)", style=STYLE_TOTAL_CURR_INT))
    put(r_tot, 21, CellSpec(value=(metrics.budget_utilisation_pct or 0) / 100.0, formula=f'IF(SUM(\'Campaign Data\'!$G$2:$G${camp_end})>0,F15/SUM(\'Campaign Data\'!$G$2:$G${camp_end}),"N/A")', style=STYLE_TOTAL_PCT))
    for col_i in (22, 23, 24, 25):
        put(r_tot, col_i, CellSpec(value="—", style=STYLE_TOTAL_TEXT))
    put(r_tot, 26, CellSpec(value="PASS" if metrics.cpvl_target_met else "BREACH", formula='IF(ISNUMBER(S15),IF(S15<=800,"PASS","BREACH"),"NO VALID LEADS")', style=STYLE_BADGE_PASS if metrics.cpvl_target_met else STYLE_BADGE_FAIL, is_numeric_formula=False))

    # Section 3: Day-by-Day Performance Table (Rows 17..32)
    for c in range(1, 8):
        put(17, c, CellSpec(value="DAY-BY-DAY SPEND & VALID LEADS (CHART SOURCE)" if c == 1 else "", style=STYLE_SECTION_HDR))
    daily_headers = ["Date", "Daily Spend (₹)", "Platform Leads", "CRM Enquiries", "Daily Valid Leads", "Daily CPVL (₹)", "25/Day Target"]
    for c_idx, h in enumerate(daily_headers, start=1):
        put(18, c_idx, CellSpec(value=h, style=STYLE_TBL_HDR))

    daily_start = 19
    for idx, d in enumerate(metrics.daily_totals):
        r = daily_start + idx
        alt = (idx % 2 == 1)
        put(r, 1, CellSpec(value=d["date_serial"], style=STYLE_DATE_ALT if alt else STYLE_DATE))
        put(r, 2, CellSpec(value=d["spend"], formula=f"SUMIFS('Campaign Data'!$J$2:$J${camp_end},'Campaign Data'!$A$2:$A${camp_end},A{r})", style=STYLE_CURR_INT_ALT if alt else STYLE_CURR_INT))
        put(r, 3, CellSpec(value=d["platform_leads"], formula=f"SUMIFS('Campaign Data'!$K$2:$K${camp_end},'Campaign Data'!$A$2:$A${camp_end},A{r})", style=STYLE_INT_ALT if alt else STYLE_INT))
        put(r, 4, CellSpec(value=d["crm_leads"], formula=f"COUNTIFS('CRM Leads'!$B$2:$B${crm_end},A{r})", style=STYLE_INT_ALT if alt else STYLE_INT))
        put(r, 5, CellSpec(value=d["valid_leads"], formula=f"COUNTIFS('CRM Leads'!$B$2:$B${crm_end},A{r},'CRM Leads'!$K$2:$K${crm_end},\"Valid\")", style=STYLE_INT_ALT if alt else STYLE_INT))
        put(r, 6, CellSpec(value=d["cpvl"] if d["cpvl"] is not None else "No Valid Leads", formula=f'IF(E{r}>0,B{r}/E{r},"No Valid Leads")', style=STYLE_CURR_DEC_ALT if alt else STYLE_CURR_DEC))
        met_day = d["valid_leads"] >= 25
        put(r, 7, CellSpec(value="MET" if met_day else "NOT MET", formula=f'IF(E{r}>=25,"MET","NOT MET")', style=STYLE_BADGE_PASS if met_day else STYLE_BADGE_FAIL, is_numeric_formula=False))

    daily_end = daily_start + len(metrics.daily_totals) - 1
    d_tot_row = daily_end + 1
    put(d_tot_row, 1, CellSpec(value="14-Day Total", style=STYLE_TOTAL_TEXT))
    put(d_tot_row, 2, CellSpec(value=metrics.total_spend, formula=f"SUM(B{daily_start}:B{daily_end})", style=STYLE_TOTAL_CURR_INT))
    put(d_tot_row, 3, CellSpec(value=metrics.total_platform_leads, formula=f"SUM(C{daily_start}:C{daily_end})", style=STYLE_TOTAL_INT))
    put(d_tot_row, 4, CellSpec(value=metrics.total_crm_leads, formula=f"SUM(D{daily_start}:D{daily_end})", style=STYLE_TOTAL_INT))
    put(d_tot_row, 5, CellSpec(value=metrics.total_valid_leads, formula=f"SUM(E{daily_start}:E{daily_end})", style=STYLE_TOTAL_INT))
    put(d_tot_row, 6, CellSpec(value=round(metrics.overall_cpvl or 0, 2), formula=f'IF(E{d_tot_row}>0,B{d_tot_row}/E{d_tot_row},"No Valid Leads")', style=STYLE_TOTAL_CURR_DEC))
    put(d_tot_row, 7, CellSpec(value="MET" if metrics.volume_target_met else "NOT MET", formula=f'IF(E{d_tot_row}>=350,"MET","NOT MET")', style=STYLE_BADGE_PASS if metrics.volume_target_met else STYLE_BADGE_FAIL, is_numeric_formula=False))

    # Section 4: Client WhatsApp Update Box (Rows 36-38)
    wa_hdr_row = d_tot_row + 2
    for c in range(1, 18):
        put(wa_hdr_row, c, CellSpec(value="CLIENT WHATSAPP UPDATE (<= 6 LINES)" if c == 1 else "", style=STYLE_SECTION_HDR))
    put(wa_hdr_row + 1, 1, CellSpec(value=whatsapp_text, style=STYLE_WHATSAPP))
    for c in range(2, 18):
        put(wa_hdr_row + 1, c, CellSpec(value="", style=STYLE_WHATSAPP))

    widths = {
        1: 30, 2: 14, 3: 32, 4: 13, 5: 13, 6: 15, 7: 14, 8: 14, 9: 12, 10: 11, 11: 14,
        12: 14, 13: 11, 14: 11, 15: 11, 16: 10, 17: 13, 18: 15, 19: 13, 20: 15, 21: 16,
        22: 16, 23: 15, 24: 15, 25: 16, 26: 18,
    }
    merges = [
        "A1:Z1", "A2:Z2", "A4:N4",
        "A5:B5", "D5:E5", "G5:H5", "J5:K5", "L5:M5",
        "A6:B6", "D6:E6", "G6:H6", "J6:K6", "L6:M6",
        "A7:C7", "D7:F7", "G7:H7", "J7:K7", "L7:M7",
        "A9:Z9", "A17:G17",
        f"A{wa_hdr_row}:Q{wa_hdr_row}",
        f"A{wa_hdr_row + 1}:Q{wa_hdr_row + 1}",
    ]
    row_heights = {1: 28, 2: 20, 4: 22, 5: 21, 6: 21, 7: 22, 9: 22, 10: 30, 17: 22, 18: 26, wa_hdr_row: 22, wa_hdr_row + 1: 125}
    cf = [
        ("L5:M6", 'L5="MET"', 0), ("L5:M6", 'L5="NOT MET"', 1),
        ("D7:F7", 'D7="TARGET MET"', 0), ("D7:F7", 'D7="TARGET NOT MET"', 1),
        ("Z11:Z15", 'Z11="PASS"', 0), ("Z11:Z15", 'Z11="BREACH"', 1),
        (f"G{daily_start}:G{d_tot_row}", f'G{daily_start}="MET"', 0),
        (f"G{daily_start}:G{d_tot_row}", f'G{daily_start}="NOT MET"', 1),
    ]
    return _render_sheet_xml(
        rows,
        widths,
        row_heights=row_heights,
        merged_cells=merges,
        conditional_rules=cf,
        has_drawing=True,
        landscape_fit_one_page=True,
    )


def _build_tabular_sheet(
    headers: List[str],
    records: List[Dict[str, Any]],
    widths: Dict[int, float],
    wrap_cols: Optional[set[str]] = None,
    pct_cols: Optional[set[str]] = None,
    badge_cols: Optional[set[str]] = None,
    extra_formulas: Optional[Dict[Tuple[int, str], Tuple[str, Any, int]]] = None,
) -> str:
    wrap_cols = wrap_cols or set()
    pct_cols = pct_cols or set()
    badge_cols = badge_cols or set()
    extra_formulas = extra_formulas or {}

    rows: Dict[int, Dict[int, CellSpec]] = {1: {}}
    for c_idx, h in enumerate(headers, start=1):
        rows[1][c_idx] = CellSpec(value=h, style=STYLE_TBL_HDR)

    row_heights: Dict[int, float] = {1: 28}
    for r_offset, rec in enumerate(records, start=2):
        alt = (r_offset % 2 == 1)
        rows[r_offset] = {}
        max_len = 0
        for c_idx, h in enumerate(headers, start=1):
            if (r_offset, h) in extra_formulas:
                formula_str, val, st = extra_formulas[(r_offset, h)]
                rows[r_offset][c_idx] = CellSpec(value=val, formula=formula_str, style=st, is_numeric_formula=isinstance(val, (int, float)))
                continue
            val = rec.get(h)
            if isinstance(val, str):
                max_len = max(max_len, len(val))
            if h in pct_cols:
                if val is None or val == "":
                    rows[r_offset][c_idx] = CellSpec(value="N/A", style=STYLE_TEXT_ALT if alt else STYLE_TEXT)
                else:
                    rows[r_offset][c_idx] = CellSpec(value=float(val) / 100.0, style=STYLE_PCT_ALT if alt else STYLE_PCT)
            elif h in badge_cols:
                s_val = str(val or "")
                if any(k in s_val for k in ("Auto-approved", "Approved", "Executed", "PASS", "OK", "SUCCESS", "LIVE")):
                    st = STYLE_BADGE_PASS
                elif any(k in s_val for k in ("Pending", "Recommendation", "WARN", "SIMULATED")):
                    st = STYLE_BADGE_WARN
                elif any(k in s_val for k in ("Rejected", "Failed", "Active", "BREACH")):
                    st = STYLE_BADGE_FAIL
                else:
                    st = STYLE_TEXT_ALT if alt else STYLE_TEXT
                rows[r_offset][c_idx] = CellSpec(value=s_val, style=st)
            elif h in wrap_cols:
                rows[r_offset][c_idx] = CellSpec(value=val, style=STYLE_WRAP_ALT if alt else STYLE_WRAP)
            else:
                rows[r_offset][c_idx] = CellSpec(value=val, style=STYLE_TEXT_ALT if alt else STYLE_TEXT)
        if wrap_cols and max_len > 60:
            row_heights[r_offset] = min(90.0, max(24.0, (max_len / 55.0) * 15.0))

    last_col = _col_letter(len(headers))
    last_row = max(2, len(records) + 1)
    return _render_sheet_xml(
        rows,
        widths,
        row_heights=row_heights,
        freeze_row=1,
        auto_filter_ref=f"A1:{last_col}{last_row}" if records else None,
    )


def build_report_workbook(
    output_path: Path,
    campaign_headers: List[str],
    campaign_rows: List[Dict[str, Any]],
    crm_headers: List[str],
    crm_rows: List[Dict[str, Any]],
    classified_leads: List[ClassifiedLead],
    metrics: PortfolioMetrics,
    bid_suggestions: List[Dict[str, Any]],
    change_log: List[Dict[str, Any]],
    alerts: List[Dict[str, Any]],
    run_log: List[Dict[str, Any]],
    whatsapp_text: str,
) -> Path:
    """Build the complete 7-tab Google-Sheets-compatible Nova_Campaign_Report.xlsx workbook."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    daily_start = 19
    daily_end = daily_start + len(metrics.daily_totals) - 1

    sheet1_summary = _build_summary_sheet(metrics, len(campaign_rows), len(crm_rows), whatsapp_text)
    sheet2_campaign = _build_campaign_data_sheet(campaign_rows, campaign_headers)
    sheet3_crm = _build_crm_leads_sheet(crm_rows, classified_leads, crm_headers)

    bid_headers = [
        "Date", "Campaign", "Current Bid/Target", "Proposed Bid/Target", "Percentage Change",
        "Recommended Action", "Reason", "Evidence", "Expected Impact",
        "Approval Required", "Approval Status", "Execution Status",
    ]
    bid_records = []
    bid_formulas: Dict[Tuple[int, str], Tuple[str, Any, int]] = {}
    for idx, b in enumerate(bid_suggestions, start=2):
        alt = (idx % 2 == 1)
        cur_num = b.get("current_value")
        prop_num = b.get("proposed_value")
        bid_records.append(
            {
                "Date": b.get("date"),
                "Campaign": b.get("campaign"),
                "Current Bid/Target": cur_num if cur_num is not None else b.get("current_display"),
                "Proposed Bid/Target": prop_num if prop_num is not None else b.get("proposed_display"),
                "Percentage Change": b.get("pct_change"),
                "Recommended Action": b.get("action_type"),
                "Reason": b.get("reason"),
                "Evidence": b.get("evidence"),
                "Expected Impact": b.get("expected_impact"),
                "Approval Required": "Yes" if b.get("approval_required") else "No",
                "Approval Status": b.get("approval_status"),
                "Execution Status": b.get("execution_status"),
            }
        )
        if cur_num is not None and isinstance(cur_num, (int, float)) and cur_num > 0 and isinstance(prop_num, (int, float)):
            pct_val = (prop_num - cur_num) / cur_num
            bid_formulas[(idx, "Percentage Change")] = (f'IF(AND(ISNUMBER(C{idx}),C{idx}>0,ISNUMBER(D{idx})),(D{idx}-C{idx})/C{idx},"N/A")', pct_val, STYLE_PCT_ALT if alt else STYLE_PCT)
        else:
            bid_formulas[(idx, "Percentage Change")] = (f'IF(AND(ISNUMBER(C{idx}),C{idx}>0,ISNUMBER(D{idx})),(D{idx}-C{idx})/C{idx},"N/A")', "N/A", STYLE_TEXT_ALT if alt else STYLE_TEXT)

    sheet4_bids = _build_tabular_sheet(
        bid_headers,
        bid_records,
        widths={1: 12, 2: 30, 3: 24, 4: 28, 5: 17, 6: 24, 7: 45, 8: 45, 9: 38, 10: 16, 11: 20, 12: 26},
        wrap_cols={"Current Bid/Target", "Proposed Bid/Target", "Reason", "Evidence", "Expected Impact"},
        badge_cols={"Approval Status", "Execution Status"},
        extra_formulas=bid_formulas,
    )

    chg_headers = [
        "Action ID", "Timestamp", "Campaign", "Original Setting", "Proposed Setting",
        "Change Percentage", "Reason", "Evidence", "Approval Requirement",
        "Approval Status", "Approver", "Execution Status", "Execution Timestamp", "Error Details",
    ]
    chg_records = [
        {
            "Action ID": e.get("action_id"),
            "Timestamp": e.get("timestamp"),
            "Campaign": e.get("campaign"),
            "Original Setting": e.get("original_setting"),
            "Proposed Setting": e.get("proposed_setting"),
            "Change Percentage": e.get("change_percentage"),
            "Reason": e.get("reason"),
            "Evidence": e.get("evidence"),
            "Approval Requirement": e.get("approval_requirement"),
            "Approval Status": e.get("approval_status"),
            "Approver": e.get("approver") or "—",
            "Execution Status": e.get("execution_status"),
            "Execution Timestamp": e.get("execution_timestamp") or "—",
            "Error Details": e.get("error_details") or "—",
        }
        for e in change_log
    ]
    sheet5_changelog = _build_tabular_sheet(
        chg_headers,
        chg_records,
        widths={1: 20, 2: 22, 3: 30, 4: 24, 5: 28, 6: 16, 7: 45, 8: 45, 9: 28, 10: 18, 11: 24, 12: 28, 13: 22, 14: 24},
        wrap_cols={"Original Setting", "Proposed Setting", "Reason", "Evidence", "Error Details"},
        pct_cols={"Change Percentage"},
        badge_cols={"Approval Status", "Execution Status"},
    )

    alert_headers = ["Alert ID", "Date", "Campaign", "Alert Type", "Observed Values", "Threshold", "Explanation", "Timestamp", "Status"]
    alert_records = [
        {
            "Alert ID": a.get("alert_id"),
            "Date": a.get("date"),
            "Campaign": a.get("campaign"),
            "Alert Type": a.get("alert_type"),
            "Observed Values": a.get("observed_values"),
            "Threshold": a.get("threshold"),
            "Explanation": a.get("explanation"),
            "Timestamp": a.get("timestamp"),
            "Status": a.get("status"),
        }
        for a in alerts
    ]
    sheet6_alerts = _build_tabular_sheet(
        alert_headers,
        alert_records,
        widths={1: 22, 2: 12, 3: 30, 4: 26, 5: 42, 6: 34, 7: 50, 8: 22, 9: 12},
        wrap_cols={"Observed Values", "Threshold", "Explanation"},
        badge_cols={"Status"},
    )

    run_headers = [
        "Run ID", "Timestamp", "Mode", "Model", "Source SHA256", "Leads Processed",
        "New Alerts Added", "Total Alerts", "New Change Log Added", "JSON Valid", "Status", "Notes",
    ]
    run_records = [
        {
            "Run ID": r.get("run_id"),
            "Timestamp": r.get("timestamp"),
            "Mode": r.get("mode"),
            "Model": r.get("model_name"),
            "Source SHA256": r.get("source_sha256", "")[:16] + "...",
            "Leads Processed": r.get("leads_processed"),
            "New Alerts Added": r.get("new_alerts_added"),
            "Total Alerts": r.get("total_alerts"),
            "New Change Log Added": r.get("new_changelog_added"),
            "JSON Valid": "SUCCESS" if r.get("json_valid") else "FAILED",
            "Status": r.get("status"),
            "Notes": r.get("notes", ""),
        }
        for r in run_log
    ]
    sheet7_runlog = _build_tabular_sheet(
        run_headers,
        run_records,
        widths={1: 22, 2: 22, 3: 18, 4: 38, 5: 20, 6: 15, 7: 16, 8: 13, 9: 18, 10: 12, 11: 14, 12: 45},
        wrap_cols={"Notes"},
        badge_cols={"JSON Valid", "Status"},
    )

    sheet_names = [
        "Summary",
        "Campaign Data",
        "CRM Leads",
        "Bid Suggestions",
        "Change Log",
        "Alerts",
        "Agent Run Log",
    ]

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet3.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet4.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet5.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet6.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet7.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/drawings/drawing1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>
  <Override PartName="/xl/charts/chart1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml"/>
</Types>"""

    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

    sheets_xml = "".join(
        f'<sheet name="{escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>'
        for idx, name in enumerate(sheet_names, start=1)
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<calcPr calcId="191029" fullCalcOnLoad="1"/>'
        f"<sheets>{sheets_xml}</sheets>"
        "</workbook>"
    )

    wb_rels_items = "".join(
        f'<Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{idx}.xml"/>'
        for idx in range(1, 8)
    ) + '<Relationship Id="rId8" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{wb_rels_items}</Relationships>"
    )

    sheet1_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>
</Relationships>"""

    drawing1_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" Target="../charts/chart1.xml"/>
</Relationships>"""

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", _styles_xml())
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_summary)
        zf.writestr("xl/worksheets/_rels/sheet1.xml.rels", sheet1_rels)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_campaign)
        zf.writestr("xl/worksheets/sheet3.xml", sheet3_crm)
        zf.writestr("xl/worksheets/sheet4.xml", sheet4_bids)
        zf.writestr("xl/worksheets/sheet5.xml", sheet5_changelog)
        zf.writestr("xl/worksheets/sheet6.xml", sheet6_alerts)
        zf.writestr("xl/worksheets/sheet7.xml", sheet7_runlog)
        zf.writestr("xl/drawings/drawing1.xml", _drawing_xml())
        zf.writestr("xl/drawings/_rels/drawing1.xml.rels", drawing1_rels)
        zf.writestr("xl/charts/chart1.xml", _chart_xml(daily_start, daily_end))

    return output_path
