# Автор: Кошелева Екатерина
"""Русские названия статусов и типов для страниц приложения."""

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
