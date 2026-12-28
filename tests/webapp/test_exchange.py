# Автор: Кошелева Екатерина
# Проверки заявок, передач и журналов библиотекаря (задача 10 плана):
# подача заявки с проверками приложения и базы, список заявок со
# статусами, входящие и исходящие передачи, подтверждение возврата
# владельцем, журнал уведомлений читателей, журнал действий.

from __future__ import annotations

from datetime import date, timedelta

from werkzeug.test import TestResponse

import dblib
import weblib
import webapp.db as db

# SQL-константы проверок: состояние базы читается и меняется от root,
# страницы приложения проверяются через клиентов t_librarian2/1/3
# (библиотеки 2/1/3); v_copy_for_issue — от учётных записей staff_103/104.
SQL_REQUESTS_LIB2 = """SELECT id, book_id, quantity, date_until, status,
    created_by_app_user_id, created_at FROM request
    WHERE requester_library_id = 2 ORDER BY id"""
SQL_COUNT_REQUESTS_BOOK6 = "SELECT COUNT(*) AS n FROM request WHERE book_id = 6"
SQL_LOG_ACTION = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = %s AND action = %s AND entity = %s
      AND entity_id = %s"""
SQL_REQUEST_UNTIL = "SELECT date_until FROM request WHERE id = %s"
SQL_REQUEST_APPROVE = "UPDATE request SET status = 'approved' WHERE id = %s"
SQL_TRANSFERS_BY_REQUEST = "SELECT id FROM transfer WHERE request_id = %s"
SQL_INSERT_TRANSFER_2 = """INSERT INTO transfer (request_id, copy_id,
    date_from, date_until) VALUES (%s, 3, CURDATE(), %s)"""
SQL_CLOSE_TRANSFER = "UPDATE transfer SET returned_at = CURDATE() WHERE id = %s"
SQL_INSERT_REQUEST_REJECTED = """INSERT INTO request (requester_library_id,
    book_id, quantity, date_until, status, created_by_app_user_id, created_at)
    VALUES (2, 1, 1, '2027-03-01', 'rejected', 101, CURDATE())"""
SQL_TRANSFER_BY_ID = """SELECT returned_at, returned_by_app_user_id
    FROM transfer WHERE id = %s"""
SQL_COUNT_COPY_FOR_ISSUE = "SELECT COUNT(*) AS n FROM v_copy_for_issue WHERE id = %s"
SQL_USER_BY_ID = """SELECT id, login, mysql_pwd_enc, role, library_id
    FROM v_app_user_login WHERE id = %s"""

# Тексты страниц заявок, передач и журналов, которые проверяет задача 10.
TEXT_TOO_MANY = 'Запрошено больше экземпляров, чем свободно во всех библиотеках'
TEXT_DATE_IN_PAST = 'Срок пользования должен быть позже сегодняшней даты'
TEXT_QUANTITY_ZERO = 'Количество должно быть больше нуля'
STATUS_PENDING = 'На рассмотрении'
STATUS_APPROVED = 'Одобрена'
STATUS_RETURNED = 'Возвращена'
STATUS_REJECTED = 'Отклонена'
TEXT_ON_HANDS = 'На руках у принимающей библиотеки'
BUTTON_CONFIRM = 'Подтвердить возврат'
TEXT_CONFIRM_NOTE = 'Возврат переданного экземпляра подтверждает библиотека-владелец.'
TEXT_NO_INCOMING = 'Входящих передач нет'
TEXT_TRANSFER_CLOSED = 'Передача уже закрыта'

# Срок заявки «сегодня + 30 дней»; уведомления — запуск за 10.01.2027.
UNTIL_DAYS = timedelta(days=30)
RUN_DAY = '2027-01-10'
TRANSFER_1_UNTIL = '01.02.2027'


def _location(response: TestResponse) -> str:
    """Адрес перенаправления ответа."""
    return response.headers.get('Location', '')


def _has_text(response: TestResponse, text: str) -> bool:
    """Русский текст присутствует в ответ."""
    return text.encode('utf-8') in response.data


def _row(response: TestResponse, text: str) -> bytes | None:
    """Строка таблицы с текстом text (или None, если её нет)."""
    marker = text.encode('utf-8')
    for chunk in response.data.split(b'</tr>'):
        if marker in chunk:
            return chunk
    return None


def _request_data(token: str, book_id: int, quantity: int,
                  until: date) -> dict:
    """Данные POST /librarian/requests/add."""
    return {'book_id': str(book_id), 'quantity': str(quantity),
            'date_until': until.isoformat(), 'csrf_token': token}


def _issue_count(ctx: dict, app_user_id: int, copy_id: int) -> int:
    """Число строк v_copy_for_issue от учётной записи staff_<id>."""
    shared = db.shared_connection(ctx['settings'])
    try:
        user = db.fetch_one(shared, SQL_USER_BY_ID, (app_user_id,))
    finally:
        shared.close()
    conn = db.staff_connection(ctx['settings'], user)
    try:
        row = db.fetch_one(conn, SQL_COUNT_COPY_FOR_ISSUE, (copy_id,))
        return row['n'] if row else 0
    finally:
        conn.close()


def run(ctx: dict) -> None:
    """Прогон проверок заявок, передач и журналов библиотекаря."""
    app = weblib.make_app(ctx)
    client = weblib.client(app)
    today = date.today()

    # 1. Подача заявки: книга 1, количество 2, «сегодня + 30 дней».
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)
    response = client.post('/librarian/requests/add', data=_request_data(
        token, 1, 2, today + UNTIL_DAYS))
    dblib.check('заявки: подача — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_REQUESTS_LIB2)
    dblib.check('заявки: root видит заявку библиотеки 2 — pending, '
                'пользователь 101, количество 2, срок «сегодня + 30»',
                len(rows) == 1 and rows[0]['status'] == 'pending'
                and rows[0]['created_by_app_user_id'] == 101
                and rows[0]['book_id'] == 1 and rows[0]['quantity'] == 2
                and rows[0]['date_until'] == today + UNTIL_DAYS
                and rows[0]['created_at'] == today,
                repr(rows))
    request2_id = rows[0]['id'] if rows else 0
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        101, 'request_add', 'request', request2_id))
    dblib.check('заявки: в журнале request_add от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))

    # 2. Количество 10 по книге 6 (экземпляров нет) — отказ триггера.
    # Ожидаемая ошибка: ERROR-запись журнала приглушается (задача 12).
    with weblib.quiet(app):
        response = client.post('/librarian/requests/add', data=_request_data(
            token, 6, 10, today + UNTIL_DAYS), follow_redirects=True)
    dblib.check('заявки: 10 экземпляров книги 6 — «Запрошено больше '
                'экземпляров, чем свободно во всех библиотеках»',
                response.status_code == 200
                and _has_text(response, TEXT_TOO_MANY),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_COUNT_REQUESTS_BOOK6)
    dblib.check('заявки: заявки по книге 6 в базе нет',
                len(rows) == 1 and rows[0]['n'] == 0,
                repr(rows))

    # 3. Проверки формы: прошедший срок и нулевое количество.
    response = client.post('/librarian/requests/add', data=_request_data(
        token, 1, 2, today - timedelta(days=1)), follow_redirects=True)
    dblib.check('заявки: срок «сегодня − 1 день» — «Срок пользования '
                'должен быть позже сегодняшней даты»',
                response.status_code == 200
                and _has_text(response, TEXT_DATE_IN_PAST),
                f'код {response.status_code}')
    response = client.post('/librarian/requests/add', data=_request_data(
        token, 1, 0, today + UNTIL_DAYS), follow_redirects=True)
    dblib.check('заявки: количество 0 — «Количество должно быть больше нуля»',
                response.status_code == 200
                and _has_text(response, TEXT_QUANTITY_ZERO),
                f'код {response.status_code}')

    # 4. Список заявок: название, количество, статус «На рассмотрении».
    response = client.get('/librarian/requests')
    row_onegin = _row(response, 'Евгений Онегин')
    dblib.check('заявки: список — строка «Евгений Онегин» с количеством 2 '
                'и статусом «На рассмотрении»',
                response.status_code == 200
                and row_onegin is not None
                and b'<td>2</td>' in row_onegin
                and STATUS_PENDING.encode('utf-8') in row_onegin,
                f'код {response.status_code}')
    dblib.check('заявки: нет статусов чужой заявки библиотеки 3',
                not _has_text(response, STATUS_APPROVED)
                and not _has_text(response, STATUS_RETURNED),
                'в списке чужая заявка')

    # 4бис. Пометка о возврате видна и без входящих передач (задача 12):
    # у библиотеки 2 входящих передач нет.
    response = client.get('/librarian/transfers')
    dblib.check('передачи: пометка «возврат подтверждает владелец» видна '
                'и без входящих',
                response.status_code == 200
                and _has_text(response, TEXT_CONFIRM_NOTE)
                and _has_text(response, TEXT_NO_INCOMING),
                f'код {response.status_code}')

    # 5. Статусы «Одобрена», «Возвращена», «Отклонена» (данные меняет root).
    weblib.root_exec(SQL_REQUEST_APPROVE, (request2_id,))
    until_rows = weblib.root_rows(SQL_REQUEST_UNTIL, (request2_id,))
    until = until_rows[0]['date_until'] if until_rows else today
    weblib.root_exec(SQL_INSERT_TRANSFER_2, (request2_id, until))
    response = client.get('/librarian/requests')
    dblib.check('заявки: одобренная с открытой передачей — «Одобрена»',
                response.status_code == 200
                and _has_text(response, STATUS_APPROVED)
                and not _has_text(response, STATUS_RETURNED),
                f'код {response.status_code}')
    transfer2_rows = weblib.root_rows(SQL_TRANSFERS_BY_REQUEST,
                                      (request2_id,))
    transfer2_id = transfer2_rows[0]['id'] if transfer2_rows else 0
    weblib.root_exec(SQL_CLOSE_TRANSFER, (transfer2_id,))
    response = client.get('/librarian/requests')
    dblib.check('заявки: закрытие всех передач — «Возвращена»',
                response.status_code == 200
                and _has_text(response, STATUS_RETURNED)
                and not _has_text(response, STATUS_APPROVED),
                f'код {response.status_code}')
    weblib.root_exec(SQL_INSERT_REQUEST_REJECTED)
    response = client.get('/librarian/requests')
    dblib.check('заявки: отклонённая заявка — «Отклонена»',
                response.status_code == 200
                and _has_text(response, STATUS_REJECTED),
                f'код {response.status_code}')

    # 6. Входящие передачи: t_librarian3 видит экземпляр 4.
    weblib.login(client, ctx, 't_librarian3')
    response = client.get('/librarian/transfers')
    dblib.check('передачи: t_librarian3 видит «Ревизор», «ЦФ-2», '
                '«Центральный фонд»',
                response.status_code == 200
                and _has_text(response, 'Ревизор')
                and _has_text(response, 'ЦФ-2')
                and _has_text(response, 'Центральный фонд'),
                f'код {response.status_code}')
    dblib.check('передачи: у t_librarian3 нет кнопки подтверждения возврата',
                not _has_text(response, BUTTON_CONFIRM),
                'принимающей стороне доступно подтверждение')

    # 7. Принимающая сторона не подтверждает возврат: 404, передача открыта.
    token = weblib.csrf_token(client)
    response = client.post('/librarian/transfers/1/return',
                           data={'csrf_token': token})
    dblib.check('передачи: подтверждение от принимающей стороны — 404',
                response.status_code == 404,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_TRANSFER_BY_ID, (1,))
    dblib.check('передачи: передача 1 осталась открытой',
                len(rows) == 1 and rows[0]['returned_at'] is None,
                repr(rows))

    # 8. Исходящие передачи: t_librarian1 подтверждает возврат.
    weblib.login(client, ctx, 't_librarian1')
    response = client.get('/librarian/transfers')
    dblib.check('передачи: t_librarian1 видит «Ревизор», «Школьная '
                'библиотека № 2», до 01.02.2027, кнопку возврата',
                response.status_code == 200
                and _has_text(response, 'Ревизор')
                and _has_text(response, 'Школьная библиотека № 2')
                and _has_text(response, TRANSFER_1_UNTIL)
                and _has_text(response, TEXT_ON_HANDS)
                and _has_text(response, BUTTON_CONFIRM),
                f'код {response.status_code}')
    token = weblib.csrf_token(client)
    response = client.post('/librarian/transfers/1/return',
                           data={'csrf_token': token})
    dblib.check('передачи: подтверждение возврата — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_TRANSFER_BY_ID, (1,))
    dblib.check('передачи: root видит returned_at = CURDATE(), '
                'пользователь 103',
                len(rows) == 1 and rows[0]['returned_at'] == today
                and rows[0]['returned_by_app_user_id'] == 103,
                repr(rows))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        103, 'transfer_return', 'transfer', 1))
    dblib.check('передачи: в журнале transfer_return от пользователя 103',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    # Повторное подтверждение закрытой передачи — сообщение, не 404.
    response = client.post('/librarian/transfers/1/return',
                           data={'csrf_token': token},
                           follow_redirects=True)
    rows = weblib.root_rows(SQL_TRANSFER_BY_ID, (1,))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        103, 'transfer_return', 'transfer', 1))
    dblib.check('передачи: повторное подтверждение — 200 и «Передача уже '
                'закрыта»',
                response.status_code == 200
                and _has_text(response, TEXT_TRANSFER_CLOSED),
                f'код {response.status_code}')
    dblib.check('передачи: повторное подтверждение не меняет данные и журнал',
                len(rows) == 1 and rows[0]['returned_at'] == today
                and rows[0]['returned_by_app_user_id'] == 103
                and len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(rows))
    dblib.check('передачи: экземпляр 4 доступен библиотеке 1',
                _issue_count(ctx, 103, 4) == 1,
                'v_copy_for_issue для @lib = 1 пуст')
    dblib.check('передачи: экземпляр 4 недоступен библиотеке 3',
                _issue_count(ctx, 104, 4) == 0,
                'v_copy_for_issue для @lib = 3 не пуст')
    response = client.get('/librarian/transfers')
    dblib.check('передачи: передача 1 в истории — «Возвращена %s»'
                % today.strftime('%d.%m.%Y'),
                response.status_code == 200
                and _has_text(response, STATUS_RETURNED + ' '
                              + today.strftime('%d.%m.%Y'))
                and not _has_text(response, TEXT_ON_HANDS),
                f'код {response.status_code}')

    # 9. Журнал уведомлений читателей библиотеки 2.
    dblib.run_daily(RUN_DAY)
    weblib.login(client, ctx, 't_librarian2')
    response = client.get('/librarian/notifications')
    dblib.check('уведомления: «Ревизор» и «Преступление и наказание», '
                '«Иванов Иван», без «Отцы и дети»',
                response.status_code == 200
                and _has_text(response, 'Ревизор')
                and _has_text(response, 'Преступление и наказание')
                and _has_text(response, 'Срок подходит')
                and _has_text(response, 'Срок сегодня')
                and _has_text(response, 'Иванов Иван')
                and not _has_text(response, 'Отцы и дети'),
                f'код {response.status_code}')
    dblib.check('уведомления: сообщений ровно два',
                response.data.count('Срок возврата книги'.encode('utf-8')) == 2,
                'число уведомлений не два')

    # 10. Журнал действий: свои записи видны, чужих нет.
    response = client.get('/librarian/log')
    dblib.check('журнал: t_librarian2 видит свои записи request_add',
                response.status_code == 200
                and _has_text(response, 't_librarian2')
                and _has_text(response, 'request_add'),
                f'код {response.status_code}')
    dblib.check('журнал: у t_librarian2 нет записей библиотеки 1',
                not _has_text(response, 't_librarian1')
                and not _has_text(response, 'transfer_return'),
                'в журнале чужие записи')
    weblib.login(client, ctx, 't_librarian1')
    response = client.get('/librarian/log')
    dblib.check('журнал: t_librarian1 видит transfer_return, записей '
                't_librarian2 нет',
                response.status_code == 200
                and _has_text(response, 't_librarian1')
                and _has_text(response, 'transfer_return')
                and not _has_text(response, 't_librarian2')
                and not _has_text(response, 'request_add'),
                f'код {response.status_code}')
