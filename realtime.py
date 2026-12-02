"""Infrastructure Socket.IO sécurisée pour la messagerie InkSocial."""

from flask import session
from flask_socketio import SocketIO, disconnect, join_room, leave_room
from sqlalchemy import or_

from config import db
from models import Conversation, Message, Notification, User


socketio = SocketIO(async_mode="threading")


def conversation_room(conversation_id):
    """Retourne le nom interne du salon d'une conversation."""
    return f"conversation:{conversation_id}"


def user_room(user_id):
    """Salon personnel utilisé pour les compteurs de messages de cet utilisateur."""
    return f"user:{user_id}"


def get_socket_user():
    """Récupère l'utilisateur identifié par la session Flask courante."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = db.session.get(User, user_id)
    if (
        user is None
        or not user.is_active
        or session.get("auth_version") != user.token_version
    ):
        return None
    return user


@socketio.on("connect")
def socket_connect():
    """Refuse les connexions WebSocket sans session InkSocial valide."""
    user = get_socket_user()
    if user is None:
        disconnect()
        return False
    join_room(user_room(user.id))


@socketio.on("join_conversation")
def join_conversation(data):
    """Autorise un utilisateur à rejoindre uniquement sa conversation."""
    user = get_socket_user()
    try:
        conversation_id = int((data or {}).get("conversation_id"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Conversation invalide."}

    conversation = db.session.get(Conversation, conversation_id)
    if (
        user is None
        or conversation is None
        or not conversation.contient_utilisateur(user.id)
        or not conversation.est_visible_pour(user.id)
    ):
        return {"ok": False, "error": "Accès refusé."}

    join_room(conversation_room(conversation.id))
    return {"ok": True}


@socketio.on("leave_conversation")
def leave_conversation(data):
    """Quitte un salon sans révéler l'existence d'autres conversations."""
    try:
        conversation_id = int((data or {}).get("conversation_id"))
    except (TypeError, ValueError):
        return

    leave_room(conversation_room(conversation_id))


def serialize_message(message):
    """Prépare uniquement les données nécessaires à l'affichage client."""
    date_locale = message.date_locale
    return {
        "id": message.id,
        "conversation_id": message.conversation_id,
        "expediteur_id": message.expediteur_id,
        "contenu": message.contenu,
        "heure": date_locale.strftime("%H:%M") if date_locale else "",
        "lu": message.lu,
    }


def unread_counts(user_id, conversation_id):
    """Retourne les compteurs réellement enregistrés après un envoi."""
    conversation_count = Message.query.filter(
        Message.conversation_id == conversation_id,
        Message.expediteur_id != user_id,
        Message.lu.is_(False),
    ).count()
    total_count = (
        db.session.query(db.func.count(Message.id))
        .join(Conversation, Message.conversation_id == Conversation.id)
        .filter(
            or_(
                Conversation.user1_id == user_id,
                Conversation.user2_id == user_id,
            ),
            Message.expediteur_id != user_id,
            Message.lu.is_(False),
        )
        .scalar()
        or 0
    )
    return conversation_count, total_count


@socketio.on("send_message")
def send_message(data):
    """Enregistre puis diffuse un message au salon autorisé de la conversation."""
    user = get_socket_user()
    try:
        conversation_id = int((data or {}).get("conversation_id"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Conversation invalide."}

    contenu = str((data or {}).get("contenu", "")).strip()
    if not contenu or len(contenu) > 5000:
        return {
            "ok": False,
            "error": "Le message doit contenir entre 1 et 5000 caractères.",
        }

    conversation = db.session.get(Conversation, conversation_id)
    if (
        user is None
        or conversation is None
        or not conversation.contient_utilisateur(user.id)
        or not conversation.est_visible_pour(user.id)
    ):
        return {"ok": False, "error": "Accès refusé."}

    destinataire_id = (
        conversation.user2_id
        if conversation.user1_id == user.id
        else conversation.user1_id
    )
    if destinataire_id == conversation.user1_id:
        conversation.supprime_par_user1 = False
    else:
        conversation.supprime_par_user2 = False

    nouveau_message = Message(
        contenu=contenu,
        conversation_id=conversation.id,
        expediteur_id=user.id,
        lu=False,
    )
    notification = Notification(
        recipient_id=destinataire_id,
        actor_id=user.id,
        type="message",
        content="vous a envoyé un message.",
        target_type="conversation",
        target_id=conversation.id,
    )

    try:
        db.session.add(nouveau_message)
        db.session.add(notification)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return {"ok": False, "error": "Impossible d'envoyer le message."}

    payload = serialize_message(nouveau_message)
    socketio.emit(
        "message_created",
        payload,
        to=conversation_room(conversation.id),
    )
    conversation_count, total_count = unread_counts(
        destinataire_id,
        conversation.id,
    )
    socketio.emit(
        "inbox_updated",
        {
            "message": payload,
            "conversation_unread": conversation_count,
            "total_unread": total_count,
            "notification_id": notification.id,
            "notification_text": "vous a envoyé un message.",
        },
        to=user_room(destinataire_id),
    )
    return {"ok": True, "message": payload}
