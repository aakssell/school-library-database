# Автор: Кошелева Екатерина
"""Чертёж auth: вход, выход, регистрация; средства разграничения доступа."""

from __future__ import annotations

import functools
import re
import threading
import time

import mysql.connector
from flask import (Blueprint, Response, abort, current_app, flash, g,
                   redirect, render_template, request, session, url_for)
from mysql.connector import MySQLConnection
from werkzeug.security import check_password_hash, generate_password_hash

from webapp import db

bp = Blueprint('auth', __name__)

SQL_USER_BY_LOGIN = "SELECT * FROM v_app_user_login WHERE login = %s"
SQL_USER_BY_ID = "SELECT * FROM v_app_user_login WHERE id = %s"
SQL_READER_STATUS = "SELECT status FROM v_my_reader"
SQL_INSERT_READER = """INSERT INTO v_reader_signup
    (last_name, first_name, patronymic, library_id, status)
    VALUES (%s, %s, %s, %s, 'pending')"""
SQL_INSERT_APP_USER = """INSERT INTO v_app_user_signup
    (login, password_hash, role, library_id, reader_id, is_blocked)
    VALUES (%s, %s, 'reader', NULL, %s, 0)"""
SQL_LIBRARIES = "SELECT id, name FROM v_library ORDER BY id"

# Домашняя страница роли (маршруты задач 5–11 плана).
_HOME_BY_ROLE = {
    'reader': '/my/loans',
    'librarian': '/librarian/copies',
    'main_admin': '/admin',
}

# Логин 3–50 знаков: буквы (латиница и кириллица), цифры, _, -, .
_LOGIN_RE = re.compile(r'[A-Za-zА-Яа-яЁё0-9_.-]{3,50}')

# Предельные длины логина и пароля (совпадают с maxlength форм).
MAX_LOGIN = 50
MAX_PASSWORD = 128

# Сообщения об ошибках входа.
_LOGIN_FAIL_TEXT = 'Неверный логин или пароль'
_USER_BLOCKED_TEXT = 'Учётная запись заблокирована'
_READER_BLOCKED_TEXT = 'Читательский билет заблокирован'
_READER_REJECTED_TEXT = 'Читательский билет отклонён'
_DB_UNAVAILABLE_TEXT = ('Учётная запись базы данных недоступна. '
                        'Обратитесь к администратору')
_LOGIN_TOO_LONG_TEXT = 'Логин — не более 50 знаков'
_PASSWORD_TOO_LONG_TEXT = 'Пароль — не более 128 знаков'


def current_user() -> dict | None:
    """Текущий пользователь запроса (g.user) или None."""
    return getattr(g, 'user', None)


def load_user() -> None:
    """Загрузить пользователя из сессии до запроса (общий before_request).

    Блокировка действует сразу: если учётная запись заблокирована или билет
    читателя отклонён/заблокирован после входа, сессия закрывается —
    пользователь отправляется на страницу входа (B1 внешнего ревью).
    """
    g.user = None
    # Статика не требует ни пользователя, ни обращения к базе.
    if request.path.startswith('/static/'):
        return
    uid = session.get('uid')
    if uid is None:
        return
    conn = _shared()
    user = db.fetch_one(conn, SQL_USER_BY_ID, (uid,))
    if user is None:
        session.clear()
        return
    if user['is_blocked']:
        session.clear()
        return
    g.user = user
    if user['role'] == 'reader':
        # @reader_id задаётся на общем подключении до чтения v_my_reader.
        db.execute(conn, db.SQL_SET_READER_ID, (user['reader_id'],))
        row = db.fetch_one(conn, SQL_READER_STATUS)
        status = row['status'] if row else None
        if status in ('blocked', 'rejected'):
            session.clear()
            g.user = None
            return
        g.user['reader_status'] = status


def get_db() -> MySQLConnection:
    """Подключение для обработки запроса: аноним и читатель — общее
    (у читателя задан @reader_id), сотрудник — личное (g.db)."""
    user = current_user()
    if user is None or user['role'] == 'reader':
        return _shared()
    if g.get('db') is None:
        g.db = db.staff_connection(current_app.config['SETTINGS'], user)
    return g.db


def login_required(view):
    """Декоратор обработчика: без входа — переход на страницу входа."""

    @functools.wraps(view)
    def wrapped(**kwargs):
        if current_user() is None:
            return redirect('/login')
        return view(**kwargs)

    return wrapped


def role_required(*roles: str):
    """Декоратор обработчика: требует вход и одну из ролей, иначе 403."""

    def decorator(view):
        @login_required
        @functools.wraps(view)
        def wrapped(**kwargs):
            if current_user()['role'] not in roles:
                abort(403)
            return view(**kwargs)

        return wrapped

    return decorator


def _shared() -> MySQLConnection:
    """Общее подключение app_reader запроса (создаётся при первом обращении)."""
    if g.get('shared') is None:
        g.shared = db.shared_connection(current_app.config['SETTINGS'])
    return g.shared


# Ограничение частоты входа и регистрации (R1 внешнего ревью):
# неудачные входы и регистрации считаются по паре «логин — адрес»
# и «адрес» в памяти процесса; пороги выбраны много выше потребностей
# тестов, чтобы батарея проверок их не задевала.
_LOGIN_FAILURES: dict[tuple[str, str], list[float]] = {}
_REGISTER_ATTEMPTS: dict[str, list[float]] = {}
_RATE_GUARD = threading.Lock()
_LOGIN_FAIL_LIMIT = 10          # неудачных входов ...
_LOGIN_FAIL_WINDOW = 15 * 60    # ... за 15 минут
_REGISTER_LIMIT = 20            # регистраций ...
_REGISTER_WINDOW = 60 * 60      # ... за час


def _prune(events: list[float], window: float, now: float) -> list[float]:
    """Только события внутри окна."""
    return [t for t in events if now - t < window]


def _client_ip() -> str:
    return request.remote_addr or 'unknown'


def _login_limited(login_name: str) -> bool:
    """Слишком много неудачных попыток входа с этим логином."""
    key = (login_name.strip().lower(), _client_ip())
    now = time.monotonic()
    with _RATE_GUARD:
        events = _prune(_LOGIN_FAILURES.get(key, []), _LOGIN_FAIL_WINDOW, now)
        return len(events) >= _LOGIN_FAIL_LIMIT


def _note_login_failure(login_name: str) -> None:
    key = (login_name.strip().lower(), _client_ip())
    now = time.monotonic()
    with _RATE_GUARD:
        events = _prune(_LOGIN_FAILURES.get(key, []), _LOGIN_FAIL_WINDOW, now)
        events.append(now)
        _LOGIN_FAILURES[key] = events


def _clear_login_failures(login_name: str) -> None:
    key = (login_name.strip().lower(), _client_ip())
    with _RATE_GUARD:
        _LOGIN_FAILURES.pop(key, None)


def _register_limited() -> bool:
    """Слишком много регистраций с одного адреса."""
    key = _client_ip()
    now = time.monotonic()
    with _RATE_GUARD:
        events = _prune(_REGISTER_ATTEMPTS.get(key, []),
                        _REGISTER_WINDOW, now)
        return len(events) >= _REGISTER_LIMIT


def _note_register() -> None:
    key = _client_ip()
    now = time.monotonic()
    with _RATE_GUARD:
        events = _prune(_REGISTER_ATTEMPTS.get(key, []),
                        _REGISTER_WINDOW, now)
        events.append(now)
        _REGISTER_ATTEMPTS[key] = events


@bp.route('/login', methods=['GET', 'POST'])
def login() -> Response | str:
    """Страница входа: пароль, блокировки, статус билета, подключение."""
    if request.method == 'POST':
        login_name = (request.form.get('login') or '').strip()
        if _login_limited(login_name):
            # Перебор пароля: вход с этого адреса временно закрыт.
            abort(429)
        error = _login_error()
        if error is None:
            _clear_login_failures(login_name)
            session.clear()
            session['uid'] = g.user['id']
            return redirect(_HOME_BY_ROLE[g.user['role']])
        _note_login_failure(login_name)
        # Неудачная попытка завершает прежний вход: старая сессия
        # не должна жить дальше (у неё уже нет доверия).
        session.clear()
        flash(error, 'error')
    return render_template('auth/login.html', form=request.form)


@bp.route('/logout', methods=['POST'])
def logout() -> Response:
    """Выход: сессия очищается, переход в каталог."""
    session.clear()
    return redirect('/catalog')


@bp.route('/register', methods=['GET', 'POST'])
def register() -> Response | str:
    """Регистрация читателя: проверки и запись одной транзакцией."""
    if request.method == 'POST':
        if _register_limited():
            # Массовая регистрация с одного адреса временно закрыта.
            abort(429)
        _note_register()
        errors = validate_registration(request.form)
        if not errors:
            error = _save_registration(request.form)
            if error is None:
                flash('Регистрация выполнена. Войдите по логину и паролю.')
                return redirect(url_for('auth.login'))
            flash(error, 'error')
        else:
            for message in errors:
                flash(message, 'error')
    libraries = db.fetch_all(_shared(), SQL_LIBRARIES)
    return render_template('auth/register.html',
                           libraries=libraries, form=request.form)


def _login_error() -> str | None:
    """Проверить данные входа; None — вход разрешён (строка в g.user)."""
    login_name = (request.form.get('login') or '').strip()
    password = request.form.get('password') or ''
    user = None
    if login_name and password:
        user = db.fetch_one(_shared(), SQL_USER_BY_LOGIN, (login_name,))
    if user is None or not _password_matches(user, password):
        return _LOGIN_FAIL_TEXT
    if user['is_blocked']:
        return _USER_BLOCKED_TEXT
    if user['role'] == 'reader':
        db.execute(_shared(), db.SQL_SET_READER_ID, (user['reader_id'],))
        row = db.fetch_one(_shared(), SQL_READER_STATUS)
        status = row['status'] if row else None
        if status == 'blocked':
            return _READER_BLOCKED_TEXT
        if status == 'rejected':
            return _READER_REJECTED_TEXT
        if status not in ('pending', 'active'):
            return _LOGIN_FAIL_TEXT
    else:
        try:
            conn = db.staff_connection(current_app.config['SETTINGS'], user)
        except Exception as exc:
            current_app.logger.error('личное подключение %s: %r',
                                      user['login'], exc)
            return _DB_UNAVAILABLE_TEXT
        conn.close()
    g.user = user
    return None


def validate_credentials(form) -> list[str]:
    """Проверить логин, пароль и подтверждение (общая для регистрации
    и читателя, которого заводит библиотекарь); пустой список — ошибок нет."""
    errors: list[str] = []
    login_name = (form.get('login') or '').strip()
    password = form.get('password') or ''
    password_confirm = form.get('password_confirm') or ''
    # Предельные длины проверяются и на сервере: maxlength формы —
    # только подсказка браузера, его можно обойти.
    if len(login_name) > MAX_LOGIN:
        errors.append(_LOGIN_TOO_LONG_TEXT)
    elif _LOGIN_RE.fullmatch(login_name) is None:
        errors.append('Логин — от 3 до 50 знаков: буквы, цифры, '
                      'точка, дефис, подчёркивание')
    if len(password) > MAX_PASSWORD:
        errors.append(_PASSWORD_TOO_LONG_TEXT)
    if len(password) < 8:
        errors.append('Пароль — не менее 8 знаков')
    if password != password_confirm:
        errors.append('Пароли не совпадают')
    return errors


def _password_matches(user: dict, password: str) -> bool:
    """Пароль совпадает с хэшем; длиннее предела — без расчёта scrypt."""
    if len(password) > MAX_PASSWORD:
        return False
    return check_password_hash(user['password_hash'], password)


def validate_registration(form) -> list[str]:
    """Проверить форму регистрации; пустой список — ошибок нет."""
    errors: list[str] = []
    last_name = (form.get('last_name') or '').strip()
    first_name = (form.get('first_name') or '').strip()
    login_name = (form.get('login') or '').strip()
    library_raw = (form.get('library_id') or '').strip()

    if not last_name:
        errors.append('Укажите фамилию')
    if not first_name:
        errors.append('Укажите имя')
    errors.extend(validate_credentials(form))

    library_id = int(library_raw) if library_raw.isdigit() else None
    if library_id is None or library_id not in _library_ids():
        errors.append('Выберите библиотеку')

    if _LOGIN_RE.fullmatch(login_name) is not None and db.fetch_one(
            _shared(), SQL_USER_BY_LOGIN, (login_name,)) is not None:
        errors.append('Такой логин уже занят')
    return errors


def _save_registration(form) -> str | None:
    """Записать читателя и его пользователя одной транзакцией."""
    conn = _shared()
    try:
        reader_id = db.execute(conn, SQL_INSERT_READER, (
            form['last_name'].strip(), form['first_name'].strip(),
            (form.get('patronymic') or '').strip() or None,
            int(form['library_id'])))
        db.execute(conn, SQL_INSERT_APP_USER, (
            form['login'].strip(), generate_password_hash(form['password']),
            reader_id))
        db.commit(conn)
    except mysql.connector.Error as exc:
        db.rollback(conn)
        current_app.logger.error('регистрация: %r', exc)
        return db.db_error_text(exc)
    return None


def _library_ids() -> set[int]:
    """Идентификаторы библиотек сети из общего подключения."""
    rows = db.fetch_all(_shared(), SQL_LIBRARIES)
    return {row['id'] for row in rows}
