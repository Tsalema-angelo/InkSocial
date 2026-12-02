"""Envoi centralisé des e-mails transactionnels InkSocial."""

from flask import current_app, render_template
from flask_mail import Message

from config import mail


def send_transactional_email(recipient, subject, template_name, **context):
    """Envoie un e-mail HTML et journalise sans exposer de secret."""
    config = current_app.config
    serveur_distant = config.get("MAIL_SERVER") not in {
        None, "", "localhost", "127.0.0.1", "::1",
    }
    identifiants_absents = not (
        config.get("MAIL_USERNAME") and config.get("MAIL_PASSWORD")
    )
    if (
        not config.get("MAIL_SUPPRESS_SEND")
        and serveur_distant
        and identifiants_absents
    ):
        # Évite une tentative SMTP qui échouerait après un long délai et
        # indique clairement le réglage manquant dans la console.
        current_app.logger.error(
            "E-mail non envoyé : SMTP_USERNAME et SMTP_PASSWORD ne sont pas "
            "configurés. Renseignez-les dans le fichier .env (Gmail : mot de "
            "passe d'application) puis redémarrez l'application."
        )
        return False
    try:
        message = Message(
            subject=subject,
            recipients=[recipient],
            html=render_template(f"emails/{template_name}.html", **context),
            body=render_template(f"emails/{template_name}.txt", **context),
        )
        mail.send(message)
    except Exception:
        current_app.logger.exception("Échec de l'envoi d'un e-mail transactionnel.")
        return False
    return True
