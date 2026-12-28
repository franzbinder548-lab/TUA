from sqlalchemy import func

from extensions import db, socketio
from models import ConversationParticipant, Notification


def _unread_message_counts(user_id):
    from routes.main import get_unread_message_counts

    return get_unread_message_counts(user_id)


def emit_unread_counts(user_id):
    message_counts = _unread_message_counts(user_id)
    unread_notifications = Notification.query.filter_by(
        user_id=user_id,
        is_read=False,
    ).count()
    socketio.emit("unread_counts", {
        "unread_messages": sum(message_counts.values()),
        "unread_notifications": unread_notifications,
    }, to=f"user_{user_id}")


def emit_conversation_read(user_id, conversation_id):
    message_counts = _unread_message_counts(user_id)
    socketio.emit("conversation_read", {
        "conversation_id": conversation_id,
        "unread_conversation_count": message_counts.get(conversation_id, 0),
        "unread_messages": sum(message_counts.values()),
    }, to=f"user_{user_id}")


def publish_message(payload):
    from routes.main import get_unread_message_counts_by_user

    conversation_id = payload["conversation_id"]
    participant_ids = [
        user_id
        for (user_id,) in db.session.query(ConversationParticipant.user_id).filter_by(
            conversation_id=conversation_id,
            is_deleted=False,
        ).all()
    ]
    unread_by_user = get_unread_message_counts_by_user(participant_ids)
    socketio.emit("new_message", payload, to=f"conversation_{conversation_id}")
    for user_id in participant_ids:
        message_counts = unread_by_user.get(user_id, {})
        socketio.emit("conversation_message", {
            **payload,
            "unread_messages": sum(message_counts.values()),
            "unread_conversation_count": message_counts.get(conversation_id, 0),
        }, to=f"user_{user_id}")


def publish_notification(notification):
    unread_count = db.session.query(func.count(Notification.id)).filter_by(
        user_id=notification.user_id,
        is_read=False,
    ).scalar()
    socketio.emit("notification_created", {
        "id": notification.id,
        "type": notification.type,
        "text": notification.text,
        "link": notification.link,
        "created_at": notification.created_at.isoformat() if notification.created_at else "",
        "unread_notifications": unread_count or 0,
    }, to=f"user_{notification.user_id}")
