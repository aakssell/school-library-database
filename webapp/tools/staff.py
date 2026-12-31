# Автор: Кошелева Екатерина
"""Учётные записи сотрудников и читателей: создание, пароли, роли,
блокировка; командная строка администратора."""

from __future__ import annotations

import getpass
import re
import secrets
import sys
from pathlib import Path
from typing import Any

import mysql.connector
from mysql.connector import MySQLConnection
from werkzeug.security import generate_password_hash

# Запуск файлом (python webapp/tools/staff.py): корень проекта не в
# sys.path — добавляем до импортов webapp.
_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from webapp import crypto  # noqa: E402
from webapp.settings import Settings, load_settings  # noqa: E402
from webapp.tools import _root  # noqa: E402

SQL_USER_BY_LOGIN = """SELECT id, login, password_hash, mysql_pwd_enc, role,
    library_id, reader_id, is_blocked FROM app_user WHERE login = %s"""
SQL_INSERT_STAFF = """INSERT INTO app_user
    (login, password_hash, mysql_pwd_enc, role, library_id, reader_id, is_blocked)
    VALUES (%s, %s, %s, %s, %s, NULL, 0)"""
SQL_DELETE_APP_USER = "DELETE FROM app_user WHERE id = %s"
SQL_SET_PASSWORD = """UPDATE app_user SET password_hash = %s, mysql_pwd_enc = %s
    WHERE id = %s"""
SQL_SET_READER_PASSWORD = "UPDATE app_user SET password_hash = %s WHERE id = %s"
SQL_SET_MYSQL_PWD_ENC = "UPDATE app_user SET mysql_pwd_enc = %s WHERE id = %s"
SQL_SET_ROLE = "UPDATE app_user SET role = %s, library_id = %s, mysql_pwd_enc = %s WHERE id = %s"
SQL_SET_BLOCKED = "UPDATE app_user SET is_blocked = %s WHERE id = %s"
SQL_STAFF_ROWS = """SELECT id, login, role FROM app_user
    WHERE role IN ('librarian','main_admin') ORDER BY id"""
SQL_LIST_ROWS = """SELECT id, login, role, library_id, reader_id, is_blocked
    FROM app_user ORDER BY id"""
SQL_ACCOUNT_EXISTS = """SELECT COUNT(*) AS n FROM mysql.user
    WHERE user = %s AND host = %s"""

# Хост учётных записей MySQL: приложение подключается из контейнера
# compose, инструменты — с хоста через опубликованный порт; оба адреса
# не 127.0.0.1, поэтому записи создаются с хостом '%'. Граница защиты —
# порт базы опубликован только на 127.0.0.1 и закрытая сеть compose.
ACCOUNT_HOST = '%'

# DDL не принимает параметры. В текст подставляются только значения из
# букв, цифр, «-» и «_»: случайные пароли secrets.token_urlsafe и
# проверенные имена учётных записей. Пароли, введённые человеком,
# в SQL-текст не попадают. Хост записей — ACCOUNT_HOST ('%').
SQL_CREATE_USER = "CREATE USER '{user}'@'%' IDENTIFIED BY '{password}'"
SQL_ALTER_PASSWORD = "ALTER USER '{user}'@'%' IDENTIFIED BY '{password}'"
SQL_GRANT_ROLE = "GRANT {role} TO '{user}'@'%'"
SQL_REVOKE_ROLE = "REVOKE {role} FROM '{user}'@'%'"
SQL_LOCK_ACCOUNT = "ALTER USER '{user}'@'%' ACCOUNT LOCK"
SQL_UNLOCK_ACCOUNT = "ALTER USER '{user}'@'%' ACCOUNT UNLOCK"
SQL_DROP_ACCOUNT = "DROP USER IF EXISTS '{user}'@'%'"

# Роль MySQL по роли приложения.
MYSQL_ROLE_BY_ROLE = {
    'reader': 'r_reader',
    'librarian': 'r_librarian',
    'main_admin': 'r_main_admin',
}

# Допустимое значение для подстановки в DDL: без кавычек и слешей.
_DDL_VALUE = re.compile(r'^[A-Za-z0-9_-]+$')

MAX_LOGIN = 50
MAX_PASSWORD = 128

USAGE = """Учётные записи сотрудников и читателей (задача 3 плана).

Использование (из корня проекта):
  .venv\\Scripts\\python.exe webapp\\tools\\staff.py add <логин> <роль> [<библиотека>]
  .venv\\Scripts\\python.exe webapp\\tools\\staff.py passwd <логин>
  .venv\\Scripts\\python.exe webapp\\tools\\staff.py role <логин> <роль> [<библиотека>]
  .venv\\Scripts\\python.exe webapp\\tools\\staff.py block <логин>
  .venv\\Scripts\\python.exe webapp\\tools\\staff.py unblock <логин>
  .venv\\Scripts\\python.exe webapp\\tools\\staff.py repair
  .venv\\Scripts\\python.exe webapp\\tools\\staff.py list

Роли: librarian, main_admin. Пароли спрашиваются при вводе и в аргументы
не принимаются. Сначала выполните webapp\\tools\\setup.py init."""


def add_staff(root: MySQLConnection, s: Settings, login: str, role: str,
              library_id: int | None, password: str) -> int:
    """Проверить роль и логин, создать строку app_user и учётную запись
    staff_<id>; вернуть id строки. Пароль MySQL случайный, хранится
    зашифрованным; если учётная запись не создалась, строка удаляется."""
    _check_login(login)
    _check_password(password)
    _check_role(role, library_id)
    if _root.root_rows(root, SQL_USER_BY_LOGIN, (login,)):
        raise ValueError(f'логин уже занят: {login}')
    mysql_password = secrets.token_urlsafe(16)
    enc = crypto.encrypt(s.staff_key, mysql_password)
    new_id = _root.root_exec(root, SQL_INSERT_STAFF,
                             (login, generate_password_hash(password),
                              enc, role, library_id))
    account = _account_name(new_id)
    try:
        _create_account(root, account, mysql_password, MYSQL_ROLE_BY_ROLE[role])
    except Exception:
        # строка без рабочей учётной записи не нужна
        _root.root_exec(root, SQL_DELETE_APP_USER, (new_id,))
        try:
            _root.root_exec(root, _ddl(SQL_DROP_ACCOUNT, user=account))
        except Exception:
            pass  # лучшая попытка очистки не должна затирать исходную ошибку
        raise
    return new_id


def ensure_staff_account(root: MySQLConnection, s: Settings, row: dict) -> None:
    """Существующему сотруднику: создать учётную запись staff_<id>, если
    её нет (пароль — зашифрованной копией в mysql_pwd_enc), и выдать роль."""
    if row['role'] == 'reader':
        raise ValueError(f"{row['login']}: не учётная запись сотрудника")
    account = _account_name(row['id'])
    if not account_exists(root, account):
        mysql_password = secrets.token_urlsafe(16)
        _create_account(root, account, mysql_password,
                        MYSQL_ROLE_BY_ROLE[row['role']])
        _root.root_exec(root, SQL_SET_MYSQL_PWD_ENC,
                        (crypto.encrypt(s.staff_key, mysql_password), row['id']))
    else:
        _grant(root, account, MYSQL_ROLE_BY_ROLE[row['role']])


def set_password(root: MySQLConnection, s: Settings, login: str,
                 password: str) -> None:
    """Обновить хэш в приложении; сотруднику — новый случайный пароль
    MySQL и его зашифрованную копию в mysql_pwd_enc."""
    row = get_user(root, login)
    _check_password(password)
    if row['role'] == 'reader':
        _root.root_exec(root, SQL_SET_READER_PASSWORD,
                        (generate_password_hash(password), row['id']))
        return
    account = _account_name(row['id'])
    mysql_password = secrets.token_urlsafe(16)
    _ensure_account(root, account, mysql_password, MYSQL_ROLE_BY_ROLE[row['role']])
    _root.root_exec(root, SQL_SET_PASSWORD,
                    (generate_password_hash(password),
                     crypto.encrypt(s.staff_key, mysql_password), row['id']))


def set_role(root: MySQLConnection, s: Settings, login: str, role: str,
             library_id: int | None) -> None:
    """Поменять роль и библиотеку в строке; старая роль MySQL отозвана,
    новая выдана (учётная запись staff_<id> не меняется)."""
    row = get_user(root, login)
    if row['role'] == 'reader':
        raise ValueError(
            'перевод читателя в сотрудники не поддерживается: читательские '
            'учётные записи создаёт регистрация, сотрудников — команда add')
    _check_role(role, library_id)
    account = _account_name(row['id'])
    old_mysql_role = MYSQL_ROLE_BY_ROLE[row['role']]
    new_mysql_role = MYSQL_ROLE_BY_ROLE[role]
    _root.root_exec(root, SQL_SET_ROLE,
                    (role, library_id, row['mysql_pwd_enc'], row['id']))
    if old_mysql_role != new_mysql_role:
        _root.root_exec(root, _ddl(SQL_REVOKE_ROLE, role=old_mysql_role, user=account))
        _grant(root, account, new_mysql_role)


def set_blocked(root: MySQLConnection, s: Settings, login: str,
                blocked: bool) -> None:
    """is_blocked в строке; учётной записи сотрудника — ACCOUNT LOCK/UNLOCK."""
    row = get_user(root, login)
    _root.root_exec(root, SQL_SET_BLOCKED, (1 if blocked else 0, row['id']))
    if row['role'] != 'reader':
        account = _account_name(row['id'])
        sql = SQL_LOCK_ACCOUNT if blocked else SQL_UNLOCK_ACCOUNT
        _root.root_exec(root, _ddl(sql, user=account))


def set_reader_password(root: MySQLConnection, s: Settings, login: str,
                        password: str) -> None:
    """Обновить только хэш читателя (mysql_pwd_enc остаётся пустым)."""
    row = get_user(root, login)
    if row['role'] != 'reader':
        raise ValueError(f'{login}: не читательская учётная запись')
    _check_password(password)
    _root.root_exec(root, SQL_SET_READER_PASSWORD,
                    (generate_password_hash(password), row['id']))


def ensure_app_reader(root: MySQLConnection, s: Settings) -> str:
    """Создать или обновить пароль общей учётной записи app_reader, выдать
    r_reader; вернуть новый пароль (печатать его нельзя)."""
    password = secrets.token_urlsafe(16)
    _ensure_account(root, s.app_reader_user, password, MYSQL_ROLE_BY_ROLE['reader'])
    return password


def repair_roles(root: MySQLConnection, s: Settings) -> int:
    """Обработать каждую учётную запись: строке сотрудника — выдать роль,
    недостающую запись создать через ensure_staff_account (данные строк
    app_user есть всегда — сид); общей записи приложения — выдать роль,
    если она существует. После пересборки базы роли отзываются у всех.
    Возвращает число обработанных записей — «Учётных записей
    обработано: N». Общую запись создаёт setup.py, а не repair: её
    пароль должен попасть в settings.json."""
    handled = 0
    for row in _root.root_rows(root, SQL_STAFF_ROWS):
        account = _account_name(row['id'])
        if account_exists(root, account):
            _grant(root, account, MYSQL_ROLE_BY_ROLE[row['role']])
        else:
            ensure_staff_account(root, s, row)
        handled += 1
    if account_exists(root, s.app_reader_user):
        # Повторная выдача роли идемпотентна: ошибки не будет.
        _grant(root, s.app_reader_user, MYSQL_ROLE_BY_ROLE['reader'])
        handled += 1
    return handled


def get_user(root: MySQLConnection, login: str) -> dict:
    """Строка app_user по логину; отсутствие — ValueError."""
    rows = _root.root_rows(root, SQL_USER_BY_LOGIN, (login,))
    if not rows:
        raise ValueError(f'пользователь не найден: {login}')
    return rows[0]


def main(argv: list[str] | None = None) -> int:
    """Командная строка: add, passwd, role, block, unblock, repair, list."""
    args = sys.argv[1:] if argv is None else list(argv)
    if not args or args[0] not in {'add', 'passwd', 'role', 'block', 'unblock',
                                   'repair', 'list'}:
        print(USAGE)
        return 2
    try:
        root = _root.root_connection()
        try:
            _dispatch(root, args[0], args[1:])
        finally:
            root.close()
    # Обрыв соединения с базой — сообщение, а не трассировка.
    except (mysql.connector.Error, ValueError, RuntimeError) as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        return 1
    return 0


def _dispatch(root: MySQLConnection, command: str, rest: list[str]) -> None:
    """Выполнить команду; настройки нужны всем командам."""
    s = load_settings()
    if command == 'list':
        _print_list(root)
    elif command == 'add':
        login, role, library_id = _parse_role_args('add', rest)
        password = getpass.getpass('Пароль приложения: ')
        new_id = add_staff(root, s, login, role, library_id, password)
        print(f'Создан сотрудник: {login} (id {new_id}, роль {role})')
    elif command == 'passwd':
        _expect(rest, 1, 'passwd <логин>')
        password = getpass.getpass('Пароль приложения: ')
        set_password(root, s, rest[0], password)
        print(f'Пароль обновлён: {rest[0]}')
    elif command == 'role':
        login, role, library_id = _parse_role_args('role', rest)
        set_role(root, s, login, role, library_id)
        print(f'Роль изменена: {login} — {role}')
    elif command == 'block':
        _expect(rest, 1, 'block <логин>')
        set_blocked(root, s, rest[0], True)
        print(f'Заблокирован: {rest[0]}')
    elif command == 'unblock':
        _expect(rest, 1, 'unblock <логин>')
        set_blocked(root, s, rest[0], False)
        print(f'Разблокирован: {rest[0]}')
    elif command == 'repair':
        handled = repair_roles(root, s)
        if not account_exists(root, s.app_reader_user):
            # Саму запись создаёт setup.py init, repair — только роли.
            print(f'Общая учётная запись {s.app_reader_user} не найдена: '
                  'выполните webapp\\tools\\setup.py init')
        print(f'Учётных записей обработано: {handled}')


def _print_list(root: MySQLConnection) -> None:
    """Напечатать пользователей: логины, роли, статусы (без секретов)."""
    for row in _root.root_rows(root, SQL_LIST_ROWS):
        if row['role'] == 'reader':
            target = f"читатель {row['reader_id']}"
        elif row['role'] == 'librarian':
            target = f"библиотека {row['library_id']}"
        else:
            target = 'вся сеть'
        state = 'заблокирован' if row['is_blocked'] else 'активен'
        print(f"{row['id']:>4}  {row['login']:<20}  {row['role']:<10}  "
              f"{target:<14}  {state}")


def _parse_role_args(command: str, rest: list[str]) -> tuple[str, str, int | None]:
    """Разобрать аргументы «<логин> <роль> [<библиотека>]»."""
    if len(rest) == 2:
        return rest[0], rest[1], None
    if len(rest) == 3:
        return rest[0], rest[1], int(rest[2])
    raise ValueError(f'{command}: ожидается <логин> <роль> [<библиотека>]')


def _expect(rest: list[str], count: int, usage: str) -> None:
    """Проверить число аргументов команды."""
    if len(rest) != count:
        raise ValueError(f'ожидается: {usage}')


def _check_role(role: str, library_id: int | None) -> None:
    """Проверить роль сотрудника и библиотеку; нарушение — ValueError."""
    if role == 'librarian':
        if library_id is None:
            raise ValueError('библиотекарю нужен номер библиотеки')
    elif role == 'main_admin':
        if library_id is not None:
            raise ValueError('у главного администратора нет своей библиотеки')
    else:
        raise ValueError(f'роль не поддерживается: {role}')


def _check_login(login: str) -> None:
    """Логин непустой и не длиннее 50 знаков."""
    if not login or len(login) > MAX_LOGIN:
        raise ValueError(f'логин должен быть от 1 до {MAX_LOGIN} знаков')


def _check_password(password: str) -> None:
    """Пароль от 8 до 128 знаков (единая политика паролей приложения)."""
    if not 8 <= len(password) <= MAX_PASSWORD:
        raise ValueError(f'пароль должен быть от 8 до {MAX_PASSWORD} знаков')


def _account_name(app_user_id: int) -> str:
    """Имя учётной записи MySQL для строки app_user."""
    return f'staff_{int(app_user_id)}'


def account_exists(root: MySQLConnection, name: str) -> bool:
    """Существует ли учётная запись '<name>'@ACCOUNT_HOST ('%')."""
    row = _root.root_rows(root, SQL_ACCOUNT_EXISTS, (name, ACCOUNT_HOST))[0]
    return row['n'] > 0


def _create_account(root: MySQLConnection, name: str, password: str,
                    mysql_role: str) -> None:
    """Создать учётную запись со случайным паролем и выдать роль."""
    _root.root_exec(root, _ddl(SQL_CREATE_USER, user=name, password=password))
    _grant(root, name, mysql_role)


def _ensure_account(root: MySQLConnection, name: str, password: str,
                    mysql_role: str) -> None:
    """Учётной записи нет — создать с паролем и ролью; есть — сменить
    пароль и выдать роль."""
    if account_exists(root, name):
        _root.root_exec(root, _ddl(SQL_ALTER_PASSWORD, user=name, password=password))
    else:
        _root.root_exec(root, _ddl(SQL_CREATE_USER, user=name, password=password))
    _grant(root, name, mysql_role)


def _grant(root: MySQLConnection, name: str, mysql_role: str) -> None:
    """Выдать роль учётной записи (повторная выдача безвредна)."""
    _root.root_exec(root, _ddl(SQL_GRANT_ROLE, role=mysql_role, user=name))


def _ddl(sql: str, **values: Any) -> str:
    """Подставить значения в DDL-шаблон; допустимы буквы, цифры, «-», «_»."""
    for value in values.values():
        if not isinstance(value, str) or not _DDL_VALUE.match(value):
            raise ValueError('недопустимое значение для подстановки в DDL')
    return sql.format(**values)


if __name__ == '__main__':
    sys.exit(main())
