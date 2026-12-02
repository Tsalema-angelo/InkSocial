"""Contrôle d'accès : session relue en base, pages réservées aux visiteurs et aux rôles."""

from functools import wraps

from flask import session, redirect, url_for, flash

from config import db
from models import User


def get_session_user():
    """Retourne l'utilisateur courant depuis la base, jamais depuis la session seule."""
    user_id = session.get("user_id")
    if user_id is None:
        return None

    try:
        user = db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        user = None

    if (
        user is None
        or not user.is_active
        or session.get("auth_version") != user.token_version
    ):
        # Une session qui référence un compte supprimé ou invalide ne doit pas
        # empêcher une nouvelle connexion, ni donner accès à une page protégée.
        session.clear()
        return None

    return user

# Si connecté on peut pas entrer dans login et register
def guest_required(view):
    """Réserve une page aux visiteurs : un membre déjà connecté est renvoyé à l'accueil."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):

        # Seul un compte toujours existant est considéré comme connecté.
        if get_session_user() is not None:

            return redirect(
                url_for("main.home_view")
            )

        return view(*args, **kwargs)

    return wrapped_view

# pour les pages protégées
def role_required(*roles):
    """Exige une session valide dont le rôle en base figure dans la liste autorisée."""

    def decorator(view):

        @wraps(view)
        def wrapped_view(*args, **kwargs):

            user = get_session_user()

            # Pas connecté, ou session devenue invalide.
            if user is None:
                flash(
                    "Vous devez être connecté.",
                    "warning"
                )

                return redirect(
                    url_for("auth.login_view")
                )

            # Le rôle est lu dans la base à chaque requête : un changement de
            # rôle est donc appliqué sans attendre une nouvelle connexion.
            if user.role not in roles:

                flash(
                    "Vous n'avez pas accès à cette page.",
                    "error"
                )

                return redirect(
                    url_for("main.home_view")
                )

            return view(*args, **kwargs)

        return wrapped_view

    return decorator
