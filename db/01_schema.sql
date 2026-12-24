-- Автор: Кошелева Екатерина
-- Задача 1. База library_network и 13 таблиц с ограничениями.
-- Кодировка utf8mb4, сравнение utf8mb4_0900_ai_ci, все таблицы InnoDB.
-- Скрипт можно выполнять повторно: существующие объекты не пересоздаются.

CREATE DATABASE IF NOT EXISTS library_network
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE library_network;

-- 1. Библиотеки сети
CREATE TABLE IF NOT EXISTS library (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(150) NOT NULL,
  address VARCHAR(255),
  is_central TINYINT(1) NOT NULL DEFAULT 0
) ENGINE = InnoDB;

-- 2. Авторы (общий справочник сети)
CREATE TABLE IF NOT EXISTS author (
  id INT AUTO_INCREMENT PRIMARY KEY,
  last_name VARCHAR(100) NOT NULL,
  first_name VARCHAR(100) NOT NULL,
  patronymic VARCHAR(100)
) ENGINE = InnoDB;

-- 3. Карточки книг; владелец карточки — создавшая её библиотека
CREATE TABLE IF NOT EXISTS book (
  id INT AUTO_INCREMENT PRIMARY KEY,
  title VARCHAR(255) NOT NULL,
  isbn CHAR(13) NOT NULL,
  owner_library_id INT NOT NULL,
  is_archived TINYINT(1) NOT NULL DEFAULT 0,
  CONSTRAINT uq_book_isbn UNIQUE (isbn),
  CONSTRAINT ck_book_isbn CHECK (isbn REGEXP '^[0-9]{13}$'),
  CONSTRAINT fk_book_library FOREIGN KEY (owner_library_id)
    REFERENCES library (id),
  INDEX idx_book_owner_library (owner_library_id)
) ENGINE = InnoDB;

-- 4. Связь «книга — автор» (многие ко многим)
CREATE TABLE IF NOT EXISTS book_author (
  book_id INT NOT NULL,
  author_id INT NOT NULL,
  PRIMARY KEY (book_id, author_id),
  CONSTRAINT fk_book_author_book FOREIGN KEY (book_id)
    REFERENCES book (id),
  CONSTRAINT fk_book_author_author FOREIGN KEY (author_id)
    REFERENCES author (id),
  INDEX idx_book_author_author (author_id)
) ENGINE = InnoDB;

-- 5. Физические экземпляры; статус меняют только триггеры выдачи и возврата
CREATE TABLE IF NOT EXISTS copy (
  id INT AUTO_INCREMENT PRIMARY KEY,
  book_id INT NOT NULL,
  owner_library_id INT NOT NULL,
  inventory_number VARCHAR(40) NOT NULL,
  status ENUM('available','on_loan','lost') NOT NULL DEFAULT 'available',
  is_archived TINYINT(1) NOT NULL DEFAULT 0,
  CONSTRAINT uq_copy_inventory UNIQUE (inventory_number),
  CONSTRAINT ck_copy_archived
    CHECK (is_archived = 0 OR status <> 'on_loan'),
  CONSTRAINT fk_copy_book FOREIGN KEY (book_id) REFERENCES book (id),
  CONSTRAINT fk_copy_library FOREIGN KEY (owner_library_id)
    REFERENCES library (id),
  INDEX idx_copy_book (book_id),
  INDEX idx_copy_owner_library (owner_library_id)
) ENGINE = InnoDB;

-- 6. Читатели; билет присваивает библиотекарь при активации
CREATE TABLE IF NOT EXISTS reader (
  id INT AUTO_INCREMENT PRIMARY KEY,
  last_name VARCHAR(100) NOT NULL,
  first_name VARCHAR(100) NOT NULL,
  patronymic VARCHAR(100),
  library_id INT NOT NULL,
  ticket_number VARCHAR(30),
  status ENUM('pending','active','rejected','blocked')
    NOT NULL DEFAULT 'pending',
  CONSTRAINT uq_reader_ticket UNIQUE (ticket_number),
  CONSTRAINT fk_reader_library FOREIGN KEY (library_id)
    REFERENCES library (id),
  INDEX idx_reader_library (library_id)
) ENGINE = InnoDB;

-- 7. Пользователи приложения; пароль учётной записи MySQL — зашифрованный
CREATE TABLE IF NOT EXISTS app_user (
  id INT AUTO_INCREMENT PRIMARY KEY,
  login VARCHAR(50) NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  mysql_pwd_enc VARBINARY(255),
  role ENUM('reader','librarian','main_admin') NOT NULL,
  library_id INT,
  reader_id INT,
  is_blocked TINYINT(1) NOT NULL DEFAULT 0,
  CONSTRAINT uq_app_user_login UNIQUE (login),
  CONSTRAINT uq_app_user_reader UNIQUE (reader_id),
  CONSTRAINT ck_app_user_hash CHECK (password_hash <> ''),
  CONSTRAINT ck_app_user_role CHECK (
    (role = 'reader' AND reader_id IS NOT NULL AND library_id IS NULL) OR
    (role = 'librarian' AND library_id IS NOT NULL AND reader_id IS NULL) OR
    (role = 'main_admin' AND library_id IS NULL AND reader_id IS NULL)
  ),
  CONSTRAINT ck_app_user_mysql_pwd CHECK (
    (role = 'reader' AND mysql_pwd_enc IS NULL) OR
    (role IN ('librarian','main_admin') AND mysql_pwd_enc IS NOT NULL)
  ),
  CONSTRAINT fk_app_user_library FOREIGN KEY (library_id)
    REFERENCES library (id),
  CONSTRAINT fk_app_user_reader FOREIGN KEY (reader_id)
    REFERENCES reader (id),
  INDEX idx_app_user_library (library_id)
) ENGINE = InnoDB;

-- 8. Выдачи книг читателям
CREATE TABLE IF NOT EXISTS loan (
  id INT AUTO_INCREMENT PRIMARY KEY,
  copy_id INT NOT NULL,
  reader_id INT NOT NULL,
  loan_date DATE NOT NULL,
  due_date DATE NOT NULL,
  return_date DATE,
  issued_by_app_user_id INT,
  CONSTRAINT ck_loan_dates CHECK (due_date >= loan_date),
  CONSTRAINT ck_loan_return
    CHECK (return_date IS NULL OR return_date >= loan_date),
  CONSTRAINT fk_loan_copy FOREIGN KEY (copy_id) REFERENCES copy (id),
  CONSTRAINT fk_loan_reader FOREIGN KEY (reader_id) REFERENCES reader (id),
  CONSTRAINT fk_loan_issued_by FOREIGN KEY (issued_by_app_user_id)
    REFERENCES app_user (id),
  INDEX idx_loan_copy (copy_id),
  INDEX idx_loan_reader (reader_id),
  INDEX idx_loan_issued_by (issued_by_app_user_id)
) ENGINE = InnoDB;

-- 9. Уведомления о сроках возврата; читатель берётся из выдачи
CREATE TABLE IF NOT EXISTS notification (
  id INT AUTO_INCREMENT PRIMARY KEY,
  loan_id INT NOT NULL,
  type ENUM('due_soon','due_today') NOT NULL,
  due_date DATE NOT NULL,
  created_on DATE NOT NULL,
  message VARCHAR(255) NOT NULL,
  is_read TINYINT(1) NOT NULL DEFAULT 0,
  CONSTRAINT uq_notification UNIQUE (loan_id, type, due_date),
  CONSTRAINT fk_notification_loan FOREIGN KEY (loan_id)
    REFERENCES loan (id)
) ENGINE = InnoDB;

-- 10. Журнал суточных запусков обработки уведомлений
CREATE TABLE IF NOT EXISTS notification_run (
  id INT AUTO_INCREMENT PRIMARY KEY,
  ran_at DATE NOT NULL,
  CONSTRAINT uq_notification_run UNIQUE (ran_at)
) ENGINE = InnoDB;

-- 11. Заявки библиотек на передачу литературы
CREATE TABLE IF NOT EXISTS request (
  id INT AUTO_INCREMENT PRIMARY KEY,
  requester_library_id INT NOT NULL,
  book_id INT NOT NULL,
  quantity INT NOT NULL,
  date_until DATE NOT NULL,
  status ENUM('pending','approved','rejected') NOT NULL DEFAULT 'pending',
  created_by_app_user_id INT NOT NULL,
  reviewed_by_app_user_id INT,
  created_at DATE NOT NULL,
  reviewed_at DATE,
  CONSTRAINT ck_request_quantity CHECK (quantity > 0),
  CONSTRAINT ck_request_until CHECK (date_until > created_at),
  CONSTRAINT fk_request_library FOREIGN KEY (requester_library_id)
    REFERENCES library (id),
  CONSTRAINT fk_request_book FOREIGN KEY (book_id) REFERENCES book (id),
  CONSTRAINT fk_request_created_by FOREIGN KEY (created_by_app_user_id)
    REFERENCES app_user (id),
  CONSTRAINT fk_request_reviewed_by FOREIGN KEY (reviewed_by_app_user_id)
    REFERENCES app_user (id),
  INDEX idx_request_requester_library (requester_library_id),
  INDEX idx_request_book (book_id),
  INDEX idx_request_created_by (created_by_app_user_id),
  INDEX idx_request_reviewed_by (reviewed_by_app_user_id)
) ENGINE = InnoDB;

-- 12. Передачи экземпляров по заявкам; открытая передача — без returned_at.
-- open_copy_id не даёт двух открытых передач одного экземпляра.
CREATE TABLE IF NOT EXISTS transfer (
  id INT AUTO_INCREMENT PRIMARY KEY,
  request_id INT NOT NULL,
  copy_id INT NOT NULL,
  date_from DATE NOT NULL,
  date_until DATE NOT NULL,
  returned_at DATE,
  returned_by_app_user_id INT,
  open_copy_id INT GENERATED ALWAYS AS
    (IF(returned_at IS NULL, copy_id, NULL)) STORED,
  CONSTRAINT uq_transfer_open_copy UNIQUE (open_copy_id),
  CONSTRAINT uq_transfer_request_copy UNIQUE (request_id, copy_id),
  CONSTRAINT ck_transfer_dates CHECK (date_until >= date_from),
  CONSTRAINT fk_transfer_request FOREIGN KEY (request_id)
    REFERENCES request (id),
  CONSTRAINT fk_transfer_copy FOREIGN KEY (copy_id) REFERENCES copy (id),
  CONSTRAINT fk_transfer_returned_by FOREIGN KEY (returned_by_app_user_id)
    REFERENCES app_user (id),
  INDEX idx_transfer_copy (copy_id),
  INDEX idx_transfer_returned_by (returned_by_app_user_id)
) ENGINE = InnoDB;

-- 13. Журнал действий пользователей приложения
CREATE TABLE IF NOT EXISTS action_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  app_user_id INT NOT NULL,
  action VARCHAR(50) NOT NULL,
  entity VARCHAR(50) NOT NULL,
  entity_id INT,
  performed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_action_log_app_user FOREIGN KEY (app_user_id)
    REFERENCES app_user (id),
  INDEX idx_action_log_app_user (app_user_id)
) ENGINE = InnoDB;
