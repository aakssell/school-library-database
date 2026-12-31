# Автор: Кошелева Екатерина
# Общие функции тестов базы данных library_network.
# Подключение: 127.0.0.1:3307 — порт базы, опубликованный compose только
# на 127.0.0.1 (без compose — системный сервер на том же порту); пароль
# root — только из db/.db_password.txt, передаётся mysql.exe переменной
# окружения MYSQL_PWD (в код и вывод не попадает).

from __future__ import annotations

import os
import re
import secrets
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_DIR = PROJECT_ROOT / 'db'
PASSWORD_FILE = DB_DIR / '.db_password.txt'

# Адрес сервера и путь к mysql.exe можно переопределить переменными
# окружения LIBAPP_MYSQL_EXE / LIBAPP_MYSQL_HOST / LIBAPP_MYSQL_PORT —
# например, при другом номере версии в пути установки MySQL.
MYSQL_EXE = os.environ.get(
    'LIBAPP_MYSQL_EXE', r'C:\Program Files\MySQL\MySQL Server 8.4\bin\mysql.exe')
HOST = os.environ.get('LIBAPP_MYSQL_HOST', '127.0.0.1')
PORT = os.environ.get('LIBAPP_MYSQL_PORT', '3307')
CHARSET = 'utf8mb4'

# Хост тестовых учётных записей: подключения приходят и с хоста, и из
# контейнеров compose, поэтому '%'.
ACCOUNT_HOST = '%'

# Выбор базы перед каждым обращением к её таблицам.
USE_DB = ('USE library_network',)

# Все таблицы базы. Порядок для очистки не важен: проверки внешних ключей
# отключаются, а TRUNCATE сбрасывает AUTO_INCREMENT.
TABLES = (
    'library', 'author', 'book', 'book_author', 'copy', 'reader',
    'app_user', 'loan', 'notification', 'notification_run',
    'request', 'transfer', 'action_log',
)

_results: list[tuple[str, bool]] = []


class MySqlError(RuntimeError):
    """mysql.exe завершился ошибкой; текст вывода — в сообщении."""


def root_password() -> str:
    """Пароль root из db/.db_password.txt."""
    try:
        text = PASSWORD_FILE.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise MySqlError(
            f'Нет файла с паролем root: {PASSWORD_FILE}. '
            'Создайте db/.db_password.txt (в репозиторий он не попадает).'
        ) from None
    # lstrip('\ufeff') — на случай, если файл сохранён с BOM.
    text = text.lstrip('\ufeff').strip()
    if not text:
        raise MySqlError(f'Файл с паролем root пуст: {PASSWORD_FILE}')
    return text


def _base_args(user: str) -> list[str]:
    return [
        MYSQL_EXE,
        '-h', HOST,
        '-P', PORT,
        '-u', user,
        '--default-character-set=' + CHARSET,
        '--batch',
        '--skip-column-names',
    ]


def _run(statements: list[str], user: str, password: str
         ) -> subprocess.CompletedProcess:
    """Выполнить операторы одним запуском mysql.exe через stdin.

    Операторы передаются без завершающих точек с запятой: они
    добавляются здесь же.
    """
    script = ';\n'.join(statements) + '\n'
    env = dict(os.environ)
    env['MYSQL_PWD'] = password
    return subprocess.run(
        _base_args(user),
        input=script.encode('utf-8'),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )


def _output_text(proc: subprocess.CompletedProcess) -> str:
    stderr = proc.stderr.decode('utf-8', 'replace').strip()
    stdout = proc.stdout.decode('utf-8', 'replace').strip()
    parts = [part for part in (stderr, stdout) if part]
    return '\n'.join(parts) or f'mysql.exe завершился с кодом {proc.returncode}'


def query(sql: str, *, user: str = 'root', password: str | None = None,
          pre: tuple[str, ...] = ()) -> list[list[str]]:
    """Выполнить операторы pre (настройка сессии), затем sql.

    Возвращает строки вывода «--batch --skip-column-names»,
    разбитые по табуляции. password=None означает пароль root.
    """
    if password is None:
        password = root_password()
    proc = _run([*pre, sql], user, password)
    if proc.returncode != 0:
        raise MySqlError(_output_text(proc))
    return [line.split('\t')
            for line in proc.stdout.decode('utf-8').splitlines()
            if line]


def error_code(sql: str, **conn) -> int | None:
    """Код ошибки MySQL (ERROR <код>); None — команда прошла успешно.

    Если команда не прошла, а код ошибки в выводе не найден, —
    RuntimeError с текстом вывода (stderr): None означает только успех.
    Параметры conn — как у query: user, password, pre.
    """
    user = conn.get('user', 'root')
    password = conn.get('password')
    if password is None:
        password = root_password()
    proc = _run([*conn.get('pre', ()), sql], user, password)
    if proc.returncode == 0:
        return None
    found = re.search(rb'ERROR (\d+)', proc.stderr)
    if found is None:
        raise RuntimeError(_output_text(proc))
    return int(found.group(1))


def run_script(path: str) -> None:
    """Выполнить SQL-файл: mysql.exe < path. При ошибке — исключение."""
    env = dict(os.environ)
    env['MYSQL_PWD'] = root_password()
    with open(path, 'rb') as source:
        proc = subprocess.run(
            _base_args('root'),
            stdin=source,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
    if proc.returncode != 0:
        raise MySqlError(
            f'Ошибка при выполнении скрипта {path}:\n{_output_text(proc)}')


def clear() -> None:
    """Очистить все таблицы базы library_network."""
    truncates = tuple(f'TRUNCATE TABLE {table}' for table in TABLES)
    query('SET FOREIGN_KEY_CHECKS = 1',
          pre=('USE library_network', 'SET FOREIGN_KEY_CHECKS = 0')
          + truncates)


def reset_data() -> None:
    """Очистить таблицы и загрузить db/02_seed.sql, если он существует."""
    clear()
    seed = DB_DIR / '02_seed.sql'
    if seed.is_file():
        run_script(str(seed))


def run_daily(day: str) -> None:
    """Зафиксировать запуск суточной обработки за дату day (ГГГГ-ММ-ДД)."""
    query(f"INSERT INTO notification_run (ran_at) VALUES ('{day}') "
          'ON DUPLICATE KEY UPDATE ran_at = ran_at',
          pre=USE_DB)


def create_test_account(login: str, role: str) -> str:
    """Создать временную учётную запись '<login>'@'%' с ролью role.

    Возвращает случайный пароль. Печатать и записывать его нельзя.
    """
    password = secrets.token_urlsafe(16)
    account = f"'{login}'@'{ACCOUNT_HOST}'"
    query(f"CREATE USER {account} IDENTIFIED BY '{password}'")
    query(f'GRANT {role} TO {account}')
    return password


def drop_test_account(login: str) -> None:
    """Удалить временную учётную запись '<login>'@'%'."""
    query(f"DROP USER IF EXISTS '{login}'@'{ACCOUNT_HOST}'")


def check(label: str, ok: bool, detail: str = '') -> bool:
    """Записать результат проверки; печатает OK или FAIL с подробностью."""
    _results.append((label, bool(ok)))
    if ok:
        print(f'OK   {label}')
    else:
        line = f'FAIL {label}'
        if detail:
            line += f' — {detail}'
        print(line)
    return ok


def summary() -> int:
    """Код возврата: 0, если все проверки прошли, иначе 1."""
    total = len(_results)
    passed = sum(1 for _, ok in _results if ok)
    print(f'\nИтог: {passed}/{total}')
    return 0 if passed == total else 1
