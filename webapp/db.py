# Автор: Кошелева Екатерина
"""Слой доступа к базе: подключения по протоколу ролей, запросы,
запись журнала действий, русские тексты ошибок."""

from __future__ import annotations

import re

import mysql.connector
from mysql.connector import MySQLConnection

from webapp import crypto
from webapp.settings import Settings

# Протокол подключения: без выбора базы, SET ROLE раньше USE, курсоры
# dictionary=True, автоподтверждение выключено. База выбирается свойством
# соединения (USE нельзя передать параметром, а имя — из настроек).

SQL_SET_ROLE_READER = "SET ROLE r_reader"
SQL_SET_ROLE_LIBRARIAN = "SET ROLE r_librarian"
SQL_SET_ROLE_MAIN_ADMIN = "SET ROLE r_main_admin"
SQL_SET_LIB = "SET @lib = %s"
SQL_SET_READER_ID = "SET @reader_id = %s"
SQL_INSERT_ACTION_LOG_LIB = """INSERT INTO v_action_log
    (app_user_id, action, entity, entity_id) VALUES (%s, %s, %s, %s)"""
SQL_INSERT_ACTION_LOG_ADMIN = """INSERT INTO action_log
    (app_user_id, action, entity, entity_id) VALUES (%s, %s, %s, %s)"""

# Роль MySQL по роли приложения (полный текст команды — константой).
_SET_ROLE_BY_ROLE = {
    'librarian': SQL_SET_ROLE_LIBRARIAN,
    'main_admin': SQL_SET_ROLE_MAIN_ADMIN,
}

# Русские тексты ошибок MySQL для пользователя (полный текст — в журнал).
_ERROR_TEXTS = {
    1062: 'Запись с таким значением уже существует',
    1369: 'Действие относится к другой библиотеке',
    3819: 'Значения не проходят проверку ограничений',
    1451: 'Запись связана с другими данными',
}

# Служебный префикс в str исключения: «1644 (45000): …» или «1146: …».
_ERROR_PREFIX = re.compile(r'^\d+ (?:\(\w+\) )?: ')


def _connect(s: Settings, user: str, password: str) -> MySQLConnection:
    """Открыть подключение без базы: роль включается раньше USE."""
    return mysql.connector.connect(
        host=s.db_host, port=s.db_port, user=user, password=password,
        autocommit=False, charset='utf8mb4')


def _activate(conn: MySQLConnection, set_role_sql: str, s: Settings,
              session_vars: tuple[tuple[str, tuple], ...] = ()) -> None:
    """Включить роль, выбрать базу, задать переменные сессии; при ошибке
    подключение закрывается, исключение поднимается дальше."""
    try:
        cur = conn.cursor()
        cur.execute(set_role_sql)
        conn.database = s.db_name
        for sql, params in session_vars:
            cur.execute(sql, params)
        cur.close()
    except Exception:
        conn.close()
        raise


def shared_connection(s: Settings) -> MySQLConnection:
    """Общее подключение app_reader: SET ROLE r_reader, USE library_network."""
    conn = _connect(s, s.app_reader_user, s.app_reader_password)
    _activate(conn, SQL_SET_ROLE_READER, s)
    return conn


def staff_connection(s: Settings, user: dict) -> MySQLConnection:
    """Подключение staff_<id>: пароль расшифровывается из user['mysql_pwd_enc'];
    SET ROLE r_librarian|r_main_admin, USE, затем SET @lib для библиотекаря."""
    try:
        set_role_sql = _SET_ROLE_BY_ROLE[user['role']]
    except KeyError:
        raise ValueError(
            f"staff_connection: неожиданная роль {user['role']!r}") from None
    password = crypto.decrypt(s.staff_key, user['mysql_pwd_enc'])
    conn = _connect(s, f"staff_{user['id']}", password)
    if user['role'] == 'librarian':
        session_vars = ((SQL_SET_LIB, (user['library_id'],)),)
    else:
        session_vars = ()
    _activate(conn, set_role_sql, s, session_vars)
    return conn


def reader_connection(s: Settings, reader_id: int) -> MySQLConnection:
    """Общее подключение с SET @reader_id."""
    conn = _connect(s, s.app_reader_user, s.app_reader_password)
    _activate(conn, SQL_SET_ROLE_READER, s,
              ((SQL_SET_READER_ID, (reader_id,)),))
    return conn


def fetch_all(conn: MySQLConnection, sql: str, params: tuple = ()) -> list[dict]:
    """Выполнить SELECT и вернуть все строки словарями."""
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        cur.close()


def fetch_one(conn: MySQLConnection, sql: str, params: tuple = ()) -> dict | None:
    """Выполнить SELECT и вернуть первую строку или None."""
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(sql, params)
        return cur.fetchone()
    finally:
        cur.close()


def execute(conn: MySQLConnection, sql: str, params: tuple = ()) -> int:
    """INSERT — id вставленной строки, иначе число затронутых строк."""
    cur = conn.cursor()
    try:
        cur.execute(sql, params)
        if sql.lstrip().upper().startswith('INSERT'):
            return cur.lastrowid
        return cur.rowcount
    finally:
        cur.close()


def commit(conn: MySQLConnection) -> None:
    """Подтвердить транзакцию подключения."""
    conn.commit()


def rollback(conn: MySQLConnection) -> None:
    """Откатить транзакцию подключения."""
    conn.rollback()


def log_action(conn: MySQLConnection, user: dict, action: str, entity: str,
               entity_id: int) -> None:
    """Библиотекарь пишет через v_action_log, главный администратор — в action_log."""
    if user['role'] == 'librarian':
        execute(conn, SQL_INSERT_ACTION_LOG_LIB,
                (user['id'], action, entity, entity_id))
    elif user['role'] == 'main_admin':
        execute(conn, SQL_INSERT_ACTION_LOG_ADMIN,
                (user['id'], action, entity, entity_id))
    else:
        raise ValueError(f"log_action: неожиданная роль {user['role']!r}")


def db_error_text(exc: Exception) -> str:
    """Русский текст ошибки MySQL для пользователя; полный текст — в журнал."""
    errno = getattr(exc, 'errno', None)
    if errno == 1644:
        return _signal_text(exc)
    return _ERROR_TEXTS.get(errno, 'Ошибка базы данных')


def _signal_text(exc: Exception) -> str:
    """Сообщение SIGNAL триггера без служебного префикса кода и SQLSTATE."""
    text = str(getattr(exc, 'msg', '') or exc)
    return _ERROR_PREFIX.sub('', text)
