# Автор: Кошелева Екатерина
"""Числа для записки из файлов репозитория: docs/paper/build/facts.json.

Считаются объекты базы (db/*.sql), маршруты и шаблоны приложения (webapp/),
итоги прогонов тестов. Итоги берутся из файлов вывода прогонов, путь
передаётся ключом --db-log/--web-log (формат строки «Итог: N/M»); без ключа
итоги базы читаются из docs/test-scenarios.md, итоги приложения — из
docs/paper/build/out/web-run.txt. Метки в тексте: {{f.tables}} и другие.
Запуск из корня проекта:
    .venv\\Scripts\\python.exe docs\\paper\\build\\facts.py [--db-log ФАЙЛ]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT_PATH = Path(__file__).resolve().parent / "facts.json"
DB_DIR = ROOT / "db"
WEBAPP_DIR = ROOT / "webapp"
SCENARIOS_DOC = ROOT / "docs" / "test-scenarios.md"
WEB_RUN_DEFAULT = Path(__file__).resolve().parent / "out" / "web-run.txt"

# Вид инструкции -> метка в facts.json.
SQL_KINDS = {
    "table": "tables",
    "view": "views",
    "function": "functions",
    "trigger": "triggers",
    "event": "events",
}


def _sql_texts() -> list[str]:
    """Тексты всех SQL-скриптов базы (04_accounts.sql.example не входит)."""
    texts = []
    for path in sorted(DB_DIR.glob("*.sql")):
        texts.append(path.read_text(encoding="utf-8", errors="replace"))
    return texts


def count_sql_objects() -> dict[str, int]:
    """Число инструкций CREATE TABLE/VIEW/FUNCTION/TRIGGER/EVENT."""
    joined = "\n".join(_sql_texts())
    # Убрать комментарии, чтобы не считать закомментированные инструкции.
    no_comments = re.sub(r"--[^\n]*", "", joined)
    facts: dict[str, int] = {}
    for kind, label in SQL_KINDS.items():
        pattern = rf"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?{kind}\b"
        facts[label] = len(re.findall(pattern, no_comments, re.IGNORECASE | re.M))
    return facts


def count_roles() -> int:
    """Число ролей: в CREATE ROLE имена перечисляются через запятую."""
    joined = "\n".join(_sql_texts())
    no_comments = re.sub(r"--[^\n]*", "", joined)
    total = 0
    for m in re.finditer(r"CREATE\s+ROLE\s+([^\n;]+)", no_comments, re.IGNORECASE):
        names = [n.strip() for n in m.group(1).split(",")]
        total += sum(1 for n in names if re.fullmatch(r"[A-Za-z0-9_]+", n))
    return total


def count_webapp() -> dict[str, int]:
    """Число маршрутов Flask и шаблонов Jinja в приложении."""
    routes = 0
    for path in WEBAPP_DIR.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        routes += len(re.findall(r"@\w+\.route\(", text))
    templates = sum(
        1
        for path in (WEBAPP_DIR / "templates").rglob("*.html")
    )
    return {"routes": routes, "templates": templates}


def _parse_summary(text: str) -> tuple[int, int] | None:
    """Разобрать строку итогов прогона «Итог: N/M»."""
    m = re.search(r"Итог:\s*(\d+)\s*/\s*(\d+)", text)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def collect_test_totals(db_log: str | None, web_log: str | None) -> dict[str, int]:
    """Итоги прогонов тестов: N прошло / M всего."""
    facts: dict[str, int] = {}
    if db_log:
        parsed = _parse_summary(Path(db_log).read_text(encoding="utf-8", errors="replace"))
    elif SCENARIOS_DOC.is_file():
        text = SCENARIOS_DOC.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"(\d+)\s+сценариев\s+из\s+(\d+)\s+прошл", text)
        parsed = (int(m.group(1)), int(m.group(2))) if m else None
    else:
        parsed = None
    if parsed:
        facts["db_checks"] = parsed[1]
        facts["db_checks_passed"] = parsed[0]
    web_path = Path(web_log) if web_log else WEB_RUN_DEFAULT
    if web_path.is_file():
        parsed = _parse_summary(web_path.read_text(encoding="utf-8", errors="replace"))
        if parsed:
            facts["web_checks"] = parsed[1]
            facts["web_checks_passed"] = parsed[0]
    return facts


def main(argv: list[str] | None = None) -> int:
    """Собрать числа и записать facts.json."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db-log", default=None,
        help="файл вывода прогона базы (tests/db/run_tests.py)",
    )
    parser.add_argument(
        "--web-log", default=None,
        help="файл вывода прогона приложения (tests/webapp/run_web_tests.py)",
    )
    args = parser.parse_args(argv)
    facts: dict[str, int] = {}
    facts.update(count_sql_objects())
    facts["roles"] = count_roles()
    facts.update(count_webapp())
    facts.update(collect_test_totals(args.db_log, args.web_log))
    OUT_PATH.write_text(
        json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Числа записаны: {OUT_PATH}")
    for key, value in facts.items():
        print(f"  {key} = {value}")
    if "db_checks" not in facts:
        print("ВНИМАНИЕ: итоги прогона базы не найдены (передайте --db-log).")
    if "web_checks" not in facts:
        print(
            "ВНИМАНИЕ: итоги прогона приложения не найдены; сохраните вывод"
            f" в {WEB_RUN_DEFAULT} или передайте --web-log,"
            " иначе метка {{f.web_checks}} не соберётся."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
