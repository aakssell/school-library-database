# Автор: Кошелева Екатерина
# Пересборка базы library_network и запуск всех проверок.

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import dblib

TESTS_DIR = Path(__file__).resolve().parent

# Русский вывод не зависит от кодовой страницы консоли Windows
# (cp866/cp1251): без этой настройки печать кириллицы даёт
# UnicodeEncodeError (замечание внешнего ревью о кодировке).
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


def _script_files() -> list[Path]:
    """Существующие db/0[1-7]_*.sql по порядку.

    Шаблоны db/04_accounts.sql.example и локальные db/*.local.sql
    в пересборку не входят.
    """
    files = []
    for path in sorted(dblib.DB_DIR.glob('0[1-7]_*.sql')):
        if path.name.endswith('.local.sql'):
            continue
        files.append(path)
    return files


def rebuild() -> None:
    """Выполнить существующие скрипты db/0[1-7]_*.sql по порядку."""
    for path in _script_files():
        dblib.run_script(str(path))


def _server_available() -> bool:
    try:
        dblib.query('SELECT 1')
    except Exception as exc:
        print(f'Сервер MySQL недоступен: {dblib.HOST}:{dblib.PORT}.')
        print('Запустите сервер и повторите прогон. Причина:')
        print(f'  {exc}')
        return False
    return True


def main() -> int:
    if not _server_available():
        return 1
    rebuild()
    for path in sorted(TESTS_DIR.glob('test_*.py')):
        print(f'[{path.stem}]')
        # Импорт внутри try: синтаксическая ошибка одного тестового
        # файла записывается как FAIL модуля, а не роняет весь прогон.
        try:
            module = importlib.import_module(path.stem)
            module.run()
        except Exception as exc:
            dblib.check(f'{path.stem}: прогон прерван', False,
                        f'{type(exc).__name__}: {exc}')
    return dblib.summary()


if __name__ == '__main__':
    sys.exit(main())
