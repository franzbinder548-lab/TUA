# TUA

TUA is a modular Flask social discovery platform with responsive HTML, CSS, and vanilla JavaScript.

## Run locally

```powershell
python -m pip install -r requirements.txt
python -m flask --app app db upgrade
python app.py
```

Open http://127.0.0.1:5000.

The first launch creates an empty local SQLite database. Register an account to begin; the application does not add demo users or sample content.

## Production configuration

Set environment variables from `.env.example` before deployment:

- `SECRET_KEY`: a strong random value
- `DATABASE_URL`: a PostgreSQL URL for production
- `ADMIN_EMAIL`: the designated admin account email; promote its existing account with `python -m flask --app app promote-admin`
- `REDIS_URL`: a managed Redis URL for shared Flask-Limiter storage; the in-memory backend is only a local fallback
- `SOCKETIO_MESSAGE_QUEUE`: set to the Redis URL only when running multiple Heroku web dynos/processes; leave unset for the single-process deployment
- `UPLOAD_FOLDER`: writable media storage location
- `RATELIMIT_ENABLED`: set to `true` to enforce limits
- `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, and `VAPID_SUBJECT`: configure Web Push for opt-in device notifications. The private key should be stored outside source control.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`, and `SMTP_FROM`: configure secure password-reset email delivery.
- `PUBLIC_BASE_URL`: the canonical app URL used in password reset links (for example, `https://tua.example.com`).

The application includes SQLAlchemy models and Flask-Migrate support. Heroku runs pending migrations in the `release` phase before starting the new web release. Back up the production database before deploying any pending migration. For other hosts, run `python -m flask --app app db upgrade` against the production `DATABASE_URL` before starting the updated app. Use a persistent PostgreSQL database for production; SQLite files on Heroku dynos are ephemeral and are not shared across dynos. The Procfile runs a single Gunicorn `gthread` worker with 100 threads to support Flask-SocketIO's threading mode and long-lived WebSockets. Authenticated pages connect for live message previews, unread counts, and notifications; Socket.IO events are broadcast across dynos when `SOCKETIO_MESSAGE_QUEUE` is configured. Redis provides shared rate-limit state when `REDIS_URL` is configured; if Redis is unavailable, Flask-Limiter falls back to in-memory limits, which are per-process until Redis recovers. Configure `SOCKETIO_MESSAGE_QUEUE` only when scaling Socket.IO across multiple dynos/processes.

After the configured admin account is registered and the database is migrated, run `python -m flask --app app promote-admin` once to grant it administrator access. The app does not grant admin privileges automatically during startup.

The `.python-version` file targets Python 3.12; validate the pinned dependency set before moving the runtime to a newer Python release.

### Device push notifications

Generate a VAPID key pair with the `vapid --gen` command installed by `pywebpush` from an ignored `instance` directory. Run `vapid --applicationServerKey` there to obtain the public key. Keep the private key in a protected file or secret store, and set the three VAPID variables before starting the app. `VAPID_PUBLIC_KEY` must be the URL-safe Base64 public application-server key, `VAPID_PRIVATE_KEY` may be the private key file path, and `VAPID_SUBJECT` must be a contact URI such as `mailto:admin@example.com`. The browser asks permission only when a user enables notifications in **Edit profile → Push notifications**. Device push requires HTTPS in production; localhost is allowed for development.

Run `python -m flask --app app db upgrade` to create the push-subscription table on an existing installation.

Forgot-password requests use an email link that expires after one hour and becomes invalid after use. Configure SMTP and `PUBLIC_BASE_URL` for password recovery; entering a matching username and email alone never grants account access.

## Feature status

The implementation provides working email-or-username login and logout, email-verified password resets and signed-in password changes, profiles with background photos and follower/following counts plus optional private lists, reversible account deactivation that hides retained content until next login, permanent account deletion of authored content, 24-hour notes, photo posts with likes and threaded comments from the feed and profile, event photo uploads and organiser editing, attendance requests with organiser approval and attendee profiles, profile-photo discovery with like/dislike actions, direct and searchable group messages with photo uploads and creator-managed photos and membership, in-app notifications and opt-in device push alerts, an admin dashboard for registered-user activity, account suspension, verification, and permanent account deletion, installable TUA PWA assets with offline shell support, responsive themes, and CSRF protection. Explore remains available for discovering people, events, and photos.

Run `python -m flask --app app db upgrade` after updating an existing installation so its database includes new schema changes. The latest migration adds the account-suspension flag used by admin moderation. The Communities removal migration drops its tables and stored data; export any community data you need before upgrading.

End-to-end private messaging encryption is represented as infrastructure work and is not implemented or claimed as independently verified. Third-party media storage and push providers require environment-specific credentials.
