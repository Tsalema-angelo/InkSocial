"""Tables de sécurité dédiées aux liens sensibles et au rate limiting."""

from datetime import datetime

from config import db


class AuthToken(db.Model):
    __tablename__ = "auth_tokens"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    purpose = db.Column(db.String(32), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    used_at = db.Column(db.DateTime, nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class AuthRateLimit(db.Model):
    __tablename__ = "auth_rate_limits"
    __table_args__ = (
        db.UniqueConstraint("action", "identifier_hash", name="uq_auth_rate_limit"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    action = db.Column(db.String(32), nullable=False)
    identifier_hash = db.Column(db.String(64), nullable=False)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    window_started_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    locked_until = db.Column(db.DateTime, nullable=True, index=True)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )
