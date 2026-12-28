from datetime import datetime
from flask import Flask, render_template, send_from_directory
from flask_login import current_user
from flask_socketio import join_room, leave_room, emit

from config import Config
from extensions import db, migrate, login_manager, limiter, socketio, csrf
from push_notifications import create_message_notifications, queue_notifications


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    limiter.init_app(app)
    socketio.init_app(
        app,
        message_queue=app.config.get("SOCKETIO_MESSAGE_QUEUE"),
    )
    csrf.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    from routes.auth import auth_bp
    from routes.main import get_unread_message_counts, main_bp
    from routes.api import api_bp

    csrf.exempt(api_bp)

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp, url_prefix="/api")

    @app.context_processor
    def inject_globals():
        unread = 0
        unread_messages = 0
        if current_user.is_authenticated:
            from models import Notification
            unread = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
            unread_messages = sum(get_unread_message_counts(current_user.id).values())
        return {
            "now": datetime.utcnow(),
            "unread_notifications": unread,
            "unread_messages": unread_messages,
        }

    with app.app_context():
        db.create_all()

    @app.errorhandler(404)
    def not_found(error):
        return render_template("404.html"), 404

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("404.html", title="Access denied"), 403

    @app.route("/sw.js")
    def service_worker():
        return send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")

    @socketio.on("connect")
    def handle_socket_connect():
        return current_user.is_authenticated

    @socketio.on("join_conversation")
    def handle_join_conversation(data):
        if not current_user.is_authenticated:
            return
        conversation_id = int(data.get("conversation_id", 0))
        from models import ConversationParticipant
        participant = ConversationParticipant.query.filter_by(
            conversation_id=conversation_id,
            user_id=current_user.id,
        ).first()
        if participant:
            join_room(f"conversation_{conversation_id}")

    @socketio.on("leave_conversation")
    def handle_leave_conversation(data):
        conversation_id = int(data.get("conversation_id", 0))
        leave_room(f"conversation_{conversation_id}")

    @socketio.on("typing")
    def handle_typing(data):
        if not current_user.is_authenticated:
            return
        conversation_id = int(data.get("conversation_id", 0))
        from models import ConversationParticipant
        if not ConversationParticipant.query.filter_by(
            conversation_id=conversation_id,
            user_id=current_user.id,
        ).first():
            return
        emit("typing", {
            "conversation_id": conversation_id,
            "user_id": current_user.id,
            "name": current_user.name,
            "typing": bool(data.get("typing")),
        }, to=f"conversation_{conversation_id}", include_self=False)

    @socketio.on("send_message")
    def handle_socket_message(data):
        if not current_user.is_authenticated:
            return
        conversation_id = int(data.get("conversation_id", 0))
        text = str(data.get("text", "")).strip()
        if not text:
            return
        from models import ConversationParticipant, Message
        if not ConversationParticipant.query.filter_by(
            conversation_id=conversation_id,
            user_id=current_user.id,
        ).first():
            return
        message = Message(conversation_id=conversation_id, sender_id=current_user.id, text=text)
        db.session.add(message)
        notifications = create_message_notifications(message)
        db.session.commit()
        queue_notifications(notifications)
        emit("new_message", {
            "conversation_id": conversation_id,
            "id": message.id,
            "sender_id": current_user.id,
            "sender_name": current_user.name,
            "sender_verified": current_user.is_verified,
            "text": text,
            "image": None,
            "audio": None,
            "is_forwarded": message.is_forwarded,
            "created_at": message.created_at.strftime("%H:%M"),
            "created_at_iso": message.created_at.isoformat() + "Z",
        }, to=f"conversation_{conversation_id}")

    return app


app = create_app()

if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)
