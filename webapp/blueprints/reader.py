# Автор: Кошелева Екатерина
"""Чертёж reader: личный кабинет читателя — мои выдачи и уведомления."""

from __future__ import annotations

from flask import (Blueprint, Response, abort, flash, redirect,
                   render_template, url_for)

from webapp import db
from webapp.auth import get_db, role_required
from webapp.labels import loan_status

bp = Blueprint('reader', __name__)

SQL_MY_LOANS = """
SELECT * FROM v_my_loan
ORDER BY return_date IS NULL DESC, due_date, id"""
SQL_MY_NOTIFICATIONS = """
SELECT * FROM v_my_notification
ORDER BY is_read, created_on DESC, id DESC"""
SQL_NOTIFICATION_BY_ID = "SELECT id, is_read FROM v_my_notification WHERE id = %s"
SQL_MARK_READ = "UPDATE v_my_notification SET is_read = 1 WHERE id = %s"

# Русские тексты личного кабинета.
TEXT_ALREADY_READ = 'Уведомление уже прочитано'


@bp.route('/my/loans')
@role_required('reader')
def loans() -> str:
    """Мои выдачи: открытые сверху, у каждой — состояние книги."""
    rows = db.fetch_all(get_db(), SQL_MY_LOANS)
    for row in rows:
        row['status'] = loan_status(row['due_date'], row['return_date'])
    return render_template('reader/loans.html', loans=rows)


@bp.route('/my/notifications')
@role_required('reader')
def notifications() -> str:
    """Мои уведомления о сроках возврата: непрочитанные первыми."""
    rows = db.fetch_all(get_db(), SQL_MY_NOTIFICATIONS)
    return render_template('reader/notifications.html', notifications=rows)


@bp.route('/my/notifications/<int:notification_id>/read', methods=['POST'])
@role_required('reader')
def mark_read(notification_id: int) -> Response:
    """Отметить уведомление прочитанным; чужой идентификатор — 404,
    повторная отметка — сообщение без изменения данных."""
    conn = get_db()
    row = db.fetch_one(conn, SQL_NOTIFICATION_BY_ID, (notification_id,))
    if row is None:
        abort(404)
    if row['is_read']:
        flash(TEXT_ALREADY_READ, 'error')
        return redirect(url_for('reader.notifications'))
    db.execute(conn, SQL_MARK_READ, (notification_id,))
    db.commit(conn)
    return redirect(url_for('reader.notifications'))
