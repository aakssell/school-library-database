# Автор: Кошелева Екатерина
# Проверка планового события db/07_event.sql (задача 7).
# Событие создаётся только из файла-скрипта, поэтому наличие и параметры
# сверяются через information_schema.events. Реального срабатывания
# по расписанию тесты не ждут: событие — «будильник», логика уведомлений
# доказана в задаче 6 той же вставкой в notification_run (dblib.run_daily).

import dblib


def run() -> bool:
    ok_all = True

    # Строка события в information_schema.events: статус и тело
    # (event_name задан условием WHERE, event_schema — база события)
    rows = dblib.query(
        'SELECT status, event_definition FROM information_schema.events '
        "WHERE event_schema = 'library_network' "
        "AND event_name = 'ev_notification_daily'")
    status = rows[0][0] if rows else 'нет строки'
    definition = rows[0][1] if rows else 'нет строки'
    ok_all = dblib.check(
        '01. information_schema.events: событие ev_notification_daily '
        'существует',
        len(rows) == 1,
        f'строк: {len(rows)} — событие не создано') and ok_all

    ok_all = dblib.check(
        '02. статус события — ENABLED',
        status == 'ENABLED',
        f'status: {status}') and ok_all

    ok_all = dblib.check(
        '03. тело события содержит вставку в notification_run',
        'notification_run' in definition,
        f'event_definition: {definition}') and ok_all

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
