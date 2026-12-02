
from datetime import datetime

from config import db


class Signalement(db.Model):
    """Signalement d'une publication ou d'un profil, en attente de modération."""

    __tablename__ = "signalements"

    id = db.Column(db.Integer, primary_key=True)

    # Utilisateur qui envoie le signalement
    utilisateur_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    # Contenu concerné
    type_contenu = db.Column(db.String(50), nullable=False)
    contenu_id = db.Column(db.Integer, nullable=True)

    # Informations du signalement
    motif = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)

    # Gestion administrative
    statut = db.Column(
        db.String(20),
        nullable=False,
        default="en_attente"
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False
    )

    date_traitement = db.Column(db.DateTime, nullable=True)

    traite_par_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=True
    )

    # Relations
    utilisateur = db.relationship(
        "User",
        foreign_keys=[utilisateur_id],
        backref="signalements_envoyes"
    )

    administrateur = db.relationship(
        "User",
        foreign_keys=[traite_par_id]
    )

    def __repr__(self):
        return f"<Signalement {self.id} - {self.statut}>"
