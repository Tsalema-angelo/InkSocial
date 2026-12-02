from datetime import datetime

from config import db


VISIBILITY_LEVELS = {
    "standard": 3,
    "important": 2,
    "premium": 1,
}


class SubscriptionPlan(db.Model):
    """Une des trois offres de visibilité administrées par InkSocial."""

    __tablename__ = "subscription_plans"

    id = db.Column(db.Integer, primary_key=True)
    nom = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(500), nullable=True)
    prix = db.Column(db.Numeric(12, 2), nullable=False)
    duree = db.Column(db.Integer, nullable=False)
    niveau_visibilite = db.Column(
        db.String(20),
        nullable=False,
        default="standard",
    )
    priorite_affichage = db.Column(
        db.Integer,
        nullable=False,
        default=VISIBILITY_LEVELS["standard"],
    )
    # Les offres payantes donnent toujours droit à des publications illimitées.
    limite_publications = db.Column(db.Integer, nullable=False, default=0)
    numero_mvola = db.Column(db.String(30), nullable=True)
    numero_orange_money = db.Column(db.String(30), nullable=True)
    numero_airtel_money = db.Column(db.String(30), nullable=True)
    actif = db.Column(db.Boolean, nullable=False, default=True)
    date_creation = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    date_modification = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    souscriptions = db.relationship(
        "UserSubscription",
        back_populates="offre",
    )

    def appliquer_niveau_visibilite(self, niveau):
        """Synchronise le rang de classement avec le niveau choisi."""
        niveau_normalise = (niveau or "").strip().lower()
        if niveau_normalise not in VISIBILITY_LEVELS:
            raise ValueError("Niveau de visibilité invalide.")

        self.niveau_visibilite = niveau_normalise
        self.priorite_affichage = VISIBILITY_LEVELS[niveau_normalise]
        self.limite_publications = 0


class UserSubscription(db.Model):
    """Souscription d'un utilisateur à une offre."""

    __tablename__ = "user_subscriptions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    plan_id = db.Column(
        db.Integer,
        db.ForeignKey("subscription_plans.id"),
        nullable=False,
    )
    statut = db.Column(db.String(20), nullable=False, default="actif")
    date_debut = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    date_fin = db.Column(db.DateTime, nullable=True)
    date_creation = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    utilisateur = db.relationship("User")
    offre = db.relationship("SubscriptionPlan", back_populates="souscriptions")
    paiements = db.relationship(
        "SubscriptionPayment",
        back_populates="souscription",
    )


class SubscriptionPayment(db.Model):
    """Transaction associée à une souscription."""

    __tablename__ = "subscription_payments"

    id = db.Column(db.Integer, primary_key=True)
    souscription_id = db.Column(
        db.Integer,
        db.ForeignKey("user_subscriptions.id"),
        nullable=False,
    )
    reference = db.Column(db.String(100), nullable=True, unique=True)
    reference_paiement = db.Column(db.String(100), nullable=True)
    preuve_paiement = db.Column(db.String(255), nullable=True)
    montant = db.Column(db.Numeric(12, 2), nullable=False)
    mode_paiement = db.Column(db.String(50), nullable=True)
    observation = db.Column(db.String(500), nullable=True)
    statut = db.Column(db.String(20), nullable=False, default="attente")
    date_creation = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    date_modification = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    souscription = db.relationship("UserSubscription", back_populates="paiements")
