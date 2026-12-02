"""Routes HTTP légères utilisées pour la présence des utilisateurs."""

from datetime import datetime

from flask import Blueprint, jsonify, request, session
from sqlalchemy.exc import SQLAlchemyError

from config import db
from models import User


presence = Blueprint("presence", __name__, url_prefix="/presence")

MAX_STATUS_IDS = 100


def current_user():
    """Retourne l'utilisateur de la session, ou ``None`` si elle est invalide."""
    user_id = session.get("user_id")
    if not user_id:
        return None

    return db.session.get(User, user_id)


@presence.route("/heartbeat", methods=["POST"])
def heartbeat():
    """Enregistre l'activité du navigateur connecté, sans créer de session."""
    user = current_user()
    if user is None:
        return jsonify(error="authentication_required"), 401

    try:
        user.last_seen = datetime.utcnow()
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify(error="presence_unavailable"), 503

    return jsonify(online=True)


@presence.route("/status", methods=["GET"])
def status():
    """Retourne la présence des utilisateurs explicitement affichés à l'écran."""
    if current_user() is None:
        return jsonify(error="authentication_required"), 401

    raw_ids = request.args.get("ids", "")
    user_ids = []

    for value in raw_ids.split(","):
        try:
            user_id = int(value)
        except (TypeError, ValueError):
            continue

        if user_id > 0 and user_id not in user_ids:
            user_ids.append(user_id)

        if len(user_ids) == MAX_STATUS_IDS:
            break

    if not user_ids:
        return jsonify(statuses={})

    users = User.query.filter(User.id.in_(user_ids)).all()
    return jsonify(
        statuses={str(user.id): user.is_online for user in users}
    )
