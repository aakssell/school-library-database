# Автор: Кошелева Екатерина
# Проверки панели главного администратора (задача 11 плана): сводка сети,
# фонд, карточки и читатели всех библиотек, заявки с выделением экземпляров
# (одна транзакция, правило центрального фонда, откат при ошибке триггера),
# передачи, сотрудники, журнал действий.

from __future__ import annotations

from datetime import date, timedelta

from werkzeug.test import TestResponse

import dblib
import weblib
import webapp.db as db

# SQL-константы проверок: состояние базы читается и меняется от root;
# страницы проверяются через клиент t_admin (пользователь 102), заявки
# подают t_librarian2 (библиотека 2) и t_librarian3 (библиотека 3),
# v_copy_for_issue читается от учётных записей staff_101 и staff_103.
SQL_COPY_BY_INVENTORY = "SELECT * FROM copy WHERE inventory_number = %s"
SQL_COPY_ID_BY_INVENTORY = "SELECT id FROM copy WHERE inventory_number = %s"
SQL_COPY_STATUS = "SELECT status FROM copy WHERE id = %s"
SQL_COPY_ARCHIVED = "SELECT is_archived FROM copy WHERE id = %s"
SQL_BOOK_BY_ID = "SELECT title, is_archived FROM book WHERE id = %s"
SQL_BOOK_BY_ISBN = "SELECT * FROM book WHERE isbn = %s"
SQL_BOOK_AUTHOR = """SELECT a.last_name FROM book_author ba
    JOIN author a ON a.id = ba.author_id WHERE ba.book_id = %s"""
SQL_REQUEST_BY_ID = """SELECT status, reviewed_by_app_user_id, quantity,
    date_until FROM request WHERE id = %s"""
SQL_REQUEST_ID_BY_BOOK = "SELECT id FROM request WHERE book_id = %s ORDER BY id"
SQL_COUNT_COPIES = "SELECT COUNT(*) AS n FROM copy"
SQL_ARCHIVE_BOOK6 = "UPDATE book SET is_archived = 1 WHERE id = 6"
SQL_UNARCHIVE_BOOK6 = "UPDATE book SET is_archived = 0 WHERE id = 6"
SQL_TRANSFERS_BY_REQUEST = "SELECT id FROM transfer WHERE request_id = %s"
SQL_TRANSFER_BY_COPY = """SELECT request_id, date_from, date_until
    FROM transfer WHERE copy_id = %s"""
SQL_TRANSFER_BY_ID = """SELECT returned_at, returned_by_app_user_id
    FROM transfer WHERE id = %s"""
SQL_LOG_ACTION = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = %s AND action = %s AND entity = %s
      AND entity_id = %s"""
SQL_STAFF_BY_ID = "SELECT is_blocked FROM app_user WHERE id = %s"
SQL_STAFF_COUNT = "SELECT COUNT(*) AS n FROM app_user WHERE role <> 'reader'"
SQL_READER_BY_ID = "SELECT status, ticket_number FROM reader WHERE id = %s"
SQL_INSERT_COPY_ROOT = """INSERT INTO copy (book_id, owner_library_id,
    inventory_number, status) VALUES (5, 3, 'Ш2-3', 'available')"""
SQL_USER_BY_ID = """SELECT id, login, mysql_pwd_enc, role, library_id
    FROM v_app_user_login WHERE id = %s"""
SQL_COUNT_COPY_FOR_ISSUE = "SELECT COUNT(*) AS n FROM v_copy_for_issue WHERE id = %s"

# Тексты страниц администратора, которые проверяет задача 11.
STATUS_PENDING = 'На рассмотрении'
STATUS_APPROVED = 'Одобрена'
STATUS_RETURNED = 'Возвращена'
TEXT_LIB1 = 'Школьная библиотека № 1'
TEXT_CARD_NOT_FOUND = 'Карточка не найдена'
TEXT_CENTRAL = 'Центральный фонд'
TEXT_CENTRAL_FIRST = 'Сначала выделяются экземпляры центрального фонда'
TEXT_TOO_MANY = 'Выбрано больше экземпляров, чем запрошено'
TEXT_NOT_TRANSFERABLE = 'Экземпляр нельзя передать по этой заявке'
TEXT_REVIEWED = 'Заявка уже рассмотрена'
TEXT_TRANSFER_CLOSED = 'Передача уже закрыта'
TEXT_BOOK_HAS_COPIES = ('У карточки есть экземпляры. '
                        'Её можно архивировать, но не удалять')
TEXT_SELF_BLOCK = 'Нельзя заблокировать собственный вход'
TEXT_LOGIN_BLOCKED = 'Учётная запись заблокирована'
TEXT_ALREADY_PROCESSED = 'Уже обработано'
TEXT_ALREADY_BLOCKED = 'Уже заблокирован'
TEXT_ALREADY_UNBLOCKED = 'Уже разблокирован'
TEXT_PASSWORD_LONG = 'Пароль — не более 128 знаков'

# Названия всех семи карточек тестовых данных и новые значения проверок.
SEVEN_TITLES = ('Евгений Онегин', 'Ревизор', 'Отцы и дети', 'Война и мир',
                'Преступление и наказание', 'Капитанская дочка',
                'Словарь иностранных слов')
TITLE_RENAMED = 'Ревизор. Драматическая поэма'
NEW_BOOK_TITLE = 'Дядя Ваня'
NEW_BOOK_ISBN = '9785170000008'
NEW_BOOK_AUTHOR = 'Чехов'

# Срок заявок А и Б — «сегодня + 30 дней».
UNTIL_DAYS = timedelta(days=30)

# Логины восьми сотрудников: четыре из тестовых данных и четыре тестовых.
STAFF_LOGINS = ('librarian2', 'admin', 'librarian1', 'librarian3',
                't_librarian2', 't_admin', 't_librarian1', 't_librarian3')


def _location(response: TestResponse) -> str:
    """Адрес перенаправления ответа."""
    return response.headers.get('Location', '')


def _has_text(response: TestResponse, text: str) -> bool:
    """Русский текст присутствует в ответ."""
    return text.encode('utf-8') in response.data


def _pos(response: TestResponse, text: str) -> int:
    """Позиция первого вхождения текста в ответ (-1 — текста нет)."""
    return response.data.find(text.encode('utf-8'))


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
    """Прогон проверок панели главного администратора."""
    app = weblib.make_app(ctx)
    client = weblib.client(app)
    today = date.today()

    # 1. Панель доступна только главному администратору; сводка сети.
    weblib.login(client, ctx, 't_librarian2')
    for path in ('/admin', '/admin/requests'):
        response = client.get(path)
        dblib.check(f'админ: t_librarian2 на {path} — 403',
                    response.status_code == 403,
                    f'код {response.status_code}')
    weblib.login(client, ctx, 't_admin')
    token = weblib.csrf_token(client)
    response = client.get('/admin')
    rows_summary = {
        'Библиотеки': _row(response, 'Библиотеки'),
        'Карточки книг': _row(response, 'Карточки книг'),
        'Экземпляры': _row(response, 'Экземпляры'),
        'Заявки на рассмотрении': _row(response, 'Заявки на рассмотрении'),
    }
    dblib.check('админ: сводка — код 200, библиотек 3, карточек 7, '
                'экземпляров 10, заявок на рассмотрении 0',
                response.status_code == 200
                and rows_summary['Библиотеки'] is not None
                and b'<td>3</td>' in rows_summary['Библиотеки']
                and rows_summary['Карточки книг'] is not None
                and b'<td>7</td>' in rows_summary['Карточки книг']
                and rows_summary['Экземпляры'] is not None
                and b'<td>10</td>' in rows_summary['Экземпляры']
                and rows_summary['Заявки на рассмотрении'] is not None
                and b'<td>0</td>' in rows_summary['Заявки на рассмотрении'],
                f'код {response.status_code}, строки {rows_summary}')

    # 2. Фонд библиотеки 3: экземпляры библиотеки 3, чужих нет.
    response = client.get('/admin/copies?library_id=3')
    dblib.check('админ: фонд библиотеки 3 — «Ш2-1» и «Ш2-2», нет «Ш1-1»',
                response.status_code == 200
                and _has_text(response, 'Ш2-1')
                and _has_text(response, 'Ш2-2')
                and not _has_text(response, 'Ш1-1'),
                f'код {response.status_code}')

    # 3. Добавление экземпляра в фонд библиотеки 3.
    response = client.post('/admin/copies/add', data={
        'book_id': '1', 'library_id': '3', 'inventory_number': 'Ш2-9',
        'csrf_token': token})
    dblib.check('админ: добавление экземпляра — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_COPY_BY_INVENTORY, ('Ш2-9',))
    dblib.check('админ: root видит «Ш2-9» — книга 1, библиотека 3, доступен',
                len(rows) == 1 and rows[0]['book_id'] == 1
                and rows[0]['owner_library_id'] == 3
                and rows[0]['status'] == 'available',
                repr(rows))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'copy_add', 'copy', rows[0]['id'] if rows else 0))
    dblib.check('админ: в журнале copy_add от пользователя 102',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))

    # 4. Утраченный экземпляр 7 снова доступен.
    response = client.post('/admin/copies/7/status', data={
        'status': 'available', 'csrf_token': token})
    dblib.check('админ: смена статуса экземпляра 7 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_COPY_STATUS, (7,))
    dblib.check('админ: экземпляр 7 снова available',
                len(rows) == 1 and rows[0]['status'] == 'available',
                repr(rows))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'copy_status', 'copy', 7))
    dblib.check('админ: в журнале copy_status от пользователя 102',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))

    # 4бис. Повторная смена статуса — сообщение; несуществующий id — 404.
    response = client.post('/admin/copies/7/status', data={
        'status': 'available', 'csrf_token': token}, follow_redirects=True)
    rows = weblib.root_rows(SQL_COPY_STATUS, (7,))
    dblib.check('админ: повторная смена статуса — 200 и сообщение, '
                'статус тот же',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_PROCESSED)
                and len(rows) == 1 and rows[0]['status'] == 'available',
                f'код {response.status_code}, {rows!r}')
    response = client.post('/admin/copies/999/status', data={
        'status': 'lost', 'csrf_token': token})
    dblib.check('админ: смена статуса несуществующего экземпляра — 404',
                response.status_code == 404,
                f'код {response.status_code}')

    # 4тер. Архив и возврат экземпляра 2: записи в журнале.
    response = client.post('/admin/copies/2/archive', data={
        'csrf_token': token})
    rows = weblib.root_rows(SQL_COPY_ARCHIVED, (2,))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'copy_archive', 'copy', 2))
    dblib.check('админ: архив экземпляра 2 — is_archived = 1, в журнале '
                'copy_archive',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['is_archived'] == 1
                and len(log_rows) == 1 and log_rows[0]['n'] == 1,
                f'код {response.status_code}, {log_rows!r}')
    response = client.post('/admin/copies/2/unarchive', data={
        'csrf_token': token})
    rows = weblib.root_rows(SQL_COPY_ARCHIVED, (2,))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'copy_unarchive', 'copy', 2))
    dblib.check('админ: возврат экземпляра 2 — is_archived = 0, в журнале '
                'copy_unarchive',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['is_archived'] == 0
                and len(log_rows) == 1 and log_rows[0]['n'] == 1,
                f'код {response.status_code}, {log_rows!r}')

    # 4бис. Экземпляр не добавляется по архивной карточке.
    weblib.root_exec(SQL_ARCHIVE_BOOK6)
    rows = weblib.root_rows(SQL_COUNT_COPIES)
    copies_before = rows[0]['n'] if rows else 0
    response = client.post('/admin/copies/add', data={
        'book_id': '6', 'library_id': '3', 'inventory_number': 'Ш2-99',
        'csrf_token': token}, follow_redirects=True)
    dblib.check('админ: архивная карточка — «Карточка не найдена»',
                response.status_code == 200
                and _has_text(response, TEXT_CARD_NOT_FOUND),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_COPY_BY_INVENTORY, ('Ш2-99',))
    rows_count = weblib.root_rows(SQL_COUNT_COPIES)
    dblib.check('админ: экземпляр архивной карточки не создан, счётчик '
                'экземпляров не вырос',
                not rows and len(rows_count) == 1
                and rows_count[0]['n'] == copies_before,
                repr((rows, rows_count)))
    weblib.root_exec(SQL_UNARCHIVE_BOOK6)

    # 5. Карточки выбранной библиотеки и весь каталог без фильтра.
    response = client.get('/admin/books?library_id=2')
    row_revizor = _row(response, 'Ревизор')
    row_prestuplenie = _row(response, 'Преступление и наказание')
    dblib.check('админ: карточки библиотеки 2 — «Ревизор» и «Преступление '
                'и наказание» с действиями',
                response.status_code == 200
                and row_revizor is not None
                and b'/books/2/edit' in row_revizor
                and row_prestuplenie is not None
                and b'/books/5/edit' in row_prestuplenie,
                f'код {response.status_code}')
    response = client.get('/admin/books')
    dblib.check('админ: карточки без фильтра — все семь названий',
                response.status_code == 200
                and all(_has_text(response, title)
                        for title in SEVEN_TITLES),
                f'код {response.status_code}')

    # 6. Редактирование карточки библиотеки 2.
    response = client.post('/admin/books/2/edit', data={
        'title': TITLE_RENAMED, 'isbn': '9785170000002',
        'authors': 'Гоголь Николай Васильевич', 'csrf_token': token})
    dblib.check('админ: изменение карточки 2 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (2,))
    dblib.check('админ: root видит новое название карточки 2',
                len(rows) == 1 and rows[0]['title'] == TITLE_RENAMED,
                repr(rows))

    # 7. Удаление карточки с экземплярами; архив и возврат карточки.
    # Ожидаемая ошибка: ERROR-запись журнала приглушается (задача 12).
    with weblib.quiet(app):
        response = client.post('/admin/books/4/delete',
                               data={'csrf_token': token},
                               follow_redirects=True)
    dblib.check('админ: удаление карточки 4 с экземплярами — сообщение '
                'об экземплярах',
                response.status_code == 200
                and _has_text(response, TEXT_BOOK_HAS_COPIES),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (4,))
    dblib.check('админ: карточка 4 осталась в базе',
                len(rows) == 1, repr(rows))
    response = client.post('/admin/books/6/archive', data={
        'csrf_token': token})
    dblib.check('админ: карточка 6 в архив — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (6,))
    dblib.check('админ: карточка 6 в архиве',
                len(rows) == 1 and rows[0]['is_archived'] == 1,
                repr(rows))
    response = client.post('/admin/books/6/archive', data={
        'csrf_token': token}, follow_redirects=True)
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (6,))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'book_archive', 'book', 6))
    dblib.check('админ: повторная архивация — сообщение, в журнале одна '
                'запись',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_PROCESSED)
                and len(rows) == 1 and rows[0]['is_archived'] == 1
                and len(log_rows) == 1 and log_rows[0]['n'] == 1,
                f'код {response.status_code}, {log_rows!r}')
    response = client.post('/admin/books/6/unarchive', data={
        'csrf_token': token})
    dblib.check('админ: карточка 6 из архива — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (6,))
    dblib.check('админ: карточка 6 вернулась из архива',
                len(rows) == 1 and rows[0]['is_archived'] == 0,
                repr(rows))
    response = client.post('/admin/books/999/archive', data={
        'csrf_token': token})
    dblib.check('админ: архивация несуществующей карточки — 404',
                response.status_code == 404,
                f'код {response.status_code}')

    # 8. Новая карточка для библиотеки 3 с автором.
    response = client.post('/admin/books/new', data={
        'library_id': '3', 'title': NEW_BOOK_TITLE, 'isbn': NEW_BOOK_ISBN,
        'authors': 'Чехов Антон Павлович', 'csrf_token': token})
    dblib.check('админ: новая карточка — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_BOOK_BY_ISBN, (NEW_BOOK_ISBN,))
    dblib.check('админ: root видит карточку «Дядя Ваня» — владелец 3',
                len(rows) == 1 and rows[0]['title'] == NEW_BOOK_TITLE
                and rows[0]['owner_library_id'] == 3,
                repr(rows))
    author_rows = weblib.root_rows(SQL_BOOK_AUTHOR, (
        rows[0]['id'] if rows else 0,))
    dblib.check('админ: у новой карточки автор Чехов',
                len(author_rows) == 1
                and author_rows[0]['last_name'] == NEW_BOOK_AUTHOR,
                repr(author_rows))

    # 9. Заявки А и Б, свободный экземпляр библиотеки 3, список заявок.
    weblib.login(client, ctx, 't_librarian2')
    token_lib2 = weblib.csrf_token(client)
    response = client.post('/librarian/requests/add', data=_request_data(
        token_lib2, 5, 1, today + UNTIL_DAYS))
    dblib.check('админ: заявка А (книга 5) подана — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.login(client, ctx, 't_librarian3')
    token_lib3 = weblib.csrf_token(client)
    response = client.post('/librarian/requests/add', data=_request_data(
        token_lib3, 1, 1, today + UNTIL_DAYS))
    dblib.check('админ: заявка Б (книга 1) подана — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.root_exec(SQL_INSERT_COPY_ROOT)
    rows = weblib.root_rows(SQL_COPY_ID_BY_INVENTORY, ('Ш2-3',))
    copy_sh2_3 = rows[0]['id'] if rows else 0
    rows = weblib.root_rows(SQL_REQUEST_ID_BY_BOOK, (5,))
    request_a = rows[0]['id'] if rows else 0
    rows = weblib.root_rows(SQL_REQUEST_ID_BY_BOOK, (1,))
    request_b = rows[0]['id'] if rows else 0
    weblib.login(client, ctx, 't_admin')
    token = weblib.csrf_token(client)
    response = client.get('/admin/requests')
    row_request_a = _row(response, 'Преступление и наказание')
    dblib.check('админ: список заявок — обе «На рассмотрении», у А '
                'библиотека «Школьная библиотека № 1»',
                response.status_code == 200
                and _has_text(response, STATUS_PENDING)
                and _has_text(response, 'Евгений Онегин')
                and row_request_a is not None
                and TEXT_LIB1.encode('utf-8') in row_request_a,
                f'код {response.status_code}')

    # 10. Свободные экземпляры заявки А: центральный фонд первым.
    response = client.get(f'/admin/requests/{request_a}')
    dblib.check('админ: страница заявки А — «ЦФ-5» (Центральный фонд) '
                'первым, затем «Ш2-3»',
                response.status_code == 200
                and 0 < _pos(response, 'ЦФ-5') < _pos(response, 'Ш2-3')
                and _has_text(response, TEXT_CENTRAL),
                f'код {response.status_code}')

    # 11. Выделение «Ш2-3» при свободном центральном — отказ правила.
    response = client.post(f'/admin/requests/{request_a}/allocate', data={
        'copy_ids': [str(copy_sh2_3)], 'csrf_token': token},
        follow_redirects=True)
    dblib.check('админ: «Сначала выделяются экземпляры центрального фонда»',
                response.status_code == 200
                and _has_text(response, TEXT_CENTRAL_FIRST),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_REQUEST_BY_ID, (request_a,))
    transfers = weblib.root_rows(SQL_TRANSFERS_BY_REQUEST, (request_a,))
    dblib.check('админ: заявка А осталась на рассмотрении, передач нет',
                len(rows) == 1 and rows[0]['status'] == 'pending'
                and not transfers,
                repr((rows, transfers)))

    # 12. Выделение центрального экземпляра 10 — одобрение и передача.
    response = client.post(f'/admin/requests/{request_a}/allocate', data={
        'copy_ids': ['10'], 'csrf_token': token})
    dblib.check('админ: выделение экземпляра 10 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_REQUEST_BY_ID, (request_a,))
    dblib.check('админ: заявка А одобрена, рассмотрел пользователь 102',
                len(rows) == 1 and rows[0]['status'] == 'approved'
                and rows[0]['reviewed_by_app_user_id'] == 102,
                repr(rows))
    transfers = weblib.root_rows(SQL_TRANSFER_BY_COPY, (10,))
    dblib.check('админ: передача экземпляра 10 — заявка А, '
                'date_from = CURDATE(), срок из заявки',
                len(transfers) == 1
                and transfers[0]['request_id'] == request_a
                and transfers[0]['date_from'] == today
                and transfers[0]['date_until'] == today + UNTIL_DAYS,
                repr(transfers))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'request_approve', 'request', request_a))
    dblib.check('админ: в журнале request_approve от пользователя 102',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    response = client.get(f'/admin/requests/{request_a}')
    dblib.check('админ: страница заявки А — статус «Одобрена»',
                response.status_code == 200
                and _has_text(response, STATUS_APPROVED),
                f'код {response.status_code}')
    dblib.check('админ: экземпляр 10 больше не доступен библиотеке 1',
                _issue_count(ctx, 103, 10) == 0,
                'v_copy_for_issue для @lib = 1 не пуст')
    dblib.check('админ: экземпляр 10 доступен библиотеке 2',
                _issue_count(ctx, 101, 10) == 1,
                'v_copy_for_issue для @lib = 2 пуст')

    # 13. Выбрано больше экземпляров, чем запрошено.
    response = client.post(f'/admin/requests/{request_b}/allocate', data={
        'copy_ids': ['2', '3'], 'csrf_token': token}, follow_redirects=True)
    dblib.check('админ: «Выбрано больше экземпляров, чем запрошено»',
                response.status_code == 200
                and _has_text(response, TEXT_TOO_MANY),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_REQUEST_BY_ID, (request_b,))
    transfers = weblib.root_rows(SQL_TRANSFERS_BY_REQUEST, (request_b,))
    dblib.check('админ: заявка Б на рассмотрении, передач нет',
                len(rows) == 1 and rows[0]['status'] == 'pending'
                and not transfers,
                repr((rows, transfers)))

    # 14. Выбран экземпляр на руках — отказ триггера, полный откат.
    # Ожидаемая ошибка: ERROR-запись журнала приглушается (задача 12).
    with weblib.quiet(app):
        response = client.post(f'/admin/requests/{request_b}/allocate', data={
            'copy_ids': ['1'], 'csrf_token': token}, follow_redirects=True)
    dblib.check('админ: «Экземпляр нельзя передать по этой заявке»',
                response.status_code == 200
                and _has_text(response, TEXT_NOT_TRANSFERABLE),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_REQUEST_BY_ID, (request_b,))
    transfers = weblib.root_rows(SQL_TRANSFERS_BY_REQUEST, (request_b,))
    dblib.check('админ: транзакция откатилась — заявка Б на рассмотрении, '
                'передач нет',
                len(rows) == 1 and rows[0]['status'] == 'pending'
                and not transfers,
                repr((rows, transfers)))

    # 15. Отклонение заявки Б; повторные действия.
    response = client.post(f'/admin/requests/{request_b}/reject', data={
        'csrf_token': token})
    dblib.check('админ: отклонение заявки Б — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_REQUEST_BY_ID, (request_b,))
    dblib.check('админ: заявка Б отклонена, рассмотрел пользователь 102',
                len(rows) == 1 and rows[0]['status'] == 'rejected'
                and rows[0]['reviewed_by_app_user_id'] == 102,
                repr(rows))
    response = client.post(f'/admin/requests/{request_b}/reject', data={
        'csrf_token': token}, follow_redirects=True)
    dblib.check('админ: повторное отклонение — «Заявка уже рассмотрена»',
                response.status_code == 200
                and _has_text(response, TEXT_REVIEWED),
                f'код {response.status_code}')
    response = client.post(f'/admin/requests/{request_a}/allocate', data={
        'copy_ids': ['10'], 'csrf_token': token}, follow_redirects=True)
    dblib.check('админ: повторное одобрение заявки А — «Заявка уже '
                'рассмотрена»',
                response.status_code == 200
                and _has_text(response, TEXT_REVIEWED),
                f'код {response.status_code}')

    # 16. Передачи всех библиотек и подтверждение возврата.
    response = client.get('/admin/transfers')
    dblib.check('админ: передачи — экземпляр 10 («ЦФ-5») и передача 1 '
                '(«ЦФ-2»)',
                response.status_code == 200
                and _has_text(response, 'ЦФ-5')
                and _has_text(response, 'ЦФ-2'),
                f'код {response.status_code}')
    response = client.post('/admin/transfers/1/return', data={
        'csrf_token': token})
    dblib.check('админ: возврат передачи 1 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_TRANSFER_BY_ID, (1,))
    dblib.check('админ: root видит returned_at = CURDATE(), '
                'пользователь 102',
                len(rows) == 1 and rows[0]['returned_at'] == today
                and rows[0]['returned_by_app_user_id'] == 102,
                repr(rows))
    response = client.post('/admin/transfers/1/return', data={
        'csrf_token': token}, follow_redirects=True)
    dblib.check('админ: повторный возврат — «Передача уже закрыта»',
                response.status_code == 200
                and _has_text(response, TEXT_TRANSFER_CLOSED),
                f'код {response.status_code}')
    response = client.get('/admin/requests/1')
    dblib.check('админ: страница заявки 1 после возврата — статус '
                '«Возвращена»',
                response.status_code == 200
                and _has_text(response, STATUS_RETURNED),
                f'код {response.status_code}')

    # 17. Читатели всех библиотек; билет по библиотеке читателя.
    response = client.get('/admin/readers?library_id=3')
    dblib.check('админ: читатели библиотеки 3 — Сидоров',
                response.status_code == 200
                and _has_text(response, 'Сидоров')
                and not _has_text(response, 'Иванов'),
                f'код {response.status_code}')
    response = client.post('/admin/readers/2/approve', data={
        'csrf_token': token})
    dblib.check('админ: одобрение читателя 2 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_READER_BY_ID, (2,))
    dblib.check('админ: читатель 2 активен, билет «Б-2-2»',
                len(rows) == 1 and rows[0]['status'] == 'active'
                and rows[0]['ticket_number'] == 'Б-2-2',
                repr(rows))
    response = client.post('/admin/readers/3/block', data={
        'csrf_token': token})
    dblib.check('админ: блокировка читателя 3 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_READER_BY_ID, (3,))
    dblib.check('админ: читатель 3 заблокирован',
                len(rows) == 1 and rows[0]['status'] == 'blocked',
                repr(rows))
    response = client.post('/admin/readers/3/unblock', data={
        'csrf_token': token})
    dblib.check('админ: разблокировка читателя 3 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_READER_BY_ID, (3,))
    dblib.check('админ: читатель 3 снова активен',
                len(rows) == 1 and rows[0]['status'] == 'active',
                repr(rows))

    # 17бис. Ошибка формы редактирования: введённые значения сохраняются,
    # данные в базе не меняются; сброс пароля читателя — запись в журнале.
    response = client.post('/admin/readers/2/edit', data={
        'last_name': '', 'first_name': 'Введённое',
        'patronymic': 'Введённович', 'csrf_token': token})
    rows = weblib.root_rows(SQL_READER_BY_ID, (2,))
    dblib.check('админ: ошибка формы — 200 и введённые значения',
                response.status_code == 200
                and _has_text(response, 'Введённое')
                and _has_text(response, 'Введённович')
                and _has_text(response, 'Укажите фамилию'),
                f'код {response.status_code}')
    dblib.check('админ: ошибка формы — данные читателя не изменились',
                len(rows) == 1 and rows[0]['ticket_number'] == 'Б-2-2',
                repr(rows))
    response = client.post('/admin/readers/1/password', data={
        'password': 'админ-сброс-пароля', 'csrf_token': token})
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'reader_password', 'reader', 1))
    dblib.check('админ: сброс пароля читателя — перенаправление и запись '
                'в журнале',
                response.status_code == 302
                and len(log_rows) == 1 and log_rows[0]['n'] == 1,
                f'код {response.status_code}, {log_rows!r}')

    # 17бис. Сброс пароля длиннее 128 знаков отклоняется (B7 внешнего
    # ревью): серверная проверка, maxlength формы — не защита.
    response = client.post('/admin/readers/1/password', data={
        'password': 'д' * 129, 'csrf_token': token})
    follow = client.get(_location(response))
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'reader_password', 'reader', 1))
    dblib.check('админ: сброс пароля из 129 знаков — отклонён, записи нет',
                response.status_code == 302
                and _has_text(follow, TEXT_PASSWORD_LONG)
                and len(log_rows) == 1 and log_rows[0]['n'] == 1,
                f'код {response.status_code}, {log_rows!r}')

    # 18. Сотрудники: список, блокировка входа, запрет на самого себя.
    response = client.get('/admin/staff')
    dblib.check('админ: восемь сотрудников с логинами, ролями и библиотеками',
                response.status_code == 200
                and all(_has_text(response, login)
                        for login in STAFF_LOGINS)
                and _has_text(response, 'Библиотекарь')
                and _has_text(response, 'Главный администратор')
                and _has_text(response, TEXT_LIB1),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_STAFF_COUNT)
    dblib.check('админ: root видит восемь сотрудников',
                len(rows) == 1 and rows[0]['n'] == 8,
                repr(rows))
    dblib.check('админ: в HTML нет хэшей и шифрованных паролей',
                b'not-a-real-hash' not in response.data,
                'в ответе найден хэш пароля')
    response = client.post('/admin/staff/104/block', data={
        'csrf_token': token})
    dblib.check('админ: блокировка сотрудника 104 — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_STAFF_BY_ID, (104,))
    dblib.check('админ: сотрудник 104 заблокирован',
                len(rows) == 1 and rows[0]['is_blocked'] == 1,
                repr(rows))
    response = weblib.login(client, ctx, 't_librarian3')
    dblib.check('админ: вход t_librarian3 отклонён — «Учётная запись '
                'заблокирована»',
                response.status_code == 200
                and _has_text(response, TEXT_LOGIN_BLOCKED),
                f'код {response.status_code}')
    # Повторная блокировка — сообщение без записи в журнал (задача 12).
    # Неудачный вход t_librarian3 очистил сессию: вход администратора снова.
    weblib.login(client, ctx, 't_admin')
    token = weblib.csrf_token(client)
    response = client.post('/admin/staff/104/block', data={
        'csrf_token': token}, follow_redirects=True)
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'staff_block', 'app_user', 104))
    dblib.check('админ: повторная блокировка — 200 и «Уже заблокирован»',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_BLOCKED),
                f'код {response.status_code}')
    dblib.check('админ: повторная блокировка — в журнале одна запись',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    response = client.post('/admin/staff/104/unblock', data={
        'csrf_token': token})
    dblib.check('админ: разблокировка сотрудника 104 — перенаправление',
                response.status_code == 302
                and _location(response).endswith('/admin/staff'),
                f'код {response.status_code}, адрес {_location(response)}')
    rows = weblib.root_rows(SQL_STAFF_BY_ID, (104,))
    dblib.check('админ: сотрудник 104 разблокирован',
                len(rows) == 1 and rows[0]['is_blocked'] == 0,
                repr(rows))
    # Повторная разблокировка — сообщение без записи в журнал (задача 12).
    response = client.post('/admin/staff/104/unblock', data={
        'csrf_token': token}, follow_redirects=True)
    log_rows = weblib.root_rows(SQL_LOG_ACTION, (
        102, 'staff_unblock', 'app_user', 104))
    dblib.check('админ: повторная разблокировка — 200 и «Уже разблокирован»',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_UNBLOCKED),
                f'код {response.status_code}')
    dblib.check('админ: повторная разблокировка — в журнале одна запись',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    response = weblib.login(client, ctx, 't_librarian3')
    dblib.check('админ: вход t_librarian3 проходит',
                response.status_code == 302,
                f'код {response.status_code}, адрес {_location(response)}')
    weblib.login(client, ctx, 't_admin')
    token = weblib.csrf_token(client)
    response = client.post('/admin/staff/102/block', data={
        'csrf_token': token}, follow_redirects=True)
    dblib.check('админ: блокировка самого себя — «Нельзя заблокировать '
                'собственный вход»',
                response.status_code == 200
                and _has_text(response, TEXT_SELF_BLOCK),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_STAFF_BY_ID, (102,))
    dblib.check('админ: флаг пользователя 102 не изменился',
                len(rows) == 1 and rows[0]['is_blocked'] == 0,
                repr(rows))

    # 19. Журнал действий всех сотрудников и фильтр по сотруднику.
    response = client.get('/admin/log')
    dblib.check('админ: журнал — записи t_admin (copy_add, request_approve)',
                response.status_code == 200
                and _has_text(response, 't_admin')
                and _has_text(response, 'copy_add')
                and _has_text(response, 'request_approve'),
                f'код {response.status_code}')
    response = client.get('/admin/log?user_id=101')
    dblib.check('админ: журнал по user_id=101 — только записи t_librarian2',
                response.status_code == 200
                and _has_text(response, 't_librarian2')
                and _has_text(response, 'request_add')
                and not _has_text(response, 't_admin')
                and not _has_text(response, 'request_approve'),
                f'код {response.status_code}')
