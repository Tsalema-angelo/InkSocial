"""Modération des publications : liste administrative avec recherche."""

from flask import Blueprint, render_template, request
from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from models import Post, Profile, User

publication = Blueprint("publication",__name__,url_prefix="/publication")

@publication.route('/publication')

def list_publication_view():
    """Affiche toutes les publications disponibles pour la modération."""
    recherche = request.args.get("q", "").strip()
    statut = request.args.get("status", "").strip()

    requete = Post.query.options(
        selectinload(Post.user).selectinload(User.profile),
        selectinload(Post.likes),
        selectinload(Post.commentaires),
    )

    if recherche:
        terme = f"%{recherche}%"
        requete = (
            requete
            .join(User, Post.user_id == User.id)
            .outerjoin(Profile, Profile.user_id == User.id)
            .filter(
                or_(
                    Post.contenu.ilike(terme),
                    User.email.ilike(terme),
                    Profile.name.ilike(terme),
                    Profile.pseudo.ilike(terme),
                )
            )
        )

    # Le modèle Post ne gère pas encore les statuts de modération : toutes les
    # publications enregistrées sont donc publiées et visibles dans le fil.
    if statut in {"pending", "hidden"}:
        requete = requete.filter(Post.id.is_(None))

    page_number = max(request.args.get("page", 1, type=int), 1)
    pagination = requete.order_by(
        Post.date_creation.desc(),
        Post.id.desc(),
    ).paginate(page=page_number, per_page=10, error_out=False)

    total_publications = Post.query.count()

    context = {
        "page": "publication",
        "publications": pagination.items,
        "pagination": pagination,
        "pagination_args": {"q": recherche, "status": statut},
        "nombres_publications": total_publications,
        "publications_publiees": total_publications,
        "publications_en_attente": 0,
        "publications_signalees": 0,
    }

    return render_template("pages/Admin/publication/list.html", **context)
