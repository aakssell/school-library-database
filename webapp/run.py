# Автор: Кошелева Екатерина
"""Запуск приложения библиотечной сети (задача 12 плана): http://127.0.0.1:5000."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Запуск файлом (python webapp\run.py): корень проекта не в sys.path —
# добавляем до импортов webapp.
_PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from webapp.app import create_app  # noqa: E402

# Адрес прослушивания из переменных окружения: умолчание — запуск
# с хоста (127.0.0.1:5000); в контейнере compose переменные задают
# 0.0.0.0 и порт приложения. ADDRESS — адрес для пользователя: из
# compose приложение наружу опубликовано на 127.0.0.1:5000.
BIND_HOST = os.environ.get('LIBAPP_BIND_HOST', '127.0.0.1')
BIND_PORT = int(os.environ.get('LIBAPP_BIND_PORT', '5000'))
ADDRESS = 'http://127.0.0.1:5000'


def main() -> None:
    """Собрать приложение и запустить сервер на BIND_HOST:BIND_PORT."""
    app = create_app()
    print(f'Приложение библиотечной сети: {ADDRESS}')
    app.run(host=BIND_HOST, port=BIND_PORT, debug=False)


if __name__ == '__main__':
    main()
