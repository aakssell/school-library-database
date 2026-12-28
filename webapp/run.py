# Автор: Кошелева Екатерина
"""Запуск приложения библиотечной сети (задача 12 плана): http://127.0.0.1:5000."""

from __future__ import annotations

import sys
from pathlib import Path

# Запуск файлом (python webapp\run.py): корень проекта не в sys.path —
# добавляем до импортов webapp.
_PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from webapp.app import create_app  # noqa: E402

ADDRESS = 'http://127.0.0.1:5000'


def main() -> None:
    """Собрать приложение и запустить сервер на 127.0.0.1:5000."""
    app = create_app()
    print(f'Приложение библиотечной сети: {ADDRESS}')
    app.run(host='127.0.0.1', port=5000, debug=False)


if __name__ == '__main__':
    main()
