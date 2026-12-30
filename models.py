from datetime import datetime
import re
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from extensions import db, login_manager

followers = db.Table(
    "followers",
    db.Column("follower_id", db.Integer, db.ForeignKey("user.id"), primary_key=True),
    db.Column("followed_id", db.Integer, db.ForeignKey("user.id"), primary_key=True),
)

post_likes = db.Table(
    "post_likes",
    db.Column("user_id", db.Integer, db.ForeignKey("user.id"), primary_key=True),
    db.Column("post_id", db.Integer, db.ForeignKey("post.id"), primary_key=True),
)

comment_likes = db.Table(
    "comment_likes",
    db.Column("user_id", db.Integer, db.ForeignKey("user.id"), primary_key=True),
    db.Column("comment_id", db.Integer, db.ForeignKey("comment.id"), primary_key=True),
)


class SavedPost(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey("post.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("user_id", "post_id", name="unique_saved_post"),)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(180), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    bio = db.Column(db.Text, default="")
    location = db.Column(db.String(160), default="")
    avatar = db.Column(db.String(255), default="/static/images/avatar-1.svg")
    cover = db.Column(db.String(255), default="/static/images/cover.svg")
    cover_position_x = db.Column(db.Integer, nullable=False, default=50)
    cover_position_y = db.Column(db.Integer, nullable=False, default=50)
    purpose = db.Column(db.String(80), default="General social interaction")
    age = db.Column(db.Integer)
    occupation = db.Column(db.String(120), default="")
    interests = db.Column(db.String(255), default="")
    is_verified = db.Column(db.Boolean, default=False)
    is_admin = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_suspended = db.Column(db.Boolean, nullable=False, default=False)
    discoverable = db.Column(db.Boolean, default=True)
    hide_follow_lists = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    following = db.relationship("User", secondary=followers, primaryjoin=id == followers.c.follower_id,
                                secondaryjoin=id == followers.c.followed_id,
                                backref=db.backref("followers", lazy="dynamic"), lazy="dynamic")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class UserNote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    text = db.Column(db.String(60), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)
    user = db.relationship("User", backref=db.backref("note", uselist=False, cascade="all, delete-orphan"))
    __table_args__ = (
        db.UniqueConstraint("user_id", name="unique_user_note_user"),
        db.Index("ix_user_note_expires_at", "expires_at"),
    )


@login_manager.user_loader
def load_user(user_id):
    user = db.session.get(User, int(user_id))
    return user if user and user.is_active and not user.is_suspended else None


class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    text = db.Column(db.Text, nullable=False)
    image = db.Column(db.String(255))
    location = db.Column(db.String(160))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    author = db.relationship("User", backref="posts")
    likes = db.relationship("User", secondary=post_likes, backref="liked_posts", lazy="dynamic")
    comments = db.relationship("Comment", backref="post", lazy="dynamic", cascade="all, delete-orphan")

    @property
    def hashtags(self):
        return re.findall(r"(?<!\w)#([\w]{1,50})", self.text or "", flags=re.UNICODE)

    @property
    def active_likes_count(self):
        return self.likes.filter(User.is_active.is_(True)).count()

    @property
    def active_comments_count(self):
        return self.comments.join(User).filter(User.is_active.is_(True)).count()


class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("post.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey("comment.id", ondelete="CASCADE"), index=True)
    text = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    author = db.relationship("User")
    parent = db.relationship(
        "Comment",
        remote_side=[id],
        foreign_keys=[parent_id],
        backref=db.backref("replies", cascade="all, delete-orphan"),
    )
    likes = db.relationship("User", secondary=comment_likes, backref="liked_comments", lazy="dynamic")


class Event(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text, default="")
    category = db.Column(db.String(80), default="General")
    location = db.Column(db.String(160), default="")
    cover = db.Column(db.String(255), default="/static/images/event.svg")
    starts_at = db.Column(db.DateTime, nullable=False)
    capacity = db.Column(db.Integer, default=100)
    organiser_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    is_online = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    organiser = db.relationship("User")


class EventAttendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    status = db.Column(db.String(30), default="pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    event = db.relationship("Event", backref="attendance")
    user = db.relationship("User")
    __table_args__ = (db.UniqueConstraint("event_id", "user_id", name="unique_event_attendance"),)


class DiscoveryAction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    target_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    action = db.Column(db.String(20), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("actor_id", "target_id", name="unique_discovery_action"),)


class Match(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_a_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    user_b_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("user_a_id", "user_b_id", name="unique_match_pair"),)


class Conversation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), default="")
    is_group = db.Column(db.Boolean, default=False)
    picture = db.Column(db.String(255))
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ConversationParticipant(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("conversation.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    is_archived = db.Column(db.Boolean, nullable=False, default=False)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False)
    last_read_at = db.Column(db.DateTime)
    conversation = db.relationship("Conversation", backref="participants")
    user = db.relationship("User")


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("conversation.id"), nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    text = db.Column(db.Text, nullable=False)
    image = db.Column(db.String(255))
    audio = db.Column(db.String(255))
    edited_at = db.Column(db.DateTime)
    deleted_at = db.Column(db.DateTime)
    is_forwarded = db.Column(db.Boolean, nullable=False, default=False)
    is_pinned = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    conversation = db.relationship("Conversation", backref="messages")
    sender = db.relationship("User")


class MessageUserState(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    message_id = db.Column(db.Integer, db.ForeignKey("message.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    is_hidden = db.Column(db.Boolean, nullable=False, default=False)
    is_starred = db.Column(db.Boolean, nullable=False, default=False)
    message = db.relationship(
        "Message",
        backref=db.backref("user_states", cascade="all, delete-orphan"),
    )
    user = db.relationship("User", backref="message_states")
    __table_args__ = (
        db.UniqueConstraint("message_id", "user_id", name="unique_message_user_state"),
    )


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    type = db.Column(db.String(50), nullable=False)
    text = db.Column(db.String(255), nullable=False)
    link = db.Column(db.String(255), default="/")
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User", backref="notifications")


class PushSubscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint = db.Column(db.String(2048), nullable=False, unique=True)
    p256dh = db.Column(db.String(255), nullable=False)
    auth = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    user = db.relationship("User", backref="push_subscriptions")


