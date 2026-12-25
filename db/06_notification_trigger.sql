-- Автор: Кошелева Екатерина
-- Задача 6. Триггер уведомлений о сроках возврата.
-- trg_notification_run_ai срабатывает после вставки в notification_run —
-- журнал суточных запусков; строку туда вставляет плановое событие
-- (db/07_event.sql) или тесты. Триггер только вставляет строки в
-- notification и не содержит SIGNAL: обработка идёт без наблюдателя.
-- Даты сравниваются с NEW.ran_at, а не с CURDATE() (тесты идут с
-- фиксированными датами запуска). Дубли подавляет
-- ON DUPLICATE KEY UPDATE notification.id = notification.id по
-- uq_notification (loan_id, type, due_date); INSERT IGNORE не
-- используется, чтобы не маскировать другие ошибки. Столбец квалифицирован
-- именем таблицы: без квалификации MySQL 8.4 даёт ошибку 1052
-- (Column 'id' is ambiguous) — все четыре таблицы имеют столбец id.
-- Название книги обрезается до 120 символов (LEFT(b.title, 120)),
-- дата в тексте — формат %d.%m.%Y.
-- Триггер создаётся только из файла (mysql ... < 06_notification_trigger.sql);
-- наличие сверяется через information_schema.triggers.
-- Скрипт выполняется повторно без ошибок: триггер сначала удаляется.

USE library_network;

DROP TRIGGER IF EXISTS trg_notification_run_ai;

DELIMITER $$

-- Уведомления создаёт вставка строки запуска: два оператора INSERT…SELECT
-- по открытым выдачам (return_date IS NULL) с названием книги
CREATE TRIGGER trg_notification_run_ai AFTER INSERT ON notification_run
FOR EACH ROW
BEGIN
  -- 1. «За 5 дней до срока»: запуск попал в окно [due_date - 5; due_date);
  --    уведомление due_soon, одно на срок выдачи. Если день «за 5 дней»
  --    пропущен (сервер был выключен), уведомление приходит позже
  INSERT INTO notification (loan_id, type, due_date, created_on, message)
  SELECT l.id, 'due_soon', l.due_date, NEW.ran_at,
         CONCAT('Срок возврата книги «', LEFT(b.title, 120), '» — ',
                DATE_FORMAT(l.due_date, '%d.%m.%Y'), ', через 5 дней')
  FROM loan l
  JOIN copy c ON c.id = l.copy_id
  JOIN book b ON b.id = c.book_id
  WHERE l.return_date IS NULL
    AND NEW.ran_at >= l.due_date - INTERVAL 5 DAY
    AND NEW.ran_at < l.due_date
  ON DUPLICATE KEY UPDATE notification.id = notification.id;

  -- 2. «В день срока и позже»: уведомление due_today. В день срока —
  --    «истекает сегодня»; если день срока пропущен, создаётся позже
  --    с честным текстом «истёк ДД.ММ.ГГГГ»
  INSERT INTO notification (loan_id, type, due_date, created_on, message)
  SELECT l.id, 'due_today', l.due_date, NEW.ran_at,
         IF(NEW.ran_at = l.due_date,
            CONCAT('Срок возврата книги «', LEFT(b.title, 120),
                   '» истекает сегодня'),
            CONCAT('Срок возврата книги «', LEFT(b.title, 120), '» истёк ',
                   DATE_FORMAT(l.due_date, '%d.%m.%Y')))
  FROM loan l
  JOIN copy c ON c.id = l.copy_id
  JOIN book b ON b.id = c.book_id
  WHERE l.return_date IS NULL
    AND NEW.ran_at >= l.due_date
  ON DUPLICATE KEY UPDATE notification.id = notification.id;
END$$

DELIMITER ;
