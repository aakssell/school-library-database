# Автор: Кошелева Екатерина
# Проверка схемы library_network: 13 таблиц и нарушения ограничений.

import dblib

# Минимальные данные: две библиотеки, автор, книга, два экземпляра,
# читатель, сотрудник и читатель приложения, закрытая выдача,
# одобренная заявка, открытая передача, уведомление и один запуск.
BASE_DATA = (
    "INSERT INTO library (id, name, address, is_central) VALUES"
    " (1, 'Центральный фонд', 'г. Город, ул. Книжная, 1', 1)",
    "INSERT INTO library (id, name, address) VALUES"
    " (2, 'Школьная библиотека № 1', 'г. Город, ул. Школьная, 5')",
    "INSERT INTO author (id, last_name, first_name, patronymic) VALUES"
    " (1, 'Пушкин', 'Александр', 'Сергеевич')",
    "INSERT INTO book (id, title, isbn, owner_library_id) VALUES"
    " (1, 'Евгений Онегин', '9785170000001', 1)",
    "INSERT INTO copy (id, book_id, owner_library_id, inventory_number) VALUES"
    " (1, 1, 1, 'ЦФ-1'), (2, 1, 2, 'Ш1-1')",
    "INSERT INTO reader (id, last_name, first_name, library_id, ticket_number,"
    " status) VALUES (1, 'Иванов', 'Иван', 2, 'Б-0001', 'active')",
    "INSERT INTO app_user (id, login, password_hash, mysql_pwd_enc, role,"
    " library_id) VALUES (1, 'librarian1', 'not-a-real-hash', X'00',"
    " 'librarian', 2)",
    "INSERT INTO app_user (id, login, password_hash, role, reader_id) VALUES"
    " (2, 'reader1', 'not-a-real-hash', 'reader', 1)",
    "INSERT INTO loan (id, copy_id, reader_id, loan_date, due_date,"
    " return_date, issued_by_app_user_id) VALUES"
    " (1, 2, 1, '2026-12-01', '2026-12-21', '2026-12-20', 1)",
    "INSERT INTO request (id, requester_library_id, book_id, quantity,"
    " date_until, status, created_by_app_user_id, reviewed_by_app_user_id,"
    " created_at, reviewed_at) VALUES"
    " (1, 2, 1, 1, '2027-02-01', 'approved', 1, 1, '2026-11-20',"
    " '2026-11-21')",
    "INSERT INTO transfer (id, request_id, copy_id, date_from, date_until)"
    " VALUES (1, 1, 1, '2026-12-01', '2027-02-01')",
    "INSERT INTO notification (id, loan_id, type, due_date, created_on,"
    " message) VALUES (1, 1, 'due_soon', '2026-12-21', '2026-12-16',"
    " 'Срок возврата книги приближается')",
    "INSERT INTO notification_run (id, ran_at) VALUES (1, '2026-12-16')",
)

# (номер, нарушение, ограничение, ожидаемый код ошибки MySQL, оператор).
VIOLATIONS = (
    (1, 'выдача: due_date раньше loan_date', 'ck_loan_dates', 3819,
     "INSERT INTO loan (copy_id, reader_id, loan_date, due_date)"
     " VALUES (1, 1, '2027-01-10', '2027-01-05')"),
    (2, 'выдача: return_date раньше loan_date', 'ck_loan_return', 3819,
     "INSERT INTO loan (copy_id, reader_id, loan_date, due_date, return_date)"
     " VALUES (1, 1, '2027-01-10', '2027-01-20', '2027-01-05')"),
    (3, 'повторный ISBN', 'uq_book_isbn', 1062,
     "INSERT INTO book (title, isbn, owner_library_id)"
     " VALUES ('Дубровский', '9785170000001', 2)"),
    (4, "ISBN '97851700000AA'", 'ck_book_isbn', 3819,
     "INSERT INTO book (title, isbn, owner_library_id)"
     " VALUES ('Словарь', '97851700000AA', 2)"),
    (5, 'экземпляр несуществующей библиотеки 99', 'fk_copy_library', 1452,
     "INSERT INTO copy (book_id, owner_library_id, inventory_number)"
     " VALUES (1, 99, 'ЦФ-99')"),
    (6, 'повторный инвентарный номер', 'uq_copy_inventory', 1062,
     "INSERT INTO copy (book_id, owner_library_id, inventory_number)"
     " VALUES (1, 2, 'ЦФ-1')"),
    (7, 'архивный экземпляр со статусом on_loan', 'ck_copy_archived', 3819,
     "INSERT INTO copy (book_id, owner_library_id, inventory_number, status,"
     " is_archived) VALUES (1, 1, 'ЦФ-10', 'on_loan', 1)"),
    (8, 'связь книги с автором 99', 'fk_book_author_author', 1452,
     "INSERT INTO book_author (book_id, author_id) VALUES (1, 99)"),
    (9, 'роль reader без reader_id', 'ck_app_user_role', 3819,
     "INSERT INTO app_user (login, password_hash, role)"
     " VALUES ('bad_reader', 'not-a-real-hash', 'reader')"),
    (10, 'роль librarian без library_id', 'ck_app_user_role', 3819,
     "INSERT INTO app_user (login, password_hash, mysql_pwd_enc, role)"
     " VALUES ('bad_librarian', 'not-a-real-hash', X'00', 'librarian')"),
    (11, 'роль main_admin с library_id', 'ck_app_user_role', 3819,
     "INSERT INTO app_user (login, password_hash, mysql_pwd_enc, role,"
     " library_id) VALUES ('bad_admin', 'not-a-real-hash', X'00',"
     " 'main_admin', 1)"),
    (12, 'пустой password_hash', 'ck_app_user_hash', 3819,
     "INSERT INTO app_user (login, password_hash, mysql_pwd_enc, role,"
     " library_id) VALUES ('bad_hash', '', X'00', 'librarian', 2)"),
    (13, 'сотрудник без mysql_pwd_enc', 'ck_app_user_mysql_pwd', 3819,
     "INSERT INTO app_user (login, password_hash, role, library_id)"
     " VALUES ('bad_pwd', 'not-a-real-hash', 'librarian', 2)"),
    (14, 'повторный логин', 'uq_app_user_login', 1062,
     "INSERT INTO app_user (login, password_hash, mysql_pwd_enc, role,"
     " library_id) VALUES ('librarian1', 'not-a-real-hash', X'00',"
     " 'librarian', 2)"),
    (15, 'заявка с quantity = 0', 'ck_request_quantity', 3819,
     "INSERT INTO request (requester_library_id, book_id, quantity,"
     " date_until, created_by_app_user_id, created_at)"
     " VALUES (2, 1, 0, '2027-02-01', 1, '2026-12-01')"),
    (16, 'заявка: date_until не позже created_at', 'ck_request_until', 3819,
     "INSERT INTO request (requester_library_id, book_id, quantity,"
     " date_until, created_by_app_user_id, created_at)"
     " VALUES (2, 1, 1, '2026-12-01', 1, '2026-12-01')"),
    (17, 'вторая открытая передача того же экземпляра',
     'uq_transfer_open_copy', 1062,
     "UPDATE transfer SET returned_at = NULL WHERE id = 3"),
    (18, 'передача: date_until раньше date_from', 'ck_transfer_dates', 3819,
     "INSERT INTO transfer (request_id, copy_id, date_from, date_until)"
     " VALUES (1, 2, '2027-03-01', '2027-02-01')"),
    (19, 'повтор уведомления (loan_id, type, due_date)', 'uq_notification',
     1062,
     "INSERT INTO notification (loan_id, type, due_date, created_on,"
     " message) VALUES (1, 'due_soon', '2026-12-21', '2026-12-16',"
     " 'Срок возврата книги приближается')"),
    (20, 'повторная дата запуска', 'uq_notification_run', 1062,
     "INSERT INTO notification_run (ran_at) VALUES ('2026-12-16')"),
)

# Подготовка проверки 17: вторая одобренная заявка и две закрытые передачи
# экземпляра 2. Триггер вставки задачи 5 (trg_transfer_bi) такие вставки
# пропускает: у экземпляра нет открытой передачи, date_until равен дате
# заявки, returned_at заполнен. Затем передача 2 открывается успешно,
# а открытие передачи 3 (оператор проверки) — дубликат открытого
# экземпляра. BASE_DATA вставляет закрытую выдачу 1 одним оператором —
# возврат (trg_loan_au) при этом не срабатывает, и экземпляр 2 остаётся
# on_loan; повторная установка return_date запускает возврат и возвращает
# экземпляру статус available (он нужен и проверке 18).
SETUP_SECOND_OPEN_TRANSFER = (
    "UPDATE loan SET return_date = '2026-12-20' WHERE id = 1",
    "INSERT INTO request (id, requester_library_id, book_id, quantity,"
    " date_until, status, created_by_app_user_id, reviewed_by_app_user_id,"
    " created_at, reviewed_at) VALUES"
    " (2, 2, 1, 1, '2027-03-01', 'approved', 1, 1, '2026-11-20',"
    " '2026-11-21')",
    "INSERT INTO transfer (id, request_id, copy_id, date_from, date_until,"
    " returned_at) VALUES (2, 1, 2, '2026-12-01', '2027-02-01', '2026-12-20')",
    "INSERT INTO transfer (id, request_id, copy_id, date_from, date_until,"
    " returned_at) VALUES (3, 2, 2, '2027-01-10', '2027-03-01', '2027-02-01')",
    "UPDATE transfer SET returned_at = NULL WHERE id = 2",
)

# Очистка после проверки 17: база возвращается к BASE_DATA, чтобы дубли
# пары (request_id, copy_id) не мешали проверкам 18-21.
TEARDOWN_SECOND_OPEN_TRANSFER = (
    'DELETE FROM transfer WHERE id IN (2, 3)',
    'DELETE FROM request WHERE id = 2',
)

EXPECTED_TABLES = 13


def run() -> bool:
    dblib.clear()
    for statement in BASE_DATA:
        dblib.query(statement, pre=dblib.USE_DB)
    ok_all = True
    for num, violation, constraint, expected, sql in VIOLATIONS:
        if num == 17:
            # Вставку второй открытой передачи перехватывает триггер
            # trg_transfer_bi (задача 5), поэтому uq_transfer_open_copy
            # проверяется через UPDATE закрытой передачи
            for statement in SETUP_SECOND_OPEN_TRANSFER:
                dblib.query(statement, pre=dblib.USE_DB)
        actual = dblib.error_code(sql, pre=dblib.USE_DB)
        if num == 17:
            for statement in TEARDOWN_SECOND_OPEN_TRANSFER:
                dblib.query(statement, pre=dblib.USE_DB)
        ok_all = dblib.check(
            f'{num:02d}. {violation} [{constraint}]',
            actual == expected,
            f'ожидался код {expected}, получен {actual}',
        ) and ok_all
    # Представления (задача 3) в подсчёт не входят: только базовые таблицы.
    rows = dblib.query(
        'SELECT COUNT(*) FROM information_schema.tables'
        " WHERE table_schema = 'library_network'"
        " AND table_type = 'BASE TABLE'")
    count = int(rows[0][0]) if rows else -1
    ok_all = dblib.check(
        f'21. в базе library_network {EXPECTED_TABLES} таблиц',
        count == EXPECTED_TABLES,
        f'ожидалось {EXPECTED_TABLES}, получено {count}',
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
