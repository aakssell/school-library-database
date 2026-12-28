-- Автор: Кошелева Екатерина
-- Задача 3. Функции cur_lib() и cur_reader() и 29 представлений базы
-- library_network (представления 26-29 и дополнительные столбцы
-- представлений 17, 18, 22, 24, 25 добавлены задачей 1 плана
-- веб-приложения).
-- Переменные сессии (@lib, @reader_id) нельзя использовать в тексте
-- представления (ошибка 1351), поэтому представления фильтруют строки
-- через функции, читающие эти переменные.
-- Представления для записи — одиночная таблица с отбором и
-- WITH CHECK OPTION: вставка чужой строки даёт ошибку 1369, изменение
-- чужой строки затрагивает 0 строк.
-- Особенность v_transfer_return: подтверждение возврата устанавливает
-- returned_at, и строка не должна из-за этого покидать представление —
-- поэтому отбор только по принадлежности экземпляра, а незакрытые
-- передачи выбираются при чтении условием returned_at IS NULL.
-- Скрипт выполняется повторно без ошибок: свои объекты сначала удаляются.

USE library_network;

-- Удаление своих объектов перед пересозданием
DROP FUNCTION IF EXISTS cur_lib;
DROP FUNCTION IF EXISTS cur_reader;
DROP VIEW IF EXISTS v_book_own, v_copy_own, v_book_author, v_author,
  v_reader, v_loan, v_request, v_transfer_return, v_action_log,
  v_reader_signup, v_app_user_signup, v_library, v_book_all,
  v_book_archive, v_copy_own_info, v_copy_for_issue, v_transfer_in,
  v_transfer_out, v_catalog, v_catalog_free, v_app_user_login,
  v_my_loan, v_my_notification, v_notification, v_action_log_own,
  v_my_reader, v_loan_info, v_request_info, v_app_user_reader_own;

-- Функции чтения переменных сессии (роль @lib — текущая библиотека
-- сотрудника, @reader_id — текущий читатель)
CREATE FUNCTION cur_lib() RETURNS INT DETERMINISTIC NO SQL RETURN @lib;
CREATE FUNCTION cur_reader() RETURNS INT DETERMINISTIC NO SQL
  RETURN @reader_id;

-- Представления для записи (одиночная таблица, отбор, WITH CHECK OPTION)

-- 1. Карточки книг, созданные текущей библиотекой
CREATE VIEW v_book_own AS
SELECT id, title, isbn, owner_library_id, is_archived
FROM book
WHERE owner_library_id = cur_lib()
WITH CHECK OPTION;

-- 2. Экземпляры, принадлежащие текущей библиотеке
CREATE VIEW v_copy_own AS
SELECT id, book_id, owner_library_id, inventory_number, status, is_archived
FROM copy
WHERE owner_library_id = cur_lib()
WITH CHECK OPTION;

-- 3. Связи авторов с книгами текущей библиотеки
CREATE VIEW v_book_author AS
SELECT book_id, author_id
FROM book_author
WHERE book_id IN (SELECT id FROM book WHERE owner_library_id = cur_lib())
WITH CHECK OPTION;

-- 4. Справочник авторов (общий для сети)
CREATE VIEW v_author AS
SELECT id, last_name, first_name, patronymic
FROM author;

-- 5. Читатели текущей библиотеки
CREATE VIEW v_reader AS
SELECT id, last_name, first_name, patronymic, library_id, ticket_number,
       status
FROM reader
WHERE library_id = cur_lib()
WITH CHECK OPTION;

-- 6. Выдачи читателям текущей библиотеки
CREATE VIEW v_loan AS
SELECT id, copy_id, reader_id, loan_date, due_date, return_date,
       issued_by_app_user_id
FROM loan
WHERE reader_id IN (SELECT id FROM reader WHERE library_id = cur_lib())
WITH CHECK OPTION;

-- 7. Заявки текущей библиотеки
CREATE VIEW v_request AS
SELECT id, requester_library_id, book_id, quantity, date_until, status,
       created_by_app_user_id, reviewed_by_app_user_id, created_at,
       reviewed_at
FROM request
WHERE requester_library_id = cur_lib()
WITH CHECK OPTION;

-- 8. Передачи экземпляров текущей библиотеки (подтверждение возврата).
--    Отбора по returned_at нет: закрытие передачи устанавливает дату
--    возврата, и со строгим отбором WITH CHECK OPTION отклонил бы это
--    изменение; незакрытые передачи отбираются при чтении условием
--    returned_at IS NULL.
CREATE VIEW v_transfer_return AS
SELECT id, request_id, copy_id, date_from, date_until, returned_at,
       returned_by_app_user_id
FROM transfer
WHERE copy_id IN (SELECT id FROM copy WHERE owner_library_id = cur_lib())
WITH CHECK OPTION;

-- 9. Журнал действий (приложение только записывает)
CREATE VIEW v_action_log AS
SELECT id, app_user_id, action, entity, entity_id, performed_at
FROM action_log;

-- 10. Самостоятельная запись читателя: только со статусом pending
CREATE VIEW v_reader_signup AS
SELECT id, last_name, first_name, patronymic, library_id, ticket_number,
       status
FROM reader
WHERE status = 'pending'
WITH CHECK OPTION;

-- 11. Самостоятельная регистрация пользователя: только с ролью reader
CREATE VIEW v_app_user_signup AS
SELECT id, login, password_hash, mysql_pwd_enc, role, library_id,
       reader_id, is_blocked
FROM app_user
WHERE role = 'reader'
WITH CHECK OPTION;

-- Представления только для чтения

-- 12. Все библиотеки сети
CREATE VIEW v_library AS
SELECT id, name, address, is_central
FROM library;

-- 13. Карточки книг вне архива (общий каталог)
CREATE VIEW v_book_all AS
SELECT id, title, isbn, owner_library_id, is_archived
FROM book
WHERE is_archived = 0;

-- 14. Архив карточек текущей библиотеки
CREATE VIEW v_book_archive AS
SELECT id, title, isbn, owner_library_id, is_archived
FROM book
WHERE owner_library_id = cur_lib() AND is_archived = 1;

-- 15. Свои экземпляры: название книги и открытая передача
--     (кому и до какой даты)
CREATE VIEW v_copy_own_info AS
SELECT c.id, c.book_id, c.owner_library_id, c.inventory_number, c.status,
       c.is_archived, b.title AS book_title,
       r.requester_library_id AS transferred_to_library_id,
       t.date_until AS transfer_until
FROM copy c
JOIN book b ON b.id = c.book_id
LEFT JOIN transfer t ON t.copy_id = c.id AND t.returned_at IS NULL
LEFT JOIN request r ON r.id = t.request_id
WHERE c.owner_library_id = cur_lib();

-- 16. Экземпляры, доступные текущей библиотеке для выдачи: свободный,
--     не в архиве (экземпляр и карточка), свой без открытой передачи
--     или переданный ей по открытой передаче
CREATE VIEW v_copy_for_issue AS
SELECT c.id, c.book_id, c.owner_library_id, c.inventory_number, c.status,
       c.is_archived
FROM copy c
JOIN book b ON b.id = c.book_id
WHERE c.status = 'available'
  AND c.is_archived = 0
  AND b.is_archived = 0
  AND (
    (c.owner_library_id = cur_lib()
     AND c.id NOT IN (SELECT copy_id FROM transfer WHERE returned_at IS NULL))
    OR c.id IN (SELECT t.copy_id
                FROM transfer t
                JOIN request r ON r.id = t.request_id
                WHERE t.returned_at IS NULL
                  AND r.requester_library_id = cur_lib())
  );

-- 17. Незакрытые передачи текущей библиотеке (входящие): инвентарный
--     номер и владелец экземпляра
CREATE VIEW v_transfer_in AS
SELECT t.id, t.request_id, t.copy_id, t.date_from, t.date_until,
       t.returned_at, t.returned_by_app_user_id, b.title AS book_title,
       c.inventory_number, c.owner_library_id
FROM transfer t
JOIN request r ON r.id = t.request_id
JOIN copy c ON c.id = t.copy_id
JOIN book b ON b.id = c.book_id
WHERE t.returned_at IS NULL
  AND r.requester_library_id = cur_lib();

-- 18. Все передачи экземпляров текущей библиотеки (исходящие):
--     инвентарный номер экземпляра
CREATE VIEW v_transfer_out AS
SELECT t.id, t.request_id, t.copy_id, b.title AS book_title,
       r.requester_library_id AS transferred_to_library_id,
       t.date_from, t.date_until, t.returned_at, t.returned_by_app_user_id,
       c.inventory_number
FROM transfer t
JOIN copy c ON c.id = t.copy_id
JOIN book b ON b.id = c.book_id
JOIN request r ON r.id = t.request_id
WHERE c.owner_library_id = cur_lib();

-- 19. Каталог «Автор → Название»: строка на пару «автор — книга»,
--     книги без автора в конце; архивные карточки не показываются
--     (b.is_archived = 0, как в v_book_all и v_catalog_free)
CREATE VIEW v_catalog AS
SELECT a.id AS author_id, a.last_name AS author_last_name,
       a.first_name AS author_first_name, a.patronymic AS author_patronymic,
       b.id AS book_id, b.title AS book_title
FROM book b
LEFT JOIN book_author ba ON ba.book_id = b.id
LEFT JOIN author a ON a.id = ba.author_id
WHERE b.is_archived = 0
ORDER BY a.id IS NULL, a.last_name, a.first_name, a.patronymic, b.title;

-- 20. Свободные экземпляры по библиотекам выдачи: владелец, а при
--     открытой передаче — библиотека из заявки; нулевых строк нет
CREATE VIEW v_catalog_free AS
SELECT c.book_id,
       COALESCE(r.requester_library_id, c.owner_library_id) AS library_id,
       COUNT(*) AS free_count
FROM copy c
JOIN book b ON b.id = c.book_id
LEFT JOIN transfer t ON t.copy_id = c.id AND t.returned_at IS NULL
LEFT JOIN request r ON r.id = t.request_id
WHERE c.status = 'available'
  AND c.is_archived = 0
  AND b.is_archived = 0
GROUP BY c.book_id, COALESCE(r.requester_library_id, c.owner_library_id);

-- 21. Строки пользователей для проверки входа; библиотека сотрудника,
--     а у читателя — библиотека его читательского билета
CREATE VIEW v_app_user_login AS
SELECT u.id, u.login, u.password_hash, u.mysql_pwd_enc, u.role,
       COALESCE(u.library_id, rd.library_id) AS library_id,
       u.reader_id, u.is_blocked
FROM app_user u
LEFT JOIN reader rd ON rd.id = u.reader_id;

-- 22. Выдачи текущего читателя с инвентарным номером и названием книги
CREATE VIEW v_my_loan AS
SELECT l.id, l.copy_id, l.loan_date, l.due_date, l.return_date,
       c.inventory_number, b.id AS book_id, b.title AS book_title
FROM loan l
JOIN copy c ON c.id = l.copy_id
JOIN book b ON b.id = c.book_id
WHERE l.reader_id = cur_reader();

-- 23. Уведомления текущего читателя (отметка о прочтении)
CREATE VIEW v_my_notification AS
SELECT id, loan_id, type, due_date, created_on, message, is_read
FROM notification
WHERE loan_id IN (SELECT id FROM loan WHERE reader_id = cur_reader())
WITH CHECK OPTION;

-- 24. Уведомления читателей текущей библиотеки: с именем читателя
CREATE VIEW v_notification AS
SELECT n.id, n.loan_id, n.type, n.due_date, n.created_on, n.message,
       n.is_read, b.title AS book_title,
       CONCAT_WS(' ', rd.last_name, rd.first_name, rd.patronymic) AS reader_name
FROM notification n
JOIN loan l ON l.id = n.loan_id
JOIN reader rd ON rd.id = l.reader_id
JOIN copy c ON c.id = l.copy_id
JOIN book b ON b.id = c.book_id
WHERE rd.library_id = cur_lib();

-- 25. Журнал действий сотрудников текущей библиотеки: с логином сотрудника
CREATE VIEW v_action_log_own AS
SELECT al.id, al.app_user_id, u.login, al.action, al.entity, al.entity_id,
       al.performed_at
FROM action_log al
JOIN app_user u ON u.id = al.app_user_id
WHERE u.library_id = cur_lib();

-- 26. Читательский билет текущего читателя
CREATE VIEW v_my_reader AS
SELECT id, last_name, first_name, patronymic, library_id, ticket_number, status
FROM reader
WHERE id = cur_reader();

-- 27. Выдачи читателей текущей библиотеки: читатель, экземпляр, книга
CREATE VIEW v_loan_info AS
SELECT l.id, l.copy_id, l.reader_id, l.loan_date, l.due_date, l.return_date,
       l.issued_by_app_user_id,
       CONCAT_WS(' ', rd.last_name, rd.first_name, rd.patronymic) AS reader_name,
       rd.ticket_number, c.inventory_number, b.title AS book_title
FROM loan l
JOIN reader rd ON rd.id = l.reader_id
JOIN copy c ON c.id = l.copy_id
JOIN book b ON b.id = c.book_id
WHERE rd.library_id = cur_lib();

-- 28. Заявки текущей библиотеки с книгой и счётчиками передач
CREATE VIEW v_request_info AS
SELECT r.id, r.book_id, b.title AS book_title, r.quantity, r.date_until,
       r.status, r.created_at, r.reviewed_at,
       (SELECT COUNT(*) FROM transfer t WHERE t.request_id = r.id) AS transfer_count,
       (SELECT COUNT(*) FROM transfer t
        WHERE t.request_id = r.id AND t.returned_at IS NOT NULL) AS returned_count
FROM request r
JOIN book b ON b.id = r.book_id
WHERE r.requester_library_id = cur_lib();

-- 29. Учётные записи читателей текущей библиотеки (создание, смена пароля,
--     блокировка). Представление для записи: одиночная таблица с отбором
--     и WITH CHECK OPTION.
CREATE VIEW v_app_user_reader_own AS
SELECT id, login, password_hash, mysql_pwd_enc, role, library_id, reader_id,
       is_blocked
FROM app_user
WHERE role = 'reader'
  AND reader_id IN (SELECT id FROM reader WHERE library_id = cur_lib())
WITH CHECK OPTION;
