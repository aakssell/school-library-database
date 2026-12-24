# Автор: Кошелева Екатерина
# Проверка тестовых данных db/02_seed.sql (задача 2).

import dblib

# (таблица, ожидаемое число строк). Пустые таблицы входят в ту же сверку:
# уведомления и журнал запусков заполняет триггер задачи 6, журнал действий —
# приложение; в тестовых данных их быть не должно.
COUNTS = (
    ('library', 3),
    ('author', 5),
    ('book', 7),
    ('book_author', 6),
    ('copy', 10),
    ('reader', 4),
    ('app_user', 8),
    ('loan', 5),
    ('request', 1),
    ('transfer', 1),
    ('notification', 0),
    ('notification_run', 0),
    ('action_log', 0),
)

ON_LOAN_IDS = {1, 5, 6, 8}  # экземпляры с открытыми выдачами
LOST_IDS = {7}              # утраченный экземпляр
CLOSED_LOAN_ID = 4          # закрытая выдача
CLOSED_RETURN_DATE = '2026-12-20'


def _copy_ids(status: str) -> set[int]:
    """Множество id экземпляров с данным статусом."""
    rows = dblib.query(f"SELECT id FROM copy WHERE status = '{status}'",
                       pre=dblib.USE_DB)
    return {int(row[0]) for row in rows}


def run() -> bool:
    dblib.reset_data()
    ok_all = True
    num = 0
    for table, expected in COUNTS:
        num += 1
        rows = dblib.query(f'SELECT COUNT(*) FROM {table}', pre=dblib.USE_DB)
        actual = int(rows[0][0]) if rows else -1
        ok_all = dblib.check(
            f'{num:02d}. {table}: {expected} строк',
            actual == expected,
            f'ожидалось {expected}, получено {actual}',
        ) and ok_all
    num += 1
    on_loan = _copy_ids('on_loan')
    ok_all = dblib.check(
        f'{num:02d}. статус on_loan у экземпляров 1, 5, 6, 8',
        on_loan == ON_LOAN_IDS,
        f'ожидались {sorted(ON_LOAN_IDS)}, получены {sorted(on_loan)}',
    ) and ok_all
    num += 1
    lost = _copy_ids('lost')
    ok_all = dblib.check(
        f'{num:02d}. статус lost у экземпляра 7',
        lost == LOST_IDS,
        f'ожидались {sorted(LOST_IDS)}, получены {sorted(lost)}',
    ) and ok_all
    num += 1
    rows = dblib.query(
        f'SELECT return_date FROM loan WHERE id = {CLOSED_LOAN_ID}',
        pre=dblib.USE_DB)
    actual = rows[0][0] if rows else None
    ok_all = dblib.check(
        f"{num:02d}. return_date выдачи {CLOSED_LOAN_ID} равна "
        f"'{CLOSED_RETURN_DATE}'",
        actual == CLOSED_RETURN_DATE,
        f"ожидалось '{CLOSED_RETURN_DATE}', получено {actual!r}",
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
