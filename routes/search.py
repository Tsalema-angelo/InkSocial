"""Recherche publique des profils : tatoueurs et clients d'InkSocial."""

from flask import Blueprint, render_template, request
from sqlalchemy import or_

from models import Profile, User


search = Blueprint(
    "search",
    __name__,
    url_prefix="/search",
)


@search.route("/", methods=["GET"])
def search_list_view():
    """Recherche les profils des tatoueurs et des clients."""

    terme = request.args.get("q", "").strip()
    categorie = request.args.get("categorie", "all")
    type_profil = request.args.get("type", "all")

    # Tous les membres actifs peuvent être trouvés, tatoueurs comme clients.
    requete = Profile.query.join(User, Profile.user_id == User.id).filter(
        User.is_active.is_(True)
    )

    if type_profil == "tatoueur":
        requete = requete.filter(Profile.est_tatoueur.is_(True))
    elif type_profil == "client":
        requete = requete.filter(Profile.est_tatoueur.is_(False))

    # Filtre textuel.
    if terme:
        recherche = f"%{terme}%"

        requete = requete.filter(
            or_(
                Profile.name.ilike(recherche),
                Profile.pseudo.ilike(recherche),
                Profile.profession.ilike(recherche),
                Profile.specialites.ilike(recherche),
                Profile.localisation.ilike(recherche),
                Profile.biographie.ilike(recherche),
            )
        )

    # Filtrer par catégorie si le formulaire le demande.
    if categorie == "profession":
        requete = requete.filter(
            Profile.profession.ilike("%tatoueur%")
        )

    artistes = requete.order_by(
        Profile.name.asc()
    ).all()

    context = {
        "page": "search",
        "terme": terme,
        "categorie": categorie,
        "type_profil": type_profil,
        "artistes": artistes,
    }
    return render_template("pages/users/search.html", **context)
