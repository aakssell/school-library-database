# Автор: Кошелева Екатерина
"""Эталон стилей ГОСТ 7.32-2017 для записки: reference.docx (python-docx).

Имена стилей совпадают с теми, что выдаёт pandoc 3.13 (идентификаторы
стиля: Normal, Heading1..3, TableCaption, ImageCaption, SourceCode,
VerbatimChar, Compact, Table, FigureTable, TOCHeading и другие).
Запуск из корня проекта:
    .venv\\Scripts\\python.exe docs\\paper\\build\\make_reference.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor

BUILD_DIR = Path(__file__).resolve().parent
OUT_PATH = BUILD_DIR / "reference.docx"

FONT_MAIN = "Times New Roman"
FONT_CODE = "Consolas"

# Идентификаторы стилей, которые pandoc использует в выходном документе.
# После сборки эталона наличие каждого проверяется.
PANDOC_STYLE_IDS = [
    "Normal", "BodyText", "FirstParagraph", "Compact", "Title",
    "Heading1", "Heading2", "Heading3", "SectionNumber", "TableCaption",
    "ImageCaption", "Caption", "Figure", "CaptionedFigure", "Table",
    "FigureTable", "SourceCode", "VerbatimChar", "TOCHeading", "Hyperlink",
]

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _clear_formatting(style) -> None:
    """Убрать прямое форматирование стиля (наследуется от базового)."""
    el = style.element
    for tag in ("w:pPr", "w:rPr"):
        node = el.find(qn(tag))
        if node is not None:
            el.remove(node)


def _kill_theme_fonts(style) -> None:
    """Убрать ссылки на шрифты темы (перебивают явный шрифт)."""
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is not None:
        for attr in ("asciiTheme", "hAnsiTheme", "cstheme", "eastAsiaTheme"):
            key = qn(f"w:{attr}")
            if key in rFonts.attrib:
                del rFonts.attrib[key]
    color = rPr.find(qn("w:color"))
    if color is not None and color.get(qn("w:val")) not in (None, "auto", "000000"):
        rPr.remove(color)
    for tag in ("w:i", "w:iCs"):
        node = rPr.find(qn(tag))
        if node is not None:
            rPr.remove(node)


def _set_lang_russian(doc: Document) -> None:
    """Язык проверки по умолчанию — русский (docDefaults)."""
    styles_el = doc.styles.element
    dd = styles_el.find(qn("w:docDefaults"))
    if dd is None:
        dd = OxmlElement("w:docDefaults")
        styles_el.insert(0, dd)
    rpr_default = dd.find(qn("w:rPrDefault"))
    if rpr_default is None:
        rpr_default = OxmlElement("w:rPrDefault")
        dd.insert(0, rpr_default)
    rPr = rpr_default.find(qn("w:rPr"))
    if rPr is None:
        rPr = OxmlElement("w:rPr")
        rpr_default.append(rPr)
    lang = rPr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        rPr.append(lang)
    lang.set(qn("w:val"), "ru-RU")


def _set_update_fields(doc: Document) -> None:
    """Word обновит поля (оглавление) при открытии документа.

    По схеме CT_Settings w:updateFields стоит после w:zoom/w:proofState
    и до w:compat; вставляется непосредственно перед w:compat (в шаблоне
    python-docx между ними нет других элементов).
    """
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is not None:
        return
    node = OxmlElement("w:updateFields")
    node.set(qn("w:val"), "true")
    compat = settings.find(qn("w:compat"))
    if compat is not None:
        compat.addprevious(node)
    else:
        settings.append(node)


def _add_or_get(doc: Document, name: str, style_type, base_name: str | None):
    """Стиль по имени: существующий или новый с базовым стилем."""
    try:
        style = doc.styles[name]
    except KeyError:
        style = doc.styles.add_style(name, style_type)
    if base_name is not None:
        style.base_style = doc.styles[base_name]
    return style


def _page_setup(doc: Document) -> None:
    """Лист A4 книжный, поля 30/15/20/20 мм; колонтитул с полем PAGE."""
    sec = doc.sections[0]
    sec.page_width = Mm(210)
    sec.page_height = Mm(297)
    sec.left_margin = Mm(30)
    sec.right_margin = Mm(15)
    sec.top_margin = Mm(20)
    sec.bottom_margin = Mm(20)
    footer = sec.footer
    footer.is_linked_to_previous = False
    para = footer.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para.paragraph_format.first_line_indent = Pt(0)
    para.paragraph_format.line_spacing = 1.0
    run = para.add_run()
    run.font.name = FONT_MAIN
    run.font.size = Pt(14)
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " PAGE ")
    field_run = OxmlElement("w:r")
    field_run.append(OxmlElement("w:t"))
    field.append(field_run)
    run._r.addprevious(field)


def _style_normal(doc: Document) -> None:
    """Normal: Times New Roman 14 пт, интервал 1,5, отступ 1,25 см, по ширине."""
    style = doc.styles["Normal"]
    style.font.name = FONT_MAIN
    style.font.size = Pt(14)
    pf = style.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf.line_spacing = 1.5
    pf.first_line_indent = Cm(1.25)
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)


def _style_headings(doc: Document) -> None:
    """Заголовки: Times New Roman 14 пт, полужирные; главы с новой страницы."""
    spacings = {"Heading 1": (18, 12), "Heading 2": (12, 6), "Heading 3": (12, 6)}
    for name, (before, after) in spacings.items():
        style = doc.styles[name]
        style.font.name = FONT_MAIN
        style.font.size = Pt(14)
        style.font.bold = True
        style.font.color.rgb = RGBColor(0, 0, 0)
        _kill_theme_fonts(style)
        pf = style.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.first_line_indent = Cm(1.25)
        pf.space_before = Pt(before)
        pf.space_after = Pt(after)
        pf.keep_with_next = True
        if name == "Heading 1":
            pf.page_break_before = True


def _style_body(doc: Document) -> None:
    """Текстовые стили pandoc: First Paragraph и Body Text наследуют Normal."""
    for name in ("Body Text", "First Paragraph"):
        style = _add_or_get(doc, name, WD_STYLE_TYPE.PARAGRAPH, "Normal")
        _clear_formatting(style)
    # Compact — текст в таблицах и плотных списках: 12 пт, одинарный.
    compact = _add_or_get(doc, "Compact", WD_STYLE_TYPE.PARAGRAPH, "Body Text")
    _clear_formatting(compact)
    compact.font.size = Pt(12)
    pf = compact.paragraph_format
    pf.line_spacing = 1.0
    pf.first_line_indent = Pt(0)
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)


def _style_captions(doc: Document) -> None:
    """Подписи таблиц (слева) и рисунков (по центру): 12 пт, одинарный."""
    table_cap = _add_or_get(doc, "Table Caption", WD_STYLE_TYPE.PARAGRAPH, "Normal")
    _clear_formatting(table_cap)
    table_cap.font.size = Pt(12)
    pf = table_cap.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pf.line_spacing = 1.0
    pf.first_line_indent = Pt(0)
    pf.space_before = Pt(6)
    pf.space_after = Pt(3)
    pf.keep_with_next = True

    image_cap = _add_or_get(doc, "Image Caption", WD_STYLE_TYPE.PARAGRAPH, "Normal")
    _clear_formatting(image_cap)
    image_cap.font.size = Pt(12)
    pf = image_cap.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.line_spacing = 1.0
    pf.first_line_indent = Pt(0)
    pf.space_before = Pt(6)
    pf.space_after = Pt(6)

    caption = _add_or_get(doc, "Caption", WD_STYLE_TYPE.PARAGRAPH, "Image Caption")
    _clear_formatting(caption)


def _style_code(doc: Document) -> None:
    """Листинги: Consolas 9 пт, одинарный; код в строке — Consolas 12 пт."""
    source = _add_or_get(doc, "Source Code", WD_STYLE_TYPE.PARAGRAPH, "Normal")
    _clear_formatting(source)
    source.font.name = FONT_CODE
    source.font.size = Pt(9)
    pf = source.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pf.line_spacing = 1.0
    pf.first_line_indent = Pt(0)
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)

    verbatim = _add_or_get(doc, "Verbatim Char", WD_STYLE_TYPE.CHARACTER, None)
    _clear_formatting(verbatim)
    verbatim.font.name = FONT_CODE
    verbatim.font.size = Pt(12)

    number = _add_or_get(doc, "SectionNumber", WD_STYLE_TYPE.CHARACTER, None)
    _clear_formatting(number)


def _style_figures(doc: Document) -> None:
    """Рисунки по центру; таблица-обёртка рисунка без рамок."""
    for name in ("Figure", "CaptionedFigure"):
        style = _add_or_get(doc, name, WD_STYLE_TYPE.PARAGRAPH, "Normal")
        _clear_formatting(style)
        pf = style.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.line_spacing = 1.0
        pf.first_line_indent = Pt(0)
        pf.space_before = Pt(6)
        pf.space_after = Pt(0)
        pf.keep_with_next = name == "CaptionedFigure"


def _style_tables(doc: Document) -> None:
    """Таблицы: рамки 0,5 пт; обёртка рисунка — без рамок."""
    def _replace_tbl_pr(style, tbl_pr_xml: str | None) -> None:
        """Заменить свойства таблицы (tblPr) в стиле-эталоне таблицы."""
        el = style.element
        for node in el.findall(qn("w:tblPr")):
            el.remove(node)
        if tbl_pr_xml is not None:
            el.append(parse_xml(tbl_pr_xml))

    table = _add_or_get(doc, "Table", WD_STYLE_TYPE.TABLE, None)
    _replace_tbl_pr(
        table,
        f'<w:tblPr xmlns:w="{W_NS}">'
        '<w:tblBorders>'
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '</w:tblBorders>'
        '</w:tblPr>',
    )

    figure_table = _add_or_get(doc, "FigureTable", WD_STYLE_TYPE.TABLE, None)
    _replace_tbl_pr(figure_table, f'<w:tblPr xmlns:w="{W_NS}"/>')


def _style_toc(doc: Document) -> None:
    """Заголовок оглавления и уровни содержания: 12 пт, одинарный."""
    heading = _add_or_get(doc, "TOC Heading", WD_STYLE_TYPE.PARAGRAPH, "Normal")
    _clear_formatting(heading)
    heading.font.name = FONT_MAIN
    heading.font.size = Pt(14)
    heading.font.bold = True
    pf = heading.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.line_spacing = 1.5
    pf.first_line_indent = Pt(0)
    pf.space_before = Pt(0)
    pf.space_after = Pt(12)
    for level in (1, 2, 3):
        name = f"toc {level}"
        try:
            style = doc.styles[name]
        except KeyError:
            style = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = doc.styles["Normal"]
        style.element.set(qn("w:styleId"), f"TOC{level}")
        _clear_formatting(style)
        style.font.size = Pt(12)
        pf = style.paragraph_format
        pf.line_spacing = 1.0
        pf.first_line_indent = Pt(0)
        pf.space_before = Pt(2)
        pf.space_after = Pt(2)
        pf.left_indent = Cm(0.25 * (level - 1))
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        try:
            doc.styles[
                {1: "toc 1", 2: "toc 2", 3: "toc 3"}[level]
            ].next_paragraph_style = doc.styles["Normal"]
        except Exception:  # noqa: BLE001 - необязательная настройка
            pass


def _style_appendix_and_misc(doc: Document) -> None:
    """Служебные стили: шапки приложений, заголовок файла, гиперссылки."""
    status = _add_or_get(doc, "AppendixStatus", WD_STYLE_TYPE.PARAGRAPH, "Normal")
    _clear_formatting(status)
    pf = status.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.first_line_indent = Pt(0)
    pf.space_before = Pt(0)
    pf.space_after = Pt(3)

    title = _add_or_get(doc, "AppendixTitle", WD_STYLE_TYPE.PARAGRAPH, "Normal")
    _clear_formatting(title)
    title.font.bold = True
    pf = title.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.first_line_indent = Pt(0)
    pf.space_before = Pt(3)
    pf.space_after = Pt(12)

    doc_title = _add_or_get(doc, "Title", WD_STYLE_TYPE.PARAGRAPH, "Normal")
    _clear_formatting(doc_title)
    doc_title.font.size = Pt(16)
    doc_title.font.bold = True
    doc_title.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER

    link = _add_or_get(doc, "Hyperlink", WD_STYLE_TYPE.CHARACTER, None)
    _clear_formatting(link)

    bibliography = _add_or_get(doc, "Bibliography", WD_STYLE_TYPE.PARAGRAPH, "Normal")
    _clear_formatting(bibliography)


def _verify(doc: Document) -> list[str]:
    """Проверить наличие всех стилей, на которые ссылается pandoc."""
    present = {
        el.get(qn("w:styleId"))
        for el in doc.styles.element.findall(qn("w:style"))
    }
    return [sid for sid in PANDOC_STYLE_IDS if sid not in present]


def main() -> int:
    """Собрать reference.docx и проверить стили pandoc."""
    doc = Document()
    _page_setup(doc)
    _set_lang_russian(doc)
    _set_update_fields(doc)
    _style_normal(doc)
    _style_headings(doc)
    _style_body(doc)
    _style_captions(doc)
    _style_code(doc)
    _style_figures(doc)
    _style_tables(doc)
    _style_toc(doc)
    _style_appendix_and_misc(doc)
    missing = _verify(doc)
    if missing:
        print("ОШИБКА: в эталоне нет стилей pandoc:", ", ".join(missing))
        return 1
    doc.save(str(OUT_PATH))
    print(f"Эталон стилей собран: {OUT_PATH}")
    print(f"Проверено стилей pandoc: {len(PANDOC_STYLE_IDS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
