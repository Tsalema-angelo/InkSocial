"""Offres de visibilité : catalogue tatoueur, paiement manuel et administration des formules."""

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
import uuid

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import selectinload

from config import db
from models import SubscriptionPayment, SubscriptionPlan, User, UserSubscription
from models.Abonement import VISIBILITY_LEVELS
from routes.profil import save_image


abonement = Blueprint("abonement", __name__, url_prefix="/abonement")


def administrateur_requis(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        administrateur = db.session.get(User, session.get("user_id"))
        if administrateur is None or administrateur.role != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped_view


def mois_courant():
    aujourd_hui = datetime.utcnow()
    debut = aujourd_hui.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    fin = debut.replace(year=debut.year + 1, month=1) if debut.month == 12 else debut.replace(month=debut.month + 1)
    return debut, fin


def valeurs_offre_depuis_formulaire():
    nom = request.form.get("nom", "").strip()
    description = request.form.get("description", "").strip()
    prix_brut = request.form.get("prix", "").strip().replace(" ", "").replace(",", ".")
    duree_brute = request.form.get("duree", "").strip()
    niveau_visibilite = request.form.get("niveau_visibilite", "").strip().lower()
    numeros_paiement = {
        "numero_mvola": request.form.get("numero_mvola", "").strip(),
        "numero_orange_money": request.form.get("numero_orange_money", "").strip(),
        "numero_airtel_money": request.form.get("numero_airtel_money", "").strip(),
    }
    erreurs = []

    if not nom:
        erreurs.append("Le nom de l'offre est obligatoire.")
    elif len(nom) > 100:
        erreurs.append("Le nom ne doit pas dépasser 100 caractères.")
    if len(description) > 500:
        erreurs.append("La description ne doit pas dépasser 500 caractères.")
    try:
        prix = Decimal(prix_brut)
        if prix < 0:
            erreurs.append("Le prix doit être positif ou nul.")
    except (InvalidOperation, ValueError):
        prix = None
        erreurs.append("Indiquez un prix valide.")
    try:
        duree = int(duree_brute)
        if not 1 <= duree <= 3650:
            erreurs.append("La durée doit être comprise entre 1 et 3 650 jours.")
    except ValueError:
        duree = None
        erreurs.append("Indiquez une durée valide en jours.")
    if niveau_visibilite and niveau_visibilite not in VISIBILITY_LEVELS:
        erreurs.append("Le niveau de visibilité est invalide.")
    for champ, numero in numeros_paiement.items():
        nom_operateur = {
            "numero_mvola": "MVola",
            "numero_orange_money": "Orange Money",
            "numero_airtel_money": "Airtel Money",
        }[champ]
        if not numero:
            erreurs.append(f"Indiquez le numéro {nom_operateur}.")
        elif len(numero) > 30:
            erreurs.append(f"Le numéro {nom_operateur} ne doit pas dépasser 30 caractères.")

    return {
        "nom": nom, "description": description, "prix": prix, "duree": duree,
        "niveau_visibilite": niveau_visibilite or None,
        "limite_publications": 0,
        **numeros_paiement,
        "actif": request.form.get("actif") == "on",
    }, erreurs


def niveau_disponible_par_defaut():
    """Retourne le premier niveau encore libre parmi les trois niveaux autorisés."""
    niveaux_utilises = {
        niveau
        for (niveau,) in db.session.query(SubscriptionPlan.niveau_visibilite).all()
        if niveau in VISIBILITY_LEVELS
    }
    return next(
        (niveau for niveau in VISIBILITY_LEVELS if niveau not in niveaux_utilises),
        None,
    )


def est_tatoueur(utilisateur):
    profil = getattr(utilisateur, "profile", None)
    return bool(profil and profil.est_tatoueur)


@abonement.route("/abonement")
@administrateur_requis
def list_abonement_view():
    """Liste les offres, leurs abonnés actifs et le revenu du mois."""
    recherche = request.args.get("q", "").strip()
    statut = request.args.get("statut", "").strip()
    requete = SubscriptionPlan.query.options(selectinload(SubscriptionPlan.souscriptions))
    if recherche:
        requete = requete.filter(SubscriptionPlan.nom.ilike(f"%{recherche}%"))
    if statut == "actif":
        requete = requete.filter(SubscriptionPlan.actif.is_(True))
    elif statut == "inactif":
        requete = requete.filter(SubscriptionPlan.actif.is_(False))

    page_number = max(request.args.get("page", 1, type=int), 1)
    pagination = requete.order_by(SubscriptionPlan.date_creation.desc()).paginate(
        page=page_number, per_page=10, error_out=False
    )
    abonnes_par_offre = dict(
        db.session.query(UserSubscription.plan_id, func.count(func.distinct(UserSubscription.user_id)))
        .filter(UserSubscription.statut == "actif")
        .group_by(UserSubscription.plan_id).all()
    )
    debut_mois, fin_mois = mois_courant()
    revenu_mensuel = db.session.query(func.coalesce(func.sum(SubscriptionPayment.montant), 0)).filter(
        SubscriptionPayment.statut == "confirme",
        SubscriptionPayment.date_creation >= debut_mois,
        SubscriptionPayment.date_creation < fin_mois,
    ).scalar()

    context = {
        "page": "abonement",
        "abonnements": pagination.items,
        "pagination": pagination,
        "pagination_args": {"q": recherche, "statut": statut},
        "abonnes_par_offre": abonnes_par_offre,
        "total_abonnements": SubscriptionPlan.query.count(),
        "abonnements_actifs": SubscriptionPlan.query.filter_by(actif=True).count(),
        "total_abonnes": db.session.query(func.count(func.distinct(UserSubscription.user_id))).filter(
            UserSubscription.statut == "actif"
        ).scalar(),
        "revenu_mensuel": revenu_mensuel or 0,
    }
    return render_template("pages/Admin/abonement/liste.html", **context)


@abonement.route("/offres")
def offres_disponibles():
    """Affiche aux tatoueurs les formules d'abonnement actives."""
    utilisateur = db.session.get(User, session.get("user_id"))
    if utilisateur is None:
        return redirect(url_for("auth.login_view"))
    if not est_tatoueur(utilisateur):
        abort(403)

    offres = SubscriptionPlan.query.filter_by(actif=True).order_by(
        SubscriptionPlan.priorite_affichage.asc(), SubscriptionPlan.id.asc()
    ).all()
    context = {"page": "abonement", "offres": offres}
    return render_template("pages/users/abonnements.html", **context)


@abonement.route("/offres/<int:offre_id>/paiement", methods=["GET", "POST"])
def payer_offre(offre_id):
    """Crée une transaction en attente pour l'offre choisie."""
    utilisateur = db.session.get(User, session.get("user_id"))
    if utilisateur is None:
        return redirect(url_for("auth.login_view"))
    if not est_tatoueur(utilisateur):
        abort(403)

    offre = db.session.get(SubscriptionPlan, offre_id)
    if offre is None or not offre.actif:
        abort(404)

    paiement_en_attente = SubscriptionPayment.query.join(UserSubscription).filter(
        UserSubscription.user_id == utilisateur.id,
        SubscriptionPayment.statut == "attente",
    ).first()
    if paiement_en_attente is not None:
        flash("Vous avez déjà un paiement en attente de vérification.", "info")
        return redirect(url_for("abonement.confirmation_paiement", paiement_id=paiement_en_attente.id))

    modes_acceptes = {
        mode: numero
        for mode, numero in {
            "MVola": offre.numero_mvola,
            "Orange Money": offre.numero_orange_money,
            "Airtel Money": offre.numero_airtel_money,
        }.items()
        if numero
    }
    mode_selectionne = ""
    if request.method == "POST":
        mode_paiement = request.form.get("mode_paiement", "").strip()
        reference_paiement = request.form.get("reference_paiement", "").strip()
        preuve_paiement = request.files.get("preuve_paiement")
        mode_selectionne = mode_paiement
        if mode_paiement not in modes_acceptes:
            flash("Choisissez un mode de paiement valide.", "error")
        elif not reference_paiement:
            flash("Indiquez la référence de votre paiement.", "error")
        elif len(reference_paiement) > 100:
            flash("La référence de paiement ne doit pas dépasser 100 caractères.", "error")
        elif not preuve_paiement or not preuve_paiement.filename:
            flash("Ajoutez la capture d'écran de votre paiement.", "error")
        else:
            try:
                capture = save_image(preuve_paiement)
                maintenant = datetime.utcnow()
                souscription = UserSubscription(
                    user_id=utilisateur.id,
                    plan_id=offre.id,
                    statut="attente",
                    date_debut=maintenant,
                    date_fin=maintenant + timedelta(days=offre.duree),
                )
                paiement = SubscriptionPayment(
                    souscription=souscription,
                    reference=f"PAY-{uuid.uuid4().hex[:10].upper()}",
                    reference_paiement=reference_paiement,
                    preuve_paiement=capture,
                    montant=offre.prix,
                    mode_paiement=mode_paiement,
                    statut="attente",
                )
                db.session.add_all((souscription, paiement))
                db.session.commit()
                return redirect(url_for("abonement.confirmation_paiement", paiement_id=paiement.id))
            except (ValueError, OSError, SQLAlchemyError) as error:
                db.session.rollback()
                message = str(error) if isinstance(error, ValueError) else "Impossible d'enregistrer le paiement. Réessayez."
                flash(message, "error")

    context = {
        "page": "abonement",
        "offre": offre,
        "modes_paiement": modes_acceptes,
        "mode_selectionne": mode_selectionne,
    }
    return render_template("pages/users/paiement_abonnement.html", **context)


@abonement.route("/paiement/<int:paiement_id>/confirmation")
def confirmation_paiement(paiement_id):
    """Affiche la confirmation d'une transaction appartenant au tatoueur connecté."""
    utilisateur = db.session.get(User, session.get("user_id"))
    if utilisateur is None:
        return redirect(url_for("auth.login_view"))

    paiement = SubscriptionPayment.query.options(
        selectinload(SubscriptionPayment.souscription).selectinload(UserSubscription.offre)
    ).filter_by(id=paiement_id).first()
    if paiement is None or paiement.souscription.user_id != utilisateur.id:
        abort(404)

    context = {"page": "abonement", "paiement": paiement}
    return render_template("pages/users/confirmation_paiement.html", **context)


@abonement.route("/nouveau", methods=["GET", "POST"])
@administrateur_requis
def creer_abonement():
    """Crée une offre si son nom et son niveau de visibilité sont encore libres."""
    if request.method == "POST":
        valeurs, erreurs = valeurs_offre_depuis_formulaire()
        
        if SubscriptionPlan.query.count() >= len(VISIBILITY_LEVELS):
            erreurs.append("Les trois types d'abonnement existent déjà.")
        niveau = valeurs["niveau_visibilite"] or niveau_disponible_par_defaut()
        
        if niveau is None:
            erreurs.append("Aucun niveau de visibilité n'est disponible.")
        elif SubscriptionPlan.query.filter_by(niveau_visibilite=niveau).first():
            erreurs.append("Ce niveau de visibilité existe déjà.")
        valeurs["niveau_visibilite"] = niveau
        valeurs["priorite_affichage"] = VISIBILITY_LEVELS.get(niveau, 3)
        
        if valeurs["nom"] and SubscriptionPlan.query.filter(func.lower(SubscriptionPlan.nom) == valeurs["nom"].lower()).first():
            erreurs.append("Une offre porte déjà ce nom.")
            
        if not erreurs:
            db.session.add(SubscriptionPlan(**valeurs))
            try:
                db.session.commit()
                flash("L'offre d'abonnement a été créée.", "success")
                return redirect(url_for("abonement.list_abonement_view"))
            except IntegrityError:
                db.session.rollback()
                erreurs.append("Une offre porte déjà ce nom.")
            except SQLAlchemyError:
                db.session.rollback()
                erreurs.append("Impossible d'enregistrer l'offre.")
        context = {
            "page": "abonement",
            "offre": valeurs,
            "erreurs": erreurs,
            "titre": "Nouvel abonnement",
        }
        return render_template("pages/Admin/abonement/formulaire.html", **context)
    context = {
        "page": "abonement",
        "offre": None,
        "erreurs": [],
        "titre": "Nouvel abonnement",
    }
    return render_template("pages/Admin/abonement/formulaire.html", **context)


@abonement.route("/<int:offre_id>/modifier", methods=["GET", "POST"])
@administrateur_requis
def modifier_abonement(offre_id):
    """Met à jour une offre sans dupliquer un niveau de visibilité."""
    offre = db.session.get(SubscriptionPlan, offre_id)
    if offre is None:
        abort(404)
    if request.method == "POST":
        valeurs, erreurs = valeurs_offre_depuis_formulaire()
        niveau = valeurs["niveau_visibilite"] or offre.niveau_visibilite
        if niveau not in VISIBILITY_LEVELS:
            erreurs.append("Le niveau de visibilité est invalide.")
        elif SubscriptionPlan.query.filter(
            SubscriptionPlan.niveau_visibilite == niveau,
            SubscriptionPlan.id != offre.id,
        ).first():
            erreurs.append("Ce niveau de visibilité appartient déjà à une autre offre.")
        valeurs["niveau_visibilite"] = niveau
        valeurs["priorite_affichage"] = VISIBILITY_LEVELS.get(niveau, 3)
        doublon = SubscriptionPlan.query.filter(
            func.lower(SubscriptionPlan.nom) == valeurs["nom"].lower(),
            SubscriptionPlan.id != offre.id,
        ).first()
        if doublon:
            erreurs.append("Une offre porte déjà ce nom.")
        if not erreurs:
            for champ, valeur in valeurs.items():
                setattr(offre, champ, valeur)
            try:
                db.session.commit()
                flash("L'offre d'abonnement a été modifiée.", "success")
                return redirect(url_for("abonement.list_abonement_view"))
            except SQLAlchemyError:
                db.session.rollback()
                erreurs.append("Impossible d'enregistrer les modifications.")
        context = {
            "page": "abonement",
            "offre": valeurs,
            "erreurs": erreurs,
            "titre": "Modifier l'abonnement",
        }
        return render_template("pages/Admin/abonement/formulaire.html", **context)
    context = {
        "page": "abonement",
        "offre": offre,
        "erreurs": [],
        "titre": "Modifier l'abonnement",
    }
    return render_template("pages/Admin/abonement/formulaire.html", **context)


@abonement.post("/<int:offre_id>/supprimer")
@administrateur_requis
def supprimer_abonement(offre_id):
    """Supprime une offre qui n'a encore aucune souscription."""
    offre = db.session.get(SubscriptionPlan, offre_id)
    if offre is None:
        abort(404)
    if offre.souscriptions:
        flash("Cette offre possède des souscriptions et ne peut pas être supprimée. Désactivez-la plutôt.", "error")
        return redirect(url_for("abonement.list_abonement_view"))
    try:
        db.session.delete(offre)
        db.session.commit()
        flash("L'offre d'abonnement a été supprimée.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de supprimer cette offre.", "error")
    return redirect(url_for("abonement.list_abonement_view"))
