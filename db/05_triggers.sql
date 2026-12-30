-- Автор: Кошелева Екатерина
-- Задача 5. Триггеры контроля выдачи, возврата, заявок и передач.
-- Отказ — SIGNAL SQLSTATE '45000' (код ошибки MySQL 1644) с русским
-- текстом сообщения.
-- Статус экземпляра available <-> on_loan меняют только trg_loan_ai и
-- trg_loan_au под признаком @from_loan_trigger (выставить, изменить,
-- сбросить; при ошибке признак сбрасывает DECLARE EXIT HANDLER с
-- RESIGNAL). Прямой переход запрещает trg_copy_bu; переходы
-- available <-> lost разрешены напрямую.
-- Триггеры создаются только из файла (mysql ... < 05_triggers.sql);
-- после создания наличие сверяется через information_schema.triggers.
-- Скрипт выполняется повторно без ошибок: триггеры сначала удаляются.
-- Архивация: экземпляр с открытой передачей и карточку книги, чьи
-- экземпляры переданы, архивировать нельзя — до подтверждения возврата
-- (добавлено 30.12.2026 по внешнему ревью: B4).

USE library_network;

DROP TRIGGER IF EXISTS trg_loan_bi;
DROP TRIGGER IF EXISTS trg_loan_ai;
DROP TRIGGER IF EXISTS trg_loan_au;
DROP TRIGGER IF EXISTS trg_copy_bu;
DROP TRIGGER IF EXISTS trg_book_bu;
DROP TRIGGER IF EXISTS trg_request_bi;
DROP TRIGGER IF EXISTS trg_transfer_bi;

DELIMITER $$

-- 1. Перед выдачей: экземпляр свободен, не в архиве (сам и карточка
--    книги), читатель активен; если сотрудник вошёл (@lib задан) —
--    экземпляр доступен его библиотеке по правилу v_copy_for_issue:
--    свой без открытой передачи либо переданный ей по открытой передаче
CREATE TRIGGER trg_loan_bi BEFORE INSERT ON loan
FOR EACH ROW
BEGIN
  IF (SELECT c.status FROM copy c WHERE c.id = NEW.copy_id)
       <> 'available' THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Экземпляр недоступен для выдачи';
  END IF;
  IF EXISTS (SELECT 1
             FROM copy c JOIN book b ON b.id = c.book_id
             WHERE c.id = NEW.copy_id
               AND (c.is_archived = 1 OR b.is_archived = 1)) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Экземпляр или карточка книги находится в архиве';
  END IF;
  IF (SELECT r.status FROM reader r WHERE r.id = NEW.reader_id) <> 'active'
  THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Читатель с таким статусом не может получать книги';
  END IF;
  IF @lib IS NOT NULL AND NOT (
       (EXISTS (SELECT 1 FROM copy c
                WHERE c.id = NEW.copy_id AND c.owner_library_id = @lib)
        AND NOT EXISTS (SELECT 1 FROM transfer t
                        WHERE t.copy_id = NEW.copy_id
                          AND t.returned_at IS NULL))
       OR EXISTS (SELECT 1
                  FROM transfer t JOIN request r ON r.id = t.request_id
                  WHERE t.copy_id = NEW.copy_id
                    AND t.returned_at IS NULL
                    AND r.requester_library_id = @lib)
     ) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT =
        'Экземпляр не принадлежит этой библиотеке и не передан ей';
  END IF;
END$$

-- 2. Выдача переводит экземпляр в on_loan (вставка в loan — только с
--    явными значениями, без обращения к copy в том же операторе)
CREATE TRIGGER trg_loan_ai AFTER INSERT ON loan
FOR EACH ROW
BEGIN
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    SET @from_loan_trigger = NULL;
    RESIGNAL;
  END;
  SET @from_loan_trigger = 1;
  UPDATE copy SET status = 'on_loan' WHERE id = NEW.copy_id;
  SET @from_loan_trigger = NULL;
END$$

-- 3. Возврат (переход return_date из NULL в значение) возвращает
--    экземпляру available; изменение уже возвращённой выдачи по другим
--    колонкам статус экземпляра не трогает
CREATE TRIGGER trg_loan_au AFTER UPDATE ON loan
FOR EACH ROW
BEGIN
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    SET @from_loan_trigger = NULL;
    RESIGNAL;
  END;
  IF OLD.return_date IS NULL AND NEW.return_date IS NOT NULL THEN
    SET @from_loan_trigger = 1;
    UPDATE copy SET status = 'available' WHERE id = NEW.copy_id;
    SET @from_loan_trigger = NULL;
  END IF;
END$$

-- 4. Прямая смена статуса на on_loan или с него запрещена: только через
--    выдачу и возврат (признак @from_loan_trigger). Экземпляр с открытой
--    передачей архивировать нельзя (B4)
CREATE TRIGGER trg_copy_bu BEFORE UPDATE ON copy
FOR EACH ROW
BEGIN
  IF NEW.status <> OLD.status
     AND (NEW.status = 'on_loan' OR OLD.status = 'on_loan')
     AND @from_loan_trigger IS NULL THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Статус меняется только через выдачу и возврат';
  END IF;
  IF NEW.is_archived = 1 AND OLD.is_archived = 0
     AND EXISTS (SELECT 1 FROM transfer t
                 WHERE t.copy_id = OLD.id AND t.returned_at IS NULL) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Экземпляр передан: архивация невозможна до возврата';
  END IF;
END$$

-- 5. Карточку книги, у которой есть экземпляры с открытыми передачами,
--    архивировать нельзя (B4)
CREATE TRIGGER trg_book_bu BEFORE UPDATE ON book
FOR EACH ROW
BEGIN
  IF NEW.is_archived = 1 AND OLD.is_archived = 0
     AND EXISTS (SELECT 1
                 FROM transfer t JOIN copy c ON c.id = t.copy_id
                 WHERE c.book_id = OLD.id AND t.returned_at IS NULL) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT =
        'У книги есть переданные экземпляры: архивация невозможна до возврата';
  END IF;
END$$

-- 6. Заявка: не больше свободных экземпляров книги во всех библиотеках
--    (свободный — available, не в архиве, карточка книги не в архиве)
CREATE TRIGGER trg_request_bi BEFORE INSERT ON request
FOR EACH ROW
BEGIN
  IF NEW.quantity > (SELECT COUNT(*)
                     FROM copy c JOIN book b ON b.id = c.book_id
                     WHERE c.book_id = NEW.book_id
                       AND c.status = 'available'
                       AND c.is_archived = 0
                       AND b.is_archived = 0) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT =
        'Запрошено больше экземпляров, чем свободно во всех библиотеках';
  END IF;
END$$

-- 7. Передача: экземпляр свободен и не в архиве (сам и карточка книги),
--    относится к книге заявки, не имеет открытой передачи,
--    дата передачи равна дате заявки, заявка не отклонена
--    (совпадение книги добавлено 30.12.2026 по внешнему ревью: B3)
CREATE TRIGGER trg_transfer_bi BEFORE INSERT ON transfer
FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1
             FROM copy c
             JOIN request r ON r.id = NEW.request_id
             JOIN book b ON b.id = c.book_id
             WHERE c.id = NEW.copy_id
               AND (c.status <> 'available' OR c.is_archived = 1
                    OR b.is_archived = 1 OR r.status = 'rejected'
                    OR c.book_id <> r.book_id)) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Экземпляр нельзя передать по этой заявке';
  END IF;
  IF EXISTS (SELECT 1 FROM transfer t
             WHERE t.copy_id = NEW.copy_id AND t.returned_at IS NULL) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Экземпляр нельзя передать по этой заявке';
  END IF;
  IF (SELECT r.date_until FROM request r WHERE r.id = NEW.request_id)
       <> NEW.date_until THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Экземпляр нельзя передать по этой заявке';
  END IF;
END$$

DELIMITER ;
