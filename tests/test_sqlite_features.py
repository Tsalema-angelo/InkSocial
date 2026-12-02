"""Couverture fonctionnelle de l'application après la migration MySQL -> SQLite.

Ces tests utilisent une base SQLite isolée (en mémoire, partagée entre les
threads avec StaticPool pour Flask-SocketIO) et vérifient que les
fonctionnalités métier restent intactes avec le nouveau dialecte.
"""

import io
import re
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from werkzeug.security import generate_password_hash

from app import create_app
from config import Config, db
from models import (
    Comment,
    CommentLike,
    Conversation,
    Message,
    Notification,
    Post,
    PostLike,
    Profile,
    SubscriptionPayment,
    SubscriptionPlan,
    User,
    UserSubscription,
    VerificationTatoueur,
)
from realtime import socketio


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "sqlite-migration-tests-only"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    # Le client de test Socket.IO exécute les handlers dans un autre thread :
    # StaticPool garantit que tout le monde voit la même base en mémoire.
    SQLALCHEMY_ENGINE_OPTIONS = {
        "poolclass": StaticPool,
        "connect_args": {"check_same_thread": False},
    }
    MAIL_SUPPRESS_SEND = True
    EMAIL_VALIDATION_CHECK_DELIVERABILITY = False


@pytest.fixture()
def app(tmp_path):
    application = create_app(TestConfig)
    application.static_folder = str(tmp_path / "static")
    application.instance_path = str(tmp_path / "instance")
    with application.app_context():
        db.create_all()
        try:
            yield application
        finally:
            db.session.remove()
            db.drop_all()
            db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


def csrf_from(client, path):
    response = client.get(path)
    match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
    assert match, response.data.decode("utf-8")
    return match.group(1).decode("utf-8")


def make_user(
    email,
    pseudo=None,
    role="user",
    tattooer=False,
    verified=False,
    password="SecurePassword1!",
):
    pseudo = pseudo or email.split("@")[0]
    user = User(
        email=email,
        password=generate_password_hash(password),
        email_verified=True,
        is_active=True,
        role=role,
    )
    db.session.add(user)
    db.session.flush()
    profile = Profile(
        user_id=user.id,
        name=pseudo.replace("_", " ").title(),
        pseudo=pseudo,
        profession="Tatoueur" if tattooer else "Passionné de tatouage",
        est_tatoueur=tattooer,
        est_verifie=verified,
        publications_gratuites_utilisees=0,
    )
    db.session.add(profile)
    db.session.commit()
    # On renvoie des valeurs immuables : un commit ultérieur dans le même test
    # expirerait les attributs de l'instance ORM et rendrait le login impossible.
    return SimpleNamespace(
        id=user.id,
        token_version=user.token_version,
        profile_id=profile.id,
        email=email,
        role=role,
    )


def login(client, user):
    with client.session_transaction() as browser_session:
        browser_session["user_id"] = user.id
        browser_session["auth_version"] = user.token_version


def png_upload(filename="image.png"):
    return (io.BytesIO(b"\x89PNG\r\n\x1a\nsqlite-test-image"), filename)


def test_sqlite_pragmas_decimal_and_foreign_keys(app):
    with app.app_context():
        with db.engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
            assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000

        make_user("numeric@example.com")
        plan = SubscriptionPlan(
            nom="Montant exact",
            prix=Decimal("12345.67"),
            duree=30,
            niveau_visibilite="standard",
            priorite_affichage=3,
            actif=True,
        )
        db.session.add(plan)
        db.session.commit()
        assert db.session.get(SubscriptionPlan, plan.id).prix == Decimal("12345.67")

        with pytest.raises(IntegrityError):
            db.session.add(Post(user_id=999_999, contenu="Publication orpheline"))
            db.session.commit()
        db.session.rollback()


def test_login_logout_and_profile_update(client, app):
    with app.app_context():
        user = make_user("member@example.com", pseudo="member")

    token = csrf_from(client, "/auth/connexion")
    logged_in = client.post(
        "/auth/connexion",
        data={
            "csrf_token": token,
            "email": "member@example.com",
            "password": "SecurePassword1!",
        },
    )
    assert logged_in.status_code == 302
    assert client.get("/profil/").status_code == 200
    assert client.get(f"/profil/utilisateur/{user.id}").status_code == 200

    edit_token = csrf_from(client, "/profil/modifier")
    updated = client.post(
        "/profil/modifier",
        data={
            "csrf_token": edit_token,
            "name": "Nouveau Nom",
            "pseudo": "member",
            "address": "Antananarivo",
            "profession": "Artiste",
            "specialites": "Realisme",
            "biographie": "Bio mise à jour sous SQLite.",
            "localisation": "Tana",
        },
    )
    assert updated.status_code == 302
    with app.app_context():
        profile = Profile.query.filter_by(user_id=user.id).one()
        assert profile.name == "Nouveau Nom"
        assert profile.localisation == "Tana"
        assert profile.biographie == "Bio mise à jour sous SQLite."

    logout_token = csrf_from(client, "/")
    logged_out = client.post("/auth/deconnexion", data={"csrf_token": logout_token})
    assert logged_out.status_code == 302
    with client.session_transaction() as browser_session:
        assert "user_id" not in browser_session


def test_posts_comments_likes_and_notifications(client, app):
    with app.app_context():
        author = make_user(
            "author@example.com", pseudo="author", tattooer=True, verified=True
        )
        reader = make_user("reader@example.com", pseudo="reader")
        author_id, reader_id = author.id, reader.id

    login(client, author)
    created = client.post(
        "/feed/create",
        data={"contenu": "Première publication SQLite", "localisation": "Tana"},
    )
    assert created.status_code == 302
    with app.app_context():
        post = Post.query.one()
        post_id = post.id
        assert post.contenu == "Première publication SQLite"

    login(client, reader)
    assert client.post(f"/feed/like/{post_id}").status_code == 302
    assert client.post(
        f"/feed/comment/{post_id}", data={"contenu": "Super travail !"}
    ).status_code == 302
    with app.app_context():
        comment = Comment.query.one()
        comment_id = comment.id
        assert PostLike.query.filter_by(post_id=post_id, user_id=reader_id).count() == 1
        assert Comment.query.filter_by(post_id=post_id).count() == 1
        assert (
            Notification.query.filter_by(
                recipient_id=author_id, actor_id=reader_id
            ).count()
            == 2
        )

    login(client, author)
    assert client.post(f"/feed/comment/{comment_id}/like").status_code == 302
    with app.app_context():
        assert (
            CommentLike.query.filter_by(comment_id=comment_id, user_id=author_id).count()
            == 1
        )
        assert (
            Notification.query.filter_by(
                recipient_id=reader_id, actor_id=author_id, type="like"
            ).count()
            == 1
        )


def test_subscription_payment_validation_and_subscription_status(client, app):
    with app.app_context():
        admin = make_user("payment-admin@example.com", role="admin")
        tattooer = make_user(
            "payment-tattooer@example.com",
            pseudo="paymenttattooer",
            tattooer=True,
            verified=True,
        )
        plan = SubscriptionPlan(
            nom="Premium SQLite",
            prix=Decimal("15000.00"),
            duree=30,
            niveau_visibilite="premium",
            priorite_affichage=1,
            numero_mvola="0320000000",
            numero_orange_money="0330000000",
            numero_airtel_money="0340000000",
            actif=True,
        )
        db.session.add(plan)
        db.session.commit()
        plan_id, admin_id = plan.id, admin.id

    login(client, tattooer)
    payment_page = client.get(f"/abonement/offres/{plan_id}/paiement")
    assert payment_page.status_code == 200
    submitted = client.post(
        f"/abonement/offres/{plan_id}/paiement",
        data={
            "mode_paiement": "MVola",
            "reference_paiement": "REF-SQLITE-1",
            "preuve_paiement": png_upload("preuve.png"),
        },
        content_type="multipart/form-data",
    )
    assert submitted.status_code == 302
    with app.app_context():
        payment = SubscriptionPayment.query.one()
        payment_id = payment.id
        assert payment.statut == "attente"
        assert payment.souscription.statut == "attente"
        assert payment.montant == Decimal("15000.00")
        assert payment.reference_paiement == "REF-SQLITE-1"

    login(client, admin)
    assert client.get("/paiement/abonement").status_code == 200
    confirmed = client.post(f"/paiement/{payment_id}/statut/confirme")
    assert confirmed.status_code == 302
    with app.app_context():
        payment = db.session.get(SubscriptionPayment, payment_id)
        assert payment.statut == "confirme"
        assert payment.souscription.statut == "actif"
        assert payment.souscription.date_fin > payment.souscription.date_debut
        assert Message.query.filter_by(expediteur_id=admin_id).count() == 1

    assert (
        client.post(f"/paiement/{payment_id}/abonnement/desactiver").status_code == 302
    )
    with app.app_context():
        assert (
            db.session.get(SubscriptionPayment, payment_id).souscription.statut
            == "desactive"
        )
    assert (
        client.post(f"/paiement/{payment_id}/abonnement/reactiver").status_code == 302
    )
    with app.app_context():
        assert (
            db.session.get(SubscriptionPayment, payment_id).souscription.statut
            == "actif"
        )


def test_private_messages_and_realtime_polling(client, app):
    with app.app_context():
        sender = make_user("sender@example.com", pseudo="sender")
        receiver = make_user("receiver@example.com", pseudo="receiver")
        sender_id, receiver_id = sender.id, receiver.id

    login(client, sender)
    opened = client.get(f"/message/nouveau/{receiver_id}")
    assert opened.status_code == 302
    match = re.search(r"/message/conversation/(\d+)", opened.headers["Location"])
    assert match
    conversation_id = int(match.group(1))

    conversation_page = client.get(f"/message/conversation/{conversation_id}")
    assert conversation_page.status_code == 200
    csrf = csrf_from(client, f"/message/conversation/{conversation_id}")
    sent = client.post(
        f"/message/conversation/{conversation_id}",
        data={"csrf_token": csrf, "contenu": "Bonjour SQLite"},
        content_type="multipart/form-data",
    )
    assert sent.status_code == 302
    with app.app_context():
        message = Message.query.one()
        assert message.contenu == "Bonjour SQLite"
        assert message.expediteur_id == sender_id
        assert message.lu is False
        notification = Notification.query.filter_by(recipient_id=receiver_id).one()
        assert notification.type == "message"

    login(client, receiver)
    assert client.get("/message/").status_code == 200
    assert client.get("/message/realtime/inbox").json["total_unread"] == 1
    polled = client.get(f"/message/realtime/conversation/{conversation_id}?after=0")
    assert len(polled.json["messages"]) == 1
    assert polled.json["total_unread"] == 0
    with app.app_context():
        assert db.session.get(Message, message.id).lu is True


def test_notification_center_actions(client, app):
    with app.app_context():
        recipient = make_user("notif-recipient@example.com", pseudo="notifrecipient")
        actor = make_user("notif-actor@example.com", pseudo="notifactor")
        first = Notification(
            recipient_id=recipient.id,
            actor_id=actor.id,
            type="like",
            content="a aimé votre publication.",
        )
        second = Notification(
            recipient_id=recipient.id,
            actor_id=actor.id,
            type="comment",
            content="a commenté votre publication.",
        )
        db.session.add_all((first, second))
        db.session.commit()
        first_id, second_id = first.id, second.id

    login(client, recipient)
    assert client.get("/notification/realtime/count").json == {"total_unread": 2}
    assert client.get("/notification/").status_code == 200
    assert client.post(f"/notification/mark-read/{first_id}").status_code == 302
    assert client.get("/notification/realtime/count").json["total_unread"] == 1
    assert client.post("/notification/mark-all-read").status_code == 302
    assert client.get("/notification/realtime/count").json["total_unread"] == 0
    assert client.post(f"/notification/delete/{second_id}").status_code == 302
    assert client.post(f"/notification/delete/{first_id}").status_code == 302
    with app.app_context():
        assert Notification.query.count() == 0


def test_verification_request_and_admin_decision(client, app):
    with app.app_context():
        admin = make_user("verif-admin@example.com", role="admin")
        candidate = make_user(
            "candidate@example.com", pseudo="candidate", tattooer=True, verified=False
        )
        candidate_id = candidate.id

    login(client, candidate)
    assert client.get("/verification/demande").status_code == 200
    submitted = client.post(
        "/verification/demande",
        data={
            "nom_studio": "Studio SQLite",
            "type_activite": "Tatouage",
            "formation": "Formation test",
            "description": "Dossier de vérification",
            "materiel_sterile": "on",
            "aiguilles_usage_unique": "on",
            "respect_hygiene": "on",
            "piece_identite": [png_upload("recto.png"), png_upload("verso.png")],
            "photo_studio": png_upload("studio.png"),
            "certificat": (io.BytesIO(b"%PDF-1.4\ncertificat"), "certificat.pdf"),
            "portfolio": [png_upload(f"portfolio-{index}.png") for index in range(5)],
        },
        content_type="multipart/form-data",
    )
    assert submitted.status_code == 302
    with app.app_context():
        demande = VerificationTatoueur.query.one()
        demande_id = demande.id
        assert demande.statut == "en_attente"
        assert len(demande.portfolio) == 5
        assert demande.materiel_sterile is True

    login(client, admin)
    assert client.get("/verification/admin").status_code == 200
    decided = client.post(
        f"/verification/admin/{demande_id}/decision", data={"statut": "acceptee"}
    )
    assert decided.status_code == 302
    with app.app_context():
        assert db.session.get(VerificationTatoueur, demande_id).statut == "acceptee"
        profile = Profile.query.filter_by(user_id=candidate_id).one()
        assert profile.est_tatoueur is True
        assert profile.est_verifie is True


def test_admin_pages_and_tattooer_management(client, app):
    with app.app_context():
        admin = make_user("admin-2@example.com", role="admin")
        tattooer = make_user(
            "manage@example.com", pseudo="manage", tattooer=True, verified=True
        )
        tattooer_id, profile_id = tattooer.id, tattooer.profile_id

    login(client, admin)
    assert client.get("/admin/").status_code == 200
    assert client.get("/admin/contact-messages").status_code == 200
    listing = client.get("/tatoueur/tatoueur")
    assert listing.status_code == 200

    edited = client.post(
        f"/tatoueur/{profile_id}/modifier",
        data={
            "name": "Tatoueur modifié",
            "pseudo": "manage",
            "specialites": "Realisme",
            "localisation": "Tana",
        },
    )
    assert edited.status_code == 302
    with app.app_context():
        profile = db.session.get(Profile, profile_id)
        assert profile.name == "Tatoueur modifié"
        assert profile.specialites == "Realisme"

    deleted = client.post(f"/tatoueur/{profile_id}/supprimer")
    assert deleted.status_code == 302
    with app.app_context():
        assert db.session.get(User, tattooer_id) is None


def test_socketio_send_message_emits_message_created_and_inbox_updated(app):
    with app.app_context():
        sender = make_user("socket-sender@example.com", pseudo="socketsender")
        receiver = make_user("socket-receiver@example.com", pseudo="socketreceiver")
        conversation = Conversation(
            user1_id=min(sender.id, receiver.id),
            user2_id=max(sender.id, receiver.id),
        )
        db.session.add(conversation)
        db.session.commit()
        conversation_id = conversation.id

    sender_http = app.test_client()
    receiver_http = app.test_client()
    login(sender_http, sender)
    login(receiver_http, receiver)

    sender_socket = socketio.test_client(app, flask_test_client=sender_http)
    receiver_socket = socketio.test_client(app, flask_test_client=receiver_http)
    assert sender_socket.is_connected()
    assert receiver_socket.is_connected()

    sender_socket.emit("join_conversation", {"conversation_id": conversation_id})
    receiver_socket.emit("join_conversation", {"conversation_id": conversation_id})
    sender_socket.get_received()
    receiver_socket.get_received()

    result = sender_socket.emit(
        "send_message",
        {"conversation_id": conversation_id, "contenu": "Salut temps réel"},
        callback=True,
    )
    assert result["ok"] is True
    assert result["message"]["contenu"] == "Salut temps réel"

    sender_events = [event["name"] for event in sender_socket.get_received()]
    receiver_events = receiver_socket.get_received()
    receiver_names = [event["name"] for event in receiver_events]
    assert "message_created" in sender_events
    assert "message_created" in receiver_names
    assert "inbox_updated" in receiver_names

    inbox_update = next(
        event for event in receiver_events if event["name"] == "inbox_updated"
    )
    assert inbox_update["args"][0]["total_unread"] == 1
    assert inbox_update["args"][0]["conversation_unread"] == 1
    assert inbox_update["args"][0]["notification_text"] == "vous a envoyé un message."

    with app.app_context():
        assert Message.query.count() == 1
        assert Notification.query.count() == 1


def test_client_search_experience_and_client_to_client_messaging(client, app):
    """Les clients sont cherchables, ont un âge d'expérience et peuvent discuter."""
    with app.app_context():
        alice = make_user("alice-client@example.com", pseudo="aliceclient")
        bob = make_user("bob-client@example.com", pseudo="bobclient")
        artiste = make_user(
            "artiste-search@example.com",
            pseudo="inkmaster",
            tattooer=True,
        )
        Profile.query.filter_by(user_id=bob.id).one().address = (
            "12 Rue du Tatouage, Antananarivo"
        )
        Profile.query.filter_by(user_id=alice.id).one().address = (
            "4 Avenue des Arts, Antananarivo"
        )
        db.session.commit()

    login(client, alice)

    # Le jeton CSRF reste dans un champ caché, jamais affiché comme texte.
    edit_html = client.get("/profil/modifier").data.decode("utf-8")
    edit_token_display = csrf_from(client, "/profil/modifier")
    assert not re.search(
        r">\s*" + re.escape(edit_token_display) + r"\s*<", edit_html
    )

    # La recherche globale remonte les clients, pas seulement les tatoueurs.
    resultats = client.get("/search/?q=bobclient").data.decode("utf-8")
    assert "bobclient" in resultats.lower()
    assert "inkmaster" not in resultats.lower()
    assert "google.com/maps/search/?api=1&query=" in resultats
    assert "12%20Rue%20du%20Tatouage" in resultats

    resultats_clients = client.get("/search/?type=client").data.decode("utf-8")
    assert "bobclient" in resultats_clients.lower()
    assert "inkmaster" not in resultats_clients.lower()

    # Le champ années d'expérience est enregistré et affiché sur le profil.
    edit_token = csrf_from(client, "/profil/modifier")
    updated = client.post(
        "/profil/modifier",
        data={
            "csrf_token": edit_token,
            "name": "Alice Client",
            "pseudo": "aliceclient",
            "annees_experience": "12",
            "profession": "Passionné de tatouage",
            "address": "4 Avenue des Arts, Antananarivo",
            "localisation": "Antananarivo",
        },
    )
    assert updated.status_code == 302

    profil_html = client.get("/profil/").data.decode("utf-8")
    assert "Années d'expérience" in profil_html
    assert "12" in profil_html
    assert "Pour payé abonement" not in profil_html
    assert "7 / 7" not in profil_html
    assert "google.com/maps/search/?api=1&query=" in profil_html
    assert "4%20Avenue%20des%20Arts" in profil_html

    with app.app_context():
        profile = Profile.query.filter_by(user_id=alice.id).one()
        assert profile.annees_experience == 12

    # La messagerie permet de chercher un client et d'ouvrir une discussion.
    messagerie_html = client.get("/message/?q=bobclient").data.decode("utf-8")
    assert "Nouvelles discussions" in messagerie_html
    assert "bobclient" in messagerie_html.lower()

    ouverture = client.get(f"/message/nouveau/{bob.id}")
    assert ouverture.status_code == 302

    conversation_html = client.get(ouverture.headers["Location"])
    assert conversation_html.status_code == 200

    with app.app_context():
        conversation = Conversation.query.filter(
            or_(
                and_(
                    Conversation.user1_id == alice.id,
                    Conversation.user2_id == bob.id,
                ),
                and_(
                    Conversation.user1_id == bob.id,
                    Conversation.user2_id == alice.id,
                ),
            )
        ).one()
        conversation_id = conversation.id

    message_token = csrf_from(
        client, f"/message/conversation/{conversation_id}"
    )
    envoi = client.post(
        f"/message/conversation/{conversation_id}",
        data={
            "csrf_token": message_token,
            "contenu": "Bonjour, on peut discuter ?",
        },
    )
    assert envoi.status_code == 302

    with app.app_context():
        assert Message.query.filter_by(
            conversation_id=conversation_id,
            expediteur_id=alice.id,
            contenu="Bonjour, on peut discuter ?",
        ).count() == 1
