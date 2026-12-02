from datetime import datetime
from config import db


class SettingsAdmin(db.Model):
    """Réglages globaux du site modifiables par l'administrateur."""
    __tablename__ = "settings_admin"

    id = db.Column(db.Integer, primary_key=True)

    # Informations du site
    site_name = db.Column(db.String(100), nullable=False, default="InkSocial")
    site_email = db.Column(db.String(150), nullable=True)
    site_description = db.Column(db.Text, nullable=True)

    # Comptes et inscriptions
    allow_registration = db.Column(db.Boolean, default=True, nullable=False)
    require_approval = db.Column(db.Boolean, default=True, nullable=False)

    # Notifications
    email_notifications = db.Column(db.Boolean, default=True, nullable=False)

    # Dates
    date_modification = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    def __repr__(self):
        return f"<SettingsAdmin {self.site_name}>"