"""Primitives de validation et de protection utilisées par l'authentification."""

import hmac
import re
import secrets

from email_validator import EmailNotValidError, validate_email
from flask import abort, current_app, request, session


# Filtre UX rapide ; email-validator reste l'autorité côté serveur.
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def normalize_and_validate_email(value):
    """Normalise un e-mail et contrôle sa syntaxe puis son domaine/MX."""
    candidate = (value or "").strip()
    if not EMAIL_PATTERN.fullmatch(candidate):
        raise ValueError("Veuillez saisir une adresse e-mail valide.")
    try:
        result = validate_email(
            candidate,
            check_deliverability=current_app.config["EMAIL_VALIDATION_CHECK_DELIVERABILITY"],
        )
    except EmailNotValidError as error:
        raise ValueError("Cette adresse e-mail ou son domaine est invalide.") from error
    return result.normalized.lower()


def password_errors(password):
    """Politique de mot de passe explicite et vérifiée exclusivement au serveur."""
    errors = []
    if len(password) < 12:
        errors.append("Le mot de passe doit contenir au moins 12 caractères.")
    if len(password) > 128:
        errors.append("Le mot de passe ne doit pas dépasser 128 caractères.")
    if not re.search(r"[a-z]", password):
        errors.append("Le mot de passe doit contenir une minuscule.")
    if not re.search(r"[A-Z]", password):
        errors.append("Le mot de passe doit contenir une majuscule.")
    if not re.search(r"\d", password):
        errors.append("Le mot de passe doit contenir un chiffre.")
    if not re.search(r"[^\w\s]", password):
        errors.append("Le mot de passe doit contenir un caractère spécial.")
    return errors


def csrf_token():
    """Fournit le jeton CSRF de session, créé à la première demande."""
    token = session.get("_csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def csrf_is_valid():
    """Compare le jeton soumis (formulaire, en-tête ou JSON) au jeton de session.

    La comparaison reste à temps constant afin d'éviter les fuites par timing.
    """
    body = request.get_json(silent=True) or {}
    submitted = (
        request.form.get("csrf_token")
        or request.headers.get("X-CSRF-Token")
        or body.get("csrf_token", "")
    )
    expected = session.get("_csrf_token", "")
    return bool(
        submitted
        and expected
        and hmac.compare_digest(str(submitted), str(expected))
    )


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Ces routes vérifient déjà le jeton elles-mêmes (avec leur propre message
# utilisateur) : le hook global ne doit pas changer leur comportement.
CSRF_MANUAL_ENDPOINTS = {
    "admin.reply_contact_message",
    "admin.delete_contact_message",
    "auth.register_view",
    "auth.verify_email_view",
    "auth.resend_verification_view",
    "auth.login_view",
    "auth.forgot_password_view",
    "auth.password_reset_view",
    "auth.logout_view",
    "main.cookies_view",
    "message.conversation_view",
    "utilisateur.supprimer_utilisateur",
    # Ce transfert utilise un jeton dédié vérifié dans routes/admin.py.
    "admin.transfer_admin",
}


def enforce_csrf():
    """Bloque toute méthode sensible sans jeton CSRF valide."""
    if request.method not in UNSAFE_METHODS or request.endpoint is None:
        return
    if request.endpoint in CSRF_MANUAL_ENDPOINTS:
        return
    if not csrf_is_valid():
        abort(400, description="Jeton CSRF absent ou invalide.")
