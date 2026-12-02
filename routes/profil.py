"""Profil personnel et public : consultation et mise à jour de l'identité du membre."""

import os
import uuid
from datetime import datetime

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    current_app,
    abort,
)

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import func, or_
from werkzeug.utils import secure_filename

from config import db
from models import User, Profile, Post, SubscriptionPlan, UserSubscription


profil = Blueprint(
    "profil",
    __name__,
    url_prefix="/profil"
)

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 5 Mo


def get_current_user():
    """Retourne l'utilisateur connecté."""
    user_id = session.get("user_id")

    if not user_id:
        return None

    return db.session.get(User, user_id)


def save_image(file):
    """Vérifie et enregistre une image dans static/uploads/."""

    if not file or not file.filename:
        return None

    original_filename = secure_filename(file.filename)

    if not original_filename or "." not in original_filename:
        raise ValueError("Le fichier doit avoir une extension valide.")

    extension = original_filename.rsplit(".", 1)[1].lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError(
            "Formats acceptés : JPG, JPEG, PNG et WEBP."
        )

    # Vérification de la taille du fichier.
    file.stream.seek(0, os.SEEK_END)
    file_size = file.stream.tell()
    file.stream.seek(0)

    if file_size > MAX_IMAGE_SIZE:
        raise ValueError("L'image ne doit pas dépasser 5 Mo.")

    upload_folder = os.path.join(
        current_app.static_folder,
        "uploads"
    )

    os.makedirs(upload_folder, exist_ok=True)

    new_filename = f"{uuid.uuid4().hex}.{extension}"
    file_path = os.path.join(upload_folder, new_filename)

    file.save(file_path)

    return new_filename


def get_profile(user):
    """Récupère le profil associé à un utilisateur."""
    return Profile.query.filter_by(user_id=user.id).first()


def get_user_publications(user_id):
    """Retourne les publications d'un profil, de la plus récente à la plus ancienne."""
    return (
        Post.query
        .filter_by(user_id=user_id)
        .order_by(Post.date_creation.desc(), Post.id.desc())
        .all()
    )


def get_abonnement_actif(user_id):
    """Retourne l'offre actuellement active d'un membre, s'il en a une."""
    maintenant = datetime.utcnow()
    return (
        UserSubscription.query.join(SubscriptionPlan).filter(
            UserSubscription.user_id == user_id,
            UserSubscription.statut == "actif",
            or_(
                UserSubscription.date_fin.is_(None),
                UserSubscription.date_fin >= maintenant,
            ),
        ).order_by(
            UserSubscription.date_debut.desc(),
            UserSubscription.id.desc(),
        ).first()
    )



@profil.route("/")
def profil_view():
    """Affiche le profil de l'utilisateur connecté."""

    user = get_current_user()

    if user is None:
        return redirect(url_for("auth.login_view"))

    # Vérifier si l'utilisateur connecté est propriétaire du profil
    is_owner = session.get("user_id") == user.id

    # Récupérer le profil de l'utilisateur
    profile = get_profile(user)
    publications = get_user_publications(user.id)

    context = {
        "page": "profil",
        "user": user,
        "profile": profile,
        "is_owner": is_owner,
        "publications": publications,
        "publications_count": len(publications),
        "annee_count": profile.annees_experience if profile else 0,
        "abonnement_actif": get_abonnement_actif(user.id),
    }
    return render_template("pages/users/profil.html", **context)

    
    
@profil.route("/utilisateur/<int:user_id>")
def profil_public(user_id):
    """Afficher le profil public d'un utilisateur."""

    # Chercher l'utilisateur dans la base de données
    user = db.session.get(User, user_id)

    if user is None:
        abort(404)

    # Chercher le profil associé à cet utilisateur
    profile = Profile.query.filter_by(user_id=user.id).first()

    if profile is None:
        abort(404, description="Le profil de cet utilisateur n'existe pas.")

    # Déterminer si le profil affiché appartient à l'utilisateur connecté
    utilisateur_connecte = get_current_user()

    is_own_profile = (
        utilisateur_connecte is not None
        and utilisateur_connecte.id == user.id
    )
    publications = get_user_publications(user.id)

    context = {
        "page": "profil",
        "user": user,
        "profile": profile,
        "is_owner": is_own_profile,
        "publications": publications,
        "publications_count": len(publications),
        "annee_count": profile.annees_experience if profile else 0,
        "abonnement_actif": get_abonnement_actif(user.id),
    }
    return render_template("pages/users/profil.html", **context)


@profil.route("/modifier", methods=["GET", "POST"])
def edit_profil():
    """Affiche et traite le formulaire de modification du profil."""

    user = get_current_user()

    if user is None:
        return redirect(url_for("auth.login_view"))

    profile = get_profile(user)

    errors = []
    success = []

    # Valeurs initiales pour le formulaire.
    name = profile.name if profile else ""
    pseudo = profile.pseudo if profile else ""
    address = profile.address if profile else ""
    profession = (
        profile.profession
        if profile and profile.profession
        else "Passionné de tatouage"
    )
    specialites = profile.specialites if profile else ""
    biographie = profile.biographie if profile else ""
    localisation = profile.localisation if profile else ""
    annees_experience = profile.annees_experience if profile else 0

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        pseudo = request.form.get("pseudo", "").strip()
        address = request.form.get("address", "").strip()
        profession = request.form.get("profession", "").strip()
        specialites = request.form.get("specialites", "").strip()
        biographie = request.form.get("biographie", "").strip()
        localisation = request.form.get("localisation", "").strip()
        annees_brutes = request.form.get("annees_experience", "").strip()

        try:
            annees_experience = (
                int(annees_brutes) if annees_brutes else 0
            )
        except ValueError:
            errors.append(
                "Les années d'expérience doivent être un nombre entier."
            )

        avatar_file = request.files.get("avatar")
        couverture_file = request.files.get("couverture")

        # Validation du nom.
        if not name:
            errors.append("Le nom complet est obligatoire.")
        elif len(name) > 100:
            errors.append(
                "Le nom ne doit pas dépasser 100 caractères."
            )

        # Validation du pseudo.
        if not pseudo:
            errors.append("Le pseudo est obligatoire.")
        elif len(pseudo) > 50:
            errors.append(
                "Le pseudo ne doit pas dépasser 50 caractères."
            )
        elif not all(
            character.isalnum() or character in "_-."
            for character in pseudo
        ):
            errors.append(
                "Le pseudo peut contenir des lettres, des chiffres, "
                "des points, des tirets et des underscores."
            )

        # Vérifie si le pseudo est utilisé par un autre profil.
        if pseudo and len(pseudo) <= 50:
            existing_profile = Profile.query.filter(
                func.lower(Profile.pseudo) == pseudo.lower(),
                Profile.user_id != user.id
            ).first()

            if existing_profile:
                errors.append("Ce pseudo est déjà utilisé.")

        if len(address) > 255:
            errors.append(
                "L'adresse ne doit pas dépasser 255 caractères."
            )

        if len(profession) > 100:
            errors.append(
                "La profession ne doit pas dépasser 100 caractères."
            )

        if len(specialites) > 255:
            errors.append(
                "Les spécialités ne doivent pas dépasser 255 caractères."
            )

        if len(localisation) > 150:
            errors.append(
                "La localisation ne doit pas dépasser 150 caractères."
            )

        if len(biographie) > 1000:
            errors.append(
                "La biographie ne doit pas dépasser 1000 caractères."
            )

        if not 0 <= annees_experience <= 60:
            errors.append(
                "Les années d'expérience doivent être comprises entre 0 et 60."
            )

        # Validation des extensions avant l'enregistrement.
        for image_file, label in (
            (avatar_file, "L'avatar"),
            (couverture_file, "La couverture"),
        ):
            if image_file and image_file.filename:
                filename = secure_filename(image_file.filename)

                if not filename or "." not in filename:
                    errors.append(
                        f"{label} doit avoir une extension valide."
                    )
                    continue

                extension = filename.rsplit(".", 1)[1].lower()

                if extension not in ALLOWED_EXTENSIONS:
                    errors.append(
                        f"{label} doit être au format JPG, JPEG, PNG ou WEBP."
                    )

                # Contrôle de la taille.
                image_file.stream.seek(0, os.SEEK_END)
                file_size = image_file.stream.tell()
                image_file.stream.seek(0)

                if file_size > MAX_IMAGE_SIZE:
                    errors.append(
                        f"{label} ne doit pas dépasser 5 Mo."
                    )

        if not errors:
            try:
                # Crée un profil s'il n'existe pas.
                if profile is None:
                    profile = Profile(
                        user_id=user.id,
                        name=name,
                        pseudo=pseudo,
                    )
                    db.session.add(profile)

                # Met à jour les informations.
                profile.name = name
                profile.pseudo = pseudo
                profile.address = address or None
                profile.profession = (
                    profession or "Passionné de tatouage"
                )
                profile.specialites = specialites or None
                profile.biographie = biographie or None
                profile.localisation = localisation or None
                profile.annees_experience = annees_experience

                # Enregistre l'avatar si un nouveau fichier est fourni.
                if avatar_file and avatar_file.filename:
                    profile.avatar = save_image(avatar_file)

                # Enregistre la couverture si un nouveau fichier est fourni.
                if couverture_file and couverture_file.filename:
                    profile.couverture = save_image(couverture_file)

                db.session.commit()

                return redirect(url_for("profil.profil_view"))

            except ValueError as error:
                db.session.rollback()
                errors.append(str(error))

            except SQLAlchemyError:
                db.session.rollback()

                current_app.logger.exception(
                    "Erreur SQL lors de la modification du profil."
                )

                errors.append(
                    "Impossible d'enregistrer le profil. "
                    "Vérifiez les données et réessayez."
                )

            except OSError:
                db.session.rollback()

                current_app.logger.exception(
                    "Erreur lors de l'enregistrement d'une image."
                )

                errors.append(
                    "Impossible d'enregistrer l'image. Réessayez."
                )

    context = {
        "page": "profil",
        "user": user,
        "profile": profile,
        "errors": errors,
        "success": success,
        "name": name,
        "pseudo": pseudo,
        "address": address,
        "profession": profession,
        "specialites": specialites,
        "biographie": biographie,
        "localisation": localisation,
        "annees_experience": annees_experience,
    }
    return render_template("pages/users/edit_profil.html", **context)
