from datetime import datetime

from config import db


class Profile(db.Model):
    """Identité publique d'un membre, y compris le statut tatoueur vérifié."""
    __tablename__ = "profile"

    id = db.Column(
        db.Integer,
        primary_key=True,
        autoincrement=True
    )

    name = db.Column(
        db.String(100),
        nullable=False
    )

    pseudo = db.Column(
        db.String(50),
        nullable=False,
        unique=True
    )

    address = db.Column(
        db.String(255),
        nullable=True
    )

    biographie = db.Column(
        db.Text,
        nullable=True
    )

    avatar = db.Column(
        db.String(255),
        nullable=True,
        default="default.png"
    )

    couverture = db.Column(
        db.String(255),
        nullable=True
    )

    localisation = db.Column(
        db.String(150),
        nullable=True
    )

    profession = db.Column(
        db.String(100),
        nullable=False,
        default="Passionné de tatouage"
    )

    specialites = db.Column(
        db.String(255),
        nullable=True
    )

    annees_experience = db.Column(
        db.Integer,
        nullable=False,
        default=0
    )

    est_tatoueur = db.Column(
        db.Boolean,
        nullable=False,
        default=False
    )

    disponible = db.Column(
        db.Boolean,
        nullable=False,
        default=False
    )

    est_verifie = db.Column(
        db.Boolean,
        nullable=False,
        default=False
    )

    # Compteur historique des publications gratuites d'un tatoueur vérifié.
    # Il ne diminue pas lorsqu'une publication est supprimée.
    publications_gratuites_utilisees = db.Column(
        db.Integer,
        nullable=False,
        default=0
    )

    date_creation = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    date_modification = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False,
        unique=True
    )

    user = db.relationship(
        "User",
        back_populates="profile"
    )

    def __repr__(self):
        return f"<Profile {self.pseudo}>"
