# Автор: Кошелева Екатерина
"""Программный вёрсточный просмотр страниц основного текста записки.

Заменяет визуальный просмотр страниц (в этой ветке он недоступен):
по прямоугольникам всех слов (pdftotext -bbox) проверяется, что слова
лежат в области печати с полями ГОСТ 30/15/20/20 мм, а ниже — только
номер страницы в колонтитуле; пустых страниц в основном тексте нет;
у каждой подписи «Рисунок N —» изображение стоит на той же странице
(pdfimages -list), подпись «Таблица N —» не оторвана от таблицы
(не последняя строка страницы). Дополнительно в DOCX проверяется
повтор шапки при переносе таблиц (w:tblHeader на первой строке).

Диапазон проверки — основной текст: от страницы «ВВЕДЕНИЕ» до
страницы «ПРИЛОЖЕНИЕ А» (страницы оглавления не проверяются —
заглушка; приложения проверяет check_pdf.py).

Запуск из корня проекта (после build.py и render.py):
    .venv\\Scripts\\python.exe docs\\paper\\build\\check_pages.py

Код возврата: 0 — нарушений нет, 1 — есть.
"""

from __future__ import annotations

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from check_docx import DOCX_DEFAULT, ROOT

PDF_DEFAULT = ROOT / "docs" / "paper" / "build" / "out" / "Poyasnitelnaya_zapiska.pdf"

# Геометрия страницы ГОСТ (совпадает с check_docx): A4, поля 30/15/20/20.
PAGE_W, PAGE_H = 595.304, 841.890
XHTML = "{http://www.w3.org/1999/xhtml}"
MARGIN = 2.0  # допуск на кернинг и округление координат, пт
TEXT_LEFT = 30 / 25.4 * 72
TEXT_RIGHT = PAGE_W - 15 / 25.4 * 72
TEXT_TOP = 20 / 25.4 * 72
TEXT_BOTTOM = PAGE_H - 20 / 25.4 * 72

MAIN_START = "ВВЕДЕНИЕ"
FOOTER_NUMBER = re.compile(r"^\d{1,3}$")
FIGURE_CAPTION = re.compile(r"^Рисунок\s+\S.*—", re.S)
TABLE_CAPTION = re.compile(r"^Таблица\s+\S.*—", re.S)


def _fail(message: str) -> None:
    print(f"ОШИБКА ПРОСМОТРА СТРАНИЦ: {message}")
    sys.exit(1)


def _run(cmd: list[str]) -> str:
    result = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0:
        _fail(f"{' '.join(cmd[:2])} завершился с кодом {result.returncode}")
    return result.stdout


def _page_layouts(pdf: Path) -> list[str]:
    """Текст страниц постранично (pdftotext -layout)."""
    return _run(["pdftotext", "-layout", str(pdf), "-"]).split("\f")


def _word_boxes(pdf: Path) -> list[list[tuple[float, float, float, float, str]]]:
    """Прямоугольники слов постранично (pdftotext -bbox)."""
    raw = _run(["pdftotext", "-bbox", str(pdf), "-"])
    pages: list[list[tuple[float, float, float, float, str]]] = []
    root = ET.fromstring(raw)
    for page in root.iter(f"{XHTML}page"):
        words: list[tuple[float, float, float, float, str]] = []
        for word in page.iter(f"{XHTML}word"):
            words.append(
                (
                    float(word.get("xMin")),
                    float(word.get("yMin")),
                    float(word.get("xMax")),
                    float(word.get("yMax")),
                    (word.text or "").strip(),
                )
            )
        pages.append(words)
    return pages


def _image_pages(pdf: Path) -> set[int]:
    """Номера страниц с изображениями (pdfimages -list, тип image)."""
    lines = _run(["pdfimages", "-list", str(pdf)]).splitlines()
    result: set[int] = set()
    for line in lines[2:]:
        parts = line.split()
        if len(parts) >= 3 and parts[2] == "image":
            result.add(int(parts[0]))
    return result


def _first_line(page: str) -> str:
    lines = [line.strip() for line in page.splitlines() if line.strip()]
    return lines[0] if lines else ""


def _last_line(page: str) -> str:
    lines = [line.strip() for line in page.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def find_main_range(layouts: list[str]) -> tuple[int, int]:
    """Страницы основного текста: от «ВВЕДЕНИЕ» до «ПРИЛОЖЕНИЕ А»."""
    first = None
    last = None
    for idx, page in enumerate(layouts, start=1):
        head = _first_line(page)
        if first is None and head == MAIN_START:
            first = idx
        if re.match(r"^ПРИЛОЖЕНИЕ А$", head) and first is not None:
            last = idx - 1
            break
    if first is None or last is None:
        _fail("не найдены границы основного текста (ВВЕДЕНИЕ / ПРИЛОЖЕНИЕ А)")
    return first, last


def check_words(
    boxes: list[list[tuple[float, float, float, float, str]]], first: int, last: int
) -> list[str]:
    """Слова в области печати; ниже — только номер страницы."""
    problems: list[str] = []
    for page_no in range(first, last + 1):
        words = boxes[page_no - 1]
        if not words:
            problems.append(f"страница {page_no}: пустая (ни одного слова)")
            continue
        for xmin, ymin, xmax, ymax, text in words:
            if ymin > TEXT_BOTTOM + MARGIN:
                # Колонтитул: только номер страницы.
                if not FOOTER_NUMBER.match(text):
                    problems.append(
                        f"страница {page_no}: вне области печати слово"
                        f" «{text[:30]}» (низ {ymax:.0f} пт)"
                    )
                continue
            bad = []
            if xmin < TEXT_LEFT - MARGIN:
                bad.append(f"лево {xmin:.0f}")
            if xmax > TEXT_RIGHT + MARGIN:
                bad.append(f"право {xmax:.0f}")
            if ymin < TEXT_TOP - MARGIN:
                bad.append(f"верх {ymin:.0f}")
            if ymax > TEXT_BOTTOM + MARGIN:
                bad.append(f"низ {ymax:.0f}")
            if bad:
                problems.append(
                    f"страница {page_no}: слово «{text[:30]}» вне области"
                    f" печати ({', '.join(bad)} пт)"
                )
    return problems


def check_captions(
    layouts: list[str], image_pages: set[int], first: int, last: int
) -> list[str]:
    """Подписи рисунков и таблиц рядом со своими объектами.

    Подпись «Рисунок N —» стоит под рисунком: на её странице должно
    быть изображение (pdfimages). Подпись «Таблица N —» стоит над
    таблицей: она не должна быть последней строкой страницы.
    """
    problems: list[str] = []
    figure_captions = 0
    table_captions = 0
    for page_no in range(first, last + 1):
        page = layouts[page_no - 1]
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        for line in lines:
            if FIGURE_CAPTION.match(line):
                figure_captions += 1
                if page_no not in image_pages:
                    problems.append(
                        f"страница {page_no}: подпись «{line[:40]}…» без"
                        " изображения на странице (рисунок оторван)"
                    )
            if TABLE_CAPTION.match(line):
                table_captions += 1
                if line == (lines[-1] if lines else ""):
                    problems.append(
                        f"страница {page_no}: подпись «{line[:40]}…» —"
                        " последняя строка страницы (таблица оторвана)"
                    )
    print(
        f"Подписей в основном тексте: рисунков {figure_captions},"
        f" таблиц {table_captions}; страниц с изображениями:"
        f" {sorted(p for p in image_pages if first <= p <= last)}"
    )
    return problems


def check_table_headers(docx: Path) -> list[str]:
    """В DOCX первая строка каждой таблицы данных повторяется (tblHeader)."""
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(str(docx))
    problems: list[str] = []
    tables = 0
    for tbl in doc.element.body.iter(qn("w:tbl")):
        tblPr = tbl.find(qn("w:tblPr"))
        if tblPr is None:
            continue
        st = tblPr.find(qn("w:tblStyle"))
        if st is None or st.get(qn("w:val")) != "Table":
            continue
        tables += 1
        rows = tbl.findall(qn("w:tr"))
        if not rows:
            problems.append(f"таблица №{tables}: нет строк")
            continue
        trPr = rows[0].find(qn("w:trPr"))
        has_header = trPr is not None and trPr.find(qn("w:tblHeader")) is not None
        if not has_header:
            problems.append(
                f"таблица №{tables}: у первой строки нет w:tblHeader —"
                " при переносе таблицы шапка не повторится"
            )
    print(f"Таблиц данных в DOCX: {tables} (все с повтором шапки)")
    return problems


def main() -> int:
    """Просмотреть страницы основного текста и вернуть код возврата."""
    pdf = PDF_DEFAULT
    if not pdf.is_file():
        _fail(f"нет PDF {pdf} — сначала запустите render.py")
    if not DOCX_DEFAULT.is_file():
        _fail(f"нет документа {DOCX_DEFAULT} — сначала запустите build.py")
    layouts = _page_layouts(pdf)
    layouts = [p for p in layouts if p.strip()]
    boxes = _word_boxes(pdf)
    if len(boxes) != len(layouts):
        _fail(
            f"pdftotext дал разные числа страниц: -layout {len(layouts)},"
            f" -bbox {len(boxes)}"
        )
    image_pages = _image_pages(pdf)
    first, last = find_main_range(layouts)
    print(f"Основной текст: страницы {first}–{last} ({last - first + 1} страниц)")
    problems = check_words(boxes, first, last)
    problems += check_captions(layouts, image_pages, first, last)
    problems += check_table_headers(DOCX_DEFAULT)
    for problem in problems:
        print(f"[FAIL] {problem}")
    status = "ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ" if not problems else f"НАРУШЕНИЙ: {len(problems)}"
    print(f"\nИтог просмотра страниц: {status}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
