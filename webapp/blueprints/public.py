# Автор: Кошелева Екатерина
"""Чертёж public: общий каталог библиотечной сети, открытый анонимно."""

from __future__ import annotations

import re

from flask import (Blueprint, Response, flash, redirect, render_template,
                   request)
from mysql.connector import MySQLConnection

from webapp import db
from webapp.auth import get_db

bp = Blueprint('public', __name__)

SQL_CATALOG = """
SELECT c.author_id, c.author_last_name, c.author_first_name, c.author_patronymic,
       c.book_id, c.book_title, b.isbn
FROM v_catalog c
JOIN v_book_all b ON b.id = c.book_id
WHERE c.book_title LIKE %s
   OR CONCAT_WS(' ', c.author_last_name, c.author_first_name, c.author_patronymic) LIKE %s
ORDER BY c.author_id IS NULL, c.author_last_name, c.author_first_name,
         c.author_patronymic, c.book_title"""

SQL_CATALOG_BY_ISBN = """
SELECT c.author_id, c.author_last_name, c.author_first_name, c.author_patronymic,
       c.book_id, c.book_title, b.isbn
FROM v_catalog c
JOIN v_book_all b ON b.id = c.book_id
WHERE b.isbn = %s
ORDER BY c.author_id IS NULL, c.author_last_name, c.author_first_name,
         c.author_patronymic, c.book_title"""

SQL_FREE_LIBRARIES = """
SELECT f.book_id, l.name AS library_name, f.free_count
FROM v_catalog_free f
JOIN v_library l ON l.id = f.library_id
ORDER BY f.book_id, l.name"""

# Нецифровые знаки (дефисы, пробелы) отбрасываются из введённого ISBN.
_ISBN_NOT_DIGIT = re.compile(r'\D')

# Тексты страницы каталога.
TEXT_ISBN_INVALID = 'ISBN должен содержать 13 знаков'
TEXT_NO_AUTHOR = 'Без автора'


@bp.route('/')
def index() -> Response:
    """Корень сайта переводит в общий каталог."""
    return redirect('/catalog')


@bp.route('/catalog')
def catalog() -> str:
    """Общий каталог: поиск по названию, автору и ISBN, свободные
    экземпляры по библиотекам сети."""
    conn = get_db()
    q = (request.args.get('q') or '').strip()
    isbn_raw = (request.args.get('isbn') or '').strip()
    rows: list[dict] | None
    if isbn_raw:
        isbn = _ISBN_NOT_DIGIT.sub('', isbn_raw)
        if len(isbn) != 13:
            flash(TEXT_ISBN_INVALID, 'error')
            rows = None
        else:
            rows = db.fetch_all(conn, SQL_CATALOG_BY_ISBN, (isbn,))
    else:
        pattern = f'%{q}%'
        rows = db.fetch_all(conn, SQL_CATALOG, (pattern, pattern))
    if rows is None:
        # Неверный ISBN: результаты не показываются, сообщение — flash.
        groups: list[dict] = []
        nothing_found = False
    else:
        groups = _group_by_author(rows, _free_libraries(conn))
        nothing_found = not groups
    return render_template('public/catalog.html', groups=groups,
                           nothing_found=nothing_found, q=q, isbn=isbn_raw)


def _free_libraries(conn: MySQLConnection) -> dict[int, list[dict]]:
    """Библиотеки со свободными экземплярами, сгруппированные по книгам."""
    result: dict[int, list[dict]] = {}
    for row in db.fetch_all(conn, SQL_FREE_LIBRARIES):
        result.setdefault(row['book_id'], []).append(row)
    return result


def _group_by_author(rows: list[dict],
                     free: dict[int, list[dict]]) -> list[dict]:
    """Сгруппировать строки каталога по авторам (автор без id — «Без
    автора», он в конце благодаря сортировке SQL): автор → его книги."""
    groups: list[dict] = []
    by_author: dict[int | None, dict] = {}
    for row in rows:
        author = by_author.get(row['author_id'])
        if author is None:
            author = {'title': _author_title(row), 'books': []}
            by_author[row['author_id']] = author
            groups.append(author)
        author['books'].append({
            'title': row['book_title'],
            'isbn': row['isbn'],
            'free': free.get(row['book_id'], []),
        })
    return groups


def _author_title(row: dict) -> str:
    """Заголовок группы: «Фамилия Имя Отчество»; без автора — «Без автора»."""
    if row['author_id'] is None:
        return TEXT_NO_AUTHOR
    parts = (row['author_last_name'], row['author_first_name'],
             row['author_patronymic'])
    return ' '.join(part for part in parts if part)
