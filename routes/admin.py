
"""Administration : tableau de bord, messages de contact et transfert de l'unique rôle admin."""

from datetime import datetime, timedelta
from types import SimpleNamespace
import secrets

from markupsafe import Markup, escape

from flask import Blueprint, current_app, render_template, session, redirect, url_for, abort, request, flash
from sqlalchemy.orm import joinedload
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash

from config import db
from models import ContactMessage, Notification, Post, Profile, Signalement, User
from utils.security import csrf_is_valid


admin = Blueprint(
    "admin",
    __name__,
    url_prefix="/admin"
)


def get_current_admin():
    """Retourne l'administrateur de la session, sans faire confiance à la session seule."""
    user_id = session.get("user_id")
    if not user_id:
        return None

    user = db.session.get(User, user_id)
    return user if user is not None and user.role == "admin" else None


def get_transfer_csrf_token():
    """Jeton CSRF dédié à l'action irréversible de transfert."""
    token = session.get("admin_transfer_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["admin_transfer_csrf"] = token
    return token


@admin.get("/contact-messages")
def contact_messages_view():
    """Affiche les demandes envoyées depuis le formulaire Contact."""
    current_admin = get_current_admin()
    if current_admin is None:
        flash("Accès réservé aux administrateurs.", "danger")
        return redirect(url_for("auth.login_view"))

    search_query = request.args.get("q", "").strip()[:100]
    messages_query = ContactMessage.query

    if search_query:
        pattern = f"%{search_query}%"
        messages_query = messages_query.filter(
            db.or_(
                ContactMessage.name.ilike(pattern),
                ContactMessage.email.ilike(pattern),
                ContactMessage.message.ilike(pattern),
            )
        )

    page_number = max(request.args.get("page", 1, type=int), 1)
    pagination = messages_query.order_by(ContactMessage.created_at.desc()).paginate(
        page=page_number, per_page=10, error_out=False
    )
    subject_labels = {
        "general": "Question générale",
        "account": "Problème avec un compte",
        "artist": "Demande tatoueur",
        "report": "Signaler un problème",
        "partnership": "Partenariat",
        "other": "Autre demande",
    }

    context = {
        "page": "contact_messages",
        "utilisateur": current_admin,
        "messages": pagination.items,
        "pagination": pagination,
        "pagination_args": {"q": search_query},
        "messages_count": ContactMessage.query.count(),
        "search_query": search_query,
        "subject_labels": subject_labels,
    }
    return render_template("pages/Admin/contact_messages.html", **context)


@admin.post("/contact-messages/<int:message_id>/reply")
def reply_contact_message(message_id):
    """Enregistre la réponse de l'administrateur à une demande Contact."""
    current_admin = get_current_admin()
    if current_admin is None:
        flash("Accès réservé aux administrateurs.", "danger")
        return redirect(url_for("auth.login_view"))

    if not csrf_is_valid():
        flash("Votre formulaire a expiré. Veuillez réessayer.", "danger")
        return redirect(url_for("admin.contact_messages_view"))

    contact_message = db.session.get(ContactMessage, message_id)
    if contact_message is None:
        flash("Le message de contact est introuvable.", "danger")
        return redirect(url_for("admin.contact_messages_view"))

    response = request.form.get("response", "").strip()
    if not response:
        flash("Écrivez une réponse avant de l'envoyer.", "danger")
        return redirect(url_for("admin.contact_messages_view"))
    if len(response) > 5_000:
        flash("La réponse ne doit pas dépasser 5 000 caractères.", "danger")
        return redirect(url_for("admin.contact_messages_view"))

    try:
        contact_message.response = response
        contact_message.responded_at = datetime.utcnow()
        contact_message.responded_by_id = current_admin.id

        recipient = User.query.filter(
            db.func.lower(User.email) == contact_message.email.lower()
        ).first()
        if recipient is not None:
            db.session.add(Notification(
                recipient_id=recipient.id,
                actor_id=current_admin.id,
                type="system",
                content=f"a répondu à votre demande de contact : {response}",
                target_type="contact_message",
                target_id=contact_message.id,
            ))

        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        flash("La réponse n'a pas pu être enregistrée.", "danger")
    else:
        flash("La réponse a été enregistrée.", "success")

    return redirect(url_for("admin.contact_messages_view"))


@admin.post("/contact-messages/<int:message_id>/delete")
def delete_contact_message(message_id):
    """Supprime définitivement une demande Contact depuis l'administration."""
    current_admin = get_current_admin()
    if current_admin is None:
        flash("Accès réservé aux administrateurs.", "danger")
        return redirect(url_for("auth.login_view"))

    if not csrf_is_valid():
        flash("Votre formulaire a expiré. Veuillez réessayer.", "danger")
        return redirect(url_for("admin.contact_messages_view"))

    contact_message = db.session.get(ContactMessage, message_id)
    if contact_message is None:
        flash("Le message de contact est introuvable.", "danger")
        return redirect(url_for("admin.contact_messages_view"))

    try:
        db.session.delete(contact_message)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Impossible de supprimer le message de contact.")
        flash("Le message n'a pas pu être supprimé.", "danger")
    else:
        flash("Le message de contact a été supprimé.", "success")

    return redirect(url_for("admin.contact_messages_view"))


@admin.route("/transfer-admin", methods=["GET", "POST"])
def transfer_admin():
    """Transfère atomiquement l'unique rôle administrateur à un autre compte."""
    current_admin = get_current_admin()
    if current_admin is None:
        abort(403)

    if request.method == "POST":
        submitted_token = request.form.get("csrf_token", "")
        expected_token = session.get("admin_transfer_csrf", "")
        target_id = request.form.get("target_user_id", type=int)
        password = request.form.get("password", "")

        if not expected_token or not secrets.compare_digest(submitted_token, expected_token):
            flash("La demande a expiré. Recommencez le transfert.", "danger")
            return redirect(url_for("admin.transfer_admin"))

        if not target_id or target_id == current_admin.id:
            flash("Sélectionnez un autre utilisateur valide.", "danger")
            return redirect(url_for("admin.transfer_admin"))

        if not check_password_hash(current_admin.password, password):
            flash("Votre mot de passe est incorrect. Aucun droit n'a été modifié.", "danger")
            return redirect(url_for("admin.transfer_admin", target=target_id))

        try:
            # Les verrous évitent deux transferts concurrents. La vérification
            # et les deux changements sont validés en une seule transaction.
            locked_users = User.query.filter(
                User.id.in_([current_admin.id, target_id])
            ).with_for_update().all()
            locked_by_id = {user.id: user for user in locked_users}
            locked_current = locked_by_id.get(current_admin.id)
            target_user = locked_by_id.get(target_id)
            locked_admins = User.query.filter_by(role="admin").with_for_update().all()

            if (
                locked_current is None
                or target_user is None
                or locked_current.role != "admin"
                or len(locked_admins) != 1
                or locked_admins[0].id != locked_current.id
            ):
                db.session.rollback()
                flash("Le transfert est impossible : l'administrateur a changé entre-temps.", "danger")
                return redirect(url_for("admin.transfer_admin"))

            locked_current.role = "user"
            target_user.role = "admin"
            db.session.commit()

        except SQLAlchemyError:
            db.session.rollback()
            flash("Le transfert n'a pas pu être enregistré. Aucun rôle n'a été modifié.", "danger")
            return redirect(url_for("admin.transfer_admin"))

        # L'ancien administrateur doit se reconnecter comme utilisateur normal.
        session.clear()
        flash("Les droits administrateur ont été transférés. Vous êtes maintenant connecté comme utilisateur normal.", "success")
        return redirect(url_for("auth.login_view"))

    search_query = request.args.get("q", "").strip()[:100]
    target_id = request.args.get("target", type=int)
    target_user = None

    if target_id and target_id != current_admin.id:
        target_user = User.query.options(joinedload(User.profile)).filter(
            User.id == target_id,
            User.role != "admin",
        ).first()

        if target_user is None:
            flash("Cet utilisateur ne peut pas devenir administrateur.", "danger")
            return redirect(url_for("admin.transfer_admin"))

    candidates_query = User.query.options(joinedload(User.profile)).filter(
        User.id != current_admin.id,
        User.role != "admin",
    )

    if search_query:
        pattern = f"%{search_query}%"
        candidates_query = candidates_query.outerjoin(Profile).filter(
            db.or_(
                User.email.ilike(pattern),
                Profile.name.ilike(pattern),
                Profile.pseudo.ilike(pattern),
            )
        )

    candidates = candidates_query.order_by(User.id.desc()).all()
    context = {
        "page": "admin_transfer",
        "utilisateur": current_admin,
        "current_admin": current_admin,
        "candidates": candidates,
        "selected_user": target_user,
        "search_query": search_query,
        # Ne pas écraser le helper global `csrf_token` utilisé par les autres
        # formulaires de la page (déconnexion, navigation).
        "admin_transfer_csrf": get_transfer_csrf_token(),
    }
    return render_template("pages/Admin/transfer_admin.html", **context)


def _donnees_graphique_activite(periode, maintenant):
    """Construit les séries du graphique à partir des dates réelles de la base."""
    est_mensuel = periode == 365

    if est_mensuel:
        debut = datetime(maintenant.year, 1, 1)
        fin = datetime(maintenant.year + 1, 1, 1)
    else:
        aujourdhui = maintenant.date()
        debut = datetime(aujourdhui.year, aujourdhui.month, aujourdhui.day)
        fin = debut + timedelta(days=periode)

    def comptages(colonne_date, colonne_id):
        expression = (
            db.extract("month", colonne_date)
            if est_mensuel
            else db.func.date(colonne_date)
        )
        lignes = (
            db.session.query(
                expression.label("cle"),
                db.func.count(colonne_id).label("total"),
            )
            .filter(colonne_date >= debut, colonne_date < fin)
            .group_by(expression)
            .all()
        )

        resultat = {}
        for cle, total in lignes:
            # MySQL renvoie un objet date, SQLite une chaîne : on normalise.
            resultat[int(cle) if est_mensuel else str(cle)[:10]] = int(total)
        return resultat

    publications = comptages(Post.date_creation, Post.id)
    utilisateurs = comptages(User.date_creation, User.id)

    if est_mensuel:
        mois_labels = (
            "Janv.", "Févr.", "Mars", "Avr.", "Mai", "Juin",
            "Juil.", "Août", "Sept.", "Oct.", "Nov.", "Déc.",
        )
        periodes = [
            (mois, mois_labels[mois - 1])
            for mois in range(1, 13)
        ]
    else:
        premier_jour = debut.date()
        periodes = [
            (
                (premier_jour + timedelta(days=decalage)).isoformat(),
                (premier_jour + timedelta(days=decalage)).strftime(
                    "%d/%m" if periode == 7 else "%d"
                ),
            )
            for decalage in range(periode)
        ]

    donnees = [
        {
            "label": label,
            "publications": publications.get(cle, 0),
            "utilisateurs": utilisateurs.get(cle, 0),
        }
        for cle, label in periodes
    ]

    maximum = max(
        (max(item["publications"], item["utilisateurs"]) for item in donnees),
        default=0,
    )

    if maximum <= 0:
        plafond = 0
        echelle = [0, 0, 0, 0, 0]
    else:
        pas = max(1, (maximum + 3) // 4)
        plafond = pas * 4
        echelle = [plafond, pas * 3, pas * 2, pas, 0]

    def pourcentage(valeur):
        if plafond <= 0:
            return 0.0
        return min(100.0, round(valeur / plafond * 100, 2))

    activites = [
        SimpleNamespace(
            label=item["label"],
            publications=item["publications"],
            utilisateurs=item["utilisateurs"],
            publications_pourcentage=pourcentage(item["publications"]),
            utilisateurs_pourcentage=pourcentage(item["utilisateurs"]),
        )
        for item in donnees
    ]

    return echelle, activites, maximum <= 0


def _activites_recentes(maintenant, signalements_recents, date_relative):
    """Regroupe les dernières actions réelles pour la frise du dashboard."""
    evenements = []

    def ajouter(date, classe_icon, icone, description):
        if date is None:
            return
        evenements.append(
            SimpleNamespace(
                date=date,
                classe_icon=classe_icon,
                icone=Markup(icone),
                description=description,
                date_relative=date_relative(date),
            )
        )

    for user in User.query.order_by(User.date_creation.desc()).limit(10):
        if user.profile:
            nom = user.profile.pseudo or user.profile.name
        else:
            nom = user.email

        ajouter(
            user.date_creation,
            "admin-timeline__icon--user",
            '<i class="fa-solid fa-user-plus"></i>',
            Markup(f"Nouveau membre : <strong>{escape(nom)}</strong>"),
        )

    for post in Post.query.order_by(Post.date_creation.desc()).limit(5):
        auteur = "un membre"
        if post.user is not None and post.user.profile is not None:
            auteur = post.user.profile.pseudo or post.user.profile.name
        ajouter(
            post.date_creation,
            "admin-timeline__icon--post",
            '<i class="fa-solid fa-pen"></i>',
            Markup(f"Nouvelle publication de <strong>{escape(auteur)}</strong>"),
        )

    for signalement in signalements_recents:
        ajouter(
            signalement.created_at,
            "admin-timeline__icon--report",
            '<i class="fa-solid fa-flag"></i>',
            Markup(f"Nouveau signalement : <strong>{escape(signalement.motif)}</strong>"),
        )

    for message in ContactMessage.query.order_by(
        ContactMessage.created_at.desc()
    ).limit(5):
        ajouter(
            message.created_at,
            "admin-timeline__icon--appointment",
            '<i class="fa-solid fa-envelope"></i>',
            Markup(f"Message de contact de <strong>{escape(message.name)}</strong>"),
        )

    evenements.sort(key=lambda evenement: evenement.date, reverse=True)
    return evenements[:6]


@admin.route("/")
def admin_view():
    """Tableau de bord : synthèses réservées à l'administrateur connecté."""

    # Vérifier la connexion
    user_id = session.get("user_id")

    if not user_id:
        return redirect(url_for("auth.login_view"))

    # Récupérer l'utilisateur connecté
    utilisateur = db.session.get(User, user_id)

    if utilisateur is None:
        session.clear()
        return redirect(url_for("auth.login_view"))

    # Vérifier le rôle administrateur
    if utilisateur.role != "admin":
        abort(403)

    maintenant = datetime.utcnow()
    debut_mois = maintenant.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    periode = request.args.get("periode", default=7, type=int)
    if periode not in (7, 30, 365):
        periode = 7

    echelle_graphique, activites_graphique, aucune_activite = (
        _donnees_graphique_activite(periode, maintenant)
    )

    utilisateurs_recents = (
        User.query.options(joinedload(User.profile))
        .order_by(User.date_creation.desc())
        .limit(5)
        .all()
    )
    for user in utilisateurs_recents:
        user.date_inscription = user.date_creation

    utilisateurs = User.query.count()
    tatoueurs = Profile.query.filter(Profile.est_tatoueur.is_(True)).count()
    clients = (
        User.query.outerjoin(Profile)
        .filter(
            User.role != "admin",
            db.or_(Profile.id.is_(None), Profile.est_tatoueur.is_(False)),
        )
        .count()
    )

    signalements_non_traites = Signalement.query.filter(
        Signalement.statut != "traite"
    )
    signalements_a_traiter = signalements_non_traites.count()
    signalements_attente = Signalement.query.filter_by(statut="en_attente").count()

    # Le modèle n'a pas de champ priorité : un signalement non traité depuis
    # plus de 48 h est considéré comme urgent.
    seuil_urgence = maintenant - timedelta(days=2)
    signalements_urgents = signalements_non_traites.filter(
        Signalement.created_at <= seuil_urgence
    ).count()
    signalements_recents = signalements_non_traites.order_by(
        Signalement.created_at.desc()
    ).limit(5).all()

    def date_relative(date):
        ecart = maintenant - date
        if ecart.days:
            return f"il y a {ecart.days} j"
        if ecart.seconds >= 3600:
            return f"il y a {ecart.seconds // 3600} h"
        return "à l'instant"

    signalements = [
        SimpleNamespace(
            titre=f"Signalement #{signalement.id}",
            motif=signalement.motif,
            urgent=signalement.created_at <= seuil_urgence,
            date_relative=date_relative(signalement.created_at),
        )
        for signalement in signalements_recents
    ]

    activites_recentes = _activites_recentes(
        maintenant, signalements_recents, date_relative
    )

    context = {
        "page": "admin",
        "utilisateur": utilisateur,
        "periode": periode,
        "stats": {
            "utilisateurs": utilisateurs,
            "nouveaux_utilisateurs": User.query.filter(
                User.date_creation >= debut_mois
            ).count(),
            "tatoueurs": tatoueurs,
            "nouveaux_tatoueurs": Profile.query.filter(
                Profile.est_tatoueur.is_(True),
                Profile.date_creation >= debut_mois,
            ).count(),
            "clients": clients,
            "nouveaux_clients": User.query.outerjoin(Profile).filter(
                User.role != "admin",
                User.date_creation >= debut_mois,
                db.or_(
                    Profile.id.is_(None),
                    Profile.est_tatoueur.is_(False),
                ),
            ).count(),
            "publications": Post.query.count(),
            "nouvelles_publications": Post.query.filter(
                Post.date_creation >= debut_mois
            ).count(),
            "signalements": signalements_a_traiter,
            "signalements_urgents": signalements_urgents,
            "signalements_attente": signalements_attente,
        },
        "echelle_graphique": echelle_graphique,
        "activites_graphique": activites_graphique,
        "aucune_activite": aucune_activite,
        "signalements": signalements,
        "utilisateurs_recents": utilisateurs_recents,
        "activites_recentes": activites_recentes,
    }

    return render_template(
        "pages/Admin/dasboard.html",
        **context
    )
