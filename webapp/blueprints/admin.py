# Автор: Кошелева Екатерина
"""Чертёж admin: панель главного администратора (задача 11) — сводка сети,
фонд, карточки и читатели всех библиотек, заявки с выделением экземпляров,
передачи, сотрудники и журнал действий. Роль r_main_admin работает с
таблицами напрямую, без @lib: библиотека передаётся в адресе страницы
и подставляется в запрос параметром."""

from __future__ import annotations

import mysql.connector
from flask import (Blueprint, Response, abort, current_app, flash, redirect,
                   render_template, request, url_for)
from mysql.connector import MySQLConnection
from werkzeug.security import generate_password_hash

from webapp import db
from webapp.auth import current_user, get_db, role_required, validate_credentials
from webapp.labels import READER_STATUS, ROLE_NAMES, loan_status, request_status
from webapp.blueprints.librarian import (
    MSG_BOOK_CREATED, MSG_BOOK_DELETED, MSG_BOOK_EDITED, MSG_COPY_ADDED,
    MSG_READER_ADDED, MSG_READER_APPROVED, MSG_READER_BLOCKED,
    MSG_READER_EDITED, MSG_READER_PASSWORD, MSG_READER_REJECTED,
    MSG_READER_UNBLOCKED, TEXT_ALREADY_PROCESSED, TEXT_BOOK_HAS_COPIES,
    TEXT_CARD_NOT_FOUND, TEXT_DUP_ISBN, TEXT_FIRST_NAME_REQUIRED,
    TEXT_INVENTORY_REQUIRED, TEXT_ISBN_INVALID, TEXT_LAST_NAME_REQUIRED,
    TEXT_PASSWORD_LONG, TEXT_PASSWORD_SHORT, TEXT_READER_ALREADY,
    TEXT_READER_NO_ACCOUNT,
    _authors_by_book, _book_form, _digits, _found_books, _fund_tree)

bp = Blueprint('admin', __name__)

# --- Сводка ---

SQL_SUMMARY = """SELECT
    (SELECT COUNT(*) FROM library) AS libraries,
    (SELECT COUNT(*) FROM book) AS books,
    (SELECT COUNT(*) FROM copy) AS copies,
    (SELECT COUNT(*) FROM loan WHERE return_date IS NULL) AS loans_open,
    (SELECT COUNT(*) FROM loan
     WHERE return_date IS NULL AND due_date < CURDATE()) AS loans_overdue,
    (SELECT COUNT(*) FROM transfer WHERE returned_at IS NULL) AS transfers_open,
    (SELECT COUNT(*) FROM request WHERE status = 'pending') AS requests_pending"""

# --- Библиотеки и фонд ---

SQL_LIBRARIES = "SELECT id, name FROM library ORDER BY id"
SQL_LIBRARY_BY_ID = "SELECT id, name FROM library WHERE id = %s"
SQL_COPIES_INFO = """SELECT c.id, c.book_id, c.owner_library_id, c.inventory_number,
       c.status, c.is_archived, b.title AS book_title,
       r.requester_library_id AS transferred_to_library_id,
       t.date_until AS transfer_until
FROM copy c
JOIN book b ON b.id = c.book_id
LEFT JOIN transfer t ON t.copy_id = c.id AND t.returned_at IS NULL
LEFT JOIN request r ON r.id = t.request_id
WHERE c.owner_library_id = %s
ORDER BY c.is_archived, b.title, c.inventory_number"""
SQL_CATALOG = """SELECT a.id AS author_id, a.last_name AS author_last_name,
       a.first_name AS author_first_name, a.patronymic AS author_patronymic,
       b.id AS book_id, b.title AS book_title
FROM book b
LEFT JOIN book_author ba ON ba.book_id = b.id
LEFT JOIN author a ON a.id = ba.author_id
WHERE b.is_archived = 0
ORDER BY a.id IS NULL, a.last_name, a.first_name, a.patronymic, b.title"""
SQL_COPY_BY_ID = "SELECT id, owner_library_id FROM copy WHERE id = %s"
SQL_BOOK_FOR_COPY = """SELECT id, title, isbn FROM book
    WHERE id = %s AND is_archived = 0"""
SQL_INSERT_COPY = """INSERT INTO copy (book_id, owner_library_id, inventory_number)
    VALUES (%s, %s, %s)"""
SQL_UPDATE_COPY_STATUS = "UPDATE copy SET status = %s WHERE id = %s"
SQL_UPDATE_COPY_ARCHIVED = "UPDATE copy SET is_archived = %s WHERE id = %s"

# --- Карточки книг и авторы ---

SQL_BOOKS_OF_LIBRARY = """SELECT id, title, isbn, owner_library_id, is_archived
    FROM book WHERE owner_library_id = %s ORDER BY is_archived, title"""
SQL_BOOKS_ALL = """SELECT id, title, isbn, owner_library_id, is_archived
    FROM book WHERE is_archived = 0 ORDER BY title"""
SQL_BOOK_BY_ID = "SELECT id, title, isbn, owner_library_id, is_archived FROM book WHERE id = %s"
SQL_BOOK_BY_ISBN = "SELECT id, title, isbn FROM book WHERE isbn = %s AND is_archived = 0"
SQL_INSERT_BOOK = """INSERT INTO book (title, isbn, owner_library_id)
    VALUES (%s, %s, %s)"""
SQL_UPDATE_BOOK = "UPDATE book SET title = %s, isbn = %s WHERE id = %s"
SQL_UPDATE_BOOK_ARCHIVED = "UPDATE book SET is_archived = %s WHERE id = %s"
SQL_DELETE_BOOK = "DELETE FROM book WHERE id = %s"
SQL_AUTHOR_ID = """SELECT id FROM author
    WHERE last_name = %s AND first_name = %s AND patronymic <=> %s"""
SQL_INSERT_AUTHOR = """INSERT INTO author (last_name, first_name, patronymic)
    VALUES (%s, %s, %s)"""
SQL_BOOK_AUTHORS = """SELECT a.last_name, a.first_name, a.patronymic
    FROM book_author ba JOIN author a ON a.id = ba.author_id
    WHERE ba.book_id = %s
    ORDER BY a.last_name, a.first_name, a.patronymic"""
SQL_DELETE_BOOK_AUTHORS = "DELETE FROM book_author WHERE book_id = %s"
SQL_INSERT_BOOK_AUTHOR = "INSERT INTO book_author (book_id, author_id) VALUES (%s, %s)"

# --- Читатели ---

SQL_READERS = """SELECT r.id, r.last_name, r.first_name, r.patronymic,
       r.library_id, l.name AS library_name, r.ticket_number, r.status,
       u.id AS app_user_id, u.login, u.is_blocked
FROM reader r
JOIN library l ON l.id = r.library_id
LEFT JOIN app_user u ON u.reader_id = r.id AND u.role = 'reader'
WHERE (%s IS NULL OR r.status = %s) AND (%s IS NULL OR r.library_id = %s)
ORDER BY r.last_name, r.first_name, r.id"""
SQL_READER_BY_ID = """SELECT r.id, r.last_name, r.first_name, r.patronymic,
       r.library_id, l.name AS library_name, r.ticket_number, r.status,
       u.id AS app_user_id, u.login, u.is_blocked
FROM reader r
JOIN library l ON l.id = r.library_id
LEFT JOIN app_user u ON u.reader_id = r.id AND u.role = 'reader'
WHERE r.id = %s"""
SQL_INSERT_READER = """INSERT INTO reader (last_name, first_name, patronymic,
                      library_id, ticket_number, status)
    VALUES (%s, %s, %s, %s, %s, %s)"""
SQL_INSERT_READER_USER = """INSERT INTO app_user
    (login, password_hash, role, library_id, reader_id, is_blocked)
    VALUES (%s, %s, 'reader', NULL, %s, 0)"""
SQL_UPDATE_READER = """UPDATE reader
    SET last_name = %s, first_name = %s, patronymic = %s
    WHERE id = %s"""
SQL_UPDATE_READER_APPROVE = """UPDATE reader SET status = 'active',
    ticket_number = %s
    WHERE id = %s AND status = 'pending'"""
SQL_UPDATE_READER_REJECT = """UPDATE reader SET status = 'rejected'
    WHERE id = %s AND status = 'pending'"""
SQL_UPDATE_READER_BLOCK = "UPDATE reader SET status = 'blocked' WHERE id = %s"
SQL_UPDATE_READER_UNBLOCK = """UPDATE reader
    SET status = IF(ticket_number IS NULL, 'pending', 'active')
    WHERE id = %s AND status = 'blocked'"""
SQL_UPDATE_READER_USER_BLOCKED = """UPDATE app_user SET is_blocked = %s
    WHERE reader_id = %s AND role = 'reader'"""
SQL_UPDATE_READER_USER_PASSWORD = """UPDATE app_user SET password_hash = %s
    WHERE reader_id = %s AND role = 'reader'"""
SQL_READER_LOANS = """SELECT l.id, l.copy_id, l.loan_date, l.due_date,
       l.return_date, c.inventory_number, b.title AS book_title
FROM loan l
JOIN copy c ON c.id = l.copy_id
JOIN book b ON b.id = c.book_id
WHERE l.reader_id = %s
ORDER BY l.return_date IS NULL DESC, l.due_date, l.id"""

# --- Заявки, выделение экземпляров ---

SQL_REQUESTS_ALL = """SELECT r.id, r.requester_library_id, l.name AS library_name,
       r.book_id, b.title AS book_title, r.quantity, r.date_until, r.status,
       r.created_at, r.reviewed_at,
       (SELECT COUNT(*) FROM transfer t WHERE t.request_id = r.id) AS transfer_count,
       (SELECT COUNT(*) FROM transfer t
        WHERE t.request_id = r.id AND t.returned_at IS NOT NULL) AS returned_count
FROM request r
JOIN library l ON l.id = r.requester_library_id
JOIN book b ON b.id = r.book_id
ORDER BY r.created_at DESC, r.id DESC"""
SQL_REQUESTS_PENDING = """SELECT r.id, r.requester_library_id, l.name AS library_name,
       r.book_id, b.title AS book_title, r.quantity, r.date_until, r.status,
       r.created_at, r.reviewed_at,
       (SELECT COUNT(*) FROM transfer t WHERE t.request_id = r.id) AS transfer_count,
       (SELECT COUNT(*) FROM transfer t
        WHERE t.request_id = r.id AND t.returned_at IS NOT NULL) AS returned_count
FROM request r
JOIN library l ON l.id = r.requester_library_id
JOIN book b ON b.id = r.book_id
WHERE r.status = 'pending'
ORDER BY r.created_at DESC, r.id DESC"""
SQL_REQUEST_BY_ID = """SELECT r.id, r.requester_library_id, l.name AS library_name,
       r.book_id, b.title AS book_title, r.quantity, r.date_until, r.status,
       r.created_at,
       (SELECT COUNT(*) FROM transfer t WHERE t.request_id = r.id) AS transfer_count,
       (SELECT COUNT(*) FROM transfer t
        WHERE t.request_id = r.id AND t.returned_at IS NOT NULL) AS returned_count
FROM request r
JOIN library l ON l.id = r.requester_library_id
JOIN book b ON b.id = r.book_id
WHERE r.id = %s"""
SQL_FREE_COPIES = """SELECT c.id, c.inventory_number, c.owner_library_id,
       l.name AS library_name, l.is_central
FROM copy c
JOIN book b ON b.id = c.book_id
JOIN library l ON l.id = c.owner_library_id
WHERE c.book_id = %s AND c.status = 'available'
  AND c.is_archived = 0 AND b.is_archived = 0
  AND c.id NOT IN (SELECT copy_id FROM transfer WHERE returned_at IS NULL)
ORDER BY l.is_central DESC, l.name, c.inventory_number"""
SQL_BOOK_COPY_IDS = "SELECT id FROM copy WHERE book_id = %s"
SQL_INSERT_TRANSFER = """INSERT INTO transfer (request_id, copy_id, date_from, date_until)
    VALUES (%s, %s, CURDATE(), %s)"""
SQL_UPDATE_REQUEST_APPROVED = """UPDATE request
    SET status = 'approved', reviewed_by_app_user_id = %s, reviewed_at = NOW()
    WHERE id = %s AND status = 'pending'"""
SQL_UPDATE_REQUEST_REJECTED = """UPDATE request
    SET status = 'rejected', reviewed_by_app_user_id = %s, reviewed_at = NOW()
    WHERE id = %s AND status = 'pending'"""

# --- Передачи ---

SQL_TRANSFERS = """SELECT t.id, t.request_id, t.copy_id, b.title AS book_title,
       c.inventory_number, ol.name AS owner_library_name,
       tl.name AS to_library_name,
       t.date_from, t.date_until, t.returned_at, t.returned_by_app_user_id
FROM transfer t
JOIN copy c ON c.id = t.copy_id
JOIN book b ON b.id = c.book_id
JOIN request r ON r.id = t.request_id
JOIN library ol ON ol.id = c.owner_library_id
JOIN library tl ON tl.id = r.requester_library_id
ORDER BY t.returned_at IS NULL DESC, t.date_until, t.id"""
SQL_TRANSFER_BY_ID = "SELECT id FROM transfer WHERE id = %s"
SQL_RETURN_TRANSFER = """UPDATE transfer
    SET returned_at = CURDATE(), returned_by_app_user_id = %s
    WHERE id = %s AND returned_at IS NULL"""

# --- Сотрудники и журнал действий ---

SQL_STAFF = """SELECT u.id, u.login, u.role, u.library_id, u.is_blocked,
       l.name AS library_name
FROM app_user u
LEFT JOIN library l ON l.id = u.library_id
WHERE u.role <> 'reader'
ORDER BY u.id"""
SQL_STAFF_BY_ID = "SELECT id FROM app_user WHERE id = %s AND role <> 'reader'"
SQL_UPDATE_STAFF_BLOCKED = "UPDATE app_user SET is_blocked = %s WHERE id = %s"
SQL_LOG_ALL = """SELECT al.id, al.app_user_id, u.login, al.action, al.entity,
       al.entity_id, al.performed_at
FROM action_log al
JOIN app_user u ON u.id = al.app_user_id
ORDER BY al.performed_at DESC, al.id DESC"""
SQL_LOG_BY_USER = """SELECT al.id, al.app_user_id, u.login, al.action, al.entity,
       al.entity_id, al.performed_at
FROM action_log al
JOIN app_user u ON u.id = al.app_user_id
WHERE al.app_user_id = %s
ORDER BY al.performed_at DESC, al.id DESC"""

# Русские тексты страниц администратора.
TEXT_LIBRARY_REQUIRED = 'Выберите библиотеку'
TEXT_REQUEST_REVIEWED = 'Заявка уже рассмотрена'
TEXT_NO_COPIES_SELECTED = 'Выберите хотя бы один экземпляр или отклоните заявку'
TEXT_TOO_MANY_COPIES = 'Выбрано больше экземпляров, чем запрошено'
TEXT_CENTRAL_FIRST = 'Сначала выделяются экземпляры центрального фонда'
TEXT_TRANSFER_CLOSED = 'Передача уже закрыта'
TEXT_SELF_BLOCK = 'Нельзя заблокировать собственный вход'
TEXT_ALREADY_BLOCKED = 'Уже заблокирован'
TEXT_ALREADY_UNBLOCKED = 'Уже разблокирован'

# Сообщения об успешных действиях администратора.
MSG_REQUEST_APPROVED = 'Заявка одобрена, экземпляры переданы'
MSG_REQUEST_REJECTED = 'Заявка отклонена'
MSG_TRANSFER_RETURNED = 'Возврат передачи подтверждён'
MSG_STAFF_BLOCKED = 'Сотрудник заблокирован'
MSG_STAFF_UNBLOCKED = 'Сотрудник разблокирован'


# --- Сводка ---


@bp.route('/admin')
@role_required('main_admin')
def index() -> str:
    """Сводка сети: библиотеки, карточки, экземпляры, выдачи, передачи."""
    summary = db.fetch_one(get_db(), SQL_SUMMARY)
    return render_template('admin/index.html', summary=summary)


# --- Фонд ---


@bp.route('/admin/copies')
@role_required('main_admin')
def copies() -> str:
    """Фонд выбранной библиотеки деревом «Автор → Название → экземпляры»."""
    conn = get_db()
    libraries = db.fetch_all(conn, SQL_LIBRARIES)
    library_id = _query_library_id(libraries)
    if library_id is None and libraries:
        # Без выбора показывается первая библиотека сети.
        library_id = libraries[0]['id']
    copies_rows = db.fetch_all(conn, SQL_COPIES_INFO, (library_id,))
    authors_rows = db.fetch_all(conn, SQL_CATALOG)
    library_names = {row['id']: row['name'] for row in libraries}
    groups = _fund_tree(copies_rows, authors_rows, library_names)
    return render_template('librarian/copies.html', groups=groups,
                           libraries=libraries, library_id=library_id,
                           library_name=library_names.get(library_id))


@bp.route('/admin/copies/add', methods=['GET', 'POST'])
@role_required('main_admin')
def copy_add() -> Response | str:
    """Добавление экземпляра в выбранную библиотеку: поиск карточки по ISBN."""
    if request.method == 'POST':
        return _save_copy()
    conn = get_db()
    libraries = db.fetch_all(conn, SQL_LIBRARIES)
    library_id = _query_library_id(libraries)
    isbn_raw = (request.args.get('isbn') or '').strip()
    book = None
    isbn = ''
    if isbn_raw:
        isbn = _digits(isbn_raw)
        if len(isbn) != 13:
            flash(TEXT_ISBN_INVALID, 'error')
            isbn = ''
        else:
            book = db.fetch_one(conn, SQL_BOOK_BY_ISBN, (isbn,))
            if book is None:
                flash(TEXT_CARD_NOT_FOUND, 'error')
    return render_template('librarian/copy_add.html', book=book, isbn=isbn,
                           libraries=libraries, library_id=library_id)


def _save_copy() -> Response:
    """Записать экземпляр выбранной библиотеки одной транзакцией."""
    conn = get_db()
    book_id_raw = request.form.get('book_id') or ''
    inventory = (request.form.get('inventory_number') or '').strip()
    library_id = _form_library_id()
    book = None
    if book_id_raw.isdigit():
        # Архивную карточку пополнять нельзя: отбор по is_archived = 0.
        book = db.fetch_one(conn, SQL_BOOK_FOR_COPY, (int(book_id_raw),))
    if book is None:
        flash(TEXT_CARD_NOT_FOUND, 'error')
        return redirect(url_for('admin.copy_add'))
    if library_id is None:
        flash(TEXT_LIBRARY_REQUIRED, 'error')
        return redirect(url_for('admin.copy_add', isbn=book['isbn']))
    if not inventory:
        flash(TEXT_INVENTORY_REQUIRED, 'error')
        return redirect(url_for('admin.copy_add', isbn=book['isbn'],
                                library_id=library_id))
    try:
        copy_id = db.execute(conn, SQL_INSERT_COPY,
                             (book['id'], library_id, inventory))
        db.log_action(conn, current_user(), 'copy_add', 'copy', copy_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('добавление экземпляра: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return redirect(url_for('admin.copy_add', isbn=book['isbn'],
                                library_id=library_id))
    flash(MSG_COPY_ADDED)
    return redirect(url_for('admin.copies', library_id=library_id))


@bp.route('/admin/copies/<int:copy_id>/status', methods=['POST'])
@role_required('main_admin')
def copy_status(copy_id: int) -> Response:
    """Смена статуса экземпляра любой библиотеки: lost или available."""
    status = request.form.get('status') or ''
    if status not in ('lost', 'available'):
        abort(404)
    return _update_copy(copy_id, SQL_UPDATE_COPY_STATUS, (status, copy_id),
                        'copy_status')


@bp.route('/admin/copies/<int:copy_id>/archive', methods=['POST'])
@role_required('main_admin')
def copy_archive(copy_id: int) -> Response:
    """Экземпляр в архив: числится, но не выдаётся."""
    return _update_copy(copy_id, SQL_UPDATE_COPY_ARCHIVED, (1, copy_id),
                        'copy_archive')


@bp.route('/admin/copies/<int:copy_id>/unarchive', methods=['POST'])
@role_required('main_admin')
def copy_unarchive(copy_id: int) -> Response:
    """Возврат экземпляра из архива."""
    return _update_copy(copy_id, SQL_UPDATE_COPY_ARCHIVED, (0, copy_id),
                        'copy_unarchive')


def _update_copy(copy_id: int, sql: str, params: tuple,
                 action: str) -> Response:
    """Изменить экземпляр любой библиотеки; несуществующий id — 404,
    повторное действие — сообщение без изменения данных и журнала."""
    conn = get_db()
    copy_row = db.fetch_one(conn, SQL_COPY_BY_ID, (copy_id,))
    if copy_row is None:
        abort(404)
    try:
        # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 — значение уже таково.
        affected = db.execute(conn, sql, params)
        if affected:
            db.log_action(conn, current_user(), action, 'copy', copy_id)
        else:
            flash(TEXT_ALREADY_PROCESSED, 'error')
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('изменение экземпляра: %r', exc)
        flash(db.db_error_text(exc), 'error')
    return redirect(url_for('admin.copies',
                            library_id=copy_row['owner_library_id']))


# --- Карточки книг ---


@bp.route('/admin/books')
@role_required('main_admin')
def books() -> str:
    """Карточки выбранной библиотеки (с действиями) и весь каталог."""
    conn = get_db()
    libraries = db.fetch_all(conn, SQL_LIBRARIES)
    library_id = _query_library_id(libraries)
    own_rows: list[dict] = []
    if library_id is not None:
        own_rows = db.fetch_all(conn, SQL_BOOKS_OF_LIBRARY, (library_id,))
    all_rows = db.fetch_all(conn, SQL_BOOKS_ALL)
    authors_by_book = _authors_by_book(db.fetch_all(conn, SQL_CATALOG))
    q = (request.args.get('q') or '').strip()
    own = _found_books(own_rows, authors_by_book, q)
    every = _found_books(all_rows, authors_by_book, q)
    library_names = {row['id']: row['name'] for row in libraries}
    return render_template('librarian/books.html', own=own,
                           all_books=every, q=q, libraries=libraries,
                           library_id=library_id,
                           library_name=library_names.get(library_id))


@bp.route('/admin/books/new', methods=['GET', 'POST'])
@role_required('main_admin')
def book_new() -> Response | str:
    """Новая карточка книги для выбранной библиотеки."""
    if request.method == 'POST':
        title, isbn, authors, errors = _book_form()
        library_id = _form_library_id()
        if library_id is None:
            errors.append(TEXT_LIBRARY_REQUIRED)
        if not errors:
            return _save_new_book(title, isbn, authors, library_id)
        for message in errors:
            flash(message, 'error')
        return _render_book_form(None, library_id)
    values = {'title': '', 'isbn': request.args.get('isbn', ''),
              'authors': ''}
    libraries = _libraries()
    return render_template('librarian/book_form.html', book=None,
                           values=values, libraries=libraries,
                           library_id=_query_library_id(libraries))


def _save_new_book(title: str, isbn: str,
                   authors: list[tuple[str, str, str | None]],
                   library_id: int) -> Response:
    """Записать карточку, связи с авторами и журнал одной транзакцией."""
    conn = get_db()
    try:
        book_id = db.execute(conn, SQL_INSERT_BOOK,
                             (title, isbn, library_id))
        _replace_authors(conn, book_id, authors)
        db.log_action(conn, current_user(), 'book_add', 'book', book_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('новая карточка: %r', exc)
        flash(_book_error_text(exc), 'error')
        return _render_book_form(None, library_id)
    flash(MSG_BOOK_CREATED)
    return redirect(url_for('admin.books', library_id=library_id))


@bp.route('/admin/books/<int:book_id>/edit', methods=['GET', 'POST'])
@role_required('main_admin')
def book_edit(book_id: int) -> Response | str:
    """Редактирование карточки любой библиотеки: UPDATE, затем связи."""
    if request.method == 'POST':
        title, isbn, authors, errors = _book_form()
        if not errors:
            return _save_book_edit(book_id, title, isbn, authors)
        for message in errors:
            flash(message, 'error')
    conn = get_db()
    book = db.fetch_one(conn, SQL_BOOK_BY_ID, (book_id,))
    if book is None:
        abort(404)
    if request.method == 'POST':
        return _render_book_form(book)
    values = {'title': book['title'], 'isbn': book['isbn'],
              'authors': _book_authors_text(conn, book_id)}
    return render_template('librarian/book_form.html', book=book,
                           values=values)


def _save_book_edit(book_id: int, title: str, isbn: str,
                    authors: list[tuple[str, str, str | None]]) -> Response:
    """Изменить карточку: сначала UPDATE (0 строк и нет карточки — 404),
    затем замена связей с авторами."""
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_BOOK, (title, isbn, book_id))
        # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 бывает и у существующей
        # карточки с теми же значениями. Несуществующий id узнаётся выборкой.
        if affected == 0 and db.fetch_one(conn, SQL_BOOK_BY_ID,
                                          (book_id,)) is None:
            abort(404)
        _replace_authors(conn, book_id, authors)
        db.log_action(conn, current_user(), 'book_edit', 'book', book_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('изменение карточки: %r', exc)
        flash(_book_error_text(exc), 'error')
        return _render_book_form(db.fetch_one(get_db(), SQL_BOOK_BY_ID,
                                              (book_id,)))
    flash(MSG_BOOK_EDITED)
    return redirect(url_for('admin.books'))


@bp.route('/admin/books/<int:book_id>/archive', methods=['POST'])
@role_required('main_admin')
def book_archive(book_id: int) -> Response:
    """Карточка в архив: из каталога исчезает, в базе остаётся."""
    return _set_book_archived(book_id, 1)


@bp.route('/admin/books/<int:book_id>/unarchive', methods=['POST'])
@role_required('main_admin')
def book_unarchive(book_id: int) -> Response:
    """Возврат карточки из архива в общий каталог."""
    return _set_book_archived(book_id, 0)


def _set_book_archived(book_id: int, archived: int) -> Response:
    """Изменить признак архива карточки; несуществующий id — 404,
    повторное действие — сообщение без изменения данных и журнала."""
    conn = get_db()
    book = db.fetch_one(conn, SQL_BOOK_BY_ID, (book_id,))
    if book is None:
        abort(404)
    try:
        # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 — признак уже таков.
        affected = db.execute(conn, SQL_UPDATE_BOOK_ARCHIVED,
                              (archived, book_id))
        if affected:
            action = 'book_archive' if archived else 'book_unarchive'
            db.log_action(conn, current_user(), action, 'book', book_id)
        else:
            flash(TEXT_ALREADY_PROCESSED, 'error')
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('архив карточки: %r', exc)
        flash(db.db_error_text(exc), 'error')
    return redirect(url_for('admin.books',
                            library_id=book['owner_library_id']))


@bp.route('/admin/books/<int:book_id>/delete', methods=['POST'])
@role_required('main_admin')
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
    return redirect(url_for('admin.books'))


# --- Читатели ---


@bp.route('/admin/readers')
@role_required('main_admin')
def readers() -> str:
    """Читатели всех библиотек с фильтрами по библиотеке и статусу."""
    status = (request.args.get('status') or '').strip()
    if status not in READER_STATUS:
        status = ''
    conn = get_db()
    libraries = db.fetch_all(conn, SQL_LIBRARIES)
    library_id = _query_library_id(libraries)
    rows = db.fetch_all(conn, SQL_READERS,
                        (status or None, status or None,
                         library_id, library_id))
    for row in rows:
        row['status_label'] = READER_STATUS.get(row['status'], row['status'])
    statuses = list(READER_STATUS.items())
    return render_template('librarian/readers.html', readers=rows,
                           statuses=statuses, status=status,
                           libraries=libraries, library_id=library_id)


@bp.route('/admin/readers/add', methods=['GET', 'POST'])
@role_required('main_admin')
def reader_add() -> Response | str:
    """Новый читатель выбранной библиотеки: логин и пароль — по желанию."""
    if request.method == 'POST':
        errors = _reader_form_errors()
        library_id = _form_library_id()
        if library_id is None:
            errors.append(TEXT_LIBRARY_REQUIRED)
        if not errors:
            return _save_reader(library_id)
        for message in errors:
            flash(message, 'error')
        return _render_reader_form(_libraries(), library_id)
    libraries = _libraries()
    return _render_reader_form(libraries, _query_library_id(libraries))


def _save_reader(library_id: int) -> Response:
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
        reader_id = db.execute(conn, SQL_INSERT_READER, (
            last_name, first_name, patronymic, library_id, None, 'pending'))
        if login_name:
            db.execute(conn, SQL_INSERT_READER_USER, (
                login_name, generate_password_hash(password), reader_id))
        if activate:
            db.execute(conn, SQL_UPDATE_READER_APPROVE, (
                _ticket_number(reader_id, library_id), reader_id))
        db.log_action(conn, current_user(), 'reader_add', 'reader', reader_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('добавление читателя: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return redirect(url_for('admin.readers'))
    flash(MSG_READER_ADDED)
    return redirect(url_for('admin.readers', library_id=library_id))


@bp.route('/admin/readers/<int:reader_id>')
@role_required('main_admin')
def reader_detail(reader_id: int) -> str:
    """Страница читателя любой библиотеки: билет, выдачи, история."""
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


@bp.route('/admin/readers/<int:reader_id>/edit', methods=['POST'])
@role_required('main_admin')
def reader_edit(reader_id: int) -> Response | str:
    """Изменение фамилии, имени и отчества читателя любой библиотеки;
    при ошибке форма показывается с введёнными значениями, а не из базы."""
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
        # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 бывает и у существующего
        # читателя с теми же значениями. Несуществующий id узнаётся выборкой.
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
    return redirect(url_for('admin.reader_detail', reader_id=reader_id))


@bp.route('/admin/readers/<int:reader_id>/approve', methods=['POST'])
@role_required('main_admin')
def reader_approve(reader_id: int) -> Response:
    """Одобрение: активация билета с номером по библиотеке читателя."""
    reader = db.fetch_one(get_db(), SQL_READER_BY_ID, (reader_id,))
    if reader is None:
        abort(404)
    ticket = _ticket_number(reader_id, reader['library_id'])
    return _reader_transition(reader_id, SQL_UPDATE_READER_APPROVE,
                              (ticket, reader_id), 'reader_approve',
                              MSG_READER_APPROVED)


@bp.route('/admin/readers/<int:reader_id>/reject', methods=['POST'])
@role_required('main_admin')
def reader_reject(reader_id: int) -> Response:
    """Отклонение читателя, ожидающего проверки."""
    return _reader_transition(reader_id, SQL_UPDATE_READER_REJECT,
                              (reader_id,), 'reader_reject',
                              MSG_READER_REJECTED)


@bp.route('/admin/readers/<int:reader_id>/block', methods=['POST'])
@role_required('main_admin')
def reader_block(reader_id: int) -> Response:
    """Блокировка читателя и его учётной записи входа."""
    return _reader_transition(reader_id, SQL_UPDATE_READER_BLOCK,
                              (reader_id,), 'reader_block', MSG_READER_BLOCKED,
                              account_blocked=1)


@bp.route('/admin/readers/<int:reader_id>/unblock', methods=['POST'])
@role_required('main_admin')
def reader_unblock(reader_id: int) -> Response:
    """Разблокировка: статус по билету, учётная запись включается."""
    return _reader_transition(reader_id, SQL_UPDATE_READER_UNBLOCK,
                              (reader_id,), 'reader_unblock',
                              MSG_READER_UNBLOCKED, account_blocked=0)


@bp.route('/admin/readers/<int:reader_id>/password', methods=['POST'])
@role_required('main_admin')
def reader_password(reader_id: int) -> Response:
    """Сброс пароля входа читателя (учётной записи приложения)."""
    password = request.form.get('password') or ''
    # maxlength формы — только подсказка браузера: предел проверяется
    # и на сервере (единая политика паролей, B7 внешнего ревью).
    if len(password) < 8:
        flash(TEXT_PASSWORD_SHORT, 'error')
        return redirect(url_for('admin.reader_detail', reader_id=reader_id))
    if len(password) > 128:
        flash(TEXT_PASSWORD_LONG, 'error')
        return redirect(url_for('admin.reader_detail', reader_id=reader_id))
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_READER_USER_PASSWORD, (
            generate_password_hash(password), reader_id))
        if affected == 0:
            # Учётной записи нет или читателя нет: читателя нет — 404.
            if db.fetch_one(conn, SQL_READER_BY_ID, (reader_id,)) is None:
                abort(404)
            flash(TEXT_READER_NO_ACCOUNT, 'error')
            return redirect(url_for('admin.reader_detail',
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
    return redirect(url_for('admin.reader_detail', reader_id=reader_id))


def _reader_transition(reader_id: int, sql: str, params: tuple,
                       action: str, message: str,
                       account_blocked: int | None = None) -> Response:
    """Смена статуса читателя (и блокировки его входа) одной транзакцией;
    0 строк — читатель уже обработан (несуществующий id отсеян выборкой)."""
    conn = get_db()
    reader = db.fetch_one(conn, SQL_READER_BY_ID, (reader_id,))
    if reader is None:
        abort(404)
    try:
        affected = db.execute(conn, sql, params)
        if affected == 0:
            # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 — уже обработан.
            flash(TEXT_READER_ALREADY, 'error')
            return redirect(url_for('admin.readers'))
        if account_blocked is not None:
            db.execute(conn, SQL_UPDATE_READER_USER_BLOCKED,
                       (account_blocked, reader_id))
        db.log_action(conn, current_user(), action, 'reader', reader_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('статус читателя: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return redirect(url_for('admin.readers'))
    flash(message)
    return redirect(url_for('admin.readers'))


# --- Заявки и выделение экземпляров ---


@bp.route('/admin/requests')
@role_required('main_admin')
def requests() -> str:
    """Заявки всех библиотек: по умолчанию ожидающие рассмотрения."""
    filter_name = (request.args.get('filter') or '').strip()
    sql = SQL_REQUESTS_ALL if filter_name == 'all' else SQL_REQUESTS_PENDING
    rows = db.fetch_all(get_db(), sql)
    for row in rows:
        row['status_label'] = request_status(row)
    return render_template('admin/requests.html', requests=rows,
                           filter_name=filter_name)


@bp.route('/admin/requests/<int:request_id>')
@role_required('main_admin')
def request_detail(request_id: int) -> str:
    """Страница заявки: кто просит, книга, количество, срок, статус
    (считается по передачам); свободные экземпляры с флажками
    (центральный фонд первым)."""
    conn = get_db()
    req = db.fetch_one(conn, SQL_REQUEST_BY_ID, (request_id,))
    if req is None:
        abort(404)
    req['status_label'] = request_status(req)
    free_copies: list[dict] = []
    if req['status'] == 'pending':
        free_copies = db.fetch_all(conn, SQL_FREE_COPIES, (req['book_id'],))
    return render_template('admin/request_detail.html', req=req,
                           free_copies=free_copies)


@bp.route('/admin/requests/<int:request_id>/allocate', methods=['POST'])
@role_required('main_admin')
def request_allocate(request_id: int) -> Response:
    """Одобрение заявки и выделение экземпляров одной транзакцией."""
    conn = get_db()
    req = db.fetch_one(conn, SQL_REQUEST_BY_ID, (request_id,))
    if req is None:
        abort(404)
    if req['status'] != 'pending':
        flash(TEXT_REQUEST_REVIEWED, 'error')
        return redirect(url_for('admin.request_detail', request_id=request_id))
    selected = _selected_copy_ids()
    if not selected:
        flash(TEXT_NO_COPIES_SELECTED, 'error')
        return redirect(url_for('admin.request_detail', request_id=request_id))
    # Отбор: остаются экземпляры книги заявки (прочие id — не для неё).
    book_copy_ids = {row['id'] for row in db.fetch_all(
        conn, SQL_BOOK_COPY_IDS, (req['book_id'],))}
    valid = [copy_id for copy_id in selected if copy_id in book_copy_ids]
    if not valid:
        flash(TEXT_NO_COPIES_SELECTED, 'error')
        return redirect(url_for('admin.request_detail', request_id=request_id))
    if len(valid) > req['quantity']:
        flash(TEXT_TOO_MANY_COPIES, 'error')
        return redirect(url_for('admin.request_detail', request_id=request_id))
    # Правило «сначала центральный фонд»: невыбранный свободный экземпляр
    # центрального фонда при выбранном экземпляре другой библиотеки.
    free_copies = db.fetch_all(conn, SQL_FREE_COPIES, (req['book_id'],))
    free_by_id = {row['id']: row for row in free_copies}
    valid_set = set(valid)
    unselected_central = any(row['is_central'] and row['id'] not in valid_set
                             for row in free_copies)
    selected_other = any(copy_id in free_by_id
                         and not free_by_id[copy_id]['is_central']
                         for copy_id in valid)
    if unselected_central and selected_other:
        flash(TEXT_CENTRAL_FIRST, 'error')
        return redirect(url_for('admin.request_detail', request_id=request_id))
    try:
        affected = db.execute(conn, SQL_UPDATE_REQUEST_APPROVED,
                              (current_user()['id'], request_id))
        if affected == 0:
            # WHERE status = 'pending': 0 строк — заявку рассмотрели раньше.
            db.rollback(conn)
            flash(TEXT_REQUEST_REVIEWED, 'error')
            return redirect(url_for('admin.request_detail',
                                    request_id=request_id))
        for copy_id in valid:
            db.execute(conn, SQL_INSERT_TRANSFER,
                       (request_id, copy_id, req['date_until']))
        db.log_action(conn, current_user(), 'request_approve', 'request',
                      request_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        # Любая ошибка, в том числе триггера, откатывает транзакцию целиком.
        db.rollback(conn)
        current_app.logger.error('выделение экземпляров: %r', exc)
        flash(db.db_error_text(exc), 'error')
        return redirect(url_for('admin.request_detail', request_id=request_id))
    flash(MSG_REQUEST_APPROVED)
    return redirect(url_for('admin.requests'))


@bp.route('/admin/requests/<int:request_id>/reject', methods=['POST'])
@role_required('main_admin')
def request_reject(request_id: int) -> Response:
    """Отклонение заявки, ожидающей рассмотрения."""
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_REQUEST_REJECTED,
                              (current_user()['id'], request_id))
        if affected == 0:
            # WHERE status = 'pending': 0 строк — заявки нет (404)
            # или она уже рассмотрена.
            if db.fetch_one(conn, SQL_REQUEST_BY_ID, (request_id,)) is None:
                abort(404)
            flash(TEXT_REQUEST_REVIEWED, 'error')
            return redirect(url_for('admin.requests'))
        db.log_action(conn, current_user(), 'request_reject', 'request',
                      request_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('отклонение заявки: %r', exc)
        flash(db.db_error_text(exc), 'error')
    else:
        flash(MSG_REQUEST_REJECTED)
    return redirect(url_for('admin.requests'))


# --- Передачи ---


@bp.route('/admin/transfers')
@role_required('main_admin')
def transfers() -> str:
    """Передачи литературы всех библиотек."""
    rows = db.fetch_all(get_db(), SQL_TRANSFERS)
    return render_template('admin/transfers.html', transfers=rows)


@bp.route('/admin/transfers/<int:transfer_id>/return', methods=['POST'])
@role_required('main_admin')
def transfer_return(transfer_id: int) -> Response:
    """Подтвердить возврат передачи любой библиотеки."""
    conn = get_db()
    try:
        # Отбор returned_at IS NULL не даёт закрыть уже закрытую передачу:
        # 0 строк — передачи нет (404) либо возврат уже подтверждён.
        affected = db.execute(conn, SQL_RETURN_TRANSFER,
                              (current_user()['id'], transfer_id))
        if affected == 0:
            if db.fetch_one(conn, SQL_TRANSFER_BY_ID, (transfer_id,)) is None:
                abort(404)
            flash(TEXT_TRANSFER_CLOSED, 'error')
            return redirect(url_for('admin.transfers'))
        db.log_action(conn, current_user(), 'transfer_return', 'transfer',
                      transfer_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('возврат передачи: %r', exc)
        flash(db.db_error_text(exc), 'error')
    else:
        flash(MSG_TRANSFER_RETURNED)
    return redirect(url_for('admin.transfers'))


# --- Сотрудники ---


@bp.route('/admin/staff')
@role_required('main_admin')
def staff() -> str:
    """Сотрудники сети: логины, роли, библиотеки, блокировка входа."""
    rows = db.fetch_all(get_db(), SQL_STAFF)
    for row in rows:
        row['role_label'] = ROLE_NAMES.get(row['role'], row['role'])
    return render_template('admin/staff.html', staff=rows)


@bp.route('/admin/staff/<int:user_id>/block', methods=['POST'])
@role_required('main_admin')
def staff_block(user_id: int) -> Response:
    """Блокировка входа сотрудника; себя заблокировать нельзя."""
    return _set_staff_blocked(user_id, 1)


@bp.route('/admin/staff/<int:user_id>/unblock', methods=['POST'])
@role_required('main_admin')
def staff_unblock(user_id: int) -> Response:
    """Разблокировка входа сотрудника."""
    return _set_staff_blocked(user_id, 0)


def _set_staff_blocked(user_id: int, blocked: int) -> Response:
    """Изменить блокировку входа сотрудника; несуществующий id — 404,
    повторное действие — сообщение без изменения данных и журнала."""
    if blocked and user_id == current_user()['id']:
        flash(TEXT_SELF_BLOCK, 'error')
        return redirect(url_for('admin.staff'))
    conn = get_db()
    try:
        # UPDATE возвращает ИЗМЕНЁННЫЕ строки: 0 — флаг уже таков.
        affected = db.execute(conn, SQL_UPDATE_STAFF_BLOCKED,
                              (blocked, user_id))
        if affected == 0 and db.fetch_one(conn, SQL_STAFF_BY_ID,
                                          (user_id,)) is None:
            abort(404)
        if affected == 0:
            already = TEXT_ALREADY_BLOCKED if blocked \
                else TEXT_ALREADY_UNBLOCKED
            flash(already, 'error')
            return redirect(url_for('admin.staff'))
        action = 'staff_block' if blocked else 'staff_unblock'
        db.log_action(conn, current_user(), action, 'app_user', user_id)
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('блокировка сотрудника: %r', exc)
        flash(db.db_error_text(exc), 'error')
    else:
        flash(MSG_STAFF_BLOCKED if blocked else MSG_STAFF_UNBLOCKED)
    return redirect(url_for('admin.staff'))


# --- Журнал действий ---


@bp.route('/admin/log')
@role_required('main_admin')
def log() -> str:
    """Журнал действий всех сотрудников; фильтр по номеру сотрудника."""
    user_raw = (request.args.get('user_id') or '').strip()
    user_id = int(user_raw) if user_raw.isdigit() else None
    conn = get_db()
    if user_id is None:
        rows = db.fetch_all(conn, SQL_LOG_ALL)
    else:
        rows = db.fetch_all(conn, SQL_LOG_BY_USER, (user_id,))
    return render_template('admin/log.html', entries=rows, user_id=user_id)


# --- Вспомогательные функции ---


def _libraries() -> list[dict]:
    """Библиотеки сети (id и имя)."""
    return db.fetch_all(get_db(), SQL_LIBRARIES)


def _query_library_id(libraries: list[dict]) -> int | None:
    """Библиотека из адреса страницы (None — не выбрана или неверна)."""
    raw = (request.args.get('library_id') or '').strip()
    if raw.isdigit():
        library_id = int(raw)
        if any(row['id'] == library_id for row in libraries):
            return library_id
    return None


def _form_library_id() -> int | None:
    """Библиотека из формы (None — не выбрана или неверна)."""
    raw = (request.form.get('library_id') or '').strip()
    if raw.isdigit():
        row = db.fetch_one(get_db(), SQL_LIBRARY_BY_ID, (int(raw),))
        if row is not None:
            return int(raw)
    return None


def _selected_copy_ids() -> list[int]:
    """Разобрать отмеченные в форме экземпляры: цифры, без повторов."""
    ids: list[int] = []
    for raw in request.form.getlist('copy_ids'):
        if raw.isdigit() and int(raw) not in ids:
            ids.append(int(raw))
    return ids


def _ticket_number(reader_id: int, library_id: int) -> str:
    """Номер билета «Б-<библиотека читателя>-<читатель>» (уникален)."""
    return f"Б-{library_id}-{reader_id}"


def _render_reader_form(libraries: list[dict],
                        library_id: int | None = None) -> str:
    """Форма читателя со значениями, введёнными пользователем."""
    values = {name: request.form.get(name) or ''
              for name in ('last_name', 'first_name', 'patronymic', 'login')}
    return render_template('librarian/reader_form.html', values=values,
                           libraries=libraries, library_id=library_id)


def _render_book_form(book: dict | None,
                      library_id: int | None = None) -> str:
    """Форма карточки со значениями, введёнными пользователем."""
    values = {'title': (request.form.get('title') or '').strip(),
              'isbn': request.form.get('isbn') or '',
              'authors': request.form.get('authors') or ''}
    return render_template('librarian/book_form.html', book=book,
                           values=values, libraries=_libraries(),
                           library_id=library_id)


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


def _resolve_author_id(conn: MySQLConnection, last_name: str, first_name: str,
                       patronymic: str | None) -> int:
    """Найти автора в справочнике или добавить нового."""
    row = db.fetch_one(conn, SQL_AUTHOR_ID,
                       (last_name, first_name, patronymic))
    if row is not None:
        return row['id']
    return db.execute(conn, SQL_INSERT_AUTHOR,
                      (last_name, first_name, patronymic))


def _replace_authors(conn: MySQLConnection, book_id: int,
                     authors: list[tuple[str, str, str | None]]) -> None:
    """Заменить связи книги с авторами (внутри транзакции карточки)."""
    db.execute(conn, SQL_DELETE_BOOK_AUTHORS, (book_id,))
    for last_name, first_name, patronymic in authors:
        author_id = _resolve_author_id(conn, last_name, first_name, patronymic)
        db.execute(conn, SQL_INSERT_BOOK_AUTHOR, (book_id, author_id))


def _book_authors_text(conn: MySQLConnection, book_id: int) -> str:
    """Текущие авторы книги строками «Фамилия Имя Отчество»."""
    lines: list[str] = []
    for row in db.fetch_all(conn, SQL_BOOK_AUTHORS, (book_id,)):
        parts = (row['last_name'], row['first_name'], row['patronymic'])
        lines.append(' '.join(part for part in parts if part))
    return '\n'.join(lines)


def _book_error_text(exc: Exception) -> str:
    """Текст ошибки записи карточки: повтор ISBN или общий."""
    if getattr(exc, 'errno', None) == 1062:
        return TEXT_DUP_ISBN
    return db.db_error_text(exc)
