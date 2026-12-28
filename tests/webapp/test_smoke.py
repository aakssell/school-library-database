# Автор: Кошелева Екатерина
# Дымовой прогон (задача 12 плана): все страницы чтения под каждой ролью
# отвечают 200 и содержат метку автора; страницы данных при этом
# собираются из тестовых данных db/02_seed.sql.

from __future__ import annotations

from flask.testing import FlaskClient
from werkzeug.test import TestResponse

import dblib
import weblib

# Метка автора в базовом шаблоне (проверяется на каждой странице).
AUTHOR_META = '<meta name="author" content="Кошелева Екатерина">'

# Страницы чтения по ролям (адреса сверены с тестовыми данными сида:
# карточка 2 и читатель 1 — библиотека 2, заявка 1 — одобрена).
ANON_PAGES = ('/catalog', '/login', '/register')
READER_PAGES = ('/my/loans', '/my/notifications')
LIBRARIAN_PAGES = (
    '/librarian/copies', '/librarian/copies/add?isbn=9785170000001',
    '/librarian/books', '/librarian/books/new', '/librarian/books/2/edit',
    '/librarian/readers', '/librarian/readers/add', '/librarian/readers/1',
    '/librarian/loans', '/librarian/debts', '/librarian/requests',
    '/librarian/transfers', '/librarian/notifications', '/librarian/log')
ADMIN_PAGES = (
    '/admin', '/admin/copies', '/admin/copies?library_id=3',
    '/admin/books', '/admin/requests', '/admin/requests/1',
    '/admin/transfers', '/admin/readers', '/admin/staff', '/admin/log')

# Русские названия ролей для названий проверок.
ROLE_TITLES = (
    ('аноним', ANON_PAGES, None),
    ('читатель', READER_PAGES, 't_reader1'),
    ('библиотекарь', LIBRARIAN_PAGES, 't_librarian2'),
    ('администратор', ADMIN_PAGES, 't_admin'),
)


def _check(client: FlaskClient, role: str, path: str) -> None:
    """Страница роли отвечает 200 и содержит метку автора."""
    response: TestResponse = client.get(path)
    dblib.check(f'дым: {role} — {path} — 200 и метка автора',
                response.status_code == 200
                and AUTHOR_META.encode('utf-8') in response.data,
                f'код {response.status_code}')


def run(ctx: dict) -> None:
    """Дымовой прогон страниц чтения всех ролей."""
    app = weblib.make_app(ctx)
    client = weblib.client(app)
    for role_title, pages, login_name in ROLE_TITLES:
        if login_name is not None:
            weblib.login(client, ctx, login_name)
        for path in pages:
            _check(client, role_title, path)
