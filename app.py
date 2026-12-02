import os

from flask import (
    Flask,
    current_app,
    g,
    redirect,
    render_template,
    render_template_string,
    request,
    session,
    url_for,
)
from jinja2 import TemplateNotFound
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.serving import WSGIRequestHandler

from config import Config, db, mail
from flask_migrate import Migrate
from sqlalchemy import or_
from realtime import socketio
from models import SettingsAdmin, User
from utils.security import csrf_token, enforce_csrf


from routes import ( 
                    
    main ,feed ,admin ,auth ,profil,
    notification ,message ,setting,
    search ,utilisateur ,tatoueur,
    publication,abonement,paiement,
    signal,settings_admin,
    verification, presence
    
    )

def create_app(config_object=Config):
    """Construit l'application afin de permettre une configuration de test sûre."""
    app = Flask(__name__)
    app.config.from_object(config_object)
    app.config["MAX_CONTENT_LENGTH"] = 35 * 1024 * 1024

    # o2switch termine la TLS devant l'application : sans ProxyFix,
    # request.is_secure reste faux et les cookies Secure/HSTS ne s'activent pas.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    mail.init_app(app)
    socketio.init_app(app)
    migrate.init_app(app, db)

    app.register_blueprint(main)
    app.register_blueprint(feed)
    app.register_blueprint(admin)
    app.register_blueprint(auth)
    app.register_blueprint(profil)
    app.register_blueprint(notification)
    app.register_blueprint(message)
    app.register_blueprint(setting)
    app.register_blueprint(search)
    app.register_blueprint(utilisateur)
    app.register_blueprint(tatoueur)
    app.register_blueprint(publication)
    app.register_blueprint(abonement)
    app.register_blueprint(paiement)
    app.register_blueprint(signal)
    app.register_blueprint(settings_admin)
    app.register_blueprint(verification)
    app.register_blueprint(presence)

    # Ces processeurs restent disponibles pour les applications de test créées
    # par la factory, notamment pour les champs CSRF des templates.
    app.context_processor(injecter_compteur_messages)
    app.context_processor(injecter_compteur_verifications)
    app.context_processor(injecter_utilisateur_connecte)
    app.context_processor(injecter_coordonnees_footer)
    app.context_processor(global_variables)
    app.before_request(enforce_authenticated_session)
    app.before_request(enforce_csrf)
    app.after_request(ajouter_en_tetes_securite)
    app.errorhandler(400)(bad_request)
    app.errorhandler(403)(forbidden)
    app.errorhandler(404)(page_not_found)
    app.errorhandler(405)(method_not_allowed)
    app.errorhandler(500)(internal_error)

    return app

# pour le count de message du navigateur 

def injecter_compteur_messages():
    total = 0
    total_notifications_non_lues = 0
    user_id = session.get("user_id")

    if user_id is not None:
        try:
            user_id = int(user_id)

            # Import local pour éviter les imports circulaires
            from models import User, Conversation, Message, Notification

            utilisateur = db.session.get(User, user_id)

            if utilisateur is not None:
                total = (
                    db.session.query(db.func.count(Message.id))
                    .join(
                        Conversation,
                        Message.conversation_id == Conversation.id
                    )
                    .filter(
                        or_(
                            Conversation.user1_id == user_id,
                            Conversation.user2_id == user_id
                        ),
                        Message.expediteur_id != user_id,
                        Message.lu.is_(False)
                    )
                    .scalar()
                    or 0
                )

            total_notifications_non_lues = (
                db.session.query(db.func.count(Notification.id))
                .filter(
                    Notification.recipient_id == user_id,
                    Notification.is_read.is_(False),
                )
                .scalar()
                or 0
            )

        except (TypeError, ValueError):
            total = 0
            total_notifications_non_lues = 0

    return {
        "total_messages_non_lus": total,
        "total_notifications_non_lues": total_notifications_non_lues,
    }


def injecter_compteur_verifications():
    total = 0
    total_utilisateurs = 0
    total_paiements_attente = 0
    total_signalements_a_traiter = 0
    messages_contact_en_attente = 0
    user_id = session.get("user_id")

    if user_id is not None:
        try:
            from models import (
                ContactMessage,
                Signalement,
                SubscriptionPayment,
                User,
                VerificationTatoueur,
            )

            utilisateur = db.session.get(User, int(user_id))

            if utilisateur and utilisateur.role == "admin":
                total_utilisateurs = User.query.count()
                total = VerificationTatoueur.query.filter_by(
                    statut="en_attente"
                ).count()
                total_paiements_attente = SubscriptionPayment.query.filter_by(
                    statut="attente"
                ).count()
                total_signalements_a_traiter = Signalement.query.filter(
                    Signalement.statut != "traite"
                ).count()
                messages_contact_en_attente = ContactMessage.query.filter(
                    ContactMessage.response.is_(None)
                ).count()
        except (TypeError, ValueError):
            total = 0
            total_utilisateurs = 0
            total_paiements_attente = 0
            total_signalements_a_traiter = 0
            messages_contact_en_attente = 0

    return {
        "nombre_utilisateurs": total_utilisateurs,
        "demandes_verification_en_attente": total,
        "paiements_en_attente": total_paiements_attente,
        "signalements_a_traiter": total_signalements_a_traiter,
        "messages_contact_en_attente": messages_contact_en_attente,
    }


def injecter_utilisateur_connecte():
    """Fournit l'utilisateur connecté aux en-têtes des pages admin."""
    user_id = session.get("user_id")

    if user_id is None:
        return {"utilisateur": None}

    try:
        utilisateur = db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        utilisateur = None

    return {"utilisateur": utilisateur}


def injecter_coordonnees_footer():
    """Expose les coordonnées de l'administrateur actuellement en fonction.

    Le rôle est relu en base à chaque page : après un transfert
    d'administration, le footer ne conserve donc jamais les coordonnées de
    l'ancien administrateur.
    """
    administrateur = (
        User.query
        .filter(User.role == "admin")
        .order_by(User.id.asc())
        .first()
    )
    parametres = SettingsAdmin.query.order_by(SettingsAdmin.id.asc()).first()
    email = (
        administrateur.email
        if administrateur and administrateur.email
        else (
            parametres.site_email
            if parametres and parametres.site_email
            else "contact@inksocial.com"
        )
    )
    telephone = administrateur.telephone if administrateur and administrateur.telephone else ""
    telephone_lien = "".join(
        caractere for caractere in telephone if caractere.isdigit() or caractere == "+"
    )
    return {
        "footer_contact": {
            "email": email,
            "telephone": telephone,
            "telephone_lien": telephone_lien,
        }
    }


def enforce_authenticated_session():
    """Invalide partout les sessions obsolètes, désactivées ou réinitialisées."""
    user_id = session.get("user_id")
    if user_id is None:
        return
    try:
        user = db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        user = None
    if (
        user is None
        or not user.is_active
        or session.get("auth_version") != user.token_version
    ):
        session.clear()

def global_variables():
    return {
        "site_name": "InkSocial",
        "author": "Tsalema",
        "csrf_token": csrf_token,
    }


def page_not_found(error):
    # return render_template("404.html")
    return redirect(url_for('main.home_view'))


def ajouter_en_tetes_securite(response):
    """Applique les en-têtes de sécurité à toutes les réponses HTTP."""
    response.headers.pop("Server", None)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault(
        "Referrer-Policy", "strict-origin-when-cross-origin"
    )
    response.headers.setdefault(
        "Permissions-Policy",
        "accelerometer=(), autoplay=(), camera=(), geolocation=(), "
        "gyroscope=(), microphone=(), payment=(), usb=()",
    )
    # Les scripts inline et gestionnaires on* existants imposent encore
    # 'unsafe-inline' pour script-src ; aucune origine externe n'est autorisée.
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; base-uri 'self'; object-src 'none'; "
        "frame-ancestors 'none'; form-action 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; "
        "connect-src 'self' ws: wss:; media-src 'self'; "
        "worker-src 'self' blob:; manifest-src 'self';",
    )
    if request.path.startswith("/auth/") or request.path.startswith("/admin/"):
        response.headers["Cache-Control"] = "no-store, private"
    if os.environ.get("INKSOCIAL_PRODUCTION") == "1" and request.is_secure:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


def _error_page(code, message):
    try:
        return render_template("errors/generic.html", code=code, message=message), code
    except TemplateNotFound:
        return (
            render_template_string(
                "<!doctype html><html lang=\"fr\"><head><meta charset=\"utf-8\">"
                "<title>{{ code }}</title></head><body><h1>{{ code }}</h1>"
                "<p>{{ message }}</p>"
                "<a href=\"{{ url_for('main.home_view') }}\">Accueil</a>"
                "</body></html>",
                code=code,
                message=message,
            ),
            code,
        )


def bad_request(error):
    return _error_page(400, "Requête invalide.")


def forbidden(error):
    return _error_page(403, "Accès refusé.")


def method_not_allowed(error):
    return _error_page(405, "Méthode non autorisée.")


def internal_error(error):
    current_app.logger.error("Erreur interne : %s", error)
    return _error_page(500, "Une erreur est survenue.")


class NoServerHeaderHandler(WSGIRequestHandler):
    """Ne pas annoncer la version de Werkzeug en développement."""

    def send_response(self, code, message=None):
        self.log_request(code)
        self.send_response_only(code, message)
        self.send_header("Date", self.date_time_string())


migrate = Migrate()
app = create_app()


if __name__ == '__main__':
    socketio.run(
        app,
        host="0.0.0.0",
        port=5000,
        debug=os.environ.get("FLASK_DEBUG") == "1",
        request_handler=NoServerHeaderHandler,
        allow_unsafe_werkzeug=True,
    )
