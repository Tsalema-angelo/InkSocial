
"""Vérification des tatoueurs : dépôt du dossier, suivi et décision administrative."""

from datetime import datetime
from functools import wraps
from pathlib import Path
from uuid import uuid4

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    abort,
    current_app,
    send_file,
)
from werkzeug.utils import secure_filename
from sqlalchemy.exc import SQLAlchemyError

from config import db
from models import User, Profile, VerificationTatoueur


verification = Blueprint(
    "verification",
    __name__,
    url_prefix="/verification"
)


# ==========================================
# AUTHENTIFICATION
# ==========================================

def utilisateur_connecte():
    user_id = session.get("user_id")

    if not user_id:
        abort(401)

    utilisateur = db.session.get(User, user_id)

    if not utilisateur:
        session.clear()
        abort(401)

    return utilisateur


def connexion_requise(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        utilisateur_connecte()
        return f(*args, **kwargs)

    return wrapper


def administrateur_requis(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        utilisateur = utilisateur_connecte()

        if utilisateur.role != "admin":
            abort(403)

        return f(*args, **kwargs)

    return wrapper


# ==========================================
# DOSSIER DES DOCUMENTS
# ==========================================

def dossier_verification():
    dossier = Path(current_app.instance_path) / "documents_verification"
    dossier.mkdir(parents=True, exist_ok=True)

    return dossier


def enregistrer_fichier(fichier, images_seulement=False):
    if not fichier or not fichier.filename:
        return None

    nom = secure_filename(fichier.filename)
    extension = Path(nom).suffix.lower()

    extensions_autorisees = (
        {".jpg", ".jpeg", ".png", ".webp"}
        if images_seulement
        else {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
    )

    if extension not in extensions_autorisees:
        raise ValueError("Format de fichier non autorisé.")

    nouveau_nom = f"{uuid4().hex}{extension}"

    fichier.save(dossier_verification() / nouveau_nom)

    return nouveau_nom


# ==========================================
# 1. ENVOYER UNE DEMANDE
# ==========================================

@verification.route("/demande", methods=["GET", "POST"])
@connexion_requise
def demande():
    """Enregistre le dossier de vérification d'un membre connecté."""

    utilisateur = utilisateur_connecte()

    profil = Profile.query.filter_by(
        user_id=utilisateur.id
    ).first()

    if not profil:
        flash("Vous devez créer votre profil avant de continuer.", "warning")
        return redirect(url_for("profil.profil_view"))

    if profil.est_verifie:
        flash("Votre profil est déjà vérifié.", "success")
        return redirect(url_for("profil.profil_view"))

    demande_existante = VerificationTatoueur.query.filter_by(
        profile_id=profil.id,
        statut="en_attente"
    ).first()

    if demande_existante:
        flash("Vous avez déjà une demande en attente.", "info")
        return redirect(url_for("verification.statut"))

    if request.method == "POST":

        try:
            nom_studio = request.form.get("nom_studio", "").strip()
            type_activite = request.form.get("type_activite", "").strip()
            formation = request.form.get("formation", "").strip()
            description = request.form.get("description", "").strip()

            pieces_identite = [
                fichier for fichier in request.files.getlist("piece_identite")
                if fichier and fichier.filename
            ]
            photo_studio = request.files.get("photo_studio")
            certificat = request.files.get("certificat")
            portfolio = request.files.getlist("portfolio")

            portfolio = [
                fichier for fichier in portfolio
                if fichier and fichier.filename
            ]

            if len(pieces_identite) != 2:
                raise ValueError(
                    "Vous devez envoyer exactement 2 photos de votre pièce d'identité (recto et verso)."
                )

            if len(portfolio) < 5:
                raise ValueError("Vous devez envoyer au moins 5 photos de vos tatouages.")

            # Enregistrement des documents privés
            piece_identite = enregistrer_fichier(
                pieces_identite[0],
                images_seulement=True
            )
            piece_identite_verso = enregistrer_fichier(
                pieces_identite[1],
                images_seulement=True
            )

            studio = enregistrer_fichier(
                photo_studio,
                images_seulement=True
            )

            certificat_fichier = enregistrer_fichier(certificat)

            photos = []

            for fichier in portfolio:
                photo = enregistrer_fichier(
                    fichier,
                    images_seulement=True
                )
                photos.append(photo)

            nouvelle_demande = VerificationTatoueur(
                nom_studio=nom_studio,
                type_activite=type_activite,
                formation=formation,
                description=description,
                piece_identite=piece_identite,
                piece_identite_verso=piece_identite_verso,
                photo_studio=studio,
                certificat=certificat_fichier,
                portfolio=photos,
                materiel_sterile=(
                    request.form.get("materiel_sterile") == "on"
                ),
                aiguilles_usage_unique=(
                    request.form.get("aiguilles_usage_unique") == "on"
                ),
                respect_hygiene=(
                    request.form.get("respect_hygiene") == "on"
                ),
                statut="en_attente",
                profile_id=profil.id
            )

            db.session.add(nouvelle_demande)
            db.session.commit()

            flash(
                "Votre demande de vérification a été envoyée avec succès.",
                "success"
            )

            return redirect(url_for("verification.statut"))

        except ValueError as erreur:
            db.session.rollback()
            flash(str(erreur), "danger")

        except Exception:
            db.session.rollback()
            current_app.logger.exception(
                "Erreur lors de l'envoi de la demande de vérification."
            )
            flash("Une erreur est survenue. Veuillez réessayer.", "danger")

    context = {"profil": profil}
    return render_template("pages/verification/demande.html", **context)


# ==========================================
# 2. CONSULTER LE STATUT
# ==========================================

@verification.route("/statut")
@connexion_requise
def statut():
    """Affiche l'état de la demande de vérification du membre."""

    utilisateur = utilisateur_connecte()

    profil = Profile.query.filter_by(
        user_id=utilisateur.id
    ).first()

    if not profil:
        abort(404)

    demande = VerificationTatoueur.query.filter_by(
        profile_id=profil.id
    ).order_by(
        VerificationTatoueur.date_demande.desc()
    ).first()

    context = {"demande": demande, "profil": profil}
    return render_template("pages/verification/statut.html", **context)


# ==========================================
# 3. LISTE DES DEMANDES ADMIN
# ==========================================

@verification.route("/admin")
@administrateur_requis
def administration():
    """Liste les dossiers de vérification pour l'administrateur."""

    recherche = request.args.get("q", "").strip()
    statut = request.args.get("statut", "").strip()

    requete = VerificationTatoueur.query.join(
        Profile,
        VerificationTatoueur.profile_id == Profile.id
    )

    if recherche:
        terme = f"%{recherche}%"

        requete = requete.filter(
            db.or_(
                Profile.name.ilike(terme),
                Profile.pseudo.ilike(terme),
                VerificationTatoueur.nom_studio.ilike(terme)
            )
        )

    if statut in ["en_attente", "acceptee", "refusee"]:
        requete = requete.filter(
            VerificationTatoueur.statut == statut
        )

    page_number = max(request.args.get("page", 1, type=int), 1)
    pagination = requete.order_by(
        VerificationTatoueur.date_demande.desc(),
        VerificationTatoueur.id.desc()
    ).paginate(page=page_number, per_page=10, error_out=False)

    context = {
        "demandes": pagination.items,
        "pagination": pagination,
        "pagination_args": {"q": recherche, "statut": statut},
        "page": "verification",
    }
    return render_template("pages/Admin/verification/liste.html", **context)


# ==========================================
# 4. CONSULTER UN DOCUMENT PRIVÉ
# ==========================================

@verification.route(
    "/admin/document/<int:demande_id>/<string:type_document>"
)
@administrateur_requis
def document(demande_id, type_document):
    """Sert une pièce du dossier uniquement à l'administrateur."""
    demande = db.session.get(VerificationTatoueur, demande_id)

    if not demande:
        abort(404)

    documents_autorises = {
        "identite": demande.piece_identite,
        "identite_verso": demande.piece_identite_verso,
        "studio": demande.photo_studio,
        "certificat": demande.certificat,
    }

    if type_document == "portfolio":
        index = request.args.get("index", type=int)

        if demande.portfolio is None or index is None:
            abort(404)

        if index < 0 or index >= len(demande.portfolio):
            abort(404)

        nom_fichier = demande.portfolio[index]
    else:
        nom_fichier = documents_autorises.get(type_document)

    if not nom_fichier or Path(nom_fichier).name != nom_fichier:
        abort(404)

    chemin = dossier_verification() / nom_fichier

    if not chemin.is_file():
        abort(404)

    types_mime = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".pdf": "application/pdf",
    }
    mime = types_mime.get(chemin.suffix.lower())

    if not mime:
        abort(404)

    return send_file(
        chemin,
        mimetype=mime,
        as_attachment=False,
        download_name=nom_fichier,
        conditional=True,
    )


# ==========================================
# 5. ACCEPTER OU REFUSER UNE DEMANDE
# ==========================================

@verification.route("/admin/<int:demande_id>/decision", methods=["POST"])
@administrateur_requis
def decision(demande_id):
    """Accepte ou refuse la demande et met à jour le profil tatoueur."""

    demande = db.session.get(
        VerificationTatoueur,
        demande_id
    )

    if not demande:
        abort(404)

    if demande.statut != "en_attente":
        flash("Cette demande a déjà été traitée.", "warning")
        return redirect(url_for("verification.administration"))

    choix = request.form.get("statut")
    motif = request.form.get("motif_refus", "").strip()

    if choix not in ["acceptee", "refusee"]:
        abort(400)

    if choix == "refusee" and not motif:
        flash("Veuillez indiquer la raison du refus.", "warning")
        return redirect(url_for("verification.administration"))

    try:
        demande.statut = choix
        demande.motif_refus = motif if choix == "refusee" else None
        demande.date_verification = datetime.utcnow()

        if choix == "acceptee":
            demande.profile.est_tatoueur = True
            demande.profile.est_verifie = True
        else:
            demande.profile.est_verifie = False

        db.session.commit()

        flash(
            "La demande a été acceptée."
            if choix == "acceptee"
            else "La demande a été refusée.",
            "success" if choix == "acceptee" else "warning"
        )

    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Erreur lors de la décision de vérification."
        )
        flash("Impossible de traiter cette demande.", "danger")

    return redirect(url_for("verification.administration"))


@verification.route("/admin/<int:demande_id>/modifier", methods=["GET", "POST"])
@administrateur_requis
def modifier_demande(demande_id):
    """Corrige les informations d'un dossier de vérification."""
    demande = db.session.get(VerificationTatoueur, demande_id)

    if demande is None:
        abort(404)

    errors = []

    if request.method == "POST":
        nom_studio = request.form.get("nom_studio", "").strip()
        type_activite = request.form.get("type_activite", "").strip()
        formation = request.form.get("formation", "").strip()
        description = request.form.get("description", "").strip()

        if not type_activite:
            errors.append("Le type d'activité est obligatoire.")
        if not description:
            errors.append("La présentation de l'activité est obligatoire.")
        if len(nom_studio) > 150:
            errors.append("Le nom du studio ne doit pas dépasser 150 caractères.")
        if len(type_activite) > 100:
            errors.append("Le type d'activité ne doit pas dépasser 100 caractères.")
        if len(formation) > 255:
            errors.append("La formation ne doit pas dépasser 255 caractères.")
        if len(description) > 3000:
            errors.append("La présentation ne doit pas dépasser 3000 caractères.")

        if not errors:
            try:
                demande.nom_studio = nom_studio or None
                demande.type_activite = type_activite
                demande.formation = formation or None
                demande.description = description
                demande.materiel_sterile = (
                    request.form.get("materiel_sterile") == "on"
                )
                demande.aiguilles_usage_unique = (
                    request.form.get("aiguilles_usage_unique") == "on"
                )
                demande.respect_hygiene = (
                    request.form.get("respect_hygiene") == "on"
                )

                db.session.commit()
                flash("La demande de vérification a été modifiée.", "success")
                return redirect(
                    url_for("verification.administration")
                    + f"#demande-{demande.id}"
                )
            except SQLAlchemyError:
                db.session.rollback()
                errors.append("Impossible d'enregistrer les modifications.")

    context = {
        "demande": demande,
        "errors": errors,
        "page": "verification",
    }
    return render_template("pages/Admin/verification/modifier.html", **context)


@verification.route("/admin/<int:demande_id>/supprimer", methods=["POST"])
@administrateur_requis
def supprimer_demande(demande_id):
    """Supprime un dossier de vérification et ses fichiers associés."""
    demande = db.session.get(VerificationTatoueur, demande_id)

    if demande is None:
        abort(404)

    fichiers = [
        demande.piece_identite,
        demande.piece_identite_verso,
        demande.photo_studio,
        demande.certificat,
        *(demande.portfolio or []),
    ]
    dossier = dossier_verification()

    try:
        if demande.statut == "acceptee":
            autre_verification_acceptee = VerificationTatoueur.query.filter(
                VerificationTatoueur.profile_id == demande.profile_id,
                VerificationTatoueur.statut == "acceptee",
                VerificationTatoueur.id != demande.id,
            ).first()

            if autre_verification_acceptee is None:
                demande.profile.est_tatoueur = False
                demande.profile.est_verifie = False

        db.session.delete(demande)
        db.session.commit()

        for nom_fichier in fichiers:
            if not nom_fichier or Path(nom_fichier).name != nom_fichier:
                continue

            chemin = dossier / nom_fichier
            if chemin.is_file():
                try:
                    chemin.unlink()
                except OSError:
                    current_app.logger.warning(
                        "Impossible de supprimer le document de vérification %s.",
                        nom_fichier,
                    )

        flash("La demande de vérification a été supprimée définitivement.", "success")
    except SQLAlchemyError:
        db.session.rollback()
        flash("Impossible de supprimer cette demande.", "danger")

    return redirect(url_for("verification.administration"))
