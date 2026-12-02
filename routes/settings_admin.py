"""Paramètres globaux du site réservés à l'administrateur."""

from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from config import db
from models import SettingsAdmin, User

settings_admin = Blueprint(
    "settings_admin",
    __name__,
    url_prefix="/settings_admin"
)


@settings_admin.route("/settings_admin", methods=["GET", "POST"])
def list_settings_admin_view():
    """Lit et met à jour le nom, l'e-mail et les options globales du site."""

    # Vérifier la connexion
    user_id = session.get("user_id")

    if not user_id:
        return redirect(url_for("auth.login_view"))

    # Vérifier si l'utilisateur est administrateur
    user = db.session.get(User, user_id)

    if not user or user.role != "admin":
        return redirect(url_for("auth.login_view"))

    # Récupérer les paramètres
    settings = db.session.get(SettingsAdmin, 1)

    # Créer les paramètres s'ils n'existent pas
    if settings is None:
        settings = SettingsAdmin(id=1)
        db.session.add(settings)
        db.session.commit()

    errors = []
    success = None

    # Enregistrement
    if request.method == "POST":

        site_name = request.form.get("site_name", "").strip()
        site_email = request.form.get("site_email", "").strip()
        site_description = request.form.get("site_description", "").strip()

        if not site_name:
            errors.append("Le nom de la plateforme est obligatoire.")

        if len(site_name) > 100:
            errors.append("Le nom ne doit pas dépasser 100 caractères.")

        if len(site_email) > 150:
            errors.append("L'adresse e-mail est trop longue.")

        if not errors:

            settings.site_name = site_name
            settings.site_email = site_email or None
            settings.site_description = site_description

            settings.allow_registration = (
                request.form.get("allow_registration") == "1"
            )

            settings.require_approval = (
                request.form.get("require_approval") == "1"
            )

            settings.email_notifications = (
                request.form.get("email_notifications") == "1"
            )

            try:
                db.session.commit()
                success = "Les paramètres ont été enregistrés avec succès."

            except Exception:
                db.session.rollback()
                errors.append("Une erreur est survenue pendant l'enregistrement.")

    context = {
        "page": "settings_admin",
        "settings": settings,
        "errors": errors,
        "success": success
    }

    return render_template(
        "pages/Admin/settings/list.html",
        **context
    )
