"""Validation administrative des paiements d'abonnement et activation des souscriptions."""

from datetime import datetime, timedelta
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload

from config import db
from models import (
    Conversation,
    Message,
    Profile,
    SubscriptionPayment,
    User,
    UserSubscription,
)


paiement = Blueprint("paiement", __name__, url_prefix="/paiement")


def administrateur_requis(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        administrateur = db.session.get(User, session.get("user_id"))
        if administrateur is None or administrateur.role != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped_view


def envoyer_message_statut_paiement(administrateur, paiement, observation=""):
    """Envoie au tatoueur le résultat du contrôle du paiement."""
    tatoueur = paiement.souscription.utilisateur
    conversation = Conversation.query.filter(
        or_(
            (Conversation.user1_id == administrateur.id) & (Conversation.user2_id == tatoueur.id),
            (Conversation.user1_id == tatoueur.id) & (Conversation.user2_id == administrateur.id),
        )
    ).order_by(Conversation.id.asc()).first()

    if conversation is None:
        conversation = Conversation(
            user1_id=min(administrateur.id, tatoueur.id),
            user2_id=max(administrateur.id, tatoueur.id),
        )
        db.session.add(conversation)

    # Un nouveau message doit réapparaître dans la boîte du tatoueur,
    # même s'il avait auparavant masqué cette conversation.
    if conversation.user1_id == tatoueur.id:
        conversation.supprime_par_user1 = False
    else:
        conversation.supprime_par_user2 = False

    offre = paiement.souscription.offre
    montant = "{:,.0f}".format(paiement.montant).replace(",", " ")
    if paiement.statut == "confirme":
        contenu = (
            f"Votre paiement de {montant} Ar pour l'offre « {offre.nom} » a été accepté. "
            "Votre abonnement est maintenant actif."
        )
    else:
        contenu = (
            f"Votre paiement de {montant} Ar pour l'offre « {offre.nom} » a été refusé. "
            f"Observation : {observation}"
        )

    db.session.add(Message(
        contenu=contenu,
        conversation=conversation,
        expediteur_id=administrateur.id,
        lu=False,
    ))


@paiement.route("/abonement")
@administrateur_requis
def paiement_view():
    """Liste les transactions filtrables par statut, offre et recherche."""
    recherche = request.args.get("q", "").strip()
    statut = request.args.get("statut", "").strip()
    offre_id = request.args.get("offre", type=int)

    requete = SubscriptionPayment.query.options(
        selectinload(SubscriptionPayment.souscription)
        .selectinload(UserSubscription.utilisateur)
        .selectinload(User.profile),
        selectinload(SubscriptionPayment.souscription)
        .selectinload(UserSubscription.offre),
    )
    if recherche:
        terme = f"%{recherche}%"
        requete = requete.join(UserSubscription).join(User).outerjoin(
            Profile, Profile.user_id == User.id
        ).filter(
            or_(
                SubscriptionPayment.reference.ilike(terme),
                User.email.ilike(terme),
                Profile.name.ilike(terme),
                Profile.pseudo.ilike(terme),
            )
        )
    if statut in {"confirme", "attente", "echec"}:
        requete = requete.filter(SubscriptionPayment.statut == statut)
    if offre_id:
        requete = requete.join(UserSubscription).filter(UserSubscription.plan_id == offre_id)

    page_number = max(request.args.get("page", 1, type=int), 1)
    pagination = requete.order_by(
        SubscriptionPayment.date_creation.desc(), SubscriptionPayment.id.desc()
    ).paginate(page=page_number, per_page=10, error_out=False)
    montant_encaisse = db.session.query(
        func.coalesce(func.sum(SubscriptionPayment.montant), 0)
    ).filter(SubscriptionPayment.statut == "confirme").scalar()

    context = {
        "page": "paiement",
        "paiements": pagination.items,
        "pagination": pagination,
        "pagination_args": {"q": recherche, "statut": statut, "offre": offre_id},
        "total_paiements": SubscriptionPayment.query.count(),
        "paiements_confirmes": SubscriptionPayment.query.filter_by(statut="confirme").count(),
        "paiements_attente": SubscriptionPayment.query.filter_by(statut="attente").count(),
        "montant_encaisse": montant_encaisse or 0,
    }
    return render_template("pages/Admin/abonement/paiements.html", **context)


@paiement.post("/<int:paiement_id>/statut/<string:statut>")
@administrateur_requis
def mettre_a_jour_statut(paiement_id, statut):
    """Confirme ou refuse une transaction qui attend une vérification."""
    if statut not in {"confirme", "echec"}:
        abort(404)

    paiement = db.session.get(SubscriptionPayment, paiement_id)
    if paiement is None:
        abort(404)
    if paiement.statut != "attente":
        flash("Ce paiement a déjà été traité.", "error")
        return redirect(url_for("paiement.paiement_view"))

    observation = request.form.get("observation", "").strip()
    if statut == "echec" and not observation:
        flash("Ajoutez une observation avant de refuser le paiement.", "error")
        return redirect(url_for("paiement.paiement_view"))
    if len(observation) > 500:
        flash("L'observation ne doit pas dépasser 500 caractères.", "error")
        return redirect(url_for("paiement.paiement_view"))

    paiement.statut = statut
    paiement.souscription.statut = "actif" if statut == "confirme" else "refuse"
    paiement.observation = observation or None
    try:
        if statut == "confirme":
            maintenant = datetime.utcnow()
            anciennes_souscriptions = UserSubscription.query.filter(
                UserSubscription.user_id == paiement.souscription.user_id,
                UserSubscription.statut == "actif",
                UserSubscription.id != paiement.souscription.id,
            ).all()
            for souscription in anciennes_souscriptions:
                souscription.statut = "expire"
                souscription.date_fin = maintenant

            paiement.souscription.date_debut = maintenant
            paiement.souscription.date_fin = maintenant + timedelta(
                days=paiement.souscription.offre.duree
            )
        administrateur = db.session.get(User, session["user_id"])
        envoyer_message_statut_paiement(administrateur, paiement, observation)
        db.session.commit()
        message = "Le paiement a été confirmé, la souscription est active et le tatoueur a été averti." if statut == "confirme" else "Le paiement a été refusé et le tatoueur a reçu votre observation."
        flash(message, "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de mettre à jour ce paiement.", "error")

    return redirect(url_for("paiement.paiement_view"))


@paiement.post("/<int:paiement_id>/supprimer")
@administrateur_requis
def supprimer_paiement(paiement_id):
    """Supprime uniquement la transaction, sans modifier la souscription."""
    paiement = db.session.get(SubscriptionPayment, paiement_id)
    if paiement is None:
        abort(404)

    try:
        db.session.delete(paiement)
        db.session.commit()
        flash("La transaction a été supprimée.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de supprimer la transaction.", "error")

    return redirect(url_for("paiement.paiement_view"))


@paiement.post("/<int:paiement_id>/abonnement/<string:action>")
@administrateur_requis
def changer_statut_abonnement(paiement_id, action):
    """Suspend ou réactive l'abonnement relié à un paiement confirmé."""
    if action not in {"desactiver", "reactiver"}:
        abort(404)

    paiement = db.session.get(SubscriptionPayment, paiement_id)
    if paiement is None:
        abort(404)

    souscription = paiement.souscription
    if paiement.statut != "confirme" or souscription is None:
        flash("Seul un abonnement associé à un paiement confirmé peut être modifié.", "error")
        return redirect(url_for("paiement.paiement_view"))

    if action == "desactiver":
        if souscription.statut != "actif":
            flash("Cet abonnement n'est pas actif.", "error")
            return redirect(url_for("paiement.paiement_view"))

        souscription.statut = "desactive"
        message = "L'abonnement a été désactivé."
    else:
        if souscription.statut != "desactive":
            flash("Seul un abonnement désactivé peut être réactivé.", "error")
            return redirect(url_for("paiement.paiement_view"))

        if souscription.date_fin and souscription.date_fin < datetime.utcnow():
            flash("Cet abonnement est expiré et ne peut pas être réactivé.", "error")
            return redirect(url_for("paiement.paiement_view"))

        souscription.statut = "actif"
        message = "L'abonnement a été réactivé."

    try:
        db.session.commit()
        flash(message, "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de modifier le statut de l'abonnement.", "error")

    return redirect(url_for("paiement.paiement_view"))
