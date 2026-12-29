# Автор: Кошелева Екатерина
"""Проверки структуры и оформления собранной записки: 13 проверок плана
и регрессионная проверка 14 (порядок XML-элементов).

Запуск из корня проекта:
    .venv\\Scripts\\python.exe docs\\paper\\build\\check_docx.py [файл.docx]

Каждая проверка печатает «OK» или «FAIL» с пояснением; код возврата —
0, если все проверки пройдены, и 1, если хотя бы одна не пройдена.
Проверка 10 (заглушки реквизитов) — отчёт, а не сбой.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

ROOT = Path(__file__).resolve().parents[3]
DOCX_DEFAULT = ROOT / "docs" / "coursework" / "Poyasnitelnaya_zapiska.docx"
MANIFEST_DEFAULT = (
    ROOT / "docs" / "paper" / "build" / "out" / "appendix_sources.json"
)

AUTHOR = "Кошелева Екатерина"
SOURCES_HEADING = "СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ"
TOC_HEADING = "СОДЕРЖАНИЕ"

# Геометрия страницы ГОСТ: A4 книжный, поля 30/15/20/20 мм (в твипах).
PGSZ_W, PGSZ_H = 11906, 16838
PGMAR = {"top": 1134, "right": 850, "bottom": 1134, "left": 1701}

# Отступ первой строки 1,25 см = 709 твипов (допуск на округление).
FIRST_LINE_TWIPS = 709

CAPTION_STYLES = ("TableCaption", "ImageCaption")
HEADING_STYLES = ("Heading1", "Heading2", "Heading3")


# ---------- Вспомогательные функции чтения документа ----------

def para_text(p) -> str:
    """Текст абзаца: w:t, разрывы строк и табуляция."""
    parts: list[str] = []
    for node in p.iter():
        if node.tag == qn("w:t"):
            parts.append(node.text or "")
        elif node.tag in (qn("w:br"), qn("w:cr")):
            parts.append("\n")
        elif node.tag == qn("w:tab"):
            parts.append("\t")
    return "".join(parts)


def para_style(p) -> str:
    """Идентификатор стиля абзаца (пусто, если стиль не задан)."""
    pPr = p.find(qn("w:pPr"))
    if pPr is None:
        return ""
    ps = pPr.find(qn("w:pStyle"))
    return ps.get(qn("w:val")) if ps is not None else ""


def body_children(doc: Document) -> list:
    """Непосредственные дети тела документа в порядке следования."""
    return list(doc.element.body.iterchildren())


def all_paragraphs(doc: Document) -> list:
    """Все абзацы тела (включая таблицы и оглавление) в порядке документа."""
    return list(doc.element.body.iter(qn("w:p")))


def full_text(doc: Document) -> str:
    """Весь текст документа, абзацы склеены переводами строк."""
    return "\n".join(para_text(p) for p in all_paragraphs(doc))


def style_of(doc: Document, name: str):
    """Стиль по имени; None, если стиля нет (вместо исключения)."""
    try:
        return doc.styles[name]
    except KeyError:
        return None


def _int_attr(el, attr: str) -> int | None:
    if el is None:
        return None
    val = el.get(qn(f"w:{attr}"))
    return int(val) if val is not None else None


def _twips(length) -> int | None:
    if length is None:
        return None
    return length.twips


# ---------- Проверки ----------

def check_styles(doc: Document) -> list[str]:
    """1. Стили Normal и заголовков по ГОСТ."""
    problems: list[str] = []
    normal = style_of(doc, "Normal")
    if normal is None:
        return ["стиль Normal отсутствует"]
    if normal.font.name != "Times New Roman":
        problems.append(f"Normal: шрифт {normal.font.name!r}, а не Times New Roman")
    if normal.font.size != Pt(14):
        problems.append(f"Normal: размер {normal.font.size}, а не 14 пт")
    pf = normal.paragraph_format
    if pf.line_spacing != 1.5:
        problems.append(f"Normal: межстрочный интервал {pf.line_spacing}, а не 1,5")
    indent = _twips(pf.first_line_indent)
    if indent is None or abs(indent - FIRST_LINE_TWIPS) > 2:
        problems.append(f"Normal: отступ первой строки {indent} твипов, а не ~{FIRST_LINE_TWIPS}")
    if pf.alignment != WD_ALIGN_PARAGRAPH.JUSTIFY:
        problems.append("Normal: выравнивание не по ширине")
    for name in ("Heading 1", "Heading 2", "Heading 3"):
        heading = style_of(doc, name)
        if heading is None:
            problems.append(f"стиль {name!r} отсутствует")
            continue
        if heading.font.name != "Times New Roman":
            problems.append(f"{name}: шрифт {heading.font.name!r}")
        if heading.font.size != Pt(14):
            problems.append(f"{name}: размер {heading.font.size}, а не 14 пт")
        if not heading.font.bold:
            problems.append(f"{name}: нет полужирного")
    h1 = style_of(doc, "Heading 1")
    if h1 is not None and not h1.paragraph_format.page_break_before:
        problems.append("Heading 1: нет разрыва страницы перед заголовком")
    return problems


def check_margins(doc: Document) -> list[str]:
    """2. Поля и формат листа во всех секциях."""
    problems: list[str] = []
    sectprs = list(doc.element.body.iter(qn("w:sectPr")))
    if not sectprs:
        return ["в документе нет ни одной секции"]
    for idx, sp in enumerate(sectprs, start=1):
        label = f"секция {idx}"
        pgSz = sp.find(qn("w:pgSz"))
        if pgSz is None:
            problems.append(f"{label}: не задан размер листа")
        else:
            if _int_attr(pgSz, "w") != PGSZ_W or _int_attr(pgSz, "h") != PGSZ_H:
                problems.append(
                    f"{label}: лист {_int_attr(pgSz, 'w')}x{_int_attr(pgSz, 'h')},"
                    f" а не A4 ({PGSZ_W}x{PGSZ_H})"
                )
            if pgSz.get(qn("w:orient")) not in (None, "portrait"):
                problems.append(f"{label}: ориентация не книжная")
        pgMar = sp.find(qn("w:pgMar"))
        if pgMar is None:
            problems.append(f"{label}: не заданы поля")
            continue
        for side, expected in PGMAR.items():
            actual = _int_attr(pgMar, side)
            if actual is None or abs(actual - expected) > 2:
                problems.append(
                    f"{label}: поле {side} = {actual} твипов, ожидается ~{expected}"
                )
    return problems


def check_footers(doc: Document) -> list[str]:
    """3. Колонтитулы: номер страницы в основной секции, титула нет."""
    problems: list[str] = []
    sectprs = list(doc.element.body.iter(qn("w:sectPr")))
    if len(sectprs) < 2:
        return ["секций меньше двух: титульный лист не выделен отдельно"]
    title_sp, main_sp = sectprs[0], sectprs[-1]
    for tag in ("w:footerReference", "w:headerReference"):
        if title_sp.find(qn(tag)) is not None:
            problems.append(f"у титульной секции есть колонтитул ({tag})")
    fr = main_sp.find(qn("w:footerReference"))
    if fr is None:
        problems.append("у основной секции нет нижнего колонтитула")
        return problems
    try:
        main_footer = doc.sections[-1].footer
    except Exception:  # noqa: BLE001 - любая ошибка доступа = неполадка
        return problems + ["не удалось прочитать колонтитул основной секции"]
    if main_footer.is_linked_to_previous:
        return problems + ["колонтитул основной секции связан с предыдущей"]
    xml_text = main_footer.part.element.xml
    if "PAGE" not in xml_text:
        problems.append("в нижнем колонтитуле нет поля PAGE")
    centered = False
    for p in main_footer.part.element.iter(qn("w:p")):
        if "PAGE" not in "".join(
            node.text or "" for node in p.iter() if node.tag == qn("w:instrText")
        ) and "PAGE" not in p.xml:
            continue
        pPr = p.find(qn("w:pPr"))
        jc = pPr.find(qn("w:jc")) if pPr is not None else None
        if jc is not None and jc.get(qn("w:val")) == "center":
            centered = True
    if not centered:
        problems.append("абзац с полем PAGE не выровнен по центру")
    return problems


def check_toc(doc: Document) -> list[str]:
    """4. Поле оглавления, заголовок «СОДЕРЖАНИЕ», титул — первая страница."""
    problems: list[str] = []
    children = body_children(doc)
    sdt_idx = None
    for idx, el in enumerate(children):
        if el.tag == qn("w:sdt"):
            instr = " ".join(
                node.text or "" for node in el.iter(qn("w:instrText"))
            )
            if "TOC" in instr:
                sdt_idx = idx
                break
    if sdt_idx is None:
        return ["в документе нет поля оглавления (TOC)"]
    sdt = children[sdt_idx]
    sdt_texts = [para_text(p) for p in sdt.iter(qn("w:p"))]
    if not any(t.strip() == TOC_HEADING for t in sdt_texts):
        problems.append(f"перед полем оглавления нет заголовка {TOC_HEADING!r}")
    title_break_idx = None
    for idx, el in enumerate(children[: sdt_idx + 1]):
        if el.tag == qn("w:p"):
            pPr = el.find(qn("w:pPr"))
            if pPr is not None and pPr.find(qn("w:sectPr")) is not None:
                title_break_idx = idx
                break
    if title_break_idx is None:
        problems.append("перед оглавлением нет разрыва секции титульного листа")
    elif title_break_idx > sdt_idx:
        problems.append("оглавление стоит до титульного листа")
    if title_break_idx is not None and not any(
        para_text(el).strip() for el in children[:title_break_idx]
        if el.tag == qn("w:p")
    ):
        problems.append("титульный лист пуст — первая страница не титул")
    return problems


def check_captions(doc: Document) -> list[str]:
    """5. Подписи рисунков и таблиц: 12 пт, нумерация, ссылки, полнота."""
    problems: list[str] = []
    for style_name in ("Table Caption", "Image Caption"):
        st = style_of(doc, style_name)
        if st is None:
            problems.append(f"стиль подписи {style_name!r} отсутствует")
        elif st.font.size != Pt(12):
            problems.append(f"{style_name}: размер {st.font.size}, а не 12 пт")
    # Номер: сквозной (1, 2, …) — основной текст; с буквой (В.1, В.2, …) — приложение.
    cap_pattern = re.compile(
        r"^(Таблица|Рисунок)\s+(\d+|([А-Я])\.(\d+))\s*[—–-]\s+(\S.*)$"
    )
    numbered: dict[str, list[str]] = {"Таблица": [], "Рисунок": []}
    plain_lines: list[str] = []
    for p in all_paragraphs(doc):
        text = para_text(p).strip()
        if not text:
            continue
        m = cap_pattern.match(text)
        sid = para_style(p)
        if m:
            kind, num = m.group(1), m.group(2)
            expected_style = "TableCaption" if kind == "Таблица" else "ImageCaption"
            if sid != expected_style:
                problems.append(
                    f"подпись «{text[:40]}…» со стилем {sid!r},"
                    f" ожидается {expected_style!r}"
                )
            numbered[kind].append(num)
        elif re.match(r"^(Таблица|Рисунок)\s+(\d+|[А-Я]\.\d+)", text) and sid not in CAPTION_STYLES:
            plain_lines.append(text[:60])
    for text in plain_lines:
        problems.append(f"строка «{text}…» выглядит подписью, но не в стиле подписи")
    problems.extend(_check_caption_sequences(numbered))
    caption_texts = {
        para_text(p).strip()
        for p in all_paragraphs(doc)
        if para_style(p) in CAPTION_STYLES
    }
    body_wo_captions = "\n".join(
        para_text(p)
        for p in all_paragraphs(doc)
        if para_style(p) not in CAPTION_STYLES and para_text(p).strip() not in caption_texts
    )
    # Ссылки в тексте требуются для основного текста (сквозные номера);
    # таблицы приложений (В.1, …) проверяются на наличие и порядок.
    for kind in ("Таблица", "Рисунок"):
        stem = "таблиц" if kind == "Таблица" else "рис"
        for num in (n for n in numbered[kind] if "." not in n):
            if not re.search(rf"{stem}\S*\s+{num}\b", body_wo_captions, re.IGNORECASE):
                problems.append(
                    f"{kind.lower()} {num} не упомянуто в тексте"
                    f" («в {stem}е {num}»)"
                )
    problems.extend(_tables_without_caption(doc))
    return problems


def _check_caption_sequences(numbered: dict[str, list[str]]) -> list[str]:
    """Сквозные номера без пропусков; для приложений — по каждой букве."""
    problems: list[str] = []
    for kind, nums in numbered.items():
        main = [int(n) for n in nums if "." not in n]
        if main != list(range(1, len(main) + 1)):
            problems.append(
                f"номера {kind.lower()} основного текста не сквозные: {main}"
            )
        letters: dict[str, list[int]] = {}
        for n in nums:
            if "." in n:
                letter, _, num = n.partition(".")
                letters.setdefault(letter, []).append(int(num))
        for letter, seq in letters.items():
            if seq != list(range(1, len(seq) + 1)):
                problems.append(
                    f"номера {kind.lower()} приложения {letter} не по порядку: {seq}"
                )
    return problems


def _tables_without_caption(doc: Document) -> list[str]:
    """Таблицы данных без подписи «Таблица … — …» непосредственно над ними."""
    problems: list[str] = []
    children = list(doc.element.body.iterchildren())
    table_no = 0
    last_heading = "начало документа"
    for el in children:
        if el.tag == qn("w:p"):
            sid = para_style(el)
            if sid in HEADING_STYLES and para_text(el).strip():
                last_heading = para_text(el).strip()[:60]
            continue
        if el.tag != qn("w:tbl"):
            continue
        tblPr = el.find(qn("w:tblPr"))
        style = None
        if tblPr is not None:
            st = tblPr.find(qn("w:tblStyle"))
            style = st.get(qn("w:val")) if st is not None else None
        if style != "Table":
            # обёртка рисунка (FigureTable) и служебные таблицы не считаются
            continue
        table_no += 1
        prev = el.getprevious()
        has_caption = (
            prev is not None
            and prev.tag == qn("w:p")
            and para_style(prev) == "TableCaption"
        )
        if not has_caption:
            problems.append(
                f"таблица №{table_no} (раздел «{last_heading}») без подписи"
                " «Таблица … — …» над таблицей"
            )
    return problems


def check_sources(doc: Document) -> list[str]:
    """6. Ссылки на источники и полнота списка."""
    problems: list[str] = []
    paragraphs = all_paragraphs(doc)
    head_idx = None
    for idx, p in enumerate(paragraphs):
        if para_style(p) in HEADING_STYLES and para_text(p).strip() == SOURCES_HEADING:
            head_idx = idx
            break
    if head_idx is None:
        return [f"не найден заголовок {SOURCES_HEADING!r}"]
    items: list[str] = []
    for p in paragraphs[head_idx + 1:]:
        sid = para_style(p)
        text = para_text(p).strip()
        if sid in HEADING_STYLES:
            break
        if not text:
            continue
        pPr = p.find(qn("w:pPr"))
        has_num = pPr is not None and pPr.find(qn("w:numPr")) is not None
        if has_num:
            items.append(text)
        else:
            problems.append(f"строка вне нумерованного списка источников: {text[:50]}…")
    if not items:
        problems.append("список источников пуст")
    # Ссылки ищутся только в тексте: в листингах (стиль Source Code)
    # квадратные скобки — часть кода, например регулярное выражение
    # '^[0-9]{13}$' в листинге схемы, а не ссылка на источник.
    before_sources = "\n".join(
        para_text(p) for p in paragraphs[:head_idx]
        if para_style(p) != "SourceCode"
    )
    cited = [
        int(num)
        for num in re.findall(r"\[\s*(\d+)[^\]]*\]", before_sources)
    ]
    total = len(items)
    for num in cited:
        if num < 1 or num > total:
            problems.append(f"ссылка [{num}] вне списка источников (всего {total})")
    for i in range(1, total + 1):
        if i not in cited:
            problems.append(f"источник {i} ни разу не процитирован")
    return problems


def check_sections(doc: Document) -> list[str]:
    """7. Нумерация разделов и ссылки на них."""
    problems: list[str] = []
    paragraphs = all_paragraphs(doc)
    numbered: list[tuple[int, str, str]] = []
    appendix_start = len(paragraphs)
    for idx, p in enumerate(paragraphs):
        sid = para_style(p)
        text = para_text(p).strip()
        if sid == "Heading1" and text.startswith("ПРИЛОЖЕНИЕ"):
            appendix_start = min(appendix_start, idx)
        if sid not in HEADING_STYLES:
            continue
        # Нумерованный заголовок ГОСТ: число, затем пробел (без точки),
        # например «1.1 Логическая модель». Заголовки вида «1. Схема…»
        # (нумерация внутри приложения) не считаются разделами.
        m = re.match(r"^(\d+(?:\.\d+)*)\s", text)
        if m:
            numbered.append((HEADING_STYLES.index(sid) + 1, m.group(1), text))
    counters = [0, 0, 0]
    existing = {num for _, num, _ in numbered}
    for level, num, text in numbered:
        parts = num.split(".")
        if len(parts) != level:
            problems.append(f"«{text[:30]}»: глубина номера не соответствует уровню")
            continue
        counters[level - 1] += 1
        for deeper in range(level, 3):
            counters[deeper] = 0
        expected = ".".join(
            str(counters[i]) if i < level else ""
            for i in range(level)
        ).strip(".")
        if num != expected:
            problems.append(f"«{text[:30]}»: номер {num}, ожидается {expected}")
    pattern = re.compile(
        r"(?:\bп\.\s*(\d+(?:\.\d+)*)"
        r"|\b(?:раздел|подраздел|глава)\S*\s+(\d+(?:\.\d+)*))"
    )
    # Ссылки проверяются по основному тексту (до приложений):
    # внутри приложений своя нумерация сценариев и разделов.
    main_text = "\n".join(
        para_text(p) for p in paragraphs[:appendix_start]
    )
    for m in pattern.finditer(main_text):
        target = m.group(1) or m.group(2)
        if target not in existing:
            problems.append(f"ссылка на несуществующий раздел: «{m.group(0)}»")
    return problems


def check_leftovers(doc: Document) -> list[str]:
    """8. Остатки разметки, служебные слова, пустые заголовки."""
    problems: list[str] = []
    text = full_text(doc)
    for token in ("**", "|---", "{{"):
        if token in text:
            pos = text.find(token)
            context = text[max(0, pos - 30):pos + 30].replace("\n", "⏎")
            problems.append(f"в тексте остался фрагмент разметки {token!r}: …{context}…")
    for word in ("TODO", "FIXME"):
        for m in re.finditer(rf"\b{word}\b", text, re.IGNORECASE):
            problems.append(f"служебное слово {word} в тексте (позиция {m.start()})")
            break
    for p in all_paragraphs(doc):
        sid = para_style(p)
        if sid.startswith("Heading") and not para_text(p).strip():
            problems.append("пустой заголовок в документе")
            break
    return problems


def check_metadata(doc: Document) -> list[str]:
    """9. Метаданные файла: автор и название."""
    problems: list[str] = []
    cp = doc.core_properties
    if cp.author != AUTHOR:
        problems.append(f"автор файла: {cp.author!r}, ожидается {AUTHOR!r}")
    if not (cp.title or "").strip():
        problems.append("не заполнено название файла (тема работы)")
    return problems


def check_placeholders(doc: Document) -> tuple[list[str], list[str]]:
    """10. Заглушки реквизитов: отчёт, сбоя нет."""
    text = full_text(doc)
    found = sorted(
        set(
            re.findall(r"<[A-ZА-ЯЁ][A-ZА-ЯЁ0-9 ,.\-()—–]*>", text)
        )
    )
    return [], found


def check_listings(doc: Document) -> list[str]:
    """11. Стиль листингов: Consolas 9 пт, одинарный интервал."""
    problems: list[str] = []
    st = style_of(doc, "Source Code")
    if st is None:
        return ["стиль Source Code отсутствует"]
    if st.font.name != "Consolas":
        problems.append(f"Source Code: шрифт {st.font.name!r}, а не Consolas")
    if st.font.size != Pt(9):
        problems.append(f"Source Code: размер {st.font.size}, а не 9 пт")
    if st.paragraph_format.line_spacing != 1.0:
        problems.append(
            f"Source Code: интервал {st.paragraph_format.line_spacing}, а не одинарный"
        )
    has_listing = any(para_style(p) == "SourceCode" for p in all_paragraphs(doc))
    if not has_listing:
        problems.append("в документе нет ни одного листинга (стиль Source Code)")
    return problems


def check_xml_order(doc: Document) -> list[str]:
    """14. Порядок XML-элементов (регрессия Word-совместимости).

    LibreOffice прощает неверный порядок детей pPr/trPr/settings, а Word
    помечает такой документ повреждённым. Проверяются затрагиваемые
    элементы: в pPr w:ind до w:jc; в trPr w:cantSplit до w:tblHeader;
    в settings w:updateFields не первым ребёнком, после w:zoom/w:proofState
    и до w:compat.
    """
    problems: list[str] = []
    body = doc.element.body
    bad_ppr = 0
    for pPr in body.iter(qn("w:pPr")):
        ind = pPr.find(qn("w:ind"))
        jc = pPr.find(qn("w:jc"))
        if ind is not None and jc is not None and list(pPr).index(ind) > list(pPr).index(jc):
            bad_ppr += 1
    if bad_ppr:
        problems.append(f"w:ind после w:jc в {bad_ppr} абзацах (в pPr ind идёт раньше jc)")
    bad_trpr = 0
    for trPr in body.iter(qn("w:trPr")):
        cant = trPr.find(qn("w:cantSplit"))
        header = trPr.find(qn("w:tblHeader"))
        if cant is not None and header is not None and list(trPr).index(cant) > list(trPr).index(header):
            bad_trpr += 1
    if bad_trpr:
        problems.append(
            f"w:cantSplit после w:tblHeader в {bad_trpr} строках таблиц"
            " (в trPr cantSplit идёт раньше tblHeader)"
        )
    settings = doc.settings.element
    children = list(settings)
    update_fields = settings.find(qn("w:updateFields"))
    if update_fields is None:
        problems.append("в settings нет w:updateFields (Word не предложит обновить оглавление)")
    else:
        idx = children.index(update_fields)
        if idx == 0:
            problems.append("w:updateFields — первый ребёнок settings (недопустимый порядок)")
        compat = settings.find(qn("w:compat"))
        if compat is not None and idx > children.index(compat):
            problems.append("w:updateFields стоит после w:compat")
        for earlier in ("w:zoom", "w:proofState"):
            node = settings.find(qn(earlier))
            if node is not None and idx < children.index(node):
                problems.append(f"w:updateFields стоит раньше {earlier}")
    return problems


def check_identifiers(doc: Document) -> list[str]:
    """12. Идентификаторы базы в тексте существуют в репозитории."""
    problems: list[str] = []
    text = full_text(doc)
    ids = sorted(set(re.findall(r"\b(?:v|trg|r|ev)_[a-z0-9_]+\b", text)))
    if not ids:
        return ["в тексте не найдено ни одного идентификатора базы"]
    haystack: list[str] = []
    sources = list((ROOT / "db").glob("*.sql"))
    for pattern in ("*.py", "*.html"):
        sources += [
            p for p in (ROOT / "webapp").rglob(pattern)
            if "__pycache__" not in p.parts
        ]
    for path in sources:
        haystack.append(path.read_text(encoding="utf-8", errors="replace"))
    joined = "\n".join(haystack)
    for identifier in ids:
        if identifier not in joined:
            problems.append(f"идентификатор {identifier} не найден в db/*.sql и webapp/")
    return problems


def _normalize_markdown(line: str) -> str:
    """Убрать разметку строк (для свер файлов, вошедших как текст)."""
    return re.sub(r"[`*]", "", line).strip()


def check_appendices(doc: Document, manifest_path: Path) -> list[str]:
    """13. Полнота листингов приложений: последняя строка файла в тексте."""
    problems: list[str] = []
    if not manifest_path.is_file():
        return [
            f"манифест приложений не найден: {manifest_path}"
            " (сначала выполните сборку build.py)"
        ]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc_lines = set()
    for p in all_paragraphs(doc):
        for line in para_text(p).split("\n"):
            stripped = line.strip()
            if stripped:
                doc_lines.add(stripped)
                doc_lines.add(_normalize_markdown(stripped))
    for entry in manifest:
        source = ROOT / entry["path"]
        if not source.is_file():
            problems.append(f"файл приложения {entry['label']} не найден: {source}")
            continue
        lines = [
            ln for ln in source.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
        if not lines:
            problems.append(f"файл приложения {entry['label']} пуст: {source}")
            continue
        last = lines[-1].strip()
        if entry.get("mode") == "markdown":
            needle = _normalize_markdown(last)
        else:
            needle = last
        if needle not in doc_lines:
            problems.append(
                f"приложение {entry['label']}: последняя строка файла"
                f" не попала в документ: «{last[:60]}»"
            )
    return problems


# ---------- Запуск ----------

def main(argv: list[str] | None = None) -> int:
    """Выполнить 13 проверок и вернуть код возврата."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "docx", nargs="?", default=str(DOCX_DEFAULT), help="путь к DOCX-файлу"
    )
    parser.add_argument(
        "--manifest", default=str(MANIFEST_DEFAULT),
        help="путь к манифесту приложений (build/out/appendix_sources.json)",
    )
    args = parser.parse_args(argv)
    docx_path = Path(args.docx)
    if not docx_path.is_file():
        print(f"ФАЙЛ НЕ НАЙДЕН: {docx_path}")
        print("Сначала соберите документ: docs/paper/build/build.py")
        return 1
    doc = Document(str(docx_path))
    checks: list[tuple[int, str, object]] = [
        (1, "Стили Normal и заголовков", check_styles),
        (2, "Поля страницы и формат листа", check_margins),
        (3, "Колонтитулы: PAGE в основной секции, титул без номера", check_footers),
        (4, "Оглавление и титульный лист", check_toc),
        (5, "Подписи рисунков и таблиц", check_captions),
        (6, "Ссылки на источники", check_sources),
        (7, "Нумерация разделов и ссылки на них", check_sections),
        (8, "Остатки разметки и служебные слова", check_leftovers),
        (9, "Метаданные файла", check_metadata),
        (10, "Заглушки реквизитов (отчёт)", None),
        (11, "Стиль листингов", check_listings),
        (12, "Идентификаторы базы в тексте", check_identifiers),
        (13, "Полнота листингов приложений", None),
        (14, "Порядок XML-элементов (pPr, trPr, settings)", check_xml_order),
    ]
    failed = 0
    for num, name, fn in checks:
        try:
            if fn is None:
                if num == 10:
                    _, placeholders = check_placeholders(doc)
                    print(f"[ OK ] {num:2}. {name}")
                    if placeholders:
                        print("       Заглушки реквизитов, заполнить перед сдачей:")
                        for ph in placeholders:
                            print(f"         {ph}")
                    else:
                        print("       заглушек нет")
                else:
                    problems = check_appendices(doc, Path(args.manifest))
                    _report(num, name, problems)
                    failed += bool(problems)
            else:
                problems = fn(doc)
                _report(num, name, problems)
                failed += bool(problems)
        except Exception as exc:  # noqa: BLE001 - ошибка проверки = FAIL
            print(f"[FAIL] {num:2}. {name}")
            print(f"       проверка не выполнена: {type(exc).__name__}: {exc}")
            failed += 1
    total = len(checks)
    status = "ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ" if not failed else f"НЕ ПРОЙДЕНО: {failed}"
    print(f"\nИтог: {total - failed}/{total} OK, {status}")
    return 1 if failed else 0


def _report(num: int, name: str, problems: list[str]) -> None:
    """Напечатать результат одной проверки."""
    if not problems:
        print(f"[ OK ] {num:2}. {name}")
        return
    print(f"[FAIL] {num:2}. {name}")
    for problem in problems:
        print(f"       - {problem}")


if __name__ == "__main__":
    sys.exit(main())
