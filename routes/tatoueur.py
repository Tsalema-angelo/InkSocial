"""Gestion administrative des tatoueurs vérifiés : liste, modification et retrait."""

from functools import wraps

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, session
from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError

from config import db
from models import Conversation, Profile, User, VerificationTatoueur
from routes.profil import save_image

tatoueur = Blueprint("tatoueur",__name__,url_prefix="/tatoueur")


def administrateur_requis(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        utilisateur = db.session.get(User, session.get("user_id"))

        if utilisateur is None or utilisateur.role != "admin":
            abort(403)

        return f(*args, **kwargs)

    return wrapper

@tatoueur.route('/tatoueur')

def list_tatoueur_view():
    """Liste les tatoueurs vérifiés pour l'administration."""
    requete = Profile.query.join(User).filter(
        Profile.est_tatoueur.is_(True),
        Profile.est_verifie.is_(True)
    )

    recherche = request.args.get("q", "").strip()

    if recherche:
        terme = f"%{recherche}%"
        requete = requete.filter(
            or_(
                Profile.name.ilike(terme),
                User.email.ilike(terme)
            )
        )

    statut = request.args.get("statut")

    if statut == "actif":
        requete = requete.filter(Profile.disponible.is_(True))
    elif statut == "inactif":
        requete = requete.filter(Profile.disponible.is_(False))

    page_number = max(request.args.get("page", 1, type=int), 1)
    pagination = requete.order_by(Profile.date_creation.desc()).paginate(
        page=page_number, per_page=10, error_out=False
    )

    context = {
        "page": "tatoueur",
        "tatoueurs": pagination.items,
        "pagination": pagination,
        "pagination_args": {"q": recherche, "statut": statut},
        "nombres_tatoueurs": Profile.query.filter(
            Profile.est_tatoueur.is_(True),
            Profile.est_verifie.is_(True)
        ).count(),
    }

    return render_template("pages/Admin/tatoueur/list.html", **context)


@tatoueur.route("/<int:profile_id>/modifier", methods=["GET", "POST"])
@administrateur_requis
def modifier_tatoueur(profile_id):
    """Modifie la fiche d'un tatoueur vérifié."""
    profile = db.session.get(Profile, profile_id)

    if profile is None or not profile.est_tatoueur or not profile.est_verifie:
        abort(404)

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
        elif not all(caractere.isalnum() or caractere in "_-." for caractere in pseudo):
            errors.append("Le pseudo contient des caractères non autorisés.")
        elif Profile.query.filter(
            func.lower(Profile.pseudo) == pseudo.lower(),
            Profile.id != profile.id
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
                flash("Le profil du tatoueur a été modifié.", "success")
                return redirect(url_for("tatoueur.list_tatoueur_view"))
            except (ValueError, OSError) as error:
                db.session.rollback()
                errors.append(str(error))
            except SQLAlchemyError:
                db.session.rollback()
                errors.append("Impossible d'enregistrer les modifications.")

    context = {
        "page": "tatoueur",
        "user": profile.user,
        "profile": profile,
        "errors": errors,
        "form_action": url_for("tatoueur.modifier_tatoueur", profile_id=profile.id),
        "back_url": url_for("tatoueur.list_tatoueur_view"),
    }
    return render_template("pages/users/edit_profil.html", **context)


@tatoueur.route("/<int:profile_id>/supprimer", methods=["POST"])
@administrateur_requis
def supprimer_tatoueur(profile_id):
    """Retire un tatoueur vérifié de l'annuaire administré."""
    profile = db.session.get(Profile, profile_id)

    if profile is None or not profile.est_tatoueur or not profile.est_verifie:
        abort(404)

    try:
        # Les demandes de vérification et conversations référencent directement
        # le profil ou le compte : elles doivent être retirées avant le compte.
        VerificationTatoueur.query.filter_by(profile_id=profile.id).delete(
            synchronize_session=False
        )

        conversations = Conversation.query.filter(
            or_(
                Conversation.user1_id == profile.user_id,
                Conversation.user2_id == profile.user_id,
            )
        ).all()

        for conversation in conversations:
            db.session.delete(conversation)

        db.session.delete(profile.user)
        db.session.commit()
        flash("Le compte du tatoueur a été supprimé définitivement.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de supprimer ce compte.", "danger")

    return redirect(url_for("tatoueur.list_tatoueur_view"))
