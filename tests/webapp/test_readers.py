# Автор: Кошелева Екатерина
# Проверки читателей библиотекаря (задача 8 плана): список с фильтром
# по статусу, создание с логином и без, активация с присвоением билета,
# отклонение, блокировка и разблокировка, редактирование, сброс пароля,
# чужой читатель, страница читателя с активными выдачами и историей.

from __future__ import annotations

from datetime import date

from werkzeug.test import TestResponse

import dblib
import weblib

# SQL-константы проверок: состояние базы читается от root, страницы
# приложения проверяются через клиент t_librarian2 (библиотека 2).
SQL_READER_BY_ID = "SELECT * FROM reader WHERE id = %s"
SQL_READER_BY_NAME = """SELECT id, status, ticket_number, library_id, patronymic
    FROM reader WHERE last_name = %s AND first_name = %s"""
SQL_USER_BY_ID = "SELECT is_blocked FROM app_user WHERE id = %s"
SQL_USER_BY_LOGIN = """SELECT id, role, reader_id, is_blocked
    FROM app_user WHERE login = %s"""
SQL_COUNT_READERS = "SELECT COUNT(*) AS n FROM reader"
SQL_LOG_READER_ACTION = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = 101 AND action = %s AND entity = 'reader'
      AND entity_id = %s"""
SQL_LOG_READER_ADD = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = 101 AND action = 'reader_add' AND entity = 'reader'
      AND entity_id = %s"""
SQL_RETURN_LOAN_1 = "UPDATE loan SET return_date = CURDATE() WHERE id = 1"

# Тексты страниц читателей, которые проверяет задача 8.
TEXT_STATUS_ACTIVE = 'Активен'
TEXT_STATUS_PENDING = 'Ожидает проверки'
TEXT_ALREADY = 'Читатель уже обработан'
TEXT_DUP_LOGIN = 'Запись с таким значением уже существует'
TEXT_LOGIN_FAIL = 'Неверный логин или пароль'
TEXT_PASSWORD_LONG = 'Пароль — не более 128 знаков'
TEXT_USER_BLOCKED = 'Учётная запись заблокирован'
TEXT_READER_BLOCKED = 'Читательский билет заблокирован'

# Данные создания читателей (пункты 3–5 брифа).
FEDOROVA_LAST = 'Фёдорова'
FEDOROVA_FIRST = 'Фёкла'
KUZNETSOVA_LAST = 'Кузнецова'
KUZNETSOVA_FIRST = 'Кира'
KUZNETSOVA_LOGIN = 'kuznetsova'
DUP_LOGIN = 't_reader1'
NEW_PASSWORD = 'новый-пароль-читателя'

# Заголовки таблиц страницы читателя (пункт 12).
ACTIVE_SECTION = 'Активные выдачи'
HISTORY_SECTION = 'История выдач'


def _location(response: TestResponse) -> str:
    """Адрес перенаправления ответа."""
    return response.headers.get('Location', '')


def _has_text(response: TestResponse, text: str) -> bool:
    """Русский текст присутствует в ответе."""
    return text.encode('utf-8') in response.data


def _pos(response: TestResponse, text: str) -> int:
    """Позиция первого вхождения текста в ответ (-1 — текста нет)."""
    return response.data.find(text.encode('utf-8'))


def _pos_after(response: TestResponse, text: str, start: int) -> int:
    """Позиция текста в ответе при поиске от позиции start (-1 — нет)."""
    return response.data.find(text.encode('utf-8'), start)


def run(ctx: dict) -> None:
    """Прогон проверок читателей библиотекаря."""
    app = weblib.make_app(ctx)
    client = weblib.client(app)
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)

    # 1. Список читателей библиотеки 2: свои есть, чужих нет.
    response = client.get('/librarian/readers')
    dblib.check('читатели: страница списка — код 200',
                response.status_code == 200,
                f'код {response.status_code}')
    dblib.check('читатели: есть Иванов и Петров, нет Сидорова и Смирновой',
                _has_text(response, 'Иванов') and _has_text(response, 'Петров')
                and not _has_text(response, 'Сидоров')
                and not _has_text(response, 'Смирнова'),
                'состав списка неверен')
    p_ivanov = _pos(response, 'Иванов')
    p_petrov = _pos(response, 'Петров')
    dblib.check('читатели: Иванов — «Б-0001» и «Активен», '
                'Петров — «Ожидает проверки»',
                0 < p_ivanov < _pos(response, 'Б-0001') < p_petrov
                and 0 < _pos_after(response, TEXT_STATUS_ACTIVE, p_ivanov)
                < p_petrov
                and 0 < _pos_after(response, TEXT_STATUS_PENDING, p_ivanov),
                'статусы или билет в строках неверны')

    # 2. Фильтр по статусу: только ожидающие проверки.
    response = client.get('/librarian/readers?status=pending')
    dblib.check('читатели: фильтр status=pending — только Петров',
                response.status_code == 200
                and _has_text(response, 'Петров')
                and not _has_text(response, 'Иванов'),
                f'код {response.status_code}')

    # 3. Создание без логина: pending, без билета, запись в журнале.
    response = client.post('/librarian/readers/add', data={
        'last_name': FEDOROVA_LAST, 'first_name': FEDOROVA_FIRST,
        'csrf_token': token})
    dblib.check('читатели: создание без логина — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_READER_BY_NAME,
                            (FEDOROVA_LAST, FEDOROVA_FIRST))
    dblib.check('читатели: Фёдорова — библиотека 2, pending, без билета',
                len(rows) == 1 and rows[0]['library_id'] == 2
                and rows[0]['status'] == 'pending'
                and rows[0]['ticket_number'] is None,
                repr(rows))
    fedorova_id = rows[0]['id'] if rows else 0
    log_rows = weblib.root_rows(SQL_LOG_READER_ADD, (fedorova_id,))
    dblib.check('читатели: в журнале reader_add от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))

    # 4. Создание с логином, паролем и флагом «сразу активировать».
    response = client.post('/librarian/readers/add', data={
        'last_name': KUZNETSOVA_LAST, 'first_name': KUZNETSOVA_FIRST,
        'login': KUZNETSOVA_LOGIN, 'password': ctx['app_password'],
        'password_confirm': ctx['app_password'], 'activate': 'on',
        'csrf_token': token})
    dblib.check('читатели: создание с логином и активацией — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_READER_BY_NAME,
                            (KUZNETSOVA_LAST, KUZNETSOVA_FIRST))
    kuznetsova_id = rows[0]['id'] if rows else 0
    dblib.check('читатели: Кузнецова — active, билет «Б-2-<id>»',
                len(rows) == 1 and rows[0]['status'] == 'active'
                and rows[0]['ticket_number'] == f'Б-2-{kuznetsova_id}',
                repr(rows))
    user_rows = weblib.root_rows(SQL_USER_BY_LOGIN, (KUZNETSOVA_LOGIN,))
    dblib.check('читатели: учётная запись kuznetsova — роль reader '
                'с этим читателем',
                len(user_rows) == 1 and user_rows[0]['role'] == 'reader'
                and user_rows[0]['reader_id'] == kuznetsova_id
                and user_rows[0]['is_blocked'] == 0,
                repr(user_rows))
    response = weblib.login(client, ctx, KUZNETSOVA_LOGIN)
    dblib.check('читатели: вход под kuznetsova проходит',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)

    # 5. Создание с занятым логином: откат, читатель не создан.
    # Ожидаемая ошибка: ERROR-запись журнала приглушается (задача 12).
    readers_before = weblib.root_rows(SQL_COUNT_READERS)[0]['n']
    with weblib.quiet(app):
        response = client.post('/librarian/readers/add', data={
            'last_name': 'Повторова', 'first_name': 'Полина',
            'login': DUP_LOGIN, 'password': ctx['app_password'],
            'password_confirm': ctx['app_password'],
            'csrf_token': token}, follow_redirects=True)
    dblib.check('читатели: занятый логин — сообщение, читатель не создан',
                response.status_code == 200
                and _has_text(response, TEXT_DUP_LOGIN)
                and weblib.root_rows(SQL_COUNT_READERS)[0]['n']
                == readers_before,
                f'код {response.status_code}')

    # 6. Одобрение: активация и билет «Б-2-2»; повтор — без изменений.
    response = client.post('/librarian/readers/2/approve',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_READER_BY_ID, (2,))
    dblib.check('читатели: одобрение Петрова — active, билет «Б-2-2»',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['status'] == 'active'
                and rows[0]['ticket_number'] == 'Б-2-2',
                f'код {response.status_code}, {rows!r}')
    response = client.post('/librarian/readers/2/approve',
                           data={'csrf_token': token}, follow_redirects=True)
    rows = weblib.root_rows(SQL_READER_BY_ID, (2,))
    dblib.check('читатели: повторное одобрение — «Читатель уже обработан», '
                'данные не меняются',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY)
                and len(rows) == 1 and rows[0]['status'] == 'active'
                and rows[0]['ticket_number'] == 'Б-2-2',
                f'код {response.status_code}, {rows!r}')

    # 7. Отклонение читателя из пункта 3.
    response = client.post(f'/librarian/readers/{fedorova_id}/reject',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_READER_BY_ID, (fedorova_id,))
    dblib.check('читатели: отклонение Фёдоровой — rejected',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['status'] == 'rejected',
                f'код {response.status_code}, {rows!r}')

    # 8. Блокировка и разблокировка с входом t_reader1.
    response = client.post('/librarian/readers/1/block',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_READER_BY_ID, (1,))
    user_rows = weblib.root_rows(SQL_USER_BY_ID, (105,))
    dblib.check('читатели: блокировка Иванова — blocked и is_blocked = 1',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['status'] == 'blocked'
                and len(user_rows) == 1 and user_rows[0]['is_blocked'] == 1,
                f'код {response.status_code}, {rows!r}, {user_rows!r}')
    response = weblib.login(client, ctx, 't_reader1')
    dblib.check('читатели: вход t_reader1 при блокировке отклонён',
                response.status_code == 200
                and (_has_text(response, TEXT_USER_BLOCKED)
                     or _has_text(response, TEXT_READER_BLOCKED)),
                f'код {response.status_code}')
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)
    response = client.post('/librarian/readers/1/unblock',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_READER_BY_ID, (1,))
    user_rows = weblib.root_rows(SQL_USER_BY_ID, (105,))
    dblib.check('читатели: разблокировка — active и is_blocked = 0',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['status'] == 'active'
                and len(user_rows) == 1 and user_rows[0]['is_blocked'] == 0,
                f'код {response.status_code}, {rows!r}, {user_rows!r}')
    response = weblib.login(client, ctx, 't_reader1')
    dblib.check('читатели: вход t_reader1 после разблокировки проходит',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)

    # 9. Редактирование: отчество «Петрович» сохранено. При ошибке форма
    # показывает введённые значения, данные в базе не меняются.
    response = client.post('/librarian/readers/2/edit', data={
        'last_name': '', 'first_name': 'Введённое',
        'patronymic': 'Введённович', 'csrf_token': token})
    rows = weblib.root_rows(SQL_READER_BY_ID, (2,))
    dblib.check('читатели: ошибка формы — 200 и введённые значения',
                response.status_code == 200
                and _has_text(response, 'Введённое')
                and _has_text(response, 'Введённович')
                and _has_text(response, 'Укажите фамилию'),
                f'код {response.status_code}')
    dblib.check('читатели: ошибка формы — данные читателя не изменились',
                len(rows) == 1 and rows[0]['first_name'] == 'Пётр'
                and rows[0]['patronymic'] is None,
                repr(rows))
    response = client.post('/librarian/readers/2/edit', data={
        'last_name': 'Петров', 'first_name': 'Пётр',
        'patronymic': 'Петрович', 'csrf_token': token})
    rows = weblib.root_rows(SQL_READER_BY_ID, (2,))
    dblib.check('читатели: редактирование — отчество «Петрович» сохранено',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['patronymic'] == 'Петрович',
                f'код {response.status_code}, {rows!r}')

    # 10. Сброс пароля: старый отклонён, новый проходит.
    response = client.post('/librarian/readers/1/password', data={
        'password': NEW_PASSWORD, 'csrf_token': token})
    dblib.check('читатели: сброс пароля — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    log_rows = weblib.root_rows(SQL_LOG_READER_ACTION,
                                ('reader_password', 1))
    dblib.check('читатели: в журнале reader_password от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    response = weblib.login(client, ctx, 't_reader1')
    dblib.check('читатели: вход со старым паролем отклонён',
                response.status_code == 200
                and _has_text(response, TEXT_LOGIN_FAIL),
                f'код {response.status_code}')
    response = client.post('/login', data={
        'login': 't_reader1', 'password': NEW_PASSWORD,
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('читатели: вход с новым паролем проходит',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)

    # 10бис. Сброс пароля длиннее 128 знаков отклоняется (B7 внешнего
    # ревью): серверная проверка, maxlength формы — не защита.
    response = client.post('/librarian/readers/1/password', data={
        'password': 'д' * 129, 'csrf_token': token})
    follow = client.get(_location(response))
    dblib.check('читатели: сброс пароля из 129 знаков — отклонён, сообщение',
                response.status_code == 302
                and _has_text(follow, TEXT_PASSWORD_LONG),
                f'код {response.status_code}')
    response = client.post('/login', data={
        'login': 't_reader1', 'password': NEW_PASSWORD,
        'csrf_token': weblib.csrf_token(client)})
    dblib.check('читатели: после отклонённого сброса прежний пароль действует',
                response.status_code == 302
                and _location(response).endswith('/my/loans'),
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)

    # 11. Чужой читатель: действия и страница — 404, статус не меняется.
    response = client.post('/librarian/readers/3/approve',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_READER_BY_ID, (3,))
    dblib.check('читатели: чужой читатель — approve даёт 404, статус тот же',
                response.status_code == 404
                and len(rows) == 1 and rows[0]['status'] == 'active'
                and rows[0]['ticket_number'] == 'Б-0003',
                f'код {response.status_code}, {rows!r}')
    response = client.get('/librarian/readers/3')
    dblib.check('читатели: страница чужого читателя — 404',
                response.status_code == 404,
                f'код {response.status_code}')

    # 12. Страница читателя: активные выдачи, затем история с датой возврата.
    response = client.get('/librarian/readers/1')
    dblib.check('читатели: страница Иванова — «Ревизор» и '
                '«Преступление и наказание» в активных выдачах',
                response.status_code == 200
                and _has_text(response, ACTIVE_SECTION)
                and _has_text(response, 'Ревизор')
                and _has_text(response, 'Преступление и наказание'),
                f'код {response.status_code}')
    weblib.root_exec(SQL_RETURN_LOAN_1)
    response = client.get('/librarian/readers/1')
    today_text = 'Возвращена ' + date.today().strftime('%d.%m.%Y')
    dblib.check('читатели: после возврата выдача 1 — в истории с датой возврата',
                response.status_code == 200
                and _has_text(response, today_text),
                f'код {response.status_code}')
    dblib.check('читатели: «Преступление и наказание» активна, '
                '«Ревизор» в истории',
                0 < _pos(response, 'Преступление и наказание')
                < _pos(response, HISTORY_SECTION) < _pos(response, 'Ревизор'),
                'разделение активных выдач и истории неверно')
