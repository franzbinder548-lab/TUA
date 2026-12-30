import json
import os
import sys
import tempfile
import base64
from datetime import datetime, timedelta, timezone
from io import BytesIO
from urllib.parse import urlsplit
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SECRET_KEY"] = "smoke-test-secret"
os.environ["RATELIMIT_ENABLED"] = "false"

from app import app
from extensions import db, socketio
from models import (User, Event, EventAttendance, Message, Post, UserNote, Comment,
                    Conversation, ConversationParticipant, Notification, PushSubscription,
                    DiscoveryAction, Match, MessageUserState)
from push_notifications import deliver_push
from PIL import Image


def main():
    with tempfile.TemporaryDirectory() as upload_directory:
        app.config.update(
            TESTING=True,
            WTF_CSRF_ENABLED=False,
            UPLOAD_FOLDER=upload_directory,
            VAPID_PUBLIC_KEY="",
            VAPID_PRIVATE_KEY="",
            VAPID_SUBJECT="",
            SMTP_HOST="",
            SMTP_USERNAME="",
            SMTP_PASSWORD="",
            SMTP_FROM="",
            PUBLIC_BASE_URL="",
        )
        run_workflow()


def image_upload(filename="test.png"):
    image = Image.new("RGB", (16, 16), "purple")
    output = BytesIO()
    image.save(output, format="PNG")
    output.seek(0)
    return output, filename


def audio_upload(filename="voice.webm", content_type="audio/webm"):
    return BytesIO(b"voice-message-data"), filename, content_type


def run_workflow():
    client = app.test_client()
    anonymous_client = app.test_client()
    second_client = app.test_client()
    third_client = app.test_client()

    landing_response = anonymous_client.get("/")
    assert landing_response.status_code == 200
    assert b"TUA" in landing_response.data and b"data-app-splash" not in landing_response.data
    for path in ("/login", "/register"):
        response = anonymous_client.get(path)
        assert response.status_code == 200 and b"TUA" in response.data, path
        assert b"images/tua-icon.svg" in response.data
        if path == "/login":
            assert b"Forgot password?" in response.data
        if path in ("/login", "/register"):
            assert b"data-toggle-password" in response.data
    manifest_response = anonymous_client.get("/static/manifest.json")
    manifest = json.loads(manifest_response.get_data(as_text=True))
    assert manifest["short_name"] == "TUA" and manifest["display"] == "standalone"
    assert any(icon["sizes"] == "192x192" for icon in manifest["icons"])
    assert any(icon["sizes"] == "512x512" and "maskable" in icon["purpose"] for icon in manifest["icons"])
    for icon_size in (192, 512):
        icon_response = anonymous_client.get(f"/static/images/tua-icon-{icon_size}.png")
        assert icon_response.status_code == 200
        assert Image.open(BytesIO(icon_response.data)).size == (icon_size, icon_size)
    service_worker_response = anonymous_client.get("/sw.js")
    assert service_worker_response.status_code == 200
    assert b"tua-shell-v4" in service_worker_response.data
    assert b'addEventListener("push"' in service_worker_response.data
    assert b'addEventListener("notificationclick"' in service_worker_response.data
    assert anonymous_client.get("/static/offline.html").status_code == 200

    response = client.post("/register", data={
        "name": "First Test User",
        "username": "first-test-user",
        "email": "first@example.test",
        "password": "test-password-123",
    }, follow_redirects=False)
    assert response.status_code == 302
    response = second_client.post("/register", data={
        "name": "Second Test User",
        "username": "second-test-user",
        "email": "second@example.test",
        "password": "test-password-123",
    }, follow_redirects=False)
    assert response.status_code == 302
    response = third_client.post("/register", data={
        "name": "Third Test User",
        "username": "third-test-user",
        "email": "third@example.test",
        "password": "test-password-123",
    }, follow_redirects=False)
    assert response.status_code == 302

    with app.app_context():
        first_user = User.query.filter_by(username="first-test-user").one()
        second_user = User.query.filter_by(username="second-test-user").one()
        third_user = User.query.filter_by(username="third-test-user").one()
        second_user_id = second_user.id
        third_user_id = third_user.id
        first_user_id = first_user.id
        assert first_user.hide_follow_lists is True

    app.config.update(
        SMTP_HOST="smtp.example.test",
        SMTP_PORT=587,
        SMTP_USERNAME="",
        SMTP_PASSWORD="",
        SMTP_USE_TLS=True,
        SMTP_FROM="TUA <no-reply@example.test>",
        PUBLIC_BASE_URL="https://tua.example.test",
    )
    assert anonymous_client.get("/forgot-password").status_code == 200
    assert anonymous_client.post("/forgot-password", data={
        "step": "username",
        "username": "first-test-user",
    }).status_code == 200
    with patch("routes.auth.smtplib.SMTP") as smtp_factory:
        response = anonymous_client.post("/forgot-password", data={
            "step": "email",
            "email": "not-the-registered-email@example.test",
        })
        assert response.status_code == 302
        smtp_factory.assert_not_called()

    assert anonymous_client.post("/forgot-password", data={
        "step": "username",
        "username": "first-test-user",
    }).status_code == 200
    smtp_connection = Mock()
    with patch("routes.auth.smtplib.SMTP") as smtp_factory:
        smtp_factory.return_value.__enter__.return_value = smtp_connection
        response = anonymous_client.post("/forgot-password", data={
            "step": "email",
            "email": "first@example.test",
        })
        assert response.status_code == 302
        smtp_factory.assert_called_once_with("smtp.example.test", 587, timeout=10)
    reset_email = smtp_connection.send_message.call_args.args[0]
    reset_link = next(
        line.strip()
        for line in reset_email.get_content().splitlines()
        if line.strip().startswith("https://tua.example.test/reset-password/")
    )
    reset_path = urlsplit(reset_link).path
    reset_password_page = anonymous_client.get(reset_path)
    assert reset_password_page.status_code == 200
    assert reset_password_page.get_data(as_text=True).count('type="password"') == 2
    assert reset_password_page.get_data(as_text=True).count("data-toggle-password") == 2
    assert anonymous_client.post(reset_path, data={
        "new_password": "reset-test-password",
        "confirm_password": "reset-test-password",
    }).status_code == 302
    assert anonymous_client.get(reset_path).status_code == 302
    with app.app_context():
        first_user = db.session.get(User, first_user_id)
        assert first_user.check_password("reset-test-password")
    assert client.post("/account/password", data={
        "current_password": "reset-test-password",
        "new_password": "test-password-123",
        "confirm_password": "test-password-123",
    }).status_code == 302
    app.config.update(
        SMTP_HOST="",
        SMTP_USERNAME="",
        SMTP_PASSWORD="",
        SMTP_FROM="",
        PUBLIC_BASE_URL="",
    )

    assert client.post("/account/password", data={
        "current_password": "incorrect-password",
        "new_password": "new-test-password",
        "confirm_password": "new-test-password",
    }).status_code == 302
    with app.app_context():
        first_user = db.session.get(User, first_user_id)
        assert first_user.check_password("test-password-123")
    assert client.post("/account/password", data={
        "current_password": "test-password-123",
        "new_password": "new-test-password",
        "confirm_password": "not-the-same-password",
    }).status_code == 302
    assert client.post("/account/password", data={
        "current_password": "test-password-123",
        "new_password": "new-test-password",
        "confirm_password": "new-test-password",
    }).status_code == 302
    with app.app_context():
        first_user = db.session.get(User, first_user_id)
        assert first_user.check_password("new-test-password")
    assert client.post("/account/password", data={
        "current_password": "new-test-password",
        "new_password": "test-password-123",
        "confirm_password": "test-password-123",
    }).status_code == 302

    assert client.get("/api/push/config").json == {"enabled": False, "public_key": ""}
    assert client.post("/api/push/subscriptions", json={}).status_code == 503
    public_key = base64.urlsafe_b64encode(b"\x04" + b"\x01" * 64).decode().rstrip("=")
    p256dh = base64.urlsafe_b64encode(b"\x04" + b"\x02" * 64).decode().rstrip("=")
    auth_key = base64.urlsafe_b64encode(b"\x03" * 16).decode().rstrip("=")
    app.config.update(
        VAPID_PUBLIC_KEY=public_key,
        VAPID_PRIVATE_KEY="test-private-key",
        VAPID_SUBJECT="mailto:test@example.test",
    )
    endpoint = "https://fcm.googleapis.com/fcm/send/test-device"
    subscription_data = {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth_key}}
    assert client.get("/api/push/config").json == {"enabled": True, "public_key": public_key}
    assert client.post("/api/push/subscriptions", json={
        "endpoint": "https://example.test/subscription",
        "keys": subscription_data["keys"],
    }).status_code == 400
    assert client.post("/api/push/subscriptions", json=subscription_data).status_code == 200
    assert client.get("/api/push/subscriptions", query_string={"endpoint": endpoint}).json == {"subscribed": True}
    assert second_client.get("/api/push/subscriptions", query_string={"endpoint": endpoint}).json == {"subscribed": False}
    with app.app_context():
        subscription = PushSubscription.query.filter_by(endpoint=endpoint).one()
        assert subscription.user_id == first_user_id
        with patch("push_notifications.webpush") as send_web_push:
            deliver_push(app, first_user_id, {"title": "TUA", "body": "Test activity", "url": "/notifications"})
            send_web_push.assert_called_once()
            assert send_web_push.call_args.kwargs["subscription_info"]["endpoint"] == endpoint
    assert second_client.delete("/api/push/subscriptions", json={"endpoint": endpoint}).status_code == 200
    with app.app_context():
        assert PushSubscription.query.filter_by(endpoint=endpoint).one().user_id == first_user_id
    assert second_client.post("/api/push/subscriptions", json=subscription_data).status_code == 200
    assert client.delete("/api/push/subscriptions", json={"endpoint": endpoint}).status_code == 200
    with app.app_context():
        assert PushSubscription.query.filter_by(endpoint=endpoint).one().user_id == second_user_id
    assert second_client.delete("/api/push/subscriptions", json={"endpoint": endpoint}).status_code == 200
    with app.app_context():
        assert PushSubscription.query.filter_by(endpoint=endpoint).first() is None
    app.config.update(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="", VAPID_SUBJECT="")

    for path in ("/home", "/discover", "/matches", "/events", "/messages", "/explore", "/notifications"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert b"mobile-app-header" not in response.data, path
        if path != "/home":
            assert b'class="home-feed-brand"' not in response.data, path
    assert client.get("/communities").status_code == 404
    assert client.post("/api/communities", json={"name": "Removed"}).status_code == 404
    home_html = client.get("/home").get_data(as_text=True)
    assert "Notes" in home_html and "24 hours" in home_html
    assert 'class="home-feed-brand"' in home_html
    assert 'data-sheet-handle' in home_html
    assert 'id="profile-post-comment-close"' not in home_html
    assert "topbar" not in home_html and "Log out" not in home_html
    response = client.post("/api/notes", json={"text": "Weekend photo walk"})
    assert response.status_code == 200
    note_text = response.json["text"]
    assert note_text in second_client.get("/home").get_data(as_text=True)
    with app.app_context():
        note = UserNote.query.filter_by(user_id=first_user.id).one()
        assert datetime.utcnow() + timedelta(hours=23) < note.expires_at < datetime.utcnow() + timedelta(hours=25)
    response = client.post("/api/notes", json={"text": "Updated thought"})
    assert response.status_code == 200
    with app.app_context():
        assert UserNote.query.filter_by(user_id=first_user.id).count() == 1
        note = UserNote.query.filter_by(user_id=first_user.id).one()
        note.expires_at = datetime.utcnow() - timedelta(seconds=1)
        db.session.commit()
    assert "Updated thought" not in second_client.get("/home").get_data(as_text=True)
    assert client.delete("/api/notes").status_code == 200
    assert client.post("/api/notes", json={"text": "x" * 61}).status_code == 400
    assert client.get("/profile", follow_redirects=True).status_code == 200
    assert client.post("/profile/edit", data={
        "name": "First Test User",
        "bio": "Test bio",
        "location": "Test location",
        "interests": "Testing",
        "occupation": "",
        "purpose": "General social interaction",
        "discoverable": "on",
        "hide_follow_lists": "on",
        "cover_position_x": "80",
        "cover_position_y": "20",
        "avatar": image_upload("avatar.png"),
        "cover": image_upload("cover.png"),
    }, content_type="multipart/form-data").status_code == 302
    assert client.post("/profile/edit", data={
        "cover_position_x": "101",
        "cover_position_y": "20",
    }).status_code == 400
    with app.app_context():
        first_user = User.query.filter_by(username="first-test-user").one()
        second_user = User.query.filter_by(username="second-test-user").one()
        avatar_url = first_user.avatar
        cover_url = first_user.cover
        assert (first_user.cover_position_x, first_user.cover_position_y) == (80, 20)
        first_user.following.append(second_user)
        db.session.commit()
        assert avatar_url.startswith("/static/uploads/avatars/")
        assert cover_url.startswith("/static/uploads/covers/")
    response = third_client.post(f"/api/users/{first_user_id}/follow")
    assert response.status_code == 200
    assert response.json["following"] is True
    profile_html = client.get("/u/first-test-user").get_data(as_text=True)
    assert avatar_url in profile_html
    assert 'data-view-picture tabindex="0" role="button"' in profile_html
    assert 'data-modal="picture-viewer"' in profile_html
    assert cover_url in profile_html
    assert "first@example.test" in profile_html
    assert 'class="profile-location"' in profile_html
    assert "<small>Location</small>" not in profile_html
    assert "object-position: 80% 20%" in profile_html
    with app.app_context():
        db.session.add_all([
            DiscoveryAction(actor_id=first_user_id, target_id=second_user_id, action="like"),
            DiscoveryAction(actor_id=third_user_id, target_id=first_user_id, action="super"),
            Match(user_a_id=min(first_user_id, second_user_id), user_b_id=max(first_user_id, second_user_id)),
        ])
        db.session.commit()
    discover_html = client.get("/discover").get_data(as_text=True)
    assert 'aria-label="Discover and connections"' in discover_html
    assert 'aria-current="page"' in discover_html
    matches_html = client.get("/matches").get_data(as_text=True)
    assert 'aria-current="page"' in matches_html
    assert "Second Test User" in matches_html
    liked_people_html = client.get("/likes/sent").get_data(as_text=True)
    assert "Second Test User" in liked_people_html
    assert 'aria-current="page"' in liked_people_html
    people_who_like_html = client.get("/likes/received").get_data(as_text=True)
    assert "Third Test User" in people_who_like_html
    assert 'aria-current="page"' in people_who_like_html
    profile_edit_html = client.get("/profile/edit").get_data(as_text=True)
    assert 'data-modal="image-crop-modal"' in profile_edit_html
    assert 'id="image-crop-zoom"' in profile_edit_html
    assert 'data-push-settings' in profile_edit_html
    assert "direct and group messages" in profile_edit_html
    assert 'data-change-password' in profile_edit_html
    assert profile_edit_html.count('type="password"') == profile_edit_html.count("data-toggle-password")
    assert 'data-confirm-account-deactivate' in profile_edit_html
    assert 'data-confirm-account-delete' in profile_edit_html
    discover_html = second_client.get("/discover").get_data(as_text=True)
    assert f'class="discover-profile-picture" src="{avatar_url}"' in discover_html
    assert 'aria-label="Dislike"' in discover_html and 'aria-label="Like"' in discover_html
    assert "Highlights" not in profile_html
    assert all(label in profile_html for label in ("Events", "Matches", "Log out"))
    assert "profile-follow-list" in profile_html
    hidden_profile_html = second_client.get("/u/first-test-user").get_data(as_text=True)
    assert "first@example.test" not in hidden_profile_html
    assert f'data-follow-user="{first_user_id}"' in hidden_profile_html
    assert "Follow" in hidden_profile_html
    assert "profile-social-stat-private" in hidden_profile_html
    assert "profile-follow-list" not in hidden_profile_html
    assert "1</strong><span>following" in hidden_profile_html
    assert "Log out" not in second_client.get("/u/first-test-user").get_data(as_text=True)
    response = client.post("/api/posts", data={
        "text": "A test photo #Testing",
        "image": image_upload(),
    }, content_type="multipart/form-data")
    assert response.status_code == 200, response.json
    post_id = response.json["id"]
    with app.app_context():
        post = db.session.get(Post, post_id)
        assert post.image and post.hashtags == ["Testing"]
        post_image = post.image
        new_post_notification = Notification.query.filter_by(
            user_id=third_user_id, type="new_post",
        ).one()
        assert new_post_notification.text == "First Test User shared a new post"
        assert new_post_notification.link == f"/home#post-{post_id}"
    assert "First Test User shared a new post" in third_client.get("/notifications").get_data(as_text=True)
    assert post_image in client.get("/home").get_data(as_text=True)
    assert post_image in client.get("/u/first-test-user").get_data(as_text=True)
    home_html = client.get("/home").get_data(as_text=True)
    assert "data-open-post-comments" in home_html and 'data-modal="profile-post-modal"' in home_html
    assert 'data-post-owner="true"' in home_html
    assert second_client.patch(f"/api/posts/{post_id}", json={"text": "Not the author"}).status_code == 403
    response = client.patch(f"/api/posts/{post_id}", json={
        "text": "Edited test caption #Updated",
        "location": "Updated location",
    })
    assert response.status_code == 200
    assert response.json["text"] == "Edited test caption #Updated"
    assert response.json["location"] == "Updated location"
    with app.app_context():
        post = db.session.get(Post, post_id)
        assert post.text == "Edited test caption #Updated"
        assert post.location == "Updated location"
    assert client.post("/api/posts", data={"text": "Text-only post"}).status_code == 400
    assert client.post("/api/posts", data={
        "text": "Invalid image",
        "image": (BytesIO(b"not an image"), "invalid.png"),
    }, content_type="multipart/form-data").status_code == 400
    assert second_client.post(f"/api/posts/{post_id}/like").status_code == 200
    response = second_client.post(f"/api/posts/{post_id}/comments", json={"text": "Test comment"})
    assert response.status_code == 200
    comment_id = response.json["id"]
    response = second_client.post(f"/api/posts/{post_id}/comments/{comment_id}/like")
    assert response.status_code == 200 and response.json == {"liked": True, "count": 1}
    assert second_client.get(f"/api/posts/{post_id}/comments").json["count"] == 1
    response = second_client.post(f"/api/posts/{post_id}/comments", json={
        "text": "Test reply", "parent_id": comment_id,
    })
    assert response.status_code == 200
    reply_id = response.json["id"]
    assert client.post(f"/api/posts/{post_id}/comments", json={
        "text": "Nested reply", "parent_id": reply_id,
    }).status_code == 400
    comments = client.get(f"/api/posts/{post_id}/comments").json
    assert comments["count"] == 2
    assert comments["comments"][0]["replies"][0]["text"] == "Test reply"
    assert comments["comments"][0]["likes"] == 1
    with app.app_context():
        activity_notifications = Notification.query.filter_by(user_id=first_user_id).all()
        assert sum(item.type == "like" for item in activity_notifications) == 1
        assert sum(item.type == "comment" for item in activity_notifications) == 2
        assert all(item.link == f"/home#post-{post_id}" for item in activity_notifications)
        assert not Notification.query.filter_by(user_id=second_user_id).count()
    assert client.post(f"/api/posts/{post_id}/like").json["liked"] is True
    assert client.post(f"/api/posts/{post_id}/comments", json={"text": "My own comment"}).status_code == 200
    with app.app_context():
        activity_notifications = Notification.query.filter_by(user_id=first_user_id).all()
        assert sum(item.type == "like" for item in activity_notifications) == 1
        assert sum(item.type == "comment" for item in activity_notifications) == 2
    assert second_client.delete(f"/api/posts/{post_id}").status_code == 403
    assert client.delete(f"/api/posts/{post_id}").json == {"ok": True}
    with app.app_context():
        assert db.session.get(Post, post_id) is None
        assert Comment.query.filter_by(post_id=post_id).count() == 0
    image_path = os.path.join(app.root_path, post_image.lstrip("/").replace("/", os.sep))
    assert not os.path.exists(image_path)

    assert third_client.post(f"/api/users/{first_user_id}/follow").json["following"] is False
    response = second_client.post(f"/api/users/{first_user_id}/follow")
    assert response.status_code == 200
    assert response.json == {"following": True, "followers": 1}
    response = second_client.post(f"/api/users/{first_user_id}/follow")
    assert response.status_code == 200
    assert response.json == {"following": False, "followers": 0}
    assert client.post(f"/api/users/{first_user_id}/follow").status_code == 400

    response = client.post("/api/events", data={
        "title": "Test Event",
        "description": "A test event with a photo.",
        "image": image_upload("event.png"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    event_id = response.json["id"]
    with app.app_context():
        event = db.session.get(Event, event_id)
        assert event.cover.startswith("/static/uploads/events/")
        event_cover = event.cover
    assert event_cover in client.get("/events").get_data(as_text=True)
    assert second_client.patch(f"/api/events/{event_id}", data={"title": "Unauthorized"}).status_code == 403
    response = client.patch(f"/api/events/{event_id}", data={
        "title": "Edited Test Event",
        "description": "Updated event details.",
        "category": "Outdoors",
        "location": "Test garden",
        "starts_at": (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
        "capacity": "35",
        "is_online": "on",
        "image": image_upload("replacement-event.png"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    assert response.json["cover"] != event_cover
    assert client.patch(f"/api/events/{event_id}", data={
        "title": "Invalid time",
        "starts_at": "not-a-date",
        "capacity": "35",
    }).status_code == 400
    with app.app_context():
        event = db.session.get(Event, event_id)
        assert event.title == "Edited Test Event"
        assert event.description == "Updated event details."
        assert event.category == "Outdoors" and event.location == "Test garden"
        assert event.capacity == 35 and event.is_online is True
        event_cover = event.cover
    assert second_client.post(f"/api/events/{event_id}/attendance", json={"status": "attending"}).json["status"] == "pending"
    with app.app_context():
        assert EventAttendance.query.filter_by(event_id=event_id, user_id=second_user_id).one().status == "pending"
    assert second_client.post(
        f"/api/events/{event_id}/attendance/{second_user_id}", json={"status": "approved"}
    ).status_code == 403
    assert client.post(f"/api/events/{event_id}/attendance/{second_user_id}", json={"status": "approved"}).json["status"] == "approved"
    event_detail = client.get(f"/events/{event_id}").get_data(as_text=True)
    assert event_cover in event_detail
    assert 'href="/u/second-test-user"' in event_detail

    response = client.post(f"/api/messages/start/{second_user_id}")
    assert response.status_code == 200
    conversation_id = response.json["id"]
    with app.app_context():
        direct_participant = ConversationParticipant.query.filter_by(
            conversation_id=conversation_id,
            user_id=second_user_id,
        ).one()
        direct_participant.is_deleted = True
        db.session.commit()
    with patch("routes.api.queue_notifications") as queue_message_notifications:
        response = client.post(f"/api/messages/{conversation_id}", data={
            "text": "Photo message",
            "image": image_upload("message.png"),
        }, content_type="multipart/form-data")
        queue_message_notifications.assert_called_once()
    assert response.status_code == 200, response.json
    with app.app_context():
        message = db.session.get(Message, response.json["id"])
        assert message.image
        message_image = message.image
        assert not ConversationParticipant.query.filter_by(
            conversation_id=conversation_id,
            user_id=second_user_id,
        ).one().is_deleted
        notification = Notification.query.filter_by(
            user_id=second_user_id, type="message",
        ).order_by(Notification.id.desc()).first()
        assert notification.text == "New message from First Test User"
        assert notification.link == f"/messages/{conversation_id}"
    unread_messages_page = second_client.get("/messages").get_data(as_text=True)
    assert 'class="conversation-row unread"' in unread_messages_page
    assert 'class="nav-badge message-nav-badge" aria-label="1 unread messages">1</b>' in unread_messages_page
    assert '<span class="conversation-unread-count" aria-label="1 unread messages">1</span>' in unread_messages_page
    conversation_page = second_client.get(f"/messages/{conversation_id}")
    assert conversation_page.status_code == 200
    assert message_image in conversation_page.get_data(as_text=True)
    assert 'class="home-feed-brand"' not in conversation_page.get_data(as_text=True)
    read_messages_page = second_client.get("/messages").get_data(as_text=True)
    assert 'class="conversation-row unread"' not in read_messages_page
    assert "conversation-unread-count" not in read_messages_page
    message_id = response.json["id"]
    edited = client.patch(f"/api/messages/{message_id}", json={"text": "Edited photo message"})
    assert edited.status_code == 200 and edited.json["text"] == "Edited photo message"
    assert second_client.patch(
        f"/api/messages/{message_id}", json={"text": "Not the sender"},
    ).status_code == 403
    assert second_client.put(
        f"/api/messages/{message_id}/star", json={"starred": True},
    ).json == {"starred": True}
    assert second_client.put(
        f"/api/messages/{message_id}/pin", json={"pinned": True},
    ).json == {"is_pinned": True}
    pinned_page_html = client.get(f"/messages/{conversation_id}").get_data(as_text=True)
    assert f'data-pinned-message-id="{message_id}"' in pinned_page_html
    assert "Pinned messages · 1" in pinned_page_html
    with app.app_context():
        assert MessageUserState.query.filter_by(
            message_id=message_id, user_id=second_user_id,
        ).one().is_starred
        assert db.session.get(Message, message_id).is_pinned
        old_message = Message(
            conversation_id=conversation_id,
            sender_id=first_user_id,
            text="Expired edit",
            created_at=datetime.utcnow() - timedelta(minutes=31),
        )
        db.session.add(old_message)
        db.session.commit()
        old_message_id = old_message.id
    assert client.patch(
        f"/api/messages/{old_message_id}", json={"text": "Too late"},
    ).status_code == 403
    assert third_client.delete(
        f"/api/messages/{message_id}", json={"scope": "everyone"},
    ).status_code == 403
    response = second_client.post(f"/api/messages/start/{third_user_id}")
    assert response.status_code == 200
    forward_conversation_id = response.json["id"]
    forwarded = second_client.post(
        f"/api/messages/{message_id}/forward",
        json={"conversation_id": forward_conversation_id},
    )
    assert forwarded.status_code == 200 and forwarded.json["is_forwarded"]
    forwarded_message_id = forwarded.json["id"]
    forwarded_page = third_client.get(f"/messages/{forward_conversation_id}")
    assert forwarded_page.status_code == 200
    assert "Edited photo message" in forwarded_page.get_data(as_text=True)
    assert "Forwarded" in forwarded_page.get_data(as_text=True)
    assert second_client.delete(
        f"/api/messages/{message_id}", json={"scope": "me"},
    ).json == {"ok": True, "scope": "me"}
    second_conversation_html = second_client.get(
        f"/messages/{conversation_id}",
    ).get_data(as_text=True)
    assert f'data-message-id="{message_id}"' not in second_conversation_html
    assert "Edited photo message" in client.get(
        f"/messages/{conversation_id}",
    ).get_data(as_text=True)
    assert client.delete(
        f"/api/messages/{message_id}", json={"scope": "everyone"},
    ).json == {"ok": True, "scope": "everyone"}
    assert "You deleted this message" in client.get(
        f"/messages/{conversation_id}",
    ).get_data(as_text=True)
    with app.app_context():
        deleted_message = db.session.get(Message, message_id)
        forwarded_message = db.session.get(Message, forwarded_message_id)
        assert deleted_message.deleted_at and deleted_message.image is None
        assert forwarded_message.image == message_image
        assert Notification.query.filter_by(
            user_id=third_user_id,
            type="message",
            link=f"/messages/{forward_conversation_id}",
        ).first()
    assert os.path.exists(os.path.join(
        app.config["UPLOAD_FOLDER"], "messages", os.path.basename(message_image),
    ))
    with patch("routes.main.queue_notifications") as queue_form_message_notifications:
        response = second_client.post(
            f"/messages/{conversation_id}",
            data={"text": "Form message"},
            follow_redirects=False,
        )
        queue_form_message_notifications.assert_called_once()
    assert response.status_code == 302
    with app.app_context():
        notification = Notification.query.filter_by(
            user_id=first_user_id, type="message",
        ).order_by(Notification.id.desc()).first()
        assert notification.text == "New message from Second Test User"

    response = client.post(f"/api/messages/{conversation_id}", data={
        "audio": audio_upload(),
    }, content_type="multipart/form-data")
    assert response.status_code == 200, response.json
    voice_message_audio = response.json["audio"]
    assert voice_message_audio.startswith("/static/uploads/messages/")
    with app.app_context():
        voice_message = db.session.get(Message, response.json["id"])
        assert voice_message.text == "" and voice_message.audio == voice_message_audio
    conversation_page = second_client.get(f"/messages/{conversation_id}")
    assert voice_message_audio in conversation_page.get_data(as_text=True)
    assert '<audio class="message-audio" controls' in conversation_page.get_data(as_text=True)

    people_response = client.get("/api/messages/people?q=third-test")
    assert people_response.status_code == 200
    assert [person["id"] for person in people_response.json] == [third_user_id]
    assert client.post("/api/messages/groups", json={
        "title": "No members", "user_ids": [],
    }).status_code == 400
    response = client.post("/api/messages/groups", json={
        "title": "Small Group", "user_ids": [second_user_id],
    })
    assert response.status_code == 200, response.json
    small_group_id = response.json["id"]
    with app.app_context():
        small_group = db.session.get(Conversation, small_group_id)
        assert small_group.is_group is True
        assert small_group.created_by_id == first_user_id
        assert {participant.user_id for participant in small_group.participants} == {
            first_user_id, second_user_id,
        }
    response = client.post(
        f"/api/messages/groups/{small_group_id}/picture",
        data={"image": image_upload("group.png")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    group_picture = response.json["picture"]
    group_page_html = client.get(f"/messages/{small_group_id}").get_data(as_text=True)
    assert 'id="image-crop-zoom"' in group_page_html
    assert "Choose and crop a square profile picture" in group_page_html
    assert group_picture in group_page_html
    assert "Manage group" in group_page_html
    assert 'data-view-picture tabindex="0" role="button"' in group_page_html
    assert f'data-modal="manage-group-modal" data-group-id="{small_group_id}"' in group_page_html
    assert "Manage group" not in second_client.get(f"/messages/{small_group_id}").get_data(as_text=True)
    assert second_client.post(
        f"/api/messages/groups/{small_group_id}/members",
        json={"user_id": third_user_id},
    ).status_code == 403
    assert second_client.post(
        f"/api/messages/groups/{small_group_id}/picture",
        data={"image": image_upload("unauthorized-group.png")},
        content_type="multipart/form-data",
    ).status_code == 403
    assert client.post(
        f"/api/messages/groups/{small_group_id}/members",
        json={"user_id": third_user_id},
    ).status_code == 200
    assert client.post(
        f"/api/messages/groups/{small_group_id}/members",
        json={"user_id": third_user_id},
    ).status_code == 409
    assert client.delete(
        f"/api/messages/groups/{small_group_id}/members/{first_user_id}"
    ).status_code == 400
    assert third_client.delete(
        f"/api/messages/groups/{small_group_id}/members/{second_user_id}"
    ).status_code == 403
    assert client.delete(
        f"/api/messages/groups/{small_group_id}/members/{third_user_id}"
    ).status_code == 200
    response = client.post(f"/api/messages/{small_group_id}", data={
        "text": "Group attachment",
        "image": image_upload("group-message.png"),
        "audio": audio_upload("group-voice.webm"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    group_message_image = response.json["image"]
    group_message_audio = response.json["audio"]
    assert second_client.delete(f"/api/messages/groups/{small_group_id}").status_code == 403
    assert client.delete(f"/api/messages/groups/{small_group_id}").json == {"ok": True}
    for upload_url in (group_picture, group_message_image, group_message_audio):
        upload_path = os.path.join(app.root_path, upload_url.lstrip("/").replace("/", os.sep))
        assert not os.path.exists(upload_path)
    with app.app_context():
        assert db.session.get(Conversation, small_group_id) is None
        assert ConversationParticipant.query.filter_by(conversation_id=small_group_id).count() == 0
        assert Message.query.filter_by(conversation_id=small_group_id).count() == 0
    response = client.post("/api/messages/groups", json={
        "title": "Weekend Crew",
        "user_ids": [second_user_id, third_user_id, second_user_id, first_user_id],
    })
    assert response.status_code == 200, response.json
    group_id = response.json["id"]
    with app.app_context():
        group = db.session.get(Conversation, group_id)
        assert group.is_group is True and group.title == "Weekend Crew"
        assert {participant.user_id for participant in group.participants} == {
            first_user_id, second_user_id, third_user_id,
        }
    group_page = client.get(f"/messages/{group_id}")
    assert group_page.status_code == 200
    assert b"Weekend Crew" in group_page.data and b"3 active members" in group_page.data
    assert b"Manage group" in group_page.data
    assert b"Manage group" not in second_client.get(f"/messages/{group_id}").data
    assert b"Manage group" not in third_client.get(f"/messages/{group_id}").data
    assert b"Weekend Crew" in client.get("/messages").data
    with patch("routes.api.queue_notifications") as queue_group_message_notifications:
        response = second_client.post(
            f"/api/messages/{group_id}",
            data={"text": "Group hello"},
        )
        queue_group_message_notifications.assert_called_once()
    assert response.status_code == 200
    with app.app_context():
        group_notifications = Notification.query.filter_by(
            type="message",
            text="New message from Second Test User",
            link=f"/messages/{group_id}",
        ).all()
        assert {notification.user_id for notification in group_notifications} == {
            first_user_id, third_user_id,
        }
    assert b"Group hello" in third_client.get(f"/messages/{group_id}").data
    response = second_client.post("/api/messages/groups", json={
        "title": "Creator Exit",
        "user_ids": [first_user_id, third_user_id],
    })
    assert response.status_code == 200
    creator_exit_group_id = response.json["id"]
    assert b"Manage group" in second_client.get(f"/messages/{creator_exit_group_id}").data
    assert b"Manage group" not in client.get(f"/messages/{creator_exit_group_id}").data
    response = client.post("/api/posts", data={
        "text": "First user's retained post",
        "image": image_upload("first-retained-post.png"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    retained_post_id = response.json["id"]
    response = second_client.post(f"/api/posts/{retained_post_id}/comments", json={
        "text": "Private account comment",
    })
    assert response.status_code == 200
    second_comment_id = response.json["id"]

    socket_first = socketio.test_client(app, flask_test_client=client)
    socket_second = socketio.test_client(app, flask_test_client=second_client)
    assert socketio.server.eio.async_mode == "threading"
    home_page = client.get("/home")
    assert home_page.status_code == 200
    assert b"socket.io.min.js" in home_page.data
    socket_first.emit("join_conversation", {"conversation_id": conversation_id})
    socket_second.emit("join_conversation", {"conversation_id": conversation_id})
    socket_first.emit("typing", {"conversation_id": conversation_id, "typing": True})
    assert any(event["name"] == "typing" for event in socket_second.get_received())
    with patch("app.queue_notifications") as queue_socket_message_notifications:
        socket_first.emit("send_message", {"conversation_id": conversation_id, "text": "Live test"})
        queue_socket_message_notifications.assert_called_once()
    live_events = socket_second.get_received()
    live_message = next(event["args"][0] for event in live_events if event["name"] == "new_message")
    assert live_message["text"] == "Live test"
    activity_event = next(event["args"][0] for event in live_events if event["name"] == "conversation_message")
    assert activity_event["unread_conversation_count"] == 1
    assert activity_event["unread_messages"] >= 1
    socket_second.emit("mark_conversation_read", {"conversation_id": conversation_id})
    read_event = next(
        event["args"][0]
        for event in socket_second.get_received()
        if event["name"] == "conversation_read"
    )
    assert read_event["unread_conversation_count"] == 0
    assert client.put(
        f"/api/messages/{live_message['id']}/pin",
        json={"pinned": True},
    ).json == {"is_pinned": True}
    assert any(event["name"] == "message_updated" for event in socket_second.get_received())
    response = client.post(f"/api/messages/{conversation_id}", data={
        "text": "HTTP live",
        "client_id": "smoke-live-id",
    })
    assert response.status_code == 200
    http_events = socket_second.get_received()
    http_message = next(
        event["args"][0]
        for event in http_events
        if event["name"] == "conversation_message"
    )
    notification_event = next(
        event["args"][0]
        for event in http_events
        if event["name"] == "notification_created"
    )
    assert http_message["text"] == "HTTP live"
    assert response.json["client_id"] == "smoke-live-id"
    assert http_message["client_id"] == "smoke-live-id"
    assert http_message["unread_conversation_count"] == 1
    assert notification_event["text"] == "New message from First Test User"
    assert notification_event["unread_notifications"] >= 1
    with app.app_context():
        notification = Notification.query.filter_by(
            user_id=second_user_id, type="message",
        ).order_by(Notification.id.desc()).first()
        assert notification.text == "New message from First Test User"
    assert client.post(
        f"/messages/{conversation_id}/archive",
        data={"archived": "true"},
    ).status_code == 302
    direct_chat_link = f'href="/messages/{conversation_id}"'
    assert direct_chat_link not in client.get("/messages").get_data(as_text=True)
    assert direct_chat_link in client.get("/messages?folder=archived").get_data(as_text=True)
    assert direct_chat_link in second_client.get("/messages").get_data(as_text=True)
    assert client.post(
        f"/messages/{conversation_id}/archive",
        data={"archived": "false"},
    ).status_code == 302
    assert client.post(
        f"/messages/{conversation_id}/delete",
    ).status_code == 302
    assert direct_chat_link not in client.get("/messages").get_data(as_text=True)
    assert direct_chat_link in second_client.get("/messages").get_data(as_text=True)
    assert second_client.post(f"/api/messages/{conversation_id}", data={
        "text": "New activity restores the chat",
    }).status_code == 200
    assert direct_chat_link in client.get("/messages").get_data(as_text=True)
    socket_first.disconnect()
    socket_second.disconnect()

    response = second_client.post("/api/posts", data={
        "text": "Private account post",
        "image": image_upload("second-post.png"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    second_post_id = response.json["id"]
    second_post_image = response.json["image"]
    assert second_client.post("/api/notes", json={"text": "Hidden account note"}).status_code == 200
    response = second_client.post("/api/events", data={
        "title": "Private account event",
        "description": "This event belongs to the account being deleted.",
        "starts_at": (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"),
        "image": image_upload("second-event.png"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    second_event_id = response.json["id"]
    with app.app_context():
        second_event_image = db.session.get(Event, second_event_id).cover
    response = second_client.post(f"/api/messages/{group_id}", data={
        "text": "Private group message",
        "image": image_upload("second-message.png"),
        "audio": audio_upload("second-voice.webm"),
    }, content_type="multipart/form-data")
    assert response.status_code == 200
    second_message_id = response.json["id"]
    second_message_image = response.json["image"]
    second_message_audio = response.json["audio"]
    with app.app_context():
        db.session.add(MessageUserState(
            message_id=second_message_id,
            user_id=second_user_id,
            is_starred=True,
        ))
        db.session.commit()
    assert second_post_image in client.get("/home").get_data(as_text=True)
    assert second_client.post("/account/deactivate", data={"password": "incorrect-password"}).status_code == 302
    assert second_client.post("/account/deactivate", data={
        "password": "test-password-123",
    }, follow_redirects=False).status_code == 302
    assert second_client.get("/home").status_code == 302
    assert client.get("/u/second-test-user").status_code == 404
    assert second_post_image not in client.get("/home").get_data(as_text=True)
    assert "Hidden account note" not in client.get("/home").get_data(as_text=True)
    assert b"Private account event" not in client.get("/events").data
    assert client.get(f"/api/posts/{retained_post_id}/comments").json["count"] == 0
    assert b"Private group message" not in client.get(f"/messages/{group_id}").data
    with app.app_context():
        deactivated_user = User.query.filter_by(id=second_user_id).one()
        assert not deactivated_user.is_active
        assert db.session.get(Post, second_post_id) is not None
        assert db.session.get(Message, second_message_id) is not None
        assert UserNote.query.filter_by(user_id=second_user_id).count() == 1

    assert second_client.post("/login", data={
        "identifier": "second-test-user",
        "password": "test-password-123",
    }).status_code == 302
    assert second_client.get("/home").status_code == 200
    assert second_post_image in client.get("/home").get_data(as_text=True)
    assert "Hidden account note" in client.get("/home").get_data(as_text=True)
    assert client.get(f"/api/posts/{retained_post_id}/comments").json["count"] == 1
    assert b"Private group message" in client.get(f"/messages/{group_id}").data

    assert second_client.post("/account/delete", data={
        "password": "test-password-123",
    }, follow_redirects=False).status_code == 302
    assert second_client.get("/home").status_code == 302
    for upload_url in (second_post_image, second_event_image, second_message_image, second_message_audio):
        upload_path = os.path.join(app.root_path, upload_url.lstrip("/").replace("/", os.sep))
        assert not os.path.exists(upload_path)
    with app.app_context():
        assert db.session.get(User, second_user_id) is None
        assert db.session.get(Post, second_post_id) is None
        assert db.session.get(Comment, second_comment_id) is None
        assert db.session.get(Message, second_message_id) is None
        assert MessageUserState.query.filter_by(
            message_id=second_message_id, user_id=second_user_id,
        ).count() == 0
        assert db.session.get(Event, second_event_id) is None
        assert UserNote.query.filter_by(user_id=second_user_id).count() == 0
        assert db.session.get(Post, retained_post_id) is not None
        assert ConversationParticipant.query.filter_by(
            conversation_id=group_id, user_id=second_user_id,
        ).count() == 0
        assert EventAttendance.query.filter_by(event_id=event_id, user_id=second_user_id).count() == 0
        assert db.session.get(Event, event_id) is not None
        assert db.session.get(User, first_user_id).following.filter(User.id == second_user_id).count() == 0
        creator_exit_group = db.session.get(Conversation, creator_exit_group_id)
        assert creator_exit_group.created_by_id == first_user_id
        assert ConversationParticipant.query.filter_by(
            conversation_id=creator_exit_group_id, user_id=second_user_id,
        ).count() == 0
    assert client.get(f"/api/posts/{retained_post_id}/comments").json["count"] == 0
    messages_page = client.get("/messages").get_data(as_text=True)
    assert 'data-conversation-name="Account unavailable"' in messages_page
    assert "This account is no longer available" in messages_page
    unavailable_conversation_page = client.get(f"/messages/{conversation_id}").get_data(as_text=True)
    assert "Account unavailable" in unavailable_conversation_page

    assert client.post("/logout").status_code == 302
    assert client.get("/home").status_code == 302
    assert client.post("/login", data={
        "identifier": "first-test-user",
        "password": "test-password-123",
    }).status_code == 302
    assert client.post("/logout").status_code == 302
    assert client.post("/login", data={
        "identifier": "first@example.test",
        "password": "test-password-123",
    }).status_code == 302
    assert client.get("/home").status_code == 200
    assert client.post("/profile/edit", data={"username": "New-First-User"}).status_code == 302
    with app.app_context():
        assert User.query.filter_by(id=first_user_id).one().username == "new-first-user"
    assert client.get("/u/new-first-user").status_code == 200
    duplicate_username_response = client.post("/profile/edit", data={"username": "third-test-user"})
    assert duplicate_username_response.status_code == 400
    assert b"That username is already in use." in duplicate_username_response.data
    original_admin_email = app.config["ADMIN_EMAIL"]
    app.config["ADMIN_EMAIL"] = "first@example.test"
    promotion = app.test_cli_runner().invoke(args=["promote-admin"])
    assert promotion.exit_code == 0, promotion.output
    app.config["ADMIN_EMAIL"] = original_admin_email
    with app.app_context():
        first_user = User.query.filter_by(id=first_user_id).one()
        assert first_user.username == "new-first-user" and first_user.is_admin
    assert third_client.get("/qgty").status_code == 403
    assert client.get("/admin").status_code == 404
    admin_response = client.get("/qgty")
    assert admin_response.status_code == 200
    admin_page = admin_response.get_data(as_text=True)
    assert "Registered users" in admin_page
    assert "first@example.test" in admin_page
    assert "posts" in admin_page and "comments" in admin_page
    with app.app_context():
        third_user = db.session.get(User, third_user_id)
        third_username = third_user.username
    assert third_client.post(f"/qgty/users/{third_user_id}", data={
        "action": "deactivate",
    }).status_code == 403
    assert client.post(f"/qgty/users/{third_user_id}", data={
        "action": "deactivate",
    }).status_code == 302
    with app.app_context():
        third_user = db.session.get(User, third_user_id)
        assert not third_user.is_active and third_user.is_suspended
    with third_client.session_transaction() as browser_session:
        browser_session.clear()
    suspended_login = third_client.post("/login", data={
        "identifier": "third-test-user",
        "password": "test-password-123",
    })
    assert suspended_login.status_code == 403
    assert b"suspended" in suspended_login.data
    assert client.post(f"/qgty/users/{third_user_id}", data={
        "action": "reactivate",
    }).status_code == 302
    assert third_client.post("/login", data={
        "identifier": "third-test-user",
        "password": "test-password-123",
    }).status_code == 302
    assert client.post(f"/qgty/users/{third_user_id}", data={
        "action": "verify",
    }).status_code == 302
    with app.app_context():
        assert db.session.get(User, third_user_id).is_verified
    assert client.post(f"/qgty/users/{third_user_id}", data={
        "action": "unverify",
    }).status_code == 302
    assert client.post(f"/qgty/users/{third_user_id}", data={
        "action": "delete",
        "confirmation": "not-the-username",
    }).status_code == 302
    with app.app_context():
        assert db.session.get(User, third_user_id) is not None
    assert client.post(f"/qgty/users/{third_user_id}", data={
        "action": "delete",
        "confirmation": third_username,
    }).status_code == 302
    with app.app_context():
        assert db.session.get(User, third_user_id) is None
    print("Smoke test passed")


if __name__ == "__main__":
    main()
