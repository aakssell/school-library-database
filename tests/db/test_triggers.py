# Автор: Кошелева Екатерина
# Проверка триггеров контроля db/05_triggers.sql (задача 5).
# Вставки выполняются от root; @lib задаётся в pre, как его устанавливает
# приложение после входа библиотекаря. Отказ триггера — SIGNAL SQLSTATE
# '45000' (код ошибки MySQL 1644); текст сообщения сверяется дословно.

import dblib

# Тексты сообщений SIGNAL (дословно из db/05_triggers.sql)
MSG_NOT_AVAILABLE = 'Экземпляр недоступен для выдачи'
MSG_ARCHIVED = 'Экземпляр или карточка книги находится в архиве'
MSG_READER_STATUS = 'Читатель с таким статусом не может получать книги'
MSG_FOREIGN_COPY = 'Экземпляр не принадлежит этой библиотеке и не передан ей'
MSG_STATUS_VIA_LOAN = 'Статус меняется только через выдачу и возврат'
MSG_REQUEST_QUANTITY = ('Запрошено больше экземпляров, '
                        'чем свободно во всех библиотеках')
MSG_BAD_TRANSFER = 'Экземпляр нельзя передать по этой заявке'
MSG_ARCHIVE_TRANSFER = 'Экземпляр передан: архивация невозможна до возврата'
MSG_ARCHIVE_BOOK = ('У книги есть переданные экземпляры: '
                    'архивация невозможна до возврата')


def _pre_lib(library_id: int) -> tuple[str, ...]:
    """pre: войти в базу и установить @lib."""
    return dblib.USE_DB + (f'SET @lib = {library_id}',)


def _copy_status(copy_id: int) -> str:
    """Статус экземпляра."""
    rows = dblib.query(f'SELECT status FROM copy WHERE id = {copy_id}',
                       pre=dblib.USE_DB)
    return rows[0][0] if rows else 'нет строки'


def _fail(sql: str, pre: tuple[str, ...] = dblib.USE_DB) -> str | None:
    """Полный вывод mysql при ошибке оператора или None, если прошёл."""
    try:
        dblib.query(sql, pre=pre)
    except dblib.MySqlError as exc:
        return str(exc)
    return None


def _is_signal(text: str | None, message: str) -> bool:
    """Вывод mysql — отказ с кодом 1644 и данным текстом сообщения."""
    return text is not None and 'ERROR 1644' in text and message in text


def _check_signal(num: int, label: str, sql: str, message: str,
                  pre: tuple[str, ...] = dblib.USE_DB) -> bool:
    """Проверка одного отказа: код 1644 и дословный текст сообщения."""
    text = _fail(sql, pre)
    detail = 'оператор выполнился без ошибки' if text is None else text
    return dblib.check(f'{num:02d}. {label}', _is_signal(text, message),
                       detail)


def run() -> bool:
    dblib.reset_data()
    ok_all = True

    # trg_loan_bi: экземпляр или карточка книги в архиве
    dblib.query('UPDATE copy SET is_archived = 1 WHERE id = 9',
                pre=dblib.USE_DB)
    ok_all = _check_signal(
        1, 'выдача архивированного экземпляра 9 читателю 4 — 1644 «в архиве»',
        "INSERT INTO loan (copy_id, reader_id, loan_date, due_date) "
        "VALUES (9, 4, '2026-12-25', '2027-01-25')",
        MSG_ARCHIVED) and ok_all

    # trg_loan_bi: утраченный экземпляр
    ok_all = _check_signal(
        2, 'выдача утраченного экземпляра 7 читателю 3 — 1644 «недоступен»',
        "INSERT INTO loan (copy_id, reader_id, loan_date, due_date) "
        "VALUES (7, 3, '2026-12-25', '2027-01-25')",
        MSG_NOT_AVAILABLE) and ok_all

    # trg_loan_bi: экземпляр уже на руках
    ok_all = _check_signal(
        3, 'выдача экземпляра 5 (на руках) читателю 1 — 1644 «недоступен»',
        "INSERT INTO loan (copy_id, reader_id, loan_date, due_date) "
        "VALUES (5, 1, '2026-12-25', '2027-01-25')",
        MSG_NOT_AVAILABLE) and ok_all

    # trg_loan_bi: статус читателя не active
    ok_all = _check_signal(
        4, 'выдача экземпляра 2 читателю 2 (pending) — 1644 «не может получать»',
        "INSERT INTO loan (copy_id, reader_id, loan_date, due_date) "
        "VALUES (2, 2, '2026-12-25', '2027-01-25')",
        MSG_READER_STATUS) and ok_all

    # trg_loan_bi: @lib = 1 — владелец не может выдать переданный экземпляр
    ok_all = _check_signal(
        5, 'выдача экземпляра 4 читателю 4 при @lib = 1 — 1644 «не передан ей»',
        "INSERT INTO loan (copy_id, reader_id, loan_date, due_date) "
        "VALUES (4, 4, '2026-12-25', '2027-01-25')",
        MSG_FOREIGN_COPY, pre=_pre_lib(1)) and ok_all

    # trg_loan_bi + trg_loan_ai: принимающая библиотека выдаёт переданный
    # ей экземпляр; выдача добавлена, статус экземпляра — on_loan
    dblib.query(
        "INSERT INTO loan (copy_id, reader_id, loan_date, due_date) "
        "VALUES (4, 3, '2026-12-25', '2027-01-25')", pre=_pre_lib(3))
    rows = dblib.query('SELECT COUNT(*) FROM loan', pre=dblib.USE_DB)
    loan_count = int(rows[0][0])
    status4 = _copy_status(4)
    ok_all = dblib.check(
        '06. выдача экземпляра 4 читателю 3 при @lib = 3: добавлена, '
        'статус on_loan',
        loan_count == 6 and status4 == 'on_loan',
        f'выдач {loan_count}, статус экземпляра 4 {status4!r}',
    ) and ok_all

    # trg_loan_au: возврат возвращает экземпляру статус available
    rows = dblib.query('SELECT id FROM loan WHERE copy_id = 4',
                       pre=dblib.USE_DB)
    new_loan_id = int(rows[0][0])
    dblib.query(f"UPDATE loan SET return_date = '2027-01-03' "
                f'WHERE id = {new_loan_id}', pre=dblib.USE_DB)
    status4 = _copy_status(4)
    ok_all = dblib.check(
        f'07. возврат выдачи {new_loan_id}: статус экземпляра 4 — available',
        status4 == 'available',
        f'статус экземпляра 4 {status4!r}',
    ) and ok_all

    # trg_copy_bu: прямой переход в on_loan запрещён
    ok_all = _check_signal(
        8, "UPDATE copy SET status = 'on_loan' WHERE id = 10 — 1644",
        "UPDATE copy SET status = 'on_loan' WHERE id = 10",
        MSG_STATUS_VIA_LOAN) and ok_all

    # trg_copy_bu: переходы available <-> lost напрямую разрешены
    to_lost = dblib.error_code("UPDATE copy SET status = 'lost' WHERE id = 10",
                               pre=dblib.USE_DB)
    to_back = dblib.error_code(
        "UPDATE copy SET status = 'available' WHERE id = 10",
        pre=dblib.USE_DB)
    ok_all = dblib.check(
        '09. экземпляр 10: lost и обратно available — оба обновления проходят',
        to_lost is None and to_back is None,
        f'lost: {to_lost}, available: {to_back}',
    ) and ok_all

    # trg_loan_au: возврат выдачи не зависит от статуса читателя
    dblib.query("UPDATE reader SET status = 'blocked' WHERE id = 1",
                pre=dblib.USE_DB)
    code = dblib.error_code(
        "UPDATE loan SET return_date = '2027-01-02' WHERE id = 2",
        pre=dblib.USE_DB)
    status8 = _copy_status(8)
    ok_all = dblib.check(
        '10. возврат выдачи 2 после блокировки читателя 1: проходит, '
        'экземпляр 8 — available',
        code is None and status8 == 'available',
        f'код {code}, статус экземпляра 8 {status8!r}',
    ) and ok_all

    # trg_loan_au: изменение уже возвращённой выдачи по другой колонке
    # не трогает статус экземпляра — возврат только переход
    # return_date из NULL в значение
    dblib.query("UPDATE loan SET return_date = '2027-01-02' WHERE id = 3",
                pre=dblib.USE_DB)
    dblib.query("UPDATE copy SET status = 'lost' WHERE id = 6",
                pre=dblib.USE_DB)
    code = dblib.error_code(
        "UPDATE loan SET due_date = '2027-01-20' WHERE id = 3",
        pre=dblib.USE_DB)
    status6 = _copy_status(6)
    ok_all = dblib.check(
        '11. изменение возвращённой выдачи 3 (due_date) при утраченном '
        'экземпляре 6: проходит, статус остаётся lost',
        code is None and status6 == 'lost',
        f'код {code}, статус экземпляра 6 {status6!r}',
    ) and ok_all

    # trg_request_bi: не больше свободных экземпляров во всех библиотеках
    # (книга 4 — 0 свободных, книга 1 — 2 свободных)
    request_sql = ('INSERT INTO request (requester_library_id, book_id, '
                   'quantity, date_until, status, created_by_app_user_id, '
                   "created_at) VALUES (2, %s, %s, %s, 'pending', 1, "
                   "'2026-12-25')")
    text_book4 = _fail(request_sql % (4, 1, "'2027-03-01'"),
                       pre=dblib.USE_DB)
    text_three = _fail(request_sql % (1, 3, "'2027-03-01'"),
                       pre=dblib.USE_DB)
    dblib.query(request_sql % (1, 2, "'2027-03-01'"), pre=dblib.USE_DB)
    rows = dblib.query('SELECT COUNT(*) FROM request', pre=dblib.USE_DB)
    request_count = int(rows[0][0])
    ok_all = dblib.check(
        '12. заявки: книга 4 × 1 — 1644; книга 1 × 3 — 1644; '
        'книга 1 × 2 — добавлена',
        _is_signal(text_book4, MSG_REQUEST_QUANTITY)
        and _is_signal(text_three, MSG_REQUEST_QUANTITY)
        and request_count == 2,
        f'книга 4: {text_book4!r}; книга 1 × 3: {text_three!r}; '
        f'заявок {request_count}',
    ) and ok_all

    # trg_transfer_bi: занятый экземпляр, экземпляр с открытой передачей,
    # дата передачи не из заявки (заявка 2 создана предыдущей проверкой)
    transfer_sql = ('INSERT INTO transfer (request_id, copy_id, date_from, '
                    "date_until) VALUES (%s, %s, '2026-12-25', %s)")
    text_on_loan = _fail(transfer_sql % (1, 5, "'2027-02-01'"),
                         pre=dblib.USE_DB)
    text_open = _fail(transfer_sql % (1, 4, "'2027-02-01'"), pre=dblib.USE_DB)
    text_date = _fail(transfer_sql % (2, 2, "'2027-02-15'"),
                      pre=dblib.USE_DB)
    rows = dblib.query('SELECT COUNT(*) FROM transfer', pre=dblib.USE_DB)
    transfer_count = int(rows[0][0])
    ok_all = dblib.check(
        '13. передачи: экземпляр 5, экземпляр 4 при открытой передаче, '
        'дата не из заявки — 1644 во всех трёх',
        _is_signal(text_on_loan, MSG_BAD_TRANSFER)
        and _is_signal(text_open, MSG_BAD_TRANSFER)
        and _is_signal(text_date, MSG_BAD_TRANSFER)
        and transfer_count == 1,
        f'экз. 5: {text_on_loan!r}; экз. 4: {text_open!r}; '
        f'дата: {text_date!r}; передач {transfer_count}',
    ) and ok_all

    # trg_transfer_bi: архив карточки книги. Заявка 2 (книга 1,
    # date_until 2027-03-01) годная, экземпляр 2 (книга 1) свободен
    # и без открытой передачи — без архива карточки вставка прошла бы;
    # после проверки карточка возвращается из архива.
    dblib.query('UPDATE book SET is_archived = 1 WHERE id = 1',
                pre=dblib.USE_DB)
    text_archive = _fail(transfer_sql % (2, 2, "'2027-03-01'"),
                         pre=dblib.USE_DB)
    dblib.query('UPDATE book SET is_archived = 0 WHERE id = 1',
                pre=dblib.USE_DB)
    rows = dblib.query('SELECT COUNT(*) FROM transfer', pre=dblib.USE_DB)
    transfer_count = int(rows[0][0])
    ok_all = dblib.check(
        '14. передача экземпляра 2 по заявке 2 при архивной карточке '
        'книги 1 — 1644 «нельзя передать»',
        _is_signal(text_archive, MSG_BAD_TRANSFER) and transfer_count == 1,
        f'архив: {text_archive!r}; передач {transfer_count}',
    ) and ok_all

    # trg_transfer_bi: экземпляр другой книги, чем заявка (заявка 2 —
    # книга 1, экземпляр 10 — книга 5; дата — из заявки, чтобы отказ был
    # именно из-за книги) — B3 внешнего ревью
    text_other_book = _fail(transfer_sql % (2, 10, "'2027-03-01'"),
                            pre=dblib.USE_DB)
    ok_all = dblib.check(
        '15. передача экземпляра 10 (книга 5) по заявке 2 (книга 1) — '
        '1644 «нельзя передать»',
        _is_signal(text_other_book, MSG_BAD_TRANSFER),
        f'другая книга: {text_other_book!r}',
    ) and ok_all

    # trg_copy_bu: архивация экземпляра с открытой передачей запрещена
    # (экземпляр 4 передан по заявке 1) — B4 внешнего ревью
    ok_all = _check_signal(
        16, 'архивация экземпляра 4 с открытой передачей — 1644',
        'UPDATE copy SET is_archived = 1 WHERE id = 4',
        MSG_ARCHIVE_TRANSFER) and ok_all

    # trg_book_bu: архивация карточки книги, у которой есть переданные
    # экземпляры, запрещена (книга 2 — экземпляр 4) — B4 внешнего ревью
    ok_all = _check_signal(
        17, 'архивация карточки книги 2 с переданным экземпляром 4 — 1644',
        'UPDATE book SET is_archived = 1 WHERE id = 2',
        MSG_ARCHIVE_BOOK) and ok_all

    # Архивация без открытых передач проходит в обе стороны
    # (экземпляр 10 и карточка книги 5 — без передач)
    arch_copy = dblib.error_code(
        'UPDATE copy SET is_archived = 1 WHERE id = 10', pre=dblib.USE_DB)
    unarch_copy = dblib.error_code(
        'UPDATE copy SET is_archived = 0 WHERE id = 10', pre=dblib.USE_DB)
    arch_book = dblib.error_code(
        'UPDATE book SET is_archived = 1 WHERE id = 5', pre=dblib.USE_DB)
    unarch_book = dblib.error_code(
        'UPDATE book SET is_archived = 0 WHERE id = 5', pre=dblib.USE_DB)
    ok_all = dblib.check(
        '18. архивация и разархивация без передач: экземпляр 10 и книга 5 — '
        'все обновления проходят',
        arch_copy is None and unarch_copy is None
        and arch_book is None and unarch_book is None,
        f'экз. 10: {arch_copy}, {unarch_copy}; книга 5: {arch_book}, '
        f'{unarch_book}',
    ) and ok_all

    # Триггеры в базе: семь задачи 5 и триггер уведомлений задачи 6
    rows = dblib.query(
        'SELECT COUNT(*) FROM information_schema.triggers '
        "WHERE trigger_schema = 'library_network'")
    trigger_count = int(rows[0][0])
    ok_all = dblib.check(
        '19. information_schema.triggers: 8 триггеров library_network',
        trigger_count == 8,
        f'ожидалось 8, получено {trigger_count}',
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
