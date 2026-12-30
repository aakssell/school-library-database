# Автор: Кошелева Екатерина
# Проверки фонда и карточек книг библиотекаря (задача 7 плана): дерево
# фонда «Автор → Название → экземпляры», добавление экземпляра по ISBN,
# статусы и архив экземпляра, свои карточки и весь каталог, новая
# карточка, редактирование, архив и удаление.

from __future__ import annotations

from datetime import date

from werkzeug.test import TestResponse

import dblib
import weblib
from webapp.labels import loan_status

# SQL-константы проверок: состояние базы читается от root, страницы
# приложения проверяются через клиент t_librarian2 (библиотека 2).
SQL_COPY_BY_INVENTORY = "SELECT * FROM copy WHERE inventory_number = %s"
SQL_COPY_BY_ID = "SELECT status, is_archived FROM copy WHERE id = %s"
SQL_COUNT_COPIES = "SELECT COUNT(*) AS n FROM copy"
SQL_BOOK_BY_ID = "SELECT * FROM book WHERE id = %s"
# Сид-передача экземпляра 4 (книга 2) открыта: с открытой передачей
# карточку архивировать нельзя (B4 внешнего ревью) — передача закрывается
# перед проверкой архивации карточки (проверяется механика архива,
# а не запрет при передаче).
SQL_CLOSE_SEED_TRANSFER = "UPDATE transfer SET returned_at = CURDATE() WHERE id = 1"
SQL_BOOK_BY_TITLE = "SELECT * FROM book WHERE title = %s"
SQL_BOOK_AUTHORS = """SELECT a.last_name, a.first_name, a.patronymic
    FROM book_author ba JOIN author a ON a.id = ba.author_id
    WHERE ba.book_id = %s ORDER BY a.last_name, a.first_name"""
SQL_AUTHOR_BY_NAME = "SELECT id FROM author WHERE last_name = %s"
SQL_LOG_COPY_ADD = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = 101 AND action = 'copy_add' AND entity = 'copy'
      AND entity_id = %s"""
SQL_LOG_BOOK_ADD = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = 101 AND action = 'book_add' AND entity = 'book'
      AND entity_id = %s"""
SQL_LOG_BOOK_ARCHIVE = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = 101 AND action = 'book_archive' AND entity = 'book'
      AND entity_id = %s"""
SQL_LOG_COPY_ACTION = """SELECT COUNT(*) AS n FROM action_log
    WHERE app_user_id = 101 AND action = %s AND entity = 'copy'
      AND entity_id = %s"""

# Тексты страниц фонда и карточек, которые проверяет задача 7.
TEXT_NO_AUTHOR = 'Без автора'
TEXT_ISBN_INVALID = 'ISBN должен содержать 13 знаков'
TEXT_CARD_NOT_FOUND = 'Карточка не найдена'
TEXT_CREATE_CARD = 'Создать карточку с этим ISBN'
TEXT_DUP_INVENTORY = 'Запись с таким значением уже существует'
TEXT_DUP_ISBN = 'Карточка с таким ISBN уже существует'
TEXT_BOOK_HAS_COPIES = ('У карточки есть экземпляры. '
                        'Её можно архивировать, но не удалять')
TEXT_OWN_SECTION = 'Карточки нашей библиотеки'
TEXT_ALL_SECTION = 'Все библиотеки'
TEXT_ALREADY_PROCESSED = 'Уже обработано'
TEXT_TRANSFERRED = 'Передана'
TEXT_TO_LIB2 = 'Школьная библиотека № 2'
TRANSFER_UNTIL = '01.02.2027'

# Названия всех семи карточек тестовых данных.
SEVEN_TITLES = ('Евгений Онегин', 'Ревизор', 'Отцы и дети', 'Война и мир',
                'Преступление и наказание', 'Капитанская дочка',
                'Словарь иностранных слов')

# Новое название карточки 2 после редактирования (проверка 12).
TITLE_RENAMED = 'Ревизор. Драматическая поэма'


def _has_text(response: TestResponse, text: str) -> bool:
    """Русский текст присутствует в ответе."""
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


def run(ctx: dict) -> None:
    """Прогон проверок фонда и карточек книг библиотекаря."""
    app = weblib.make_app(ctx)
    client = weblib.client(app)
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)

    # 0. Статус возвращённой выдачи (чистая функция, задачи 7–9).
    dblib.check('фонд: loan_status возвращённой — «Возвращена 20.12.2026»',
                loan_status(date(2027, 1, 1), date(2026, 12, 20))
                == 'Возвращена 20.12.2026',
                repr(loan_status(date(2027, 1, 1), date(2026, 12, 20))))

    # 1. Фонд библиотеки 2: свои экземпляры есть, чужих нет.
    response = client.get('/librarian/copies')
    dblib.check('фонд: страница фонда — код 200',
                response.status_code == 200,
                f'код {response.status_code}')
    dblib.check('фонд: свои экземпляры «Ш1-1», «Ш1-2», «Ш1-3»',
                _has_text(response, 'Ш1-1') and _has_text(response, 'Ш1-2')
                and _has_text(response, 'Ш1-3'),
                'экземпляры не найдены')
    dblib.check('фонд: чужих «ЦФ-1» и «Ш2-1» нет',
                not _has_text(response, 'ЦФ-1')
                and not _has_text(response, 'Ш2-1'),
                'показаны чужие экземпляры')

    # 2. Дерево: книги под своими авторами, авторы по алфавиту.
    dblib.check('фонд: «Ревизор» под заголовком «Гоголь Николай Васильевич»',
                0 < _pos(response, 'Гоголь Николай Васильевич')
                < _pos(response, 'Ревизор'),
                'книга не под заголовком Гоголя')
    dblib.check(
        'фонд: «Евгений Онегин» под заголовком «Пушкин Александр Сергеевич»',
        0 < _pos(response, 'Пушкин Александр Сергеевич')
        < _pos(response, 'Евгений Онегин'),
        'книга не под заголовком Пушкина')
    dblib.check('фонд: авторы по алфавиту — Гоголь, Достоевский, Пушкин',
                0 < _pos(response, 'Гоголь') < _pos(response, 'Достоевский')
                < _pos(response, 'Пушкин'),
                'порядок авторов неверен')

    # 2бис. Переданный экземпляр 4 в фонде владельца (задача 12):
    # пометка «Передана» и принимающая библиотека с датой.
    weblib.login(client, ctx, 't_librarian1')
    response = client.get('/librarian/copies')
    row_cf2 = _row(response, 'ЦФ-2')
    dblib.check('фонд: у t_librarian1 экземпляр 4 «ЦФ-2» — «Передана» '
                'библиотеке № 2 до 01.02.2027',
                response.status_code == 200
                and row_cf2 is not None
                and TEXT_TRANSFERRED.encode('utf-8') in row_cf2
                and TEXT_TO_LIB2.encode('utf-8') in row_cf2
                and TRANSFER_UNTIL.encode('utf-8') in row_cf2,
                f'код {response.status_code}')
    weblib.login(client, ctx, 't_librarian2')
    token = weblib.csrf_token(client)

    # 3. Добавление экземпляра по ISBN карточки 1.
    response = client.get('/librarian/copies/add?isbn=9785170000001')
    dblib.check('фонд: поиск по ISBN показал карточку «Евгений Онегин»',
                response.status_code == 200
                and _has_text(response, 'Евгений Онегин'),
                f'код {response.status_code}')
    response = client.post('/librarian/copies/add', data={
        'book_id': '1', 'inventory_number': 'Ш1-9', 'csrf_token': token})
    dblib.check('фонд: добавление экземпляра — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_COPY_BY_INVENTORY, ('Ш1-9',))
    dblib.check('фонд: root видит экземпляр «Ш1-9» — книга 1, владелец 2, '
                'available',
                len(rows) == 1 and rows[0]['book_id'] == 1
                and rows[0]['owner_library_id'] == 2
                and rows[0]['status'] == 'available',
                repr(rows))
    new_copy_id = rows[0]['id'] if rows else 0
    log_rows = weblib.root_rows(SQL_LOG_COPY_ADD, (new_copy_id,))
    dblib.check('фонд: в журнале copy_add от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))

    # 4. Повторный инвентарный номер: ошибка, число экземпляров то же.
    # Ожидаемая ошибка: ERROR-запись журнала приглушается (задача 12).
    with weblib.quiet(app):
        response = client.post('/librarian/copies/add', data={
            'book_id': '1', 'inventory_number': 'Ш1-9',
            'csrf_token': token}, follow_redirects=True)
    dblib.check('фонд: повторный номер — «Запись с таким значением уже '
                'существует»',
                response.status_code == 200
                and _has_text(response, TEXT_DUP_INVENTORY),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_COUNT_COPIES)
    dblib.check('фонд: число экземпляров не изменилось (11)',
                len(rows) == 1 and rows[0]['n'] == 11,
                repr(rows))

    # 5. Ненайденный ISBN и неверная длина.
    response = client.get('/librarian/copies/add?isbn=9780000000000')
    dblib.check('фонд: ненайденный ISBN — «Карточка не найдена»',
                response.status_code == 200
                and _has_text(response, TEXT_CARD_NOT_FOUND),
                f'код {response.status_code}')
    dblib.check('фонд: ссылка «Создать карточку с этим ISBN»',
                _has_text(response, TEXT_CREATE_CARD)
                and _has_text(response, '/librarian/books/new?isbn=9780000000000'),
                'ссылка на создание карточки не найдена')
    response = client.get('/librarian/copies/add?isbn=12')
    dblib.check('фонд: короткий ISBN — «ISBN должен содержать 13 знаков»',
                response.status_code == 200
                and _has_text(response, TEXT_ISBN_INVALID),
                f'код {response.status_code}')

    # 6. Статусы своего экземпляра: lost и обратно available.
    response = client.post('/librarian/copies/2/status',
                           data={'status': 'lost', 'csrf_token': token})
    rows = weblib.root_rows(SQL_COPY_BY_ID, (2,))
    dblib.check('фонд: смена статуса экземпляра 2 на lost',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['status'] == 'lost',
                f'код {response.status_code}, {rows!r}')
    log_rows = weblib.root_rows(SQL_LOG_COPY_ACTION, ('copy_status', 2))
    dblib.check('фонд: в журнале copy_status от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    response = client.post('/librarian/copies/2/status',
                           data={'status': 'available', 'csrf_token': token})
    rows = weblib.root_rows(SQL_COPY_BY_ID, (2,))
    dblib.check('фонд: возврат статуса экземпляра 2 — available',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['status'] == 'available',
                f'код {response.status_code}, {rows!r}')

    # 6бис. Повторная смена статуса — «Уже обработано», а не 404 (задача 12).
    response = client.post('/librarian/copies/2/status',
                           data={'status': 'available', 'csrf_token': token},
                           follow_redirects=True)
    rows = weblib.root_rows(SQL_COPY_BY_ID, (2,))
    dblib.check('фонд: повторная смена статуса — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_PROCESSED)
                and len(rows) == 1 and rows[0]['status'] == 'available',
                f'код {response.status_code}, {rows!r}')

    # 7. Архив экземпляра и возврат.
    response = client.post('/librarian/copies/2/archive',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_COPY_BY_ID, (2,))
    dblib.check('фонд: архив экземпляра — is_archived = 1',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['is_archived'] == 1,
                f'код {response.status_code}, {rows!r}')
    log_rows = weblib.root_rows(SQL_LOG_COPY_ACTION, ('copy_archive', 2))
    dblib.check('фонд: в журнале copy_archive от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))
    response = client.post('/librarian/copies/2/archive',
                           data={'csrf_token': token},
                           follow_redirects=True)
    rows = weblib.root_rows(SQL_COPY_BY_ID, (2,))
    dblib.check('фонд: повторная архивация экземпляра — 200 и сообщение',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_PROCESSED)
                and len(rows) == 1 and rows[0]['is_archived'] == 1,
                f'код {response.status_code}, {rows!r}')
    response = client.post('/librarian/copies/2/unarchive',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_COPY_BY_ID, (2,))
    dblib.check('фонд: возврат из архива — is_archived = 0',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['is_archived'] == 0,
                f'код {response.status_code}, {rows!r}')
    log_rows = weblib.root_rows(SQL_LOG_COPY_ACTION, ('copy_unarchive', 2))
    dblib.check('фонд: в журнале copy_unarchive от пользователя 101',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))

    # 8. Чужой экземпляр (1 «ЦФ-1», выдан читательнице библиотеки 1):
    # 404, статус on_loan не меняется.
    response = client.post('/librarian/copies/1/status',
                           data={'status': 'lost', 'csrf_token': token})
    rows = weblib.root_rows(SQL_COPY_BY_ID, (1,))
    dblib.check('фонд: чужой экземпляр — 404, статус не изменился',
                response.status_code == 404
                and len(rows) == 1 and rows[0]['status'] == 'on_loan',
                f'код {response.status_code}, {rows!r}')
    response = client.post('/librarian/copies/1/archive',
                           data={'csrf_token': token})
    dblib.check('фонд: архивация чужого экземпляра — 404',
                response.status_code == 404,
                f'код {response.status_code}')

    # 9. Карточки: свои и весь каталог.
    response = client.get('/librarian/books')
    dblib.check('карточки: страница карточек — код 200',
                response.status_code == 200,
                f'код {response.status_code}')
    all_pos = _pos(response, TEXT_ALL_SECTION)
    dblib.check('карточки: есть разделы «Карточки нашей библиотеки» и '
                '«Все библиотеки»',
                0 < _pos(response, TEXT_OWN_SECTION) < all_pos,
                'заголовки разделов не найдены')
    own_part = response.data[:all_pos]
    all_part = response.data[all_pos:]
    dblib.check('карточки: свои «Ревизор» и «Преступление и наказание», '
                '«Война и мир» нет',
                'Ревизор'.encode('utf-8') in own_part
                and 'Преступление и наказание'.encode('utf-8') in own_part
                and 'Война и мир'.encode('utf-8') not in own_part,
                'состав своих карточек неверен')
    dblib.check('карточки: в разделе «Все библиотеки» все семь названий',
                all(title.encode('utf-8') in all_part
                    for title in SEVEN_TITLES),
                'не все названия найдены')

    # 9бис. Фильтр q: совпадения по названию и по автору (задача 12).
    response = client.get('/librarian/books?q=Онегин')
    dblib.check('карточки: q=Онегин — только «Евгений Онегин»',
                response.status_code == 200
                and _has_text(response, 'Евгений Онегин')
                and not _has_text(response, 'Ревизор')
                and not _has_text(response, 'Война и мир'),
                f'код {response.status_code}')
    response = client.get('/librarian/books?q=Гоголь')
    dblib.check('карточки: q=Гоголь — «Ревизор» по автору',
                response.status_code == 200
                and _has_text(response, 'Ревизор')
                and not _has_text(response, 'Евгений Онегин'),
                f'код {response.status_code}')

    # 10. Новая карточка с двумя авторами.
    response = client.post('/librarian/books/new', data={
        'title': 'Мцыри', 'isbn': '9785170000009',
        'authors': 'Лермонтов Михаил Юрьевич\nПушкин Александр Сергеевич',
        'csrf_token': token})
    dblib.check('карточки: новая карточка — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_BOOK_BY_TITLE, ('Мцыри',))
    dblib.check('карточки: root видит «Мцыри» — владелец 2, ISBN 9785170000009',
                len(rows) == 1 and rows[0]['owner_library_id'] == 2
                and rows[0]['isbn'] == '9785170000009',
                repr(rows))
    mcyri_id = rows[0]['id'] if rows else 0
    links = weblib.root_rows(SQL_BOOK_AUTHORS, (mcyri_id,))
    dblib.check('карточки: у «Мцыри» две связи с авторами',
                len(links) == 2, repr(links))
    author_rows = weblib.root_rows(SQL_AUTHOR_BY_NAME, ('Лермонтов',))
    dblib.check('карточки: автор Лермонтов создан',
                len(author_rows) == 1, repr(author_rows))
    log_rows = weblib.root_rows(SQL_LOG_BOOK_ADD, (mcyri_id,))
    dblib.check('карточки: в журнале book_add',
                len(log_rows) == 1 and log_rows[0]['n'] == 1,
                repr(log_rows))

    # 11. Повторный ISBN и неверная длина.
    # Ожидаемая ошибка: ERROR-запись журнала приглушается (задача 12).
    with weblib.quiet(app):
        response = client.post('/librarian/books/new', data={
            'title': 'Демон', 'isbn': '9785170000009',
            'authors': 'Лермонтов Михаил Юрьевич', 'csrf_token': token},
            follow_redirects=True)
    dblib.check('карточки: повторный ISBN — «Карточка с таким ISBN уже '
                'существует»',
                response.status_code == 200
                and _has_text(response, TEXT_DUP_ISBN),
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_BOOK_BY_TITLE, ('Демон',))
    dblib.check('карточки: карточки с повторным ISBN не создано (откат)',
                len(rows) == 0, repr(rows))
    response = client.post('/librarian/books/new', data={
        'title': 'Демон', 'isbn': '978517000000',
        'authors': '', 'csrf_token': token}, follow_redirects=True)
    dblib.check('карточки: ISBN из 12 цифр — «ISBN должен содержать 13 знаков»',
                response.status_code == 200
                and _has_text(response, TEXT_ISBN_INVALID),
                f'код {response.status_code}')

    # 12. Редактирование своей карточки.
    response = client.post('/librarian/books/2/edit', data={
        'title': TITLE_RENAMED, 'isbn': '9785170000002',
        'authors': 'Гоголь Николай Васильевич', 'csrf_token': token})
    dblib.check('карточки: редактирование — перенаправление',
                response.status_code == 302,
                f'код {response.status_code}')
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (2,))
    dblib.check('карточки: root видит новое название карточки 2',
                len(rows) == 1 and rows[0]['title'] == TITLE_RENAMED,
                repr(rows))
    links = weblib.root_rows(SQL_BOOK_AUTHORS, (2,))
    dblib.check('карточки: связь карточки 2 с Гоголем сохранена',
                len(links) == 1 and links[0]['last_name'] == 'Гоголь',
                repr(links))
    response = client.post('/librarian/books/2/edit', data={
        'title': TITLE_RENAMED, 'isbn': '9785170000002',
        'authors': '', 'csrf_token': token})
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (2,))
    links = weblib.root_rows(SQL_BOOK_AUTHORS, (2,))
    dblib.check('карточки: пустой список авторов — связей не осталось',
                response.status_code == 302
                and len(rows) == 1 and len(links) == 0,
                f'код {response.status_code}, {links!r}')
    response = client.get('/catalog')
    dblib.check('карточки: карточка 2 в каталоге под «Без автора»',
                0 < _pos(response, TEXT_NO_AUTHOR)
                < _pos(response, TITLE_RENAMED),
                'книга не под заголовком «Без автора»')

    # 13. Чужая карточка: 404, название не меняется.
    response = client.post('/librarian/books/1/edit', data={
        'title': 'Чужое название', 'isbn': '9785170000001',
        'authors': 'Пушкин Александр Сергеевич', 'csrf_token': token})
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (1,))
    dblib.check('карточки: чужая карточка — 404, название не изменилось',
                response.status_code == 404
                and len(rows) == 1 and rows[0]['title'] == 'Евгений Онегин',
                f'код {response.status_code}, {rows!r}')

    # 14. Архив карточки: нет в каталоге, после возврата — снова есть.
    weblib.root_exec(SQL_CLOSE_SEED_TRANSFER)
    response = client.post('/librarian/books/2/archive',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (2,))
    dblib.check('карточки: архив карточки — is_archived = 1',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['is_archived'] == 1,
                f'код {response.status_code}, {rows!r}')
    response = client.get('/catalog')
    dblib.check('карточки: архивной карточки нет в каталоге',
                not _has_text(response, TITLE_RENAMED),
                'карточка показывается в каталоге')
    response = client.post('/librarian/books/2/archive',
                           data={'csrf_token': token},
                           follow_redirects=True)
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (2,))
    log_rows = weblib.root_rows(SQL_LOG_BOOK_ARCHIVE, (2,))
    dblib.check('карточки: повторная архивация — сообщение, в журнале одна '
                'запись',
                response.status_code == 200
                and _has_text(response, TEXT_ALREADY_PROCESSED)
                and len(rows) == 1 and rows[0]['is_archived'] == 1
                and len(log_rows) == 1 and log_rows[0]['n'] == 1,
                f'код {response.status_code}, {log_rows!r}')
    response = client.post('/librarian/books/2/unarchive',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (2,))
    dblib.check('карточки: возврат из архива — is_archived = 0',
                response.status_code == 302
                and len(rows) == 1 and rows[0]['is_archived'] == 0,
                f'код {response.status_code}, {rows!r}')
    response = client.get('/catalog')
    dblib.check('карточки: после разархивирования карточка снова в каталоге',
                _has_text(response, TITLE_RENAMED),
                'карточка не показывается в каталоге')

    # 15. Удаление: без экземпляров — да, с экземплярами — отказ.
    response = client.post(f'/librarian/books/{mcyri_id}/delete',
                           data={'csrf_token': token})
    rows = weblib.root_rows(SQL_BOOK_BY_TITLE, ('Мцыри',))
    dblib.check('карточки: карточка «Мцыри» без экземпляров удаляется',
                response.status_code == 302 and len(rows) == 0,
                f'код {response.status_code}, {rows!r}')
    # Ожидаемая ошибка: ERROR-запись журнала приглушается (задача 12).
    with weblib.quiet(app):
        response = client.post('/librarian/books/2/delete',
                               data={'csrf_token': token},
                               follow_redirects=True)
    rows = weblib.root_rows(SQL_BOOK_BY_ID, (2,))
    dblib.check('карточки: карточка 2 с экземплярами не удалилась',
                len(rows) == 1, repr(rows))
    dblib.check('карточки: сообщение «У карточки есть экземпляры…»',
                response.status_code == 200
                and _has_text(response, TEXT_BOOK_HAS_COPIES),
                f'код {response.status_code}')
