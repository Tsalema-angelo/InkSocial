
"""Messagerie privée : boîte de réception, envoi, masquage par participant et repli temps réel."""

import os
import uuid
from functools import wraps
from datetime import date, timedelta

from flask import (
    Blueprint,
    current_app,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    abort,
    jsonify,
)
from sqlalchemy import or_, and_, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.utils import secure_filename

from config import db
from models import Conversation, Message, Notification, Profile, User
from utils.security import csrf_is_valid


message = Blueprint("message", __name__, url_prefix="/message")

ALLOWED_MESSAGE_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
MAX_MESSAGE_IMAGE_SIZE = 5 * 1024 * 1024


def _message_image_type(image_file):
    """Contrôle la signature du fichier, pas seulement son extension."""
    header = image_file.stream.read(16)
    image_file.stream.seek(0)
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "webp"
    return None


def enregistrer_image_message(image_file):
    """Valide et enregistre une image jointe à un message."""
    if not image_file or not image_file.filename:
        return None

    nom_original = secure_filename(image_file.filename)
    if not nom_original or "." not in nom_original:
        raise ValueError("Le fichier image est invalide.")
    extension = nom_original.rsplit(".", 1)[1].lower()
    if extension not in ALLOWED_MESSAGE_IMAGE_EXTENSIONS:
        raise ValueError("Formats acceptés : JPG, JPEG, PNG et WEBP.")

    image_file.stream.seek(0, os.SEEK_END)
    taille = image_file.stream.tell()
    image_file.stream.seek(0)
    if taille == 0:
        raise ValueError("L'image est vide.")
    if taille > MAX_MESSAGE_IMAGE_SIZE:
        raise ValueError("L'image ne doit pas dépasser 5 Mo.")

    type_reel = _message_image_type(image_file)
    extensions_attendues = {
        "jpeg": {"jpg", "jpeg"}, "png": {"png"}, "webp": {"webp"},
    }
    if type_reel is None or extension not in extensions_attendues[type_reel]:
        raise ValueError("Le fichier doit être une image JPG, PNG ou WEBP valide.")

    dossier = current_app.config.get("MESSAGE_IMAGE_UPLOAD_FOLDER")
    if not dossier:
        dossier = os.path.join(current_app.static_folder, "uploads", "messages")
    os.makedirs(dossier, exist_ok=True)
    nom_fichier = f"{uuid.uuid4().hex}.{extension}"
    image_file.save(os.path.join(dossier, nom_fichier))
    return nom_fichier


# =========================================================
# UTILISATEUR CONNECTÉ
# =========================================================

def obtenir_utilisateur_connecte():
    user_id = session.get("user_id")

    if not user_id:
        return None

    return db.session.get(User, user_id)


def connexion_requise(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            flash("Connectez-vous pour accéder à vos messages.", "warning")
            return redirect(url_for("auth.login_view"))

        if obtenir_utilisateur_connecte() is None:
            session.pop("user_id", None)
            flash("Votre session a expiré. Reconnectez-vous.", "warning")
            return redirect(url_for("auth.login_view"))

        return view(*args, **kwargs)

    return wrapper


# =========================================================
# CONVERSATIONS ET MESSAGES VISIBLES
# =========================================================

def obtenir_conversation_entre(user1_id, user2_id):
    return Conversation.query.filter(
        or_(
            and_(
                Conversation.user1_id == user1_id,
                Conversation.user2_id == user2_id,
            ),
            and_(
                Conversation.user1_id == user2_id,
                Conversation.user2_id == user1_id,
            ),
        )
    ).order_by(Conversation.id.asc()).first()


def masquer_conversation_pour(conversation, user_id):
    if user_id == conversation.user1_id:
        conversation.supprime_par_user1 = True
    elif user_id == conversation.user2_id:
        conversation.supprime_par_user2 = True


def afficher_conversation_pour(conversation, user_id):
    if user_id == conversation.user1_id:
        conversation.supprime_par_user1 = False
    elif user_id == conversation.user2_id:
        conversation.supprime_par_user2 = False


def definir_point_coupure(conversation, user_id):
    dernier_id = db.session.query(
        func.max(Message.id)
    ).filter(
        Message.conversation_id == conversation.id
    ).scalar()

    point = dernier_id if dernier_id is not None else 0

    if user_id == conversation.user1_id:
        conversation.user1_last_deleted_message_id = point
    elif user_id == conversation.user2_id:
        conversation.user2_last_deleted_message_id = point


def obtenir_requete_messages_visibles(conversation, user_id):
    requete = Message.query.filter(
        Message.conversation_id == conversation.id
    )

    point = conversation.obtenir_point_coupure(user_id)

    if point is not None:
        requete = requete.filter(Message.id > point)

    return requete


def obtenir_messages_visibles(conversation, user_id):
    return obtenir_requete_messages_visibles(
        conversation, user_id
    ).order_by(
        Message.date_envoi.asc(),
        Message.id.asc(),
    ).all()


def obtenir_dernier_message_visible(conversation, user_id):
    return obtenir_requete_messages_visibles(
        conversation, user_id
    ).order_by(
        Message.date_envoi.desc(),
        Message.id.desc(),
    ).first()


# =========================================================
# BOÎTE DE RÉCEPTION
# =========================================================

def obtenir_mes_conversations(user_id, recherche=""):
    conversations = Conversation.query.filter(
        or_(
            and_(
                Conversation.user1_id == user_id,
                Conversation.supprime_par_user1.is_(False),
            ),
            and_(
                Conversation.user2_id == user_id,
                Conversation.supprime_par_user2.is_(False),
            ),
        )
    ).all()

    resultat = []

    for conv in conversations:
        contact = conv.autre_utilisateur(user_id)

        if contact is None:
            continue

        profil = getattr(contact, "profile", None)

        nom = (
            getattr(profil, "pseudo", None)
            if profil else None
        ) or getattr(contact, "email", "") or "Utilisateur"

        if recherche and recherche.casefold() not in nom.casefold():
            email = getattr(contact, "email", "") or ""
            if recherche.casefold() not in email.casefold():
                continue

        conv.dernier_message_visible = obtenir_dernier_message_visible(
            conv, user_id
        )

        resultat.append(conv)

    resultat.sort(
        key=lambda conv: (
            conv.dernier_message_visible.date_envoi
            if conv.dernier_message_visible
            else conv.date_creation
        ),
        reverse=True,
    )

    return resultat


def obtenir_ids_contacts(user_id):
    """Retourne les identifiants des membres déjà en conversation."""
    conversations = Conversation.query.filter(
        or_(
            and_(
                Conversation.user1_id == user_id,
                Conversation.supprime_par_user1.is_(False),
            ),
            and_(
                Conversation.user2_id == user_id,
                Conversation.supprime_par_user2.is_(False),
            ),
        )
    ).all()

    ids = set()
    for conversation in conversations:
        ids.add(conversation.user1_id)
        ids.add(conversation.user2_id)
    ids.discard(user_id)
    return ids


def rechercher_nouveaux_contacts(user_id, recherche, limite=8):
    """Cherche des membres (tatoueurs ou clients) pour une nouvelle discussion."""
    if not recherche:
        return []

    terme = f"%{recherche}%"
    ids_existants = obtenir_ids_contacts(user_id)

    requete = User.query.outerjoin(
        Profile, Profile.user_id == User.id
    ).filter(
        User.id != user_id,
        User.is_active.is_(True),
    )

    if ids_existants:
        requete = requete.filter(User.id.notin_(ids_existants))

    requete = requete.filter(
        or_(
            User.email.ilike(terme),
            Profile.name.ilike(terme),
            Profile.pseudo.ilike(terme),
            Profile.profession.ilike(terme),
            Profile.specialites.ilike(terme),
            Profile.localisation.ilike(terme),
        )
    )

    return requete.order_by(
        Profile.name.asc(), User.id.asc()
    ).limit(limite).all()


def obtenir_compteurs_messages_non_lus(user_id, conversations):
    compteurs = {}

    for conv in conversations:
        compteurs[conv.id] = obtenir_requete_messages_visibles(
            conv, user_id
        ).filter(
            Message.expediteur_id != user_id,
            Message.lu.is_(False),
        ).count()

    return compteurs


def serialiser_message_realtime(message):
    """Données minimales et sûres pour une mise à jour de conversation."""
    date_locale = message.date_locale
    return {
        "id": message.id,
        "conversation_id": message.conversation_id,
        "expediteur_id": message.expediteur_id,
        "contenu": message.contenu,
        "apercu": message.apercu,
        "image_url": (
            url_for("static", filename=f"uploads/messages/{message.image}")
            if message.image else None
        ),
        "heure": date_locale.strftime("%H:%M") if date_locale else "",
        "lu": message.lu,
    }


def preparer_boite_messages(
    user_id,
    conversation_active=None,
    messages=None,
):
    recherche = request.args.get("q", "").strip()[:100]

    conversations = obtenir_mes_conversations(user_id, recherche)
    nouveaux_contacts = rechercher_nouveaux_contacts(user_id, recherche)

    compteurs = obtenir_compteurs_messages_non_lus(
        user_id, conversations
    )

    contact_user = None
    contact_profile = None

    if conversation_active:
        contact_user = conversation_active.autre_utilisateur(user_id)

        if contact_user:
            contact_profile = getattr(contact_user, "profile", None)

    aujourd_hui = date.today()
    hier = aujourd_hui - timedelta(days=1)

    context = {
        "page": "message",
        "user_connecte": obtenir_utilisateur_connecte(),
        "conversations": conversations,
        "nouveaux_contacts": nouveaux_contacts,
        "conversation_active": conversation_active,
        "messages": messages or [],
        "contact_user": contact_user,
        "contact_profile": contact_profile,
        "compteurs_non_lus": compteurs,
        "nombre_non_lus": sum(compteurs.values()),
        "recherche": recherche,
        "aujourd_hui": aujourd_hui,
        "hier": hier,
    }
    return render_template("pages/users/message.html", **context)


# =========================================================
# PAGE PRINCIPALE
# =========================================================

@message.route("/")
@connexion_requise
def message_view():
    """Affiche la boîte de réception de l'utilisateur connecté."""
    return preparer_boite_messages(session["user_id"])


@message.route("/realtime/inbox")
@connexion_requise
def realtime_inbox():
    """Retourne le compteur courant, même si Socket.IO n'est pas disponible."""
    user_id = session["user_id"]
    conversations = obtenir_mes_conversations(user_id)
    compteurs = obtenir_compteurs_messages_non_lus(user_id, conversations)
    return jsonify(total_unread=sum(compteurs.values()))


@message.route("/realtime/conversation/<int:conversation_id>")
@connexion_requise
def realtime_conversation(conversation_id):
    """Retourne les messages arrivés après l'identifiant déjà affiché."""
    user_id = session["user_id"]
    conversation = Conversation.query.filter(
        Conversation.id == conversation_id,
        or_(
            Conversation.user1_id == user_id,
            Conversation.user2_id == user_id,
        ),
    ).first_or_404()

    if not conversation.est_visible_pour(user_id):
        abort(404)

    try:
        after_id = max(0, int(request.args.get("after", 0)))
    except (TypeError, ValueError):
        after_id = 0

    messages = obtenir_requete_messages_visibles(
        conversation, user_id
    ).filter(
        Message.id > after_id
    ).order_by(
        Message.id.asc()
    ).all()

    try:
        for msg in messages:
            if msg.expediteur_id != user_id and not msg.lu:
                msg.lu = True
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()

    conversations = obtenir_mes_conversations(user_id)
    compteurs = obtenir_compteurs_messages_non_lus(user_id, conversations)
    return jsonify(
        messages=[serialiser_message_realtime(msg) for msg in messages],
        total_unread=sum(compteurs.values()),
    )


# =========================================================
# OUVRIR UNE CONVERSATION ET ENVOYER UN MESSAGE
# =========================================================

@message.route(
    "/conversation/<int:conversation_id>",
    methods=["GET", "POST"],
)
@connexion_requise
def conversation_view(conversation_id):
    """Ouvre une conversation autorisée et enregistre un nouveau message."""
    user_id = session["user_id"]

    conversation = Conversation.query.filter(
        Conversation.id == conversation_id,
        or_(
            Conversation.user1_id == user_id,
            Conversation.user2_id == user_id,
        ),
    ).first_or_404()

    if not conversation.est_visible_pour(user_id):
        abort(404)

    if request.method == "POST":
        contenu = request.form.get("contenu", "").strip()
        image_file = request.files.get("image")

        if not csrf_is_valid():
            flash("La page a expiré. Rechargez-la avant d'envoyer votre message.", "danger")
            return redirect(url_for(
                "message.conversation_view",
                conversation_id=conversation.id,
            ))

        if not contenu and not (image_file and image_file.filename):
            flash("Écrivez un message ou joignez une image avant de l'envoyer.", "warning")
            return redirect(url_for(
                "message.conversation_view",
                conversation_id=conversation.id,
            ))

        if len(contenu) > 5000:
            flash("Le message ne doit pas dépasser 5000 caractères.", "warning")
            return redirect(url_for(
                "message.conversation_view",
                conversation_id=conversation.id,
            ))

        try:
            image = enregistrer_image_message(image_file)
            destinataire_id = (
                conversation.user2_id
                if conversation.user1_id == user_id
                else conversation.user1_id
            )

            # Un nouveau message réaffiche la conversation
            # chez son destinataire sans effacer son point de coupure.
            afficher_conversation_pour(conversation, destinataire_id)

            nouveau_message = Message(
                contenu=contenu,
                image=image,
                conversation_id=conversation.id,
                expediteur_id=user_id,
                lu=False,
            )
            notification = Notification(
                recipient_id=destinataire_id,
                actor_id=user_id,
                type="message",
                content=(
                    "vous a envoyé une image."
                    if image and not contenu else "vous a envoyé un message."
                ),
                target_type="conversation",
                target_id=conversation.id,
            )

            db.session.add(nouveau_message)
            db.session.add(notification)
            db.session.commit()

            # Le formulaire multipart garde l'image visible en temps réel.
            from realtime import conversation_room, socketio, unread_counts, user_room

            payload = serialiser_message_realtime(nouveau_message)
            socketio.emit("message_created", payload, to=conversation_room(conversation.id))
            conversation_count, total_count = unread_counts(destinataire_id, conversation.id)
            socketio.emit(
                "inbox_updated",
                {
                    "message": payload,
                    "conversation_unread": conversation_count,
                    "total_unread": total_count,
                    "notification_id": notification.id,
                    "notification_text": notification.content,
                },
                to=user_room(destinataire_id),
            )

            return redirect(url_for(
                "message.conversation_view",
                conversation_id=conversation.id,
            ))

        except ValueError as error:
            flash(str(error), "warning")
        except SQLAlchemyError:
            db.session.rollback()
            flash("Impossible d'envoyer le message.", "danger")

        return redirect(url_for(
            "message.conversation_view",
            conversation_id=conversation_id,
        ))

    messages = obtenir_messages_visibles(conversation, user_id)

    try:
        for msg in messages:
            if msg.expediteur_id != user_id and not msg.lu:
                msg.lu = True

        db.session.commit()

    except SQLAlchemyError:
        db.session.rollback()

    return preparer_boite_messages(
        user_id,
        conversation_active=conversation,
        messages=messages,
    )


# =========================================================
# OUVRIR OU CRÉER UNE CONVERSATION
# =========================================================

@message.route("/nouveau/<int:user_id>", methods=["GET", "POST"])
@connexion_requise
def nouvelle_conversation(user_id):
    """Ouvre la conversation existante avec ce membre, ou la crée."""
    current_user_id = session["user_id"]

    if current_user_id == user_id:
        flash("Vous ne pouvez pas vous envoyer un message.", "warning")
        return redirect(url_for("message.message_view"))

    if db.session.get(User, user_id) is None:
        abort(404)

    try:
        conversation = obtenir_conversation_entre(
            current_user_id, user_id
        )

        if conversation is None:
            premier_id = min(current_user_id, user_id)
            second_id = max(current_user_id, user_id)

            conversation = Conversation(
                user1_id=premier_id,
                user2_id=second_id,
            )

            db.session.add(conversation)
            db.session.flush()

        # Ne jamais réinitialiser le point de coupure.
        afficher_conversation_pour(conversation, current_user_id)
        db.session.commit()

    except IntegrityError:
        db.session.rollback()

        conversation = obtenir_conversation_entre(
            current_user_id, user_id
        )

        if conversation is None:
            flash("Impossible de créer la conversation.", "danger")
            return redirect(url_for("message.message_view"))

        try:
            afficher_conversation_pour(conversation, current_user_id)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash("Impossible d'ouvrir la conversation.", "danger")
            return redirect(url_for("message.message_view"))

    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible d'ouvrir la conversation.", "danger")
        return redirect(url_for("message.message_view"))

    return redirect(url_for(
        "message.conversation_view",
        conversation_id=conversation.id,
    ))


# =========================================================
# SUPPRIMER UNE CONVERSATION POUR UN SEUL UTILISATEUR
# =========================================================

@message.route("/supprimer/<int:conversation_id>", methods=["POST"])
@connexion_requise
def supprimer_conversation(conversation_id):
    """Masque la conversation pour l'utilisateur courant seulement."""
    user_id = session["user_id"]

    conversation = Conversation.query.filter(
        Conversation.id == conversation_id,
        or_(
            Conversation.user1_id == user_id,
            Conversation.user2_id == user_id,
        ),
    ).first_or_404()

    try:
        definir_point_coupure(conversation, user_id)
        masquer_conversation_pour(conversation, user_id)
        db.session.commit()

        flash("Conversation supprimée de votre boîte.", "success")

    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de supprimer la conversation.", "danger")

    return redirect(url_for("message.message_view"))


# =========================================================
# MODIFIER LE DERNIER MESSAGE ENVOYÉ
# =========================================================

@message.route("/modifier/<int:message_id>", methods=["POST"])
@connexion_requise
def modifier_dernier_message(message_id):
    """Modifie le dernier message envoyé par l'utilisateur dans sa conversation."""
    user_id = session["user_id"]
    contenu = request.form.get("contenu", "").strip()

    msg = db.session.get(Message, message_id)

    if not msg or msg.expediteur_id != user_id:
        abort(404)

    conversation = db.session.get(Conversation, msg.conversation_id)

    if not conversation or not conversation.contient_utilisateur(user_id):
        abort(404)

    if not conversation.est_visible_pour(user_id):
        abort(404)

    if msg.est_supprime:
        flash("Un message supprimé ne peut pas être modifié.", "warning")
        return redirect(url_for(
            "message.conversation_view",
            conversation_id=conversation.id,
        ))

    if not contenu or len(contenu) > 5000:
        flash("Le message doit contenir entre 1 et 5000 caractères.", "warning")
        return redirect(url_for(
            "message.conversation_view",
            conversation_id=conversation.id,
        ))

    dernier_envoye = obtenir_requete_messages_visibles(
        conversation, user_id
    ).filter(
        Message.expediteur_id == user_id
    ).order_by(
        Message.id.desc()
    ).first()

    if dernier_envoye is None or dernier_envoye.id != msg.id:
        flash("Vous pouvez modifier uniquement votre dernier message.", "warning")
        return redirect(url_for(
            "message.conversation_view",
            conversation_id=conversation.id,
        ))

    try:
        msg.contenu = contenu
        msg.est_modifie = True
        db.session.commit()
        flash("Message modifié avec succès.", "success")

    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de modifier le message.", "danger")

    return redirect(url_for(
        "message.conversation_view",
        conversation_id=conversation.id,
    ))


# =========================================================
# SUPPRIMER LE DERNIER MESSAGE ENVOYÉ
# =========================================================

@message.route("/supprimer-message/<int:message_id>", methods=["POST"])
@connexion_requise
def supprimer_dernier_message(message_id):
    """Supprime le dernier message envoyé par l'utilisateur dans sa conversation."""
    user_id = session["user_id"]
    msg = db.session.get(Message, message_id)

    if not msg or msg.expediteur_id != user_id:
        abort(404)

    conversation = db.session.get(Conversation, msg.conversation_id)

    if not conversation or not conversation.contient_utilisateur(user_id):
        abort(404)

    if not conversation.est_visible_pour(user_id):
        abort(404)

    if msg.est_supprime:
        flash("Ce message est déjà supprimé.", "warning")
        return redirect(url_for(
            "message.conversation_view",
            conversation_id=conversation.id,
        ))

    dernier_envoye = obtenir_requete_messages_visibles(
        conversation, user_id
    ).filter(
        Message.expediteur_id == user_id
    ).order_by(
        Message.id.desc()
    ).first()

    if dernier_envoye is None or dernier_envoye.id != msg.id:
        flash("Vous pouvez supprimer uniquement votre dernier message.", "warning")
        return redirect(url_for(
            "message.conversation_view",
            conversation_id=conversation.id,
        ))

    try:
        msg.contenu = ""
        msg.est_supprime = True
        db.session.commit()
        flash("Message supprimé avec succès.", "success")

    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de supprimer le message.", "danger")

    return redirect(url_for(
        "message.conversation_view",
        conversation_id=conversation.id,
    ))
