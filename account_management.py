from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from media import delete_unreferenced_message_uploads, delete_uploaded_image
from models import (
    Comment,
    Conversation,
    ConversationParticipant,
    DiscoveryAction,
    Event,
    EventAttendance,
    Match,
    Message,
    MessageUserState,
    Notification,
    Post,
    PushSubscription,
    SavedPost,
    UserNote,
    comment_likes,
    followers,
    post_likes,
)


def delete_user_and_content(user):
    user_id = user.id
    post_ids = db.session.query(Post.id).filter_by(user_id=user_id)
    event_ids = db.session.query(Event.id).filter_by(organiser_id=user_id)
    owned_posts = Post.query.filter_by(user_id=user_id).all()
    owned_events = Event.query.filter_by(organiser_id=user_id).all()
    authored_comments = Comment.query.filter_by(user_id=user_id).all()
    sent_messages = Message.query.filter_by(sender_id=user_id).all()
    created_groups = Conversation.query.filter_by(is_group=True, created_by_id=user_id).all()
    uploads = [user.avatar, user.cover]
    message_image_uploads = []
    audio_uploads = []
    message_ids_to_delete = {message.id for message in sent_messages}
    uploads.extend(post.image for post in owned_posts)
    uploads.extend(event.cover for event in owned_events)
    message_image_uploads.extend(message.image for message in sent_messages)
    audio_uploads.extend(message.audio for message in sent_messages)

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
    for message in sent_messages:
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
