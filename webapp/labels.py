# Автор: Кошелева Екатерина
"""Русские названия статусов и типов для страниц приложения."""

from datetime import date

# Статус читательского билета (reader.status).
READER_STATUS = {
    'pending': 'Ожидает проверки',
    'active': 'Активен',
    'rejected': 'Отклонён',
    'blocked': 'Заблокирован',
}

# Статус экземпляра книги (copy.status).
COPY_STATUS = {
    'available': 'Доступна',
    'on_loan': 'Выдана',
    'lost': 'Утрачена',
}

# Статус заявки на литературу (request.status).
REQUEST_STATUS = {
    'pending': 'На рассмотрении',
    'approved': 'Одобрена',
    'rejected': 'Отклонена',
}

# Тип уведомления о сроке возврата (notification.type).
NOTIFICATION_TYPE = {
    'due_soon': 'Срок подходит',
    'due_today': 'Срок сегодня',
}

# Роль пользователя приложения (app_user.role).
ROLE_NAMES = {
    'reader': 'Читатель',
    'librarian': 'Библиотекарь',
    'main_admin': 'Главный администратор',
}


# Статус выдачи в базе не хранится — считается по датам.
def loan_status(due_date: date, return_date: date | None) -> str:
    """Статус выдачи: «Возвращена ДД.ММ.ГГГГ», «Просрочена» или «На руки»."""
    if return_date is not None:
        return 'Возвращена ' + return_date.strftime('%d.%m.%Y')
    if due_date < date.today():
        return 'Просрочена'
    return 'На руки'


# Статус «возвращена» у заявки в базе не хранится — выводится по передачам.
def request_status(row: dict) -> str:
    """Статус заявки: из базы, а при закрытых передачах — «Возвращена»."""
    if (row['status'] == 'approved' and row['transfer_count'] > 0
            and row['returned_count'] == row['transfer_count']):
        return 'Возвращена'
    return REQUEST_STATUS.get(row['status'], row['status'])


# Форма слова «день» после числа дней: 1, 21, 31… — «день»;
# 2–4, 22–24… — «дня»; 5–20, 25–30… — «дней».
def plural_days(n: int) -> str:
    """Форма слова после числа дней: «день», «дня» или «дней»."""
    if n % 100 in (11, 12, 13, 14):
        return 'дней'
    if n % 10 == 1:
        return 'день'
    if 2 <= n % 10 <= 4:
        return 'дня'
    return 'дней'
