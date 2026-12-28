import hashlib
import hmac
from email.message import EmailMessage
import smtplib

from flask import Blueprint, current_app, render_template, redirect, url_for, flash, request, session
from flask_login import login_user, logout_user, login_required, current_user
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError
from models import (User, Post, Comment, Event, EventAttendance, DiscoveryAction,
                    Match, Conversation, ConversationParticipant, Message, MessageUserState, Notification,
                    UserNote, SavedPost, PushSubscription, followers, post_likes, comment_likes)
from extensions import db, limiter
from media import delete_unreferenced_message_uploads, delete_uploaded_image

auth_bp = Blueprint("auth", __name__)
PASSWORD_RESET_MAX_AGE = 3600


def _password_reset_serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="tua-password-reset")


def _password_digest(user):
    return hashlib.sha256(user.password_hash.encode("utf-8")).hexdigest()


def _password_reset_email_ready():
    return all(current_app.config.get(key) for key in ("SMTP_HOST", "SMTP_FROM", "PUBLIC_BASE_URL"))


def _send_password_reset_email(user, token):
    host = current_app.config.get("SMTP_HOST")
    sender = current_app.config.get("SMTP_FROM")
    public_base_url = current_app.config.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not host or not sender or not public_base_url:
        raise RuntimeError("Password reset email settings are incomplete.")

    reset_url = f"{public_base_url}{url_for('auth.reset_password', token=token)}"
    message = EmailMessage()
    message["Subject"] = "Reset your TUA password"
    message["From"] = sender
    message["To"] = user.email
    message.set_content(
        f"Hi {user.name},\n\n"
        "Use this link to set a new TUA password. It expires in one hour and can only be used once:\n\n"
        f"{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )

    with smtplib.SMTP(host, current_app.config.get("SMTP_PORT", 587), timeout=10) as smtp:
        if current_app.config.get("SMTP_USE_TLS", True):
            smtp.starttls()
        username = current_app.config.get("SMTP_USERNAME")
        if username:
            smtp.login(username, current_app.config.get("SMTP_PASSWORD", ""))
        smtp.send_message(message)


def _user_from_password_reset_token(token):
    try:
        payload = _password_reset_serializer().loads(token, max_age=PASSWORD_RESET_MAX_AGE)
    except BadSignature:
        return None
    if not isinstance(payload, dict) or type(payload.get("user_id")) is not int:
        return None
    user = db.session.get(User, payload["user_id"])
    if user is None or not isinstance(payload.get("password_digest"), str):
        return None
    if not hmac.compare_digest(payload["password_digest"], _password_digest(user)):
        return None
    return user


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))
    if request.method == "POST":
        identifier = (request.form.get("identifier") or request.form.get("email", "")).strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter(
            (User.email == identifier) | (User.username == identifier)
        ).first()
        if user and user.check_password(password):
            was_deactivated = not user.is_active
            if was_deactivated:
                user.is_active = True
                db.session.commit()
            login_user(user, remember=request.form.get("remember") == "on")
            if was_deactivated:
                flash("Your account has been reactivated.", "success")
            next_page = request.args.get("next")
            return redirect(next_page or url_for("main.home"))
        flash("That email or username and password combination was not recognised.", "error")
    return render_template("auth/login.html")


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5 per minute")
def forgot_password():
    if request.method == "GET":
        if request.args.get("restart") == "1":
            session.pop("password_reset_username", None)
        username = session.get("password_reset_username", "")
        return render_template(
            "auth/forgot_password.html",
            step="email" if username else "username",
            username=username,
            email_configured=_password_reset_email_ready(),
        )

    step = request.form.get("step")
    if step == "username":
        username = request.form.get("username", "").strip().lower().replace(" ", "")
        if not username:
            flash("Enter your username to continue.", "error")
            return render_template(
                "auth/forgot_password.html",
                step="username",
                username="",
                email_configured=_password_reset_email_ready(),
            ), 400
        session["password_reset_username"] = username
        return render_template(
            "auth/forgot_password.html",
            step="email",
            username=username,
            email_configured=_password_reset_email_ready(),
        )

    if step == "email":
        username = session.pop("password_reset_username", "")
        if not username:
            return redirect(url_for("auth.forgot_password", restart="1"))
        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(username=username).first()
        if user and hmac.compare_digest(user.email.lower().encode("utf-8"), email.encode("utf-8")):
            token = _password_reset_serializer().dumps({
                "user_id": user.id,
                "password_digest": _password_digest(user),
            })
            try:
                _send_password_reset_email(user, token)
            except (OSError, RuntimeError, smtplib.SMTPException):
                current_app.logger.exception("Could not send a password reset email.")
        flash("If those details match an account, a password reset link will be sent to its registered email.", "success")
        return redirect(url_for("auth.login"))

    flash("Start password recovery again.", "error")
    return redirect(url_for("auth.forgot_password", restart="1"))


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def reset_password(token):
    user = _user_from_password_reset_token(token)
    if user is None:
        flash("That password reset link is invalid, expired, or already used.", "error")
        return redirect(url_for("auth.forgot_password", restart="1"))

    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")
        if len(new_password) < 8:
            flash("Use a new password of at least 8 characters.", "error")
        elif new_password != confirm_password:
            flash("The new passwords do not match.", "error")
        else:
            user.set_password(new_password)
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                raise
            flash("Your password has been reset. Sign in with your new password.", "success")
            return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html")


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per minute")
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        username = request.form.get("username", "").strip().lower().replace(" ", "")
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not username or not email or len(password) < 8:
            flash("Complete all fields and use a password of at least 8 characters.", "error")
        elif User.query.filter((User.email == email) | (User.username == username)).first():
            flash("That email or username is already in use.", "error")
        else:
            user = User(name=name, username=username, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            flash("Welcome to TUA. Your profile is ready.", "success")
            return redirect(url_for("main.profile_edit"))
    return render_template("auth/register.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("main.landing"))


@auth_bp.post("/account/password")
@login_required
def change_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")
    if not current_user.check_password(current_password):
        flash("Your current password was not recognised.", "error")
    elif len(new_password) < 8:
        flash("Use a new password of at least 8 characters.", "error")
    elif new_password != confirm_password:
        flash("The new passwords do not match.", "error")
    else:
        current_user.set_password(new_password)
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            raise
        flash("Your password has been changed.", "success")
    return redirect(url_for("main.profile_edit"))


@auth_bp.post("/account/deactivate")
@login_required
def deactivate_account():
    if not current_user.check_password(request.form.get("password", "")):
        flash("Enter your current password to deactivate your account.", "error")
        return redirect(url_for("main.profile_edit"))
    current_user.is_active = False
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    logout_user()
    flash("Your account is deactivated. Log in to reactivate it.", "success")
    return redirect(url_for("main.landing"))


@auth_bp.post("/account/delete")
@login_required
def delete_account():
    user = current_user._get_current_object()
    if not user.check_password(request.form.get("password", "")):
        flash("Enter your current password to permanently delete your account.", "error")
        return redirect(url_for("main.profile_edit"))

    user_id = user.id
    post_ids = db.session.query(Post.id).filter_by(user_id=user_id)
    event_ids = db.session.query(Event.id).filter_by(organiser_id=user_id)
    owned_posts = Post.query.filter_by(user_id=user_id).all()
    owned_events = Event.query.filter_by(organiser_id=user_id).all()
    authored_comments = Comment.query.filter_by(user_id=user_id).all()
    group_messages = Message.query.filter_by(sender_id=user_id).all()
    created_groups = Conversation.query.filter_by(is_group=True, created_by_id=user_id).all()
    uploads = [user.avatar, user.cover]
    message_image_uploads = []
    audio_uploads = []
    uploads.extend(post.image for post in owned_posts)
    uploads.extend(event.cover for event in owned_events)
    message_image_uploads.extend(message.image for message in group_messages)
    audio_uploads.extend(message.audio for message in group_messages)
    message_ids_to_delete = {message.id for message in group_messages}

    authored_comment_ids = db.session.query(Comment.id).filter(
        or_(Comment.user_id == user_id, Comment.post_id.in_(post_ids))
    )
    db.session.execute(post_likes.delete().where(or_(
        post_likes.c.user_id == user_id,
        post_likes.c.post_id.in_(post_ids),
    )))
    db.session.execute(comment_likes.delete().where(or_(
        comment_likes.c.user_id == user_id,
        comment_likes.c.comment_id.in_(authored_comment_ids),
    )))
    db.session.execute(followers.delete().where(or_(
        followers.c.follower_id == user_id,
        followers.c.followed_id == user_id,
    )))
    SavedPost.query.filter(or_(
        SavedPost.user_id == user_id,
        SavedPost.post_id.in_(post_ids),
    )).delete(synchronize_session=False)
    DiscoveryAction.query.filter(or_(
        DiscoveryAction.actor_id == user_id,
        DiscoveryAction.target_id == user_id,
    )).delete(synchronize_session=False)
    Match.query.filter(or_(
        Match.user_a_id == user_id,
        Match.user_b_id == user_id,
    )).delete(synchronize_session=False)
    EventAttendance.query.filter(or_(
        EventAttendance.user_id == user_id,
        EventAttendance.event_id.in_(event_ids),
    )).delete(synchronize_session=False)
    Notification.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    UserNote.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    PushSubscription.query.filter_by(user_id=user_id).delete(synchronize_session=False)

    owned_post_ids = {post.id for post in owned_posts}
    for comment in authored_comments:
        for reply in list(comment.replies):
            reply.parent = None
        if comment.post_id not in owned_post_ids:
            db.session.delete(comment)
    for post in owned_posts:
        db.session.delete(post)
    for event in owned_events:
        db.session.delete(event)
    for message in group_messages:
        db.session.delete(message)

    for group in created_groups:
        successor = ConversationParticipant.query.filter(
            ConversationParticipant.conversation_id == group.id,
            ConversationParticipant.user_id != user_id,
        ).order_by(ConversationParticipant.id.asc()).first()
        if successor:
            group.created_by_id = successor.user_id
        else:
            uploads.append(group.picture)
            for message in Message.query.filter_by(conversation_id=group.id).all():
                message_image_uploads.append(message.image)
                audio_uploads.append(message.audio)
                message_ids_to_delete.add(message.id)
                db.session.delete(message)
            for participant in ConversationParticipant.query.filter_by(conversation_id=group.id).all():
                db.session.delete(participant)
            db.session.delete(group)

    MessageUserState.query.filter(or_(
        MessageUserState.user_id == user_id,
        MessageUserState.message_id.in_(message_ids_to_delete),
    )).delete(synchronize_session=False)
    ConversationParticipant.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    db.session.delete(user)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise

    for upload in set(uploads):
        delete_uploaded_image(upload)
    delete_unreferenced_message_uploads(message_image_uploads, audio_uploads)
    logout_user()
    flash("Your account and its content have been permanently deleted.", "success")
    return redirect(url_for("main.landing"))
