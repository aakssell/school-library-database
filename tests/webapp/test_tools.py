# Автор: Кошелева Екатерина
# Проверки шифрования и инструментов администратора (задача 3 плана);
# хост учётных записей и адреса из переменных окружения — задача 2 плана docker;
# setup.ensure и repair, создающий недостающие записи, — задача 3 плана docker.
# Пароли проверок случайные, живут только в памяти и нигде не печатаются.

from __future__ import annotations

import contextlib
import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

import mysql.connector
from werkzeug.security import check_password_hash

import dblib
import weblib
import webapp.db as db
from webapp import crypto, settings as settings_mod
from webapp.settings import Settings
from webapp.tools import _root, staff, setup

SQL_USER_BY_LOGIN = """SELECT id, login, password_hash, mysql_pwd_enc, role,
    library_id, reader_id, is_blocked FROM app_user WHERE login = %s"""
SQL_DELETE_APP_USER = "DELETE FROM app_user WHERE id = %s"
SQL_CURRENT_ROLE = "SELECT CURRENT_ROLE() AS role"
SQL_ACCOUNT_HOST = "SELECT host FROM mysql.user WHERE user = %s"

ROLE_READER = 'r_reader'
ROLE_LIBRARIAN = 'r_librarian'
ROLE_MAIN_ADMIN = 'r_main_admin'

# Общая учётная запись стенда: проверки setup.ensure работают с ней через
# LIBAPP_APP_READER_USER и временный файл настроек; реальная app_reader
# и webapp/instance/settings.json не затрагиваются.
SHARED = weblib.SHARED_LOGIN

# Семь шаблонов DDL staff.py, в которых проверяется хост учётной записи.
DDL_TEMPLATES = ('SQL_CREATE_USER', 'SQL_ALTER_PASSWORD', 'SQL_GRANT_ROLE',
                 'SQL_REVOKE_ROLE', 'SQL_LOCK_ACCOUNT', 'SQL_UNLOCK_ACCOUNT',
                 'SQL_DROP_ACCOUNT')

# Переменные окружения адресов, читаемые webapp/tools/_root.py и webapp/run.py.
ENV_ADDRESS_VARS = ('LIBAPP_MYSQL_HOST', 'LIBAPP_MYSQL_PORT',
                    'LIBAPP_BIND_HOST', 'LIBAPP_BIND_PORT')


def _try_connect(login: str, password: str):
    """Войти в MySQL учётной записью login; ошибка или None при успехе."""
    try:
        conn = mysql.connector.connect(
            host=dblib.HOST, port=int(dblib.PORT), user=login, password=password)
    except mysql.connector.Error as exc:
        return exc
    conn.close()
    return None


def _try_set_role(login: str, password: str, mysql_role: str):
    """Войти в MySQL и включить mysql_role; ошибка или None при успехе."""
    try:
        conn = mysql.connector.connect(
            host=dblib.HOST, port=int(dblib.PORT), user=login, password=password)
    except mysql.connector.Error as exc:
        return exc
    try:
        cur = conn.cursor()
        # mysql_role — константа проверки, не пользовательские данные
        cur.execute(f'SET ROLE {mysql_role}')
        cur.close()
    except mysql.connector.Error as exc:
        return exc
    finally:
        conn.close()
    return None


def _row(root, login: str) -> dict:
    """Строка app_user по логину напрямую через root."""
    return _root.root_rows(root, SQL_USER_BY_LOGIN, (login,))[0]


def _cleanup(root, app_user_id: int) -> None:
    """Удалить созданные проверкой строку app_user и учётную запись staff_<id>."""
    dblib.drop_test_account(f'staff_{app_user_id}')
    _root.root_exec(root, SQL_DELETE_APP_USER, (app_user_id,))


def _write_tmp_settings(path: Path, s) -> None:
    """Записать временный settings.json с настройками стенда."""
    values = {
        'db_host': s.db_host,
        'db_port': s.db_port,
        'db_name': s.db_name,
        'app_reader_user': SHARED,
        'app_reader_password': s.app_reader_password,
        'staff_key': s.staff_key,
        'secret_key': s.secret_key,
    }
    with open(path, 'w', encoding='utf-8') as target:
        json.dump(values, target, ensure_ascii=False, indent=2)
        target.write('\n')


def _read_tmp_settings(path: Path) -> dict:
    """Прочитать временный settings.json как словарь (без проверки секретов)."""
    with open(path, encoding='utf-8') as source:
        return json.load(source)


def run(ctx: dict) -> None:
    """Прогон проверок шифрования и инструментов администратора."""
    s = ctx['settings']
    root = _root.root_connection()
    try:
        _check_crypto()
        _check_account_host(root)
        _check_env_addresses()
        _check_add_staff(root, s)
        _check_add_staff_rejections(root, s)
        _check_set_password(root, s)
        _check_set_role(root, s)
        _check_set_blocked(root, s, ctx)
        _check_set_reader_password(root, s)
        _check_ensure_app_reader(root, s, ctx)
        _check_setup_ensure(root, s, ctx)
        _check_repair_roles(root, s)
        _check_cli_db_error()
        _check_repair_creates_account(root, s, ctx)
    finally:
        root.close()


def _check_crypto() -> None:
    """1. Шифрование: обратимость, чужой ключ, неверный токен, размер токена."""
    key = crypto.generate_key()
    text = 'пароль приложения 123'
    token = crypto.encrypt(key, text)
    dblib.check('crypto: decrypt(encrypt(...)) возвращает исходный текст',
                crypto.decrypt(key, token) == text
                and isinstance(token, bytes), str(len(token)))
    try:
        crypto.decrypt(crypto.generate_key(), token)
        wrong_key = False
    except ValueError:
        wrong_key = True
    dblib.check('crypto: чужой ключ — ValueError', wrong_key, 'ошибки нет')
    try:
        crypto.decrypt(key, b'not-a-token')
        bad_token = False
    except ValueError:
        bad_token = True
    dblib.check('crypto: неверный токен — ValueError', bad_token, 'ошибки нет')
    password24 = secrets.token_urlsafe(18)  # ровно 24 знака
    token24 = crypto.encrypt(key, password24)
    dblib.check('crypto: токен для пароля из 24 знаков не длиннее 255 байт',
                len(password24) == 24 and len(token24) <= 255, str(len(token24)))


def _run_py(code: str, env_values: dict[str, str]) -> subprocess.CompletedProcess:
    """Подпроцесс python -c в корне проекта; env_values — значения переменных
    окружения адресов поверх os.environ (не заданные здесь — удалены)."""
    env = {key: value for key, value in os.environ.items()
           if key not in ENV_ADDRESS_VARS}
    env.update(env_values)
    return subprocess.run([sys.executable, '-c', code], cwd=dblib.PROJECT_ROOT,
                          env=env, capture_output=True)


def _check_account_host(root) -> None:
    """2. Хост учётных записей: ACCOUNT_HOST '%', шаблоны DDL и mysql.user."""
    templates = [getattr(staff, name) for name in DDL_TEMPLATES]
    host_part = f"@'{staff.ACCOUNT_HOST}'"
    dblib.check("account host: ACCOUNT_HOST '%' во всех семи шаблонах DDL",
                staff.ACCOUNT_HOST == '%'
                and all(host_part in template for template in templates),
                f'ACCOUNT_HOST={staff.ACCOUNT_HOST!r}')
    rows = _root.root_rows(root, SQL_ACCOUNT_HOST, ('staff_101',))
    hosts = [row['host'] for row in rows]
    dblib.check("account host: staff_101 в mysql.user — ровно ['%']",
                hosts == ['%'], repr(hosts))
    dblib.check('account host: account_exists(staff_101) — True',
                staff.account_exists(root, 'staff_101'), 'False')
    dblib.check('account host: account_exists(staff_999) — False',
                not staff.account_exists(root, 'staff_999'), 'True')
    ddl = staff._ddl(staff.SQL_CREATE_USER, user='staff_101',
                     password=secrets.token_urlsafe(16))
    dblib.check("account host: _ddl подставляет 'staff_101'@'%' IDENTIFIED BY",
                "'staff_101'@'%' IDENTIFIED BY" in ddl, 'фрагмента нет')


def _check_env_addresses() -> None:
    """3. Адреса из переменных окружения: _root.HOST/PORT и webapp.run BIND_*."""
    cases = (
        ('env: _root.HOST/PORT из LIBAPP_MYSQL_HOST/LIBAPP_MYSQL_PORT',
         'from webapp.tools import _root; print(_root.HOST, _root.PORT)',
         {'LIBAPP_MYSQL_HOST': 'dbtest', 'LIBAPP_MYSQL_PORT': '3307'},
         'dbtest 3307'),
        ('env: _root без переменных — 127.0.0.1 3307',
         'from webapp.tools import _root; print(_root.HOST, _root.PORT)',
         {}, '127.0.0.1 3307'),
        ('env: BIND_HOST из LIBAPP_BIND_HOST (порт по умолчанию)',
         'import webapp.run as r; print(r.BIND_HOST, r.BIND_PORT)',
         {'LIBAPP_BIND_HOST': '0.0.0.0'}, '0.0.0.0 5000'),
        ('env: run без переменных — 127.0.0.1 5000',
         'import webapp.run as r; print(r.BIND_HOST, r.BIND_PORT)',
         {}, '127.0.0.1 5000'),
    )
    for label, code, env_values, expected in cases:
        proc = _run_py(code, env_values)
        out = proc.stdout.decode('utf-8').strip()
        detail = f'код {proc.returncode}, вывод {out!r}'
        if proc.returncode != 0:
            lines = proc.stderr.decode('utf-8', 'replace').strip().splitlines()
            if lines:
                detail += f', {lines[-1]!r}'
        dblib.check(label, out == expected and proc.returncode == 0, detail)


def _check_add_staff(root, s) -> None:
    """4. add_staff: строка, хэш, расшифрованный пароль MySQL, активная роль."""
    login = 't_newlib'
    app_password = secrets.token_urlsafe(12)
    new_id = staff.add_staff(root, s, login, 'librarian', 3, app_password)
    try:
        row = _row(root, login)
        dblib.check('add_staff: строка app_user с ролью librarian и библиотекой 3',
                    row['id'] == new_id and row['role'] == 'librarian'
                    and row['library_id'] == 3 and row['reader_id'] is None
                    and row['is_blocked'] == 0,
                    f"role={row['role']} library={row['library_id']}")
        dblib.check('add_staff: хэш проходит check_password_hash',
                    check_password_hash(row['password_hash'], app_password), '')
        mysql_password = crypto.decrypt(s.staff_key, row['mysql_pwd_enc'])
        err = _try_set_role(f'staff_{new_id}', mysql_password, ROLE_LIBRARIAN)
        dblib.check('add_staff: расшифрованный пароль подходит, роль активна',
                    err is None, 'SET ROLE r_librarian не прошёл')
    finally:
        _cleanup(root, new_id)
    dblib.check('add_staff: проверка удаляет строку и учётную запись',
                not _root.root_rows(root, SQL_USER_BY_LOGIN, (login,)), 'строка осталась')


def _check_add_staff_rejections(root, s) -> None:
    """5. add_staff: неверная роль, библиотека, повторный логин — ValueError."""
    cases = (
        ('add_staff: librarian без библиотеки — ValueError', 't_probe_a', 'librarian', None),
        ('add_staff: неизвестная роль — ValueError', 't_probe_b', 'boss', 2),
        ('add_staff: повторный логин — ValueError', 't_librarian2', 'librarian', 2),
    )
    for label, login, role, library_id in cases:
        try:
            staff.add_staff(root, s, login, role, library_id, 'pw-123456')
            ok = False
        except ValueError:
            ok = True
        dblib.check(label, ok, 'ошибки нет')
    # Короткий пароль приложения — ValueError (единая политика 8–128,
    # B7 внешнего ревью).
    try:
        staff.add_staff(root, s, 't_probe_c', 'librarian', 2, 'pw-123')
        short_ok = False
    except ValueError:
        short_ok = True
    dblib.check('add_staff: пароль короче 8 знаков — ValueError',
                short_ok, 'ошибки нет')
    probe_rows = (_root.root_rows(root, SQL_USER_BY_LOGIN, ('t_probe_a',))
                  + _root.root_rows(root, SQL_USER_BY_LOGIN, ('t_probe_b',))
                  + _root.root_rows(root, SQL_USER_BY_LOGIN, ('t_probe_c',)))
    dblib.check('add_staff: отклонённые вызовы не создают строк', not probe_rows,
                'созданы лишние строки')


def _check_set_password(root, s) -> None:
    """6. set_password: хэш обновлён, старый пароль MySQL не подходит."""
    login = 't_setpwd'
    old_app = secrets.token_urlsafe(12)
    new_app = secrets.token_urlsafe(12)
    row_id = staff.add_staff(root, s, login, 'librarian', 2, old_app)
    account = f'staff_{row_id}'
    try:
        old_mysql = crypto.decrypt(s.staff_key, _row(root, login)['mysql_pwd_enc'])
        staff.set_password(root, s, login, new_app)
        row = _row(root, login)
        new_mysql = crypto.decrypt(s.staff_key, row['mysql_pwd_enc'])
        dblib.check('set_password: хэш обновлён на новый пароль приложения',
                    check_password_hash(row['password_hash'], new_app)
                    and not check_password_hash(row['password_hash'], old_app), '')
        dblib.check('set_password: старый пароль MySQL не подходит',
                    _try_connect(account, old_mysql) is not None, 'вход прошёл')
        dblib.check('set_password: новый пароль MySQL подходит',
                    _try_connect(account, new_mysql) is None, 'вход отказан')
    finally:
        _cleanup(root, row_id)


def _check_set_role(root, s) -> None:
    """7. set_role: строка изменена, новая роль выдана, старая отозвана."""
    login = 't_setrole'
    app_password = secrets.token_urlsafe(12)
    row_id = staff.add_staff(root, s, login, 'librarian', 2, app_password)
    account = f'staff_{row_id}'
    mysql_password = crypto.decrypt(s.staff_key, _row(root, login)['mysql_pwd_enc'])
    try:
        staff.set_role(root, s, login, 'main_admin', None)
        row = _row(root, login)
        dblib.check('set_role: строка переведена на main_admin без библиотеки',
                    row['role'] == 'main_admin' and row['library_id'] is None,
                    f"role={row['role']} library={row['library_id']}")
        dblib.check('set_role: SET ROLE r_main_admin проходит',
                    _try_set_role(account, mysql_password, ROLE_MAIN_ADMIN) is None,
                    'SET ROLE не прошёл')
        dblib.check('set_role: старая роль r_librarian отозвана',
                    _try_set_role(account, mysql_password, ROLE_LIBRARIAN) is not None,
                    'r_librarian всё ещё доступна')
    finally:
        _cleanup(root, row_id)
    try:
        staff.set_role(root, s, 't_reader1', 'librarian', 2)
        reader_rejected = False
    except ValueError:
        reader_rejected = True
    dblib.check('set_role: перевод читателя — ValueError', reader_rejected,
                'ошибки нет')


def _check_set_blocked(root, s, ctx: dict) -> None:
    """8. set_blocked: флаг в строке и блокировка учётной записи MySQL."""
    account = 'staff_101'
    password = ctx['staff_passwords'][101]
    staff.set_blocked(root, s, 't_librarian2', True)
    row = _row(root, 't_librarian2')
    dblib.check('set_blocked(True): is_blocked = 1', row['is_blocked'] == 1,
                f"is_blocked={row['is_blocked']}")
    dblib.check('set_blocked(True): вход в MySQL отказан',
                _try_connect(account, password) is not None, 'вход прошёл')
    staff.set_blocked(root, s, 't_librarian2', False)
    row = _row(root, 't_librarian2')
    dblib.check('set_blocked(False): is_blocked = 0', row['is_blocked'] == 0,
                f"is_blocked={row['is_blocked']}")
    err = _try_connect(account, password)
    dblib.check('set_blocked(False): вход в MySQL снова проходит', err is None,
                '' if err is None else f'errno={err.errno}')


def _check_set_reader_password(root, s) -> None:
    """9. set_reader_password: обновляется только хэш читателя."""
    new_password = secrets.token_urlsafe(12)
    staff.set_reader_password(root, s, 't_reader1', new_password)
    row = _row(root, 't_reader1')
    dblib.check('set_reader_password: хэш строки 105 обновлён',
                row['id'] == 105
                and check_password_hash(row['password_hash'], new_password),
                f"id={row['id']}")
    dblib.check('set_reader_password: mysql_pwd_enc остаётся пустым',
                row['mysql_pwd_enc'] is None, 'значение не пустое')
    try:
        staff.set_reader_password(root, s, 't_librarian2', 'pw-123456')
        only_reader = False
    except ValueError:
        only_reader = True
    dblib.check('set_reader_password: не-читателю — ValueError', only_reader,
                'ошибки нет')


def _check_ensure_app_reader(root, s, ctx: dict) -> None:
    """10. ensure_app_reader: новый пароль, повторный вызов, стенд восстановлен."""
    first = staff.ensure_app_reader(root, s)
    second = staff.ensure_app_reader(root, s)
    dblib.check('ensure_app_reader: повторный вызов проходит без ошибки',
                isinstance(second, str) and second != first, 'пароль не обновлён')
    probe = replace(s, app_reader_password=second)
    conn = db.shared_connection(probe)
    row = db.fetch_one(conn, SQL_CURRENT_ROLE)
    conn.close()
    dblib.check('ensure_app_reader: общее подключение работает, r_reader активна',
                row is not None and ROLE_READER in row['role'], repr(row))
    # восстановить пароль стенда: следующие модули используют cfg['settings']
    dblib.drop_test_account(s.app_reader_user)
    restored = dblib.create_test_account(s.app_reader_user, ROLE_READER)
    ctx['settings'] = replace(s, app_reader_password=restored)


def _check_setup_ensure(root, s, ctx: dict) -> None:
    """11. setup.ensure: «всё на месте», «файл есть — общей записи нет», «файла нет»."""
    current = ctx['settings']
    with tempfile.TemporaryDirectory() as tmp:
        settings_path = Path(tmp) / 'settings.json'
        _write_tmp_settings(settings_path, current)
        with mock.patch.object(settings_mod, 'SETTINGS_FILE', settings_path), \
                mock.patch.object(setup, 'SETTINGS_FILE', settings_path), \
                mock.patch.dict(os.environ, {'LIBAPP_APP_READER_USER': SHARED}):
            # 1. «Всё на месте»: init не вызывается, роль общей записи
            #    восстанавливается, пароль стенда не перевыпускается.
            dblib.query(f"REVOKE {ROLE_READER} FROM '{SHARED}'"
                        f"@'{dblib.ACCOUNT_HOST}'")
            flag = {'init_called': False}

            def _stub_init(root_conn):
                """Заглушка init: помечает вызов (ensure звать её не должен)."""
                flag['init_called'] = True
                return current

            with mock.patch.object(setup, 'init', _stub_init):
                report = setup.ensure(root)
            dblib.check('ensure: всё на месте — init не вызван',
                        not flag['init_called'], 'init вызван')
            dblib.check("ensure: всё на месте — отчёт «Настройки на месте; …»",
                        report.startswith('Настройки на месте')
                        and 'обработано учётных записей: ' in report,
                        repr(report))
            grants = dblib.query(
                f"SHOW GRANTS FOR '{SHARED}'@'{dblib.ACCOUNT_HOST}'")
            dblib.check('ensure: всё на месте — r_reader общей записи восстановлена',
                        any(ROLE_READER in line[0] for line in grants),
                        repr(grants))
            conn = db.shared_connection(current)
            role_row = db.fetch_one(conn, SQL_CURRENT_ROLE)
            conn.close()
            dblib.check('ensure: всё на месте — действующий пароль стенда работает',
                        role_row is not None and ROLE_READER in role_row['role'],
                        repr(role_row))
            # 2. «Файл есть, общей записи нет»: init создаёт запись и
            #    перевыпускает пароль; ключи настроек сохраняются.
            dblib.drop_test_account(SHARED)
            report = setup.ensure(root)
            dblib.check("ensure: общей записи нет — отчёт «Настройки созданы; …»",
                        report.startswith('Настройки созданы'), repr(report))
            count = _root.root_rows(root, staff.SQL_ACCOUNT_EXISTS,
                                    (SHARED, staff.ACCOUNT_HOST))[0]['n']
            cfg = _read_tmp_settings(settings_path)
            dblib.check('ensure: общая запись стенда создана с хостом %',
                        count == 1, f'n={count}')
            dblib.check('ensure: пароль общей записи перевыпущен и записан',
                        bool(cfg['app_reader_password'])
                        and cfg['app_reader_password'] != current.app_reader_password,
                        'пароль пуст или не изменился')
            dblib.check('ensure: ключи настроек не перевыпускаются',
                        cfg['staff_key'] == current.staff_key
                        and cfg['secret_key'] == current.secret_key,
                        'ключи изменились')
            conn = db.shared_connection(Settings(**cfg))
            role_row = db.fetch_one(conn, SQL_CURRENT_ROLE)
            conn.close()
            dblib.check('ensure: новая общая запись подключается, r_reader активна',
                        role_row is not None and ROLE_READER in role_row['role'],
                        repr(role_row))
            # 3. «Файла нет»: init создаёт файл с ключами; repair выдаёт роли.
            settings_path.unlink()
            report = setup.ensure(root)
            cfg = _read_tmp_settings(settings_path)
            dblib.check("ensure: файла нет — файл создан, отчёт «Настройки созданы; …»",
                        report.startswith('Настройки созданы')
                        and bool(cfg.get('staff_key'))
                        and bool(cfg.get('secret_key'))
                        and bool(cfg.get('app_reader_password'))
                        and cfg.get('app_reader_user') == SHARED,
                        'файл или поля не созданы')
            conn = db.shared_connection(Settings(**cfg))
            role_row = db.fetch_one(conn, SQL_CURRENT_ROLE)
            conn.close()
            dblib.check('ensure: файла нет — общее подключение работает, r_reader активна',
                        role_row is not None and ROLE_READER in role_row['role'],
                        repr(role_row))
            grants = dblib.query(
                f"SHOW GRANTS FOR 'staff_101'@'{dblib.ACCOUNT_HOST}'")
            dblib.check('ensure: файла нет — r_librarian выдана staff_101',
                        any(ROLE_LIBRARIAN in line[0] for line in grants),
                        repr(grants))
    # 4. Восстановление стенда: проверки 2–3 перевыпускали пароль
    #    общей записи — вернуть пароль стенда.
    dblib.drop_test_account(SHARED)
    restored = dblib.create_test_account(SHARED, ROLE_READER)
    ctx['settings'] = replace(s, app_reader_password=restored)


def _check_cli_db_error() -> None:
    """13. CLI staff.py: ошибка MySQL печатается сообщением, не трассировкой.

    Подключение root подменяется на поднимающего ошибку соединения
    mysql.connector.DatabaseError (как при остановленном сервере);
    проверяется настоящий путь main → печать и код возврата."""
    real_connection = _root.root_connection

    def _unavailable():
        """Имитация обрыва соединения с базой (порт недоступен)."""
        raise mysql.connector.DatabaseError(
            2003, "Can't connect to MySQL server on '127.0.0.1:3307'")

    staff._root.root_connection = _unavailable
    stderr = io.StringIO()
    try:
        with contextlib.redirect_stderr(stderr):
            code = staff.main(['list'])
    finally:
        staff._root.root_connection = real_connection
    text = stderr.getvalue()
    dblib.check('cli: ошибка MySQL — код 1, «Ошибка:», без трассировки',
                code == 1 and 'Ошибка:' in text
                and 'Traceback' not in text,
                f'код {code}, вывод: {text[:120]!r}')


def _check_repair_roles(root, s) -> None:
    """12. repair_roles: роли сотрудников и общей учётной записи."""
    # root отзывает роль читателя у общей учётной записи стенда
    # (пароль не трогается); repair должен вернуть грант на место.
    dblib.query(f"REVOKE {ROLE_READER} FROM '{s.app_reader_user}'"
                f"@'{dblib.ACCOUNT_HOST}'")
    grants = dblib.query(
        f"SHOW GRANTS FOR '{s.app_reader_user}'@'{dblib.ACCOUNT_HOST}'")
    dblib.check('repair: после отзыва у общей записи нет r_reader',
                all(ROLE_READER not in line[0] for line in grants),
                repr(grants))
    granted = staff.repair_roles(root, s)
    # Ровно 5 — только на чистом стенде. Если запускался setup.py demo,
    # учётные записи staff_1–staff_4 (MySQL) существуют и repair выдаёт
    # роли и им: строки app_user с ними есть всегда (db/02_seed.sql).
    dblib.check('repair_roles: выданы роли хотя бы пяти учётным записям '
                'стенда (четыре сотрудника и общая)',
                granted >= 5, str(granted))
    grants = dblib.query(
        f"SHOW GRANTS FOR '{s.app_reader_user}'@'{dblib.ACCOUNT_HOST}'")
    dblib.check('repair: роль r_reader общей записи восстановлена',
                any(ROLE_READER in line[0] for line in grants),
                repr(grants))
    row = _row(root, 't_librarian2')
    conn = db.staff_connection(s, row)
    current = db.fetch_one(conn, SQL_CURRENT_ROLE)
    conn.close()
    dblib.check('repair_roles: библиотекарь 101 работает после repair',
                current is not None and ROLE_LIBRARIAN in current['role'],
                repr(current))


def _check_repair_creates_account(root, s, ctx: dict) -> None:
    """14. repair_roles создаёт недостающую учётную запись сотрудника."""
    old_enc = _row(root, 't_librarian2')['mysql_pwd_enc']
    dblib.drop_test_account('staff_101')
    dblib.check('repair: после удаления staff_101 account_exists — False',
                not staff.account_exists(root, 'staff_101'), 'True')
    staff.repair_roles(root, s)
    dblib.check('repair: недостающая staff_101 создана',
                staff.account_exists(root, 'staff_101'), 'False')
    hosts = [row['host'] for row in
             _root.root_rows(root, SQL_ACCOUNT_HOST, ('staff_101',))]
    dblib.check("repair: хост созданной staff_101 — ровно ['%']",
                hosts == ['%'], repr(hosts))
    new_enc = _row(root, 't_librarian2')['mysql_pwd_enc']
    dblib.check('repair: mysql_pwd_enc сотрудника 101 обновлён',
                bool(new_enc) and new_enc != old_enc, 'не изменился')
    conn = db.staff_connection(s, _row(root, 't_librarian2'))
    current = db.fetch_one(conn, SQL_CURRENT_ROLE)
    conn.close()
    dblib.check('repair: staff_101 с новым паролем работает, r_librarian активна',
                current is not None and ROLE_LIBRARIAN in current['role'],
                repr(current))
    # восстановление стенда: иначе следующий модуль зашифрует старый пароль
    dblib.drop_test_account('staff_101')
    new = dblib.create_test_account('staff_101', ROLE_LIBRARIAN)
    ctx['staff_passwords'][101] = new
    _root.root_exec(root, staff.SQL_SET_MYSQL_PWD_ENC,
                    (crypto.encrypt(s.staff_key, new), 101))
