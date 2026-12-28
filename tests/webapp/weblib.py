# Автор: Кошелева Екатерина
# Стенд веб-тестов: пересборка базы, тестовые учётные записи MySQL
# (случайные пароли живут только в памяти и нигде не печатаются),
# приложение и клиент для тестов.

from __future__ import annotations

import logging
import secrets
from contextlib import contextmanager
from typing import TYPE_CHECKING, Iterator

import mysql.connector
from cryptography.fernet import Fernet
from flask.logging import default_handler
from mysql.connector import MySQLConnection
from werkzeug.security import generate_password_hash

import dblib

if TYPE_CHECKING:
    from flask import Flask, FlaskClient
    from werkzeug.test import TestResponse

# Пустой обработчик: занимает место печатающего, чтобы записи не уходили
# в системный «последний рубеж» (lastResort печатает текст без префикса).
QUIET_HANDLER = logging.NullHandler()

# Тестовые строки app_user (id 101–108); пароли приложению — случайный
# cfg['app_password'] на всех, пароли MySQL — случайные на каждую запись.
STAFF = ((101, 't_librarian2', 'librarian', 2), (102, 't_admin', 'main_admin', None),
         (103, 't_librarian1', 'librarian', 1), (104, 't_librarian3', 'librarian', 3))
READERS = ((105, 't_reader1', 1), (106, 't_reader2', 2),
           (107, 't_reader3', 3), (108, 't_reader4', 4))

SHARED_LOGIN = 't_app_reader'
DB_NAME = 'library_network'

SQL_INSERT_APP_USER = """INSERT INTO app_user
    (id, login, password_hash, mysql_pwd_enc, role, library_id, reader_id,
     is_blocked)
    VALUES (%s, %s, %s, %s, %s, %s, %s, 0)"""

# Сид-строки 5–8 (reader1–reader4) заменяются строками стенда 105–108:
# хэши в сиде — заглушки, а reader_id уникален (uq_app_user_reader).
SQL_DELETE_SEED_READERS = "DELETE FROM app_user WHERE id IN (5, 6, 7, 8)"


def _rebuild() -> None:
    """Выполнить скрипты db/0[1-7]_*.sql по порядку (кроме *.local.sql)."""
    for path in sorted(dblib.DB_DIR.glob('0[1-7]_*.sql')):
        if path.name.endswith('.local.sql'):
            continue
        dblib.run_script(str(path))


def setup() -> dict:
    """Пересобрать базу; создать t_app_reader и staff_101–staff_104
    случайными паролями; вернуть cfg (settings, пароли, ключ)."""
    from webapp.settings import Settings

    # Пересборка выполняется первой: db/04_roles.sql пересоздаёт роли
    # (DROP ROLE отзывает их у учётных записей), поэтому выдавать роли
    # тестовым учётным записям нужно после неё.
    _rebuild()
    staff_passwords = {}
    for app_user_id, _login, role, _library_id in STAFF:
        dblib.drop_test_account(f'staff_{app_user_id}')
        mysql_role = 'r_main_admin' if role == 'main_admin' else 'r_librarian'
        staff_passwords[app_user_id] = dblib.create_test_account(
            f'staff_{app_user_id}', mysql_role)
    dblib.drop_test_account(SHARED_LOGIN)
    shared_password = dblib.create_test_account(SHARED_LOGIN, 'r_reader')
    key = Fernet.generate_key().decode()
    return {
        'settings': Settings(
            app_reader_user=SHARED_LOGIN,
            app_reader_password=shared_password,
            staff_key=key,
            secret_key=secrets.token_urlsafe(32),
        ),
        'app_password': secrets.token_urlsafe(12),
        'staff_passwords': staff_passwords,
        'staff_key': key,
    }


def teardown(cfg: dict) -> None:
    """Удалить тестовые учётные записи MySQL."""
    dblib.drop_test_account(SHARED_LOGIN)
    for app_user_id in cfg['staff_passwords']:
        dblib.drop_test_account(f'staff_{app_user_id}')


def fix_accounts(cfg: dict) -> None:
    """Вставить строки app_user 101–108 (вызывается после reset_data)."""
    root_exec(SQL_DELETE_SEED_READERS)
    fernet = Fernet(cfg['staff_key'])
    password_hash = generate_password_hash(cfg['app_password'])
    for app_user_id, login, role, library_id in STAFF:
        token = fernet.encrypt(cfg['staff_passwords'][app_user_id].encode('utf-8'))
        root_exec(SQL_INSERT_APP_USER,
                  (app_user_id, login, password_hash, token, role, library_id, None))
    for app_user_id, login, reader_id in READERS:
        root_exec(SQL_INSERT_APP_USER,
                  (app_user_id, login, password_hash, None, 'reader', None, reader_id))


def make_app(cfg: dict) -> Flask:
    """Приложение Flask с настройками стенда."""
    from webapp.app import create_app

    return create_app(settings=cfg['settings'], testing=True)


@contextmanager
def quiet(app: Flask) -> Iterator[None]:
    """Приглушить печать ERROR-записи ожидаемой в проверке ошибки (чистый
    вывод зелёного прогона): печатающий обработчик Flask заменяется
    пустым и возвращается на место; записи журнала при этом создаются
    и достаются обработчикам проверок."""
    logger = app.logger
    attached = default_handler in logger.handlers
    if attached:
        logger.removeHandler(default_handler)
    logger.addHandler(QUIET_HANDLER)
    try:
        yield
    finally:
        logger.removeHandler(QUIET_HANDLER)
        if attached:
            logger.addHandler(default_handler)


def client(app: Flask) -> FlaskClient:
    """Тестовый клиент приложения."""
    return app.test_client()


def csrf_token(client: FlaskClient) -> str:
    """CSRF-токен сессии клиента после GET /login (страница его создаёт)."""
    response = client.get('/login')
    if response.status_code != 200:
        raise AssertionError(f'GET /login: код {response.status_code}')
    with client.session_transaction() as sess:
        token = sess.get('csrf_token')
    if token is None:
        raise AssertionError('csrf_token отсутствует в сессии')
    return token


def login(client: FlaskClient, cfg: dict, login: str) -> TestResponse:
    """POST /login с логином, паролем стенда и CSRF-токеном."""
    return client.post('/login', data={
        'login': login,
        'password': cfg['app_password'],
        'csrf_token': csrf_token(client),
    })


def _root_connection() -> MySQLConnection:
    """Подключение root для стенда: пароль — db/.db_password.txt."""
    # Root не связан протоколом ролей: база выбирается при подключении,
    # автоподтверждение включено, чтобы изменения стенда не требовали commit.
    return mysql.connector.connect(
        host=dblib.HOST, port=int(dblib.PORT), user='root',
        password=dblib.root_password(), database=DB_NAME,
        autocommit=True, charset='utf8mb4')


def root_rows(sql: str, params: tuple = ()) -> list[dict]:
    """Выполнить SELECT от root, вернуть все строки словарями."""
    conn = _root_connection()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        conn.close()


def root_exec(sql: str, params: tuple = ()) -> int:
    """Выполнить оператор изменения от root, вернуть число строк."""
    conn = _root_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        return cur.rowcount
    finally:
        conn.close()
