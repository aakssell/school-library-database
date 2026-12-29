# Автор: Кошелева Екатерина
"""Проверки рендера записки по PDF: приложения начинаются с новой
страницы, строки листингов не обрезаются, шапки таблиц приложения В
повторяются на каждой странице таблицы.

Запуск из корня проекта (после build.py, check_docx.py и render.py):
    .venv\\Scripts\\python.exe docs\\paper\\build\\check_pdf.py [файл.pdf]

Строки листингов ищутся в тексте PDF (pdftotext -layout) свёрткой
пробелов: строка либо умещается в одну строку печати, либо
переносится, но без потери символов. Строка таблицы сценариев
узнаётся по номеру в первой колонке и «PASS» в конце строки; номера
должны встретиться по одному разу. Каждая страница с продолжением
таблицы обязана нести шапку «№ сценария …» (tblHeader).

Код возврата: 0 — все проверки пройдены, 1 — есть нарушения.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

# Общие помощники с проверками DOCX: манифест приложений, корень
# проекта и нормализацию строк markdown (код в ``…`` сохраняет
# звёздочки, выделение *…* в текст не входит).
from check_docx import (
    DOCX_DEFAULT,
    ROOT,
    SCENARIOS_PREAMBLE_END,
    _plain_of_markdown,
    listing_width_limit,
    load_manifest,
)

PDF_DEFAULT = ROOT / "docs" / "paper" / "build" / "out" / "Poyasnitelnaya_zapiska.pdf"
MANIFEST_DEFAULT = (
    ROOT / "docs" / "paper" / "build" / "out" / "appendix_sources.json"
)
SCENARIOS_MD = ROOT / "docs" / "test-scenarios.md"

# Строка сценария: номер в первой колонке (не больше двух пробелов
# слева — у некоторых таблиц номер сдвинут) и «PASS» в конце.
SCENARIO_ROW = re.compile(r"^\s{0,2}(\d{1,3})\s{6,}\S")
# Шапка таблицы сценариев и подпись «Таблица В.N — …».
SCENARIO_HEADER = re.compile(r"^\s{0,3}№ сценария\b")
TABLE_CAPTION = re.compile(r"^\s{0,3}Таблица В\.(\d+)\s*[—–-]")
# Строка-номер страницы в нижнем колонтитуле pdftotext.
FOOTER_NUMBER = re.compile(r"^\s*\d{1,3}\s*$")
APPENDIX_HEADING = re.compile(r"^\s*ПРИЛОЖЕНИЕ ([А-Я])\s*$")
APPENDIX_STATUS = re.compile(r"^\((обязательное|справочное)\)$")
TABLE_SEPARATOR = re.compile(r"^\|[-|:\s]+$")
MAIN_START = "ВВЕДЕНИЕ"


def _fail(message: str) -> None:
    """Остановить проверку с объяснением."""
    print(f"ОШИБКА ПРОВЕРКИ PDF: {message}")
    sys.exit(1)


def _page_texts(pdf: Path) -> list[str]:
    """Текст PDF постранично (pdftotext -layout, страницы по \\f)."""
    result = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        _fail(f"pdftotext не прочитал {pdf}: {result.stderr.strip()[:300]}")
    return result.stdout.split("\f")


def _squash(text: str) -> str:
    """Текст без пробельных символов (для сверки с переносами)."""
    return re.sub(r"\s+", "", text)


def _page_body(page: str) -> str:
    """Текст страницы без номеров страниц в колонтитуле."""
    return "\n".join(
        line for line in page.splitlines() if not FOOTER_NUMBER.match(line)
    )


def _nonempty_lines(page: str) -> list[str]:
    """Непустые строки страницы."""
    return [line for line in page.splitlines() if line.strip()]


def _whole_line_pages(pages: list[str], line: str, first: int, last: int) -> int:
    """Сколько физических строк PDF совпадают со строкой листинга."""
    wanted = re.sub(r"\s+", " ", line).strip()
    return sum(
        1
        for page_no in range(first, last + 1)
        for pline in pages[page_no - 1].splitlines()
        if re.sub(r"\s+", " ", pline).strip() == wanted
    )


def find_main_start(pages: list[str]) -> int | None:
    """Страница, где основной текст открывается заголовком ВВЕДЕНИЕ.

    Заголовки структурных элементов начинают страницу; строка
    «ВВЕДЕНИЕ» внутри оглавления первой строкой страницы не бывает.
    """
    for idx, page in enumerate(pages, start=1):
        lines = [line for line in page.splitlines() if line.strip()]
        if lines and lines[0].strip() == MAIN_START:
            return idx
    return None


def find_appendix_pages(
    pages: list[str], first_page: int = 1
) -> tuple[dict[str, int], list[str]]:
    """Страница начала каждого приложения и список нарушений.

    Настоящая шапка приложения открывает страницу: первая непустая
    строка — «ПРИЛОЖЕНИЕ X», вторая — статус «(обязательное)» или
    «(справочное)». Страницы оглавления (до первого «ВВЕДЕНИЕ»)
    пропускаются: заглушка оглавления содержит те же строки без
    статуса.
    """
    starts: dict[str, int] = {}
    problems: list[str] = []
    for page_no, page in enumerate(pages, start=1):
        if page_no < first_page:
            continue
        lines = [line.strip() for line in _nonempty_lines(page)]
        if not lines:
            continue
        m = APPENDIX_HEADING.match(lines[0])
        if not m or m.group(1) in starts:
            continue
        label = m.group(1)
        if len(lines) > 1 and APPENDIX_STATUS.match(lines[1]):
            starts[label] = page_no
            continue
        problems.append(
            f"«ПРИЛОЖЕНИЕ {label}» (страница {page_no}) открывает страницу,"
            f" но следом нет строки статуса — «{lines[1][:40] if len(lines) > 1 else ''}…»"
        )
    return starts, problems


def _source_lines(entry: dict) -> list[str]:
    """Строки файла приложения по манифесту."""
    source = ROOT / entry["path"]
    if not source.is_file():
        return []
    return source.read_text(encoding="utf-8", errors="replace").splitlines()


def listing_lines(manifest: list) -> list[tuple[dict, int, str]]:
    """Непустые строки листингов: (запись манифеста, номер, текст)."""
    result: list[tuple[dict, int, str]] = []
    for entry in manifest:
        if entry.get("mode") == "markdown":
            continue
        for lineno, line in enumerate(_source_lines(entry), 1):
            if line.strip():
                result.append((entry, lineno, line))
    return result


def _find_in_pages(
    needle: str, pages_sq: list[str], first: int, last: int
) -> str | None:
    """Где строка найдена: «стр. N» или «стр. N–N+1 (через разрыв)»."""
    for page_no in range(first, last + 1):
        if needle in pages_sq[page_no - 1]:
            return f"стр. {page_no}"
    for page_no in range(first, last):
        if needle in pages_sq[page_no - 1] + pages_sq[page_no]:
            return f"стр. {page_no}–{page_no + 1} (через разрыв страницы)"
    return None


def check_listings(
    manifest: list, pages: list[str], first: int, last: int, limit: int
) -> list[str]:
    """Строки листингов и проза сценария — в PDF целиком, без потерь.

    Каждая строка ищется в свёрнутом тексте страниц приложений
    (перенос допускается, потеря символов — нет). Строки длиннее
    лимита (ширина печати шрифтом листингов) перечисляются отдельно
    с судьбой: уместилась в одну строку печати или переносится.
    """
    problems: list[str] = []
    pages_sq = [_squash(_page_body(p)) for p in pages]
    lines = listing_lines(manifest)
    long_report: list[str] = []
    missing: list[tuple[dict, int, str]] = []
    for entry, lineno, line in lines:
        where = _find_in_pages(_squash(line), pages_sq, first, last)
        if where is None:
            missing.append((entry, lineno, line))
            continue
        if len(line) > limit:
            whole = _whole_line_pages(pages, line, first, last)
            fate = "умещается в одну строку печати" if whole else "переносится"
            long_report.append(
                f"  {entry['path']}:{lineno} ({len(line)} зн., лимит {limit}):"
                f" {where}, {fate}"
            )
    for entry, lineno, line in missing[:10]:
        problems.append(
            f"приложение {entry['label']}, {entry['path']}:{lineno}:"
            f" строки нет в PDF (обрезана?): «{line.strip()[:60]}»"
        )
    if len(missing) > 10:
        problems.append(f"…и ещё {len(missing) - 10} строк листингов без PDF-текста")
    # Проза сценария вне таблиц (заголовки и абзацы «Общих сведений»).
    for entry in manifest:
        if entry.get("mode") != "markdown":
            continue
        raw = _source_lines(entry)
        try:
            cut = next(
                i for i, ln in enumerate(raw)
                if ln.strip() == SCENARIOS_PREAMBLE_END
            ) + 1
        except StopIteration:
            continue
        for lineno, ln in enumerate(raw[cut:], cut + 1):
            stripped = ln.strip()
            if not stripped or stripped.startswith("|"):
                continue
            if _find_in_pages(_squash(_plain_of_markdown(stripped)), pages_sq, first, last) is None:
                problems.append(
                    f"приложение {entry['label']}, {entry['path']}:{lineno}:"
                    f" строки нет в PDF (обрезана?): «{stripped[:60]}»"
                )
    if long_report:
        print(f"Строки листингов длиннее {limit} знаков: {len(long_report)}")
        print("\n".join(long_report))
    else:
        print(f"Строки листингов длиннее {limit} знаков: нет")
    print(
        f"Строк листингов проверено: {len(lines)}"
        f" (отсутствует в PDF: {len(missing)})"
    )
    return problems


def _scenario_counts() -> tuple[int, int]:
    """Число таблиц и строк сценариев в файле docs/test-scenarios.md."""
    lines = SCENARIOS_MD.read_text(encoding="utf-8", errors="replace").splitlines()
    tables = 0
    rows = 0
    for i, line in enumerate(lines[:-1]):
        if not line.lstrip().startswith("|"):
            continue
        if TABLE_SEPARATOR.match(line.strip()):
            continue
        if TABLE_SEPARATOR.match(lines[i + 1].strip()):
            tables += 1  # строка-шапка, за ней разделитель
        else:
            rows += 1  # строка данных
    return tables, rows


def check_scenario_tables(pages: list[str], first: int, last: int) -> list[str]:
    """Таблицы приложения В: строки сценариев и повтор шапки.

    Номера сценариев должны встретиться ровно по разу (ряд 1..N);
    каждая страница, где есть строки таблиц, обязана нести шапку
    «№ сценария …»; подписи «Таблица В.1 … В.N» идут по порядку.
    """
    problems: list[str] = []
    numbers: list[int] = []
    captions: list[int] = []
    survey: list[str] = []
    for page_no in range(first, last + 1):
        page = pages[page_no - 1]
        page_numbers: list[int] = []
        header = 0
        page_captions: list[int] = []
        for line in page.splitlines():
            row = SCENARIO_ROW.match(line)
            if row and line.rstrip().endswith("PASS"):
                page_numbers.append(int(row.group(1)))
            if SCENARIO_HEADER.match(line):
                header += 1
            cap = TABLE_CAPTION.match(line)
            if cap:
                page_captions.append(int(cap.group(1)))
        numbers += page_numbers
        captions += page_captions
        survey.append(
            f"  стр. {page_no}: строк-сценариев {len(page_numbers)},"
            f" шапок {header}, подписей {page_captions or '—'}"
        )
        if page_numbers and not header:
            problems.append(
                f"страница {page_no}: {len(page_numbers)} строк таблицы"
                " сценариев без шапки «№ сценария …» (tblHeader не повторился)"
            )
    print("Страницы приложения В (программный просмотр):")
    print("\n".join(survey))
    expected_tables, expected_rows = _scenario_counts()
    seen = sorted(set(numbers))
    if seen != list(range(1, len(seen) + 1)) or len(numbers) != len(set(numbers)):
        gaps = sorted(set(range(1, len(seen) + 1)) - set(seen))
        dups = sorted(n for n in seen if numbers.count(n) > 1)
        problems.append(
            f"сценарии в PDF: найдено {len(numbers)} строк (уникальных"
            f" {len(seen)}); нет номеров: {gaps[:15]}; повторы: {dups[:15]}"
        )
    if len(numbers) != expected_rows:
        problems.append(
            f"сценариев в PDF: {len(numbers)}, в файле сценариев —"
            f" {expected_rows} (строки потерялись на границах страниц?)"
        )
    if expected_tables and captions != list(range(1, expected_tables + 1)):
        problems.append(
            f"подписи «Таблица В.N» в PDF: {captions},"
            f" ожидается 1…{expected_tables}"
        )
    print(
        f"Итог таблиц: строк сценариев в PDF {len(numbers)}, в файле"
        f" {expected_rows}; подписей В.N — {len(captions)}, таблиц в файле"
        f" — {expected_tables}"
    )
    return problems


def _width_limit() -> int:
    """Лимит длины строки листинга (из кегля в DOCX; иначе 94 знака)."""
    try:
        from docx import Document

        return listing_width_limit(Document(str(DOCX_DEFAULT)))
    except Exception:  # noqa: BLE001 - DOCX недоступен — типовой лимит
        return 94


def main(argv: list[str] | None = None) -> int:
    """Проверить PDF записки и вернуть код возврата."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", nargs="?", default=str(PDF_DEFAULT))
    parser.add_argument(
        "--manifest", default=str(MANIFEST_DEFAULT),
        help="путь к манифесту приложений (build/out/appendix_sources.json)",
    )
    args = parser.parse_args(argv)
    pdf = Path(args.pdf)
    if not pdf.is_file():
        _fail(f"нет PDF {pdf} — сначала запустите render.py")
    manifest = load_manifest(Path(args.manifest))
    if isinstance(manifest, str):
        _fail(manifest)
    pages = _page_texts(pdf)
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    print(f"PDF: {pdf}")
    print(f"Страниц: {len(pages)}")
    main_start = find_main_start(pages)
    if main_start is None:
        _fail("в PDF не найден заголовок «ВВЕДЕНИЕ» (первая строка страницы)")
    print(f"Основной текст ({MAIN_START}): страница {main_start}")
    starts, problems = find_appendix_pages(pages, first_page=main_start)
    if not starts:
        _fail("в PDF не найдено ни одного заголовка «ПРИЛОЖЕНИЕ X»")
    order = sorted(starts, key=lambda label: starts[label])
    print(
        "Приложения: "
        + ", ".join(f"{label} — стр. {starts[label]}" for label in order)
    )
    first = min(starts.values())
    last = len(pages)
    print(f"Диапазон приложений: страницы {first}–{last}")
    problems += check_listings(manifest, pages, first, last, limit=_width_limit())
    if "В" in starts:
        # Приложение В занимает страницы до следующего приложения.
        after_v = [
            starts[label] for label in order if starts[label] > starts["В"]
        ]
        b_last = min(after_v) - 1 if after_v else last
        problems += check_scenario_tables(pages, starts["В"], min(b_last, last))
    else:
        problems.append("приложение В не найдено в PDF")
    failed = len(problems)
    for problem in problems:
        print(f"[FAIL] {problem}")
    status = "ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ" if not failed else f"НАРУШЕНИЙ: {failed}"
    print(f"\nИтог проверки PDF: {status}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
