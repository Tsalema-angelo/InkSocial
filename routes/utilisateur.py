"""Gestion administrative des comptes : liste, modification et suppression avec dépendances."""

from functools import wraps
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload

from config import db
from models import (
    AuthToken,
    Comment,
    CommentLike,
    ContactMessage,
    Conversation,
    Notification,
    Post,
    PostLike,
    Profile,
    SavedPost,
    Signalement,
    SubscriptionPayment,
    User,
    UserSubscription,
    VerificationTatoueur,
)
from models.User import PRESENCE_TIMEOUT
from routes.profil import save_image
from utils.security import csrf_is_valid

utilisateur = Blueprint("utilisateur",__name__,url_prefix="/utilisateur")


def administrateur_requis(f):
    """Bloque la vue si la session n'appartient pas à un administrateur."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        administrateur = db.session.get(User, session.get("user_id"))

        if administrateur is None or administrateur.role != "admin":
            abort(403)

        return f(*args, **kwargs)

    return wrapper


def supprimer_dependances_utilisateur(user):
    """Retire les données qui empêchent la suppression définitive d'un compte.

    Les relations historiques ne disposent pas toutes d'un ``ON DELETE
    CASCADE`` en base. Les supprimer explicitement rend donc la suppression
    fiable sur MySQL comme sur SQLite, sans laisser de lignes orphelines.
    """
    user_id = user.id

    if user.profile is not None:
        VerificationTatoueur.query.filter_by(profile_id=user.profile.id).delete(
            synchronize_session=False
        )

    # Données d'authentification et transactions du compte.
    AuthToken.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    subscriptions = UserSubscription.query.filter_by(user_id=user_id).all()
    subscription_ids = [subscription.id for subscription in subscriptions]
    if subscription_ids:
        SubscriptionPayment.query.filter(
            SubscriptionPayment.souscription_id.in_(subscription_ids)
        ).delete(synchronize_session=False)
        UserSubscription.query.filter(
            UserSubscription.id.in_(subscription_ids)
        ).delete(synchronize_session=False)

    # Les notifications reçues disparaissent avec le compte. Celles envoyées
    # à d'autres utilisateurs sont conservées, mais sans auteur supprimé.
    Notification.query.filter_by(recipient_id=user_id).delete(
        synchronize_session=False
    )
    Notification.query.filter_by(actor_id=user_id).update(
        {Notification.actor_id: None}, synchronize_session=False
    )
    ContactMessage.query.filter_by(responded_by_id=user_id).update(
        {ContactMessage.responded_by_id: None}, synchronize_session=False
    )

    # Un signalement créé par le compte est supprimé ; le traitement fait par
    # ce compte reste consultable, avec un administrateur non renseigné.
    Signalement.query.filter_by(utilisateur_id=user_id).delete(
        synchronize_session=False
    )
    Signalement.query.filter_by(traite_par_id=user_id).update(
        {Signalement.traite_par_id: None}, synchronize_session=False
    )

    # Interactions du compte avec les publications d'autres personnes.
    PostLike.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    SavedPost.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    CommentLike.query.filter_by(user_id=user_id).delete(synchronize_session=False)

    # Supprimer les commentaires racines du compte déclenche aussi la
    # suppression ORM de leurs réponses et de leurs réactions.
    comments = Comment.query.filter_by(user_id=user_id).all()
    comment_ids = {comment.id for comment in comments}
    for comment in comments:
        if comment.parent_id not in comment_ids:
            db.session.delete(comment)

    # Les publications possèdent leurs commentaires, likes et sauvegardes.
    for post in Post.query.filter_by(user_id=user_id).all():
        db.session.delete(post)

    # Les messages appartiennent aux conversations et sont supprimés en
    # cascade avec elles.
    conversations = Conversation.query.filter(
        or_(
            Conversation.user1_id == user_id,
            Conversation.user2_id == user_id,
        )
    ).all()
    for conversation in conversations:
        db.session.delete(conversation)

@utilisateur.route('/utilisateur')
@administrateur_requis

def list_utilisateur_view():
    """Liste les comptes avec recherche, rôle et statut de présence."""
    administrateur = db.session.get(User, session.get("user_id"))
    requete = User.query.outerjoin(Profile).options(joinedload(User.profile))

    recherche = request.args.get("q", "").strip()
    role = request.args.get("role", "").strip()
    statut = request.args.get("statut", "").strip()

    if recherche:
        terme = f"%{recherche}%"
        requete = requete.filter(
            or_(
                User.email.ilike(terme),
                Profile.name.ilike(terme),
                Profile.pseudo.ilike(terme),
            )
        )

    if role == "client":
        requete = requete.filter(
            User.role != "admin",
            or_(Profile.id.is_(None), Profile.est_tatoueur.is_(False)),
        )
    elif role == "tatoueur":
        requete = requete.filter(
            User.role != "admin",
            Profile.est_tatoueur.is_(True),
        )
    elif role == "admin":
        requete = requete.filter(User.role == "admin")

    # Le statut ne dépend pas de la session : seul un heartbeat récent compte.
    online_after = datetime.utcnow() - PRESENCE_TIMEOUT
    if statut == "actif":
        requete = requete.filter(
            User.last_seen.is_not(None),
            User.last_seen >= online_after,
        )
    elif statut == "inactif":
        requete = requete.filter(
            or_(
                User.last_seen.is_(None),
                User.last_seen < online_after,
            )
        )

    page_number = max(request.args.get("page", 1, type=int), 1)
    pagination = requete.order_by(User.id.desc()).paginate(
        page=page_number, per_page=10, error_out=False
    )

    context = {
        "page": "utilisateur",
        "utilisateur": administrateur,
        "utilisateurs": pagination.items,
        "pagination": pagination,
        "pagination_args": {"q": recherche, "role": role, "statut": statut},
        "nombres_utilisateurs": User.query.count(),
    }

    return render_template("pages/Admin/utilisateur/list.html", **context)


@utilisateur.route("/<int:user_id>/modifier", methods=["GET", "POST"])
@administrateur_requis
def modifier_utilisateur(user_id):
    """Modifie le profil d'un compte depuis l'administration."""
    user = db.session.get(User, user_id)

    if user is None:
        abort(404)

    profile = user.profile
    errors = []

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        pseudo = request.form.get("pseudo", "").strip()
        address = request.form.get("address", "").strip()
        specialites = request.form.get("specialites", "").strip()
        biographie = request.form.get("biographie", "").strip()
        localisation = request.form.get("localisation", "").strip()

        if not name:
            errors.append("Le nom affiché est obligatoire.")
        elif len(name) > 100:
            errors.append("Le nom ne doit pas dépasser 100 caractères.")

        if not pseudo:
            errors.append("Le pseudo est obligatoire.")
        elif len(pseudo) > 50:
            errors.append("Le pseudo ne doit pas dépasser 50 caractères.")
        elif not all(character.isalnum() or character in "_-." for character in pseudo):
            errors.append("Le pseudo contient des caractères non autorisés.")
        elif Profile.query.filter(
            func.lower(Profile.pseudo) == pseudo.lower(),
            Profile.id != (profile.id if profile else 0),
        ).first():
            errors.append("Ce pseudo est déjà utilisé.")

        if len(address) > 255:
            errors.append("L'adresse ne doit pas dépasser 255 caractères.")
        if len(specialites) > 255:
            errors.append("Les spécialités ne doivent pas dépasser 255 caractères.")
        if len(localisation) > 150:
            errors.append("La localisation ne doit pas dépasser 150 caractères.")
        if len(biographie) > 1000:
            errors.append("La biographie ne doit pas dépasser 1000 caractères.")

        if not errors:
            try:
                if profile is None:
                    profile = Profile(user_id=user.id, name=name, pseudo=pseudo)
                    db.session.add(profile)

                profile.name = name
                profile.pseudo = pseudo
                profile.address = address or None
                profile.specialites = specialites or None
                profile.biographie = biographie or None
                profile.localisation = localisation or None

                avatar = request.files.get("avatar")
                couverture = request.files.get("couverture")

                if avatar and avatar.filename:
                    profile.avatar = save_image(avatar)
                if couverture and couverture.filename:
                    profile.couverture = save_image(couverture)

                db.session.commit()
                flash("Le profil de l'utilisateur a été modifié.", "success")
                return redirect(url_for("utilisateur.list_utilisateur_view"))
            except (ValueError, OSError) as error:
                db.session.rollback()
                errors.append(str(error))
            except SQLAlchemyError:
                db.session.rollback()
                errors.append("Impossible d'enregistrer les modifications.")

    context = {
        "page": "utilisateur",
        "user": user,
        "profile": profile,
        "errors": errors,
        "form_action": url_for("utilisateur.modifier_utilisateur", user_id=user.id),
        "back_url": url_for("utilisateur.list_utilisateur_view"),
    }
    return render_template("pages/users/edit_profil.html", **context)


@utilisateur.route("/<int:user_id>/supprimer", methods=["POST"])
@administrateur_requis
def supprimer_utilisateur(user_id):
    """Supprime un compte non administrateur et toutes ses données liées."""
    user = db.session.get(User, user_id)

    if user is None:
        abort(404)

    if not csrf_is_valid():
        flash("Votre formulaire a expiré. Veuillez réessayer.", "danger")
        return redirect(url_for("utilisateur.list_utilisateur_view"))

    if user.role == "admin":
        flash(
            "Un compte administrateur ne peut pas être supprimé depuis cette page. "
            "Transférez d'abord les droits si nécessaire.",
            "danger",
        )
        return redirect(url_for("utilisateur.list_utilisateur_view"))

    try:
        supprimer_dependances_utilisateur(user)
        db.session.delete(user)
        db.session.commit()
        flash("Le compte utilisateur a été supprimé définitivement.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception(
            "Impossible de supprimer le compte utilisateur %s.", user_id
        )
        flash("Impossible de supprimer ce compte.", "danger")

    return redirect(url_for("utilisateur.list_utilisateur_view"))
