# Автор: Кошелева Екатерина
# Проверка ролей и прав db/04_roles.sql (задача 4).
# Учётные записи t_lib1/t_lib2/t_lib3/t_admin/t_reader создаются на время
# прогона со случайным паролем (dblib.create_test_account, пароль не
# печатается) и удаляются в конце. Роль не включается сама: в каждом
# подключении сначала SET ROLE, затем USE library_network, затем
# SET @lib / @reader_id — как в протоколе подключения приложения.

import re

import dblib

ROLE_LIBRARIAN = 'r_librarian'
ROLE_ADMIN = 'r_main_admin'
ROLE_READER = 'r_reader'

# Временные учётные записи прогона: (логин, роль)
ACCOUNTS = (
    ('t_lib1', ROLE_LIBRARIAN),
    ('t_lib2', ROLE_LIBRARIAN),
    ('t_lib3', ROLE_LIBRARIAN),
    ('t_admin', ROLE_ADMIN),
    ('t_reader', ROLE_READER),
)


def _pre(role: str, library_id: int | None = None,
         reader_id: int | None = None) -> tuple[str, ...]:
    """pre для учётной записи с ролью: SET ROLE -> USE -> переменные."""
    statements = [f'SET ROLE {role}', 'USE library_network']
    if library_id is not None:
        statements.append(f'SET @lib = {library_id}')
    if reader_id is not None:
        statements.append(f'SET @reader_id = {reader_id}')
    return tuple(statements)


def _query(sql: str, login: str, passwords: dict[str, str],
           pre: tuple[str, ...]) -> list[list[str]]:
    """Выполнить sql от имени временной учётной записи."""
    return dblib.query(sql, user=login, password=passwords[login], pre=pre)


def _error_code(sql: str, login: str, passwords: dict[str, str],
                pre: tuple[str, ...]) -> int | None:
    """Код ошибки MySQL для sql от имени временной учётной записи."""
    return dblib.error_code(sql, user=login, password=passwords[login],
                            pre=pre)


def _view_ids(view: str, login: str, passwords: dict[str, str],
              pre: tuple[str, ...]) -> set[int]:
    """Множество id строк представления от имени учётной записи."""
    rows = _query(f'SELECT id FROM {view}', login, passwords, pre)
    return {int(row[0]) for row in rows}


def run() -> bool:
    dblib.reset_data()
    ok_all = True
    passwords: dict[str, str] = {}
    try:
        for login, role in ACCOUNTS:
            passwords[login] = dblib.create_test_account(login, role)

        # Библиотекарь не имеет прав ни на одну таблицу базы
        num = 1
        wrong = []
        for table in dblib.TABLES:
            code = _error_code(f'SELECT COUNT(*) FROM {table}', 't_lib1',
                               passwords, _pre(ROLE_LIBRARIAN))
            if code != 1142:
                wrong.append(f'{table}: код {code}')
        ok_all = dblib.check(
            f'{num:02d}. t_lib1 (SET ROLE r_librarian): SELECT из каждой '
            f'из {len(dblib.TABLES)} таблиц — ошибка 1142',
            not wrong, '; '.join(wrong),
        ) and ok_all

        # В правах роли — только представления и функции, без таблиц.
        # Границы слова \b не срабатывают внутри имён представлений:
        # подчёркивание входит в символ слова, поэтому v_copy_own
        # не содержит отдельного слова copy (и аналогично остальные).
        num = 2
        grants = '\n'.join(row[0] for row in
                           dblib.query(f'SHOW GRANTS FOR {ROLE_LIBRARIAN}'))
        leaked = [table for table in dblib.TABLES
                  if re.search(rf'\b{re.escape(table)}\b', grants)]
        ok_all = dblib.check(
            f'{num:02d}. SHOW GRANTS FOR {ROLE_LIBRARIAN}: ни в одной строке '
            'нет имени таблицы — только представления и функции',
            not leaked, f'встречаются таблицы: {leaked}',
        ) and ok_all

        # Без SET ROLE роль не активна: прав нет даже на представление
        num = 3
        code = _error_code('SELECT id FROM v_book_own', 't_lib1', passwords,
                           ('USE library_network',))
        ok_all = dblib.check(
            f'{num:02d}. t_lib1 без SET ROLE: SELECT из v_book_own — ошибка',
            code is not None,
            f'ожидалась ошибка (1044 или 1142), получен код {code}',
        ) and ok_all

        # Представления фильтруют строки по @lib из переменной сессии
        num = 4
        expected = {('t_lib1', 1): {1, 4, 6, 9, 10}, ('t_lib2', 2): {2, 5, 8}}
        wrong = []
        for (login, library_id), ids in expected.items():
            actual = _view_ids('v_copy_own', login, passwords,
                               _pre(ROLE_LIBRARIAN, library_id=library_id))
            if actual != ids:
                wrong.append(f'@lib = {library_id}: ожидались {sorted(ids)}, '
                             f'получены {sorted(actual)}')
        ok_all = dblib.check(
            f'{num:02d}. t_lib1 / t_lib2: v_copy_own при @lib = 1 / 2',
            not wrong, '; '.join(wrong),
        ) and ok_all

        # Активация читателя 2 библиотекарем 2 через v_reader
        num = 5
        rows = _query(
            "UPDATE v_reader SET status = 'active', "
            "ticket_number = 'Б-0002' WHERE id = 2; SELECT ROW_COUNT()",
            't_lib2', passwords, _pre(ROLE_LIBRARIAN, library_id=2))
        updated = int(rows[-1][0])
        ok_all = dblib.check(
            f'{num:02d}. t_lib2 при @lib = 2: UPDATE v_reader читателя 2 — '
            '1 затронутая строка',
            updated == 1, f'затронуто {updated}',
        ) and ok_all

        # Библиотекарь 1 ведёт свои карточки книг через v_book_own
        num = 6
        _query(
            "INSERT INTO v_book_own (title, isbn, owner_library_id) "
            "VALUES ('Пиковая дама', '9785170000008', 1)",
            't_lib1', passwords, _pre(ROLE_LIBRARIAN, library_id=1))
        rows = dblib.query(
            "SELECT COUNT(*) FROM book WHERE isbn = '9785170000008'",
            pre=dblib.USE_DB)
        added = int(rows[0][0]) == 1
        ok_all = dblib.check(
            f'{num:02d}. t_lib1 при @lib = 1: вставка книги с владельцем 1 '
            'в v_book_own — строка добавлена',
            added, f'в book найдено строк: {rows[0][0]}',
        ) and ok_all

        # Возврат передачи: чужому владельцу — 0 строк, владельцу — 1
        transfer_update = (
            "UPDATE v_transfer_return SET returned_at = '2027-01-15', "
            'returned_by_app_user_id = 3 WHERE id = 1')
        num = 7
        rows = _query(transfer_update + '; SELECT ROW_COUNT()',
                      't_lib3', passwords,
                      _pre(ROLE_LIBRARIAN, library_id=3))
        updated = int(rows[-1][0])
        ok_all = dblib.check(
            f'{num:02d}. t_lib3 при @lib = 3: тот же UPDATE v_transfer_return '
            'передачи 1 — 0 затронутых строк',
            updated == 0, f'затронуто {updated}',
        ) and ok_all

        num = 8
        rows = _query(transfer_update + '; SELECT ROW_COUNT()',
                      't_lib1', passwords,
                      _pre(ROLE_LIBRARIAN, library_id=1))
        updated = int(rows[-1][0])
        ok_all = dblib.check(
            f'{num:02d}. t_lib1 при @lib = 1: UPDATE v_transfer_return '
            "передачи 1 (returned_at = '2027-01-15', "
            'returned_by_app_user_id = 3) — 1 затронутая строка',
            updated == 1, f'затронуто {updated}',
        ) and ok_all

        # Главный администратор работает с таблицами напрямую
        num = 9
        _query(
            "INSERT INTO book (title, isbn, owner_library_id) "
            "VALUES ('Мёртвые души', '9785170000009', 2)",
            't_admin', passwords, _pre(ROLE_ADMIN))
        rows = dblib.query(
            "SELECT COUNT(*) FROM book WHERE isbn = '9785170000009'",
            pre=dblib.USE_DB)
        found = int(rows[0][0])
        added = found == 1
        rows = _query('SELECT COUNT(*) FROM copy', 't_admin', passwords,
                      _pre(ROLE_ADMIN))
        copies = int(rows[0][0])
        ok_all = dblib.check(
            f'{num:02d}. t_admin: вставка книги с владельцем 2 в таблицу '
            'book — строка добавлена; SELECT COUNT(*) FROM copy даёт 10',
            added and copies == 10,
            f'в book найдено {found} строк, экземпляров {copies}',
        ) and ok_all

        # Читатель видит только свои выдачи
        num = 10
        actual = _view_ids('v_my_loan', 't_reader', passwords,
                           _pre(ROLE_READER, reader_id=1))
        ok_all = dblib.check(
            f'{num:02d}. t_reader при @reader_id = 1: v_my_loan — {{1, 2}}',
            actual == {1, 2}, f'получены {sorted(actual)}',
        ) and ok_all

        # Читателю закрыты таблицы, но открыто представление входа
        num = 11
        code = _error_code('SELECT COUNT(*) FROM loan', 't_reader',
                           passwords, _pre(ROLE_READER))
        rows = _query('SELECT COUNT(*) FROM v_app_user_login', 't_reader',
                      passwords, _pre(ROLE_READER))
        users = int(rows[0][0])
        ok_all = dblib.check(
            f'{num:02d}. t_reader: SELECT из loan — ошибка 1142; '
            'SELECT из v_app_user_login — 8 строк',
            code == 1142 and users == 8,
            f'код {code}, строк {users}',
        ) and ok_all

        # Самостоятельная запись читателя при регистрации
        num = 12
        _query(
            "INSERT INTO v_reader_signup (last_name, first_name, library_id) "
            "VALUES ('Новикова', 'Ольга', 3)",
            't_reader', passwords, _pre(ROLE_READER))
        rows = dblib.query(
            "SELECT id FROM reader WHERE last_name = 'Новикова'",
            pre=dblib.USE_DB)
        reader_added = bool(rows)
        new_reader_id = int(rows[0][0]) if rows else 0
        _query(
            "INSERT INTO v_app_user_signup (login, password_hash, "
            'mysql_pwd_enc, role, reader_id) '
            "VALUES ('reader9', 'not-a-real-hash', NULL, 'reader', "
            f'{new_reader_id})',
            't_reader', passwords, _pre(ROLE_READER))
        rows = dblib.query(
            "SELECT COUNT(*) FROM app_user WHERE login = 'reader9' "
            f'AND reader_id = {new_reader_id}',
            pre=dblib.USE_DB)
        user_added = int(rows[0][0]) == 1
        ok_all = dblib.check(
            f'{num:02d}. t_reader: вставка читателя в v_reader_signup и '
            'пользователя в v_app_user_signup — обе строки добавлены',
            reader_added and user_added,
            f'читатель добавлен: {reader_added}, '
            f'пользователь добавлен: {user_added}',
        ) and ok_all

        # Права на представления экранов приложения (задача 1 плана
        # веб-приложения): библиотекарю — своя библиотека, читателю —
        # только личные данные.
        num = 13
        wrong = []
        for view in ('v_loan_info', 'v_request_info',
                     'v_app_user_reader_own'):
            code = _error_code(f'SELECT COUNT(*) FROM {view}', 't_lib2',
                               passwords, _pre(ROLE_LIBRARIAN, library_id=2))
            if code is not None:
                wrong.append(f'{view}: код {code}')
        code = _error_code('SELECT COUNT(*) FROM v_my_reader', 't_lib2',
                           passwords, _pre(ROLE_LIBRARIAN, library_id=2))
        ok_all = dblib.check(
            f'{num:02d}. t_lib2 (SET ROLE r_librarian): SELECT из '
            'v_loan_info, v_request_info, v_app_user_reader_own проходит; '
            'из v_my_reader — ошибка 1142',
            not wrong and code == 1142,
            f'ошибки чтения: {wrong}; v_my_reader: код {code}',
        ) and ok_all

        num = 14
        rows = _query('SELECT COUNT(*) FROM v_my_reader', 't_reader',
                      passwords, _pre(ROLE_READER, reader_id=1))
        count = int(rows[0][0])
        code = _error_code('SELECT COUNT(*) FROM v_loan_info', 't_reader',
                           passwords, _pre(ROLE_READER, reader_id=1))
        ok_all = dblib.check(
            f'{num:02d}. t_reader при @reader_id = 1: SELECT из v_my_reader '
            'проходит (1 строка); из v_loan_info — ошибка 1142',
            count == 1 and code == 1142,
            f'строк {count}, код {code}',
        ) and ok_all
    finally:
        for login, _role in ACCOUNTS:
            dblib.drop_test_account(login)
    return ok_all


if __name__ == '__main__':
    import sys

    import run_tests

    run_tests.rebuild()
    try:
        run()
    except Exception as exc:
        dblib.check('прогон прерван', False,
                    f'{type(exc).__name__}: {exc}')
    sys.exit(dblib.summary())
