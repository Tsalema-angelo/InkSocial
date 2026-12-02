
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from config import db


# ==================================================
# FONCTION : obtenir la date actuelle en UTC
# ==================================================

def date_utc():
    """Enregistre la date actuelle en UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ==================================================
# MODÈLE : CONVERSATION
# Une conversation entre deux utilisateurs
# ==================================================

class Conversation(db.Model):

    __tablename__ = "conversations"

    # Identifiant de la conversation
    id = db.Column(db.Integer, primary_key=True)

    # Les deux participants
    user1_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False,
        index=True
    )

    user2_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False,
        index=True
    )

    # Date de création
    date_creation = db.Column(
        db.DateTime,
        default=date_utc,
        nullable=False
    )

    # Suppression individuelle de la conversation
    supprime_par_user1 = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    supprime_par_user2 = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    # Dernier message masqué pour chaque utilisateur
    user1_last_deleted_message_id = db.Column(
        db.Integer,
        nullable=True,
        default=None
    )

    user2_last_deleted_message_id = db.Column(
        db.Integer,
        nullable=True,
        default=None
    )

    # Relations avec les utilisateurs
    user1 = db.relationship(
        "User",
        foreign_keys=[user1_id]
    )

    user2 = db.relationship(
        "User",
        foreign_keys=[user2_id]
    )

    # Messages appartenant à cette conversation
    messages = db.relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.id"
    )

    # --------------------------------------------------
    # Obtenir l'autre participant
    # --------------------------------------------------

    def autre_utilisateur(self, user_id):

        if user_id == self.user1_id:
            return self.user2

        if user_id == self.user2_id:
            return self.user1

        return None

    # --------------------------------------------------
    # Vérifier qu'un utilisateur participe à la conversation
    # --------------------------------------------------

    def contient_utilisateur(self, user_id):
        return user_id in (self.user1_id, self.user2_id)

    # --------------------------------------------------
    # Vérifier si la conversation est visible
    # --------------------------------------------------

    def est_visible_pour(self, user_id):

        if user_id == self.user1_id:
            return not self.supprime_par_user1

        if user_id == self.user2_id:
            return not self.supprime_par_user2

        return False

    # --------------------------------------------------
    # Obtenir le dernier message masqué par un utilisateur
    # --------------------------------------------------

    def obtenir_point_coupure(self, user_id):

        if user_id == self.user1_id:
            return self.user1_last_deleted_message_id

        if user_id == self.user2_id:
            return self.user2_last_deleted_message_id

        return None

    # --------------------------------------------------
    # Obtenir le dernier message
    # --------------------------------------------------

    @property
    def dernier_message(self):

        if self.messages:
            return self.messages[-1]

        return None


# ==================================================
# MODÈLE : MESSAGE
# Un message envoyé par un utilisateur
# ==================================================

class Message(db.Model):

    __tablename__ = "messages"

    # Identifiant du message
    id = db.Column(db.Integer, primary_key=True)

    # Contenu du message
    contenu = db.Column(
        db.Text,
        nullable=False
    )

    # Nom du fichier image joint au message. Le chemin complet n'est jamais
    # stocké afin de ne pas exposer le système de fichiers.
    image = db.Column(
        db.String(255),
        nullable=True,
    )

    # Date d'envoi
    date_envoi = db.Column(
        db.DateTime,
        default=date_utc,
        nullable=False,
        index=True
    )

    # État de lecture
    lu = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    # États d'affichage du message
    est_modifie = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    est_supprime = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    # Conversation concernée
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id"),
        nullable=False,
        index=True
    )

    # Utilisateur qui envoie le message
    expediteur_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False,
        index=True
    )

    # Relations
    conversation = db.relationship(
        "Conversation",
        back_populates="messages"
    )

    expediteur = db.relationship(
        "User",
        foreign_keys=[expediteur_id]
    )

    # --------------------------------------------------
    # Convertir la date UTC en heure de Madagascar
    # --------------------------------------------------

    @property
    def date_locale(self):

        if self.date_envoi is None:
            return None

        date = self.date_envoi.replace(
            tzinfo=ZoneInfo("UTC")
        )

        return date.astimezone(
            ZoneInfo("Indian/Antananarivo")
        )

    @property
    def apercu(self):
        """Texte court utilisé dans la liste des conversations."""
        if self.est_supprime:
            return "Message supprimé"
        return self.contenu or ("📷 Image" if self.image else "")
