-- Автор: Кошелева Екатерина
-- Задача 2. Тестовые данные базы library_network.
-- Скрипт начинается с очистки всех таблиц и выполняется повторно без ошибок.
-- Он верен и без триггеров, и с ними (задачи 5-6): экземпляры вставляются
-- со статусом available (кроме утраченного), закрытая выдача вставляется
-- открытой и затем получает return_date; статус on_loan задаёт отдельный
-- UPDATE, который без триггеров переводит экземпляры, а с триггерами не
-- находит строк — экземпляры уже переведены при вставке выдач.

USE library_network;

-- Очистка всех таблиц (TRUNCATE сбрасывает AUTO_INCREMENT)
SET FOREIGN_KEY_CHECKS = 0;
TRUNCATE TABLE action_log;
TRUNCATE TABLE transfer;
TRUNCATE TABLE request;
TRUNCATE TABLE notification_run;
TRUNCATE TABLE notification;
TRUNCATE TABLE loan;
TRUNCATE TABLE app_user;
TRUNCATE TABLE reader;
TRUNCATE TABLE copy;
TRUNCATE TABLE book_author;
TRUNCATE TABLE book;
TRUNCATE TABLE author;
TRUNCATE TABLE library;
SET FOREIGN_KEY_CHECKS = 1;

-- Библиотеки сети
INSERT INTO library (id, name, is_central) VALUES
  (1, 'Центральный фонд', 1),
  (2, 'Школьная библиотека № 1', 0),
  (3, 'Школьная библиотека № 2', 0);

-- Авторы
INSERT INTO author (id, last_name, first_name, patronymic) VALUES
  (1, 'Пушкин', 'Александр', 'Сергеевич'),
  (2, 'Гоголь', 'Николай', 'Васильевич'),
  (3, 'Тургенев', 'Иван', 'Сергеевич'),
  (4, 'Толстой', 'Лев', 'Николаевич'),
  (5, 'Достоевский', 'Фёдор', 'Михайлович');

-- Карточки книг; ISBN по порядку 9785170000001 ... 9785170000007
INSERT INTO book (id, title, isbn, owner_library_id) VALUES
  (1, 'Евгений Онегин', '9785170000001', 1),
  (2, 'Ревизор', '9785170000002', 2),
  (3, 'Отцы и дети', '9785170000003', 1),
  (4, 'Война и мир', '9785170000004', 3),
  (5, 'Преступление и наказание', '9785170000005', 2),
  (6, 'Капитанская дочка', '9785170000006', 1),
  (7, 'Словарь иностранных слов', '9785170000007', 3);

-- Связи «книга — автор»; книга 7 (словарь) без автора
INSERT INTO book_author (book_id, author_id) VALUES
  (1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 1);

-- Экземпляры; все доступны, кроме утраченного 7
INSERT INTO copy (id, book_id, owner_library_id, inventory_number, status) VALUES
  (1, 1, 1, 'ЦФ-1', 'available'),
  (2, 1, 2, 'Ш1-1', 'available'),
  (3, 1, 3, 'Ш2-1', 'available'),
  (4, 2, 1, 'ЦФ-2', 'available'),
  (5, 2, 2, 'Ш1-2', 'available'),
  (6, 3, 1, 'ЦФ-3', 'available'),
  (7, 4, 3, 'Ш2-2', 'lost'),
  (8, 5, 2, 'Ш1-3', 'available'),
  (9, 3, 1, 'ЦФ-4', 'available'),
  (10, 5, 1, 'ЦФ-5', 'available');

-- Читатели; билет читателя 2 ещё не присвоен
INSERT INTO reader (id, last_name, first_name, library_id, ticket_number,
                    status) VALUES
  (1, 'Иванов', 'Иван', 2, 'Б-0001', 'active'),
  (2, 'Петров', 'Пётр', 2, NULL, 'pending'),
  (3, 'Сидоров', 'Сидор', 3, 'Б-0003', 'active'),
  (4, 'Смирнова', 'Анна', 1, 'Б-0004', 'active');

-- Пользователи приложения; у сотрудников mysql_pwd_enc = X'00'
INSERT INTO app_user (id, login, password_hash, mysql_pwd_enc, role,
                      library_id, reader_id) VALUES
  (1, 'librarian2', 'not-a-real-hash', X'00', 'librarian', 2, NULL),
  (2, 'admin', 'not-a-real-hash', X'00', 'main_admin', NULL, NULL),
  (3, 'librarian1', 'not-a-real-hash', X'00', 'librarian', 1, NULL),
  (4, 'librarian3', 'not-a-real-hash', X'00', 'librarian', 3, NULL),
  (5, 'reader1', 'not-a-real-hash', NULL, 'reader', NULL, 1),
  (6, 'reader2', 'not-a-real-hash', NULL, 'reader', NULL, 2),
  (7, 'reader3', 'not-a-real-hash', NULL, 'reader', NULL, 3),
  (8, 'reader4', 'not-a-real-hash', NULL, 'reader', NULL, 4);

-- Одобренная заявка библиотеки 3 на книгу 2
INSERT INTO request (id, requester_library_id, book_id, quantity, date_until,
                     status, created_by_app_user_id, reviewed_by_app_user_id,
                     created_at, reviewed_at) VALUES
  (1, 3, 2, 1, '2027-02-01', 'approved', 4, 2, '2026-11-20', '2026-11-21');

-- Открытая передача экземпляра 4 по заявке 1
INSERT INTO transfer (id, request_id, copy_id, date_from, date_until) VALUES
  (1, 1, 4, '2026-12-01', '2027-02-01');

-- Выдачи; закрытая выдача 4 вставляется открытой
INSERT INTO loan (id, copy_id, reader_id, loan_date, due_date) VALUES
  (1, 5, 1, '2026-12-20', '2027-01-15'),
  (2, 8, 1, '2026-12-27', '2027-01-10'),
  (3, 6, 4, '2026-12-30', '2027-01-14'),
  (4, 3, 3, '2026-12-01', '2026-12-21'),
  (5, 1, 4, '2026-12-20', '2027-01-05');

-- Закрытая выдача 4 получает дату возврата
UPDATE loan SET return_date = '2026-12-20' WHERE id = 4;

-- Экземпляры с открытыми выдачами переходят в on_loan
UPDATE copy SET status = 'on_loan'
  WHERE id IN (1, 5, 6, 8) AND status = 'available';
