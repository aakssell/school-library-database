# Автор: Кошелева Екатерина
"""Рендер записки: DOCX -> PDF через LibreOffice, сведения о страницах.

PDF и PNG страниц пишутся в docs/paper/build/out/ (в репозиторий не
входят). LibreOffice запускается скриптом навыка documents:docx
(zcode_libreoffice.py) через zcode-python. pdftotext находит страницы,
с которых начинаются «ВВЕДЕНИЕ» и «ПРИЛОЖЕНИЕ А» (границы основного
текста), pdftoppm печатает страницы в PNG для просмотра.
Запуск из корня проекта:
    .venv\\Scripts\\python.exe docs\\paper\\build\\render.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCX = ROOT / "docs" / "coursework" / "Poyasnitelnaya_zapiska.docx"
OUT_DIR = Path(__file__).resolve().parent / "out"
PDF = OUT_DIR / "Poyasnitelnaya_zapiska.pdf"
PNG_PREFIX = "page"

PLUGINS_CACHE = (
    Path.home() / ".zcode" / "cli" / "plugins" / "cache"
    / "zcode-plugins-official"
)
CONVERT_TIMEOUT = 180
PNG_DPI = 100
PNG_PAGES = "1-4"

# Заголовки, по которым находятся границы основного текста.
MAIN_START = "ВВЕДЕНИЕ"
APPENDIX_START = "ПРИЛОЖЕНИЕ А"


def _fail(message: str) -> None:
    """Остановить рендер с объяснением."""
    print(f"ОШИБКА РЕНДЕРА: {message}")
    sys.exit(1)


def _libreoffice_script() -> Path:
    """Скрипт запуска LibreOffice из навыка documents:docx.

    Путь в кэше плагинов: <плагин>/<версия>/scripts/zcode_libreoffice.py.
    Выбор закреплён за плагином documents: одинаковые скрипты лежат и в
    других плагинах (например spreadsheets), и молчаливый выбор «последней
    копии» менялся бы при обновлении любого из них.
    """
    scripts = sorted(
        PLUGINS_CACHE.glob("documents/*/scripts/zcode_libreoffice.py")
    )
    scripts = [p for p in scripts if p.is_file()]
    if not scripts:
        _fail(
            f"не найден zcode_libreoffice.py плагина documents в {PLUGINS_CACHE}"
            " — проверьте установку навыка documents:docx"
        )
    return scripts[-1]


def convert_to_pdf() -> None:
    """Конвертировать DOCX в PDF управляемым LibreOffice."""
    if not DOCX.is_file():
        _fail(f"нет документа {DOCX} — сначала запустите build.py")
    zcode_python = shutil.which("zcode-python")
    if zcode_python is None:
        _fail("zcode-python не найден в PATH")
    script = _libreoffice_script()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        zcode_python, str(script), "run",
        "--timeout", str(CONVERT_TIMEOUT),
        "--",
        "--convert-to", "pdf",
        "--outdir", str(OUT_DIR),
        str(DOCX),
    ]
    result = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.stderr.strip():
        print("LibreOffice (stderr):", result.stderr.strip())
    if result.returncode != 0 or not PDF.is_file():
        _fail(
            f"LibreOffice не собрал PDF (код {result.returncode}):"
            f" {result.stderr.strip()[:500]}"
        )
    print(f"PDF собран: {PDF}")


def page_count() -> int:
    """Число страниц PDF по pdfinfo."""
    result = subprocess.run(
        ["pdfinfo", str(PDF)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    m = re.search(r"^Pages:\s+(\d+)$", result.stdout, re.M)
    if not m:
        _fail(f"pdfinfo не отдал число страниц: {result.stdout[:200]}")
    return int(m.group(1))


def _page_text(pdf: Path) -> list[str]:
    """Текст PDF постранично (разделитель — перевод формата)."""
    result = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return result.stdout.split("\f")


def find_heading_page(pages: list[str], heading: str) -> int | None:
    """Страница, где заголовок — первая непустая строка.

    Заголовки структурных элементов и глав начинаются с новой страницы,
    поэтому настоящий заголовок всегда открывает страницу. Строка с тем
    же текстом внутри оглавления первой строкой страницы не бывает:
    страницу оглавления открывает «СОДЕРЖАНИЕ» либо запись более
    раннего раздела.
    """
    for idx, page in enumerate(pages, start=1):
        lines = [line for line in page.splitlines() if line.strip()]
        if lines and lines[0].strip() == heading:
            return idx
    return None


def find_appendix_page(pages: list[str], heading: str) -> int | None:
    """Страница приложения: заголовок открывает её, следом — статус.

    «ПРИЛОЖЕНИЕ А» встречается и в оглавлении; настоящая шапка
    приложения узнаётся по строке статуса «(обязательное)» или
    «(справочное)» сразу после заголовка.
    """
    status = re.compile(r"^\((обязательное|справочное)\)$")
    for idx, page in enumerate(pages, start=1):
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        if len(lines) >= 2 and lines[0] == heading and status.match(lines[1]):
            return idx
    return None


def make_page_pngs() -> list[Path]:
    """PNG первых страниц PDF (для просмотра глазами)."""
    first, last = (int(x) for x in PNG_PAGES.split("-"))
    subprocess.run(
        [
            "pdftoppm", "-png", "-r", str(PNG_DPI),
            "-f", str(first), "-l", str(last),
            str(PDF), str(OUT_DIR / PNG_PREFIX),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=True,
    )
    pngs = sorted(
        p for p in OUT_DIR.glob(f"{PNG_PREFIX}-*.png")
        if p.is_file()
    )
    if not pngs:
        _fail("pdftoppm не создал PNG-файлы страниц")
    return pngs


def main() -> int:
    """Собрать PDF, собрать сведения о страницах, напечатать PNG."""
    convert_to_pdf()
    pages = page_count()
    text_pages = _page_text(PDF)
    intro = find_heading_page(text_pages, MAIN_START)
    appendix = find_appendix_page(text_pages, APPENDIX_START)
    pngs = make_page_pngs()
    print(f"Страниц в PDF: {pages}")
    if intro is None:
        print(f"ВНИМАНИЕ: заголовок {MAIN_START!r} не найден в PDF")
    else:
        print(f"Основной текст ({MAIN_START}): страница {intro}")
    if appendix is None:
        print(f"ВНИМАНИЕ: заголовок {APPENDIX_START!r} не найден в PDF")
    else:
        print(f"Приложения ({APPENDIX_START}): страница {appendix}")
    print("PNG для просмотра:")
    for png in pngs:
        print(f"  {png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
