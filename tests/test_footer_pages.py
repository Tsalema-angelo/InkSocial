import base64
import io
import re

from config import db
from models import ContactMessage, Conversation, Message, Notification, SettingsAdmin
from test_auth import app, client, create_verified_user  # Réutilise la configuration SQLite de test.


FOOTER_PAGES = (
    "/",
    "/apropos",
    "/services",
    "/contact",
    "/guide",
    "/faq",
    "/blog",
    "/conseils",
    "/mentions-legales",
    "/cgu",
    "/confidentialite",
    "/cookies",
)


def csrf_from(response):
    match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
    assert match, response.data.decode("utf-8")
    return match.group(1).decode("utf-8")


def test_every_footer_page_renders(client):
    homepage = client.get("/")
    footer = re.search(rb"<footer class=\"footer\">(.*?)</footer>", homepage.data, re.DOTALL)
    assert footer, homepage.data.decode("utf-8")

    for path in FOOTER_PAGES:
        assert f'href="{path}"'.encode("utf-8") in footer.group(1), path
        response = homepage if path == "/" else client.get(path)
        assert response.status_code == 200, path
        assert b"footer" in response.data


def test_contact_page_saves_a_valid_message(client, app):
    token = csrf_from(client.get("/contact"))
    response = client.post(
        "/contact",
        data={
            "csrf_token": token,
            "name": "Marie Martin",
            "email": "marie@example.com",
            "subject": "general",
            "message": "Bonjour, je voudrais en savoir plus.",
            "consent": "on",
        },
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/contact")
    with app.app_context():
        message = ContactMessage.query.one()
        assert message.email == "marie@example.com"
        assert message.subject == "general"


def test_cookie_choice_is_saved_and_returned_to_internal_page(client):
    page = client.get("/cookies")
    response = client.post(
        "/cookies",
        data={
            "csrf_token": csrf_from(page),
            "choix": "essentiels",
            "suivant": "/faq?q=compte",
        },
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/faq?q=compte")
    assert "inksocial_cookies=essentiels" in response.headers["Set-Cookie"]


def test_message_can_include_a_valid_image(client, app, tmp_path):
    with app.app_context():
        sender = create_verified_user("sender@example.com")
        recipient = create_verified_user("recipient@example.com")
        conversation = Conversation(user1_id=sender.id, user2_id=recipient.id)
        db.session.add(conversation)
        db.session.commit()
        sender_id = sender.id
        conversation_id = conversation.id

    app.config["MESSAGE_IMAGE_UPLOAD_FOLDER"] = str(tmp_path)
    with client.session_transaction() as browser_session:
        browser_session["user_id"] = sender_id
        browser_session["auth_version"] = 0

    page = client.get(f"/message/conversation/{conversation_id}")
    # Une image PNG 1 × 1 valide, fournie directement au formulaire multipart.
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/"
        "F7h7WQAAAABJRU5ErkJggg=="
    )
    response = client.post(
        f"/message/conversation/{conversation_id}",
        data={
            "csrf_token": csrf_from(page),
            "contenu": "",
            "image": (io.BytesIO(image), "motif.png"),
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    with app.app_context():
        message = Message.query.one()
        assert message.contenu == ""
        assert message.image and message.image.endswith(".png")
        assert (tmp_path / message.image).is_file()
        assert Notification.query.count() == 1

    displayed = client.get(f"/message/conversation/{conversation_id}")
    assert "Image envoyée dans la conversation".encode("utf-8") in displayed.data


def test_footer_uses_current_admin_contact_and_marks_active_link(client, app):
    with app.app_context():
        old_admin = create_verified_user("old-admin@example.com", role="admin")
        new_admin = create_verified_user("new-admin@example.com")
        old_admin.telephone = "+261 34 111 111"
        new_admin.telephone = "+261 34 222 222"
        db.session.add(SettingsAdmin(site_email="obsolete@example.com"))
        db.session.commit()
        old_admin_id = old_admin.id
        new_admin_id = new_admin.id

    first_page = client.get("/faq")
    assert b"old-admin@example.com" in first_page.data
    assert b'href="/faq" aria-current="page"' in first_page.data
    assert b'class="active"' in first_page.data

    with app.app_context():
        old_admin = db.session.get(type(new_admin), old_admin_id)
        new_admin = db.session.get(type(new_admin), new_admin_id)
        old_admin.role = "user"
        new_admin.role = "admin"
        db.session.commit()

    after_transfer = client.get("/mentions-legales")
    assert b"new-admin@example.com" in after_transfer.data
    assert b"261 34 222 222" in after_transfer.data
    assert b"old-admin@example.com" not in after_transfer.data
