# Автор: Кошелева Екатерина
# Проверки общего каталога (задача 5 плана): анонимный доступ,
# группировка по авторам, поиск по названию, автору и ISBN,
# свободные экземпляры по библиотекам.

from __future__ import annotations

from werkzeug.test import TestResponse

import dblib
import weblib

SQL_ARCHIVE_BOOK = "UPDATE book SET is_archived = 1 WHERE id = 2"
# Сид-передача экземпляра 4 (книга 2) открыта: с открытой передачей
# карточку архивировать нельзя (B4 внешнего ревью) — для проверки каталога
# передача закрывается заранее, каталогу она безразлична.
SQL_CLOSE_SEED_TRANSFER = "UPDATE transfer SET returned_at = CURDATE() WHERE id = 1"

# Сообщения интерфейса, которые проверяет задача 5.
TEXT_NO_AUTHOR = 'Без автора'
TEXT_ISBN_INVALID = 'ISBN должен содержать 13 знаков'
TEXT_NOT_FOUND = 'Ничего не найдено'
TEXT_NO_FREE = 'Нет свободных экземпляров'


def _has_text(response: TestResponse, text: str) -> bool:
    """Русский текст присутствует в ответе."""
    return text.encode('utf-8') in response.data


def _pos(response: TestResponse, text: str) -> int:
    """Позиция первого вхождения текста в ответ (-1 — текста нет)."""
    return response.data.find(text.encode('utf-8'))


def _book_row(response: TestResponse, title: str) -> bytes | None:
    """Строка таблицы каталога с книгой title (или None, если её нет)."""
    marker = title.encode('utf-8')
    for chunk in response.data.split(b'</tr>'):
        if marker in chunk:
            return chunk
    return None


def run(ctx: dict) -> None:
    """Прогон проверок общего каталога (аноним, без входа)."""
    app = weblib.make_app(ctx)
    client = weblib.client(app)

    # 1. Аноним, GET /catalog — 200; карточки всех авторов и словарь
    #    без автора под заголовком «Без автора».
    response = client.get('/catalog')
    dblib.check('каталог: аноним получает страницу с кодом 200',
                response.status_code == 200,
                f'код {response.status_code}')
    dblib.check('каталог: книги всех авторов на странице',
                _has_text(response, 'Евгений Онегин')
                and _has_text(response, 'Капитанская дочка')
                and _has_text(response, 'Ревизор')
                and _has_text(response, 'Словарь иностранных слов'),
                'не все названия найдены')
    dblib.check('каталог: форма поиска с полями q и isbn',
                b'name="q"' in response.data
                and b'name="isbn"' in response.data,
                'поля формы не найдены')
    dblib.check('каталог: заголовок таблицы «Название | ISBN | Свободные»',
                _has_text(response, 'Название')
                and _has_text(response, 'ISBN')
                and _has_text(response, 'Свободные экземпляры'),
                'заголовки таблицы не найдены')
    dblib.check('каталог: словарь стоит после заголовка «Без автора»',
                0 < _pos(response, TEXT_NO_AUTHOR)
                < _pos(response, 'Словарь иностранных слов'),
                'порядок заголовка и книги неверен')

    # 2. Порядок: авторы по алфавиту, «Без автора» последним;
    #    внутри Пушкина «Евгений Онегин» раньше «Капитанской дочки».
    dblib.check(
        'каталог: Гоголь раньше Достоевского, тот раньше Пушкина, '
        '«Без автора» в конце',
        _pos(response, 'Гоголь') < _pos(response, 'Достоевский')
        < _pos(response, 'Пушкин')
        < _pos(response, 'Отцы и дети')
        < _pos(response, TEXT_NO_AUTHOR),
        'порядок авторов неверен')
    dblib.check('каталог: «Евгений Онегин» раньше «Капитанской дочки»',
                _pos(response, 'Евгений Онегин')
                < _pos(response, 'Капитанская дочка'),
                'порядок книг внутри автора неверен')

    # 3. Поиск по началу фамилии автора, регистр не важен.
    response = client.get('/catalog', query_string={'q': 'пуш'})
    dblib.check('поиск «пуш»: обе книги Пушкина, «Ревизора» нет',
                _has_text(response, 'Евгений Онегин')
                and _has_text(response, 'Капитанская дочка')
                and not _has_text(response, 'Ревизор'),
                'состав найденного неверен')

    # 4. Поиск по части названия.
    response = client.get('/catalog', query_string={'q': 'онег'})
    dblib.check('поиск «онег»: только «Евгений Онегин»',
                _has_text(response, 'Евгений Онегин')
                and not _has_text(response, 'Капитанская дочка'),
                'состав найденного неверен')

    # 5. Поиск по ISBN с дефисами.
    response = client.get('/catalog', query_string={'isbn': '978-5170-000001'})
    dblib.check('ISBN «978-5170-000001»: только «Евгений Онегин»',
                _has_text(response, 'Евгений Онегин')
                and not _has_text(response, 'Капитанская дочка')
                and not _has_text(response, 'Ревизор')
                and not _has_text(response, 'Война и мир'),
                'состав найденного неверен')

    # 6. Короткий ISBN — сообщение о числе знаков.
    response = client.get('/catalog', query_string={'isbn': '123'})
    dblib.check('ISBN «123»: сообщение «ISBN должен содержать 13 знаков»',
                _has_text(response, TEXT_ISBN_INVALID),
                'сообщение отсутствует')

    # 7. Свободные экземпляры в строке своей книги.
    response = client.get('/catalog')
    row = _book_row(response, 'Евгений Онегин')
    dblib.check('«Евгений Онегин»: школьные библиотеки № 1 и № 2, '
                'не центральный фонд',
                row is not None
                and 'Школьная библиотека № 1'.encode('utf-8') in row
                and 'Школьная библиотека № 2'.encode('utf-8') in row
                and 'Центральный фонд'.encode('utf-8') not in row,
                'строка книги неверна' if row is not None else 'строка не найдена')
    row = _book_row(response, 'Ревизор')
    dblib.check('«Ревизор»: только школьная библиотека № 2',
                row is not None
                and 'Школьная библиотека № 2'.encode('utf-8') in row
                and 'Школьная библиотека № 1'.encode('utf-8') not in row
                and 'Центральный фонд'.encode('utf-8') not in row,
                'строка книги неверна' if row is not None else 'строка не найдена')
    row = _book_row(response, 'Война и мир')
    dblib.check('«Война и мир»: «Нет свободных экземпляров»',
                row is not None
                and TEXT_NO_FREE.encode('utf-8') in row,
                'строка книги неверна' if row is not None else 'строка не найдена')

    # 8. Архив карточки убирает книгу из каталога.
    weblib.root_exec(SQL_CLOSE_SEED_TRANSFER)
    weblib.root_exec(SQL_ARCHIVE_BOOK)
    response = client.get('/catalog')
    dblib.check('архив карточки 2: «Ревизор» исчез из каталога',
                not _has_text(response, 'Ревизор'),
                '«Ревизор» всё ещё показывается')

    # 9. Поиск без совпадений.
    response = client.get('/catalog', query_string={'q': 'ящик'})
    dblib.check('поиск «ящик»: «Ничего не найдено»',
                _has_text(response, TEXT_NOT_FOUND),
                'сообщение отсутствует')

    # 10. Корень сайта переводит в каталог.
    response = client.get('/')
    dblib.check('корень «/»: перенаправление на /catalog',
                response.status_code == 302
                and response.headers.get('Location', '').endswith('/catalog'),
                f'код {response.status_code}, '
                f'адрес {response.headers.get("Location", "")}')
