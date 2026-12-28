# Автор: Кошелева Екатерина
# Проверки личного кабинета читателя (задача 6 плана): мои выдачи,
# мои уведомления, отметка о прочтении, права доступа.

from __future__ import annotations

from werkzeug.test import TestResponse

import dblib
import weblib

# SQL-константы проверок: состояние базы читается и меняется от root,
# страницы приложения проверяются через его клиент.
SQL_NOTIFICATION_BY_LOAN = (
    "SELECT id, is_read FROM notification WHERE loan_id = %s")
SQL_COUNT_READER_NOTIFICATIONS = """SELECT COUNT(*) AS n FROM notification n
    JOIN loan l ON l.id = n.loan_id
    WHERE l.reader_id = %s"""
SQL_SET_LOAN_OVERDUE = """UPDATE loan SET due_date = DATE_SUB(CURDATE(),
    INTERVAL 2 DAY) WHERE id = 1"""

# Тексты страниц личного кабинета, которые проверяет задача 6.
TEXT_ON_LOAN = 'На руки'
TEXT_OVERDUE = 'Просрочена'
TEXT_PENDING = 'Билет ожидает проверки'
TEXT_NO_LOANS = 'У вас пока нет выдач'
TEXT_NO_NOTIFICATIONS = 'Уведомлений нет'
TEXT_READ = 'Прочитано'
TEXT_ALREADY_READ = 'Уведомление уже прочитано'

# Сообщения уведомлений: читателя 1 (выдачи 1 и 2) и читателя 4 (3 и 5).
MSG_REVISOR = 'Срок возврата книги «Ревизор» — 15.01.2027, через 5 дней'
MSG_CRIME = 'Срок возврата книги «Преступление и наказание» истекает сегодня'
MSG_FATHERS = 'Срок возврата книги «Отцы и дети» — 14.01.2027, через 5 дней'
MSG_ONEGIN = 'Срок возврата книги «Евгений Онегин» истёк 05.01.2027'
MSG_PREFIX = 'Срок возврата книги'

# Сроки возврата выдач читателя 1 (Ревизор — выдача 1, Достоевский — 2).
DUE_REVISOR = '15.01.2027'
DUE_CRIME = '10.01.2027'


def _location(response: TestResponse) -> str:
    """Адрес перенаправления ответа."""
    return response.headers.get('Location', '')


def _has_text(response: TestResponse, text: str) -> bool:
    """Русский текст присутствует в ответе."""
    return text.encode('utf-8') in response.data


def _pos(response: TestResponse, text: str) -> int:
    """Позиция первого вхождения текста в ответ (-1 — текста нет)."""
    return response.data.find(text.encode('utf-8'))


def _loan_row(response: TestResponse, title: str) -> bytes | None:
    """Строка таблицы выдач с книгой title (или None, если её нет)."""
    marker = title.encode('utf-8')
    for chunk in response.data.split(b'</tr>'):
        if marker in chunk:
            return chunk
    return None


def _notification_id(loan_id: int) -> int:
    """Идентификатор уведомления выдачи loan_id по данным root."""
    rows = weblib.root_rows(SQL_NOTIFICATION_BY_LOAN, (loan_id,))
    return rows[0]['id'] if rows else 0


def _notification_is_read(loan_id: int) -> int | None:
    """Признак is_read уведомления выдачи loan_id по данным root."""
    rows = weblib.root_rows(SQL_NOTIFICATION_BY_LOAN, (loan_id,))
    return rows[0]['is_read'] if rows else None


def run(ctx: dict) -> None:
    """Прогон проверок личного кабинета читателя."""
    app = weblib.make_app(ctx)
    client = weblib.client(app)

    # 8. Права: аноним переводится на вход, библиотекарь — 403.
    response = client.get('/my/loans')
    dblib.check('кабинет: аноним на /my/loans — на /login',
                response.status_code == 302
                and _location(response).endswith('/login'),
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.login(client, ctx, 't_librarian2')
    response = client.get('/my/loans')
    dblib.check('кабинет: библиотекарь на /my/loans — 403',
                response.status_code == 403
                and _has_text(response, 'Доступ запрещён'),
                f'код {response.status_code}')

    # 1. t_reader1: свои две выдачи, статусы «На руки», сроки возврата.
    weblib.login(client, ctx, 't_reader1')
    response = client.get('/my/loans')
    dblib.check('кабинет: мои выдачи t_reader1 — код 200',
                response.status_code == 200, f'код {response.status_code}')
    row_revisor = _loan_row(response, 'Ревизор')
    row_crime = _loan_row(response, 'Преступление и наказание')
    dblib.check('кабинет: у t_reader1 обе его книги, «Отцы и дети» нет',
                row_revisor is not None and row_crime is not None
                and not _has_text(response, 'Отцы и дети'),
                'состав выдач неверен')
    dblib.check('кабинет: статусы обеих выдач — «На руки»',
                row_revisor is not None
                and TEXT_ON_LOAN.encode('utf-8') in row_revisor
                and row_crime is not None
                and TEXT_ON_LOAN.encode('utf-8') in row_crime,
                'статусы не «На руки»')
    dblib.check('кабинет: сроки выдач — 15.01.2027 и 10.01.2027',
                row_revisor is not None
                and DUE_REVISOR.encode('utf-8') in row_revisor
                and row_crime is not None
                and DUE_CRIME.encode('utf-8') in row_crime,
                'сроки в строках выдач не найдены')
    dblib.check('кабинет: выдача со сроком 10.01.2027 стоит первой',
                0 < _pos(response, 'Преступление и наказание')
                < _pos(response, 'Ревизор'),
                'порядок выдач неверен')

    # 2. t_reader4: его выдачи 3 и 5.
    weblib.login(client, ctx, 't_reader4')
    response = client.get('/my/loans')
    dblib.check('кабинет: у t_reader4 «Отцы и дети» и «Евгений Онегин»',
                response.status_code == 200
                and _has_text(response, 'Отцы и дети')
                and _has_text(response, 'Евгений Онегин')
                and not _has_text(response, 'Ревизор'),
                f'код {response.status_code}, состав выдач неверен')

    # 3. t_reader2 ждёт проверки: предупреждение, выдач нет.
    weblib.login(client, ctx, 't_reader2')
    response = client.get('/my/loans')
    dblib.check('кабинет: t_reader2 видит «Билет ожидает проверки»',
                response.status_code == 200
                and _has_text(response, TEXT_PENDING),
                f'код {response.status_code}')
    dblib.check('кабинет: у t_reader2 нет выдач',
                _has_text(response, TEXT_NO_LOANS)
                and not _has_text(response, TEXT_ON_LOAN),
                'выдачи показываются')

    # 4. До суточной обработки уведомлений нет.
    weblib.login(client, ctx, 't_reader1')
    response = client.get('/my/notifications')
    dblib.check('кабинет: до запуска события — «Уведомлений нет»',
                response.status_code == 200
                and _has_text(response, TEXT_NO_NOTIFICATIONS),
                f'код {response.status_code}')

    # 5. Суточная обработка за 10.01.2027: два уведомления t_reader1.
    dblib.run_daily('2027-01-10')
    rows = weblib.root_rows(SQL_COUNT_READER_NOTIFICATIONS, (1,))
    dblib.check('кабинет: у читателя 1 в базе два уведомления',
                len(rows) == 1 and rows[0]['n'] == 2, repr(rows))
    response = client.get('/my/notifications')
    dblib.check('кабинет: оба сообщения t_reader1 на странице',
                response.status_code == 200
                and _has_text(response, MSG_REVISOR)
                and _has_text(response, MSG_CRIME),
                f'код {response.status_code}, сообщения не найдены')
    dblib.check('кабинет: чужих сообщений нет, уведомлений ровно два',
                not _has_text(response, MSG_FATHERS)
                and not _has_text(response, MSG_ONEGIN)
                and response.data.count(MSG_PREFIX.encode('utf-8')) == 2,
                'показаны чужие или лишние уведомления')

    # 6. Отметка о прочтении своего уведомления.
    notification_id = _notification_id(1)
    token = weblib.csrf_token(client)
    response = client.post(f'/my/notifications/{notification_id}/read',
                           data={'csrf_token': token})
    dblib.check('кабинет: отметка прочитанной — возврат на уведомления',
                response.status_code == 302
                and _location(response).endswith('/my/notifications'),
                f'код {response.status_code}, адрес {_location(response)}')
    dblib.check('кабинет: root видит is_read = 1',
                _notification_is_read(1) == 1,
                f'is_read = {_notification_is_read(1)!r}')
    response = client.get('/my/notifications')
    dblib.check('кабинет: прочитанное помечено «Прочитано»',
                response.status_code == 200
                and _has_text(response, TEXT_READ),
                f'код {response.status_code}')

    # 6бис. Повторная отметка — сообщение, а не 404 (задача 12).
    response = client.post(f'/my/notifications/{notification_id}/read',
                           data={'csrf_token': token},
                           follow_redirects=True)
    dblib.check('кабинет: повторная отметка — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_READ),
                f'код {response.status_code}')
    dblib.check('кабинет: повторная отметка не меняет is_read',
                _notification_is_read(1) == 1,
                f'is_read = {_notification_is_read(1)!r}')

    # 7. Чужое уведомление (выдача 3, читатель 4): 404, не прочитано.
    foreign_id = _notification_id(3)
    response = client.post(f'/my/notifications/{foreign_id}/read',
                           data={'csrf_token': token})
    dblib.check('кабинет: чужое уведомление — 404',
                response.status_code == 404, f'код {response.status_code}')
    dblib.check('кабинет: чужое уведомление осталось непрочитанным',
                _notification_is_read(3) == 0,
                f'is_read = {_notification_is_read(3)!r}')

    # 9. Просрочка — последняя проверка: она меняет срок выдачи 1.
    weblib.root_exec(SQL_SET_LOAN_OVERDUE)
    response = client.get('/my/loans')
    row_revisor = _loan_row(response, 'Ревизор')
    row_crime = _loan_row(response, 'Преступление и наказание')
    dblib.check('кабинет: «Ревизор» просрочена, вторая выдача на руках',
                row_revisor is not None
                and TEXT_OVERDUE.encode('utf-8') in row_revisor
                and row_crime is not None
                and TEXT_ON_LOAN.encode('utf-8') in row_crime,
                'статусы после просрочки неверны')
