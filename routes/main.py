from datetime import datetime, timedelta
from flask import Blueprint, current_app, render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user
from sqlalchemy import and_, func, or_
from models import (User, Post, Comment, Event, EventAttendance,
                    DiscoveryAction, Match, Conversation, ConversationParticipant,
                    Message, MessageUserState, Notification, UserNote)
from extensions import db
from media import InvalidImageError, save_image, delete_uploaded_image
from account_management import delete_user_and_content
from sqlalchemy.exc import SQLAlchemyError
from push_notifications import create_message_notifications, queue_notifications
from realtime import emit_conversation_read, emit_unread_counts, publish_message

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def landing():
    if current_user.is_authenticated:
        return redirect(url_for("main.home"))
    return render_template("landing.html")


@main_bp.route("/home")
@login_required
def home():
    now = datetime.utcnow()
    posts = Post.query.join(User, Post.user_id == User.id).filter(
        Post.image.isnot(None), User.is_active.is_(True),
    ).order_by(Post.created_at.desc()).all()
    events = Event.query.filter(
        Event.starts_at >= now, Event.organiser.has(User.is_active.is_(True)),
    ).order_by(Event.starts_at).limit(4).all()
    notes = UserNote.query.join(User).filter(
        UserNote.expires_at > now, User.is_active.is_(True),
    ).order_by(UserNote.created_at.desc()).all()
    current_user_note = next((note for note in notes if note.user_id == current_user.id), None)
    return render_template("home.html", posts=posts, events=events, notes=notes, current_user_note=current_user_note)


@main_bp.route("/discover")
@login_required
def discover():
    acted_ids = [a.target_id for a in DiscoveryAction.query.filter_by(actor_id=current_user.id).all()]
    people = User.query.filter(
        User.id != current_user.id,
        User.is_active.is_(True),
        User.discoverable.is_(True),
        ~User.id.in_(acted_ids),
    ).limit(20).all()
    return render_template("discover.html", people=people)


@main_bp.route("/matches")
@login_required
def matches():
    matches = Match.query.filter(or_(Match.user_a_id == current_user.id, Match.user_b_id == current_user.id)).all()
    people = []
    for match in matches:
        person = db.session.get(User, match.user_b_id if match.user_a_id == current_user.id else match.user_a_id)
        if person and person.is_active:
            people.append(person)
    return render_template("matches.html", people=people)


@main_bp.route("/likes/sent")
@login_required
def people_you_like():
    people = User.query.join(DiscoveryAction, DiscoveryAction.target_id == User.id).filter(
        DiscoveryAction.actor_id == current_user.id,
        DiscoveryAction.action.in_(("like", "super")),
        User.is_active.is_(True),
    ).order_by(DiscoveryAction.created_at.desc()).all()
    return render_template("discovery_likes.html", people=people, active_section="sent")


@main_bp.route("/likes/received")
@login_required
def people_who_like_you():
    people = User.query.join(DiscoveryAction, DiscoveryAction.actor_id == User.id).filter(
        DiscoveryAction.target_id == current_user.id,
        DiscoveryAction.action.in_(("like", "super")),
        User.is_active.is_(True),
    ).order_by(DiscoveryAction.created_at.desc()).all()
    return render_template("discovery_likes.html", people=people, active_section="received")


@main_bp.route("/events")
@login_required
def events():
    now = datetime.utcnow()
    active_filter = request.args.get("when", "upcoming")
    active_organiser = Event.organiser.has(User.is_active.is_(True))
    query = Event.query.filter(Event.starts_at >= now, active_organiser)
    if active_filter == "today":
        start = datetime.combine(now.date(), datetime.min.time())
        query = Event.query.filter(
            Event.starts_at >= now,
            Event.starts_at < start + timedelta(days=1),
            active_organiser,
        )
    elif active_filter == "weekend":
        if now.weekday() == 6:
            start_date = now.date() - timedelta(days=1)
        else:
            start_date = now.date() + timedelta(days=(5 - now.weekday()) % 7)
        start = datetime.combine(start_date, datetime.min.time())
        end = start + timedelta(days=2)
        query = Event.query.filter(
            Event.starts_at >= max(now, start),
            Event.starts_at < end,
            active_organiser,
        )
    elif active_filter == "mine":
        attending_event_ids = db.session.query(EventAttendance.event_id).filter(
            EventAttendance.user_id == current_user.id,
            EventAttendance.status.in_(("pending", "approved", "attending")),
        )
        query = query.filter(
            active_organiser,
            or_(Event.organiser_id == current_user.id, Event.id.in_(attending_event_ids)),
        )
    elif active_filter != "upcoming":
        active_filter = "upcoming"
    items = query.order_by(Event.starts_at).all()
    return render_template("events.html", events=items, active_filter=active_filter)


@main_bp.route("/events/<int:event_id>")
@login_required
def event_detail(event_id):
    event = db.session.get(Event, event_id)
    if not event or not event.organiser.is_active:
        return render_template("404.html"), 404
    attendance = EventAttendance.query.filter_by(event_id=event_id, user_id=current_user.id).first()
    attendees = EventAttendance.query.filter(
        EventAttendance.event_id == event_id,
        EventAttendance.status.in_(("approved", "attending")),
        EventAttendance.user.has(User.is_active.is_(True)),
    ).order_by(EventAttendance.created_at.asc()).all()
    pending_attendances = []
    if event.organiser_id == current_user.id:
        pending_attendances = EventAttendance.query.filter_by(
            event_id=event_id, status="pending"
        ).filter(EventAttendance.user.has(User.is_active.is_(True))).order_by(EventAttendance.created_at.asc()).all()
    return render_template("event_detail.html", event=event, attendance=attendance,
                           attendees=attendees, pending_attendances=pending_attendances)


@main_bp.route("/messages")
@login_required
def messages():
    inbox_conversations, archived_conversations, conversation_states = _conversation_folders(current_user.id)
    archived_view = request.args.get("folder") == "archived"
    hidden_message_ids = {
        message_id for (message_id,) in db.session.query(MessageUserState.message_id).filter_by(
            user_id=current_user.id,
            is_hidden=True,
        ).all()
    }
    return render_template(
        "messages.html",
        conversations=archived_conversations if archived_view else inbox_conversations,
        archived_view=archived_view,
        archived_count=len(archived_conversations),
        conversation_states=conversation_states,
        hidden_message_ids=hidden_message_ids,
        unread_counts=get_unread_message_counts(
            current_user.id,
            [conversation.id for conversation in (archived_conversations if archived_view else inbox_conversations)],
        ),
    )


def get_unread_message_counts(user_id, conversation_ids=None):
    return get_unread_message_counts_by_user([user_id], conversation_ids).get(user_id, {})


def get_unread_message_counts_by_user(user_ids, conversation_ids=None):
    user_ids = list(set(user_ids))
    if not user_ids:
        return {}
    query = (
        db.session.query(
            ConversationParticipant.user_id,
            Message.conversation_id,
            func.count(Message.id),
        )
        .join(Message, ConversationParticipant.conversation_id == Message.conversation_id)
        .join(User, User.id == Message.sender_id)
        .outerjoin(
            MessageUserState,
            and_(
                MessageUserState.message_id == Message.id,
                MessageUserState.user_id == ConversationParticipant.user_id,
                MessageUserState.is_hidden.is_(True),
            ),
        )
        .filter(
            ConversationParticipant.user_id.in_(user_ids),
            ConversationParticipant.is_deleted.is_(False),
            Message.sender_id != ConversationParticipant.user_id,
            Message.deleted_at.is_(None),
            User.is_active.is_(True),
            MessageUserState.id.is_(None),
            or_(
                ConversationParticipant.last_read_at.is_(None),
                Message.created_at > ConversationParticipant.last_read_at,
            ),
        )
    )
    if conversation_ids is not None:
        query = query.filter(Message.conversation_id.in_(conversation_ids))
    counts = {user_id: {} for user_id in user_ids}
    for user_id, conversation_id, count in query.group_by(
        ConversationParticipant.user_id,
        Message.conversation_id,
    ).all():
        counts[user_id][conversation_id] = count
    return counts


def _conversation_folders(user_id):
    participant_rows = ConversationParticipant.query.filter_by(user_id=user_id).all()
    conversations = {"inbox": [], "archived": []}
    states = {row.conversation_id: row for row in participant_rows}
    seen = {"inbox": set(), "archived": set()}
    for row in sorted(participant_rows, key=lambda item: item.conversation_id, reverse=True):
        if row.is_deleted:
            continue
        folder = "archived" if row.is_archived else "inbox"
        conversation = row.conversation
        participant_ids = tuple(sorted(participant.user_id for participant in conversation.participants))
        key = participant_ids if not conversation.is_group and len(participant_ids) > 1 else ("conversation", conversation.id)
        if key in seen[folder]:
            continue
        seen[folder].add(key)
        conversations[folder].append(conversation)
    return conversations["inbox"], conversations["archived"], states


@main_bp.route("/messages/<int:conversation_id>", methods=["GET", "POST"])
@login_required
def conversation(conversation_id):
    conversation = db.session.get(Conversation, conversation_id)
    participant = ConversationParticipant.query.filter_by(
        conversation_id=conversation_id,
        user_id=current_user.id,
    ).first()
    if not conversation or not participant:
        return render_template("404.html"), 404
    if request.method == "GET":
        participant.last_read_at = datetime.utcnow()
        db.session.commit()
        emit_conversation_read(current_user.id, conversation_id)
    if request.method == "POST":
        text = request.form.get("text", "").strip()
        upload = request.files.get("image")
        if text or (upload and upload.filename):
            image_url = None
            if upload and upload.filename:
                try:
                    image_url = save_image(upload, "messages")
                except InvalidImageError as error:
                    flash(str(error), "error")
                    return redirect(url_for("main.conversation", conversation_id=conversation_id))
            message = Message(conversation_id=conversation_id, sender_id=current_user.id, text=text, image=image_url)
            db.session.add(message)
            notifications = create_message_notifications(message)
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                delete_uploaded_image(image_url)
                raise
            queue_notifications(notifications)
            publish_message({
                "conversation_id": conversation_id,
                "id": message.id,
                "sender_id": current_user.id,
                "sender_name": current_user.name,
                "sender_verified": current_user.is_verified,
                "text": text,
                "image": image_url,
                "audio": None,
                "is_forwarded": message.is_forwarded,
                "created_at": message.created_at.strftime("%H:%M"),
                "created_at_iso": message.created_at.isoformat() + "Z",
            })
        return redirect(url_for("main.conversation", conversation_id=conversation_id))
    participants = [p.user for p in conversation.participants]
    other_user = next((user for user in participants if user.id != current_user.id), None)
    conversations, archived_conversations, conversation_states = _conversation_folders(current_user.id)
    states = MessageUserState.query.filter_by(user_id=current_user.id).all()
    message_states = {state.message_id: state for state in states}
    hidden_message_ids = {state.message_id for state in states if state.is_hidden}
    visible_messages = [
        message
        for message in sorted(conversation.messages, key=lambda item: item.created_at)
        if message.sender.is_active and message.id not in hidden_message_ids
    ]
    editable_message_ids = {
        message.id
        for message in visible_messages
        if message.sender_id == current_user.id
        and message.text
        and not message.deleted_at
        and message.created_at >= datetime.utcnow() - timedelta(minutes=30)
    }
    return render_template("conversation.html", conversation=conversation, participants=participants,
                           other_user=other_user, conversations=conversations,
                           archived_count=len(archived_conversations), conversation_states=conversation_states,
                           visible_messages=visible_messages, message_states=message_states,
                           hidden_message_ids=hidden_message_ids,
                           editable_message_ids=editable_message_ids,
                           unread_counts=get_unread_message_counts(
                               current_user.id,
                               [item.id for item in conversations],
                           ))


@main_bp.post("/messages/<int:conversation_id>/archive")
@login_required
def archive_conversation(conversation_id):
    participant = ConversationParticipant.query.filter_by(
        conversation_id=conversation_id,
        user_id=current_user.id,
    ).first()
    if not participant:
        return render_template("404.html"), 404
    archived = request.form.get("archived")
    if archived not in {"true", "false"}:
        abort(400)
    participant.is_archived = archived == "true"
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    flash("Chat archived." if participant.is_archived else "Chat restored to your inbox.", "success")
    return redirect(url_for("main.messages", folder="archived" if participant.is_archived else None))


@main_bp.post("/messages/<int:conversation_id>/delete")
@login_required
def delete_conversation_for_me(conversation_id):
    participant = ConversationParticipant.query.filter_by(
        conversation_id=conversation_id,
        user_id=current_user.id,
    ).first()
    if not participant:
        return render_template("404.html"), 404
    participant.is_deleted = True
    participant.is_archived = False
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    flash("Chat removed from your inbox. Other participants keep their chat history.", "success")
    return redirect(url_for("main.messages"))


@main_bp.route("/explore")
@login_required
def explore():
    posts = Post.query.join(User, Post.user_id == User.id).filter(
        Post.image.isnot(None), User.is_active.is_(True),
    ).order_by(Post.created_at.desc()).all()
    events = Event.query.filter(
        Event.starts_at >= datetime.utcnow(), Event.organiser.has(User.is_active.is_(True)),
    ).limit(6).all()
    people = User.query.filter(User.id != current_user.id, User.is_active.is_(True)).limit(8).all()
    return render_template("explore.html", posts=posts, events=events, people=people)


@main_bp.route("/notifications")
@login_required
def notifications():
    items = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).all()
    for item in items:
        item.is_read = True
    db.session.commit()
    emit_unread_counts(current_user.id)
    return render_template("notifications.html", notifications=items)


@main_bp.route("/profile")
@login_required
def profile():
    return redirect(url_for("main.user_profile", username=current_user.username))


@main_bp.route("/u/<username>")
@login_required
def user_profile(username):
    user = User.query.filter_by(username=username, is_active=True).first_or_404()
    show_follow_lists = not user.hide_follow_lists or user.id == current_user.id
    active_followers = user.followers.filter(User.is_active.is_(True))
    active_following = user.following.filter(User.is_active.is_(True))
    followers_list = active_followers.order_by(User.username.asc()).all() if show_follow_lists else []
    following_list = active_following.order_by(User.username.asc()).all() if show_follow_lists else []
    is_following = current_user.following.filter(User.id == user.id).count() > 0
    return render_template("profile.html", user=user, show_follow_lists=show_follow_lists,
                           followers_list=followers_list, following_list=following_list,
                           is_following=is_following, followers_count=active_followers.count(),
                           following_count=active_following.count())


@main_bp.route("/profile/edit", methods=["GET", "POST"])
@login_required
def profile_edit():
    if request.method == "POST":
        username = request.form.get("username", current_user.username).strip().lower().replace(" ", "")
        if not username:
            flash("Username is required.", "error")
            return render_template("profile_edit.html", username_value=username), 400
        if len(username) > 80:
            flash("Usernames can be up to 80 characters.", "error")
            return render_template("profile_edit.html", username_value=username), 400
        if User.query.filter(User.username == username, User.id != current_user.id).first():
            flash("That username is already in use.", "error")
            return render_template("profile_edit.html", username_value=username), 400

        crop_positions = {}
        for field, existing_value in (
            ("cover_position_x", current_user.cover_position_x),
            ("cover_position_y", current_user.cover_position_y),
        ):
            raw_position = request.form.get(field)
            try:
                position = existing_value if raw_position is None else int(raw_position)
            except ValueError:
                flash("Choose a valid background photo crop.", "error")
                return render_template("profile_edit.html", username_value=username), 400
            if not 0 <= position <= 100:
                flash("Choose a valid background photo crop.", "error")
                return render_template("profile_edit.html", username_value=username), 400
            crop_positions[field] = position

        avatar_url = None
        cover_url = None
        try:
            avatar_upload = request.files.get("avatar")
            if avatar_upload and avatar_upload.filename:
                avatar_url = save_image(avatar_upload, "avatars", square=True)
            cover_upload = request.files.get("cover")
            if cover_upload and cover_upload.filename:
                cover_url = save_image(cover_upload, "covers")
        except InvalidImageError as error:
            delete_uploaded_image(avatar_url)
            delete_uploaded_image(cover_url)
            flash(str(error), "error")
            return render_template("profile_edit.html"), 400
        old_avatar = current_user.avatar
        old_cover = current_user.cover
        current_user.username = username
        current_user.name = request.form.get("name", current_user.name).strip()
        current_user.bio = request.form.get("bio", "").strip()
        current_user.location = request.form.get("location", "").strip()
        current_user.occupation = request.form.get("occupation", "").strip()
        current_user.interests = request.form.get("interests", "").strip()
        current_user.purpose = request.form.get("purpose", current_user.purpose)
        current_user.discoverable = request.form.get("discoverable") == "on"
        current_user.hide_follow_lists = request.form.get("hide_follow_lists") == "on"
        current_user.cover_position_x = crop_positions["cover_position_x"]
        current_user.cover_position_y = crop_positions["cover_position_y"]
        if avatar_url:
            current_user.avatar = avatar_url
        if cover_url:
            current_user.cover = cover_url
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            delete_uploaded_image(avatar_url)
            delete_uploaded_image(cover_url)
            raise
        if avatar_url and old_avatar != avatar_url:
            delete_uploaded_image(old_avatar)
        if cover_url and old_cover != cover_url:
            delete_uploaded_image(old_cover)
        flash("Profile updated.", "success")
        return redirect(url_for("main.user_profile", username=current_user.username))
    return render_template("profile_edit.html")


@main_bp.route("/qgty")
@login_required
def admin():
    if not current_user.is_admin:
        abort(403)

    page = max(request.args.get("page", 1, type=int), 1)
    per_page = 25
    total_users = User.query.count()
    users = User.query.order_by(User.created_at.desc(), User.id.desc()).offset(
        (page - 1) * per_page,
    ).limit(per_page).all()
    user_ids = [user.id for user in users]
    activity = {
        user_id: {"posts": 0, "comments": 0, "events": 0, "messages": 0,
                  "discoveries": 0, "event_rsvps": 0, "last_activity": None}
        for user_id in user_ids
    }

    activity_sources = (
        (Post, "user_id", "posts"),
        (Comment, "user_id", "comments"),
        (Event, "organiser_id", "events"),
        (Message, "sender_id", "messages"),
        (DiscoveryAction, "actor_id", "discoveries"),
        (EventAttendance, "user_id", "event_rsvps"),
    )
    for model, owner_field, label in activity_sources:
        owner_column = getattr(model, owner_field)
        for user_id, count, latest in db.session.query(
            owner_column, func.count(model.id), func.max(model.created_at),
        ).filter(owner_column.in_(user_ids)).group_by(owner_column).all():
            activity[user_id][label] = count
            previous_latest = activity[user_id]["last_activity"]
            if latest and (previous_latest is None or latest > previous_latest):
                activity[user_id]["last_activity"] = latest

    stats = {
        "users": total_users,
        "active_users": User.query.filter_by(is_active=True).count(),
        "posts": Post.query.count(),
        "events": Event.query.count(),
    }
    return render_template(
        "admin.html",
        stats=stats,
        users=users,
        activity=activity,
        page=page,
        total_pages=max((total_users + per_page - 1) // per_page, 1),
        admin_email=current_app.config.get("ADMIN_EMAIL", "").strip().lower(),
    )


@main_bp.post("/qgty/users/<int:user_id>")
@login_required
def admin_user_action(user_id):
    if not current_user.is_admin:
        abort(403)

    user = User.query.filter_by(id=user_id).first_or_404()
    action = request.form.get("action")
    admin_email = current_app.config.get("ADMIN_EMAIL", "").strip().lower()
    protected_user = (
        user.id == current_user.id
        or (admin_email and user.email.lower() == admin_email)
    )

    if action in ("deactivate", "delete") and protected_user:
        flash("You cannot deactivate or delete your own account or the configured administrator.", "error")
        return redirect(url_for("main.admin"))

    if action == "deactivate":
        user.is_active = False
        user.is_suspended = True
        message = f"@{user.username} has been deactivated."
    elif action == "reactivate":
        user.is_active = True
        user.is_suspended = False
        message = f"@{user.username} has been reactivated."
    elif action == "verify":
        user.is_verified = True
        message = f"@{user.username} is now verified."
    elif action == "unverify":
        user.is_verified = False
        message = f"Verification was removed from @{user.username}."
    elif action == "delete":
        if request.form.get("confirmation", "").strip() != user.username:
            flash(f"Enter @{user.username} exactly to confirm permanent deletion.", "error")
            return redirect(url_for("main.admin"))
        username = user.username
        delete_user_and_content(user)
        flash(f"@{username} and their account content were permanently deleted.", "success")
        return redirect(url_for("main.admin"))
    else:
        abort(400)

    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise
    flash(message, "success")
    return redirect(url_for("main.admin"))
