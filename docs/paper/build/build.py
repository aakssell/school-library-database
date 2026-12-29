# Автор: Кошелева Екатерина
"""Сборка записки: Markdown -> pandoc -> DOCX (docs/coursework/… .docx).

Порядок работы: подстановка чисел из facts.json, генерация приложений
А, Б, В и Д из файлов репозитория и включение рукописного приложения Г
(content/90_appendix_guide.md), два прогона pandoc (второй — с числами
о самой записке), постобработка python-docx: перенос оглавления после
титульного листа, заглушка оглавления (кэшированные названия разделов
в поле TOC), центрирование заголовков структурных элементов,
номер и пробел в заголовках глав, запрет разрыва строк таблиц, пробел
вместо табуляции после номеров списков, метаданные.
Запуск из корня проекта:
    .venv\\Scripts\\python.exe docs\\paper\\build\\build.py
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml.parser import OxmlElement
from docx.shared import Pt
from docx.text.paragraph import Paragraph

BUILD_DIR = Path(__file__).resolve().parent
CONTENT_DIR = BUILD_DIR.parent / "content"
ROOT = BUILD_DIR.parents[2]
OUT_DIR = BUILD_DIR / "out"
REFERENCE = BUILD_DIR / "reference.docx"
FACTS = BUILD_DIR / "facts.json"
TITLE_XML = CONTENT_DIR / "00_title.xml"
FINAL_DOCX = ROOT / "docs" / "coursework" / "Poyasnitelnaya_zapiska.docx"
MANIFEST = OUT_DIR / "appendix_sources.json"

AUTHOR = "Кошелева Екатерина"
WORK_TITLE = "Проектирование базы данных школьной библиотеки"

LABEL = re.compile(r"\{\{\s*([fd])\.(\w+)\s*\}\}")

# Сведения о работе (подставляются во второй сборке по самой записке).
DOC_FACTS_KEYS = ("chapters", "figures", "tables", "appendices")

# Приложения, собираемые из файлов репозитория. mode: listing — файл
# входит как листинг; scenarios — файл входит как текст (заголовки
# переводятся в ненумерованные, шапка заменяется заголовком приложения);
# guide — рукописное приложение (файл из content/, шапка срезается,
# заголовки переводятся в ненумерованные; подзаголовок не вставляется —
# его задаёт сам файл, первый раздел, и манифест сверяет его наличие).
APPENDICES = [
    {
        "label": "А", "status": "обязательное",
        "title": "SQL-скрипт схемы базы данных",
        "files": [("db/01_schema.sql", "Схема базы данных", "listing")],
    },
    {
        "label": "Б", "status": "обязательное",
        "title": "Триггеры и плановое событие уведомлений",
        "files": [
            ("db/05_triggers.sql", "Триггеры контроля выдачи и возврата", "listing"),
            ("db/06_notification_trigger.sql", "Триггер уведомлений", "listing"),
            ("db/07_event.sql", "Плановое событие суточной обработки", "listing"),
        ],
    },
    {
        "label": "В", "status": "обязательное",
        "title": "Сценарии тестирования базы данных",
        "files": [("docs/test-scenarios.md", None, "scenarios")],
    },
    {
        "label": "Г", "status": "справочное",
        "title": "Руководство пользователя веб-приложения",
        "files": [
            (
                "docs/paper/content/90_appendix_guide.md",
                "Г.1 Назначение и возможности",
                "guide",
            ),
        ],
    },
    {
        "label": "Д", "status": "справочное",
        "title": "Листинги ключевых модулей приложения",
        "files": [
            ("webapp/db.py", "Модуль доступа к данным", "listing"),
            ("webapp/crypto.py", "Модуль шифрования секретов", "listing"),
            ("webapp/security.py", "Модуль CSRF-защиты", "listing"),
        ],
    },
]

# Сценарии: строки-преголовки файла, которые заменяет шапка приложения.
# Рукописные приложения срезают шапку по той же строке.
SCENARIOS_PREAMBLE_END = "Автор: Кошелева Екатерина"


def fail(message: str) -> None:
    """Остановить сборку с объяснением."""
    print(f"ОШИБКА СБОРКИ: {message}")
    sys.exit(1)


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
    """Идентификатор стиля абзаца."""
    pPr = p.find(qn("w:pPr"))
    if pPr is None:
        return ""
    ps = pPr.find(qn("w:pStyle"))
    return ps.get(qn("w:val")) if ps is not None else ""


# ---------- Подстановка меток ----------

def substitute(text: str, facts: dict, doc_facts: dict) -> str:
    """Подставить метки {{f.*}} и {{d.*}}; неизвестная метка — сбой."""

    def _replace(m: re.Match) -> str:
        kind, key = m.group(1), m.group(2)
        if kind == "f":
            if key not in facts:
                fail(f"метка {{{{f.{key}}}}} отсутствует в facts.json — запустите facts.py")
            return str(facts[key])
        if key not in DOC_FACTS_KEYS:
            fail(f"неизвестная метка документа {{{{d.{key}}}}}")
        if key not in doc_facts:
            fail(f"нет числа о записке для метки {{{{d.{key}}}}}")
        return str(doc_facts[key])

    return LABEL.sub(_replace, text)


def _guide_sources() -> set[Path]:
    """Рукописные файлы приложений (mode guide), лежащие в content/.

    Это не главы: их включает appendix_markdown() вместе с шапкой
    «ПРИЛОЖЕНИЕ …», поэтому из списка глав они исключаются.
    """
    return {
        (ROOT / rel).resolve()
        for app in APPENDICES
        for rel, _, mode in app["files"]
        if mode == "guide"
    }


def read_inputs() -> list[Path]:
    """Файлы глав в порядке имён (00_title.xml читается отдельно)."""
    guide_sources = _guide_sources()
    files = sorted(
        p for p in CONTENT_DIR.glob("*.md")
        if p.resolve() not in guide_sources
    )
    if not files:
        fail(f"в {CONTENT_DIR} нет файлов глав (.md)")
    if not TITLE_XML.is_file():
        fail(f"нет {TITLE_XML} — запустите make_title.py")
    if not REFERENCE.is_file():
        fail(f"нет {REFERENCE} — запустите make_reference.py")
    if not FACTS.is_file():
        fail(f"нет {FACTS} — запустите facts.py")
    return files


# ---------- Приложения из файлов репозитория ----------

def _fence(text: str, language: str | None) -> str:
    """Блок кода с ограждением длиннее трёх обратных апострофов."""
    backticks = "````"
    lang = language or ""
    return f"{backticks}{lang}\n{text}\n{backticks}\n"


def _section_name(heading: str) -> str:
    """Название таблицы из заголовка раздела сценариев.

    «1. Схема базы данных — `test_schema.py` (задача 1)» ->
    «Схема базы данных (test_schema.py)».
    """
    text = heading.strip().replace("`", "")
    text = re.sub(r"^\d+\.\s*", "", text)
    m = re.match(r"^(.*?)\s*[—–-]\s*(.*?)\s*\(задача\s*\d+\)$", text)
    if m:
        return f"{m.group(1)} ({m.group(2)})"
    return text


def _is_table_start(lines: list[str], idx: int) -> bool:
    """Строка — заголовок таблицы (за ней строка вида |---|---|)."""
    line = lines[idx].lstrip()
    if not line.startswith("|"):
        return False
    if idx + 1 >= len(lines):
        return False
    return bool(re.match(r"^\|[-|:\s]+$", lines[idx + 1].strip()))


def _guide_body(path: Path) -> str:
    """Текст рукописного приложения: без шапки, заголовки ненумерованные.

    Шапка файла (до строки SCENARIOS_PREAMBLE_END) срезается — название
    приложения задаёт сборка. Заголовки разделов получают атрибут {-},
    чтобы pandoc не нумеровал их: номера «Г.1», «Г.2» уже в тексте.
    Остальной markdown (подписи таблиц, рисунки, блоки команд) входит
    как написан.
    """
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    cut = 0
    for idx, line in enumerate(lines):
        if line.strip() == SCENARIOS_PREAMBLE_END:
            cut = idx + 1
            break
    body: list[str] = []
    for line in lines[cut:]:
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            body.append(
                f"{m.group(1)} {m.group(2)} {{-}}" if "{-}" not in line else line
            )
            continue
        body.append(line)
    return "\n".join(body).strip() + "\n"


def _scenarios_body(path: Path, letter: str) -> str:
    """Текст сценариев: без шапки, заголовки — ненумерованные.

    Над каждой таблицей вставляется подпись «Таблица <буква>.N — …»:
    pandoc даёт ей стиль Table Caption и ставит над таблицей.
    """
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    cut = 0
    for idx, line in enumerate(lines):
        if line.strip() == SCENARIOS_PREAMBLE_END:
            cut = idx + 1
            break
    body: list[str] = []
    section = ""
    seen_in_section = 0
    table_no = 0
    for idx in range(cut, len(lines)):
        line = lines[idx]
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            section = _section_name(m.group(2))
            seen_in_section = 0
            body.append(f"{m.group(1)} {m.group(2)} {{-}}" if "{-}" not in line else line)
            continue
        if _is_table_start(lines, idx):
            table_no += 1
            seen_in_section += 1
            name = section or "сценарии"
            if seen_in_section > 1:
                name = f"{name} — часть {seen_in_section}"
            body.append("")
            body.append(f": Таблица {letter}.{table_no} — {name}")
            body.append("")
        body.append(line)
    return "\n".join(body).strip() + "\n"


def appendix_markdown() -> tuple[str, list[dict]]:
    """Markdown приложений и манифест включённых файлов."""
    parts: list[str] = []
    manifest: list[dict] = []
    for app in APPENDICES:
        parts.append(f"# ПРИЛОЖЕНИЕ {app['label']} {{-}}\n")
        parts.append('::: {custom-style="AppendixStatus"}\n')
        parts.append(f"({app['status']})\n")
        parts.append(":::\n")
        parts.append('::: {custom-style="AppendixTitle"}\n')
        parts.append(f"{app['title']}\n")
        parts.append(":::\n")
        for rel_path, subtitle, mode in app["files"]:
            source = ROOT / rel_path
            if not source.is_file():
                fail(f"файл приложения {app['label']} не найден: {source}")
            text = source.read_text(encoding="utf-8", errors="replace").rstrip("\n")
            # Руководство (mode guide) подзаголовок не вставляет:
            # первый раздел «Г.1 …» задан самим файлом и сверяется
            # проверкой 16 по манифесту.
            if subtitle and mode != "guide":
                parts.append(f"## {subtitle} {{-}}\n")
            entry = {
                "label": app["label"],
                "path": rel_path,
                "mode": mode,
                "status": app["status"],
                "title": app["title"],
                "subtitle": subtitle,
            }
            if mode == "scenarios":
                parts.append(_scenarios_body(source, app["label"]))
                manifest.append({**entry, "mode": "markdown"})
            elif mode == "guide":
                parts.append(_guide_body(source))
                manifest.append({**entry, "mode": "markdown"})
            else:
                language = "sql" if source.suffix == ".sql" else "python"
                parts.append(_fence(text, language))
                manifest.append(entry)
    return "\n".join(parts), manifest


# ---------- Прогоны pandoc ----------

def run_pandoc(inputs: list[Path], output: Path) -> None:
    """Собрать DOCX pandoc с эталоном стилей и оглавлением."""
    cmd = [
        "pandoc",
        *(str(p) for p in inputs),
        "--reference-doc", str(REFERENCE),
        "--number-sections",
        "--toc", "--toc-depth=3",
        "--metadata", "toc-title=СОДЕРЖАНИЕ",
        "--syntax-highlighting=none",
        "--resource-path", str(CONTENT_DIR),
        "-o", str(output),
    ]
    result = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8"
    )
    if result.stdout.strip():
        print("pandoc:", result.stdout.strip())
    if result.returncode != 0:
        fail(f"pandoc завершился с кодом {result.returncode}: {result.stderr.strip()}")
    if result.stderr.strip():
        print("pandoc (предупреждения):", result.stderr.strip())


def document_counts(docx_path: Path) -> dict[str, int]:
    """Числа о самой записке: главы, рисунки, таблицы, приложения."""
    doc = Document(str(docx_path))
    counts = {"chapters": 0, "figures": 0, "tables": 0, "appendices": 0}
    for p in doc.element.body.iter(qn("w:p")):
        sid = para_style(p)
        text = para_text(p).strip()
        if sid == "Heading1":
            if re.match(r"^\d", text):
                counts["chapters"] += 1
            elif text.startswith("ПРИЛОЖЕНИЕ"):
                counts["appendices"] += 1
        elif sid == "ImageCaption" and text.startswith("Рисунок"):
            counts["figures"] += 1
        elif sid == "TableCaption" and text.startswith("Таблица"):
            counts["tables"] += 1
    return counts


# ---------- Постобработка DOCX ----------

def _toc_sdt(body) -> object | None:
    """Элемент SDT с полем оглавления."""
    for el in body.iterchildren():
        if el.tag == qn("w:sdt"):
            instr = " ".join(
                node.text or "" for node in el.iter(qn("w:instrText"))
            )
            if "TOC" in instr:
                return el
    return None


def _move_toc_after_title(body) -> None:
    """Перенести блок оглавления сразу после титульного листа.

    Pandoc ставит оглавление первым элементом тела; титульный лист идёт
    следом и заканчивается абзацем с разрывом секции (первый sectPr).
    Оглавление переносится сразу за этот абзац.
    """
    sdt = _toc_sdt(body)
    if sdt is None:
        fail("в документе нет блока оглавления")
    title_break = None
    for el in body.iterchildren():
        if el.tag == qn("w:p"):
            pPr = el.find(qn("w:pPr"))
            if pPr is not None and pPr.find(qn("w:sectPr")) is not None:
                title_break = el
                break
    if title_break is None:
        fail("не найден разрыв секции титульного листа")
    if sdt.getprevious() is title_break:
        return
    body.remove(sdt)
    title_break.addnext(sdt)


def _toc_entry_paragraph(level: int, text: str):
    """Абзац записи оглавления со стилем TOC<level>."""
    p = OxmlElement("w:p")
    pPr = OxmlElement("w:pPr")
    pStyle = OxmlElement("w:pStyle")
    pStyle.set(qn("w:val"), f"TOC{level}")
    pPr.append(pStyle)
    p.append(pPr)
    run = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    run.append(t)
    p.append(run)
    return p


def _toc_end_paragraph():
    """Абзац с завершающим fldChar поля оглавления."""
    p = OxmlElement("w:p")
    run = OxmlElement("w:r")
    fld = OxmlElement("w:fldChar")
    fld.set(qn("w:fldCharType"), "end")
    run.append(fld)
    p.append(run)
    return p


def _inject_toc_placeholder(body) -> None:
    """Заглушка оглавления: кэшированные названия разделов в поле TOC.

    Pandoc оставляет поле оглавления пустым, а LibreOffice при
    конвертации поля не пересчитывает — в рендере оглавление занимало
    одну страницу с одним заголовком. Кэшированный результат поля
    (названия разделов тех же уровней, что собирает Word: 1–3)
    занимает место будущего оглавления: после «Ссылки → Обновить
    таблицу» Word заменяет его полным списком с номерами страниц,
    объём оглавления не меняется.
    """
    sdt = _toc_sdt(body)
    if sdt is None:
        fail("в документе нет блока оглавления")
    sdt_content = sdt.find(qn("w:sdtContent"))
    if sdt_content is None:
        fail("у блока оглавления нет sdtContent")
    field_p = None
    end_fc = None
    for p in sdt_content.findall(qn("w:p")):
        for fc in p.iter(qn("w:fldChar")):
            if fc.get(qn("w:fldCharType")) == "begin" and field_p is None:
                field_p = p
            if fc.get(qn("w:fldCharType")) == "end":
                end_fc = fc
    if field_p is None or end_fc is None:
        fail("в блоке оглавления нет поля TOC (begin/end)")
    # Разделить поле: конец выносится в отдельный абзац после записей.
    end_run = end_fc.getparent()
    end_run.remove(end_fc)
    entries: list[tuple[int, str]] = []
    for p in body.iter(qn("w:p")):
        sid = para_style(p)
        if sid not in ("Heading1", "Heading2", "Heading3"):
            continue
        # Табуляцию после номера раздела заменяет пробел — как в самих
        # заголовках (_format_headings).
        text = re.sub(r"\t+", " ", para_text(p)).strip()
        if not text:
            continue
        entries.append((("Heading1", "Heading2", "Heading3").index(sid) + 1, text))
    if not entries:
        fail("в документе нет заголовков для заглушки оглавления")
    anchor = field_p
    for level, text in entries:
        entry_p = _toc_entry_paragraph(level, text)
        anchor.addnext(entry_p)
        anchor = entry_p
    anchor.addnext(_toc_end_paragraph())


def _is_all_caps(text: str) -> bool:
    """Заголовок структурного элемента: только прописные буквы и цифры."""
    return bool(re.search(r"[А-ЯЁA-Z]", text)) and text == text.upper()


def _format_headings(doc: Document) -> None:
    """Заголовки: пробел после номера, структурные — по центру.

    Выравнивание и отступ задаются публичным API python-docx:
    оно вставляет w:ind и w:jc в порядке схемы CT_PPr (ind раньше jc),
    в отличие от ручного добавления элементов.
    """
    for p in doc.element.body.iter(qn("w:p")):
        sid = para_style(p)
        if sid not in ("Heading1", "Heading2", "Heading3"):
            continue
        # Пробел вместо табуляции после номера раздела.
        for run in p.findall(qn("w:r")):
            if run.find(qn("w:t")) is None and run.find(qn("w:tab")) is not None:
                run.remove(run.find(qn("w:tab")))
                text = run.makeelement(qn("w:t"), {qn("xml:space"): "preserve"})
                text.text = " "
                run.append(text)
        # Структурные элементы — по центру, без отступа первой строки.
        text = para_text(p).strip()
        if sid == "Heading1" and _is_all_caps(text):
            para = Paragraph(p, doc)
            para.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
            para.paragraph_format.first_line_indent = Pt(0)


def _fix_tables(body) -> None:
    """Строки таблиц данных не переносятся между страницами.

    cantSplit вставляется в начало trPr: по схеме CT_TrPr он идёт
    раньше pandoc'овского tblHeader (повтор шапки).
    """
    for tbl in body.iter(qn("w:tbl")):
        tblPr = tbl.find(qn("w:tblPr"))
        if tblPr is None:
            continue
        style = tblPr.find(qn("w:tblStyle"))
        if style is None or style.get(qn("w:val")) != "Table":
            continue
        for row in tbl.findall(qn("w:tr")):
            trPr = row.find(qn("w:trPr"))
            if trPr is None:
                trPr = row.makeelement(qn("w:trPr"), {})
                row.insert(0, trPr)
            if trPr.find(qn("w:cantSplit")) is None:
                trPr.insert(0, trPr.makeelement(qn("w:cantSplit"), {}))


def _strip_listing_char_style(body) -> None:
    """В листингах убрать знаковый стиль Verbatim Char (перебивает 9 пт)."""
    for p in body.iter(qn("w:p")):
        if para_style(p) != "SourceCode":
            continue
        for rPr in p.iter(qn("w:rPr")):
            rStyle = rPr.find(qn("w:rStyle"))
            if rStyle is not None and rStyle.get(qn("w:val")) == "VerbatimChar":
                rPr.remove(rStyle)


def _fix_list_numbering(doc: Document) -> None:
    """Пробел вместо табуляции после номера нумерованного списка.

    Табуляция (w:suff="tab" по умолчанию у pandoc) стоит на позиции отступа
    hanging=360; двузначный номер («10.») шире этого отступа, табуляция
    схлопывается, и номер слипается с текстом («10.Хомоненко»). Элемент
    w:suff w:val="space" ставит после номера пробел — зазор гарантирован
    при любой ширине номера. Элемент вставляется перед w:lvlText: по схеме
    CT_Lvl w:suff идёт после w:numFmt и до w:lvlText. Часть numbering.xml —
    XmlPart: правится её живое дерево элементов (part._element).
    """
    for part in doc.part.package.iter_parts():
        if str(part.partname) != "/word/numbering.xml":
            continue
        for lvl in part._element.iter(qn("w:lvl")):
            num_fmt = lvl.find(qn("w:numFmt"))
            lvl_text = lvl.find(qn("w:lvlText"))
            if num_fmt is None or lvl_text is None:
                continue
            if num_fmt.get(qn("w:val")) != "decimal":
                continue
            if lvl.find(qn("w:suff")) is not None:
                continue
            suff = lvl.makeelement(qn("w:suff"), {qn("w:val"): "space"})
            lvl.insert(list(lvl).index(lvl_text), suff)
        return


def _check_footer(doc: Document) -> None:
    """Убедиться, что колонтитул с номером страницы попал в сборку."""
    xml = doc.element.body.xml
    if "footerReference" not in xml:
        fail(
            "pandoc не перенёс колонтитул из reference.docx —"
            " пересоберите эталон make_reference.py"
        )


def postprocess(docx_in: Path, docx_out: Path) -> None:
    """Постобработка сборки и запись итогового документа."""
    doc = Document(str(docx_in))
    body = doc.element.body
    _check_footer(doc)
    _move_toc_after_title(body)
    _inject_toc_placeholder(body)
    _format_headings(doc)
    _fix_tables(body)
    _strip_listing_char_style(body)
    _fix_list_numbering(doc)
    cp = doc.core_properties
    cp.author = AUTHOR
    cp.title = WORK_TITLE
    docx_out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(docx_out))


# ---------- Сборка ----------

def _write_temp(name: str, text: str) -> Path:
    """Промежуточный Markdown-файл в build/out."""
    path = OUT_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _content_temp(files: list[Path], facts: dict, doc_facts: dict) -> list[Path]:
    """Главы с подставленными числами — во временные файлы."""
    temp: list[Path] = []
    for source in files:
        text = source.read_text(encoding="utf-8")
        substituted = substitute(text, facts, doc_facts)
        temp.append(_write_temp(f"content__{source.name}", substituted))
    return temp


def _title_temp() -> Path:
    """Титульный лист как блок raw openxml."""
    xml = TITLE_XML.read_text(encoding="utf-8")
    return _write_temp("_title.md", f"```{{=openxml}}\n{xml}\n```\n")


def main() -> int:
    """Собрать docs/coursework/Poyasnitelnaya_zapiska.docx."""
    if shutil.which("pandoc") is None:
        fail("pandoc не найден в PATH")
    content_files = read_inputs()
    facts = _load_facts()
    appendix_md, manifest = appendix_markdown()
    appendix_temp = _write_temp("_appendix.md", appendix_md)
    title_temp = _title_temp()

    # Первый прогон: числа о самой записке неизвестны, ставится ноль.
    doc_facts = {key: 0 for key in DOC_FACTS_KEYS}
    temp_content = _content_temp(content_files, facts, doc_facts)
    pass1 = OUT_DIR / "_pass1.docx"
    run_pandoc([title_temp, *temp_content, appendix_temp], pass1)
    doc_facts = document_counts(pass1)
    print(
        "Числа о записке: глав {chapters}, рисунков {figures},"
        " таблиц {tables}, приложений {appendices}".format(**doc_facts)
    )

    # Второй прогон: подставлены числа о самой записке.
    temp_content = _content_temp(content_files, facts, doc_facts)
    pass2 = OUT_DIR / "_pass2.docx"
    run_pandoc([title_temp, *temp_content, appendix_temp], pass2)
    postprocess(pass2, FINAL_DOCX)
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Манифест приложений: {MANIFEST}")
    print(f"Собран документ: {FINAL_DOCX}")
    return 0


def _load_facts() -> dict:
    """Прочитать facts.json."""
    data = json.loads(FACTS.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        fail("facts.json повреждён")
    return data


if __name__ == "__main__":
    sys.exit(main())
