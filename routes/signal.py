
"""Signalements : dépôt par un membre et traitement par l'administrateur."""

from datetime import datetime

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
)

from config import db
from models import Post, Profile, Signalement, User
from sqlalchemy.exc import SQLAlchemyError



signal = Blueprint(
    "signal",
    __name__,
    url_prefix="/signal"
)


@signal.post("/creer/<string:type_contenu>/<int:contenu_id>")
def creer_signalement(type_contenu, contenu_id):
    """Enregistre le signalement d'une publication ou d'un profil."""
    utilisateur_id = session.get("user_id")
    if not utilisateur_id:
        flash("Connectez-vous pour signaler du contenu.", "warning")
        return redirect(url_for("auth.login_view"))

    utilisateur = db.session.get(User, utilisateur_id)
    if utilisateur is None:
        session.pop("user_id", None)
        return redirect(url_for("auth.login_view"))

    if type_contenu == "publication":
        contenu = db.session.get(Post, contenu_id)
        destination = url_for("feed.feed_view", _anchor=f"publication-{contenu_id}")
        motif = "Signalement de publication"
        proprietaire_id = contenu.user_id if contenu else None
    elif type_contenu == "profil":
        contenu = db.session.get(User, contenu_id)
        destination = url_for("profil.profil_public", user_id=contenu_id)
        motif = "Signalement de profil"
        proprietaire_id = contenu.id if contenu else None
    else:
        flash("Type de contenu invalide.", "danger")
        return redirect(url_for("feed.feed_view"))

    if contenu is None:
        flash("Le contenu à signaler est introuvable.", "warning")
        return redirect(url_for("feed.feed_view"))
    if proprietaire_id == utilisateur.id:
        flash("Vous ne pouvez pas signaler votre propre contenu.", "warning")
        return redirect(destination)

    deja_signale = Signalement.query.filter_by(
        utilisateur_id=utilisateur.id,
        type_contenu=type_contenu,
        contenu_id=contenu_id,
        statut="en_attente",
    ).first()
    if deja_signale:
        flash("Ce contenu est déjà signalé et attend un examen.", "info")
        return redirect(destination)

    try:
        db.session.add(Signalement(
            utilisateur_id=utilisateur.id,
            type_contenu=type_contenu,
            contenu_id=contenu_id,
            motif=motif,
        ))
        db.session.commit()
        flash("Votre signalement a été envoyé à l'administration.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible d'envoyer le signalement.", "danger")

    return redirect(destination)


# =====================================
# VERIFICATION ADMINISTRATEUR
# =====================================

def administrateur_connecte():

    user_id = session.get("user_id")

    if not user_id:
        return None

    user = db.session.get(User, user_id)

    if not user or user.role != "admin":
        return None

    return user


# =====================================
# LISTE DES SIGNALEMENTS
# =====================================

@signal.route("/signal", methods=["GET"])
def list_signal_view():
    """Liste les signalements pour l'administrateur, avec recherche et statut."""

    admin = administrateur_connecte()

    if not admin:
        flash("Accès réservé aux administrateurs.", "danger")
        return redirect(url_for("auth.login_view"))

    recherche = request.args.get("q", "").strip()
    statut = request.args.get("statut", "").strip()

    # Requête principale
    requete = Signalement.query.join(
        User,
        Signalement.utilisateur_id == User.id
    ).outerjoin(
        Profile,
        Profile.user_id == User.id
    )

    # Recherche
    if recherche:

        terme = f"%{recherche}%"

        requete = requete.filter(
            db.or_(
                Signalement.motif.ilike(terme),
                Signalement.description.ilike(terme),
                Signalement.type_contenu.ilike(terme),
                User.email.ilike(terme),
                Profile.name.ilike(terme),
                Profile.pseudo.ilike(terme),
            )
        )

    # Filtre statut
    statuts_valides = [
        "en_attente",
        "en_cours",
        "traite"
    ]

    if statut in statuts_valides:
        requete = requete.filter(
            Signalement.statut == statut
        )

    # Résultats
    page_number = max(request.args.get("page", 1, type=int), 1)
    pagination = requete.order_by(
        Signalement.created_at.desc()
    ).paginate(page=page_number, per_page=10, error_out=False)

    # Statistiques générales
    nombres_signalements = Signalement.query.count()

    signalements_en_attente = Signalement.query.filter_by(
        statut="en_attente"
    ).count()

    signalements_en_cours = Signalement.query.filter_by(
        statut="en_cours"
    ).count()

    signalements_traites = Signalement.query.filter_by(
        statut="traite"
    ).count()

    context = {

        "page": "signal",

        "admin": admin,

        "signalements": pagination.items,
        "pagination": pagination,
        "pagination_args": {"q": recherche, "statut": statut},

        "nombres_signalements": nombres_signalements,

        "signalements_en_attente": signalements_en_attente,

        "signalements_en_cours": signalements_en_cours,

        "signalements_traites": signalements_traites,
    }

    return render_template(
        "pages/Admin/signal/list.html",
        **context
    )


# =====================================
# DETAIL D'UN SIGNALEMENT
# =====================================

@signal.get("/detail/<int:signalement_id>")
def detail_signalement_view(signalement_id):
    """Affiche le détail d'un signalement et le contenu concerné."""
    admin = administrateur_connecte()

    if not admin:
        flash("Accès réservé aux administrateurs.", "danger")
        return redirect(url_for("auth.login_view"))

    signalement = db.session.get(Signalement, signalement_id)
    if not signalement:
        flash("Signalement introuvable.", "danger")
        return redirect(url_for("signal.list_signal_view"))

    context = {
        "page": "signal",
        "admin": admin,
        "signalement": signalement,
    }
    return render_template("pages/Admin/signal/detail.html", **context)


# =====================================
# MARQUER UN SIGNALEMENT COMME TRAITE
# =====================================

@signal.route("/traiter/<int:signalement_id>", methods=["POST"])
def traiter_signalement_view(signalement_id):
    """Passe le signalement au statut traité et enregistre l'administrateur."""
    admin = administrateur_connecte()

    if not admin:
        flash("Accès réservé aux administrateurs.", "danger")
        return redirect(url_for("auth.login_view"))

    signalement = db.session.get(
        Signalement,
        signalement_id
    )

    if not signalement:
        flash("Signalement introuvable.", "danger")
        return redirect(url_for("signal.list_signal_view"))

    if signalement.statut == "traite":
        flash("Ce signalement a déjà été traité.", "info")

    else:

        signalement.statut = "traite"
        signalement.date_traitement = datetime.utcnow()
        signalement.traite_par_id = admin.id

        try:
            db.session.commit()
            flash("Le signalement a été traité avec succès.", "success")

        except Exception:
            db.session.rollback()
            flash("Une erreur est survenue.", "danger")

    return redirect(url_for("signal.list_signal_view"))
