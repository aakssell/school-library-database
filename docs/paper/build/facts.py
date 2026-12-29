# Автор: Кошелева Екатерина
"""Числа для записки из файлов репозитория: docs/paper/build/facts.json.

Считаются объекты базы (db/*.sql), гранты ролей на представления
(db/04_roles.sql), маршруты и шаблоны приложения (webapp/), итоги прогонов
тестов и число проверок по модулям. Итоги берутся из файлов вывода прогонов,
путь передаётся ключом --db-log/--web-log (формат строки «Итог: N/M»); без
ключа итоги базы читаются из docs/test-scenarios.md, итоги приложения — из
docs/paper/build/out/web-run.txt, числа по модулям — из build-out-db.txt
в корне проекта. Метки в тексте: {{f.tables}} и другие.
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
DB_RUN_DEFAULT = ROOT / "build-out-db.txt"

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


def count_role_view_grants() -> dict[str, int]:
    """Представления с правами записи и чтения у ролей (db/04_roles.sql).

    r_librarian_write_views — представления, где роли выдано право записи
    (INSERT, UPDATE или DELETE); r_librarian_read_views — представления
    только для чтения (SELECT); r_reader_signup_views — представления,
    куда читателю разрешена вставка (регистрация). Гранты на таблицы,
    функции и базу целиком (GRANT ALL, USAGE, EXECUTE, объект без
    префикса v_) не считаются.
    """
    text = (DB_DIR / "04_roles.sql").read_text(encoding="utf-8", errors="replace")
    no_comments = re.sub(r"--[^\n]*", "", text)
    facts = {
        "r_librarian_write_views": 0,
        "r_librarian_read_views": 0,
        "r_reader_signup_views": 0,
    }
    pattern = re.compile(
        r"GRANT\s+([A-Z\s,]+?)\s+ON\s+(?:FUNCTION\s+)?[A-Za-z0-9_]+\.(\S+)\s+TO\s+(\w+)",
        re.IGNORECASE,
    )
    for m in pattern.finditer(no_comments):
        privileges = {p.strip().upper() for p in m.group(1).split(",")}
        obj, role = m.group(2), m.group(3).lower()
        if not obj.startswith("v_"):
            continue  # таблицы, функции и база целиком не считаются
        write = bool(privileges & {"INSERT", "UPDATE", "DELETE"})
        if role == "r_librarian":
            key = "r_librarian_write_views" if write else "r_librarian_read_views"
            facts[key] += 1
        elif role == "r_reader" and "INSERT" in privileges:
            facts["r_reader_signup_views"] += 1
    return facts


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


def collect_db_module_counts(db_log: str | None) -> dict[str, int]:
    """Число проверок по модулям прогона базы: db_checks_<модуль> и
    db_checks_<модуль>_passed (разделы [test_*] вывода прогона,
    строки OK/FAIL). Источник -- ключ --db-log или build-out-db.txt
    в корне проекта.
    """
    path = Path(db_log) if db_log else DB_RUN_DEFAULT
    if not path.is_file():
        return {}
    facts: dict[str, int] = {}
    module: str | None = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        m = re.match(r"^\[(\w+)\]$", stripped)
        if m:
            module = m.group(1)
            continue
        if module and re.match(r"^(OK|FAIL)\s", stripped):
            key = f"db_checks_{module}"
            facts[key] = facts.get(key, 0) + 1
            if stripped.startswith("OK"):
                passed_key = f"{key}_passed"
                facts[passed_key] = facts.get(passed_key, 0) + 1
    return facts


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
    facts.update(count_role_view_grants())
    facts.update(count_webapp())
    facts.update(collect_db_module_counts(args.db_log))
    facts.update(collect_test_totals(args.db_log, args.web_log))
    OUT_PATH.write_text(
        json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Числа записаны: {OUT_PATH}")
    for key, value in facts.items():
        print(f"  {key} = {value}")
    if "db_checks" not in facts:
        print("ВНИМАНИЕ: итоги прогона базы не найдены (передайте --db-log).")
    if "db_checks_test_schema" not in facts:
        print(
            "ВНИМАНИЕ: числа проверок по модулям не найдены; сохраните вывод"
            f" прогона базы в {DB_RUN_DEFAULT} или передайте --db-log,"
            " иначе метки {{f.db_checks_*}} не соберутся."
        )
    if "web_checks" not in facts:
        print(
            "ВНИМАНИЕ: итоги прогона приложения не найдены; сохраните вывод"
            f" в {WEB_RUN_DEFAULT} или передайте --web-log,"
            " иначе метка {{f.web_checks}} не соберётся."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
