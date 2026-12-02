
"""Création des notifications sociales, sans jamais notifier l'auteur de sa propre action."""

from config import db
from models import Notification


def create_notification(
    recipient_id,
    actor_id,
    notification_type,
    content,
    target_type=None,
    target_id=None
):
    """Enregistre une notification pour le destinataire, sauf s'il est l'acteur."""

    # Ne pas notifier l'utilisateur de sa propre action
    if recipient_id == actor_id:
        return None

    new_notification = Notification(

        recipient_id=recipient_id,

        actor_id=actor_id,

        type=notification_type,

        content=content,

        target_type=target_type,

        target_id=target_id

    )

    db.session.add(new_notification)

    return new_notification
