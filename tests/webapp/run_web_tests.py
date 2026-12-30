# Автор: Кошелева Екатерина
# Прогон всех проверок веб-приложения (tests/webapp/test_*.py).

from __future__ import annotations

import importlib
import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = TESTS_DIR.parents[1]

# Корень проекта и tests/db — до импорта weblib (ему нужен dblib и webapp).
sys.path.insert(0, str(PROJECT_ROOT / 'tests' / 'db'))
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(TESTS_DIR))

# Русский вывод не зависит от кодовой страницы консоли Windows
# (cp866/cp1251): без этой настройки печать кириллицы даёт
# UnicodeEncodeError (замечание внешнего ревью о кодировке).
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')

import dblib  # noqa: E402
import weblib  # noqa: E402


def _server_available() -> bool:
    """Проверить доступность сервера MySQL, иначе объяснить запуск."""
    try:
        dblib.query('SELECT 1')
    except Exception as exc:
        print(f'Сервер MySQL недоступен: {dblib.HOST}:{dblib.PORT}.')
        print('Запустите сервер и повторите прогон. Причина:')
        print(f'  {exc}')
        return False
    return True


def main() -> int:
    """Собрать стенд, прогнать модули проверок, разобрать стенд."""
    if not _server_available():
        return 1
    cfg = weblib.setup()
    try:
        for path in sorted(TESTS_DIR.glob('test_*.py')):
            print(f'\n[{path.stem}]')
            # Импорт внутри try: ошибка одного модуля записывается
            # как FAIL, а не роняет весь прогон.
            try:
                dblib.reset_data()
                weblib.fix_accounts(cfg)
                module = importlib.import_module(path.stem)
                module.run(cfg)
            except Exception as exc:
                dblib.check(f'{path.stem}: прогон прерван', False,
                            f'{type(exc).__name__}: {exc}')
    finally:
        weblib.teardown(cfg)
    return dblib.summary()


if __name__ == '__main__':
    sys.exit(main())
