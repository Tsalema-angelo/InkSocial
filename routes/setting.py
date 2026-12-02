
"""Paramètres du compte : profil, mot de passe et suppression du compte."""

from datetime import datetime

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
)
from werkzeug.security import (
    check_password_hash,
    generate_password_hash,
)

from config import db
from models import User, Profile
from utils.security import password_errors


setting = Blueprint(
    "setting",
    __name__,
    url_prefix="/setting"
)


def utilisateur_connecte():

    user_id = session.get("user_id")

    if not user_id:
        return None

    return db.session.get(User, user_id)


# =====================================
# PAGE PARAMETRES
# =====================================

@setting.route("/Parametre", methods=["GET", "POST"])
def setting_list_view():
    """Affiche et enregistre les informations de profil du compte connecté."""

    user = utilisateur_connecte()

    if not user:
        flash("Veuillez vous connecter.", "warning")
        return redirect(url_for("auth.login_view"))

    profile = user.profile

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        pseudo = request.form.get("pseudo", "").strip().lstrip("@")
        email = request.form.get("email", "").strip().lower()
        telephone = request.form.get("telephone", "").strip()

        # Vérifier les champs obligatoires
        if not name or not pseudo or not email:
            flash("Veuillez remplir tous les champs obligatoires.", "danger")

        else:

            # Vérifier si le pseudo existe déjà
            pseudo_existant = Profile.query.filter(
                Profile.pseudo == pseudo,
                Profile.id != profile.id
            ).first()

            # Vérifier si l'email existe déjà
            email_existant = User.query.filter(
                User.email == email,
                User.id != user.id
            ).first()

            if pseudo_existant:
                flash("Ce nom d'utilisateur est déjà utilisé.", "danger")

            elif email_existant:
                flash("Cette adresse email est déjà utilisée.", "danger")

            else:

                profile.name = name
                profile.pseudo = pseudo

                user.email = email
                user.telephone = telephone or None

                try:
                    db.session.commit()
                    flash("Vos informations ont été modifiées.", "success")

                except Exception:
                    db.session.rollback()
                    flash("Une erreur est survenue lors de la modification.", "danger")

        return redirect(url_for("setting.setting_list_view"))

    context = {
        "page": "setting",
        "user": user,
        "profile": profile,
        "date_inscription": getattr(user, "date_creation", None),
    }

    return render_template(
        "pages/users/settings.html",
        **context
    )


# =====================================
# MODIFIER LE MOT DE PASSE
# =====================================

@setting.route("/modifier-mot-de-passe", methods=["POST"])
def modifier_mot_de_passe():
    """Change le mot de passe après vérification de l'ancien."""

    user = utilisateur_connecte()

    if not user:
        flash("Veuillez vous connecter.", "warning")
        return redirect(url_for("auth.login_view"))

    ancien = request.form.get("ancien_password", "")
    nouveau = request.form.get("nouveau_password", "")
    confirmation = request.form.get("confirmation_password", "")

    if not check_password_hash(user.password, ancien):

        flash("Votre ancien mot de passe est incorrect.", "danger")

    elif password_errors(nouveau):

        flash(" ".join(password_errors(nouveau)), "danger")

    elif nouveau != confirmation:

        flash("Les deux mots de passe ne correspondent pas.", "danger")

    else:

        user.password = generate_password_hash(nouveau)
        user.password_changed_at = datetime.utcnow()
        # Invalide les autres sessions : un mot de passe changé ne doit pas
        # laisser une session volée rester connectée.
        user.token_version += 1

        try:
            db.session.commit()
            session.clear()
            flash("Votre mot de passe a été modifié. Veuillez vous reconnecter.", "success")
            return redirect(url_for("auth.login_view"))

        except Exception:
            db.session.rollback()
            flash("Impossible de modifier votre mot de passe.", "danger")

    return redirect(url_for("setting.setting_list_view"))


# =====================================
# SUPPRIMER LE COMPTE
# =====================================

@setting.route("/supprimer-compte", methods=["POST"])
def supprimer_compte():
    """Supprime le compte connecté après confirmation du mot de passe."""

    user = utilisateur_connecte()

    if not user:
        flash("Veuillez vous connecter.", "warning")
        return redirect(url_for("auth.login_view"))

    password = request.form.get("password", "")

    confirmation = request.form.get("confirmation", "")

    if confirmation != "SUPPRIMER":

        flash("Veuillez confirmer la suppression du compte.", "danger")

    elif not check_password_hash(user.password, password):

        flash("Mot de passe incorrect.", "danger")

    else:

        try:
            db.session.delete(user)
            db.session.commit()

            session.clear()

            flash("Votre compte a été supprimé.", "success")

            return redirect(url_for("auth.login_view"))

        except Exception:
            db.session.rollback()
            flash("Impossible de supprimer votre compte.", "danger")

    return redirect(url_for("setting.setting_list_view"))
