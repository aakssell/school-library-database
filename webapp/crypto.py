# Автор: Кошелева Екатерина
"""Шифрование секретов приложения симметричным шифром Fernet."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


def generate_key() -> str:
    """Новый ключ Fernet строкой (для webapp/instance/settings.json)."""
    return Fernet.generate_key().decode('utf-8')


def encrypt(key: str, text: str) -> bytes:
    """Зашифровать текст; возвращает токен Fernet (байты)."""
    return _fernet(key).encrypt(text.encode('utf-8'))


def decrypt(key: str, token: bytes) -> str:
    """Расшифровать токен; неверный ключ или токен — ValueError."""
    try:
        plain = _fernet(key).decrypt(token)
    except (InvalidToken, TypeError):
        raise ValueError('неверный ключ шифрования или повреждённый токен') from None
    return plain.decode('utf-8')


def _fernet(key: str) -> Fernet:
    """Экземпляр Fernet по строковому ключу (брак ключа — ValueError)."""
    return Fernet(key.encode('utf-8'))
