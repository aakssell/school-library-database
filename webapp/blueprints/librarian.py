# Автор: Кошелева Екатерина
"""Чертёж librarian: фонд и карточки книг (задача 7), читатели (задача 8),
выдачи и должники (задача 9), заявки, передачи и журналы (задача 10)."""

from __future__ import annotations

import re
from datetime import date, timedelta

import mysql.connector
from flask import (Blueprint, Response, abort, current_app, flash, redirect,
                   render_template, request, url_for)
from mysql.connector import MySQLConnection
from werkzeug.security import generate_password_hash

from webapp import db
from webapp.auth import (current_user, get_db, role_required,
                         validate_credentials)
from webapp.labels import (COPY_STATUS, NOTIFICATION_TYPE, READER_STATUS,
                           loan_status, plural_days, request_status)

bp = Blueprint('librarian', __name__)

# --- Фонд: дерево «Автор → Название → экземпляры» ---

SQL_COPIES_INFO = """
SELECT * FROM v_copy_own_info
ORDER BY is_archived, book_title, inventory_number"""
SQL_CATALOG = "SELECT * FROM v_catalog"
SQL_LIBRARIES = "SELECT id, name FROM v_library"

# --- Экземпляры ---

SQL_BOOK_BY_ISBN = "SELECT * FROM v_book_all WHERE isbn = %s"
SQL_BOOK_BY_ID = "SELECT * FROM v_book_all WHERE id = %s"
SQL_INSERT_COPY = """INSERT INTO v_copy_own (book_id, owner_library_id, inventory_number)
    VALUES (%s, cur_lib(), %s)"""
SQL_COPY_OWN_BY_ID = "SELECT id FROM v_copy_own_info WHERE id = %s"
SQL_UPDATE_COPY_STATUS = "UPDATE v_copy_own SET status = %s WHERE id = %s"
SQL_UPDATE_COPY_ARCHIVED = "UPDATE v_copy_own SET is_archived = %s WHERE id = %s"

# --- Карточки книг ---

SQL_BOOKS_OWN = "SELECT * FROM v_book_own ORDER BY is_archived, title"
SQL_BOOKS_ALL = "SELECT * FROM v_book_all ORDER BY title"
SQL_BOOK_OWN_BY_ID = "SELECT * FROM v_book_own WHERE id = %s"
SQL_INSERT_BOOK = """INSERT INTO v_book_own (title, isbn, owner_library_id)
    VALUES (%s, %s, cur_lib())"""
SQL_UPDATE_BOOK = "UPDATE v_book_own SET title = %s, isbn = %s WHERE id = %s"
SQL_UPDATE_BOOK_ARCHIVED = "UPDATE v_book_own SET is_archived = %s WHERE id = %s"
SQL_DELETE_BOOK = "DELETE FROM v_book_own WHERE id = %s"

# --- Авторы ---

SQL_AUTHOR_ID = """
SELECT id FROM v_author
    WHERE last_name = %s AND first_name = %s AND patronymic <=> %s"""
SQL_INSERT_AUTHOR = """INSERT INTO v_author (last_name, first_name, patronymic)
    VALUES (%s, %s, %s)"""
SQL_BOOK_AUTHORS = """SELECT a.last_name, a.first_name, a.patronymic
    FROM v_book_author ba JOIN v_author a ON a.id = ba.author_id
    WHERE ba.book_id = %s
    ORDER BY a.last_name, a.first_name, a.patronymic"""
SQL_DELETE_BOOK_AUTHORS = "DELETE FROM v_book_author WHERE book_id = %s"
SQL_INSERT_BOOK_AUTHOR = "INSERT INTO v_book_author (book_id, author_id) VALUES (%s, %s)"

# --- Читатели ---

SQL_READERS = """
SELECT r.id, r.last_name, r.first_name, r.patronymic, r.ticket_number, r.status,
       u.id AS app_user_id, u.login, u.is_blocked
FROM v_reader r
LEFT JOIN v_app_user_reader_own u ON u.reader_id = r.id
WHERE (%s IS NULL OR r.status = %s)
ORDER BY r.last_name, r.first_name, r.id"""
SQL_READER_BY_ID = """
SELECT r.id, r.last_name, r.first_name, r.patronymic, r.ticket_number, r.status,
       u.id AS app_user_id, u.login, u.is_blocked
FROM v_reader r
LEFT JOIN v_app_user_reader_own u ON u.reader_id = r.id
WHERE r.id = %s"""
SQL_INSERT_READER = """INSERT INTO v_reader (last_name, first_name, patronymic,
                      library_id, ticket_number, status)
    VALUES (%s, %s, %s, cur_lib(), %s, %s)"""
SQL_INSERT_READER_USER = """INSERT INTO v_app_user_reader_own
    (login, password_hash, role, library_id, reader_id, is_blocked)
    VALUES (%s, %s, 'reader', NULL, %s, 0)"""
SQL_UPDATE_READER = """UPDATE v_reader
    SET last_name = %s, first_name = %s, patronymic = %s
    WHERE id = %s"""
SQL_UPDATE_READER_APPROVE = """UPDATE v_reader SET status = 'active',
    ticket_number = %s
    WHERE id = %s AND status = 'pending'"""
SQL_UPDATE_READER_REJECT = """UPDATE v_reader SET status = 'rejected'
    WHERE id = %s AND status = 'pending'"""
SQL_UPDATE_READER_BLOCK = "UPDATE v_reader SET status = 'blocked' WHERE id = %s"
SQL_UPDATE_READER_UNBLOCK = """UPDATE v_reader
    SET status = IF(ticket_number IS NULL, 'pending', 'active')
    WHERE id = %s AND status = 'blocked'"""
SQL_UPDATE_READER_USER_BLOCKED = """UPDATE v_app_user_reader_own
    SET is_blocked = %s WHERE reader_id = %s"""
SQL_UPDATE_READER_USER_PASSWORD = """UPDATE v_app_user_reader_own
    SET password_hash = %s WHERE reader_id = %s"""
SQL_READER_LOANS = """SELECT * FROM v_loan_info WHERE reader_id = %s
    ORDER BY return_date IS NULL DESC, due_date, id"""

# --- Выдачи и должники ---

SQL_LOANS_OVERDUE = """
SELECT *, DATEDIFF(CURDATE(), due_date) AS days_overdue FROM v_loan_info
    WHERE return_date IS NULL AND due_date < CURDATE() ORDER BY due_date, id"""
SQL_LOANS_OPEN = """SELECT * FROM v_loan_info WHERE return_date IS NULL
    ORDER BY due_date, id"""
SQL_LOANS_RETURNED = """SELECT * FROM v_loan_info WHERE return_date IS NOT NULL
    ORDER BY return_date DESC, id"""
SQL_LOANS_ALL = """SELECT * FROM v_loan_info
    ORDER BY return_date IS NULL DESC, due_date, id"""
SQL_LOANS_BY_READER = """
SELECT * FROM v_loan_info WHERE reader_id = %s
    ORDER BY return_date IS NULL DESC, due_date, id"""
SQL_READERS_ACTIVE = """
SELECT id, last_name, first_name, patronymic FROM v_reader
    WHERE status = 'active' ORDER BY last_name, first_name"""
SQL_READER_ACTIVE_ID = "SELECT id FROM v_reader WHERE id = %s AND status = 'active'"
SQL_COPY_ISSUABLE_ID = "SELECT id FROM v_copy_for_issue WHERE id = %s"
SQL_COPIES_FOR_ISSUE = """
SELECT c.id, c.inventory_number, b.title
FROM v_copy_for_issue c JOIN v_book_all b ON b.id = c.book_id
ORDER BY b.title, c.inventory_number"""
SQL_INSERT_LOAN = """INSERT INTO v_loan (copy_id, reader_id, loan_date,
                      due_date, issued_by_app_user_id)
    VALUES (%s, %s, CURDATE(), %s, %s)"""
SQL_RETURN_LOAN = """UPDATE v_loan SET return_date = CURDATE()
    WHERE id = %s AND return_date IS NULL"""
SQL_LOAN_BY_ID = "SELECT id, due_date, return_date FROM v_loan WHERE id = %s"
SQL_EXTEND_LOAN = """UPDATE v_loan SET due_date = %s
    WHERE id = %s AND return_date IS NULL"""
SQL_TRANSFERS_OVERDUE = """
SELECT t.*, DATEDIFF(CURDATE(), t.date_until) AS days_overdue,
       l.name AS to_library_name
FROM v_transfer_out t JOIN v_library l ON l.id = t.transferred_to_library_id
WHERE t.returned_at IS NULL AND t.date_until < CURDATE()
ORDER BY t.date_until, t.id"""

# --- Заявки, передачи, журналы ---

SQL_REQUESTS_INFO = "SELECT * FROM v_request_info ORDER BY created_at DESC, id"
# created_at задаётся явно (CURDATE()): у столбца нет значения по умолчанию,
# а ограничение date_until > created_at сходится с проверкой приложения
# «срок позже сегодняшней даты».
SQL_INSERT_REQUEST = """INSERT INTO v_request (requester_library_id, book_id,
    quantity, date_until, created_by_app_user_id, created_at)
    VALUES (cur_lib(), %s, %s, %s, %s, CURDATE())"""
SQL_TRANSFERS_IN = "SELECT * FROM v_transfer_in ORDER BY date_until, id"
SQL_TRANSFERS_OUT = """SELECT t.*, l.name AS to_library_name
FROM v_transfer_out t JOIN v_library l ON l.id = t.transferred_to_library_id
ORDER BY t.returned_at IS NULL DESC, t.date_until, t.id"""
SQL_RETURN_TRANSFER = """UPDATE v_transfer_return
    SET returned_at = CURDATE(), returned_by_app_user_id = %s
    WHERE id = %s AND returned_at IS NULL"""
SQL_TRANSFER_OUT_BY_ID = "SELECT id FROM v_transfer_out WHERE id = %s"
SQL_NOTIFICATIONS = "SELECT * FROM v_notification ORDER BY is_read, created_on DESC, id DESC"
SQL_LOG_OWN = "SELECT * FROM v_action_log_own ORDER BY performed_at DESC, id"

# Нецифровые знаки (дефисы, пробелы) отбрасываются из введённого ISBN.
_ISBN_NOT_DIGIT = re.compile(r'\D')

# Русские тексты страниц фонда и карточек.
TEXT_ISBN_INVALID = 'ISBN должен содержать 13 знаков'
TEXT_NO_AUTHOR = 'Без автора'
TEXT_CARD_NOT_FOUND = 'Карточка не найдена'
TEXT_DUP_ISBN = 'Карточка с таким ISBN уже существует'
TEXT_BOOK_HAS_COPIES = ('У карточки есть экземпляры. '
                        'Её можно архивировать, но не удалять')
TEXT_TITLE_REQUIRED = 'Укажите название'
TEXT_INVENTORY_REQUIRED = 'Укажите инвентарный номер'
TEXT_AUTHORS_FORMAT = ('Каждый автор — строка «Фамилия Имя Отчество» '
                       '(отчество можно опустить)')
TEXT_ALREADY_PROCESSED = 'Уже обработано'

# Сообщения об успешных действиях.
MSG_COPY_ADDED = 'Экземпляр добавлен'
MSG_BOOK_CREATED = 'Карточка создана'
MSG_BOOK_EDITED = 'Карточка изменена'
MSG_BOOK_DELETED = 'Карточка удалена'
MSG_READER_ADDED = 'Читатель добавлен'
MSG_READER_EDITED = 'Читатель изменён'
MSG_READER_APPROVED = 'Читатель одобрен, билет присвоен'
MSG_READER_REJECTED = 'Читатель отклонён'
MSG_READER_BLOCKED = 'Читатель заблокирован'
MSG_READER_UNBLOCKED = 'Читатель разблокирован'
MSG_READER_PASSWORD = 'Пароль входа изменён'

# Русские тексты страниц читателей.
TEXT_LAST_NAME_REQUIRED = 'Укажите фамилию'
TEXT_FIRST_NAME_REQUIRED = 'Укажите имя'
TEXT_PASSWORD_SHORT = 'Пароль — не менее 8 знаков'
TEXT_PASSWORD_LONG = 'Пароль — не более 128 знаков'
TEXT_READER_ALREADY = 'Читатель уже обработан'
TEXT_READER_NO_ACCOUNT = 'У читателя нет учётной записи для входа'

# Русские тексты страниц выдач и должников.
TEXT_READER_NOT_ACTIVE = 'Читатель не найден среди активных читателей библиотеки'
TEXT_COPY_NOT_ISSUABLE = 'Экземпляр недоступен для выдачи'
TEXT_DUE_REQUIRED = 'Укажите срок возврата'
TEXT_DUE_BEFORE_TODAY = 'Срок возврата не может быть раньше даты выдачи'
TEXT_NEW_DUE_REQUIRED = 'Укажите новый срок'
TEXT_DUE_NOT_LATER = 'Новый срок должен быть позже текущего'
TEXT_LOAN_RETURNED = 'Книга уже возвращена'
TEXT_LOAN_CLOSED = 'Выдача уже закрыта'

# Сообщения об успешных действиях с выдачами.
MSG_LOAN_ISSUED = 'Выдача оформлена'
MSG_LOAN_RETURNED = 'Возврат принят'
MSG_LOAN_EXTENDED = 'Срок возврата продлён'

# Русские тексты страниц заявок, передач и журналов.
TEXT_QUANTITY_POSITIVE = 'Количество должно быть больше нуля'
TEXT_DATE_REQUIRED = 'Укажите срок пользования'
TEXT_DATE_IN_PAST = 'Срок пользования должен быть позже сегодняшней даты'

# Сообщения об успешных действиях с заявками и передачами.
MSG_REQUEST_ADDED = 'Заявка подана'
MSG_TRANSFER_RETURNED = 'Возврат передачи подтверждён'
TEXT_TRANSFER_CLOSED = 'Передача уже закрыта'

# Фильтры списка выдач: имя параметра — SQL-константа (без склейки WHERE);
# запрос с reader_id имеет приоритет над фильтром.
_LOAN_FILTERS = {
    'all': SQL_LOANS_ALL,
    'open': SQL_LOANS_OPEN,
    'overdue': SQL_LOANS_OVERDUE,
    'returned': SQL_LOANS_RETURNED,
}
_LOAN_FILTER_LABELS = {
    'all': 'Все',
    'open': 'Открытые',
    'overdue': 'Просроченные',
    'returned': 'Возвращённые',
}

# Срок выдачи по умолчанию в форме оформления.
_DEFAULT_LOAN_DAYS = 14


# --- Фонд ---


@bp.route('/librarian/copies')
@role_required('librarian')
def copies() -> str:
    """Фонд библиотеки деревом «Автор → Название → экземпляры»."""
    conn = get_db()
    copies_rows = db.fetch_all(conn, SQL_COPIES_INFO)
    authors_rows = db.fetch_all(conn, SQL_CATALOG)
    libraries = {row['id']: row['name']
                 for row in db.fetch_all(conn, SQL_LIBRARIES)}
    groups = _fund_tree(copies_rows, authors_rows, libraries)
    return render_template('librarian/copies.html', groups=groups)


@bp.route('/librarian/copies/add', methods=['GET', 'POST'])
@role_required('librarian')
def copy_add() -> Response | str:
    """Добавление экземпляра: поиск карточки по ISBN и форма с номером."""
    if request.method == 'POST':
        return _save_copy()
    isbn_raw = (request.args.get('isbn') or '').strip()
    book = None
    isbn = ''
    if isbn_raw:
        isbn = _digits(isbn_raw)
        if len(isbn) != 13:
            flash(TEXT_ISBN_INVALID, 'error')
            isbn = ''
        else:
            book = db.fetch_one(get_db(), SQL_BOOK_BY_ISBN, (isbn,))
            if book is None:
                flash(TEXT_CARD_NOT_FOUND, 'error')
    return render_template('librarian/copy_add.html', book=book, isbn=isbn)


def _save_copy() -> Response:
    """Записать экземпляр одной транзакцией с записью в журнал."""
    conn = get_db()
    book_id_raw = request.form.get('book_id') or ''
    inventory = (request.form.get('inventory_number') or '').strip()
    book = None
    if book_id_raw.isdigit():
        # Карточка должна быть в v_book_all: архивную пополнять нельзя.
        book = db.fetch_one(conn, SQL_BOOK_BY_ID, (int(book_id_raw),))
    if book is None:
        flash(TEXT_CARD_NOT_FOUND, 'error')
        return redirect(url_for('librarian.copy_add'))
    if not inventory:
        flash(TEXT_INVENTORY_REQUIRED, 'error')
        return redirect(url_for('librarian.copy_add', isbn=book['isbn']))
    try:
        copy_id = db.execute(conn, SQL_INSERT_COPY, (book['id'], inventory))
        db.log_action(conn, current_user(), 'copy_add', 'copy', copy_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('добавление экземпляра: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return redirect(url_for('librarian.copy_add', isbn=book['isbn']))
    flash(MSG_COPY_ADDED)
    return redirect(url_for('librarian.copies'))


@bp.route('/librarian/copies/<int:copy_id>/status', methods=['POST'])
@role_required('librarian')
def copy_status(copy_id: int) -> Response:
    """Смена статуса своего экземпляра: lost или available."""
    status = request.form.get('status') or ''
    if status not in ('lost', 'available'):
        abort(404)
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_COPY_STATUS, (status, copy_id))
        if affected == 0:
            # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 — статус уже таков
            # у своего экземпляра; чужой id узнаётся выборкой.
            if db.fetch_one(conn, SQL_COPY_OWN_BY_ID, (copy_id,)) is None:
                abort(404)
            flash(TEXT_ALREADY_PROCESSED, 'error')
            return redirect(url_for('librarian.copies'))
        db.log_action(conn, current_user(), 'copy_status', 'copy', copy_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('статус экземпляра: %r', exc)
        flash(db.db_error_text(exc), 'error')
    return redirect(url_for('librarian.copies'))


@bp.route('/librarian/copies/<int:copy_id>/archive', methods=['POST'])
@role_required('librarian')
def copy_archive(copy_id: int) -> Response:
    """Экземпляр в архив: числится, но не выдаётся."""
    return _set_copy_archived(copy_id, 1)


@bp.route('/librarian/copies/<int:copy_id>/unarchive', methods=['POST'])
@role_required('librarian')
def copy_unarchive(copy_id: int) -> Response:
    """Возврат экземпляра из архива."""
    return _set_copy_archived(copy_id, 0)


def _set_copy_archived(copy_id: int, archived: int) -> Response:
    """Изменить признак архива своего экземпляра; чужой — 404,
    повторное действие — сообщение без изменения данных и журнала."""
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_COPY_ARCHIVED,
                              (archived, copy_id))
        if affected == 0:
            # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 — признак уже таков
            # у своего экземпляра; чужой id узнаётся выборкой.
            if db.fetch_one(conn, SQL_COPY_OWN_BY_ID, (copy_id,)) is None:
                abort(404)
            flash(TEXT_ALREADY_PROCESSED, 'error')
            return redirect(url_for('librarian.copies'))
        action = 'copy_archive' if archived else 'copy_unarchive'
        db.log_action(conn, current_user(), action, 'copy', copy_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('архив экземпляра: %r', exc)
        flash(db.db_error_text(exc), 'error')
    return redirect(url_for('librarian.copies'))


# --- Карточки книг ---


@bp.route('/librarian/books')
@role_required('librarian')
def books() -> str:
    """Карточки: свои (с действиями) и весь каталог сети."""
    conn = get_db()
    own_rows = db.fetch_all(conn, SQL_BOOKS_OWN)
    all_rows = db.fetch_all(conn, SQL_BOOKS_ALL)
    authors_by_book = _authors_by_book(db.fetch_all(conn, SQL_CATALOG))
    q = (request.args.get('q') or '').strip()
    own = _found_books(own_rows, authors_by_book, q)
    every = _found_books(all_rows, authors_by_book, q)
    return render_template('librarian/books.html', own=own,
                           all_books=every, q=q)


@bp.route('/librarian/books/new', methods=['GET', 'POST'])
@role_required('librarian')
def book_new() -> Response | str:
    """Новая карточка книги: форма и запись одной транзакцией."""
    if request.method == 'POST':
        title, isbn, authors, errors = _book_form()
        if not errors:
            return _save_new_book(title, isbn, authors)
        for message in errors:
            flash(message, 'error')
        return _render_book_form(None)
    values = {'title': '', 'isbn': request.args.get('isbn', ''),
              'authors': ''}
    return render_template('librarian/book_form.html', book=None,
                           values=values)


def _save_new_book(title: str, isbn: str,
                   authors: list[tuple[str, str, str | None]]) -> Response | str:
    """Записать карточку, связи с авторами и журнал одной транзакцией."""
    conn = get_db()
    try:
        book_id = db.execute(conn, SQL_INSERT_BOOK, (title, isbn))
        _replace_authors(conn, book_id, authors)
        db.log_action(conn, current_user(), 'book_add', 'book', book_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('новая карточка: %r', exc)
        flash(_book_error_text(exc), 'error')
        return _render_book_form(None)
    flash(MSG_BOOK_CREATED)
    return redirect(url_for('librarian.books'))


@bp.route('/librarian/books/<int:book_id>/edit', methods=['GET', 'POST'])
@role_required('librarian')
def book_edit(book_id: int) -> Response | str:
    """Редактирование своей карточки: UPDATE, затем замена связей."""
    if request.method == 'POST':
        title, isbn, authors, errors = _book_form()
        if not errors:
            return _save_book_edit(book_id, title, isbn, authors)
        for message in errors:
            flash(message, 'error')
    conn = get_db()
    book = db.fetch_one(conn, SQL_BOOK_OWN_BY_ID, (book_id,))
    if book is None:
        abort(404)
    if request.method == 'POST':
        return _render_book_form(book)
    values = {'title': book['title'], 'isbn': book['isbn'],
              'authors': _book_authors_text(conn, book_id)}
    return render_template('librarian/book_form.html', book=book,
                           values=values)


def _save_book_edit(book_id: int, title: str, isbn: str,
                    authors: list[tuple[str, str, str | None]]) -> Response | str:
    """Изменить карточку: сначала UPDATE (0 строк — 404), затем связи."""
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_BOOK, (title, isbn, book_id))
        # UPDATE возвращает число ИЗМЕНЁННЫХ строк: 0 бывает и у своей
        # карточки с теми же значениями. Чужой id узнаётся по выборке.
        if affected == 0 and db.fetch_one(conn, SQL_BOOK_OWN_BY_ID,
                                          (book_id,)) is None:
            abort(404)
        _replace_authors(conn, book_id, authors)
        db.log_action(conn, current_user(), 'book_edit', 'book', book_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('изменение карточки: %r', exc)
        flash(_book_error_text(exc), 'error')
        return _render_book_form(
            db.fetch_one(conn, SQL_BOOK_OWN_BY_ID, (book_id,)))
    flash(MSG_BOOK_EDITED)
    return redirect(url_for('librarian.books'))


@bp.route('/librarian/books/<int:book_id>/archive', methods=['POST'])
@role_required('librarian')
def book_archive(book_id: int) -> Response:
    """Карточка в архив: из каталога исчезает, в базе остаётся."""
    return _set_book_archived(book_id, 1)


@bp.route('/librarian/books/<int:book_id>/unarchive', methods=['POST'])
@role_required('librarian')
def book_unarchive(book_id: int) -> Response:
    """Возврат карточки из архива в общий каталог."""
    return _set_book_archived(book_id, 0)


def _set_book_archived(book_id: int, archived: int) -> Response:
    """Изменить признак архива своей карточки; чужая — 404, повторное
    действие — сообщение без изменения данных и записи в журнал."""
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_BOOK_ARCHIVED,
                              (archived, book_id))
        if affected == 0:
            # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 — признак уже таков
            # у своей карточки; чужой id узнаётся выборкой.
            if db.fetch_one(conn, SQL_BOOK_OWN_BY_ID, (book_id,)) is None:
                abort(404)
            flash(TEXT_ALREADY_PROCESSED, 'error')
            return redirect(url_for('librarian.books'))
        action = 'book_archive' if archived else 'book_unarchive'
        db.log_action(conn, current_user(), action, 'book', book_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('архив карточки: %r', exc)
        flash(db.db_error_text(exc), 'error')
    return redirect(url_for('librarian.books'))


@bp.route('/librarian/books/<int:book_id>/delete', methods=['POST'])
@role_required('librarian')
def book_delete(book_id: int) -> Response:
    """Удаление карточки без экземпляров; с экземплярами — отказ."""
    conn = get_db()
    try:
        db.execute(conn, SQL_DELETE_BOOK_AUTHORS, (book_id,))
        affected = db.execute(conn, SQL_DELETE_BOOK, (book_id,))
        if affected == 0:
            abort(404)
        db.log_action(conn, current_user(), 'book_delete', 'book', book_id)
        db.commit(conn)
        flash(MSG_BOOK_DELETED)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('удаление карточки: %r', exc)
        if getattr(exc, 'errno', None) == 1451:
            flash(TEXT_BOOK_HAS_COPIES, 'error')
        else:
            flash(db.db_error_text(exc), 'error')
    return redirect(url_for('librarian.books'))


# --- Читатели ---


@bp.route('/librarian/readers')
@role_required('librarian')
def readers() -> str:
    """Список читателей своей библиотеки с фильтром по статусу билета."""
    status = (request.args.get('status') or '').strip()
    if status not in READER_STATUS:
        status = ''
    conn = get_db()
    rows = db.fetch_all(conn, SQL_READERS, (status or None, status or None))
    for row in rows:
        row['status_label'] = READER_STATUS.get(row['status'], row['status'])
    statuses = list(READER_STATUS.items())
    return render_template('librarian/readers.html', readers=rows,
                           statuses=statuses, status=status)


@bp.route('/librarian/readers/add', methods=['GET', 'POST'])
@role_required('librarian')
def reader_add() -> Response | str:
    """Новый читатель: логин и пароль — по желанию, можно сразу активировать."""
    if request.method == 'POST':
        errors = _reader_form_errors()
        if not errors:
            return _save_reader()
        for message in errors:
            flash(message, 'error')
    return _render_reader_form()


def _save_reader() -> Response:
    """Записать читателя, его учётную запись и билет одной транзакцией."""
    conn = get_db()
    last_name = (request.form.get('last_name') or '').strip()
    first_name = (request.form.get('first_name') or '').strip()
    patronymic = (request.form.get('patronymic') or '').strip() or None
    login_name = (request.form.get('login') or '').strip()
    password = request.form.get('password') or ''
    activate = bool((request.form.get('activate') or '').strip())
    try:
        # Билет зависит от id читателя, поэтому присваивается после вставки.
        reader_id = db.execute(conn, SQL_INSERT_READER,
                               (last_name, first_name, patronymic, None,
                                'pending'))
        if login_name:
            db.execute(conn, SQL_INSERT_READER_USER, (
                login_name, generate_password_hash(password), reader_id))
        if activate:
            db.execute(conn, SQL_UPDATE_READER_APPROVE,
                       (_ticket_number(reader_id), reader_id))
        db.log_action(conn, current_user(), 'reader_add', 'reader', reader_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('добавление читателя: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return _render_reader_form()
    flash(MSG_READER_ADDED)
    return redirect(url_for('librarian.readers'))


@bp.route('/librarian/readers/<int:reader_id>')
@role_required('librarian')
def reader_detail(reader_id: int) -> str:
    """Страница читателя: данные билета, активные выдачи и история."""
    conn = get_db()
    reader = db.fetch_one(conn, SQL_READER_BY_ID, (reader_id,))
    if reader is None:
        abort(404)
    return _render_reader_detail(conn, reader)


def _render_reader_detail(conn: MySQLConnection, reader: dict) -> str:
    """Страница читателя по его строке; ФИО могут быть значениями,
    введёнными в форму (повторный показ после ошибки)."""
    reader['status_label'] = READER_STATUS.get(reader['status'],
                                               reader['status'])
    active_loans: list[dict] = []
    returned_loans: list[dict] = []
    for row in db.fetch_all(conn, SQL_READER_LOANS, (reader['id'],)):
        row['status_text'] = loan_status(row['due_date'], row['return_date'])
        if row['return_date'] is None:
            active_loans.append(row)
        else:
            returned_loans.append(row)
    return render_template('librarian/reader_detail.html', reader=reader,
                           active_loans=active_loans,
                           returned_loans=returned_loans)


@bp.route('/librarian/readers/<int:reader_id>/edit', methods=['POST'])
@role_required('librarian')
def reader_edit(reader_id: int) -> Response | str:
    """Изменение фамилии, имени и отчества своего читателя; при ошибке
    форма показывается с введёнными значениями, а не из базы."""
    last_name = (request.form.get('last_name') or '').strip()
    first_name = (request.form.get('first_name') or '').strip()
    patronymic = (request.form.get('patronymic') or '').strip() or None
    errors: list[str] = []
    if not last_name:
        errors.append(TEXT_LAST_NAME_REQUIRED)
    if not first_name:
        errors.append(TEXT_FIRST_NAME_REQUIRED)
    if errors:
        for message in errors:
            flash(message, 'error')
        conn = get_db()
        reader = db.fetch_one(conn, SQL_READER_BY_ID, (reader_id,))
        if reader is None:
            abort(404)
        # Форма перерисовывается с введёнными значениями.
        reader['last_name'] = last_name
        reader['first_name'] = first_name
        reader['patronymic'] = patronymic
        return _render_reader_detail(conn, reader)
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_READER, (
            last_name, first_name, patronymic, reader_id))
        # UPDATE возвращает число ИЗМЕНЁННЫХ строк: 0 бывает и у своего
        # читателя с теми же значениями. Чужой id узнаётся по выборке.
        if affected == 0 and db.fetch_one(conn, SQL_READER_BY_ID,
                                          (reader_id,)) is None:
            abort(404)
        db.log_action(conn, current_user(), 'reader_edit', 'reader',
                      reader_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('изменение читателя: %r', exc)
        flash(db.db_error_text(exc), 'error')
    else:
        flash(MSG_READER_EDITED)
    return redirect(url_for('librarian.reader_detail', reader_id=reader_id))


@bp.route('/librarian/readers/<int:reader_id>/approve', methods=['POST'])
@role_required('librarian')
def reader_approve(reader_id: int) -> Response:
    """Одобрение: активация билета и присвоение номера."""
    return _reader_transition(reader_id, SQL_UPDATE_READER_APPROVE,
                              (_ticket_number(reader_id), reader_id),
                              'reader_approve', MSG_READER_APPROVED)


@bp.route('/librarian/readers/<int:reader_id>/reject', methods=['POST'])
@role_required('librarian')
def reader_reject(reader_id: int) -> Response:
    """Отклонение читателя, ожидающего проверки."""
    return _reader_transition(reader_id, SQL_UPDATE_READER_REJECT,
                              (reader_id,), 'reader_reject',
                              MSG_READER_REJECTED)


@bp.route('/librarian/readers/<int:reader_id>/block', methods=['POST'])
@role_required('librarian')
def reader_block(reader_id: int) -> Response:
    """Блокировка читателя и его учётной записи входа."""
    return _reader_transition(reader_id, SQL_UPDATE_READER_BLOCK,
                              (reader_id,), 'reader_block', MSG_READER_BLOCKED,
                              account_blocked=1)


@bp.route('/librarian/readers/<int:reader_id>/unblock', methods=['POST'])
@role_required('librarian')
def reader_unblock(reader_id: int) -> Response:
    """Разблокировка: статус по билету, учётная запись включается."""
    return _reader_transition(reader_id, SQL_UPDATE_READER_UNBLOCK,
                              (reader_id,), 'reader_unblock',
                              MSG_READER_UNBLOCKED, account_blocked=0)


@bp.route('/librarian/readers/<int:reader_id>/password', methods=['POST'])
@role_required('librarian')
def reader_password(reader_id: int) -> Response:
    """Сброс пароля входа читателя (учётной записи приложения)."""
    password = request.form.get('password') or ''
    # maxlength формы — только подсказка браузера: предел проверяется
    # и на сервере (единая политика паролей, B7 внешнего ревью).
    if len(password) < 8:
        flash(TEXT_PASSWORD_SHORT, 'error')
        return redirect(url_for('librarian.reader_detail',
                                reader_id=reader_id))
    if len(password) > 128:
        flash(TEXT_PASSWORD_LONG, 'error')
        return redirect(url_for('librarian.reader_detail',
                                reader_id=reader_id))
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_READER_USER_PASSWORD, (
            generate_password_hash(password), reader_id))
        if affected == 0:
            # Учётной записи нет или читатель чужой: чужой — 404.
            if db.fetch_one(conn, SQL_READER_BY_ID, (reader_id,)) is None:
                abort(404)
            flash(TEXT_READER_NO_ACCOUNT, 'error')
            return redirect(url_for('librarian.reader_detail',
                                    reader_id=reader_id))
        db.log_action(conn, current_user(), 'reader_password', 'reader',
                      reader_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('сброс пароля читателя: %r', exc)
        flash(db.db_error_text(exc), 'error')
    else:
        flash(MSG_READER_PASSWORD)
    return redirect(url_for('librarian.reader_detail', reader_id=reader_id))


def _reader_transition(reader_id: int, sql: str, params: tuple,
                       action: str, message: str,
                       account_blocked: int | None = None) -> Response:
    """Смена статуса читателя (и блокировки его входа) одной транзакцией;
    0 строк — чужой id (404) или читатель уже обработан."""
    conn = get_db()
    try:
        affected = db.execute(conn, sql, params)
        if affected == 0:
            # UPDATE возвращает число ИЗМЕНЁННЫХ строк: 0 — уже обработан
            # или чужой id; чужой узнаётся выборкой из v_reader.
            if db.fetch_one(conn, SQL_READER_BY_ID, (reader_id,)) is None:
                abort(404)
            flash(TEXT_READER_ALREADY, 'error')
            return redirect(url_for('librarian.readers'))
        if account_blocked is not None:
            db.execute(conn, SQL_UPDATE_READER_USER_BLOCKED,
                       (account_blocked, reader_id))
        db.log_action(conn, current_user(), action, 'reader', reader_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('статус читателя: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return redirect(url_for('librarian.readers'))
    flash(message)
    return redirect(url_for('librarian.readers'))


def _ticket_number(reader_id: int) -> str:
    """Номер билета «Б-<библиотека>-<читатель>» (уникален по построению)."""
    return f"Б-{current_user()['library_id']}-{reader_id}"


def _reader_form_errors() -> list[str]:
    """Проверить форму читателя; пустой список — ошибок нет."""
    errors: list[str] = []
    if not (request.form.get('last_name') or '').strip():
        errors.append(TEXT_LAST_NAME_REQUIRED)
    if not (request.form.get('first_name') or '').strip():
        errors.append(TEXT_FIRST_NAME_REQUIRED)
    login_name = (request.form.get('login') or '').strip()
    password = request.form.get('password') or ''
    if login_name or password:
        # Логин и пароль — те же проверки, что при самостоятельной
        # регистрации (общая функция в auth.py).
        errors.extend(validate_credentials(request.form))
    return errors


def _render_reader_form() -> str:
    """Форма читателя со значениями, введёнными пользователем."""
    values = {name: request.form.get(name) or ''
              for name in ('last_name', 'first_name', 'patronymic', 'login')}
    return render_template('librarian/reader_form.html', values=values)


# --- Выдачи и должники ---


@bp.route('/librarian/loans')
@role_required('librarian')
def loans() -> str:
    """Список выдач с фильтром и форма оформления выдачи."""
    conn = get_db()
    filter_name = (request.args.get('filter') or '').strip()
    if filter_name not in _LOAN_FILTERS:
        filter_name = 'all'
    reader_raw = (request.args.get('reader_id') or '').strip()
    if reader_raw.isdigit():
        rows = db.fetch_all(conn, SQL_LOANS_BY_READER, (int(reader_raw),))
    else:
        rows = db.fetch_all(conn, _LOAN_FILTERS[filter_name])
    for row in rows:
        row['status_text'] = loan_status(row['due_date'], row['return_date'])
    readers = db.fetch_all(conn, SQL_READERS_ACTIVE)
    issue_copies = db.fetch_all(conn, SQL_COPIES_FOR_ISSUE)
    default_due = date.today() + timedelta(days=_DEFAULT_LOAN_DAYS)
    filters = list(_LOAN_FILTER_LABELS.items())
    return render_template('librarian/loans.html', loans=rows,
                           filters=filters, filter_name=filter_name,
                           readers=readers, issue_copies=issue_copies,
                           default_due=default_due)


@bp.route('/librarian/loans/issue', methods=['POST'])
@role_required('librarian')
def loan_issue() -> Response:
    """Оформление выдачи: проверки, вставка и запись в журнал."""
    conn = get_db()
    reader_raw = (request.form.get('reader_id') or '').strip()
    copy_raw = (request.form.get('copy_id') or '').strip()
    reader_id = int(reader_raw) if reader_raw.isdigit() else 0
    copy_id = int(copy_raw) if copy_raw.isdigit() else 0
    # Читатель — активный читатель своей библиотеки.
    if db.fetch_one(conn, SQL_READER_ACTIVE_ID, (reader_id,)) is None:
        flash(TEXT_READER_NOT_ACTIVE, 'error')
        return redirect(url_for('librarian.loans'))
    # Срок возврата — не раньше даты выдачи (сегодня).
    due_raw = (request.form.get('due_date') or '').strip()
    try:
        due_date = date.fromisoformat(due_raw)
    except ValueError:
        flash(TEXT_DUE_REQUIRED, 'error')
        return redirect(url_for('librarian.loans'))
    if due_date < date.today():
        flash(TEXT_DUE_BEFORE_TODAY, 'error')
        return redirect(url_for('librarian.loans'))
    # Экземпляр доступен библиотеке для выдачи (свой или переданный ей);
    # ошибки триггеров базы — последняя линия защиты.
    if db.fetch_one(conn, SQL_COPY_ISSUABLE_ID, (copy_id,)) is None:
        flash(TEXT_COPY_NOT_ISSUABLE, 'error')
        return redirect(url_for('librarian.loans'))
    try:
        loan_id = db.execute(conn, SQL_INSERT_LOAN,
                             (copy_id, reader_id, due_date,
                              current_user()['id']))
        db.log_action(conn, current_user(), 'loan_issue', 'loan', loan_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('оформление выдачи: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return redirect(url_for('librarian.loans'))
    flash(MSG_LOAN_ISSUED)
    return redirect(url_for('librarian.loans'))


@bp.route('/librarian/loans/<int:loan_id>/return', methods=['POST'])
@role_required('librarian')
def loan_return(loan_id: int) -> Response:
    """Возврат книги: дата возврата; статус экземпляра меняет триггер."""
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_RETURN_LOAN, (loan_id,))
        if affected == 0:
            # 0 строк — чужой id (404) или уже возвращённая выдача.
            if db.fetch_one(conn, SQL_LOAN_BY_ID, (loan_id,)) is None:
                abort(404)
            flash(TEXT_LOAN_RETURNED, 'error')
            return redirect(url_for('librarian.loans'))
        db.log_action(conn, current_user(), 'loan_return', 'loan', loan_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('возврат книги: %r', exc)
        flash(db.db_error_text(exc), 'error')
    else:
        flash(MSG_LOAN_RETURNED)
    return redirect(url_for('librarian.loans'))


@bp.route('/librarian/loans/<int:loan_id>/extend', methods=['POST'])
@role_required('librarian')
def loan_extend(loan_id: int) -> Response:
    """Продление срока открытой выдачи на дату позже текущей."""
    conn = get_db()
    loan = db.fetch_one(conn, SQL_LOAN_BY_ID, (loan_id,))
    if loan is None:
        abort(404)
    if loan['return_date'] is not None:
        flash(TEXT_LOAN_CLOSED, 'error')
        return redirect(url_for('librarian.loans'))
    due_raw = (request.form.get('due_date') or '').strip()
    try:
        new_due = date.fromisoformat(due_raw)
    except ValueError:
        flash(TEXT_NEW_DUE_REQUIRED, 'error')
        return redirect(url_for('librarian.loans'))
    if new_due <= loan['due_date']:
        flash(TEXT_DUE_NOT_LATER, 'error')
        return redirect(url_for('librarian.loans'))
    try:
        affected = db.execute(conn, SQL_EXTEND_LOAN, (new_due, loan_id))
        if affected == 0:
            # Открытую выдачу с более поздним сроком изменить нельзя
            # впустую: 0 строк означает, что выдачу закрыли.
            flash(TEXT_LOAN_CLOSED, 'error')
            return redirect(url_for('librarian.loans'))
        db.log_action(conn, current_user(), 'loan_extend', 'loan', loan_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('продление выдачи: %r', exc)
        flash(db.db_error_text(exc), 'error')
    else:
        flash(MSG_LOAN_EXTENDED)
    return redirect(url_for('librarian.loans'))


@bp.route('/librarian/debts')
@role_required('librarian')
def debts() -> str:
    """Должники: просроченные выдачи и просроченные исходящие передачи."""
    conn = get_db()
    loans_rows = db.fetch_all(conn, SQL_LOANS_OVERDUE)
    for row in loans_rows:
        # loan_status даёт «Просрочена», форма слова — plural_days.
        row['status_text'] = (
            f"{loan_status(row['due_date'], row['return_date'])}"
            f" на {row['days_overdue']} {plural_days(row['days_overdue'])}")
    transfers = db.fetch_all(conn, SQL_TRANSFERS_OVERDUE)
    for row in transfers:
        row['status_text'] = (f"Просрочена на {row['days_overdue']} "
                              f"{plural_days(row['days_overdue'])}")
    return render_template('librarian/debts.html', loans=loans_rows,
                           transfers=transfers)


# --- Заявки, передачи и журналы ---


@bp.route('/librarian/requests')
@role_required('librarian')
def requests() -> str:
    """Список заявок библиотеки и форма подачи заявки на литературу."""
    conn = get_db()
    rows = db.fetch_all(conn, SQL_REQUESTS_INFO)
    for row in rows:
        row['status_label'] = request_status(row)
    books = db.fetch_all(conn, SQL_BOOKS_ALL)
    return render_template('librarian/requests.html', requests=rows,
                           books=books)


@bp.route('/librarian/requests/add', methods=['POST'])
@role_required('librarian')
def request_add() -> Response:
    """Подать заявку: проверки приложения, вставка, запись в журнал."""
    conn = get_db()
    book_raw = (request.form.get('book_id') or '').strip()
    book_id = int(book_raw) if book_raw.isdigit() else 0
    # Карточка должна быть в v_book_all: по архивной заявок не подают.
    if db.fetch_one(conn, SQL_BOOK_BY_ID, (book_id,)) is None:
        flash(TEXT_CARD_NOT_FOUND, 'error')
        return redirect(url_for('librarian.requests'))
    quantity_raw = (request.form.get('quantity') or '').strip()
    quantity = int(quantity_raw) if quantity_raw.isdigit() else 0
    if quantity < 1:
        flash(TEXT_QUANTITY_POSITIVE, 'error')
        return redirect(url_for('librarian.requests'))
    until_raw = (request.form.get('date_until') or '').strip()
    try:
        date_until = date.fromisoformat(until_raw)
    except ValueError:
        flash(TEXT_DATE_REQUIRED, 'error')
        return redirect(url_for('librarian.requests'))
    if date_until <= date.today():
        flash(TEXT_DATE_IN_PAST, 'error')
        return redirect(url_for('librarian.requests'))
    try:
        # Проверку «не больше свободных экземпляров во всех библиотеках»
        # делает триггер базы — последняя линия защиты.
        request_id = db.execute(conn, SQL_INSERT_REQUEST, (
            book_id, quantity, date_until, current_user()['id']))
        db.log_action(conn, current_user(), 'request_add', 'request',
                      request_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('подача заявки: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return redirect(url_for('librarian.requests'))
    flash(MSG_REQUEST_ADDED)
    return redirect(url_for('librarian.requests'))


@bp.route('/librarian/transfers')
@role_required('librarian')
def transfers() -> str:
    """Передачи литературы: входящие (кто передал) и исходящие (кому)."""
    conn = get_db()
    incoming = db.fetch_all(conn, SQL_TRANSFERS_IN)
    libraries = {row['id']: row['name']
                 for row in db.fetch_all(conn, SQL_LIBRARIES)}
    for row in incoming:
        # Кто передал: имя библиотеки-владельца экземпляра из v_library.
        row['owner_library_name'] = libraries.get(row['owner_library_id'])
    outgoing = db.fetch_all(conn, SQL_TRANSFERS_OUT)
    return render_template('librarian/transfers.html', incoming=incoming,
                           outgoing=outgoing)


@bp.route('/librarian/transfers/<int:transfer_id>/return', methods=['POST'])
@role_required('librarian')
def transfer_return(transfer_id: int) -> Response:
    """Подтвердить возврат своего экземпляра; чужой идентификатор — 404,
    повторное подтверждение — сообщение без изменения данных."""
    conn = get_db()
    # Своя передача (открытая или закрытая) видна в v_transfer_out;
    # чужого идентификатора в представлении нет.
    if db.fetch_one(conn, SQL_TRANSFER_OUT_BY_ID, (transfer_id,)) is None:
        abort(404)
    try:
        # UPDATE меняет строки только своего фонда (v_transfer_return), а
        # отбор returned_at IS NULL не даёт закрыть уже закрытую передачу:
        # 0 строк — возврат уже подтверждён.
        affected = db.execute(conn, SQL_RETURN_TRANSFER,
                              (current_user()['id'], transfer_id))
        if affected == 0:
            flash(TEXT_TRANSFER_CLOSED, 'error')
            return redirect(url_for('librarian.transfers'))
        db.log_action(conn, current_user(), 'transfer_return', 'transfer',
                      transfer_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('возврат передачи: %r', exc)
        flash(db.db_error_text(exc), 'error')
    else:
        flash(MSG_TRANSFER_RETURNED)
    return redirect(url_for('librarian.transfers'))


@bp.route('/librarian/notifications')
@role_required('librarian')
def notifications() -> str:
    """Журнал уведомлений читателей своей библиотеки."""
    rows = db.fetch_all(get_db(), SQL_NOTIFICATIONS)
    for row in rows:
        row['type_label'] = NOTIFICATION_TYPE.get(row['type'], row['type'])
    return render_template('librarian/notifications.html', notifications=rows)


@bp.route('/librarian/log')
@role_required('librarian')
def log() -> str:
    """Журнал действий сотрудников своей библиотеки."""
    rows = db.fetch_all(get_db(), SQL_LOG_OWN)
    return render_template('librarian/log.html', entries=rows)


# --- Вспомогательные функции ---


def parse_authors(text: str) -> list[tuple[str, str, str | None]] | str:
    """Разобрать авторов по строкам «Фамилия Имя Отчество» (отчество
    необязательно); возврат — список кортежей или сообщение об ошибке."""
    authors: list[tuple[str, str, str | None]] = []
    seen: set[tuple[str, str, str | None]] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2 or len(parts) > 3:
            return TEXT_AUTHORS_FORMAT
        patronymic = parts[2] if len(parts) == 3 else None
        author = (parts[0], parts[1], patronymic)
        if author not in seen:
            seen.add(author)
            authors.append(author)
    return authors


def resolve_author_id(conn: MySQLConnection, last_name: str, first_name: str,
                      patronymic: str | None) -> int:
    """Найти автора в справочнике или добавить нового."""
    row = db.fetch_one(conn, SQL_AUTHOR_ID,
                       (last_name, first_name, patronymic))
    if row is not None:
        return row['id']
    return db.execute(conn, SQL_INSERT_AUTHOR,
                      (last_name, first_name, patronymic))


def _digits(text: str) -> str:
    """Только цифры из введённого ISBN (дефисы и пробелы отбрасываются)."""
    return _ISBN_NOT_DIGIT.sub('', text)


def _fund_tree(copies_rows: list[dict], authors_rows: list[dict],
               libraries: dict[int, str]) -> list[dict]:
    """Дерево фонда: авторы из v_catalog по алфавиту («Без автора» в
    конце), книги по названию, экземпляры в порядке выборки."""
    copies_by_book: dict[int, list[dict]] = {}
    for row in copies_rows:
        copies_by_book.setdefault(row['book_id'], []).append(
            _copy_view(row, libraries))

    groups: list[dict] = []
    by_author: dict[int | None, dict] = {}
    for row in authors_rows:
        if row['book_id'] not in copies_by_book:
            continue
        author_id = row['author_id']
        group = by_author.get(author_id)
        if group is None:
            group = {'title': _author_title(row), 'books': []}
            by_author[author_id] = group
            groups.append(group)
        group['books'].append(_book_view(row, copies_by_book))

    # Книги с экземплярами, но без строк в v_catalog (карточка в архиве),
    # попадают в группу «Без автора» — она последняя.
    listed = {row['book_id'] for row in authors_rows}
    group = by_author.get(None)
    for row in copies_rows:
        if row['book_id'] in listed:
            continue
        if group is None:
            group = {'title': TEXT_NO_AUTHOR, 'books': []}
            groups.append(group)
        if row['book_id'] not in {book['book_id'] for book in group['books']}:
            group['books'].append(_book_view(row, copies_by_book))

    for group in groups:
        group['books'].sort(key=lambda book: book['title'])
    return groups


def _copy_view(row: dict, libraries: dict[int, str]) -> dict:
    """Строка экземпляра для шаблона: номер, статус, архив, передача."""
    library_id = row['transferred_to_library_id']
    return {
        'id': row['id'],
        'inventory_number': row['inventory_number'],
        'status': COPY_STATUS.get(row['status'], row['status']),
        'status_code': row['status'],
        'is_archived': row['is_archived'],
        'transfer_library': libraries.get(library_id),
        'transfer_until': row['transfer_until'],
    }


def _book_view(row: dict, copies_by_book: dict[int, list[dict]]) -> dict:
    """Узел дерева: книга и её экземпляры."""
    return {
        'book_id': row['book_id'],
        'title': row['book_title'],
        'copies': copies_by_book[row['book_id']],
    }


def _author_title(row: dict) -> str:
    """Заголовок группы: «Фамилия Имя Отчество»; без автора — «Без автора»."""
    if row.get('author_id') is None:
        return TEXT_NO_AUTHOR
    parts = (row['author_last_name'], row['author_first_name'],
             row['author_patronymic'])
    return ' '.join(part for part in parts if part)


def _authors_by_book(rows: list[dict]) -> dict[int, list[str]]:
    """Полные имена авторов каждой книги (из v_catalog)."""
    result: dict[int, list[str]] = {}
    for row in rows:
        if row['author_id'] is None:
            continue
        result.setdefault(row['book_id'], []).append(_author_title(row))
    return result


def _found_books(rows: list[dict], authors: dict[int, list[str]],
                 q: str) -> list[dict]:
    """Отобрать карточки по запросу (название или автор) и приложить авторов."""
    needle = q.lower()
    result: list[dict] = []
    for row in rows:
        row['authors'] = authors.get(row['id'], [])
        if needle and needle not in row['title'].lower() and not any(
                needle in name.lower() for name in row['authors']):
            continue
        result.append(row)
    return result


def _book_form() -> tuple[str, str, list[tuple[str, str, str | None]], list[str]]:
    """Прочитать и проверить форму карточки; пустой список ошибок — верно."""
    title = (request.form.get('title') or '').strip()
    isbn = _digits(request.form.get('isbn') or '')
    errors: list[str] = []
    if not title:
        errors.append(TEXT_TITLE_REQUIRED)
    if len(isbn) != 13:
        errors.append(TEXT_ISBN_INVALID)
    authors = parse_authors(request.form.get('authors') or '')
    if isinstance(authors, str):
        errors.append(authors)
        authors = []
    return title, isbn, authors, errors


def _replace_authors(conn: MySQLConnection, book_id: int,
                     authors: list[tuple[str, str, str | None]]) -> None:
    """Заменить связи книги с авторами (внутри транзакции карточки)."""
    db.execute(conn, SQL_DELETE_BOOK_AUTHORS, (book_id,))
    for last_name, first_name, patronymic in authors:
        author_id = resolve_author_id(conn, last_name, first_name, patronymic)
        db.execute(conn, SQL_INSERT_BOOK_AUTHOR, (book_id, author_id))


def _book_authors_text(conn: MySQLConnection, book_id: int) -> str:
    """Текущие авторы книги строками «Фамилия Имя Отчество» (связи видны
    и у архивной карточки — через v_book_author, а не v_catalog)."""
    lines: list[str] = []
    for row in db.fetch_all(conn, SQL_BOOK_AUTHORS, (book_id,)):
        parts = (row['last_name'], row['first_name'], row['patronymic'])
        lines.append(' '.join(part for part in parts if part))
    return '\n'.join(lines)


def _render_book_form(book: dict | None) -> str:
    """Форма карточки со значениями, введёнными пользователем."""
    values = {'title': (request.form.get('title') or '').strip(),
              'isbn': request.form.get('isbn') or '',
              'authors': request.form.get('authors') or ''}
    return render_template('librarian/book_form.html', book=book,
                           values=values)


def _book_error_text(exc: Exception) -> str:
    """Текст ошибки записи карточки: повтор ISBN или общий."""
    if getattr(exc, 'errno', None) == 1062:
        return TEXT_DUP_ISBN
    return db.db_error_text(exc)
