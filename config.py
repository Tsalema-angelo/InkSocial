# Dépendances : flask-sqlalchemy, Flask-Migrate, flask-mail.
# La base de données InkSocial est désormais exclusivement SQLite3.

# Importer SQLAlchemy pour gérer la base de données
import os
import secrets
import sqlite3
from datetime import timedelta
from pathlib import Path

from flask_mail import Mail
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine


# Les réglages sensibles (SMTP, SECRET_KEY) sont lus depuis .env lorsqu'il
# existe. load_dotenv ne remplace jamais une variable déjà définie dans
# l'environnement du système.
try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - secours si la dépendance manque
    pass
else:
    load_dotenv(Path(__file__).with_name(".env"))


def _env(name, default=None):
    """Lit une variable d'environnement non vide, sinon renvoie le défaut."""
    value = os.environ.get(name)
    return value if value else default


# Créer l'objet SQLAlchemy
# Cet objet permettra de créer et manipuler les tables
db = SQLAlchemy()
mail = Mail()


# SQLite3 : aucun serveur, aucun identifiant, un seul fichier de base.
# Flask-SQLAlchemy résout ce chemin relatif dans le dossier ``instance/``.
DATABASE_URI = "sqlite:///inksocial.db"


# SQLite ne met pas à jour les contraintes de clé étrangère tant que le
# PRAGMA dédié n'est pas activé sur CHAQUE connexion. SQLAlchemy le fait déjà
# par défaut, mais nous le garantissons explicitement ici (et laissons les
# écritures concurrentes de Flask-SocketIO attendre le verrou au lieu
# d'échouer immédiatement).
@event.listens_for(Engine, "connect")
def configure_sqlite_connection(dbapi_connection, connection_record):
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
    finally:
        cursor.close()


# Classe contenant la configuration de notre application Flask
class Config:
    
    # Clé secrète utilisée par Flask pour les sessions # et les messages flash 
    # Clé aleatoire longue
    # Définissez SECRET_KEY avec une valeur persistante et aléatoire en
    # production. Sans variable, une clé de développement est générée à chaque
    # démarrage : aucune clé secrète n'est inscrite dans le dépôt.
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_urlsafe(64)

    # Adresse de connexion à la base de données SQLite3.
    SQLALCHEMY_DATABASE_URI = DATABASE_URI

    # Désactiver le suivi automatique des modifications
    # Cela évite des traitements inutiles
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Cookies et sessions. En production, HTTPS est obligatoire : le cookie
    # est donc Secure par défaut et ne peut être désactivé que pour le dev.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_PATH = "/"
    _production = os.environ.get("INKSOCIAL_PRODUCTION") == "1"
    SESSION_COOKIE_SECURE = os.environ.get(
        "SESSION_COOKIE_SECURE", "true" if _production else "false"
    ).lower() in {"1", "true", "yes"}
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    if _production and not os.environ.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY doit être défini en production.")

    # Flask-Mail. Les identifiants SMTP restent exclusivement dans
    # l'environnement (Gmail : mot de passe d'application obligatoire).
    MAIL_SERVER = _env("SMTP_HOST", "smtp.gmail.com")
    MAIL_PORT = int(_env("SMTP_PORT", "587"))
    MAIL_USE_TLS = _env("SMTP_USE_TLS", "true").lower() not in {
        "0", "false", "no"
    }
    MAIL_USE_SSL = False
    MAIL_USERNAME = _env("SMTP_USERNAME")
    MAIL_PASSWORD = _env("SMTP_PASSWORD")
    MAIL_DEFAULT_SENDER = (
        _env("SMTP_FROM")
        or _env("SMTP_USERNAME")
        or "no-reply@inksocial.local"
    )
    MAIL_SUPPRESS_SEND = _env("MAIL_SUPPRESS_SEND", "false").lower() in {
        "1", "true", "yes"
    }

    # Authentification.
    EMAIL_VERIFICATION_MAX_AGE = timedelta(hours=24)
    PASSWORD_RESET_MAX_AGE = timedelta(minutes=30)
    LOGIN_RATE_LIMIT_ATTEMPTS = 5
    LOGIN_RATE_LIMIT_WINDOW = timedelta(minutes=15)
    LOGIN_RATE_LIMIT_LOCKOUT = timedelta(minutes=15)
    RESET_RATE_LIMIT_ATTEMPTS = 3
    RESET_RATE_LIMIT_WINDOW = timedelta(hours=1)
    RESET_RATE_LIMIT_LOCKOUT = timedelta(hours=1)
    EMAIL_VALIDATION_CHECK_DELIVERABILITY = True
