from datetime import datetime, timedelta
from time import perf_counter
from flask import Blueprint, current_app, jsonify, request
from flask_login import login_required, current_user
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError
from models import (db, User, Post, Comment, Event, EventAttendance,
                    DiscoveryAction, Match, Conversation, ConversationParticipant,
                    Message, MessageUserState, Notification, SavedPost, UserNote, post_likes,
                    comment_likes, PushSubscription)
from extensions import socketio
from media import (
    InvalidAudioError,
    InvalidImageError,
    delete_uploaded_audio,
    delete_uploaded_image,
    delete_unreferenced_message_uploads,
    save_audio,
    save_image,
)
from push_notifications import (
    create_message_notifications,
    is_supported_push_endpoint,
    is_valid_push_key,
    push_is_configured,
    queue_notifications,
    queue_push,
)

api_bp = Blueprint("api", __name__)


def _message_for_participant(message_id):
    message = db.session.get(Message, message_id)
    if not message:
        return None, (jsonify({"error": "Message not found."}), 404)
    participant = ConversationParticipant.query.filter_by(
        conversation_id=message.conversation_id,
        user_id=current_user.id,
    ).first()
    if not participant:
        return None, (jsonify({"error": "You are not a member of this conversation."}), 403)
    return message, None


def _emit_message_update(message):
    socketio.emit("message_updated", {
        "conversation_id": message.conversation_id,
        "id": message.id,
        "text": message.text,
        "edited_at": message.edited_at.isoformat() if message.edited_at else None,
        "deleted_at": message.deleted_at.isoformat() if message.deleted_at else None,
        "is_pinned": message.is_pinned,
    }, to=f"conversation_{message.conversation_id}")


@api_bp.get("/push/config")
def push_config():
    enabled = push_is_configured(current_app.config)
    return jsonify({
        "enabled": enabled,
        "public_key": current_app.config.get("VAPID_PUBLIC_KEY", "") if enabled else "",
    })


@api_bp.get("/push/subscriptions")
@login_required
def get_push_subscription_status():
    endpoint = request.args.get("endpoint", "")
    if not is_supported_push_endpoint(endpoint):
        return jsonify({"error": "A valid push endpoint is required."}), 400
    subscribed = PushSubscription.query.filter_by(
        user_id=current_user.id,
        endpoint=endpoint,
    ).first() is not None
    return jsonify({"subscribed": subscribed})


@api_bp.post("/push/subscriptions")
@login_required
def create_push_subscription():
    if not push_is_configured(current_app.config):
        return jsonify({"error": "Device notifications are not configured on this server."}), 503

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "A valid push subscription is required."}), 400
    endpoint = data.get("endpoint")
    keys = data.get("keys")
    if (
        not is_supported_push_endpoint(endpoint)
        or not isinstance(keys, dict)
        or not is_valid_push_key(keys.get("p256dh"), 65)
        or not is_valid_push_key(keys.get("auth"), 16)
    ):
        return jsonify({"error": "The device provided an invalid push subscription."}), 400

    subscription = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if subscription is None:
        subscription = PushSubscription(endpoint=endpoint)
        db.session.add(subscription)
    subscription.user_id = current_user.id
    subscription.p256dh = keys["p256dh"]
    subscription.auth = keys["auth"]
    db.session.commit()
    return jsonify({"ok": True})


@api_bp.delete("/push/subscriptions")
@login_required
def delete_push_subscription():
    data = request.get_json(silent=True)
    endpoint = data.get("endpoint") if isinstance(data, dict) else None
    if not is_supported_push_endpoint(endpoint):
        return jsonify({"error": "A valid push endpoint is required."}), 400
    PushSubscription.query.filter_by(
        user_id=current_user.id,
        endpoint=endpoint,
    ).delete(synchronize_session=False)
    db.session.commit()
    return jsonify({"ok": True})


@api_bp.post("/notes")
@login_required
def create_note():
    data = request.get_json(silent=True) or request.form
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "Write a note before sharing it."}), 400
    if len(text) > 60:
        return jsonify({"error": "Notes can be up to 60 characters."}), 400

    now = datetime.utcnow()
    note = UserNote.query.filter_by(user_id=current_user.id).first()
    if note is None:
        note = UserNote(user_id=current_user.id, text=text, created_at=now)
        db.session.add(note)
    else:
        note.text = text
        note.created_at = now
    note.expires_at = now + timedelta(hours=24)
    db.session.commit()
    return jsonify({"text": note.text, "expires_at": note.expires_at.isoformat()})


@api_bp.delete("/notes")
@login_required
def delete_note():
    note = UserNote.query.filter_by(user_id=current_user.id).first()
    if note:
        db.session.delete(note)
        db.session.commit()
    return jsonify({"ok": True})


@api_bp.get("/people")
@login_required
def people():
    acted = [a.target_id for a in DiscoveryAction.query.filter_by(actor_id=current_user.id).all()]
    people = User.query.filter(
        User.id != current_user.id,
        User.is_active.is_(True),
        ~User.id.in_(acted),
    ).limit(30).all()
    return jsonify([{"id": u.id, "name": u.name, "username": u.username, "age": u.age, "location": u.location,
                     "bio": u.bio, "interests": u.interests, "avatar": u.avatar} for u in people])


@api_bp.post("/users/<int:user_id>/follow")
@login_required
def toggle_follow(user_id):
    target = db.session.get(User, user_id)
    if not target or not target.is_active:
        return jsonify({"error": "User not found"}), 404
    if target.id == current_user.id:
        return jsonify({"error": "Invalid user"}), 400

    is_following = current_user.following.filter(User.id == target.id).count() > 0
    if is_following:
        current_user.following.remove(target)
    else:
        current_user.following.append(target)
    db.session.commit()
    return jsonify({
        "following": not is_following,
        "followers": target.followers.filter(User.is_active.is_(True)).count(),
    })


@api_bp.post("/discover/<int:user_id>")
@login_required
def discover_action(user_id):
    action = request.json.get("action") if request.is_json else request.form.get("action")
    if action not in {"like", "pass", "super"}:
        return jsonify({"error": "Invalid action"}), 400
    target = db.session.get(User, user_id)
    if not target or not target.is_active:
        return jsonify({"error": "User not found"}), 404
    if target.id == current_user.id:
        return jsonify({"error": "Invalid user"}), 400
    existing = DiscoveryAction.query.filter_by(actor_id=current_user.id, target_id=user_id).first()
    if not existing:
        db.session.add(DiscoveryAction(actor_id=current_user.id, target_id=user_id, action=action))
    reciprocal = DiscoveryAction.query.filter_by(actor_id=user_id, target_id=current_user.id, action="like").first()
    super_reciprocal = DiscoveryAction.query.filter_by(actor_id=user_id, target_id=current_user.id, action="super").first()
    matched = action in {"like", "super"} and bool(reciprocal or super_reciprocal)
    notification = None
    if matched:
        a, b = sorted((current_user.id, user_id))
        if not Match.query.filter_by(user_a_id=a, user_b_id=b).first():
            db.session.add(Match(user_a_id=a, user_b_id=b))
        notification = Notification(user_id=user_id, type="match", text=f"You matched with {current_user.name}",
                                    link=f"/u/{current_user.username}")
        db.session.add(notification)
    db.session.commit()
    if notification:
        queue_push(user_id, notification)
    return jsonify({"matched": matched})


@api_bp.post("/posts")
@login_required
def create_post():
    data = request.get_json(silent=True) or request.form
    text = (data.get("text") or "").strip()
    upload = request.files.get("image")
    if not upload:
        return jsonify({"error": "Choose a photo for your post."}), 400
    try:
        image_url = save_image(upload, "posts")
    except InvalidImageError as error:
        return jsonify({"error": str(error)}), 400
    post = Post(user_id=current_user.id, text=text, image=image_url)
    db.session.add(post)
    notifications = []
    try:
        db.session.flush()
        post_link = f"/home#post-{post.id}"
        for follower in current_user.followers.filter(User.is_active.is_(True)).all():
            notification = Notification(
                user_id=follower.id,
                type="new_post",
                text=f"{current_user.name} shared a new post",
                link=post_link,
            )
            notifications.append(notification)
            db.session.add(notification)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        delete_uploaded_image(image_url)
        raise
    for notification in notifications:
        queue_push(notification.user_id, notification)
    return jsonify({"id": post.id, "text": post.text, "image": post.image})


@api_bp.patch("/posts/<int:post_id>")
@login_required
def update_post(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        return jsonify({"error": "Post not found"}), 404
    if post.user_id != current_user.id:
        return jsonify({"error": "Only the author can edit this post."}), 403

    data = request.get_json(silent=True) or request.form
    if "text" not in data:
        return jsonify({"error": "Post caption is required."}), 400
    text = (data.get("text") or "").strip()
    location = (data.get("location") or "").strip()
    if len(text) > 2200:
        return jsonify({"error": "Captions can be up to 2,200 characters."}), 400
    if len(location) > 160:
        return jsonify({"error": "Location can be up to 160 characters."}), 400

    post.text = text
    post.location = location or None
    db.session.commit()
    return jsonify({"id": post.id, "text": post.text, "location": post.location or ""})


@api_bp.delete("/posts/<int:post_id>")
@login_required
def delete_post(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        return jsonify({"error": "Post not found"}), 404
    if post.user_id != current_user.id:
        return jsonify({"error": "Only the author can delete this post."}), 403

    image_url = post.image
    comment_ids = db.session.query(Comment.id).filter(Comment.post_id == post.id)
    db.session.execute(comment_likes.delete().where(comment_likes.c.comment_id.in_(comment_ids)))
    db.session.execute(post_likes.delete().where(post_likes.c.post_id == post.id))
    SavedPost.query.filter_by(post_id=post.id).delete(synchronize_session=False)
    db.session.delete(post)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    delete_uploaded_image(image_url)
    return jsonify({"ok": True})


@api_bp.post("/posts/<int:post_id>/like")
@login_required
def like_post(post_id):
    post = db.session.get(Post, post_id)
    if not post or not post.author.is_active:
        return jsonify({"error": "Post not found"}), 404
    notification = None
    if current_user in post.likes:
        post.likes.remove(current_user)
        liked = False
    else:
        post.likes.append(current_user)
        liked = True
        if post.user_id != current_user.id:
            notification = Notification(
                user_id=post.user_id,
                type="like",
                text=f"{current_user.name} liked your post",
                link=f"/home#post-{post.id}",
            )
            db.session.add(notification)
    db.session.commit()
    if notification:
        queue_push(post.user_id, notification)
    return jsonify({"liked": liked, "count": post.active_likes_count})


@api_bp.post("/posts/<int:post_id>/comments")
@login_required
def comment_post(post_id):
    post = db.session.get(Post, post_id)
    data = request.get_json(silent=True) or request.form
    text = (data.get("text") or "").strip()
    if not post:
        return jsonify({"error": "Post not found"}), 404
    if not post.author.is_active:
        return jsonify({"error": "Post not found"}), 404
    if not text:
        return jsonify({"error": "Comment is required"}), 400
    if len(text) > 500:
        return jsonify({"error": "Comments can be up to 500 characters."}), 400
    parent_id = None
    if data.get("parent_id") not in (None, ""):
        try:
            parent_id = int(data.get("parent_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid reply target."}), 400
        parent = db.session.get(Comment, parent_id)
        if not parent or not parent.author.is_active or parent.post_id != post.id or parent.parent_id is not None:
            return jsonify({"error": "Replies must be attached to a comment on this post."}), 400
    comment = Comment(post_id=post.id, user_id=current_user.id, parent_id=parent_id, text=text)
    db.session.add(comment)
    notification = None
    if post.user_id != current_user.id:
        notification = Notification(
            user_id=post.user_id,
            type="comment",
            text=f"{current_user.name} commented on your post: {text}"[:255],
            link=f"/home#post-{post.id}",
        )
        db.session.add(notification)
    db.session.commit()
    if notification:
        queue_push(post.user_id, notification)
    return jsonify({
        "id": comment.id,
        "text": text,
        "author": current_user.name,
        "author_username": current_user.username,
        "author_avatar": current_user.avatar,
        "author_verified": current_user.is_verified,
        "parent_id": comment.parent_id,
    })


@api_bp.get("/posts/<int:post_id>/comments")
@login_required
def list_post_comments(post_id):
    post = db.session.get(Post, post_id)
    if not post or not post.author.is_active:
        return jsonify({"error": "Post not found"}), 404

    comments = Comment.query.join(User, Comment.user_id == User.id).filter(
        Comment.post_id == post.id,
        User.is_active.is_(True),
    ).order_by(Comment.created_at.asc()).all()
    active_comment_ids = {comment.id for comment in comments}
    replies_by_parent = {}
    for comment in comments:
        if comment.parent_id in active_comment_ids:
            replies_by_parent.setdefault(comment.parent_id, []).append(comment)

    def serialize(comment, include_replies=False):
        result = {
            "id": comment.id,
            "parent_id": comment.parent_id if comment.parent_id in active_comment_ids else None,
            "text": comment.text,
            "created_at": comment.created_at.strftime("%b %d, %H:%M"),
            "author": comment.author.name,
            "author_username": comment.author.username,
            "author_avatar": comment.author.avatar,
            "author_verified": comment.author.is_verified,
            "likes": comment.likes.filter(User.is_active.is_(True)).count(),
            "liked": comment.likes.filter(User.id == current_user.id).count() > 0,
        }
        if include_replies:
            result["replies"] = [serialize(reply) for reply in replies_by_parent.get(comment.id, [])]
        return result

    roots = [comment for comment in comments if comment.parent_id not in active_comment_ids]
    return jsonify({
        "comments": [serialize(comment, include_replies=True) for comment in roots],
        "count": len(comments),
    })


@api_bp.post("/posts/<int:post_id>/comments/<int:comment_id>/like")
@login_required
def like_comment(post_id, comment_id):
    comment = db.session.get(Comment, comment_id)
    if not comment or not comment.author.is_active or not comment.post.author.is_active or comment.post_id != post_id:
        return jsonify({"error": "Comment not found"}), 404
    if current_user in comment.likes:
        comment.likes.remove(current_user)
        liked = False
    else:
        comment.likes.append(current_user)
        liked = True
    db.session.commit()
    return jsonify({"liked": liked, "count": comment.likes.filter(User.is_active.is_(True)).count()})


@api_bp.post("/posts/<int:post_id>/save")
@login_required
def save_post(post_id):
    post = db.session.get(Post, post_id)
    if not post or not post.author.is_active:
        return jsonify({"error": "Post not found"}), 404
    saved = SavedPost.query.filter_by(user_id=current_user.id, post_id=post_id).first()
    if saved:
        db.session.delete(saved)
        is_saved = False
    else:
        db.session.add(SavedPost(user_id=current_user.id, post_id=post_id))
        is_saved = True
    db.session.commit()
    return jsonify({"saved": is_saved})


@api_bp.post("/notifications/read")
@login_required
def mark_notifications_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return jsonify({"ok": True})


@api_bp.post("/events")
@login_required
def create_event():
    data = request.get_json(silent=True) or request.form
    title = data.get("title", "").strip()
    if not title:
        return jsonify({"error": "Event title is required"}), 400
    try:
        starts_at = datetime_from_input(data.get("starts_at"))
        capacity = event_capacity_from_input(data.get("capacity"))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    image_url = None
    upload = request.files.get("image")
    if upload and upload.filename:
        try:
            image_url = save_image(upload, "events")
        except InvalidImageError as error:
            return jsonify({"error": str(error)}), 400
    event = Event(title=title, description=data.get("description", ""),
                  category=data.get("category", "General"), location=data.get("location", ""),
                  starts_at=starts_at, capacity=capacity, is_online=data.get("is_online") in {"true", "on"},
                  organiser_id=current_user.id)
    if image_url:
        event.cover = image_url
    db.session.add(event)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        delete_uploaded_image(image_url)
        raise
    return jsonify({"id": event.id})


@api_bp.patch("/events/<int:event_id>")
@login_required
def update_event(event_id):
    event = db.session.get(Event, event_id)
    if not event:
        return jsonify({"error": "Event not found"}), 404
    if event.organiser_id != current_user.id:
        return jsonify({"error": "Only the event organiser can edit it."}), 403

    data = request.get_json(silent=True) or request.form
    title = (data.get("title") or "").strip()
    category = (data.get("category") or "").strip()
    location = (data.get("location") or "").strip()
    description = (data.get("description") or "").strip()
    if not title or len(title) > 180:
        return jsonify({"error": "Enter an event title with up to 180 characters."}), 400
    if len(category) > 80 or len(location) > 160:
        return jsonify({"error": "Category or location is too long."}), 400
    try:
        starts_at = datetime_from_input(data.get("starts_at"))
        capacity = event_capacity_from_input(data.get("capacity"))
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    old_cover = event.cover
    new_cover = None
    upload = request.files.get("image")
    if upload and upload.filename:
        try:
            new_cover = save_image(upload, "events")
        except InvalidImageError as error:
            return jsonify({"error": str(error)}), 400

    event.title = title
    event.description = description
    event.category = category or "General"
    event.location = location
    event.starts_at = starts_at
    event.capacity = capacity
    event.is_online = data.get("is_online") in {"true", "on"}
    if new_cover:
        event.cover = new_cover
    elif data.get("remove_image") in {"true", "on"}:
        event.cover = "/static/images/event.svg"

    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        delete_uploaded_image(new_cover)
        raise
    if event.cover != old_cover:
        delete_uploaded_image(old_cover)
    return jsonify({"id": event.id, "cover": event.cover})


def datetime_from_input(value):
    if not value:
        return datetime.utcnow() + timedelta(days=1)
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError("Enter a valid event date and time.") from error


def event_capacity_from_input(value):
    if not value:
        return 100
    try:
        capacity = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Capacity must be a whole number.") from error
    if not 1 <= capacity <= 100000:
        raise ValueError("Capacity must be between 1 and 100,000.")
    return capacity


@api_bp.post("/events/<int:event_id>/attendance")
@login_required
def event_attendance(event_id):
    event = db.session.get(Event, event_id)
    if not event or not event.organiser.is_active:
        return jsonify({"error": "Event not found"}), 404
    status = (request.json.get("status") if request.is_json else request.form.get("status", "pending"))
    if status not in {"pending", "interested", "attending", "not_attending"}:
        return jsonify({"error": "Invalid status"}), 400
    attendance = EventAttendance.query.filter_by(event_id=event_id, user_id=current_user.id).first()
    if attendance:
        attendance.status = "pending" if status == "attending" else status
    else:
        attendance = EventAttendance(event_id=event_id, user_id=current_user.id,
                                     status="pending" if status == "attending" else status)
        db.session.add(attendance)
    db.session.commit()
    return jsonify({"status": attendance.status})


@api_bp.post("/events/<int:event_id>/attendance/<int:user_id>")
@login_required
def manage_attendance(event_id, user_id):
    event = db.session.get(Event, event_id)
    if not event or event.organiser_id != current_user.id:
        return jsonify({"error": "Forbidden"}), 403
    status = request.json.get("status") if request.is_json else request.form.get("status")
    if status not in {"approved", "rejected", "waitlisted", "cancelled"}:
        return jsonify({"error": "Invalid status"}), 400
    attendance = EventAttendance.query.filter_by(event_id=event_id, user_id=user_id).first()
    if not attendance:
        return jsonify({"error": "Attendance not found"}), 404
    attendance.status = status
    db.session.commit()
    return jsonify({"status": status})


@api_bp.post("/messages/<int:conversation_id>")
@login_required
def send_message(conversation_id):
    request_started = perf_counter()
    membership_started = request_started
    participant = ConversationParticipant.query.filter_by(conversation_id=conversation_id, user_id=current_user.id).first()
    membership_ms = (perf_counter() - membership_started) * 1000
    if not participant:
        return jsonify({"error": "Forbidden"}), 403
    input_started = perf_counter()
    data = request.get_json(silent=True) or request.form
    text = (data.get("text") or "").strip()
    upload = request.files.get("image")
    if upload and not upload.filename:
        upload = None
    audio_upload = request.files.get("audio")
    if audio_upload and not audio_upload.filename:
        audio_upload = None
    if not text and not upload and not audio_upload:
        return jsonify({"error": "Write a message, attach a photo, or record a voice message."}), 400
    input_ms = (perf_counter() - input_started) * 1000
    image_url = None
    audio_url = None
    media_started = perf_counter()
    try:
        if upload:
            image_url = save_image(upload, "messages")
        if audio_upload:
            audio_url = save_audio(audio_upload)
    except (InvalidAudioError, InvalidImageError) as error:
        delete_uploaded_image(image_url)
        return jsonify({"error": str(error)}), 400
    except OSError:
        delete_uploaded_image(image_url)
        delete_uploaded_audio(audio_url)
        raise
    media_ms = (perf_counter() - media_started) * 1000
    message = Message(conversation_id=conversation_id, sender_id=current_user.id, text=text, image=image_url, audio=audio_url)
    db.session.add(message)
    notifications_started = perf_counter()
    notifications = create_message_notifications(message)
    notifications_ms = (perf_counter() - notifications_started) * 1000
    commit_started = perf_counter()
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        delete_uploaded_image(image_url)
        delete_uploaded_audio(audio_url)
        raise
    commit_ms = (perf_counter() - commit_started) * 1000
    push_queue_started = perf_counter()
    queue_notifications(notifications)
    push_queue_ms = (perf_counter() - push_queue_started) * 1000
    socket_emit_started = perf_counter()
    socketio.emit("new_message", {
        "conversation_id": conversation_id,
        "id": message.id,
        "sender_id": current_user.id,
        "sender_name": current_user.name,
        "sender_verified": current_user.is_verified,
        "text": text,
        "image": image_url,
        "audio": audio_url,
        "is_forwarded": message.is_forwarded,
        "created_at": message.created_at.strftime("%H:%M"),
        "created_at_iso": message.created_at.isoformat() + "Z",
    }, to=f"conversation_{conversation_id}")
    socket_emit_ms = (perf_counter() - socket_emit_started) * 1000
    current_app.logger.info(
        "message_send_timing conversation_id=%s membership_ms=%.2f input_ms=%.2f "
        "media_ms=%.2f notifications_ms=%.2f commit_ms=%.2f "
        "push_queue_ms=%.2f socket_emit_ms=%.2f total_ms=%.2f",
        conversation_id,
        membership_ms,
        input_ms,
        media_ms,
        notifications_ms,
        commit_ms,
        push_queue_ms,
        socket_emit_ms,
        (perf_counter() - request_started) * 1000,
    )
    return jsonify({
        "id": message.id,
        "conversation_id": conversation_id,
        "sender_id": current_user.id,
        "sender_name": current_user.name,
        "sender_verified": current_user.is_verified,
        "text": text,
        "image": image_url,
        "audio": audio_url,
        "is_forwarded": message.is_forwarded,
        "created_at": message.created_at.strftime("%H:%M"),
        "created_at_iso": message.created_at.isoformat() + "Z",
    })


@api_bp.patch("/messages/<int:message_id>")
@login_required
def edit_message(message_id):
    message, error = _message_for_participant(message_id)
    if error:
        return error
    if message.sender_id != current_user.id:
        return jsonify({"error": "You can only edit messages you sent."}), 403
    if message.deleted_at:
        return jsonify({"error": "This message has already been deleted."}), 409
    if datetime.utcnow() - message.created_at >= timedelta(minutes=30):
        return jsonify({"error": "Messages can only be edited within 30 minutes of sending."}), 403

    data = request.get_json(silent=True)
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip():
        return jsonify({"error": "Message text cannot be empty."}), 400
    message.text = text.strip()
    message.edited_at = datetime.utcnow()
    db.session.commit()
    _emit_message_update(message)
    return jsonify({
        "id": message.id,
        "conversation_id": message.conversation_id,
        "text": message.text,
        "edited_at": message.edited_at.isoformat(),
    })


@api_bp.delete("/messages/<int:message_id>")
@login_required
def delete_message(message_id):
    message, error = _message_for_participant(message_id)
    if error:
        return error
    data = request.get_json(silent=True)
    scope = data.get("scope") if isinstance(data, dict) else None
    if scope not in {"me", "everyone"}:
        return jsonify({"error": "Choose whether to delete the message for you or everyone."}), 400

    if scope == "me":
        state = MessageUserState.query.filter_by(
            message_id=message.id,
            user_id=current_user.id,
        ).first()
        if state is None:
            state = MessageUserState(message_id=message.id, user_id=current_user.id)
            db.session.add(state)
        state.is_hidden = True
        db.session.commit()
        return jsonify({"ok": True, "scope": "me"})

    if message.sender_id != current_user.id:
        return jsonify({"error": "You can only delete your own message for everyone."}), 403
    if message.deleted_at:
        return jsonify({"error": "This message has already been deleted."}), 409
    image_url, audio_url = message.image, message.audio
    message.text = ""
    message.image = None
    message.audio = None
    message.deleted_at = datetime.utcnow()
    message.is_pinned = False
    MessageUserState.query.filter_by(message_id=message.id).delete(synchronize_session=False)
    db.session.commit()
    delete_unreferenced_message_uploads([image_url], [audio_url])
    _emit_message_update(message)
    return jsonify({"ok": True, "scope": "everyone"})


@api_bp.put("/messages/<int:message_id>/star")
@login_required
def set_message_star(message_id):
    message, error = _message_for_participant(message_id)
    if error:
        return error
    if message.deleted_at:
        return jsonify({"error": "Deleted messages cannot be starred."}), 409
    data = request.get_json(silent=True)
    starred = data.get("starred") if isinstance(data, dict) else None
    if not isinstance(starred, bool):
        return jsonify({"error": "Choose whether to star this message."}), 400

    state = MessageUserState.query.filter_by(
        message_id=message.id,
        user_id=current_user.id,
    ).first()
    if state is None and starred:
        state = MessageUserState(message_id=message.id, user_id=current_user.id)
        db.session.add(state)
    if state:
        state.is_starred = starred
        if not state.is_starred and not state.is_hidden:
            db.session.delete(state)
    db.session.commit()
    return jsonify({"starred": starred})


@api_bp.put("/messages/<int:message_id>/pin")
@login_required
def set_message_pin(message_id):
    message, error = _message_for_participant(message_id)
    if error:
        return error
    if message.deleted_at:
        return jsonify({"error": "Deleted messages cannot be pinned."}), 409
    data = request.get_json(silent=True)
    pinned = data.get("pinned") if isinstance(data, dict) else None
    if not isinstance(pinned, bool):
        return jsonify({"error": "Choose whether to pin this message."}), 400
    message.is_pinned = pinned
    db.session.commit()
    _emit_message_update(message)
    return jsonify({"is_pinned": message.is_pinned})


@api_bp.post("/messages/<int:message_id>/forward")
@login_required
def forward_message(message_id):
    message, error = _message_for_participant(message_id)
    if error:
        return error
    if message.deleted_at:
        return jsonify({"error": "Deleted messages cannot be forwarded."}), 409
    data = request.get_json(silent=True)
    target_id = data.get("conversation_id") if isinstance(data, dict) else None
    if not isinstance(target_id, int) or isinstance(target_id, bool):
        return jsonify({"error": "Choose a conversation to forward this message to."}), 400
    target = db.session.get(Conversation, target_id)
    if not target or target.id == message.conversation_id or not ConversationParticipant.query.filter_by(
        conversation_id=target.id,
        user_id=current_user.id,
    ).first():
        return jsonify({"error": "That conversation is not available."}), 404

    forwarded = Message(
        conversation_id=target.id,
        sender_id=current_user.id,
        text=message.text,
        image=message.image,
        audio=message.audio,
        is_forwarded=True,
    )
    db.session.add(forwarded)
    notifications = create_message_notifications(forwarded)
    db.session.commit()
    queue_notifications(notifications)
    payload = {
        "conversation_id": target.id,
        "id": forwarded.id,
        "sender_id": current_user.id,
        "sender_name": current_user.name,
        "sender_verified": current_user.is_verified,
        "text": forwarded.text,
        "image": forwarded.image,
        "audio": forwarded.audio,
        "is_forwarded": True,
        "created_at": forwarded.created_at.strftime("%H:%M"),
        "created_at_iso": forwarded.created_at.isoformat() + "Z",
    }
    socketio.emit("new_message", payload, to=f"conversation_{target.id}")
    return jsonify(payload)


@api_bp.post("/messages/start/<int:user_id>")
@login_required
def start_conversation(user_id):
    target = db.session.get(User, user_id)
    if not target or not target.is_active:
        return jsonify({"error": "User not found"}), 404
    participant_convs = ConversationParticipant.query.filter_by(user_id=current_user.id).all()
    for pc in participant_convs:
        ids = [p.user_id for p in pc.conversation.participants]
        if target.id in ids and not pc.conversation.is_group:
            return jsonify({"id": pc.conversation.id})
    conversation = Conversation(title="Direct message")
    db.session.add(conversation)
    db.session.flush()
    db.session.add_all([
        ConversationParticipant(conversation_id=conversation.id, user_id=current_user.id),
        ConversationParticipant(conversation_id=conversation.id, user_id=target.id),
    ])
    db.session.commit()
    return jsonify({"id": conversation.id})


@api_bp.get("/messages/people")
@login_required
def message_people():
    search = request.args.get("q", "").strip()[:80]
    query = User.query.filter(User.id != current_user.id, User.is_active.is_(True))
    if search:
        term = f"%{search}%"
        query = query.filter(or_(User.name.ilike(term), User.username.ilike(term)))
    users = query.order_by(User.name.asc()).limit(30).all()
    return jsonify([{
        "id": user.id,
        "name": user.name,
        "username": user.username,
        "avatar": user.avatar,
    } for user in users])


@api_bp.post("/messages/groups")
@login_required
def create_group_conversation():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid group details."}), 400
    raw_title = data.get("title")
    if not isinstance(raw_title, str):
        return jsonify({"error": "Enter a group name with up to 180 characters."}), 400
    title = raw_title.strip()
    raw_user_ids = data.get("user_ids")
    if not title or len(title) > 180:
        return jsonify({"error": "Enter a group name with up to 180 characters."}), 400
    if not isinstance(raw_user_ids, list) or any(
        not isinstance(user_id, int) or isinstance(user_id, bool) for user_id in raw_user_ids
    ):
        return jsonify({"error": "Choose at least one person for the group."}), 400

    user_ids = list(dict.fromkeys(user_id for user_id in raw_user_ids if user_id != current_user.id))
    if len(user_ids) < 1:
        return jsonify({"error": "Choose at least one person for the group."}), 400
    if len(user_ids) > 50:
        return jsonify({"error": "A group can have up to 50 other members."}), 400

    members = User.query.filter(User.id.in_(user_ids), User.is_active.is_(True)).all()
    if len(members) != len(user_ids):
        return jsonify({"error": "One or more selected users could not be found."}), 400

    conversation = Conversation(title=title, is_group=True, created_by_id=current_user.id)
    db.session.add(conversation)
    db.session.flush()
    db.session.add_all([
        ConversationParticipant(conversation_id=conversation.id, user_id=current_user.id),
        *[
            ConversationParticipant(conversation_id=conversation.id, user_id=member.id)
            for member in members
        ],
    ])
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    return jsonify({"id": conversation.id, "title": conversation.title})


def managed_group(group_id):
    conversation = db.session.get(Conversation, group_id)
    if not conversation or not conversation.is_group:
        return None, jsonify({"error": "Group not found."}), 404
    if conversation.created_by_id != current_user.id:
        return None, jsonify({"error": "Only the group creator can manage this group."}), 403
    return conversation, None, None


@api_bp.post("/messages/groups/<int:group_id>/picture")
@login_required
def update_group_picture(group_id):
    conversation, error, status = managed_group(group_id)
    if error:
        return error, status
    try:
        picture_url = save_image(request.files.get("image"), "groups", square=True)
    except InvalidImageError as error:
        return jsonify({"error": str(error)}), 400

    old_picture = conversation.picture
    conversation.picture = picture_url
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        delete_uploaded_image(picture_url)
        raise
    if old_picture != picture_url:
        delete_uploaded_image(old_picture)
    return jsonify({"picture": picture_url})


@api_bp.post("/messages/groups/<int:group_id>/members")
@login_required
def add_group_member(group_id):
    conversation, error, status = managed_group(group_id)
    if error:
        return error, status
    data = request.get_json(silent=True)
    user_id = data.get("user_id") if isinstance(data, dict) else None
    if not isinstance(user_id, int) or isinstance(user_id, bool):
        return jsonify({"error": "Choose a valid person to add."}), 400
    user = User.query.filter_by(id=user_id, is_active=True).first()
    if not user:
        return jsonify({"error": "That person could not be found."}), 404
    existing = ConversationParticipant.query.filter_by(
        conversation_id=conversation.id, user_id=user.id,
    ).first()
    if existing:
        return jsonify({"error": "That person is already a group member."}), 409
    if ConversationParticipant.query.filter_by(conversation_id=conversation.id).count() >= 51:
        return jsonify({"error": "A group can have up to 50 other members."}), 400

    db.session.add(ConversationParticipant(conversation_id=conversation.id, user_id=user.id))
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    return jsonify({"id": user.id, "name": user.name})


@api_bp.delete("/messages/groups/<int:group_id>/members/<int:user_id>")
@login_required
def remove_group_member(group_id, user_id):
    conversation, error, status = managed_group(group_id)
    if error:
        return error, status
    if user_id == conversation.created_by_id:
        return jsonify({"error": "The creator cannot be removed. Delete the group to close it."}), 400
    participant = ConversationParticipant.query.filter_by(
        conversation_id=conversation.id, user_id=user_id,
    ).first()
    if not participant:
        return jsonify({"error": "Group member not found."}), 404
    db.session.delete(participant)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    return jsonify({"ok": True})


@api_bp.delete("/messages/groups/<int:group_id>")
@login_required
def delete_group(group_id):
    conversation, error, status = managed_group(group_id)
    if error:
        return error, status
    uploads = [conversation.picture]
    audio_uploads = []
    messages = Message.query.filter_by(conversation_id=conversation.id).all()
    message_ids = [message.id for message in messages]
    participants = ConversationParticipant.query.filter_by(conversation_id=conversation.id).all()
    for message in messages:
        uploads.append(message.image)
        audio_uploads.append(message.audio)
        db.session.delete(message)
    MessageUserState.query.filter(MessageUserState.message_id.in_(message_ids)).delete(
        synchronize_session=False,
    )
    for participant in participants:
        db.session.delete(participant)
    db.session.delete(conversation)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    delete_uploaded_image(conversation.picture)
    delete_unreferenced_message_uploads(uploads[1:], audio_uploads)
    return jsonify({"ok": True})
