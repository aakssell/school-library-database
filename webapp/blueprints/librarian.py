# Автор: Кошелева Екатерина
"""Чертёж librarian: фонд и карточки книг (задача 7 плана)."""

from __future__ import annotations

import re

import mysql.connector
from flask import (Blueprint, Response, abort, current_app, flash, redirect,
                   render_template, request, url_for)
from mysql.connector import MySQLConnection

from webapp import db
from webapp.auth import current_user, get_db, role_required
from webapp.labels import COPY_STATUS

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

# Сообщения об успешных действиях.
MSG_COPY_ADDED = 'Экземпляр добавлен'
MSG_BOOK_CREATED = 'Карточка создана'
MSG_BOOK_EDITED = 'Карточка изменена'
MSG_BOOK_DELETED = 'Карточка удалена'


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
            abort(404)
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
    """Изменить признак архива своего экземпляра; чужой — 404."""
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_COPY_ARCHIVED,
                              (archived, copy_id))
        if affected == 0:
            abort(404)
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
    """Изменить признак архива своей карточки; чужая — 404."""
    conn = get_db()
    try:
        affected = db.execute(conn, SQL_UPDATE_BOOK_ARCHIVED,
                              (archived, book_id))
        if affected == 0:
            abort(404)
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
