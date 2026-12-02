from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from config import db


class VerificationTatoueur(db.Model):
    """Dossier déposé par un membre pour devenir tatoueur vérifié."""
    __tablename__ = "verification_tatoueur"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    nom_studio = db.Column(db.String(150), nullable=True)
    type_activite = db.Column(db.String(100), nullable=True)
    formation = db.Column(db.String(255), nullable=True)
    description = db.Column(db.Text, nullable=True)

    piece_identite = db.Column(db.String(255), nullable=True)
    piece_identite_verso = db.Column(db.String(255), nullable=True)
    photo_studio = db.Column(db.String(255), nullable=True)
    portfolio = db.Column(db.JSON, nullable=True)
    certificat = db.Column(db.String(255), nullable=True)

    materiel_sterile = db.Column(db.Boolean, nullable=False, default=False)
    aiguilles_usage_unique = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
    )
    respect_hygiene = db.Column(db.Boolean, nullable=False, default=False)

    statut = db.Column(
        db.String(20),
        nullable=False,
        default="en_attente",
    )
    motif_refus = db.Column(db.Text, nullable=True)
    date_demande = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
    )
    date_verification = db.Column(db.DateTime, nullable=True)

    profile_id = db.Column(
        db.Integer,
        db.ForeignKey("profile.id"),
        nullable=False,
        index=True,
    )
    date_modification = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    @property
    def date_demande_locale(self):
        if self.date_demande is None:
            return None

        date = self.date_demande

        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)

        return date.astimezone(ZoneInfo("Indian/Antananarivo"))

    profile = db.relationship("Profile", foreign_keys=[profile_id])
