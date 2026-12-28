-- Автор: Кошелева Екатерина
-- Задача 4. Роли и права доступа базы library_network.
-- r_main_admin — вся база, работает с таблицами напрямую;
-- r_librarian — представления и функции, таблицы закрыты;
-- r_reader — представления и функции, таблицы закрыты.
-- Роль не включается сама: приложение активирует её командой
-- SET ROLE в каждом подключении (USE — только после SET ROLE).
-- Право USAGE ON library_network.* оставлено по букве плана. Наблюдение
-- на этом сервере: доступ ролям открывают гранты на представления
-- и функции, фактическое исправление ошибки 1044 — активация роли
-- (SET ROLE); USAGE на уровне базы в MySQL 8.4 не отражается
-- в SHOW GRANTS, поэтому его изолированный вклад не проверялся.
-- Скрипт выполняется повторно без ошибок: DROP ROLE работает, даже если
-- роль выдана учётной записи (проверено 24.12.2026), отзыв не нужен.

DROP ROLE IF EXISTS r_main_admin, r_librarian, r_reader;

CREATE ROLE r_main_admin, r_librarian, r_reader;

-- Главный администратор: вся база, @lib не использует
GRANT ALL ON library_network.* TO r_main_admin;

-- Библиотекарь: доступ к базе и функции чтения переменной сессии
GRANT USAGE ON library_network.* TO r_librarian;
GRANT EXECUTE ON FUNCTION library_network.cur_lib TO r_librarian;
GRANT EXECUTE ON FUNCTION library_network.cur_reader TO r_librarian;

-- Представления для записи (db/03_views.sql)
GRANT SELECT, INSERT, UPDATE, DELETE ON library_network.v_book_own TO r_librarian;
GRANT SELECT, INSERT, UPDATE, DELETE ON library_network.v_copy_own TO r_librarian;
GRANT SELECT, INSERT, DELETE ON library_network.v_book_author TO r_librarian;
GRANT SELECT, INSERT ON library_network.v_author TO r_librarian;
GRANT SELECT, INSERT, UPDATE ON library_network.v_reader TO r_librarian;
GRANT SELECT, INSERT, UPDATE ON library_network.v_loan TO r_librarian;
GRANT SELECT, INSERT ON library_network.v_request TO r_librarian;
GRANT SELECT, UPDATE ON library_network.v_transfer_return TO r_librarian;
GRANT INSERT ON library_network.v_action_log TO r_librarian;
GRANT SELECT, INSERT, UPDATE ON library_network.v_app_user_reader_own TO r_librarian;

-- Представления только для чтения
GRANT SELECT ON library_network.v_library TO r_librarian;
GRANT SELECT ON library_network.v_book_all TO r_librarian;
GRANT SELECT ON library_network.v_book_archive TO r_librarian;
GRANT SELECT ON library_network.v_copy_own_info TO r_librarian;
GRANT SELECT ON library_network.v_copy_for_issue TO r_librarian;
GRANT SELECT ON library_network.v_transfer_in TO r_librarian;
GRANT SELECT ON library_network.v_transfer_out TO r_librarian;
GRANT SELECT ON library_network.v_catalog TO r_librarian;
GRANT SELECT ON library_network.v_catalog_free TO r_librarian;
GRANT SELECT ON library_network.v_notification TO r_librarian;
GRANT SELECT ON library_network.v_action_log_own TO r_librarian;
GRANT SELECT ON library_network.v_loan_info TO r_librarian;
GRANT SELECT ON library_network.v_request_info TO r_librarian;

-- Читатель: доступ к базе и функции чтения переменной сессии
GRANT USAGE ON library_network.* TO r_reader;
GRANT EXECUTE ON FUNCTION library_network.cur_lib TO r_reader;
GRANT EXECUTE ON FUNCTION library_network.cur_reader TO r_reader;

-- Самостоятельная регистрация (только pending-читатели и пользователи-
-- читатели) и личный кабинет
GRANT INSERT ON library_network.v_reader_signup TO r_reader;
GRANT INSERT ON library_network.v_app_user_signup TO r_reader;
GRANT SELECT, UPDATE ON library_network.v_my_notification TO r_reader;
GRANT SELECT ON library_network.v_my_loan TO r_reader;
GRANT SELECT ON library_network.v_my_reader TO r_reader;

-- Общий каталог и проверка входа
GRANT SELECT ON library_network.v_library TO r_reader;
GRANT SELECT ON library_network.v_book_all TO r_reader;
GRANT SELECT ON library_network.v_catalog TO r_reader;
GRANT SELECT ON library_network.v_catalog_free TO r_reader;
GRANT SELECT ON library_network.v_app_user_login TO r_reader;
