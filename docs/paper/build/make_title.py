# Автор: Кошелева Екатерина
"""Титульный лист записки: docs/paper/content/00_title.xml (вставка OpenXML).

Файл вставляется в документ сборкой build.py как блок {=openxml}:
абзацы титульного листа и разрыв секции без колонтитула (номер страницы
на титульном листе не ставится). Реквизиты, которых нет в проекте,
оставлены заглушками в угловых скобках ЗАГЛАВНЫМИ буквами.
Запуск из корня проекта:
    .venv\\Scripts\\python.exe docs\\paper\\build\\make_title.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

CONTENT_DIR = Path(__file__).resolve().parents[1] / "content"
OUT_PATH = CONTENT_DIR / "00_title.xml"

WORK_TITLE = "Проектирование базы данных школьной библиотеки"

# Геометрия титульной секции — та же, что в эталоне стилей (твипы).
PGSZ = '<w:pgSz w:w="11906" w:h="16838"/>'
PGMAR = (
    '<w:pgMar w:top="1134" w:right="850" w:bottom="1134" w:left="1701"'
    ' w:header="720" w:footer="720" w:gutter="0"/>'
)

# (текст, выравнивание, полужирный, интервал до абзаца в твипах)
# 567 твипов = 1 см; интервалы подобраны под лист A4 с полями ГОСТ.
LINES: list[tuple[str, str, bool, int]] = [
    ("<ВЕДОМСТВО>", "center", False, 0),
    ("<НАЗВАНИЕ ВУЗА>", "center", False, 56),
    ("<КАФЕДРА>", "center", False, 56),
    ("КУРСОВАЯ РАБОТА", "center", True, 3120),
    ("по дисциплине «<ДИСЦИПЛИНА>»", "center", False, 200),
    (f"на тему «{WORK_TITLE}»", "center", False, 100),
    ("Выполнила: студентка группы <ГРУППА>", "right", False, 2600),
    ("Кошелева Екатерина", "right", False, 60),
    ("Научный руководитель: <НАУЧНЫЙ РУКОВОДИТЕЛЬ>", "right", False, 400),
    ("<ГОРОД> <ГОД>", "center", False, 2800),
]


def _paragraph(text: str, align: str, bold: bool, before: int) -> str:
    """Абзац титульного листа: явное выравнивание, без отступа первой строки."""
    run_props = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return (
        "<w:p>"
        "<w:pPr>"
        f'<w:spacing w:before="{before}" w:after="0" w:line="360" w:lineRule="auto"/>'
        '<w:ind w:firstLine="0"/>'
        f'<w:jc w:val="{align}"/>'
        "</w:pPr>"
        f"<w:r>{run_props}<w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r>"
        "</w:p>"
    )


def _section_break() -> str:
    """Разрыв секции после титула: без колонтитула, новая страница."""
    return f"<w:p><w:pPr><w:sectPr>{PGSZ}{PGMAR}</w:sectPr></w:pPr></w:p>"


def build_title_xml() -> str:
    """Собрать XML титульного листа (последовательность абзацев)."""
    parts = [_paragraph(*line) for line in LINES]
    parts.append(_section_break())
    return "\n".join(parts)


def main() -> int:
    """Записать 00_title.xml и перечислить заглушки реквизитов."""
    CONTENT_DIR.mkdir(parents=True, exist_ok=True)
    xml = build_title_xml()
    OUT_PATH.write_text(xml, encoding="utf-8")
    placeholders = sorted(
        {
            ph
            for text, _, _, _ in LINES
            for ph in re.findall(r"<[A-ZА-ЯЁ0-9 ,.\-()—–]*>", text)
        }
    )
    print(f"Титульный лист собран: {OUT_PATH}")
    print("Заглушки реквизитов (заполнить перед сдачей):")
    for item in placeholders:
        print(f"  {item}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
