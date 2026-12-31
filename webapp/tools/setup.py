# Автор: Кошелева Екатерина
"""Первый запуск и настройка окружения приложения: init, ensure, demo."""

from __future__ import annotations

import getpass
import json
import os
import secrets
import sys
from dataclasses import fields
from pathlib import Path

from mysql.connector import MySQLConnection

# Запуск файлом (python webapp/tools/setup.py): корень проекта не в
# sys.path — добавляем до импортов webapp.
_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from webapp import crypto  # noqa: E402
from webapp.settings import SETTINGS_FILE, Settings, load_settings  # noqa: E402
from webapp.tools import _root, staff  # noqa: E402

# Восемь строк тестовых данных db/02_seed.sql.
DEMO_LOGINS = ('librarian2', 'admin', 'librarian1', 'librarian3',
               'reader1', 'reader2', 'reader3', 'reader4')

USAGE = """Первый запуск и настройка окружения приложения.

Использование (из корня проекта):
  .venv\\Scripts\\python.exe webapp\\tools\\setup.py init
  .venv\\Scripts\\python.exe webapp\\tools\\setup.py ensure
  .venv\\Scripts\\python.exe webapp\\tools\\setup.py demo [--one-password]

init — webapp/instance/settings.json (в репозиторий не попадает) и общая
учётная запись app_reader, пароль перевыпускается. ensure — одноразовая
настройка: создать недостающее (настройки, общую запись, учётные записи
сотрудников) и выдать роли; при исправном состоянии пароль app_reader
не перевыпускается. demo — ensure и пароли восьми строк тестовых данных
(getpass; с --one-password один пароль на всех)."""


def init(root: MySQLConnection) -> Settings:
    """Создать webapp/instance/settings.json (ключи — если их нет),
    обновить пароль app_reader; вернуть настройки. app_reader_user можно
    задать переменной окружения LIBAPP_APP_READER_USER (нужно стенду
    тестов); остальные поля — из файла и умолчаний, чтобы файл остался
    нейтральным для хоста (в контейнере адрес базы задаёт окружение)."""
    stored = _stored()
    values = {f.name: f.default for f in fields(Settings)}
    for name in ('db_host', 'db_port', 'db_name'):
        if name in stored:
            values[name] = stored[name]
    # app_reader_user: окружение (стенд тестов), иначе файл, иначе умолчание
    values['app_reader_user'] = (os.environ.get('LIBAPP_APP_READER_USER')
                                 or stored.get('app_reader_user')
                                 or values['app_reader_user'])
    # ключи не перевыпускаются: существующий staff_key шифрует mysql_pwd_enc
    values['staff_key'] = stored.get('staff_key') or crypto.generate_key()
    values['secret_key'] = stored.get('secret_key') or secrets.token_urlsafe(32)
    values['app_reader_password'] = staff.ensure_app_reader(
        root, Settings(**values))
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SETTINGS_FILE, 'w', encoding='utf-8') as target:
        json.dump(values, target, ensure_ascii=False, indent=2)
        target.write('\n')
    return Settings(**values)


def ensure(root: MySQLConnection) -> str:
    """Настроить окружение: при необходимости init (файла нет, секреты
    неполны или общей записи нет), затем repair_roles; вернуть отчёт
    без секретов — «Настройки созданы; обработано учётных записей: N»
    или «Настройки на месте; обработано учётных записей: N»."""
    needs = not SETTINGS_FILE.is_file()
    if not needs:
        try:
            s = load_settings()
        except RuntimeError:
            # файл есть, но секреты неполны — как при прерванном init
            needs = True
        else:
            needs = not staff.account_exists(root, s.app_reader_user)
    if needs:
        s = init(root)
        report = 'Настройки созданы'
    else:
        report = 'Настройки на месте'
    handled = staff.repair_roles(root, s)
    return f'{report}; обработано учётных записей: {handled}'


def demo(root: MySQLConnection, one_password: bool = False) -> None:
    """ensure, затем пароль приложения для восьми строк тестовых данных."""
    ensure(root)
    s = load_settings()
    common = None
    if one_password:
        common = getpass.getpass('Пароль приложения (один на всех): ')
    for login in DEMO_LOGINS:
        password = common if common is not None else \
            getpass.getpass(f'Пароль приложения для {login}: ')
        row = staff.get_user(root, login)
        if row['role'] != 'reader':
            staff.ensure_staff_account(root, s, row)
        staff.set_password(root, s, login, password)
        print(f'Пароль обновлён: {login} ({row["role"]})')


def main(argv: list[str] | None = None) -> int:
    """Командная строка: init, ensure, demo [--one-password]."""
    args = sys.argv[1:] if argv is None else list(argv)
    if args == ['init']:
        root = _root.root_connection()
        try:
            init(root)
        finally:
            root.close()
        print(f'Настройки записаны: {SETTINGS_FILE}')
        return 0
    if args == ['ensure']:
        root = _root.root_connection()
        try:
            print(ensure(root))
        finally:
            root.close()
        return 0
    if args[:1] == ['demo']:
        extra = [arg for arg in args[1:] if arg != '--one-password']
        if extra:
            print(f'Неизвестный аргумент: {extra[0]!r}', file=sys.stderr)
            return 2
        root = _root.root_connection()
        try:
            demo(root, one_password='--one-password' in args)
        finally:
            root.close()
        return 0
    print(USAGE)
    return 2


def _stored() -> dict:
    """Прочитать webapp/instance/settings.json без проверки секретов."""
    if not SETTINGS_FILE.is_file():
        return {}
    with open(SETTINGS_FILE, encoding='utf-8') as source:
        return json.load(source)


if __name__ == '__main__':
    sys.exit(main())
