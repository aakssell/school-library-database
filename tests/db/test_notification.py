# Автор: Кошелева Екатерина
# Проверка триггера уведомлений db/06_notification_trigger.sql (задача 6).
# Сценарий из 10 шагов брифа: запуски суточной обработки — dblib.run_daily
# с фиксированными датами, продление срока и новая выдача — прямые
# операторы от root. После каждого шага сверяется ПОЛНОЕ множество строк
# (loan_id, type, due_date, created_on, message): одним сравнением
# проверяются и состав, и отсутствие дублей, и тексты сообщений
# (даты в message — формат %d.%m.%Y).

import dblib

# Названия книг по номеру выдачи (данные db/02_seed.sql; выдача 6 —
# экземпляр 3, вставляется на шаге 8)
BOOK_TITLE = {
    1: 'Ревизор',
    2: 'Преступление и наказание',
    3: 'Отцы и дети',
    5: 'Евгений Онегин',
    6: 'Евгений Онегин',
}


def _msg_due_soon(loan_id: int, due: str) -> str:
    """Текст due_soon: «Срок возврата книги «…» — ДД.ММ.ГГГГ, через 5 дней»."""
    return (f'Срок возврата книги «{BOOK_TITLE[loan_id]}» — {due}, '
            'через 5 дней')


def _msg_due_today(loan_id: int) -> str:
    """Текст due_today в день срока: «…истекает сегодня»."""
    return f'Срок возврата книги «{BOOK_TITLE[loan_id]}» истекает сегодня'


def _msg_overdue(loan_id: int, due: str) -> str:
    """Текст due_today с опозданием: «…истёк ДД.ММ.ГГГГ»."""
    return f'Срок возврата книги «{BOOK_TITLE[loan_id]}» истёк {due}'


def _row(loan_id: int, ntype: str, due: str, created: str,
         message: str) -> tuple[str, str, str, str, str]:
    """Строка уведомления в виде вывода mysql --batch (все поля строками)."""
    return (str(loan_id), ntype, due, created, message)


def _rows() -> set[tuple[str, str, str, str, str]]:
    """Полное множество уведомлений."""
    rows = dblib.query(
        'SELECT loan_id, type, due_date, created_on, message '
        'FROM notification', pre=dblib.USE_DB)
    return {tuple(row) for row in rows}


def _diff(expected: set, actual: set) -> str:
    """Разница множеств для сообщения FAIL."""
    parts = []
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    if missing:
        parts.append(f'не хватает {missing}')
    if extra:
        parts.append(f'лишние {extra}')
    return '; '.join(parts)


def _check_set(num: int, label: str, expected: set) -> bool:
    """Проверка шага: множество уведомлений совпадает с ожидаемым."""
    actual = _rows()
    return dblib.check(f'{num:02d}. {label}', actual == expected,
                       _diff(expected, actual))


def run() -> bool:
    dblib.reset_data()
    ok_all = True

    # Шаг 1. Первый запуск 2027-01-10: due_soon у выдач 1 и 3 (у выдачи 3 —
    # с опозданием, окно «за 5 дней» открылось 2027-01-09), due_today у
    # выдач 2 (в день срока) и 5 (срок истёк 05.01.2027); у возвращённой
    # выдачи 4 уведомлений нет
    dblib.run_daily('2027-01-10')
    expected = {
        _row(1, 'due_soon', '2027-01-15', '2027-01-10',
             _msg_due_soon(1, '15.01.2027')),
        _row(2, 'due_today', '2027-01-10', '2027-01-10',
             _msg_due_today(2)),
        _row(3, 'due_soon', '2027-01-14', '2027-01-10',
             _msg_due_soon(3, '14.01.2027')),
        _row(5, 'due_today', '2027-01-05', '2027-01-10',
             _msg_overdue(5, '05.01.2027')),
    }
    ok_all = _check_set(
        1, 'запуск 2027-01-10: 4 уведомления, у возвращённой выдачи 4 нет',
        expected) and ok_all

    # Шаг 2. Повторный запуск той же даты: без ошибки и без дублей
    # (uq_notification_run превращает вставку в UPDATE, триггер не ждёт
    # ничего нового; дубли подавляет и ON DUPLICATE KEY UPDATE)
    error = None
    try:
        dblib.run_daily('2027-01-10')
    except dblib.MySqlError as exc:
        error = str(exc)
    actual = _rows()
    ok_all = dblib.check(
        '02. повторный запуск 2027-01-10: без ошибки, те же 4 строки',
        error is None and actual == expected,
        f'ошибка: {error}' if error else _diff(expected, actual),
    ) and ok_all

    # Шаг 3. Следующий день: кандидаты уже покрыты, новых строк нет
    dblib.run_daily('2027-01-11')
    ok_all = _check_set(
        3, 'запуск 2027-01-11: те же 4 строки', expected) and ok_all

    # Шаг 4. Продление выдачи 1: старые уведомления не удаляются и не меняются
    dblib.query("UPDATE loan SET due_date = '2027-01-25' WHERE id = 1",
                pre=dblib.USE_DB)
    rows = dblib.query('SELECT due_date FROM loan WHERE id = 1',
                       pre=dblib.USE_DB)
    new_due = rows[0][0] if rows else 'нет строки'
    ok_all = dblib.check(
        '04. продление выдачи 1 до 2027-01-25: уведомления не тронуты',
        new_due == '2027-01-25' and _rows() == expected,
        f'due_date выдачи 1: {new_due}; {_diff(expected, _rows())}',
    ) and ok_all

    # Шаг 5. День срока выдачи 3: due_today «истекает сегодня»
    dblib.run_daily('2027-01-14')
    expected.add(_row(3, 'due_today', '2027-01-14', '2027-01-14',
                      _msg_due_today(3)))
    ok_all = _check_set(
        5, 'запуск 2027-01-14: + (3, due_today, 2027-01-14) «истекает сегодня»',
        expected) and ok_all

    # Шаг 6. Прежний срок выдачи 1 наступил, но срок уже продлен —
    # уведомления не меняются
    dblib.run_daily('2027-01-15')
    ok_all = _check_set(
        6, 'запуск 2027-01-15: без изменений — выдача 1 продлена',
        expected) and ok_all

    # Шаг 7. Окно «за 5 дней» нового срока выдачи 1: новое due_soon,
    # старое (1, due_soon, 2027-01-15) остаётся (проверено полным множеством)
    dblib.run_daily('2027-01-20')
    expected.add(_row(1, 'due_soon', '2027-01-25', '2027-01-20',
                      _msg_due_soon(1, '25.01.2027')))
    ok_all = _check_set(
        7, 'запуск 2027-01-20: + (1, due_soon, 2027-01-25), '
           'старое (1, due_soon, 2027-01-15) осталось',
        expected) and ok_all

    # Шаг 8. Новая выдача 6 (экземпляр 3 свободен после возврата выдачи 4):
    # вставка от root без @lib, до запуска обработки уведомлений нет
    dblib.query("INSERT INTO loan (copy_id, reader_id, loan_date, due_date) "
                "VALUES (3, 3, '2027-01-02', '2027-01-30')",
                pre=dblib.USE_DB)
    rows = dblib.query(
        'SELECT id FROM loan WHERE copy_id = 3 AND return_date IS NULL',
        pre=dblib.USE_DB)
    loan6 = rows[0][0] if rows else 'нет строки'
    ok_all = dblib.check(
        '08. выдача 6 (экземпляр 3 → читатель 3, срок 2027-01-30): '
        'уведомлений нет',
        loan6 == '6' and _rows() == expected,
        f'новая выдача: {loan6}; {_diff(expected, _rows())}',
    ) and ok_all

    # Шаг 9. День «за 5 дней» выдачи 6 (2027-01-25) пропущен — due_soon
    # приходит 2027-01-26. Одновременно день срока выдачи 1 (2027-01-25)
    # тоже пропущен: по условию due_today (ran_at >= due) ей приходит
    # просроченное уведомление «истёк 25.01.2027» (решение плана № 2);
    # в таблице шагов брифа выделена строка выдачи 6
    dblib.run_daily('2027-01-26')
    expected.add(_row(1, 'due_today', '2027-01-25', '2027-01-26',
                      _msg_overdue(1, '25.01.2027')))
    expected.add(_row(6, 'due_soon', '2027-01-30', '2027-01-26',
                      _msg_due_soon(6, '30.01.2027')))
    ok_all = _check_set(
        9, 'запуск 2027-01-26 (день «за 5 дней» пропущен): '
           '+ (6, due_soon, 2027-01-30) и + (1, due_today, 2027-01-25) '
           '«истёк 25.01.2027»',
        expected) and ok_all

    # Шаг 10. День срока выдачи 6 (2027-01-30) пропущен — due_today
    # с честным текстом «истёк 30.01.2027»
    dblib.run_daily('2027-01-31')
    expected.add(_row(6, 'due_today', '2027-01-30', '2027-01-31',
                      _msg_overdue(6, '30.01.2027')))
    ok_all = _check_set(
        10, 'запуск 2027-01-31 (день срока пропущен): '
            '+ (6, due_today, 2027-01-30) «истёк 30.01.2027»',
        expected) and ok_all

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
