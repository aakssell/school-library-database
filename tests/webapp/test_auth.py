# Автор: Кошелева Екатерина
# Проверки входа, регистрации и прав доступа (задача 4 плана).

from __future__ import annotations

import logging
import time

from cryptography.fernet import Fernet
from flask import Blueprint, Flask
from werkzeug.test import TestResponse

import dblib
import weblib
from webapp import auth as auth_module
from webapp.auth import role_required

SQL_SET_READER_STATUS = "UPDATE reader SET status = %s WHERE id = %s"
SQL_SET_APP_USER_BLOCKED = "UPDATE app_user SET is_blocked = %s WHERE id = %s"
SQL_SET_MYSQL_PWD_ENC = "UPDATE app_user SET mysql_pwd_enc = %s WHERE id = %s"
SQL_NEW_READER = """SELECT id, status, ticket_number, library_id
    FROM reader WHERE last_name = %s AND first_name = %s"""
SQL_NEW_APP_USER = """SELECT id, role, reader_id, is_blocked
    FROM app_user WHERE login = %s"""
SQL_COUNT_READERS = "SELECT COUNT(*) AS n FROM reader"
SQL_COUNT_APP_USERS = "SELECT COUNT(*) AS n FROM app_user"

# Данные регистрации из пункта 12 брифа (библиотека 3, логин newreader).
NEW_LOGIN = 'newreader'
NEW_LAST_NAME = 'Новичкова'
NEW_FIRST_NAME = 'Нина'

# Сообщения интерфейса, которые проверяют пункты брифа.
TEXT_LOGIN_FAIL = 'Неверный логин или пароль'
TEXT_READER_BLOCKED = 'Читательский билет заблокирован'
TEXT_READER_REJECTED = 'Читательский билет отклонён'
TEXT_USER_BLOCKED = 'Учётная запись заблокирована'
TEXT_DB_UNAVAILABLE = 'Учётная запись базы данных недоступна'
TEXT_LOGIN_TAKEN = 'Такой логин уже занят'
TEXT_LOGIN_TOO_LONG = 'Логин — не более 50 знаков'
TEXT_PASSWORD_TOO_LONG = 'Пароль — не более 128 знаков'
TEXT_INTERNAL_ERROR = 'Внутренняя ошибка сервера'
TEXT_TOO_MANY_ATTEMPTS = 'Слишком много попыток'
TEXT_TOO_LARGE = 'Слишком большие данные'


def _probe(app: Flask) -> None:
    """Временные маршруты проверки прав; настоящие появятся в задачах 5–11."""
    probe = Blueprint('probe', __name__)

    @probe.route('/my/loans')
    @role_required('reader')
    def my_loans() -> str:
        """Заглушка личного кабинета читателя."""
        return 'Мои выдачи'

    @probe.route('/librarian/copies')
    @role_required('librarian')
    def librarian_copies() -> str:
        """Заглушка фонда библиотекаря."""
        return 'Фонд библиотеки'

    @probe.route('/admin')
    @role_required('main_admin')
    def admin_index() -> str:
        """Заглушка панели главного администратора."""
        return 'Панель администратора'

    # Маршрут-заглушка неперехваченного исключения (страница 500, задача 12).
    # PROPAGATE_EXCEPTIONS выключен: TESTING его включает, а проверке нужна
    # страница ошибки, а не поднятая ошибка.
    app.config['PROPAGATE_EXCEPTIONS'] = False

    @probe.route('/boom')
    def boom_view() -> str:
        """Заглушка: неперехваченное исключение (только в проверке)."""
        raise RuntimeError('проверка страницы 500')

    app.register_blueprint(probe)


def _location(response: TestResponse) -> str:
    """Адрес перенаправления ответа."""
    return response.headers.get('Location', '')


def _has_text(response: TestResponse, text: str) -> bool:
    """Русский текст присутствует в ответе."""
    return text.encode('utf-8') in response.data


def _rows_count(sql: str) -> int:
    """Число строк таблицы по данным root."""
    return weblib.root_rows(sql)[0]['n']


def run(ctx: dict) -> None:
    """Прогон проверок входа, регистрации и прав доступа."""
    app = weblib.make_app(ctx)
    _probe(app)
    client = weblib.client(app)

    # 1. GET /login — 200, есть поле логина
    response = client.get('/login')
    dblib.check('вход: страница входа с полем логина',
                response.status_code == 200
                and b'name="login"' in response.data,
                f'код {response.status_code}')
    dblib.check('вход: на странице автор — Кошелева Екатерина',
                _has_text(response, 'Кошелева Екатерина'))

    # 2. POST /login с неверным паролем — отказ без uid
    token = weblib.csrf_token(client)
    response = client.post('/login', data={
        'login': 't_reader1', 'password': 'неверный-пароль',
        'csrf_token': token})
    dblib.check('вход: неверный пароль — 200 и одна фраза отказа',
                response.status_code == 200
                and _has_text(response, TEXT_LOGIN_FAIL),
                f'код {response.status_code}')
    with client.session_transaction() as sess:
        dblib.check('вход: неверный пароль — uid в сессии нет',
                    'uid' not in sess, repr(sess))

    # 2бис. Неудачный вход очищает прежнюю сессию (задача 12).
    response = weblib.login(client, ctx, 't_reader1')
    dblib.check('вход: перед проверкой сессии — вход t_reader1',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')
    response = client.get('/my/loans')
    dblib.check('вход: до неудачной попытки /my/loans открыт',
                response.status_code == 200
                and _has_text(response, 'Мои выдачи'),
                f'код {response.status_code}')
    response = client.post('/login', data={
        'login': 't_reader1', 'password': 'неверный-пароль',
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('вход: неудачная попытка — фраза отказа',
                response.status_code == 200
                and _has_text(response, TEXT_LOGIN_FAIL),
                f'код {response.status_code}')
    response = client.get('/my/loans')
    dblib.check('вход: после неудачной попытки /my/loans закрыт',
                response.status_code == 302
                and _location(response).endswith('/login'),
                f'код {response.status_code}, адрес {_location(response)}')
    with client.session_transaction() as sess:
        dblib.check('вход: после неудачной попытки uid в сессии нет',
                    'uid' not in sess, repr(sess))

    # 3. Вход t_reader1 (активный читатель) — /my/loans, uid = 105
    response = weblib.login(client, ctx, 't_reader1')
    dblib.check('вход t_reader1: перенаправление на /my/loans',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')
    with client.session_transaction() as sess:
        dblib.check('вход t_reader1: session uid = 105',
                    sess.get('uid') == 105, repr(sess))

    # 4. Вход t_reader2 (ожидает проверки) — /my/loans, uid = 106
    response = weblib.login(client, ctx, 't_reader2')
    dblib.check('вход t_reader2 (ожидает проверки): на /my/loans',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')
    with client.session_transaction() as sess:
        dblib.check('вход t_reader2: session uid = 106',
                    sess.get('uid') == 106, repr(sess))

    # 5. Статусы билета blocked и rejected закрывают вход
    weblib.root_exec(SQL_SET_READER_STATUS, ('blocked', 3))
    response = weblib.login(client, ctx, 't_reader3')
    dblib.check('вход t_reader3: билет заблокирован — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_READER_BLOCKED),
                f'код {response.status_code}')
    weblib.root_exec(SQL_SET_READER_STATUS, ('rejected', 4))
    response = weblib.login(client, ctx, 't_reader4')
    dblib.check('вход t_reader4: билет отклонён — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_READER_REJECTED),
                f'код {response.status_code}')
    weblib.root_exec(SQL_SET_READER_STATUS, ('active', 3))
    weblib.root_exec(SQL_SET_READER_STATUS, ('active', 4))

    # 6. app_user.is_blocked закрывает вход любой роли
    weblib.root_exec(SQL_SET_APP_USER_BLOCKED, (1, 105))
    response = weblib.login(client, ctx, 't_reader1')
    dblib.check('вход: заблокированная учётная запись — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_USER_BLOCKED),
                f'код {response.status_code}')
    weblib.root_exec(SQL_SET_APP_USER_BLOCKED, (0, 105))

    # 6бис. Блокировка во время активной сессии закрывает её сразу
    # (B1 внешнего ревью): сессия не живёт дальше блокировки.
    weblib.login(client, ctx, 't_reader1')
    weblib.root_exec(SQL_SET_APP_USER_BLOCKED, (1, 105))
    response = client.get('/my/loans')
    dblib.check('сессия: блокировка учётной записи закрывает открытую сессию',
                response.status_code == 302
                and _location(response).endswith('/login'),
                f'код {response.status_code}, адрес {_location(response)}')
    with client.session_transaction() as sess:
        dblib.check('сессия: после блокировки uid в сессии нет',
                    'uid' not in sess, repr(sess))
    weblib.root_exec(SQL_SET_APP_USER_BLOCKED, (0, 105))

    # 6тер. Блокировка билета во время активной сессии — то же самое.
    weblib.login(client, ctx, 't_reader1')
    weblib.root_exec(SQL_SET_READER_STATUS, ('blocked', 1))
    response = client.get('/my/loans')
    dblib.check('сессия: блокировка билета закрывает открытую сессию',
                response.status_code == 302
                and _location(response).endswith('/login'),
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.root_exec(SQL_SET_READER_STATUS, ('active', 1))

    # 6кварт. Блокировка учётной записи сотрудника закрывает его сессию.
    weblib.login(client, ctx, 't_librarian2')
    weblib.root_exec(SQL_SET_APP_USER_BLOCKED, (1, 101))
    response = client.get('/librarian/copies')
    dblib.check('сессия: блокировка сотрудника закрывает открытую сессию',
                response.status_code == 302
                and _location(response).endswith('/login'),
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.root_exec(SQL_SET_APP_USER_BLOCKED, (0, 101))

    # 7. Вход сотрудников — на домашние страницы ролей
    response = weblib.login(client, ctx, 't_librarian2')
    dblib.check('вход t_librarian2: перенаправление на /librarian/copies',
                response.status_code == 302
                and _location(response).endswith('/librarian/copies'),
                f'код {response.status_code}, адрес {_location(response)}')
    with client.session_transaction() as sess:
        dblib.check('вход t_librarian2: session uid = 101',
                    sess.get('uid') == 101, repr(sess))
    response = weblib.login(client, ctx, 't_admin')
    dblib.check('вход t_admin: перенаправление на /admin',
                response.status_code == 302
                and _location(response).endswith('/admin'),
                f'код {response.status_code}, адрес {_location(response)}')
    with client.session_transaction() as sess:
        dblib.check('вход t_admin: session uid = 102',
                    sess.get('uid') == 102, repr(sess))

    # 8. Нет учётной записи MySQL — сообщение, не трассировка
    # Ожидаемая ошибка: ERROR-запись журнала приглушается (задача 12).
    dblib.drop_test_account('staff_103')
    with weblib.quiet(app):
        response = weblib.login(client, ctx, 't_librarian1')
    dblib.check('вход t_librarian1: без учётной записи MySQL — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_DB_UNAVAILABLE),
                f'код {response.status_code}')
    dblib.check('вход t_librarian1: без учётной записи MySQL — без трассировки',
                b'Traceback' not in response.data)
    # Восстановление: новый пароль — в строку 103 и в cfg стенда
    password = dblib.create_test_account('staff_103', 'r_librarian')
    fernet = Fernet(ctx['staff_key'])
    weblib.root_exec(SQL_SET_MYSQL_PWD_ENC,
                     (fernet.encrypt(password.encode('utf-8')), 103))
    ctx['staff_passwords'][103] = password
    response = weblib.login(client, ctx, 't_librarian1')
    dblib.check('вход t_librarian1: после пересоздания записи вход проходит',
                response.status_code == 302
                and _location(response).endswith('/librarian/copies'),
                f'код {response.status_code}, адрес {_location(response)}')

    # 9. POST без CSRF-токена и с чужим токеном — 400
    response = client.post('/login', data={
        'login': 't_reader1', 'password': ctx['app_password']})
    dblib.check('CSRF: POST /login без токена — 400',
                response.status_code == 400, f'код {response.status_code}')
    response = client.post('/login', data={
        'login': 't_reader1', 'password': ctx['app_password'],
        'csrf_token': 'чужой-токен'})
    dblib.check('CSRF: POST /login с чужим токеном — 400 и русская страница',
                response.status_code == 400
                and _has_text(response, 'Неверный запрос'),
                f'код {response.status_code}')

    # 10. POST /logout — перенаправление на /catalog, uid в сессии нет
    weblib.login(client, ctx, 't_reader1')
    token = weblib.csrf_token(client)
    response = client.post('/logout', data={'csrf_token': token})
    dblib.check('выход: перенаправление на /catalog',
                response.status_code == 302
                and _location(response).endswith('/catalog'),
                f'код {response.status_code}, адрес {_location(response)}')
    with client.session_transaction() as sess:
        dblib.check('выход: uid в сессии нет', 'uid' not in sess, repr(sess))

    # 11. Права: аноним — на вход; чужая роль — 403
    response = client.get('/librarian/copies')
    dblib.check('права: аноним на /librarian/copies — на /login',
                response.status_code == 302
                and _location(response).endswith('/login'),
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.login(client, ctx, 't_reader1')
    response = client.get('/librarian/copies')
    dblib.check('права: читатель на /librarian/copies — 403',
                response.status_code == 403
                and _has_text(response, 'Доступ запрещён'),
                f'код {response.status_code}')
    response = client.get('/admin')
    dblib.check('права: читатель на /admin — 403',
                response.status_code == 403, f'код {response.status_code}')
    weblib.login(client, ctx, 't_librarian2')
    response = client.get('/admin')
    dblib.check('права: библиотекарь на /admin — 403',
                response.status_code == 403, f'код {response.status_code}')
    weblib.login(client, ctx, 't_admin')
    response = client.get('/my/loans')
    dblib.check('права: администратор на /my/loans — 403',
                response.status_code == 403, f'код {response.status_code}')

    # Страница 404 — тоже русская
    response = client.get('/несуществующая-страница')
    dblib.check('страница ошибок: 404 с русским текстом',
                response.status_code == 404
                and _has_text(response, 'Страница не найдена'),
                f'код {response.status_code}')

    # 11бис. Неперехваченное исключение — русская страница 500 (задача 12).
    # Ожидаемая ошибка: ERROR-записи журнала собираются обработчиком
    # и не печатаются в вывод прогона.
    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        """Собиратель записей журнала приложения (в вывод не печатает)."""

        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    capture = _Capture()
    app.logger.addHandler(capture)
    try:
        with weblib.quiet(app):
            response = client.get('/boom')
    finally:
        app.logger.removeHandler(capture)
    dblib.check('страница ошибок: 500 с текстом «Внутренняя ошибка сервера»',
                response.status_code == 500
                and _has_text(response, TEXT_INTERNAL_ERROR)
                and b'Traceback' not in response.data,
                f'код {response.status_code}')
    dblib.check('страница ошибок: исключение записано в журнал приложения',
                any(record.levelno >= logging.ERROR for record in records),
                'записей уровня ERROR нет')

    # 12. Регистрация читателя
    readers_before = _rows_count(SQL_COUNT_READERS)
    users_before = _rows_count(SQL_COUNT_APP_USERS)
    token = weblib.csrf_token(client)
    response = client.post('/register', data={
        'last_name': NEW_LAST_NAME, 'first_name': NEW_FIRST_NAME,
        'library_id': '3', 'login': NEW_LOGIN,
        'password': ctx['app_password'],
        'password_confirm': ctx['app_password'],
        'csrf_token': token})
    dblib.check('регистрация: перенаправление на /login',
                response.status_code == 302
                and _location(response).endswith('/login'),
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_NEW_READER, (NEW_LAST_NAME, NEW_FIRST_NAME))
    dblib.check('регистрация: читатель pending без билета, библиотека 3',
                len(rows) == 1 and rows[0]['status'] == 'pending'
                and rows[0]['ticket_number'] is None
                and rows[0]['library_id'] == 3,
                repr(rows))
    user_rows = weblib.root_rows(SQL_NEW_APP_USER, (NEW_LOGIN,))
    dblib.check('регистрация: app_user с ролью reader и reader_id',
                len(user_rows) == 1 and user_rows[0]['role'] == 'reader'
                and rows and user_rows[0]['reader_id'] == rows[0]['id'],
                repr(user_rows))
    response = weblib.login(client, ctx, NEW_LOGIN)
    dblib.check('регистрация: вход под newreader проходит',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')

    # 13. Регистрация с занятым логином — сообщение, новых строк нет
    response = client.post('/register', data={
        'last_name': 'Повторова', 'first_name': 'Полина',
        'library_id': '3', 'login': 't_reader1',
        'password': ctx['app_password'],
        'password_confirm': ctx['app_password'],
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('регистрация: занятый логин — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_LOGIN_TAKEN),
                f'код {response.status_code}')
    dblib.check('регистрация: занятый логин — новых строк нет',
                _rows_count(SQL_COUNT_READERS) == readers_before + 1
                and _rows_count(SQL_COUNT_APP_USERS) == users_before + 1,
                'появились лишние строки')

    # 14. Регистрация с ошибками в форме — сообщения, новых строк нет
    response = client.post('/register', data={
        'first_name': 'Безфамильев', 'login': 'shorty_ok',
        'password': 'short', 'password_confirm': 'short',
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('регистрация: ошибки формы — 200 и все сообщения',
                response.status_code == 200
                and _has_text(response, 'Укажите фамилию')
                and _has_text(response, 'Пароль — не менее 8 знаков')
                and _has_text(response, 'Выберите библиотеку'),
                f'код {response.status_code}')
    dblib.check('регистрация: ошибки формы — новых строк нет',
                _rows_count(SQL_COUNT_READERS) == readers_before + 1
                and _rows_count(SQL_COUNT_APP_USERS) == users_before + 1,
                'появились лишние строки')

    # 15. Серверная проверка длины логина и пароля (задача 12).
    response = client.post('/register', data={
        'last_name': 'Длиннова', 'first_name': 'Дарья',
        'library_id': '3', 'login': 'longpwd',
        'password': 'д' * 129, 'password_confirm': 'д' * 129,
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('регистрация: пароль из 129 знаков — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_PASSWORD_TOO_LONG),
                f'код {response.status_code}')
    dblib.check('регистрация: пароль из 129 знаков — новых строк нет',
                _rows_count(SQL_COUNT_READERS) == readers_before + 1
                and _rows_count(SQL_COUNT_APP_USERS) == users_before + 1,
                'появились лишние строки')
    response = client.post('/register', data={
        'last_name': 'Длиннова', 'first_name': 'Дарья',
        'library_id': '3', 'login': 'л' * 51,
        'password': ctx['app_password'],
        'password_confirm': ctx['app_password'],
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('регистрация: логин из 51 знака — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_LOGIN_TOO_LONG),
                f'код {response.status_code}')

    # 16. Вход с паролем длиннее 128 — общая фраза отказа (задача 12).
    response = client.post('/login', data={
        'login': 't_reader1', 'password': 'п' * 129,
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('вход: пароль из 129 знаков — 200 и фраза отказа',
                response.status_code == 200
                and _has_text(response, TEXT_LOGIN_FAIL),
                f'код {response.status_code}')

    # 17. Ограничение частоты входа (R1 внешнего ревью): порог неудачных
    # попыток одного логина с одного адреса — вход временно закрыт.
    flood_login = 'несуществующий-логин-проверки'
    for _ in range(auth_module._LOGIN_FAIL_LIMIT):
        client.post('/login', data={
            'login': flood_login, 'password': 'неверный-пароль',
            'csrf_token': weblib.csrf_token(client)})
    response = client.post('/login', data={
        'login': flood_login, 'password': 'неверный-пароль',
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('вход: попытка за порогом — 429 с русским текстом',
                response.status_code == 429
                and _has_text(response, TEXT_TOO_MANY_ATTEMPTS),
                f'код {response.status_code}')
    # Счётчик парный «логин — адрес»: соседний логин не задет.
    response = weblib.login(client, ctx, 't_reader1')
    dblib.check('вход: соседний логин не задет ограничением частоты',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')

    # 18. Ограничение частоты регистрации (R1): счётчик заполнен напрямую —
    # двадцать реальных запросов не нужны; проверяется срабатывание и сброс.
    auth_module._REGISTER_ATTEMPTS['127.0.0.1'] = (
        [time.monotonic()] * auth_module._REGISTER_LIMIT)
    response = client.post('/register', data={
        'last_name': 'Частикова', 'first_name': 'Ксения',
        'library_id': '3', 'login': 'rate_probe_login',
        'password': ctx['app_password'],
        'password_confirm': ctx['app_password'],
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('регистрация: попытка за порогом — 429, новых строк нет',
                response.status_code == 429
                and _has_text(response, TEXT_TOO_MANY_ATTEMPTS)
                and _rows_count(SQL_COUNT_APP_USERS) == users_before + 1,
                f'код {response.status_code}')
    auth_module._REGISTER_ATTEMPTS.clear()
    response = client.get('/register')
    dblib.check('регистрация: после сброса счётчика форма снова открыта',
                response.status_code == 200,
                f'код {response.status_code}')

    # 19. Заголовки безопасности (R2 внешнего ревью) на обычной странице.
    response = client.get('/login')
    headers = response.headers
    dblib.check('безопасность: X-Content-Type-Options, X-Frame-Options, '
                'Referrer-Policy и CSP присутствуют',
                headers.get('X-Content-Type-Options') == 'nosniff'
                and headers.get('X-Frame-Options') == 'DENY'
                and headers.get('Referrer-Policy') == 'same-origin'
                and headers.get('Content-Security-Policy')
                == "default-src 'self'",
                repr({name: headers.get(name) for name in (
                    'X-Content-Type-Options', 'X-Frame-Options',
                    'Referrer-Policy', 'Content-Security-Policy')}))

    # 20. Слишком большой запрос — 413 с русским текстом (R2).
    response = client.post('/login', data={
        'login': 't_reader1', 'password': 'п' * (2 * 1024 * 1024 + 1),
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('безопасность: запрос больше 2 МБ — 413 с русским текстом',
                response.status_code == 413
                and _has_text(response, TEXT_TOO_LARGE),
                f'код {response.status_code}')
