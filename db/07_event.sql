-- Автор: Кошелева Екатерина
-- Задача 7. Ежедневное плановое событие уведомлений.
-- ev_notification_daily раз в сутки вставляет строку запуска в журнал
-- notification_run. Событие — только «будильник»: уведомления создаёт
-- триггер trg_notification_run_ai (db/06_notification_trigger.sql),
-- срабатывающий на вставку. Тело события — та же идемпотентная вставка,
-- что выполняется тестами (dblib.run_daily): ON DUPLICATE KEY UPDATE
-- ran_at = ran_at по uq_notification_run (ran_at) не даёт ошибок и
-- дублей при повторном запуске в тот же день. Первый запуск назначен
-- на завтрашние 06:00 (STARTS CURRENT_DATE + 1 день + 6 часов), поэтому
-- во время прогона тестов событие не срабатывает. ON COMPLETION PRESERVE
-- сохраняет событие после завершения расписания. Планировщик событий
-- включён в конфигурации сервера (db/my.ini, event_scheduler = ON).
-- Событие создаётся только из файла (mysql ... < 07_event.sql);
-- наличие и параметры сверяются через information_schema.events.
-- Скрипт выполняется повторно без ошибок: событие сначала удаляется.

USE library_network;

DROP EVENT IF EXISTS ev_notification_daily;

CREATE EVENT ev_notification_daily
  ON SCHEDULE EVERY 1 DAY
  STARTS (CURRENT_DATE + INTERVAL 1 DAY + INTERVAL 6 HOUR)
  ON COMPLETION PRESERVE
  ENABLE
  DO INSERT INTO notification_run (ran_at) VALUES (CURDATE())
     ON DUPLICATE KEY UPDATE ran_at = ran_at;
