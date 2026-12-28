import base64
import binascii
from concurrent.futures import ThreadPoolExecutor
import json
from urllib.parse import urlsplit

from flask import current_app
from pywebpush import WebPushException, webpush
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from models import ConversationParticipant, Notification, PushSubscription, User
from realtime import publish_notification


_PUSH_HOSTS = {
    "fcm.googleapis.com",
    "fcmregistrations.googleapis.com",
    "push.services.mozilla.com",
    "updates.push.services.mozilla.com",
    "web.push.apple.com",
}
_PUSH_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tua-push")


def is_valid_push_key(value, expected_length):
    if not isinstance(value, str) or not value or len(value) > 256:
        return False
    try:
        decoded = base64.b64decode(
            value + "=" * (-len(value) % 4),
            altchars=b"-_",
            validate=True,
        )
    except (ValueError, binascii.Error):
        return False
    return len(decoded) == expected_length


def is_valid_vapid_public_key(value):
    if not is_valid_push_key(value, 65):
        return False
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_")
    return decoded[0] == 4


def is_supported_push_endpoint(value):
    if not isinstance(value, str) or len(value) > 2048:
        return False
    try:
        endpoint = urlsplit(value)
        port = endpoint.port
    except ValueError:
        return False
    host = (endpoint.hostname or "").lower().rstrip(".")
    return (
        endpoint.scheme == "https"
        and not endpoint.username
        and not endpoint.password
        and port in (None, 443)
        and endpoint.path not in ("", "/")
        and (
            host in _PUSH_HOSTS
            or host.endswith(".notify.windows.com")
        )
    )


def push_is_configured(config):
    return (
        is_valid_vapid_public_key(config.get("VAPID_PUBLIC_KEY"))
        and bool(config.get("VAPID_PRIVATE_KEY"))
        and bool(config.get("VAPID_SUBJECT"))
    )


def queue_push(user_id, notification):
    app = current_app._get_current_object()
    publish_notification(notification)
    if not push_is_configured(app.config):
        return

    payload = {
        "title": "TUA",
        "body": notification.text,
        "url": notification.link or "/",
        "tag": f"tua-notification-{notification.id}",
    }
    future = _PUSH_EXECUTOR.submit(deliver_push, app, user_id, payload)
    future.add_done_callback(lambda result: _log_push_failure(app, result))


def create_message_notifications(message):
    ConversationParticipant.query.filter_by(
        conversation_id=message.conversation_id,
        is_deleted=True,
    ).update(
        {ConversationParticipant.is_deleted: False},
        synchronize_session=False,
    )
    recipients = User.query.join(
        ConversationParticipant,
        ConversationParticipant.user_id == User.id,
    ).filter(
        ConversationParticipant.conversation_id == message.conversation_id,
        User.id != message.sender_id,
        User.is_active.is_(True),
    ).all()
    notifications = [
        Notification(
            user_id=recipient.id,
            type="message",
            text=f"New message from {message.sender.name}",
            link=f"/messages/{message.conversation_id}",
        )
        for recipient in recipients
    ]
    db.session.add_all(notifications)
    return notifications


def queue_notifications(notifications):
    for notification in notifications:
        queue_push(notification.user_id, notification)


def deliver_push(app, user_id, payload):
    with app.app_context():
        user = db.session.get(User, user_id)
        if not user or not user.is_active:
            return
        subscriptions = PushSubscription.query.filter_by(user_id=user_id).all()
        for subscription in subscriptions:
            try:
                webpush(
                    subscription_info={
                        "endpoint": subscription.endpoint,
                        "keys": {
                            "p256dh": subscription.p256dh,
                            "auth": subscription.auth,
                        },
                    },
                    data=json.dumps(payload),
                    vapid_private_key=app.config["VAPID_PRIVATE_KEY"],
                    vapid_claims={"sub": app.config["VAPID_SUBJECT"]},
                )
            except WebPushException as error:
                status = error.response.status_code if error.response is not None else None
                app.logger.warning("Web Push delivery failed with HTTP status %s.", status or "unknown")
                if status in (404, 410):
                    db.session.delete(subscription)
                    try:
                        db.session.commit()
                    except SQLAlchemyError:
                        db.session.rollback()
                        raise


def _log_push_failure(app, future):
    error = future.exception()
    if error is not None:
        app.logger.error(
            "Web Push task failed with %s.",
            type(error).__name__,
            exc_info=(type(error), error, error.__traceback__),
        )
