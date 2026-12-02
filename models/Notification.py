
from datetime import datetime, timezone
from config import db


def notification_date_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Notification(db.Model):
    """Alerte destinée à un membre après une action d'un autre membre."""

    __tablename__ = "notifications"

    id = db.Column(
        db.Integer,
        primary_key=True,
        autoincrement=True
    )

    # Utilisateur destinataire
    recipient_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False,
        index=True
    )

    # Utilisateur à l'origine de l'action
    actor_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=True,
        index=True
    )

    # Type : like, comment, mention, follow, reply...
    type = db.Column(
        db.String(30),
        nullable=False,
        index=True
    )

    # Description de la notification
    content = db.Column(
        db.Text,
        nullable=False
    )

    # Élément concerné
    target_type = db.Column(
        db.String(30),
        nullable=True
    )

    target_id = db.Column(
        db.Integer,
        nullable=True
    )

    # État de lecture
    is_read = db.Column(
        db.Boolean,
        default=False,
        nullable=False,
        index=True
    )

    # Date de création
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=notification_date_utc,
        index=True
    )

    # Date de lecture
    read_at = db.Column(
        db.DateTime,
        nullable=True
    )

    # Relations utilisateurs
    recipient = db.relationship(
        "User",
        foreign_keys=[recipient_id],
        back_populates="notifications_received"
    )

    actor = db.relationship(
        "User",
        foreign_keys=[actor_id],
        back_populates="notifications_sent"
    )

    __table_args__ = (
        db.Index(
            "idx_notification_recipient_date",
            "recipient_id",
            "created_at"
        ),
    )

    def mark_as_read(self):

        if not self.is_read:

            self.is_read = True

            self.read_at = notification_date_utc()

    def __repr__(self):

        return (
            f"<Notification {self.id} "
            f"type={self.type}>"
        )
