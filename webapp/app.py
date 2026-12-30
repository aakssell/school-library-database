# Автор: Кошелева Екатерина
"""Сборка приложения Flask: настройки, CSRF, вход, загрузка пользователя,
закрытие подключений, фильтр дат, страницы ошибок."""

from __future__ import annotations

from collections.abc import Callable

from flask import Flask, Response, current_app, g, render_template

from webapp.auth import bp as auth_bp, current_user, load_user
from webapp.blueprints.admin import bp as admin_bp
from webapp.blueprints.librarian import bp as librarian_bp
from webapp.blueprints.public import bp as public_bp
from webapp.blueprints.reader import bp as reader_bp
from webapp.security import init_csrf
from webapp.settings import Settings, load_settings

# Русские заголовки и тексты страниц ошибок (код — заголовок, текст).
_ERROR_PAGES = {
    400: ('Неверный запрос',
          'Запрос не проходит проверку защиты. Вернитесь на форму и повторите.'),
    403: ('Доступ запрещён',
          'У вашей учётной записи нет прав на эту страницу.'),
    404: ('Страница не найдена',
          'Такой страницы не существует.'),
    413: ('Слишком большие данные',
          'Отправленный запрос превышает допустимый размер.'),
    429: ('Слишком много попыток',
          'Превышен предел попыток. Повторите через несколько минут.'),
}

# Текст страницы неперехваченного исключения (500).
_ERROR_500_TITLE = 'Внутренняя ошибка сервера'
_ERROR_500_TEXT = ('Произошла непредвиденная ошибка. '
                   'Пожалуйста, попробуйте позже.')


def create_app(settings: Settings | None = None,
               testing: bool = False) -> Flask:
    """Собрать приложение: настройки, CSRF, вход, закрытие подключений."""
    if settings is None:
        settings = load_settings()
    app = Flask(__name__)
    app.config['SETTINGS'] = settings
    app.config['SECRET_KEY'] = settings.secret_key
    app.config['TESTING'] = testing
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    # Флаг Secure включается настройкой (только для HTTPS-развёртывания):
    # на локальном http он сделал бы cookie невидимой для браузера.
    app.config['SESSION_COOKIE_SECURE'] = settings.session_cookie_secure
    app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024  # 2 МБ, формы меньше

    @app.after_request
    def _security_headers(response) -> Response:
        """Заголовки безопасности (R2 внешнего ревью): запрет врезки
        в чужой фрейм, запрет угадывания типа, источник перехода
        и строгий CSP — таблицы стилей и картинок только свои."""
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = "default-src 'self'"
        return response

    # Проверка CSRF выполняется первой: до загрузки пользователя и базы.
    init_csrf(app)
    app.register_blueprint(auth_bp)
    app.register_blueprint(public_bp)
    app.register_blueprint(reader_bp)
    app.register_blueprint(librarian_bp)
    app.register_blueprint(admin_bp)
    app.before_request(load_user)
    app.jinja_env.globals['current_user'] = current_user

    @app.teardown_request
    def _close_connections(error: BaseException | None) -> None:
        """Закрыть подключения запроса (g.db — сотрудника, g.shared — общее)."""
        for name in ('db', 'shared'):
            conn = g.pop(name, None)
            if conn is not None:
                conn.close()

    for code, (title, text) in _ERROR_PAGES.items():
        app.register_error_handler(code, _error_page(code, title, text))
    app.register_error_handler(500, _internal_error_page)

    app.jinja_env.filters['rus_date'] = rus_date
    return app


def _error_page(
        code: int, title: str,
        text: str) -> Callable[[BaseException], tuple[str, int]]:
    """Обработчик ошибки: русская страница error.html с кодом ответа."""

    def handler(_error: BaseException) -> tuple[str, int]:
        """Страница ошибки с русским текстом."""
        return render_template('error.html', title=title, text=text), code

    return handler


def _internal_error_page(_error: BaseException) -> tuple[str, int]:
    """Страница неперехваченного исключения: русский текст, код 500,
    трассировка — в журнал приложения."""
    current_app.logger.exception('внутренняя ошибка сервера')
    return render_template('error.html', title=_ERROR_500_TITLE,
                           text=_ERROR_500_TEXT), 500


def rus_date(value) -> str:
    """Дата в виде ДД.ММ.ГГГГ; пустое значение — пустая строка."""
    if value is None:
        return ''
    return value.strftime('%d.%m.%Y')
