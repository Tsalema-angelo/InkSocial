import re
import importlib
from datetime import datetime, timedelta
from hashlib import sha256

import pytest
from email_validator import EmailNotValidError
from werkzeug.security import generate_password_hash

from app import create_app
from config import Config, db
from models import (
    AuthToken,
    Comment,
    CommentLike,
    ContactMessage,
    Notification,
    Post,
    PostLike,
    SavedPost,
    Signalement,
    SubscriptionPayment,
    SubscriptionPlan,
    User,
    UserSubscription,
)
from utils import security


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "tests-only-secret-key"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    MAIL_SUPPRESS_SEND = True
    EMAIL_VALIDATION_CHECK_DELIVERABILITY = False


@pytest.fixture()
def app():
    application = create_app(TestConfig)
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def csrf_from(client, path):
    response = client.get(path)
    match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
    assert match, response.data.decode("utf-8")
    return match.group(1).decode("utf-8")


def create_verified_user(email="member@example.com", role="user"):
    user = User(
        email=email,
        password=generate_password_hash("SecurePassword1!"),
        email_verified=True,
        is_active=True,
        role=role,
    )
    db.session.add(user)
    db.session.commit()
    return user


def test_register_rejects_invalid_email_and_password(client):
    token = csrf_from(client, "/auth/inscription")
    response = client.post(
        "/auth/inscription",
        data={"csrf_token": token, "email": "not-an-email", "password": "short", "password_confirm": "short"},
    )
    assert response.status_code == 200
    assert b"adresse e-mail" in response.data


def test_domain_without_mx_is_rejected(app, monkeypatch):
    def domain_failure(*args, **kwargs):
        raise EmailNotValidError("The domain does not accept email")

    monkeypatch.setattr(security, "validate_email", domain_failure)
    with app.app_context(), pytest.raises(ValueError, match="domaine est invalide"):
        security.normalize_and_validate_email("person@domain-does-not-exist.example")


def test_register_requires_unique_email_and_confirmation(client, app, monkeypatch):
    sent = {}
    auth_routes = importlib.import_module("routes.auth")
    monkeypatch.setattr(auth_routes, "_send_verification", lambda user, raw: sent.setdefault("token", raw) or True)
    token = csrf_from(client, "/auth/inscription")
    response = client.post(
        "/auth/inscription",
        data={
            "csrf_token": token,
            "email": "new@example.com",
            "password": "SecurePassword1!",
            "password_confirm": "SecurePassword1!",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="new@example.com").one()
        assert not user.email_verified
        assert AuthToken.query.filter_by(user_id=user.id, purpose="verify_email").count() == 1

    duplicate_csrf = csrf_from(client, "/auth/inscription")
    duplicate = client.post(
        "/auth/inscription",
        data={
            "csrf_token": duplicate_csrf,
            "email": "new@example.com",
            "password": "SecurePassword1!",
            "password_confirm": "SecurePassword1!",
        },
    )
    assert b"d\xc3\xa9j\xc3\xa0 utilis\xc3\xa9e" in duplicate.data

    verify_csrf = csrf_from(client, f"/auth/verifier-email/{sent['token']}")
    confirmed = client.post(
        f"/auth/verifier-email/{sent['token']}", data={"csrf_token": verify_csrf}
    )
    assert confirmed.status_code == 302
    reused = client.get(f"/auth/verifier-email/{sent['token']}")
    assert reused.status_code == 400


def test_expired_confirmation_token_is_rejected(client, app):
    with app.app_context():
        user = create_verified_user("expired@example.com")
        user.email_verified = False
        token = AuthToken(
            user_id=user.id,
            purpose="verify_email",
            token_hash=sha256(b"expired").hexdigest(),
            expires_at=datetime.utcnow() - timedelta(seconds=1),
        )
        db.session.add(token)
        db.session.commit()
    response = client.get("/auth/verifier-email/expired")
    assert response.status_code == 400


def test_login_generic_failures_and_role_redirect(client, app):
    with app.app_context():
        create_verified_user("admin@example.com", role="admin")
        pending = create_verified_user("pending@example.com")
        pending.email_verified = False
        db.session.commit()
    token = csrf_from(client, "/auth/connexion")
    bad = client.post(
        "/auth/connexion",
        data={"csrf_token": token, "email": "missing@example.com", "password": "bad"},
    )
    assert b"Connexion impossible" in bad.data
    pending_token = csrf_from(client, "/auth/connexion")
    pending_response = client.post(
        "/auth/connexion",
        data={"csrf_token": pending_token, "email": "pending@example.com", "password": "SecurePassword1!"},
    )
    assert b"Connexion impossible" in pending_response.data
    valid_token = csrf_from(client, "/auth/connexion")
    logged_in = client.post(
        "/auth/connexion",
        data={"csrf_token": valid_token, "email": "admin@example.com", "password": "SecurePassword1!"},
    )
    assert logged_in.status_code == 302
    assert logged_in.headers["Location"].endswith("/admin/")


def test_reset_is_single_use_and_invalidates_existing_session(client, app, monkeypatch):
    sent = {}
    auth_routes = importlib.import_module("routes.auth")
    monkeypatch.setattr(auth_routes, "_send_reset", lambda user, raw: sent.setdefault("token", raw) or True)
    with app.app_context():
        user = create_verified_user("reset@example.com")
        original_version = user.token_version
    csrf = csrf_from(client, "/auth/mot-de-passe-oublie")
    requested = client.post(
        "/auth/mot-de-passe-oublie", data={"csrf_token": csrf, "email": "reset@example.com"}
    )
    assert requested.status_code == 302
    assert requested.headers["Location"].endswith("/auth/mot-de-passe-oublie/confirmation")
    confirmation = client.get(requested.headers["Location"])
    assert b"Si cette adresse correspond" in confirmation.data
    assert b"30 minutes" in confirmation.data
    assert b"Spam" in confirmation.data
    reset_csrf = csrf_from(client, f"/auth/reinitialiser-mot-de-passe/{sent['token']}")
    response = client.post(
        f"/auth/reinitialiser-mot-de-passe/{sent['token']}",
        data={"csrf_token": reset_csrf, "password": "AnotherPassword2!", "password_confirm": "AnotherPassword2!"},
    )
    assert response.status_code == 302
    assert client.get(f"/auth/reinitialiser-mot-de-passe/{sent['token']}").status_code == 400
    with app.app_context():
        user = User.query.filter_by(email="reset@example.com").one()
        assert user.token_version == original_version + 1
    login_csrf = csrf_from(client, "/auth/connexion")
    new_login = client.post(
        "/auth/connexion",
        data={"csrf_token": login_csrf, "email": "reset@example.com", "password": "AnotherPassword2!"},
    )
    assert new_login.status_code == 302
    assert new_login.headers["Location"].endswith("/profil/")
    assert client.get("/profil/").status_code == 200


def test_reset_confirmation_handles_smtp_failure_without_success_claim(client, app, monkeypatch):
    auth_routes = importlib.import_module("routes.auth")
    monkeypatch.setattr(auth_routes, "_send_reset", lambda user, raw: False)
    with app.app_context():
        create_verified_user("smtp-failure@example.com")
    csrf = csrf_from(client, "/auth/mot-de-passe-oublie")
    requested = client.post(
        "/auth/mot-de-passe-oublie",
        data={"csrf_token": csrf, "email": "smtp-failure@example.com"},
    )
    confirmation = client.get(requested.headers["Location"])
    assert "ne pouvons pas confirmer l’envoi".encode("utf-8") in confirmation.data
    assert b"Si cette adresse correspond" not in confirmation.data


def test_reset_confirmation_is_neutral_for_unknown_email(client):
    csrf = csrf_from(client, "/auth/mot-de-passe-oublie")
    requested = client.post(
        "/auth/mot-de-passe-oublie",
        data={"csrf_token": csrf, "email": "unknown@example.com"},
    )
    confirmation = client.get(requested.headers["Location"])
    assert b"Si cette adresse correspond" in confirmation.data
    assert b"unknown@example.com" not in confirmation.data


def test_expired_reset_token_is_rejected(client, app):
    with app.app_context():
        user = create_verified_user("expired-reset@example.com")
        db.session.add(
            AuthToken(
                user_id=user.id,
                purpose="reset_password",
                token_hash=sha256(b"expired-reset").hexdigest(),
                expires_at=datetime.utcnow() - timedelta(seconds=1),
            )
        )
        db.session.commit()
    assert client.get("/auth/reinitialiser-mot-de-passe/expired-reset").status_code == 400


def test_logout_requires_post_and_csrf(client, app):
    with app.app_context():
        user = create_verified_user("logout@example.com")
        user_id = user.id
        token_version = user.token_version
    with client.session_transaction() as browser_session:
        browser_session["user_id"] = user_id
        browser_session["auth_version"] = token_version
    assert client.get("/auth/deconnexion").status_code == 405
    csrf = csrf_from(client, "/")
    response = client.post("/auth/deconnexion", data={"csrf_token": csrf})
    assert response.status_code == 302
    with client.session_transaction() as browser_session:
        assert "user_id" not in browser_session


def test_unauthenticated_message_page_redirects_to_existing_login_route(client):
    response = client.get("/message/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/auth/connexion")


def test_admin_can_delete_contact_message_with_csrf_and_sees_pending_badge(client, app):
    with app.app_context():
        admin = create_verified_user("contact-admin@example.com", role="admin")
        admin_id = admin.id
        contact_message = ContactMessage(
            name="Client Contact",
            email="client@example.com",
            subject="general",
            message="Besoin d'aide.",
        )
        db.session.add(contact_message)
        db.session.commit()
        message_id = contact_message.id

    with client.session_transaction() as browser_session:
        browser_session["user_id"] = admin_id
        browser_session["auth_version"] = 0

    page = client.get("/admin/contact-messages")
    assert page.status_code == 200
    assert b"Messages contact" in page.data
    assert b"fa-trash" in page.data
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode("utf-8")

    rejected = client.post(f"/admin/contact-messages/{message_id}/delete", data={})
    assert rejected.status_code == 302
    with app.app_context():
        assert db.session.get(ContactMessage, message_id) is not None

    deleted = client.post(
        f"/admin/contact-messages/{message_id}/delete",
        data={"csrf_token": csrf},
    )
    assert deleted.status_code == 302
    with app.app_context():
        assert db.session.get(ContactMessage, message_id) is None


def test_admin_can_delete_user_and_its_dependencies(client, app):
    with app.app_context():
        admin = create_verified_user("delete-admin@example.com", role="admin")
        member = create_verified_user("delete-member@example.com")
        other_member = create_verified_user("other-member@example.com")
        admin_id = admin.id
        member_id = member.id

        member_post = Post(user_id=member_id, contenu="Publication à supprimer")
        other_post = Post(user_id=other_member.id, contenu="Publication à conserver")
        db.session.add_all([member_post, other_post])
        db.session.flush()

        member_comment = Comment(
            user_id=member_id,
            post_id=other_post.id,
            contenu="Commentaire à supprimer",
        )
        db.session.add(member_comment)
        db.session.flush()

        plan = SubscriptionPlan(
            nom="Suppression test",
            prix=10,
            duree=30,
            niveau_visibilite="standard",
            priorite_affichage=3,
        )
        db.session.add(plan)
        db.session.flush()
        subscription = UserSubscription(user_id=member_id, plan_id=plan.id)
        db.session.add(subscription)
        db.session.flush()

        db.session.add_all([
            AuthToken(
                user_id=member_id,
                purpose="verify_email",
                token_hash=sha256(b"delete-member-token").hexdigest(),
                expires_at=datetime.utcnow() + timedelta(hours=1),
            ),
            SubscriptionPayment(souscription_id=subscription.id, montant=10),
            PostLike(user_id=member_id, post_id=other_post.id),
            SavedPost(user_id=member_id, post_id=other_post.id),
            CommentLike(user_id=member_id, comment_id=member_comment.id),
            Notification(
                recipient_id=member_id,
                actor_id=admin_id,
                type="system",
                content="Notification reçue",
            ),
            Notification(
                recipient_id=admin_id,
                actor_id=member_id,
                type="system",
                content="Notification envoyée",
            ),
            Signalement(
                utilisateur_id=member_id,
                type_contenu="post",
                motif="test",
            ),
            Signalement(
                utilisateur_id=admin_id,
                traite_par_id=member_id,
                type_contenu="post",
                motif="test",
            ),
        ])
        contact_message = ContactMessage(
            name="Client",
            email="client@example.com",
            subject="general",
            message="Question",
            responded_by_id=member_id,
        )
        db.session.add(contact_message)
        db.session.commit()
        contact_message_id = contact_message.id

    with client.session_transaction() as browser_session:
        browser_session["user_id"] = admin_id
        browser_session["auth_version"] = 0

    csrf = csrf_from(client, "/utilisateur/utilisateur")
    deleted = client.post(
        f"/utilisateur/{member_id}/supprimer", data={"csrf_token": csrf}
    )
    assert deleted.status_code == 302

    with app.app_context():
        assert db.session.get(User, member_id) is None
        assert AuthToken.query.filter_by(user_id=member_id).count() == 0
        assert Post.query.filter_by(user_id=member_id).count() == 0
        assert Comment.query.filter_by(user_id=member_id).count() == 0
        assert PostLike.query.filter_by(user_id=member_id).count() == 0
        assert SavedPost.query.filter_by(user_id=member_id).count() == 0
        assert CommentLike.query.filter_by(user_id=member_id).count() == 0
        assert UserSubscription.query.filter_by(user_id=member_id).count() == 0
        assert SubscriptionPayment.query.count() == 0
        assert Notification.query.filter_by(recipient_id=member_id).count() == 0
        sent_notification = Notification.query.filter_by(recipient_id=admin_id).one()
        assert sent_notification.actor_id is None
        assert Signalement.query.filter_by(utilisateur_id=member_id).count() == 0
        assert Signalement.query.filter_by(utilisateur_id=admin_id).one().traite_par_id is None
        assert db.session.get(ContactMessage, contact_message_id).responded_by_id is None


def test_admin_user_deletion_requires_csrf_and_cannot_target_an_admin(client, app):
    with app.app_context():
        admin = create_verified_user("protected-admin@example.com", role="admin")
        member = create_verified_user("protected-member@example.com")
        admin_id = admin.id
        member_id = member.id

    with client.session_transaction() as browser_session:
        browser_session["user_id"] = admin_id
        browser_session["auth_version"] = 0

    rejected = client.post(f"/utilisateur/{member_id}/supprimer", data={})
    assert rejected.status_code == 302
    with app.app_context():
        assert db.session.get(User, member_id) is not None

    csrf = csrf_from(client, "/utilisateur/utilisateur")
    protected = client.post(
        f"/utilisateur/{admin_id}/supprimer", data={"csrf_token": csrf}
    )
    assert protected.status_code == 302
    with app.app_context():
        assert db.session.get(User, admin_id) is not None
