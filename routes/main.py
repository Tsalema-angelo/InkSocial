"""Pages publiques InkSocial : vitrine, contact, contenus éditoriaux et pages légales."""

import re
import unicodedata
from collections import Counter

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from config import db
from models import (
    Comment,
    ContactMessage,
    Post,
    PostLike,
    Profile,
    SettingsAdmin,
    User,
)
from utils.security import csrf_is_valid

main = Blueprint("main", __name__, url_prefix="/")


def _compteur(nombre):
    """Formate un total pour les cartes de la page d'accueil."""
    nombre = int(nombre or 0)

    if nombre >= 1_000_000:
        return {
            "texte": f"{nombre // 1_000_000}M",
            "plus": nombre % 1_000_000 != 0,
            "brut": nombre,
        }

    if nombre >= 1_000:
        return {
            "texte": f"{nombre // 1_000}K",
            "plus": nombre % 1_000 != 0,
            "brut": nombre,
        }

    return {"texte": str(nombre), "plus": False, "brut": nombre}


def _chemin_image(nom_fichier, secours="images/1.jfif"):
    if nom_fichier and nom_fichier != "default.png":
        return f"uploads/{nom_fichier}"

    return secours


def _lien_connecte(endpoint, **values):
    if session.get("user_id"):
        return url_for(endpoint, **values)

    return url_for("auth.login_view")


def _nombre_styles():
    """Compte les styles distincts déclarés par les tatoueurs vérifiés."""
    lignes = (
        db.session.query(Profile.specialites)
        .filter(
            Profile.est_tatoueur.is_(True),
            Profile.est_verifie.is_(True),
            Profile.specialites.isnot(None),
            Profile.specialites != "",
        )
        .all()
    )
    styles = set()

    for (texte,) in lignes:
        for morceau in re.split(r"[,;/·|•]+", texte or ""):
            nom = morceau.strip()
            if nom:
                styles.add(nom.casefold())

    return len(styles)


def _phrase_membres(compteur_membres):
    if compteur_membres["brut"] == 0:
        return "Rejoignez la communauté"

    if compteur_membres["plus"]:
        return f"Rejoignez plus de {compteur_membres['texte']} passionnés"

    if compteur_membres["brut"] > 1:
        return f"Rejoignez {compteur_membres['texte']} passionnés"

    return "Rejoignez 1 passionné"


@main.route("/")
def home_view():
    """Page d'accueil : tatoueurs mis en avant, publications récentes et compteurs."""
    tatoueurs = (
        Profile.query
        .options(joinedload(Profile.user))
        .filter(
            Profile.est_tatoueur.is_(True),
            Profile.est_verifie.is_(True),
        )
        .order_by(Profile.date_creation.desc())
        .limit(4)
        .all()
    )

    creations_par_tatoueur = {}

    if tatoueurs:
        creations_par_tatoueur = dict(
            db.session.query(Post.user_id, func.count(Post.id))
            .filter(Post.user_id.in_([profil.user_id for profil in tatoueurs]))
            .group_by(Post.user_id)
            .all()
        )

    for profil in tatoueurs:
        profil.photo_couverture = _chemin_image(
            profil.couverture or profil.avatar
        )
        profil.photo_avatar = _chemin_image(profil.avatar)
        profil.nombre_creations = creations_par_tatoueur.get(profil.user_id, 0)
        profil.en_ligne = bool(profil.user and profil.user.is_online)

    portfolio = (
        Post.query
        .options(joinedload(Post.user).joinedload(User.profile))
        .filter(Post.image.isnot(None), Post.image != "")
        .order_by(Post.date_creation.desc(), Post.id.desc())
        .limit(7)
        .all()
    )

    likes_par_publication = {}
    commentaires_par_publication = {}

    if portfolio:
        identifiants = [publication.id for publication in portfolio]
        likes_par_publication = dict(
            db.session.query(PostLike.post_id, func.count(PostLike.id))
            .filter(PostLike.post_id.in_(identifiants))
            .group_by(PostLike.post_id)
            .all()
        )
        commentaires_par_publication = dict(
            db.session.query(Comment.post_id, func.count(Comment.id))
            .filter(Comment.post_id.in_(identifiants))
            .group_by(Comment.post_id)
            .all()
        )

    for publication in portfolio:
        publication.nombre_likes = likes_par_publication.get(publication.id, 0)
        publication.nombre_commentaires = commentaires_par_publication.get(
            publication.id,
            0,
        )
        publication.photo = _chemin_image(publication.image)

    avatars_communaute = (
        Profile.query
        .filter(
            Profile.avatar.isnot(None),
            Profile.avatar != "",
            Profile.avatar != "default.png",
        )
        .order_by(Profile.date_creation.desc())
        .limit(4)
        .all()
    )

    for profil in avatars_communaute:
        profil.photo_avatar = _chemin_image(profil.avatar)

    nombre_tatoueurs = (
        db.session.query(func.count(Profile.id))
        .filter(
            Profile.est_tatoueur.is_(True),
            Profile.est_verifie.is_(True),
        )
        .scalar()
    )
    nombre_creations = (
        db.session.query(func.count(Post.id))
        .filter(Post.image.isnot(None), Post.image != "")
        .scalar()
    )
    nombre_membres = db.session.query(func.count(User.id)).scalar()
    nombre_interactions = (
        db.session.query(func.count(PostLike.id)).scalar() or 0
    ) + (
        db.session.query(func.count(Comment.id)).scalar() or 0
    )

    stats = {
        "tatoueurs": _compteur(nombre_tatoueurs),
        "creations": _compteur(nombre_creations),
        "membres": _compteur(nombre_membres),
        "interactions": _compteur(nombre_interactions),
    }

    artiste_vedette = next(
        (profil for profil in tatoueurs if profil.en_ligne),
        tatoueurs[0] if tatoueurs else None,
    )
    publication_vedette = portfolio[0] if portfolio else None
    parametres = SettingsAdmin.query.order_by(SettingsAdmin.id.asc()).first()
    connecte = session.get("user_id") is not None

    context = {
        "page": "accueil",
        "stats": stats,
        "phrase_membres": _phrase_membres(stats["membres"]),
        "tatoueurs": tatoueurs,
        "portfolio": portfolio,
        "avatars_communaute": avatars_communaute,
        "artiste_vedette": artiste_vedette,
        "publication_vedette": publication_vedette,
        "email_contact": (
            parametres.site_email
            if parametres and parametres.site_email
            else "contact@inksocial.com"
        ),
        "lien_rejoindre": (
            url_for("feed.feed_view")
            if connecte
            else url_for("auth.register_view")
        ),
        "lien_tatoueurs": url_for("search.search_list_view"),
        "lien_portfolio": _lien_connecte("feed.feed_view"),
        "lien_exemple": (
            url_for("profil.profil_public", user_id=tatoueurs[0].user_id)
            if tatoueurs
            else url_for("search.search_list_view")
        ),
        "lien_notifications": _lien_connecte("notification.notification_view"),
        "lien_messages": _lien_connecte("message.message_view"),
        "lien_profil": _lien_connecte("profil.profil_view"),
        "lien_actualite": _lien_connecte("feed.feed_view"),
    }

    return render_template("pages/main/accueil.html", **context)


@main.route("/apropos")
def apropos_view():
    """Présente InkSocial et les chiffres de la communauté."""
    nombre_tatoueurs = (
        db.session.query(func.count(Profile.id))
        .filter(
            Profile.est_tatoueur.is_(True),
            Profile.est_verifie.is_(True),
        )
        .scalar()
    )
    creation = (
        Post.query
        .filter(Post.image.isnot(None), Post.image != "")
        .order_by(Post.date_creation.desc(), Post.id.desc())
        .first()
    )
    connecte = session.get("user_id") is not None

    context = {
        "page": "apropos",
        "styles": _compteur(_nombre_styles()),
        "tatoueurs": _compteur(nombre_tatoueurs),
        "image_histoire": _chemin_image(
            creation.image if creation else None,
            "images/4.jfif",
        ),
        "lien_tatoueurs": url_for("search.search_list_view"),
        "lien_portfolio": _lien_connecte("feed.feed_view"),
        "lien_rejoindre": (
            url_for("feed.feed_view")
            if connecte
            else url_for("auth.register_view")
        ),
    }
    return render_template("pages/main/apropos.html", **context)


@main.route("/services")
def services_view():
    """Décrit les services proposés aux clients et aux tatoueurs."""
    artiste = (
        Profile.query
        .options(joinedload(Profile.user))
        .join(User)
        .filter(
            Profile.est_tatoueur.is_(True),
            Profile.est_verifie.is_(True),
        )
        .order_by(User.last_seen.desc(), Profile.date_creation.desc())
        .first()
    )

    publication = None

    if artiste is not None:
        publication = (
            Post.query
            .filter(
                Post.user_id == artiste.user_id,
                Post.image.isnot(None),
                Post.image != "",
            )
            .order_by(Post.date_creation.desc(), Post.id.desc())
            .first()
        )

    if publication is None:
        publication = (
            Post.query
            .filter(Post.image.isnot(None), Post.image != "")
            .order_by(Post.date_creation.desc(), Post.id.desc())
            .first()
        )

    if publication is not None:
        publication.nombre_likes = (
            db.session.query(func.count(PostLike.id))
            .filter(PostLike.post_id == publication.id)
            .scalar()
            or 0
        )
        publication.nombre_commentaires = (
            db.session.query(func.count(Comment.id))
            .filter(Comment.post_id == publication.id)
            .scalar()
            or 0
        )
        publication.photo = _chemin_image(publication.image, "images/7.jfif")

    if artiste is not None:
        artiste.photo_avatar = _chemin_image(artiste.avatar, "images/5.jfif")
        artiste.en_ligne = bool(artiste.user and artiste.user.is_online)

    connecte = session.get("user_id") is not None
    utilisateur_id = session.get("user_id")

    if (
        connecte
        and artiste is not None
        and artiste.user_id != utilisateur_id
    ):
        lien_message_artiste = url_for(
            "message.nouvelle_conversation",
            user_id=artiste.user_id,
        )
    else:
        lien_message_artiste = _lien_connecte("message.message_view")

    context = {
        "page": "services",
        "artiste": artiste,
        "publication": publication,
        "lien_tatoueurs": url_for("search.search_list_view"),
        "lien_rejoindre": (
            url_for("feed.feed_view")
            if connecte
            else url_for("auth.register_view")
        ),
        "lien_compte": (
            url_for("profil.edit_profil")
            if connecte
            else url_for("auth.register_view")
        ),
        "lien_messages": _lien_connecte("message.message_view"),
        "lien_message_artiste": lien_message_artiste,
        "lien_notifications": _lien_connecte("notification.notification_view"),
        "lien_favoris": _lien_connecte("feed.feed_view", filter="saved"),
        "lien_profil_artiste": (
            url_for("profil.profil_public", user_id=artiste.user_id)
            if artiste is not None
            else url_for("search.search_list_view")
        ),
    }
    return render_template("pages/main/services.html", **context)


@main.route("/contact", methods=["GET", "POST"])
def contact_view():
    """Affiche et traite le formulaire public de contact."""
    form_data = {
        "name": "",
        "email": "",
        "subject": "",
        "message": "",
        "consent": False,
    }

    user = None
    user_id = session.get("user_id")
    if user_id is not None:
        try:
            user = db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            user = None

    if request.method == "POST":
        form_data.update({
            "name": request.form.get("name", "").strip(),
            "email": request.form.get("email", "").strip().lower(),
            "subject": request.form.get("subject", "").strip(),
            "message": request.form.get("message", "").strip(),
            "consent": request.form.get("consent") == "on",
        })
        name = form_data["name"]
        email = form_data["email"]
        subject = form_data["subject"]
        message = form_data["message"]
        subjects = {
            "general",
            "account",
            "artist",
            "report",
            "partnership",
            "other",
        }

        if not all((name, email, subject, message)):
            flash("Veuillez remplir tous les champs du formulaire.", "danger")
        elif len(name) > 100:
            flash("Le nom ne doit pas dépasser 100 caractères.", "danger")
        elif len(email) > 255 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Veuillez renseigner une adresse email valide.", "danger")
        elif subject not in subjects:
            flash("Veuillez choisir un sujet valide.", "danger")
        elif len(message) > 5_000:
            flash("Le message ne doit pas dépasser 5 000 caractères.", "danger")
        elif not form_data["consent"]:
            flash("Veuillez accepter l'utilisation de vos informations pour envoyer votre demande.", "danger")
        else:
            try:
                db.session.add(ContactMessage(
                    name=name,
                    email=email,
                    subject=subject,
                    message=message,
                ))
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                flash("Votre message n'a pas pu être envoyé. Veuillez réessayer.", "danger")
            else:
                flash("Votre message a bien été envoyé. Nous vous répondrons dès que possible.", "success")
                return redirect(url_for("main.contact_view"))

    elif user is not None:
        form_data["email"] = user.email or ""
        form_data["name"] = (
            user.profile.name
            if user.profile is not None and user.profile.name
            else ""
        )

    sujet_demande = request.args.get("sujet", "").strip()
    if request.method == "GET" and sujet_demande in {
        "general", "account", "artist", "report", "partnership", "other",
    }:
        form_data["subject"] = sujet_demande

    administrateur = (
        User.query
        .filter(User.role == "admin")
        .order_by(User.id.asc())
        .first()
    )
    parametres = SettingsAdmin.query.order_by(SettingsAdmin.id.asc()).first()
    contact_phone = (
        administrateur.telephone
        if administrateur and administrateur.telephone
        else "+261 34 00 000 00"
    )

    context = {
        "page": "contact",
        "contact_email": (
            administrateur.email
            if administrateur and administrateur.email
            else (
                parametres.site_email
                if parametres and parametres.site_email
                else "contact@inksocial.com"
            )
        ),
        "contact_phone": contact_phone,
        "contact_phone_link": re.sub(r"[^+0-9]", "", contact_phone),
        "form_data": form_data,
    }
    return render_template("pages/main/contact.html", **context)


COOKIE_CHOIX = "inksocial_cookies"
CHOIX_COOKIES = {"essentiels", "tous"}
ARTICLES_PAR_PAGE = 6


def _normaliser(texte):
    decompose = unicodedata.normalize("NFD", texte or "")
    sans_accent = "".join(
        caractere
        for caractere in decompose
        if unicodedata.category(caractere) != "Mn"
    )
    return sans_accent.casefold()


def _date_fr(date):
    if date is None:
        return None
    return date.strftime("%d/%m/%Y")


def _utilisateur_courant():
    identifiant = session.get("user_id")
    if identifiant is None:
        return None
    try:
        return db.session.get(User, int(identifiant))
    except (TypeError, ValueError):
        return None


def _site():
    """Reprend les coordonnées réellement enregistrées par l'administration."""
    parametres = SettingsAdmin.query.order_by(SettingsAdmin.id.asc()).first()
    administrateur = (
        User.query
        .filter(User.role == "admin")
        .order_by(User.id.asc())
        .first()
    )
    telephone = (
        administrateur.telephone
        if administrateur and administrateur.telephone
        else ""
    )
    # L'administrateur en fonction est la source prioritaire : un transfert
    # de rôle met aussitôt à jour les pages légales et le contact public.
    email = (
        administrateur.email
        if administrateur and administrateur.email
        else (
            parametres.site_email
            if parametres and parametres.site_email
            else "contact@inksocial.com"
        )
    )
    return {
        "nom_site": (
            parametres.site_name
            if parametres and parametres.site_name
            else "InkSocial"
        ),
        "description_site": (
            parametres.site_description
            if parametres and parametres.site_description
            else "La première plateforme dédiée aux passionnés de tatouage."
        ),
        "email_site": email,
        "telephone_site": telephone,
        "telephone_lien": re.sub(r"[^+0-9]", "", telephone),
        "date_mise_a_jour": _date_fr(
            parametres.date_modification if parametres else None
        ),
    }


def _lien_interne(cible):
    """N'accepte qu'un chemin du site, pour revenir après un choix de cookies."""
    if not cible or not cible.startswith("/") or cible.startswith("//"):
        return None
    return cible


def _styles_populaires(limite=8):
    lignes = (
        db.session.query(Profile.specialites)
        .filter(
            Profile.est_tatoueur.is_(True),
            Profile.est_verifie.is_(True),
            Profile.specialites.isnot(None),
            Profile.specialites != "",
        )
        .all()
    )
    compteur = Counter()
    libelles = {}

    for (texte,) in lignes:
        for morceau in re.split(r"[,;/·|•]+", texte or ""):
            nom = morceau.strip()
            if not nom:
                continue
            cle = _normaliser(nom)
            compteur[cle] += 1
            libelles.setdefault(cle, nom)

    styles = []
    for cle, nombre in compteur.most_common(limite):
        nom = libelles[cle]
        styles.append({
            "nom": nom,
            "nombre": nombre,
            "lien": url_for("search.search_list_view", q=nom),
        })
    return styles


def _questions(site, utilisateur):
    connecte = utilisateur is not None
    lien_compte = (
        url_for("profil.edit_profil")
        if connecte
        else url_for("auth.register_view")
    )
    lien_connexion = (
        url_for("feed.feed_view")
        if connecte
        else url_for("auth.login_view")
    )
    questions = [
        {
            "categorie": "compte",
            "question": "Comment créer un compte ?",
            "reponse": (
                "L'inscription demande une adresse e-mail et un mot de passe. "
                "Un message de confirmation est ensuite envoyé : le compte "
                "ne devient utilisable qu'une fois l'e-mail vérifié."
            ),
            "lien": lien_compte,
            "lien_texte": "Créer mon compte" if not connecte else "Voir mon profil",
        },
        {
            "categorie": "compte",
            "question": "J'ai oublié mon mot de passe.",
            "reponse": (
                "La page de connexion propose un lien de réinitialisation. "
                "Le lien reçu par e-mail ne sert qu'une seule fois."
            ),
            "lien": url_for("auth.forgot_password_view") if not connecte else url_for("setting.setting_list_view"),
            "lien_texte": "Réinitialiser le mot de passe" if not connecte else "Ouvrir les paramètres",
        },
        {
            "categorie": "artistes",
            "question": "Comment trouver un tatoueur ?",
            "reponse": (
                "La recherche liste les profils tatoueurs. Un mot-clé peut "
                "porter sur le nom, le pseudo, le style, la ville ou la biographie."
            ),
            "lien": url_for("search.search_list_view"),
            "lien_texte": "Rechercher un tatoueur",
        },
        {
            "categorie": "artistes",
            "question": "Puis-je écrire à un tatoueur ?",
            "reponse": (
                "Oui, depuis son profil public, à condition d'être connecté. "
                "La conversation reste privée entre les deux comptes."
            ),
            "lien": _lien_connecte("message.message_view"),
            "lien_texte": "Ouvrir la messagerie" if connecte else "Se connecter pour écrire",
        },
        {
            "categorie": "artistes",
            "question": "Je suis tatoueur, comment apparaître comme artiste vérifié ?",
            "reponse": (
                "Après la création du compte, une demande de vérification "
                "permet d'envoyer une pièce d'identité et des exemples de travail. "
                "Un administrateur accepte ou refuse la demande."
            ),
            "lien": url_for("verification.demande") if connecte else url_for("auth.register_view"),
            "lien_texte": "Déposer une demande" if connecte else "Créer un compte artiste",
        },
        {
            "categorie": "communaute",
            "question": "Où sont publiées les créations ?",
            "reponse": (
                "Le fil d'actualité rassemble les publications des membres connectés. "
                "Chaque création peut recevoir des likes et des commentaires."
            ),
            "lien": lien_connexion,
            "lien_texte": "Voir le fil" if connecte else "Se connecter",
        },
        {
            "categorie": "communaute",
            "question": "Comment signaler un contenu ?",
            "reponse": (
                "Un membre connecté peut signaler une publication qui ne respecte "
                "pas la communauté. Le signalement est traité dans l'administration."
            ),
            "lien": url_for("main.contact_view", sujet="report"),
            "lien_texte": "Contacter l'équipe",
        },
        {
            "categorie": "legal",
            "question": "Quelles données sont utilisées quand je vous écris ?",
            "reponse": (
                f"Le formulaire de contact enregistre le nom, l'e-mail, le sujet "
                f"et le message, uniquement pour répondre. L'adresse de réponse "
                f"du site est {site['email_site']}."
            ),
            "lien": url_for("main.confidentialite_view"),
            "lien_texte": "Lire la confidentialité",
        },
        {
            "categorie": "legal",
            "question": "Quels cookies sont déposés ?",
            "reponse": (
                "La session de connexion est indispensable. Le choix « essentiels » "
                "ou « tous » est mémorisé dans un cookie pendant six mois."
            ),
            "lien": url_for("main.cookies_view"),
            "lien_texte": "Gérer les cookies",
        },
    ]
    return questions


@main.route("/guide")
def guide_view():
    """Guide d'utilisation adapté au visiteur, au client ou au tatoueur connecté."""
    utilisateur = _utilisateur_courant()
    profil = utilisateur.profile if utilisateur is not None else None
    connecte = utilisateur is not None
    tatoueur = bool(profil and profil.est_tatoueur)
    verifie = bool(profil and profil.est_verifie)
    nombre_tatoueurs = (
        db.session.query(func.count(Profile.id))
        .filter(Profile.est_tatoueur.is_(True), Profile.est_verifie.is_(True))
        .scalar()
        or 0
    )

    etapes = [
        {
            "titre": "Créer et confirmer le compte",
            "texte": (
                "Votre compte est déjà ouvert. Vous pouvez passer à la suite."
                if connecte
                else "Inscrivez-vous avec une adresse e-mail, puis ouvrez le lien de confirmation reçu."
            ),
            "lien": url_for("feed.feed_view") if connecte else url_for("auth.register_view"),
            "lien_texte": "Aller au fil" if connecte else "Créer un compte",
            "fait": connecte,
        },
        {
            "titre": "Compléter le profil",
            "texte": "Le nom, la photo, la ville et la biographie rendent le profil reconnaissable.",
            "lien": url_for("profil.edit_profil") if connecte else url_for("auth.login_view"),
            "lien_texte": "Modifier mon profil" if connecte else "Se connecter",
            "fait": bool(profil and profil.biographie and profil.avatar and profil.avatar != "default.png"),
        },
        {
            "titre": "Trouver un artiste",
            "texte": (
                "1 tatoueur vérifié peut être cherché par style ou par ville."
                if nombre_tatoueurs == 1
                else (
                    f"{nombre_tatoueurs} tatoueurs vérifiés peuvent être cherchés par style ou par ville."
                    if nombre_tatoueurs
                    else "La recherche affichera les tatoueurs dès qu'un profil vérifié sera publié."
                )
            ),
            "lien": url_for("search.search_list_view"),
            "lien_texte": "Rechercher",
            "fait": False,
        },
        {
            "titre": "Échanger ou publier",
            "texte": "La messagerie sert à contacter un artiste. Le fil sert à montrer une création.",
            "lien": _lien_connecte("message.message_view"),
            "lien_texte": "Ouvrir les messages" if connecte else "Se connecter",
            "fait": False,
        },
    ]

    if not tatoueur:
        etapes.append({
            "titre": "Devenir tatoueur vérifié",
            "texte": "Une demande avec pièce d'identité et exemples de travail est examinée par l'équipe.",
            "lien": url_for("verification.demande") if connecte else url_for("auth.register_view"),
            "lien_texte": "Faire une demande" if connecte else "Créer un compte",
            "fait": False,
        })
    elif not verifie:
        etapes.append({
            "titre": "Suivre la vérification",
            "texte": "Votre profil tatoueur existe. La pastille vérifiée arrive après la décision de l'équipe.",
            "lien": url_for("verification.statut"),
            "lien_texte": "Voir le statut",
            "fait": False,
        })
    else:
        etapes.append({
            "titre": "Choisir une visibilité",
            "texte": "Le profil est vérifié. Les offres règlent la mise en avant et le volume de publications.",
            "lien": url_for("abonement.offres_disponibles"),
            "lien_texte": "Voir les offres",
            "fait": False,
        })

    context = {
        "page": "guide",
        "etapes": etapes,
        "styles": _styles_populaires(),
        "site": _site(),
        "connecte": connecte,
    }
    return render_template("pages/main/guide.html", **context)


@main.route("/faq")
def faq_view():
    """Questions fréquentes calculées à partir des données réelles du site."""
    utilisateur = _utilisateur_courant()
    site = _site()
    recherche = request.args.get("q", "").strip()[:80]
    categorie = request.args.get("categorie", "toutes").strip()
    categories = {
        "toutes": "Toutes",
        "compte": "Compte",
        "artistes": "Artistes",
        "communaute": "Communauté",
        "legal": "Légal",
    }
    if categorie not in categories:
        categorie = "toutes"

    questions = _questions(site, utilisateur)
    if categorie != "toutes":
        questions = [
            question for question in questions
            if question["categorie"] == categorie
        ]
    if recherche:
        cible = _normaliser(recherche)
        questions = [
            question for question in questions
            if cible in _normaliser(question["question"])
            or cible in _normaliser(question["reponse"])
        ]

    context = {
        "page": "faq",
        "questions": questions,
        "recherche": recherche,
        "categorie": categorie,
        "categories": categories,
        "site": site,
    }
    return render_template("pages/main/faq.html", **context)


@main.route("/blog")
def blog_view():
    """Articles de présentation, filtrables par recherche."""
    recherche = request.args.get("q", "").strip()[:80]
    try:
        page = int(request.args.get("page", 1))
    except (TypeError, ValueError):
        page = 1
    page = max(page, 1)

    requete = (
        Post.query
        .options(joinedload(Post.user).joinedload(User.profile))
        .filter(or_(Post.contenu.isnot(None), Post.image.isnot(None)))
    )
    if recherche:
        motif = f"%{recherche}%"
        requete = requete.filter(or_(
            Post.contenu.ilike(motif),
            Post.localisation.ilike(motif),
        ))

    total = requete.count()
    pages = max(1, (total + ARTICLES_PAR_PAGE - 1) // ARTICLES_PAR_PAGE)
    if page > pages:
        page = pages

    publications = (
        requete
        .order_by(Post.date_creation.desc(), Post.id.desc())
        .offset((page - 1) * ARTICLES_PAR_PAGE)
        .limit(ARTICLES_PAR_PAGE)
        .all()
    )

    articles = []
    for publication in publications:
        profil = publication.user.profile if publication.user else None
        texte = (publication.contenu or "").strip()
        if len(texte) > 180:
            texte = texte[:177].rstrip() + "…"
        if not texte:
            texte = "Création partagée sur InkSocial."
        articles.append({
            "titre": (
                publication.localisation
                if publication.localisation
                else "Création de la communauté"
            ),
            "texte": texte,
            "photo": (
                _chemin_image(publication.image)
                if publication.image
                else None
            ),
            "date": _date_fr(publication.date_creation),
            "auteur": (
                profil.name
                if profil is not None and profil.name
                else "Membre InkSocial"
            ),
            "lien": (
                url_for("profil.profil_public", user_id=publication.user_id)
                if profil is not None
                else url_for("search.search_list_view")
            ),
        })

    context = {
        "page": "blog",
        "articles": articles,
        "recherche": recherche,
        "numero_page": page,
        "nombre_pages": pages,
        "total": total,
        "connecte": session.get("user_id") is not None,
        "lien_publier": _lien_connecte("feed.feed_view"),
    }
    return render_template("pages/main/blog.html", **context)


@main.route("/conseils")
def conseils_view():
    """Conseils pratiques avant, pendant et après un tatouage."""
    styles = _styles_populaires()
    conseils = [
        {
            "icone": "fa-solid fa-magnifying-glass",
            "titre": "Choisir selon le style, pas seulement le prix",
            "texte": (
                "Regardez plusieurs créations du même artiste. Un style régulier "
                "dit plus qu'une seule photo réussie."
            ),
            "lien": url_for("search.search_list_view"),
            "lien_texte": "Parcourir les tatoueurs",
        },
        {
            "icone": "fa-solid fa-comments",
            "titre": "Décrire le projet avant le rendez-vous",
            "texte": (
                "Dans le message, indiquez la zone du corps, la taille approximative "
                "et ce que le motif doit évoquer. Joignez une référence si vous en avez une."
            ),
            "lien": _lien_connecte("message.message_view"),
            "lien_texte": "Écrire à un artiste",
        },
        {
            "icone": "fa-solid fa-shield-heart",
            "titre": "Préférer un profil vérifié",
            "texte": (
                "La pastille vérifiée signifie que l'équipe a examiné une pièce "
                "d'identité et des exemples de travail."
            ),
            "lien": url_for("main.guide_view"),
            "lien_texte": "Voir comment la vérification marche",
        },
        {
            "icone": "fa-solid fa-sun",
            "titre": "Laisser la peau cicatriser",
            "texte": (
                "Après la séance, suivez les consignes de l'artiste : garder le "
                "tatouage propre, éviter le soleil direct et ne pas gratter les croûtes."
            ),
            "lien": url_for("main.faq_view", categorie="artistes"),
            "lien_texte": "Questions sur les artistes",
        },
    ]
    context = {"page": "conseils", "conseils": conseils, "styles": styles}
    return render_template("pages/main/conseils.html", **context)


def _sections_legales(cle, site):
    nom = site["nom_site"]
    email = site["email_site"]
    description = site["description_site"]
    if cle == "mentions":
        return [
            {
                "titre": "Éditeur",
                "paragraphes": [
                    f"{nom} est une plateforme sociale dédiée au tatouage. {description}",
                    f"Pour écrire à l'éditeur : {email}.",
                ],
            },
            {
                "titre": "Responsable de la publication",
                "paragraphes": [
                    "Les messages envoyés par le formulaire de contact sont lus par l'équipe d'administration.",
                    "Les contenus publiés par les membres (photos, textes, messages) restent sous la responsabilité de leur auteur.",
                ],
            },
            {
                "titre": "Contact",
                "paragraphes": [
                    f"E-mail : {email}.",
                    (
                        f"Téléphone : {site['telephone_site']}."
                        if site["telephone_site"]
                        else "Le téléphone de l'administrateur n'est pas encore renseigné."
                    ),
                ],
            },
        ]
    if cle == "cgu":
        return [
            {
                "titre": "Objet",
                "paragraphes": [
                    f"Les présentes conditions encadrent l'usage de {nom} : compte, profil, publications, messages et recherche de tatoueurs.",
                ],
            },
            {
                "titre": "Compte",
                "paragraphes": [
                    "L'inscription utilise une adresse e-mail réelle. Le compte reste inactif tant que cette adresse n'est pas confirmée.",
                    "Chaque personne garde son mot de passe secret. Un lien de réinitialisation ne peut être utilisé qu'une fois.",
                ],
            },
            {
                "titre": "Contenus",
                "paragraphes": [
                    "Vous publiez des créations dont vous avez le droit de montrer l'image. Le tatouage d'une autre personne n'est pas publié sans son accord.",
                    "Les contenus illicites, haineux ou trompeurs peuvent être signalés puis retirés par l'administration.",
                ],
            },
            {
                "titre": "Artistes",
                "paragraphes": [
                    "La mention « vérifié » correspond à une demande acceptée par l'équipe. Elle ne remplace pas le choix du client ni un devis.",
                    "Les offres de visibilité, lorsqu'elles existent, sont présentées avant le paiement et restent soumises à la validation du justificatif.",
                ],
            },
        ]
    return [
        {
            "titre": "Données de compte",
            "paragraphes": [
                "Le compte conserve l'e-mail, le mot de passe sous forme chiffrée, le rôle et, si vous les ajoutez, le téléphone et le profil (nom, pseudo, photo, ville, biographie).",
            ],
        },
        {
            "titre": "Ce que vous publiez",
            "paragraphes": [
                "Les publications, commentaires, likes et messages sont enregistrés pour faire fonctionner le fil et la messagerie.",
                "Un profil tatoueur public est visible par les visiteurs. Les messages privés ne le sont pas.",
            ],
        },
        {
            "titre": "Formulaire de contact",
            "paragraphes": [
                f"Nom, e-mail, sujet et message sont gardés pour que l'équipe puisse répondre. L'adresse utilisée pour le site est {email}.",
            ],
        },
        {
            "titre": "Durée et droits",
            "paragraphes": [
                "Vous pouvez modifier votre profil depuis les paramètres. La suppression du compte, lorsqu'elle est demandée à l'administration, retire les données liées à ce compte.",
                "La session de connexion est un cookie technique. Le détail est sur la page Cookies.",
            ],
        },
    ]


@main.route("/mentions-legales")
def mentions_view():
    """Mentions légales alimentées par les coordonnées courantes du site."""
    site = _site()
    context = {
        "page": "mentions",
        "titre": "Mentions légales",
        "introduction": f"Informations d'édition de {site['nom_site']}.",
        "sections": _sections_legales("mentions", site),
        "site": site,
    }
    return render_template("pages/main/legal.html", **context)


@main.route("/cgu")
def cgu_view():
    """Conditions générales d'utilisation."""
    site = _site()
    context = {
        "page": "cgu",
        "titre": "Conditions générales d'utilisation",
        "introduction": f"Règles d'usage de {site['nom_site']} pour les membres et les visiteurs.",
        "sections": _sections_legales("cgu", site),
        "site": site,
    }
    return render_template("pages/main/legal.html", **context)


@main.route("/confidentialite")
def confidentialite_view():
    """Politique de confidentialité."""
    site = _site()
    context = {
        "page": "confidentialite",
        "titre": "Confidentialité",
        "introduction": "Ce que la plateforme enregistre, et dans quel but.",
        "sections": _sections_legales("confidentialite", site),
        "site": site,
    }
    return render_template("pages/main/legal.html", **context)


def _reponse_cookie(choix, destination):
    reponse = redirect(destination)
    reponse.set_cookie(
        COOKIE_CHOIX,
        choix,
        max_age=60 * 60 * 24 * 180,
        httponly=True,
        samesite="Lax",
        secure=current_app.config["SESSION_COOKIE_SECURE"],
        path="/",
    )
    return reponse


@main.route("/cookies", methods=["GET", "POST"])
def cookies_view():
    """Enregistre le choix de cookies et renvoie vers la page interne d'origine."""
    choix = request.cookies.get(COOKIE_CHOIX)
    if choix not in CHOIX_COOKIES:
        choix = None

    if request.method == "POST":
        if not csrf_is_valid():
            flash("La page a expiré. Rechargez-la puis enregistrez à nouveau votre choix.", "danger")
            return redirect(url_for("main.cookies_view"))
        nouveau = request.form.get("choix", "").strip()
        if nouveau not in CHOIX_COOKIES:
            flash("Choisissez « essentiels » ou « tous ».", "danger")
            return redirect(url_for("main.cookies_view"))
        destination = _lien_interne(request.form.get("suivant", "")) or url_for("main.cookies_view")
        flash(
            "Seuls les cookies indispensables seront utilisés."
            if nouveau == "essentiels"
            else "Votre accord pour l'ensemble des cookies a été enregistré.",
            "success",
        )
        return _reponse_cookie(nouveau, destination)

    context = {"page": "cookies", "choix": choix, "site": _site()}
    return render_template("pages/main/cookies.html", **context)
