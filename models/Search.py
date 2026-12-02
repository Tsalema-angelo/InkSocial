
from datetime import datetime

from config import db


class Search(db.Model):
    """Terme de recherche enregistré pour l'historique de découverte."""
    __tablename__ = "searches"

    id = db.Column(db.Integer, primary_key=True)

    terme = db.Column(
        db.String(150),
        nullable=False,
        index=True
    )

    categorie = db.Column(
        db.String(30),
        nullable=False,
        default="all"
    )

    date_recherche = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    def __repr__(self):
        return f"<Search {self.terme}>"
