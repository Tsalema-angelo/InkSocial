"""Parcours d'authentification sécurisé d'InkSocial.

Les jetons envoyés par e-mail sont aléatoires, hachés en base, temporaires et
consommés une seule fois. Les sessions restent compatibles avec les routes
historiques qui utilisent ``session['user_id']``.
"""

from datetime import datetime
from hashlib import sha256
import secrets

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

from config import db
from decorators import get_session_user, guest_required
from models import AuthRateLimit, AuthToken, User
from services.email_service import send_transactional_email
from utils.security import csrf_is_valid, normalize_and_validate_email, password_errors


auth = Blueprint("auth", __name__, url_prefix="/auth")

VERIFY_EMAIL = "verify_email"
RESET_PASSWORD = "reset_password"


def _hash(value):
    return sha256(value.encode("utf-8")).hexdigest()


def _client_ip():
    """Retourne l'IP fournie par le serveur (proxy de confiance à configurer)."""
    return request.remote_addr or "unknown"


def _token_for(user, purpose, lifetime):
    """Invalide les anciens liens de même type et crée un lien à usage unique."""
    now = datetime.utcnow()
    AuthToken.query.filter_by(user_id=user.id, purpose=purpose, used_at=None).update(
        {AuthToken.used_at: now}, synchronize_session=False
    )
    raw_token = secrets.token_urlsafe(32)
    db.session.add(
        AuthToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=_hash(raw_token),
            expires_at=now + lifetime,
        )
    )
    return raw_token


def _valid_token(raw_token, purpose):
    token = AuthToken.query.filter_by(token_hash=_hash(raw_token), purpose=purpose).first()
    if token is None or token.used_at is not None or token.expires_at <= datetime.utcnow():
        return None
    user = db.session.get(User, token.user_id)
    if user is None or not user.is_active:
        return None
    return token, user


def _limit_identifiers(email=None):
    identifiers = [f"ip:{_client_ip()}"]
    if email:
        identifiers.append(f"email:{email}")
    return identifiers


def _is_rate_limited(action, identifiers):
    now = datetime.utcnow()
    for identifier in identifiers:
        item = AuthRateLimit.query.filter_by(
            action=action, identifier_hash=_hash(identifier)
        ).first()
        if item and item.locked_until and item.locked_until > now:
            return True
    return False


def _record_failed_attempt(action, identifiers, maximum, window, lockout):
    """Compte les échecs sans stocker l'e-mail ou l'IP en clair."""
    now = datetime.utcnow()
    for identifier in identifiers:
        identifier_hash = _hash(identifier)
        item = AuthRateLimit.query.filter_by(
            action=action, identifier_hash=identifier_hash
        ).first()
        if item is None:
            item = AuthRateLimit(
                action=action,
                identifier_hash=identifier_hash,
                attempts=0,
                window_started_at=now,
            )
            db.session.add(item)
        if now - item.window_started_at >= window:
            item.attempts = 0
            item.window_started_at = now
            item.locked_until = None
        item.attempts += 1
        if item.attempts >= maximum:
            item.locked_until = now + lockout


def _clear_rate_limit(action, identifiers):
    for identifier in identifiers:
        item = AuthRateLimit.query.filter_by(
            action=action, identifier_hash=_hash(identifier)
        ).first()
        if item:
            db.session.delete(item)


def _csrf_error():
    flash("Votre formulaire a expiré. Veuillez réessayer.", "error")


def _send_verification(user, raw_token):
    verification_url = url_for("auth.verify_email_view", token=raw_token, _external=True)
    return send_transactional_email(
        user.email,
        "Confirmez votre adresse e-mail InkSocial",
        "verify_email",
        verification_url=verification_url,
        user=user,
    )


def _send_reset(user, raw_token):
    reset_url = url_for("auth.password_reset_view", token=raw_token, _external=True)
    return send_transactional_email(
        user.email,
        "Réinitialisez votre mot de passe InkSocial",
        "reset_password",
        reset_url=reset_url,
        user=user,
    )


@auth.route("/inscription", methods=["GET", "POST"])
@guest_required
def register_view():
    """Crée un compte inactif jusqu'à confirmation de l'e-mail."""
    errors = []
    email = request.form.get("email", "")
    if request.method == "POST":
        if not csrf_is_valid():
            _csrf_error()
            context = {"page": "register", "errors": errors, "email": email}
            return render_template("pages/auth/register.html", **context), 400
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")
        try:
            email = normalize_and_validate_email(email)
        except ValueError as error:
            errors.append(str(error))
        errors.extend(password_errors(password))
        if password != password_confirm:
            errors.append("Les mots de passe ne correspondent pas.")
        if not errors and User.query.filter_by(email=email).first() is not None:
            errors.append("Cette adresse e-mail est déjà utilisée.")
        if not errors:
            user = User(
                email=email,
                password=generate_password_hash(password),
                email_verified=False,
                is_active=True,
            )
            try:
                db.session.add(user)
                db.session.flush()
                raw_token = _token_for(
                    user, VERIFY_EMAIL, current_app.config["EMAIL_VERIFICATION_MAX_AGE"]
                )
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                errors.append("Cette adresse e-mail est déjà utilisée.")
            except SQLAlchemyError:
                db.session.rollback()
                current_app.logger.exception("Impossible de créer le compte.")
                errors.append("Impossible de créer le compte pour le moment. Réessayez plus tard.")
            else:
                if _send_verification(user, raw_token):
                    flash("Compte créé. Consultez votre boîte e-mail pour l'activer.", "success")
                else:
                    flash(
                        "Compte créé, mais l'e-mail n'a pas pu être envoyé. "
                        "Utilisez le lien de renvoi pour recevoir une nouvelle confirmation.",
                        "warning",
                    )
                return redirect(url_for("auth.login_view"))
            
    context = {"page": "register", "errors": errors, "email": email}
    return render_template("pages/auth/register.html", **context)


@auth.route("/verifier-email/<token>", methods=["GET", "POST"])
@guest_required
def verify_email_view(token):
    """Active le compte si le jeton de confirmation est valide et non consommé."""
    result = _valid_token(token, VERIFY_EMAIL)
    if result is None:
        context = {"page": "verify_email", "invalid": True}
        return render_template("pages/auth/verify_email.html", **context), 400
    auth_token, user = result
    if request.method == "POST":
        if not csrf_is_valid():
            _csrf_error()
            context = {"page": "verify_email", "token": token}
            return render_template("pages/auth/verify_email.html", **context), 400
        auth_token.used_at = datetime.utcnow()
        user.email_verified = True
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Impossible de confirmer l'adresse e-mail.")
            flash("La confirmation a échoué. Veuillez réessayer.", "error")
            return redirect(url_for("auth.login_view"))
        flash("Votre adresse e-mail est confirmée. Vous pouvez vous connecter.", "success")
        return redirect(url_for("auth.login_view"))
    context = {"page": "verify_email", "token": token}
    return render_template("pages/auth/verify_email.html", **context)


@auth.route("/renvoyer-confirmation", methods=["GET", "POST"])
@guest_required
def resend_verification_view():
    """Renvoie un e-mail de confirmation sans révéler si l'adresse existe."""
    email = request.form.get("email", "")
    if request.method == "POST":
        if not csrf_is_valid():
            _csrf_error()
            context = {"page": "resend_verification", "email": email}
            return render_template("pages/auth/resend_verification.html", **context), 400
        try:
            normalized_email = normalize_and_validate_email(email)
        except ValueError:
            normalized_email = None
        identifiers = _limit_identifiers(normalized_email)
        if normalized_email and not _is_rate_limited("verification", identifiers):
            user = User.query.filter_by(email=normalized_email).first()
            if user is not None and user.is_active and not user.email_verified:
                try:
                    raw_token = _token_for(user, VERIFY_EMAIL, current_app.config["EMAIL_VERIFICATION_MAX_AGE"])
                    db.session.commit()
                    _send_verification(user, raw_token)
                except SQLAlchemyError:
                    db.session.rollback()
                    current_app.logger.exception("Impossible de créer un jeton de confirmation.")
            elif normalized_email:
                _record_failed_attempt(
                    "verification", identifiers,
                    current_app.config["RESET_RATE_LIMIT_ATTEMPTS"],
                    current_app.config["RESET_RATE_LIMIT_WINDOW"],
                    current_app.config["RESET_RATE_LIMIT_LOCKOUT"],
                )
                db.session.commit()
        flash("Si un compte en attente correspond à cette adresse, un e-mail a été envoyé.", "success")
        return redirect(url_for("auth.login_view"))
    context = {"page": "resend_verification", "email": email}
    return render_template("pages/auth/resend_verification.html", **context)


@auth.route("/connexion", methods=["GET", "POST"])
@guest_required
def login_view():
    """Ouvre une session après contrôle du mot de passe, du compte et du rate limiting."""
    errors = []
    email = request.form.get("email", "")
    if request.method == "POST":
        if not csrf_is_valid():
            _csrf_error()
            context = {"page": "login", "errors": errors, "email": email}
            return render_template("pages/auth/login.html", **context), 400
        password = request.form.get("password", "")
        normalized_email = email.strip().lower()
        identifiers = _limit_identifiers(normalized_email)
        user = User.query.filter_by(email=normalized_email).first() if normalized_email else None
        is_valid = (
            not _is_rate_limited("login", identifiers)
            and user is not None
            and user.is_active
            and user.email_verified
            and check_password_hash(user.password, password)
        )
        if not is_valid:
            _record_failed_attempt(
                "login", identifiers,
                current_app.config["LOGIN_RATE_LIMIT_ATTEMPTS"],
                current_app.config["LOGIN_RATE_LIMIT_WINDOW"],
                current_app.config["LOGIN_RATE_LIMIT_LOCKOUT"],
            )
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
            errors.append("Connexion impossible. Vérifiez vos identifiants ou réessayez plus tard.")
        else:
            _clear_rate_limit("login", identifiers)
            user.last_seen = datetime.utcnow()
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                errors.append("Connexion impossible. Réessayez dans quelques instants.")
            else:
                remember = request.form.get("remember") == "on"
                session.clear()  # Prévention de la fixation de session.
                session["user_id"] = user.id
                session["auth_version"] = user.token_version
                session.permanent = remember
                flash("Connexion réussie.", "success")
                if user.role == "admin":
                    return redirect(url_for("admin.admin_view"))
                return redirect(url_for("profil.profil_view"))
    context = {"page": "login", "errors": errors, "email": email}
    return render_template("pages/auth/login.html", **context)


@auth.route("/mot-de-passe-oublie", methods=["GET", "POST"])
@guest_required
def forgot_password_view():
    """Démarre une réinitialisation par jeton à usage unique, réponse neutre."""
    email = request.form.get("email", "")
    if request.method == "POST":
        if not csrf_is_valid():
            _csrf_error()
            context = {"page": "forgot_password", "email": email}
            return render_template("pages/auth/forgot_password.html", **context), 400
        try:
            normalized_email = normalize_and_validate_email(email)
        except ValueError:
            normalized_email = None
        identifiers = _limit_identifiers(normalized_email)
        delivery_failed = False
        if normalized_email and not _is_rate_limited("reset", identifiers):
            user = User.query.filter_by(email=normalized_email).first()
            if user is not None and user.is_active:
                try:
                    raw_token = _token_for(user, RESET_PASSWORD, current_app.config["PASSWORD_RESET_MAX_AGE"])
                    db.session.commit()
                    # Un échec SMTP est journalisé par le service : il ne doit
                    # jamais être présenté comme un envoi réussi à l'utilisateur.
                    delivery_failed = not _send_reset(user, raw_token)
                except SQLAlchemyError:
                    db.session.rollback()
                    current_app.logger.exception("Impossible de créer un jeton de réinitialisation.")
                    delivery_failed = True
            else:
                _record_failed_attempt(
                    "reset", identifiers,
                    current_app.config["RESET_RATE_LIMIT_ATTEMPTS"],
                    current_app.config["RESET_RATE_LIMIT_WINDOW"],
                    current_app.config["RESET_RATE_LIMIT_LOCKOUT"],
                )
                db.session.commit()
        # PRG : aucun flash global. L'état est consommé sur la page dédiée et
        # l'adresse saisie n'est ni réaffichée ni placée dans l'URL.
        session["password_reset_request_status"] = (
            "delivery_issue" if delivery_failed else "submitted"
        )
        return redirect(url_for("auth.forgot_password_confirmation_view"))
    context = {"page": "forgot_password", "email": email}
    return render_template("pages/auth/forgot_password.html", **context)


@auth.route("/mot-de-passe-oublie/confirmation", methods=["GET"])
@guest_required
def forgot_password_confirmation_view():
    """Affiche le résultat neutre d'une demande de récupération de compte."""
    status = session.pop("password_reset_request_status", None)
    if status not in {"submitted", "delivery_issue"}:
        return redirect(url_for("auth.forgot_password_view"))
    context = {
        "page": "forgot_password",
        "delivery_issue": status == "delivery_issue",
    }
    return render_template("pages/auth/forgot_password_confirmation.html", **context)


@auth.route("/reinitialiser-mot-de-passe/<token>", methods=["GET", "POST"])
@guest_required
def password_reset_view(token):
    """Enregistre un nouveau mot de passe et invalide les sessions existantes."""
    result = _valid_token(token, RESET_PASSWORD)
    if result is None:
        context = {"page": "reset_password", "invalid": True}
        return render_template("pages/auth/reset_password.html", **context), 400
    auth_token, user = result
    error = None
    if request.method == "POST":
        if not csrf_is_valid():
            _csrf_error()
            context = {"page": "reset_password", "token": token}
            return render_template("pages/auth/reset_password.html", **context), 400
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")
        errors = password_errors(password)
        if password != password_confirm:
            errors.append("Les mots de passe ne correspondent pas.")
        if errors:
            error = " ".join(errors)
        else:
            user.password = generate_password_hash(password)
            user.password_changed_at = datetime.utcnow()
            user.token_version += 1
            auth_token.used_at = datetime.utcnow()
            AuthToken.query.filter_by(user_id=user.id, purpose=RESET_PASSWORD, used_at=None).update(
                {AuthToken.used_at: datetime.utcnow()}, synchronize_session=False
            )
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                current_app.logger.exception("Impossible de réinitialiser le mot de passe.")
                error = "Impossible de modifier le mot de passe. Réessayez plus tard."
            else:
                send_transactional_email(
                    user.email,
                    "Votre mot de passe InkSocial a été modifié",
                    "password_changed",
                    user=user,
                )
                flash("Votre mot de passe a été réinitialisé. Vous pouvez vous connecter.", "success")
                return redirect(url_for("auth.login_view"))
    context = {"page": "reset_password", "error": error, "token": token}
    return render_template("pages/auth/reset_password.html", **context)


@auth.route("/deconnexion", methods=["POST"])
def logout_view():
    """Ferme la session après vérification du jeton CSRF."""
    if not csrf_is_valid():
        _csrf_error()
        return redirect(url_for("main.home_view"))
    user = get_session_user()
    if user is not None:
        user.last_seen = None
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
    session.clear()
    flash("Vous êtes maintenant déconnecté.", "success")
    return redirect(url_for("main.home_view"))
