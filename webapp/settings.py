# Автор: Кошелева Екатерина
"""Настройки приложения: умолчания, webapp/instance/settings.json,
переменные окружения LIBAPP_<ИМЯ_ПОЛЯ_ЗАГЛАВНЫМИ>, overrides."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path

SETTINGS_FILE = Path(__file__).resolve().parent / 'instance' / 'settings.json'

SETTINGS_MISSING_TEXT = (
    'Настройки не найдены. Выполните: '
    r'.venv\Scripts\python.exe webapp\tools\setup.py init')

# Поля-числа: значения из переменных окружения — строки, их нужно привести.
_INT_FIELDS = ('db_port',)
# Поля-логические: строки «true»/«false» приводятся к bool.
_BOOL_FIELDS = ('session_cookie_secure',)


@dataclass(frozen=True)
class Settings:
    """Параметры подключения и секреты приложения."""

    db_host: str = '127.0.0.1'
    db_port: int = 3307
    db_name: str = 'library_network'
    app_reader_user: str = 'app_reader'
    app_reader_password: str = ''
    staff_key: str = ''      # ключ Fernet
    secret_key: str = ''     # ключ сессии Flask
    # Флаг Secure для cookie сессии: включать только за HTTPS.
    session_cookie_secure: bool = False


def load_settings(overrides: dict | None = None) -> Settings:
    """Значения по порядку: умолчания, webapp/instance/settings.json,
    переменные окружения LIBAPP_<ИМЯ_ПОЛЯ_ЗАГЛАВНЫМИ>, overrides."""
    values = {f.name: f.default for f in fields(Settings)}
    if SETTINGS_FILE.is_file():
        with open(SETTINGS_FILE, encoding='utf-8') as source:
            # Неизвестный ключ файла даёт TypeError от Settings — опечатка
            # в настройках видна сразу, а не пропускается молча.
            values.update(json.load(source))
    for name in values:
        env_name = 'LIBAPP_' + name.upper()
        if env_name in os.environ:
            values[name] = os.environ[env_name]
    if overrides:
        values.update(overrides)
    for name in _INT_FIELDS:
        if isinstance(values.get(name), str):
            values[name] = int(values[name])
    for name in _BOOL_FIELDS:
        if isinstance(values.get(name), str):
            values[name] = values[name].strip().lower() in ('1', 'true', 'yes')
    settings = Settings(**values)
    _require_secrets(settings)
    return settings


def _require_secrets(settings: Settings) -> None:
    """Пустой секрет — ошибка с подсказкой запустить setup.py init."""
    if not (settings.app_reader_password and settings.staff_key
            and settings.secret_key):
        raise RuntimeError(SETTINGS_MISSING_TEXT)
