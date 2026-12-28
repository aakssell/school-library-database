# Автор: Кошелева Екатерина
# Проверки книговыдачи и должников (задача 9 плана): список выдач
# с фильтрами, оформление выдачи с проверками, возврат, продление
# срока, переданный экземпляр, должники по выдачам и передачам,
# доступ читателя.

from __future__ import annotations

from datetime import date, timedelta

from werkzeug.test import TestResponse

import dblib
import weblib
from webapp.labels import plural_days

# SQL-константы проверок: состояние базы читается от root, страницы
# приложения проверяются через клиентов t_librarian2/1/3 (библиотеки 2/1/3).
SQL_LOAN_BY_COPY = """SELECT id, reader_id, loan_date, due_date, return_date,
    issued_by_app_user_id FROM loan WHERE copy_id = %s ORDER BY id"""
SQL_COUNT_LOANS_BY_COPY = "SELECT COUNT(*) AS n FROM loan WHERE copy_id = %s"
SQL_LOAN_BY_ID = "SELECT due_date, return_date FROM loan WHERE id = %s"
SQL_COPY_STATUS = "SELECT status FROM copy WHERE id = %s"
SQL_LOG_LOAN = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = %s AND action = %s AND entity = 'loan'
      AND entity_id = %s"""

# Данные должников (пункты 12–13 брифа): вставка и изменение от root.
SQL_INSERT_OVERDUE_LOAN = """INSERT INTO loan (copy_id, reader_id, loan_date, due_date)
    VALUES (9, 4, DATE_SUB(CURDATE(), INTERVAL 20 DAY),
            DATE_SUB(CURDATE(), INTERVAL 6 DAY))"""
SQL_OVERDUE_TRANSFER = """UPDATE transfer
    SET date_until = DATE_SUB(CURDATE(), INTERVAL 1 DAY) WHERE id = 1"""

# Тексты страниц выдач и должников, которые проверяет задача 9.
TEXT_COPY_NOT_ISSUABLE = 'Экземпляр недоступен для выдачи'
TEXT_READER_NOT_ACTIVE = 'Читатель не найден среди активных читателей библиотеки'
TEXT_DUE_BEFORE_TODAY = 'Срок возврата не может быть раньше даты выдачи'
TEXT_ALREADY_RETURNED = 'Книга уже возвращена'
TEXT_LOAN_CLOSED = 'Выдача уже закрыта'
TEXT_DUE_NOT_LATER = 'Новый срок должен быть позже текущего'
TEXT_OVERDUE_6_DAYS = 'Просрочена на 6 дней'
TEXT_RETURNED_20_12 = 'Возвращена 20.12.2026'
TRANSFERS_SECTION = 'Просроченные передачи'

# Закрытая выдача 4 из тестовых данных (пункт 11).
LOAN_4_DUE = date(2026, 12, 21)
LOAN_4_RETURNED = date(2026, 12, 20)

# Срок выдачи по умолчанию и продление (пункты 3, 10).
DUE_DEFAULT = timedelta(days=14)
EXTEND_DAYS = timedelta(days=30)


def _location(response: TestResponse) -> str:
    """Адрес перенаправления ответа."""
    return response.headers.get('Location', '')


def _has_text(response: TestResponse, text: str) -> bool:
    """Русский текст присутствует в ответе."""
    return text.encode('utf-8') in response.data


def _pos(response: TestResponse, text: str) -> int:
    """Позиция первого вхождения текста в ответ (-1 — текста нет)."""
    return response.data.find(text.encode('utf-8'))


def _issue_data(token: str, reader_id: int, copy_id: int,
                due: date) -> dict:
    """Данные POST /librarian/loans/issue."""
    return {'reader_id': str(reader_id), 'copy_id': str(copy_id),
            'due_date': due.isoformat(), 'csrf_token': token}


def run(ctx: dict) -> None:
    """Прогон проверок книговыдачи и должников библиотекаря."""
    app = weblib.make_app(ctx)
    client = weblib.client(app)
    today = date.today()

    # 0. Формы слова «день» после числа дней (задача 12).
    forms = [plural_days(n) for n in (1, 2, 5, 11, 21)]
    dblib.check('долги: формы слова для 1, 2, 5, 11, 21 — день, дня, '
                'дней, дней, день',
                forms == ['день', 'дня', 'дней', 'дней', 'день'],
                repr(forms))

    # 1. Список выдач библиотеки 2: выдачи Иванова, чужих читателей нет.
    weblib.login(client, ctx, 't_librarian2')
    response = client.get('/librarian/loans')
    dblib.check('выдачи: страница списка — код 200',
                response.status_code == 200,
                f'код {response.status_code}')
    dblib.check('выдачи: есть Иванов, «Ревизор» и «Преступление и наказание»',
                _has_text(response, 'Иванов') and _has_text(response, 'Ревизор')
                and _has_text(response, 'Преступление и наказание'),
                'состав списка неверен')
    dblib.check('выдачи: нет Смирновой и Сидорова',
                not _has_text(response, 'Смирнова')
                and not _has_text(response, 'Сидоров'),
                'в списке чужие читатели')

    # 2. Фильтр returned у t_librarian3: закрытая выдача 4.
    weblib.login(client, ctx, 't_librarian3')
    response = client.get('/librarian/loans?filter=returned')
    dblib.check('выдачи: фильтр returned — «Евгений Онегин», '
                '«Возвращена 20.12.2026»',
                response.status_code == 200
                and _has_text(response, 'Евгений Онегин')
                and _has_text(response, TEXT_RETURNED_20_12),
                f'код {response.status_code}')

    # 3. Оформление выдачи: читатель 1, экземпляр 2, «сегодня + 14 дней».
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)
    response = client.post('/librarian/loans/issue',
                           data=_issue_data(token, 1, 2, today + DUE_DEFAULT))
    dblib.check('выдачи: оформление — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_LOAN_BY_COPY, (2,))
    dblib.check('выдачи: root видит выдачу — дата CURDATE(), пользователь 101, '
                'срок «сегодня + 14»',
                len(rows) == 1 and rows[0]['loan_date'] == today
                and rows[0]['issued_by_app_user_id'] == 101
                and rows[0]['reader_id'] == 1
                and rows[0]['due_date'] == today + DUE_DEFAULT,
                repr(rows))
    new_loan_id = rows[0]['id'] if rows else 0
    rows = weblib.root_rows(SQL_COPY_STATUS, (2,))
    dblib.check('выдачи: экземпляр 2 — on_loan (статус меняет триггер)',
                len(rows) == 1 and rows[0]['status'] == 'on_loan',
                repr(rows))
    log_rows = weblib.root_rows(SQL_LOG_LOAN, (101, 'loan_issue', new_loan_id))
    dblib.check('выдачи: в журнале loan_issue от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))

    # 4. Повторная выдача экземпляра 2 отклоняется.
    response = client.post('/librarian/loans/issue', data=_issue_data(
        token, 1, 2, today + DUE_DEFAULT), follow_redirects=True)
    dblib.check('выдачи: повторная выдача — «Экземпляр недоступен для выдачи»',
                response.status_code == 200
                and _has_text(response, TEXT_COPY_NOT_ISSUABLE),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_COUNT_LOANS_BY_COPY, (2,))
    dblib.check('выдачи: новой выдачи экземпляра 2 нет',
                len(rows) == 1 and rows[0]['n'] == 1,
                repr(rows))

    # 5. Чужой экземпляр 3 (библиотека 3) недоступен для выдачи.
    response = client.post('/librarian/loans/issue', data=_issue_data(
        token, 1, 3, today + DUE_DEFAULT), follow_redirects=True)
    dblib.check('выдачи: экземпляр библиотеки 3 — '
                '«Экземпляр недоступен для выдачи»',
                response.status_code == 200
                and _has_text(response, TEXT_COPY_NOT_ISSUABLE),
                f'код {response.status_code}')

    # 6. Читатель 2 (ждёт проверки) и читатель 3 (чужой) не проходят.
    response = client.post('/librarian/loans/issue', data=_issue_data(
        token, 2, 2, today + DUE_DEFAULT), follow_redirects=True)
    dblib.check('выдачи: читатель 2 — «Читатель не найден среди активных '
                'читателей библиотеки»',
                response.status_code == 200
                and _has_text(response, TEXT_READER_NOT_ACTIVE),
                f'код {response.status_code}')
    response = client.post('/librarian/loans/issue', data=_issue_data(
        token, 3, 2, today + DUE_DEFAULT), follow_redirects=True)
    dblib.check('выдачи: читатель 3 — «Читатель не найден среди активных '
                'читателей библиотеки»',
                response.status_code == 200
                and _has_text(response, TEXT_READER_NOT_ACTIVE),
                f'код {response.status_code}')

    # 7. Срок раньше сегодняшней даты отклоняется.
    response = client.post('/librarian/loans/issue', data=_issue_data(
        token, 1, 2, today - timedelta(days=1)), follow_redirects=True)
    dblib.check('выдачи: прошедший срок — «Срок возврата не может быть раньше '
                'даты выдачи»',
                response.status_code == 200
                and _has_text(response, TEXT_DUE_BEFORE_TODAY),
                f'код {response.status_code}')

    # 8. Возврат выдачи 1: дата возврата, статус экземпляра, журнал.
    response = client.post('/librarian/loans/1/return',
                           data={'csrf_token': token})
    dblib.check('выдачи: возврат — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_LOAN_BY_ID, (1,))
    dblib.check('выдачи: root видит return_date = CURDATE()',
                len(rows) == 1 and rows[0]['return_date'] == today,
                repr(rows))
    rows = weblib.root_rows(SQL_COPY_STATUS, (5,))
    dblib.check('выдачи: экземпляр 5 — available (статус меняет триггер)',
                len(rows) == 1 and rows[0]['status'] == 'available',
                repr(rows))
    log_rows = weblib.root_rows(SQL_LOG_LOAN, (101, 'loan_return', 1))
    dblib.check('выдачи: в журнале loan_return от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    response = client.post('/librarian/loans/1/return',
                           data={'csrf_token': token}, follow_redirects=True)
    dblib.check('выдачи: повторный возврат — «Книга уже возвращена»',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_RETURNED),
                f'код {response.status_code}')

    # 9. Переданный экземпляр 4: выдаёт принимающая библиотека, не владелец.
    weblib.login(client, ctx, 't_librarian3')
    token = weblib.csrf_token(client)
    response = client.post('/librarian/loans/issue',
                           data=_issue_data(token, 3, 4, today + DUE_DEFAULT))
    dblib.check('выдачи: t_librarian3 выдаёт экземпляр 4 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_LOAN_BY_COPY, (4,))
    dblib.check('выдачи: root видит выдачу читателю 3 от пользователя 104, '
                'экземпляр 4 — on_loan',
                len(rows) == 1 and rows[0]['reader_id'] == 3
                and rows[0]['issued_by_app_user_id'] == 104
                and rows[0]['loan_date'] == today
                and weblib.root_rows(SQL_COPY_STATUS, (4,))[0]['status']
                == 'on_loan',
                repr(rows))
    weblib.login(client, ctx, 't_librarian1')
    token = weblib.csrf_token(client)
    response = client.post('/librarian/loans/issue', data=_issue_data(
        token, 4, 4, today + DUE_DEFAULT), follow_redirects=True)
    dblib.check('выдачи: t_librarian1 не может выдать экземпляр 4 — '
                '«Экземпляр недоступен для выдачи»',
                response.status_code == 200
                and _has_text(response, TEXT_COPY_NOT_ISSUABLE),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_COUNT_LOANS_BY_COPY, (4,))
    dblib.check('выдачи: у экземпляра 4 одна выдача',
                len(rows) == 1 and rows[0]['n'] == 1,
                repr(rows))

    # 10. Продление выдачи 2: только на дату позже текущего срока.
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)
    rows = weblib.root_rows(SQL_LOAN_BY_ID, (2,))
    current_due = rows[0]['due_date'] if rows else today
    new_due = current_due + EXTEND_DAYS
    response = client.post('/librarian/loans/2/extend', data={
        'due_date': new_due.isoformat(), 'csrf_token': token})
    dblib.check('выдачи: продление — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_LOAN_BY_ID, (2,))
    dblib.check('выдачи: срок выдачи 2 стал «текущий + 30 дней»',
                len(rows) == 1 and rows[0]['due_date'] == new_due
                and rows[0]['return_date'] is None,
                repr(rows))
    log_rows = weblib.root_rows(SQL_LOG_LOAN, (101, 'loan_extend', 2))
    dblib.check('выдачи: в журнале loan_extend от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    rows = weblib.root_rows(SQL_LOAN_BY_ID, (2,))
    current_due = rows[0]['due_date'] if rows else today
    response = client.post('/librarian/loans/2/extend', data={
        'due_date': (current_due - timedelta(days=5)).isoformat(),
        'csrf_token': token}, follow_redirects=True)
    dblib.check('выдачи: продление на «текущий − 5 дней» — «Новый срок '
                'должен быть позже текущего»',
                response.status_code == 200
                and _has_text(response, TEXT_DUE_NOT_LATER),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_LOAN_BY_ID, (2,))
    dblib.check('выдачи: срок выдачи 2 не изменился',
                len(rows) == 1 and rows[0]['due_date'] == current_due,
                repr(rows))

    # 11. Продление закрытой выдачи 4 у t_librarian3.
    weblib.login(client, ctx, 't_librarian3')
    token = weblib.csrf_token(client)
    response = client.post('/librarian/loans/4/extend', data={
        'due_date': (today + EXTEND_DAYS).isoformat(),
        'csrf_token': token}, follow_redirects=True)
    dblib.check('выдачи: продление закрытой выдачи 4 — «Выдача уже закрыта»',
                response.status_code == 200
                and _has_text(response, TEXT_LOAN_CLOSED),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_LOAN_BY_ID, (4,))
    dblib.check('выдачи: выдача 4 не изменилась',
                len(rows) == 1 and rows[0]['return_date'] == LOAN_4_RETURNED
                and rows[0]['due_date'] == LOAN_4_DUE,
                repr(rows))

    # 12. Должники по выдачам: просроченная выдача Смирновой.
    weblib.root_exec(SQL_INSERT_OVERDUE_LOAN)
    weblib.login(client, ctx, 't_librarian1')
    response = client.get('/librarian/debts')
    dblib.check('долги: t_librarian1 видит «Смирнова», «Отцы и дети», '
                '«Просрочена на 6 дней»',
                response.status_code == 200
                and _has_text(response, 'Смирнова')
                and _has_text(response, 'Отцы и дети')
                and _has_text(response, TEXT_OVERDUE_6_DAYS),
                f'код {response.status_code}')
    weblib.login(client, ctx, 't_librarian2')
    response = client.get('/librarian/debts')
    dblib.check('долги: t_librarian2 этой задолженности не видит',
                response.status_code == 200
                and not _has_text(response, 'Смирнова')
                and not _has_text(response, 'Отцы и дети')
                and not _has_text(response, TEXT_OVERDUE_6_DAYS),
                f'код {response.status_code}')

    # 13. Должники по передачам: просроченная передача экземпляра 4.
    weblib.root_exec(SQL_OVERDUE_TRANSFER)
    weblib.login(client, ctx, 't_librarian1')
    response = client.get('/librarian/debts')
    dblib.check('долги: t_librarian1 видит «Ревизор» и «Школьная библиотека '
                '№ 2» в разделе передач',
                response.status_code == 200
                and _has_text(response, 'Ревизор')
                and _has_text(response, 'Школьная библиотека № 2')
                and 0 < _pos(response, TRANSFERS_SECTION)
                < _pos(response, 'Ревизор'),
                f'код {response.status_code}')
    weblib.login(client, ctx, 't_librarian3')
    response = client.get('/librarian/debts')
    dblib.check('долги: t_librarian3 передачи не видит',
                response.status_code == 200
                and not _has_text(response, 'Ревизор')
                and not _has_text(response, 'Школьная библиотека № 2'),
                f'код {response.status_code}')

    # 14. Читателю страницы библиотекаря недоступны.
    weblib.login(client, ctx, 't_reader1')
    response = client.get('/librarian/loans')
    dblib.check('выдачи: t_reader1 получает 403',
                response.status_code == 403,
                f'код {response.status_code}')
