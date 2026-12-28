# Автор: Кошелева Екатерина
"""CSRF-токен: проверка в POST-запросах, выдача шаблонам."""

from __future__ import annotations

import secrets

from flask import Flask, abort, request, session


def init_csrf(app: Flask) -> None:
    """Включить проверку токена для POST и выдать токен шаблонам."""
    app.before_request(_check_csrf)
    app.jinja_env.globals['csrf_token'] = csrf_token


def csrf_token() -> str:
    """Токен CSRF сессии; создаётся при первом обращении."""
    token = session.get('csrf_token')
    if token is None:
        token = secrets.token_hex(16)
        session['csrf_token'] = token
    return token


def _check_csrf() -> None:
    """POST с неверным или отсутствующим токеном — 400."""
    if request.method != 'POST':
        return
    sent = request.form.get('csrf_token')
    stored = session.get('csrf_token')
    if not sent or not stored or not secrets.compare_digest(
            sent.encode('utf-8'), stored.encode('utf-8')):
        abort(400)
