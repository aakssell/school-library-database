# Автор: Кошелева Екатерина
# Проверка функций и представлений db/03_views.sql (задача 3).
# Проверки выполняются от root; @lib и @reader_id задаются в pre,
# как их будет устанавливать приложение после входа пользователя.

import dblib

# v_book_own при @lib 1 / 2 / 3
BOOK_OWN = {1: {1, 3, 6}, 2: {2, 5}, 3: {4, 7}}

# v_copy_own при @lib 1 / 2 / 3
COPY_OWN = {1: {1, 4, 6, 9, 10}, 2: {2, 5, 8}, 3: {3, 7}}

# v_copy_for_issue при @lib 1 / 2 / 3
COPY_FOR_ISSUE = {1: {9, 10}, 2: {2}, 3: {3, 4}}

# v_loan при @lib 1 / 2 / 3
LOAN_OWN = {1: {3, 5}, 2: {1, 2}, 3: {4}}

# v_my_loan при @reader_id 1 / 4
MY_LOAN = {1: {1, 2}, 4: {3, 5}}

# v_catalog: пары «фамилия автора — название» по порядку
# (None — книга без автора, выводится в конце).
CATALOG_ORDER = [
    ('Гоголь', 'Ревизор'),
    ('Достоевский', 'Преступление и наказание'),
    ('Пушкин', 'Евгений Онегин'),
    ('Пушкин', 'Капитанская дочка'),
    ('Толстой', 'Война и мир'),
    ('Тургенев', 'Отцы и дети'),
    (None, 'Словарь иностранных слов'),
]

# v_catalog_free: (book_id, library_id, free_count)
CATALOG_FREE = [(1, 2, 1), (1, 3, 1), (2, 3, 1), (3, 1, 1), (5, 1, 1)]

# v_copy_own_info при @lib = 1: id экземпляра -> (библиотека-получатель, дата
# окончания передачи). Передан только экземпляр 4 (заявка библиотеки 3).
COPY_OWN_INFO = {
    1: (None, None), 4: ('3', '2027-02-01'), 6: (None, None),
    9: (None, None), 10: (None, None),
}


def _pre_lib(library_id: int) -> tuple[str, ...]:
    """pre: войти в базу и установить @lib."""
    return dblib.USE_DB + (f'SET @lib = {library_id}',)


def _pre_reader(reader_id: int) -> tuple[str, ...]:
    """pre: войти в базу и установить @reader_id."""
    return dblib.USE_DB + (f'SET @reader_id = {reader_id}',)


def _view_ids(view: str, library_id: int) -> set[int]:
    """Множество id строк представления при данном @lib."""
    rows = dblib.query(f'SELECT id FROM {view}', pre=_pre_lib(library_id))
    return {int(row[0]) for row in rows}


def _cell(value: str) -> str | None:
    """Значение ячейки из вывода mysql: NULL -> None."""
    return None if value == 'NULL' else value


def _check_view_ids(num: int, ok_all: bool, view: str, expected: dict[int, set[int]]
                    ) -> bool:
    """Сверить множества id представления для каждой библиотеки."""
    for library_id, ids in expected.items():
        actual = _view_ids(view, library_id)
        ok_all = dblib.check(
            f'{num:02d}. {view} при @lib = {library_id}',
            actual == ids,
            f'ожидались {sorted(ids)}, получены {sorted(actual)}',
        ) and ok_all
    return ok_all


def run() -> bool:
    dblib.reset_data()
    ok_all = True

    ok_all = _check_view_ids(1, ok_all, 'v_book_own', BOOK_OWN)

    num = 2
    rows = dblib.query('SELECT COUNT(*) FROM v_book_all', pre=dblib.USE_DB)
    actual = int(rows[0][0])
    ok_all = dblib.check(
        f'{num:02d}. v_book_all: 7 строк',
        actual == 7,
        f'ожидалось 7, получено {actual}',
    ) and ok_all

    ok_all = _check_view_ids(3, ok_all, 'v_copy_own', COPY_OWN)

    num = 4
    rows = dblib.query(
        'SELECT id, transferred_to_library_id, transfer_until '
        'FROM v_copy_own_info', pre=_pre_lib(1))
    actual = {int(row[0]): (_cell(row[1]), _cell(row[2])) for row in rows}
    ok_all = dblib.check(
        f'{num:02d}. v_copy_own_info при @lib = 1: экземпляр 4 передан '
        'библиотеке 3 до 2027-02-01, остальные без передачи',
        actual == COPY_OWN_INFO,
        f'ожидалось {COPY_OWN_INFO}, получено {actual}',
    ) and ok_all

    ok_all = _check_view_ids(5, ok_all, 'v_copy_for_issue', COPY_FOR_ISSUE)
    ok_all = _check_view_ids(6, ok_all, 'v_loan', LOAN_OWN)

    num = 7
    ok_all = dblib.check(
        f'{num:02d}. v_transfer_in при @lib = 3: входящая передача {{1}}',
        _view_ids('v_transfer_in', 3) == {1},
        f"получено {sorted(_view_ids('v_transfer_in', 3))}",
    ) and ok_all

    num = 8
    ok_all = dblib.check(
        f'{num:02d}. v_transfer_out при @lib = 1: исходящая передача {{1}}',
        _view_ids('v_transfer_out', 1) == {1},
        f"получено {sorted(_view_ids('v_transfer_out', 1))}",
    ) and ok_all

    num = 9
    ok_all = dblib.check(
        f'{num:02d}. v_transfer_return при @lib = 1: к возврату {{1}}',
        _view_ids('v_transfer_return', 1) == {1},
        f"получено {sorted(_view_ids('v_transfer_return', 1))}",
    ) and ok_all

    num = 10
    empty = all(not _view_ids(view, 2)
                for view in ('v_transfer_in', 'v_transfer_out', 'v_transfer_return'))
    ok_all = dblib.check(
        f'{num:02d}. v_transfer_in, v_transfer_out, v_transfer_return '
        'при @lib = 2: пусты',
        empty,
        'у библиотеки 2 нет передач',
    ) and ok_all

    num = 11
    rows = dblib.query(
        'SELECT author_last_name, book_title FROM v_catalog', pre=dblib.USE_DB)
    actual = [tuple(_cell(cell) for cell in row) for row in rows]
    ok_all = dblib.check(
        f'{num:02d}. v_catalog: 7 строк по порядку «Автор → Название»',
        actual == CATALOG_ORDER,
        f'ожидалось {CATALOG_ORDER}, получено {actual}',
    ) and ok_all

    # v_catalog скрывает архивные карточки (b.is_archived = 0): карточка 6
    # («Капитанская дочка», владелец — библиотека 1) скрывается из каталога,
    # но остаётся видимой в архиве своей библиотеки; после проверки
    # возвращается, чтобы не задеть остальные проверки.
    num = 12
    dblib.query('UPDATE book SET is_archived = 1 WHERE id = 6',
                pre=dblib.USE_DB)
    rows = dblib.query('SELECT book_id FROM v_catalog WHERE book_id = 6',
                       pre=dblib.USE_DB)
    in_catalog = [row[0] for row in rows]
    archive_ids = _view_ids('v_book_archive', 1)
    dblib.query('UPDATE book SET is_archived = 0 WHERE id = 6',
                pre=dblib.USE_DB)
    ok_all = dblib.check(
        f'{num:02d}. v_catalog скрывает архивированную карточку',
        not in_catalog and archive_ids == {6},
        f'в каталоге {in_catalog}, в v_book_archive при @lib = 1 '
        f'{sorted(archive_ids)}',
    ) and ok_all

    num = 13
    rows = dblib.query(
        'SELECT book_id, library_id, free_count FROM v_catalog_free '
        'ORDER BY book_id, library_id', pre=dblib.USE_DB)
    actual = [tuple(int(cell) for cell in row) for row in rows]
    ok_all = dblib.check(
        f'{num:02d}. v_catalog_free: где есть свободный экземпляр',
        actual == CATALOG_FREE,
        f'ожидалось {CATALOG_FREE}, получено {actual}',
    ) and ok_all

    num = 14
    for reader_id, ids in MY_LOAN.items():
        rows = dblib.query('SELECT id FROM v_my_loan', pre=_pre_reader(reader_id))
        actual = {int(row[0]) for row in rows}
        ok_all = dblib.check(
            f'{num:02d}. v_my_loan при @reader_id = {reader_id}',
            actual == ids,
            f'ожидались {sorted(ids)}, получены {sorted(actual)}',
        ) and ok_all

    num = 15
    rows = dblib.query('SELECT COUNT(*) FROM v_my_notification',
                       pre=_pre_reader(1))
    actual = int(rows[0][0])
    ok_all = dblib.check(
        f'{num:02d}. v_my_notification: 0 строк',
        actual == 0,
        f'ожидалось 0, получено {actual}',
    ) and ok_all

    num = 16
    rows = dblib.query('SELECT COUNT(*) FROM v_notification', pre=_pre_lib(2))
    actual = int(rows[0][0])
    ok_all = dblib.check(
        f'{num:02d}. v_notification при @lib = 2: 0 строк',
        actual == 0,
        f'ожидалось 0, получено {actual}',
    ) and ok_all

    num = 17
    rows = dblib.query('SELECT id, library_id FROM v_app_user_login',
                       pre=dblib.USE_DB)
    library_of = {int(row[0]): _cell(row[1]) for row in rows}
    expected = {1: '2', 2: None, 5: '2'}
    actual = {key: library_of.get(key) for key in expected}
    ok_all = dblib.check(
        f'{num:02d}. v_app_user_login: 8 строк, library_id пользователей '
        '1 = 2, 2 = NULL, 5 = 2',
        len(rows) == 8 and actual == expected,
        f'получено {len(rows)} строк, library_id: {actual}',
    ) and ok_all

    num = 18
    code = dblib.error_code(
        "INSERT INTO v_book_own (title, isbn, owner_library_id) "
        "VALUES ('Чужая карточка', '9785179999998', 2)",
        pre=_pre_lib(1))
    ok_all = dblib.check(
        f'{num:02d}. v_book_own: вставка карточки владельца 2 при @lib = 1 — '
        'ошибка 1369',
        code == 1369,
        f'ожидался код 1369, получен {code}',
    ) and ok_all

    num = 19
    rows = dblib.query(
        "UPDATE v_book_own SET title = 'Взломано' WHERE id = 2; "
        'SELECT ROW_COUNT()', pre=_pre_lib(1))
    updated = int(rows[-1][0])
    rows = dblib.query(
        'DELETE FROM v_book_own WHERE id = 2; SELECT ROW_COUNT()',
        pre=_pre_lib(1))
    deleted = int(rows[-1][0])
    rows = dblib.query('SELECT title FROM book WHERE id = 2', pre=dblib.USE_DB)
    title = rows[0][0] if rows else None
    ok_all = dblib.check(
        f'{num:02d}. v_book_own: изменение и удаление карточки 2 при @lib = 1 — '
        '0 строк, название не изменилось',
        updated == 0 and deleted == 0 and title == 'Ревизор',
        f'обновлено {updated}, удалено {deleted}, название {title!r}',
    ) and ok_all

    num = 20
    code = dblib.error_code(
        "INSERT INTO v_reader_signup (last_name, first_name, library_id, status) "
        "VALUES ('Заявкин', 'Захар', 2, 'active')",
        pre=dblib.USE_DB)
    rows = dblib.query(
        "INSERT INTO v_reader_signup (last_name, first_name, library_id) "
        "VALUES ('Заявкин', 'Захар', 2); "
        "SELECT status FROM reader WHERE last_name = 'Заявкин'",
        pre=dblib.USE_DB)
    status = rows[0][0] if rows else None
    dblib.query("DELETE FROM reader WHERE last_name = 'Заявкин'",
                pre=dblib.USE_DB)
    ok_all = dblib.check(
        f'{num:02d}. v_reader_signup: вставка со статусом active — 1369; '
        'без статуса — строка со статусом pending',
        code == 1369 and status == 'pending',
        f'код {code}, статус {status!r}',
    ) and ok_all

    num = 21
    code = dblib.error_code(
        "INSERT INTO v_app_user_signup (login, password_hash, mysql_pwd_enc, "
        "role, library_id, reader_id) "
        "VALUES ('signup-librarian', 'not-a-real-hash', X'00', 'librarian', "
        '2, NULL)',
        pre=dblib.USE_DB)
    ok_all = dblib.check(
        f'{num:02d}. v_app_user_signup: вставка пользователя с ролью librarian '
        '— ошибка 1369',
        code == 1369,
        f'ожидался код 1369, получен {code}',
    ) and ok_all

    num = 22
    rows = dblib.query(
        'SELECT COUNT(*) FROM information_schema.views '
        "WHERE table_schema = 'library_network'")
    actual = int(rows[0][0])
    ok_all = dblib.check(
        f'{num:02d}. information_schema.views: 25 представлений',
        actual == 25,
        f'ожидалось 25, получено {actual}',
    ) and ok_all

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
