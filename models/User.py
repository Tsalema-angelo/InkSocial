from datetime import datetime, timedelta

from config import db


# Un utilisateur doit continuer à envoyer des heartbeats pour rester en ligne.
# Cette valeur est volontairement supérieure à l'intervalle Javascript (60 s)
# afin de tolérer une requête lente ou un onglet momentanément en arrière-plan.
PRESENCE_TIMEOUT = timedelta(minutes=3)

class User(db.Model):
    """Compte InkSocial : identité de connexion, rôle et activité récente."""

    id = db.Column(
        db.Integer,
        primary_key=True,
        autoincrement=True
    )

    email = db.Column(
        db.String(255),
        nullable=False,
        unique=True
    )
    
    telephone = db.Column(db.String(20), nullable=True)

    password = db.Column(
        db.String(255),
        nullable=False
    )

    # Les comptes historiques sont conservés actifs et vérifiés par la
    # migration. Les nouveaux comptes sont explicitement créés non vérifiés.
    email_verified = db.Column(db.Boolean, nullable=False, default=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    password_changed_at = db.Column(db.DateTime, nullable=True)
    token_version = db.Column(db.Integer, nullable=False, default=0)

    role = db.Column(
        db.String(50),
        nullable=False,
        default="user"
    )

    # Date réelle de création du compte.
    date_creation = db.Column(
        db.DateTime,
        nullable=True,
        default=datetime.utcnow,
        index=True,
    )

    # Ne représente pas une session Flask : cette date est mise à jour par le
    # navigateur actif et permet donc de détecter une fermeture ou une coupure.
    last_seen = db.Column(
        db.DateTime,
        nullable=True,
        index=True,
    )

    @property
    def is_online(self):
        """Indique si un heartbeat a été reçu récemment."""
        return bool(
            self.last_seen
            and self.last_seen >= datetime.utcnow() - PRESENCE_TIMEOUT
        )

    @property
    def effective_role(self):
        """Rôle métier affiché dans l'administration.

        Le rôle ``admin`` appartient au compte et prend toujours priorité.
        Le statut tatoueur, lui, est porté par le profil vérifié.
        """
        if self.role == "admin":
            return "admin"
        if self.profile is not None and self.profile.est_tatoueur:
            return "tatoueur"
        return "client"
    
    # Relation avec le profil utilisateur 
    profile = db.relationship( 
        "Profile", 
        back_populates="user",
        uselist=False ,
        cascade = "all, delete",
    )
    
    
    # Notifications reçues
    notifications_received = db.relationship(
        "Notification",
        foreign_keys="Notification.recipient_id",
        back_populates="recipient",
        cascade="all, delete-orphan"
    )

    # Notifications envoyées
    notifications_sent = db.relationship(
        "Notification",
        foreign_keys="Notification.actor_id",
        back_populates="actor"
    )
