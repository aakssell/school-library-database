# Автор: Кошелева Екатерина
"""Сборка приложения Flask (каркас задачи 2; чертежи — в задаче 4)."""

from __future__ import annotations

from flask import Flask, g

from webapp.settings import Settings, load_settings


def create_app(settings: Settings | None = None,
               testing: bool = False) -> Flask:
    """Собрать приложение: настройки в config, закрытие подключений, фильтр дат."""
    if settings is None:
        settings = load_settings()
    app = Flask(__name__)
    app.config['SETTINGS'] = settings
    app.config['SECRET_KEY'] = settings.secret_key
    app.config['TESTING'] = testing
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

    @app.teardown_request
    def _close_connections(error: BaseException | None) -> None:
        """Закрыть подключения запроса (g.db — сотрудника, g.shared — общее)."""
        for name in ('db', 'shared'):
            conn = g.pop(name, None)
            if conn is not None:
                conn.close()

    app.jinja_env.filters['rus_date'] = rus_date
    return app


def rus_date(value) -> str:
    """Дата в виде ДД.ММ.ГГГГ; пустое значение — пустая строка."""
    if value is None:
        return ''
    return value.strftime('%d.%m.%Y')
