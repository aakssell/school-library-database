# Автор: Кошелева Екатерина
# Проверки каркаса приложения и слоя доступа к базе (задача 2 плана).

from __future__ import annotations

import datetime
from dataclasses import replace

import mysql.connector
from flask import Flask
from flask.testing import FlaskClient

import dblib
import weblib
import webapp.db as db
from webapp.app import create_app
from webapp.settings import load_settings

SQL_CURRENT_ROLE = "SELECT CURRENT_ROLE() AS role"
SQL_DATABASE = "SELECT DATABASE() AS db"
SQL_LIB = "SELECT @lib AS lib"
SQL_READER_ID = "SELECT @reader_id AS rid"
SQL_SET_READER_ID = "SET @reader_id = %s"
SQL_COUNT_COPIES_OWN = "SELECT COUNT(*) AS n FROM v_copy_own_info"
SQL_COUNT_COPY = "SELECT COUNT(*) AS n FROM copy"
SQL_COUNT_MY_LOANS = "SELECT COUNT(*) AS n FROM v_my_loan"
SQL_MY_LOANS = """SELECT id, copy_id, loan_date, due_date, book_title
    FROM v_my_loan ORDER BY id"""
SQL_MY_LOAN_BY_ID = "SELECT id, copy_id FROM v_my_loan WHERE id = %s"
SQL_USER_BY_ID = """SELECT id, login, password_hash, mysql_pwd_enc, role,
    library_id, reader_id, is_blocked
    FROM v_app_user_login WHERE id = %s"""
SQL_INSERT_ACTION_LOG = """INSERT INTO v_action_log
    (app_user_id, action, entity, entity_id) VALUES (%s, %s, %s, %s)"""
SQL_UPDATE_READER = "UPDATE v_reader SET patronymic = %s WHERE id = %s"
SQL_ROOT_ACTION_LOG = """SELECT id, app_user_id, entity_id FROM action_log
    WHERE app_user_id = %s AND action = %s AND entity = %s AND entity_id = %s"""
SQL_PROCESSLIST_STAFF = "SELECT COUNT(*) AS n FROM information_schema.processlist WHERE user = %s"

# Операторы, вызывающие ошибки MySQL для проверки db_error_text.
SQL_STATUS_VIA_COPY = "UPDATE v_copy_own SET status = %s WHERE id = %s"
SQL_BOOK_DUP_ISBN = """INSERT INTO v_book_own (title, isbn, owner_library_id)
    VALUES (%s, %s, %s)"""
SQL_READER_OTHER_LIB = """INSERT INTO v_reader (last_name, first_name, library_id)
    VALUES (%s, %s, %s)"""
SQL_APP_USER_BAD_ROLE = """INSERT INTO v_app_user_reader_own
    (login, password_hash, mysql_pwd_enc, role, library_id, reader_id)
    VALUES (%s, %s, %s, %s, %s, %s)"""
SQL_BOOK_WITH_COPIES = "DELETE FROM v_book_own WHERE id = %s"

TRIGGER_STATUS_TEXT = 'Статус меняется только через выдачу и возврат'


def _catch_error(conn, sql: str, params: tuple):
    """Выполнить оператор и вернуть перехваченную ошибку MySQL или None."""
    try:
        db.execute(conn, sql, params)
    except mysql.connector.Error as exc:
        return exc
    return None


def run(ctx: dict) -> None:
    """Прогон проверок слоя доступа к базе."""
    s = ctx['settings']

    # 1. Общее подключение: роль r_reader и база library_network
    shared = db.shared_connection(s)
    row = db.fetch_one(shared, SQL_CURRENT_ROLE)
    dblib.check('общее подключение: CURRENT_ROLE = r_reader',
                row is not None and 'r_reader' in row['role'], repr(row))
    row = db.fetch_one(shared, SQL_DATABASE)
    dblib.check('общее подключение: DATABASE = library_network',
                row is not None and row['db'] == 'library_network', repr(row))

    # строки сотрудников 101 и 102 читаются общим подключением
    user101 = db.fetch_one(shared, SQL_USER_BY_ID, (101,))
    user102 = db.fetch_one(shared, SQL_USER_BY_ID, (102,))
    dblib.check('v_app_user_login: строки 101 и 102',
                user101 is not None and user101['role'] == 'librarian'
                and user102 is not None and user102['role'] == 'main_admin')
    shared.close()

    # 2. Библиотекарь 101: роль, @lib = 2, свои экземпляры, таблицы закрыты
    lconn = db.staff_connection(s, user101)
    row = db.fetch_one(lconn, SQL_CURRENT_ROLE)
    dblib.check('библиотекарь 101: CURRENT_ROLE = r_librarian',
                row is not None and 'r_librarian' in row['role'], repr(row))
    row = db.fetch_one(lconn, SQL_LIB)
    dblib.check('библиотекарь 101: @lib = 2',
                row is not None and row['lib'] == 2, repr(row))
    row = db.fetch_one(lconn, SQL_COUNT_COPIES_OWN)
    dblib.check('библиотекарь 101: v_copy_own_info = 3 (экз. 2, 5, 8)',
                row is not None and row['n'] == 3, repr(row))
    exc = _catch_error(lconn, SQL_COUNT_COPY, ())
    dblib.check('библиотекарь 101: таблица copy закрыта (ошибка 1142)',
                exc is not None and exc.errno == 1142,
                '' if exc is None else f'errno={exc.errno}')

    # 3. Главный администратор 102: роль, @lib пуст, все экземпляры
    aconn = db.staff_connection(s, user102)
    row = db.fetch_one(aconn, SQL_CURRENT_ROLE)
    dblib.check('администратор 102: CURRENT_ROLE = r_main_admin',
                row is not None and 'r_main_admin' in row['role'], repr(row))
    row = db.fetch_one(aconn, SQL_LIB)
    dblib.check('администратор 102: @lib не задан',
                row is not None and row['lib'] is None, repr(row))
    row = db.fetch_one(aconn, SQL_COUNT_COPY)
    dblib.check('администратор 102: copy = 10 экземпляров',
                row is not None and row['n'] == 10, repr(row))

    # 4. Подключение читателя: @reader_id и его выдачи
    rconn = db.reader_connection(s, 1)
    row = db.fetch_one(rconn, SQL_READER_ID)
    dblib.check('читатель 1: @reader_id = 1',
                row is not None and row['rid'] == 1, repr(row))
    row = db.fetch_one(rconn, SQL_COUNT_MY_LOANS)
    dblib.check('читатель 1: v_my_loan = 2 выдачи',
                row is not None and row['n'] == 2, repr(row))

    # 5. Переменные сессии не переходят в новое подключение
    probe = db.shared_connection(s)
    db.execute(probe, SQL_SET_READER_ID, (7,))
    probe.close()
    fresh = db.shared_connection(s)
    row = db.fetch_one(fresh, SQL_READER_ID)
    dblib.check('переменные не переходят между подключениями',
                row is not None and row['rid'] is None, repr(row))
    fresh.close()

    # 6. fetch_all и fetch_one: словари с именами столбцов
    rows = db.fetch_all(rconn, SQL_MY_LOANS)
    dblib.check('fetch_all: список словарей с именами столбцов',
                isinstance(rows, list) and len(rows) == 2
                and isinstance(rows[0], dict) and rows[0]['id'] == 1
                and 'book_title' in rows[0], repr(rows[:1]))
    one = db.fetch_one(rconn, SQL_MY_LOAN_BY_ID, (1,))
    dblib.check('fetch_one: словарь со строкой',
                isinstance(one, dict) and one['id'] == 1, repr(one))
    none_row = db.fetch_one(rconn, SQL_MY_LOAN_BY_ID, (999,))
    dblib.check('fetch_one: без строк — None', none_row is None, repr(none_row))
    rconn.close()

    # 7. execute: INSERT возвращает id, UPDATE — число затронутых строк
    new_id = db.execute(lconn, SQL_INSERT_ACTION_LOG, (101, 'probe', 'loan', 1))
    dblib.check('execute INSERT: id вставленной строки', new_id > 0, str(new_id))
    db.rollback(lconn)
    changed = db.execute(lconn, SQL_UPDATE_READER, ('Проверкович', 1))
    dblib.check('execute UPDATE: одна затронутая строка', changed == 1,
                str(changed))
    db.rollback(lconn)

    # 8. log_action: строки видны root в action_log
    db.log_action(lconn, user101, 'copy_add', 'copy', 2)
    db.commit(lconn)
    rows = weblib.root_rows(SQL_ROOT_ACTION_LOG, (101, 'copy_add', 'copy', 2))
    dblib.check('log_action библиотекаря 101 виден root',
                len(rows) == 1 and rows[0]['app_user_id'] == 101, repr(rows))
    db.log_action(aconn, user102, 'copy_add', 'copy', 2)
    db.commit(aconn)
    rows = weblib.root_rows(SQL_ROOT_ACTION_LOG, (102, 'copy_add', 'copy', 2))
    dblib.check('log_action администратора 102 виден root',
                len(rows) == 1 and rows[0]['app_user_id'] == 102, repr(rows))

    # 9. db_error_text: русские фразы для кодов MySQL
    texts = {}
    exc = _catch_error(lconn, SQL_STATUS_VIA_COPY, ('on_loan', 2))
    texts[1644] = db.db_error_text(exc) if exc is not None else None
    exc = _catch_error(lconn, SQL_BOOK_DUP_ISBN,
                       ('Проверка дубликата', '9785170000001', 2))
    texts[1062] = db.db_error_text(exc) if exc is not None else None
    exc = _catch_error(lconn, SQL_READER_OTHER_LIB, ('Тестов', 'Тест', 3))
    texts[1369] = db.db_error_text(exc) if exc is not None else None
    exc = _catch_error(lconn, SQL_APP_USER_BAD_ROLE,
                       ('t_probe', 'x', None, 'reader', 2, 1))
    texts[3819] = db.db_error_text(exc) if exc is not None else None
    exc = _catch_error(lconn, SQL_BOOK_WITH_COPIES, (5,))
    texts[1451] = db.db_error_text(exc) if exc is not None else None
    dblib.check('db_error_text: 1644 — текст триггера',
                texts[1644] == TRIGGER_STATUS_TEXT, repr(texts[1644]))
    dblib.check('db_error_text: 1062, 1369, 3819, 1451 — русские фразы',
                texts[1062] == 'Запись с таким значением уже существует'
                and texts[1369] == 'Действие относится к другой библиотеке'
                and texts[3819] == 'Значения не проходят проверку ограничений'
                and texts[1451] == 'Запись связана с другими данными',
                repr(texts))
    unknown = db.db_error_text(mysql.connector.Error('Неизвестная', 1146))
    dblib.check('db_error_text: неизвестный код — общая фраза',
                unknown == 'Ошибка базы данных', repr(unknown))
    dblib.check('db_error_text: все тексты различны',
                len(set(texts.values()) | {unknown}) == 6, repr(texts))

    # 10. load_settings: значения и ошибка без секретов
    probe_settings = load_settings({
        'db_host': 'db.local', 'db_port': 3308, 'db_name': 'probe_db',
        'app_reader_user': 't_probe', 'app_reader_password': 'p',
        'staff_key': 'k', 'secret_key': 's'})
    dblib.check('load_settings применяет переданные значения',
                probe_settings.db_host == 'db.local'
                and probe_settings.db_port == 3308
                and probe_settings.db_name == 'probe_db'
                and probe_settings.app_reader_user == 't_probe'
                and probe_settings.app_reader_password == 'p')
    try:
        load_settings({'app_reader_password': ''})
        message = ''
    except RuntimeError as raised:
        message = str(raised)
    dblib.check('load_settings без пароля: RuntimeError с подсказкой',
                'setup.py init' in message, message or 'ошибки нет')

    # 11. create_app: приложение Flask с TESTING
    app = create_app(settings=s, testing=True)
    dblib.check('create_app: Flask с TESTING = True',
                isinstance(app, Flask) and app.config['TESTING'] is True)
    dblib.check('create_app: cookie сессии HttpOnly и SameSite=Lax',
                app.config['SESSION_COOKIE_HTTPONLY'] is True
                and app.config['SESSION_COOKIE_SAMESITE'] == 'Lax'
                and app.config['SECRET_KEY'] == s.secret_key)
    rus = app.jinja_env.filters['rus_date']
    dblib.check('create_app: фильтр rus_date (ДД.ММ.ГГГГ)',
                rus(datetime.date(2027, 1, 15)) == '15.01.2027'
                and rus(None) == '')
    stand_app = weblib.make_app(ctx)
    dblib.check('weblib.make_app: приложение стенда',
                isinstance(stand_app, Flask)
                and stand_app.config['TESTING'] is True)
    dblib.check('weblib.client: тестовый клиент',
                isinstance(weblib.client(stand_app), FlaskClient))

    lconn.close()
    aconn.close()

    # 12. Ошибка активации: подключение закрывается, ошибка поднимается
    s_bad = replace(s, db_name='library_network_absent')
    try:
        db.staff_connection(s_bad, user101)
        exc = None
    except mysql.connector.Error as caught:
        exc = caught
    dblib.check('активация: ошибка неизвестной базы поднята', exc is not None,
                'ошибки нет')
    if exc is not None:
        # ссылка на исключение держит кадр staff_connection: утечку видно
        # в processlist, если подключение не закрыто явно
        count = weblib.root_rows(SQL_PROCESSLIST_STAFF, ('staff_101',))[0]['n']
        dblib.check('активация: неудачное подключение закрыто', count == 0,
                    f'открыто подключений staff_101: {count}')
        del exc

    # 13. Статика не обращается к базе (задача 12): даже вошедшему
    # пользователю файл отдаётся без загрузки учётной записи из базы.
    static_app = weblib.make_app(ctx)
    static_client = weblib.client(static_app)
    weblib.login(static_client, ctx, 't_reader1')
    opened = {'n': 0}
    real_shared = db.shared_connection

    def _counting(settings):
        opened['n'] += 1
        return real_shared(settings)

    db.shared_connection = _counting
    try:
        response = static_client.get('/static/style.css')
    finally:
        db.shared_connection = real_shared
    dblib.check('статика: GET /static/style.css — код 200',
                response.status_code == 200,
                f'код {response.status_code}')
    dblib.check('статика: за запрос не открыто подключений к базе',
                opened['n'] == 0, f'открыто подключений: {opened["n"]}')
    shared_left = weblib.root_rows(
        SQL_PROCESSLIST_STAFF, (weblib.SHARED_LOGIN,))[0]['n']
    staff_left = weblib.root_rows(SQL_PROCESSLIST_STAFF, ('staff_101',))[0]['n']
    dblib.check('статика: в processlist нет подключений приложения',
                shared_left == 0 and staff_left == 0,
                f'общих: {shared_left}, сотрудника: {staff_left}')
