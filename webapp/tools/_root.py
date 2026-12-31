# Автор: Кошелева Екатерина
"""Подключение root для инструментов администратора: пароль — db/.db_password.txt."""

from __future__ import annotations

import os
from pathlib import Path

import mysql.connector
from mysql.connector import MySQLConnection

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PASSWORD_FILE = PROJECT_ROOT / 'db' / '.db_password.txt'

# Адрес сервера из переменных окружения (те же имена читает
# tests/db/dblib.py): умолчание — 127.0.0.1:3307, порт базы,
# опубликованный compose только на 127.0.0.1; в контейнере compose
# переменные указывают на сервис db.
HOST = os.environ.get('LIBAPP_MYSQL_HOST', '127.0.0.1')
PORT = int(os.environ.get('LIBAPP_MYSQL_PORT', '3307'))
DB_NAME = 'library_network'


def root_password() -> str:
    """Пароль root из db/.db_password.txt (в код и вывод не попадает)."""
    try:
        text = PASSWORD_FILE.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise RuntimeError(
            f'Нет файла с паролем root: {PASSWORD_FILE}. '
            'Создайте db/.db_password.txt (в репозиторий он не попадает).'
        ) from None
    # lstrip('\ufeff') — на случай, если файл сохранён с BOM.
    text = text.lstrip('\ufeff').strip()
    if not text:
        raise RuntimeError(f'Файл с паролем root пуст: {PASSWORD_FILE}')
    return text


def root_connection() -> MySQLConnection:
    """Подключение root к library_network: автоподтверждение, utf8mb4."""
    return mysql.connector.connect(
        host=HOST, port=PORT, user='root', password=root_password(),
        database=DB_NAME, autocommit=True, charset='utf8mb4')


def root_rows(root: MySQLConnection, sql: str, params: tuple = ()) -> list[dict]:
    """Выполнить SELECT от root, вернуть все строки словарями."""
    cur = root.cursor(dictionary=True)
    try:
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        cur.close()


def root_exec(root: MySQLConnection, sql: str, params: tuple = ()) -> int:
    """INSERT — id вставленной строки, иначе число затронутых строк."""
    cur = root.cursor()
    try:
        cur.execute(sql, params)
        if sql.lstrip().upper().startswith('INSERT'):
            return cur.lastrowid
        return cur.rowcount
    finally:
        cur.close()
