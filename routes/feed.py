
"""Fil d'actualité InkSocial : publications, likes, commentaires, mentions et quota tatoueur."""

import os
import re
import uuid
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.utils import secure_filename

from sqlalchemy import func, or_

from config import db
from decorators import role_required
from models import (
    Comment,
    CommentLike,
    Profile,
    Post,
    PostLike,
    SavedPost,
    SubscriptionPlan,
    User,
    UserSubscription,
)
from utils.notification import create_notification


ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024
MAX_POST_LENGTH = 5_000
MAX_COMMENT_LENGTH = 2_000
MENTION_PATTERN = re.compile(r"(?<![\w.-])@([A-Za-z0-9_.-]{1,50})")
FREE_POST_LIMIT = 2


feed = Blueprint(
    "feed",
    __name__,
    url_prefix="/feed"
)


def get_feed_user():
    """Retourne l'utilisateur authentifié pour les actions du fil."""
    user = db.session.get(User, session["user_id"])

    if user is None:
        abort(401)

    return user


def publication_permission(user):
    """Retourne si un tatoueur peut publier selon son abonnement confirmé."""
    profile = user.profile
    if not profile or not profile.est_tatoueur or not profile.est_verifie:
        return False, "Seuls les tatoueurs vérifiés peuvent publier.", False

    abonnement = UserSubscription.query.join(SubscriptionPlan).filter(
        UserSubscription.user_id == user.id,
        UserSubscription.statut == "actif",
        or_(
            UserSubscription.date_fin.is_(None),
            UserSubscription.date_fin >= datetime.utcnow(),
        ),
    ).order_by(
        UserSubscription.date_debut.desc(),
        UserSubscription.id.desc(),
    ).first()

    if abonnement is None:
        # Inclut les anciennes publications visibles lors du déploiement, puis
        # conserve le total même si le tatoueur supprime ses publications.
        nombre_publications = Post.query.filter_by(user_id=user.id).count()
        publications_utilisees = max(
            profile.publications_gratuites_utilisees or 0,
            nombre_publications,
        )
        if publications_utilisees >= FREE_POST_LIMIT:
            return (
                False,
                "Vous avez atteint la limite de 2 publications gratuites. "
                "Souscrivez à une offre pour continuer à publier.",
                False,
            )
        return True, "", True

    # Toute offre payante autorise un nombre illimité de publications.
    return True, "", False


def can_publish_post(user):
    """Conserve une réponse booléenne pour l'affichage du formulaire."""
    return publication_permission(user)[0]


def save_post_image(image_file):
    """Valide et enregistre une image associée à une publication."""
    if not image_file or not image_file.filename:
        return None

    original_filename = secure_filename(image_file.filename)

    if not original_filename or "." not in original_filename:
        raise ValueError("Le fichier image est invalide.")

    extension = original_filename.rsplit(".", 1)[1].lower()

    if extension not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Formats acceptés : JPG, JPEG, PNG et WEBP.")

    image_file.stream.seek(0, os.SEEK_END)
    file_size = image_file.stream.tell()
    image_file.stream.seek(0)

    if file_size > MAX_IMAGE_SIZE:
        raise ValueError("L'image ne doit pas dépasser 5 Mo.")

    upload_folder = os.path.join(current_app.static_folder, "uploads")
    os.makedirs(upload_folder, exist_ok=True)

    filename = f"{uuid.uuid4().hex}.{extension}"
    image_file.save(os.path.join(upload_folder, filename))

    return filename


def get_post_or_404(post_id):
    post = db.session.get(Post, post_id)

    if post is None:
        abort(404)

    return post


def require_post_owner(post, user):
    if post.user_id != user.id:
        abort(403)


def feed_redirect(**values):
    """Retourne vers le filtre actuellement consulté quand une action est terminée."""
    feed_filter = request.form.get("filter", "all")
    if feed_filter in {"all", "saved"}:
        values["filter"] = feed_filter

    return redirect(url_for("feed.feed_view", **values))


def get_mentioned_users(content, actor_id):
    """Retrouve les comptes cités sous la forme @pseudo, sans doublon."""
    pseudos = {
        match.group(1).casefold()
        for match in MENTION_PATTERN.finditer(content or "")
    }

    if not pseudos:
        return []

    profiles = Profile.query.filter(
        func.lower(Profile.pseudo).in_(pseudos),
        Profile.user_id != actor_id,
    ).all()

    return [profile.user for profile in profiles if profile.user is not None]


def create_mention_notifications(content, actor_id, target_type, target_id):
    """Crée une notification par membre mentionné dans un contenu."""
    label = "une publication" if target_type == "post" else "un commentaire"

    for user in get_mentioned_users(content, actor_id):
        create_notification(
            recipient_id=user.id,
            actor_id=actor_id,
            notification_type="mention",
            content=f"vous a mentionné(e) dans {label}.",
            target_type=target_type,
            target_id=target_id,
        )


@feed.get("/mentions")
@role_required("user", "admin")
def mention_suggestions():
    """Retourne les profils pouvant être insérés après un @ dans le fil."""
    current_user = get_feed_user()
    term = request.args.get("q", "").strip()[:50]

    if not term:
        return jsonify(users=[])

    pattern = f"%{term}%"
    profiles = Profile.query.filter(
        Profile.user_id != current_user.id,
        or_(
            Profile.pseudo.ilike(pattern),
            Profile.name.ilike(pattern),
        ),
    ).order_by(Profile.pseudo.asc()).limit(8).all()

    return jsonify(users=[{
        "id": profile.user_id,
        "pseudo": profile.pseudo,
        "name": profile.name,
        "avatar": (
            url_for("static", filename=f"uploads/{profile.avatar}")
            if profile.avatar and profile.avatar != "default.png"
            else url_for("static", filename="images/default.png")
        ),
    } for profile in profiles])


# ==========================================
# FIL D'ACTUALITÉ
# ==========================================

@feed.route("/", methods=["GET"])
@role_required("user", "admin")
def feed_view():
    """Affiche le fil, les filtres et les formulaires d'édition ouverts."""

    current_user = get_feed_user()
    current_user_id = current_user.id
    feed_filter = request.args.get("filter", "all")
    edit_post_id = request.args.get("edit_post", type=int)
    edit_comment_id = request.args.get("edit_comment", type=int)

    if feed_filter not in {"all", "saved"}:
        feed_filter = "all"

    # Récupérer les publications récentes
    posts_query = Post.query

    if feed_filter == "saved":
        posts_query = posts_query.join(
            SavedPost,
            SavedPost.post_id == Post.id,
        ).filter(SavedPost.user_id == current_user_id)

    maintenant = datetime.utcnow()
    nombre_likes = db.session.query(func.count(PostLike.id)).filter(
        PostLike.post_id == Post.id
    ).correlate(Post).scalar_subquery()
    nombre_commentaires = db.session.query(func.count(Comment.id)).filter(
        Comment.post_id == Post.id
    ).correlate(Post).scalar_subquery()
    priorite_abonnement = db.session.query(
        SubscriptionPlan.priorite_affichage
    ).join(
        UserSubscription,
        UserSubscription.plan_id == SubscriptionPlan.id,
    ).filter(
        UserSubscription.user_id == Post.user_id,
        UserSubscription.statut == "actif",
        UserSubscription.date_debut <= maintenant,
        or_(
            UserSubscription.date_fin.is_(None),
            UserSubscription.date_fin >= maintenant,
        ),
    ).order_by(
        UserSubscription.date_debut.desc(),
        UserSubscription.id.desc(),
    ).limit(1).correlate(Post).scalar_subquery()

    posts = posts_query.order_by(
        func.coalesce(priorite_abonnement, 4).asc(),
        nombre_likes.desc(),
        nombre_commentaires.desc(),
        Post.date_creation.desc(),
        Post.id.desc(),
    ).all()

    if edit_post_id is not None:
        editable_post = db.session.get(Post, edit_post_id)
        if editable_post is None or editable_post.user_id != current_user_id:
            edit_post_id = None

    if edit_comment_id is not None:
        editable_comment = db.session.get(Comment, edit_comment_id)
        if editable_comment is None or editable_comment.user_id != current_user_id:
            edit_comment_id = None

    # Préparer les informations de chaque publication
    publications = []

    for post in posts:

        # Nombre de likes
        nombre_likes = PostLike.query.filter_by(
            post_id=post.id
        ).count()

        commentaires = sorted(
            post.commentaires,
            key=lambda comment: (comment.date_creation, comment.id),
        )
        nombre_commentaires = len(commentaires)

        root_comments = [
            comment for comment in commentaires if comment.parent_id is None
        ]
        comment_replies = {
            comment.id: [] for comment in root_comments
        }
        for comment in commentaires:
            if comment.parent_id in comment_replies:
                comment_replies[comment.parent_id].append(comment)

        # Vérifier si l'utilisateur connecté a aimé
        est_aime = PostLike.query.filter_by(
            user_id=current_user_id,
            post_id=post.id
        ).first() is not None

        # Vérifier si l'utilisateur a enregistré
        est_enregistre = SavedPost.query.filter_by(
            user_id=current_user_id,
            post_id=post.id
        ).first() is not None

        publications.append({
            "post": post,
            "nombre_likes": nombre_likes,
            "nombre_commentaires": nombre_commentaires,
            "est_aime": est_aime,
            "est_enregistre": est_enregistre,
            "root_comments": root_comments,
            "comment_replies": comment_replies,
        })

    comment_ids = [
        comment.id
        for publication in publications
        for comment in publication["post"].commentaires
    ]
    comment_likes = {}
    liked_comment_ids = set()

    if comment_ids:
        comment_likes = dict(
            db.session.query(
                CommentLike.comment_id,
                func.count(CommentLike.id),
            )
            .filter(CommentLike.comment_id.in_(comment_ids))
            .group_by(CommentLike.comment_id)
            .all()
        )
        liked_comment_ids = {
            comment_id
            for (comment_id,) in db.session.query(CommentLike.comment_id)
            .filter(
                CommentLike.user_id == current_user_id,
                CommentLike.comment_id.in_(comment_ids),
            )
            .all()
        }

    context = {
        "page": "feed",
        "current_user": current_user,
        "publications": publications,
        "nombre_publications": len(publications),
        "feed_filter": feed_filter,
        "edit_post_id": edit_post_id,
        "edit_comment_id": edit_comment_id,
        "comment_likes": comment_likes,
        "liked_comment_ids": liked_comment_ids,
        "can_publish_post": can_publish_post(current_user),
    }

    return render_template(
        "pages/users/feed.html",
        **context
    )


@feed.post("/create")
@role_required("user", "admin")
def create_post():
    """Crée une publication si le tatoueur vérifié a encore son quota ou un abonnement."""
    current_user = get_feed_user()

    peut_publier, message, utilise_quota_gratuit = publication_permission(current_user)
    if not peut_publier:
        flash(message, "error")
        return feed_redirect()

    contenu = request.form.get("contenu", "").strip()
    localisation = request.form.get("localisation", "").strip()
    image_file = request.files.get("image")

    if not contenu and not (image_file and image_file.filename):
        flash("Ajoutez un texte ou une image avant de publier.", "warning")
        return feed_redirect()

    if len(contenu) > MAX_POST_LENGTH:
        flash("La publication ne peut pas dépasser 5 000 caractères.", "error")
        return feed_redirect()

    try:
        image = save_post_image(image_file)
    except ValueError as error:
        flash(str(error), "error")
        return feed_redirect()

    post = Post(
        user_id=current_user.id,
        contenu=contenu or None,
        image=image,
        localisation=localisation or None,
    )
    if utilise_quota_gratuit:
        current_user.profile.publications_gratuites_utilisees = max(
            current_user.profile.publications_gratuites_utilisees or 0,
            Post.query.filter_by(user_id=current_user.id).count(),
        ) + 1
    db.session.add(post)
    db.session.flush()
    create_mention_notifications(
        contenu,
        current_user.id,
        "post",
        post.id,
    )
    db.session.commit()

    flash("Publication ajoutée.", "success")
    return feed_redirect()


@feed.post("/like/<int:post_id>")
@role_required("user", "admin")
def toggle_like(post_id):
    """Ajoute ou retire un like et notifie l'auteur lors de l'ajout."""
    current_user = get_feed_user()
    post = get_post_or_404(post_id)

    like = PostLike.query.filter_by(
        user_id=current_user.id,
        post_id=post.id,
    ).first()

    if like is None:
        db.session.add(PostLike(user_id=current_user.id, post_id=post.id))
        notification = create_notification(
            recipient_id=post.user_id,
            actor_id=current_user.id,
            notification_type="like",
            content="a aimé votre publication.",
            target_type="post",
            target_id=post.id,
        )
    else:
        db.session.delete(like)

    db.session.commit()
    return feed_redirect()


@feed.post("/save/<int:post_id>")
@role_required("user", "admin")
def toggle_saved_post(post_id):
    """Enregistre ou retire une publication de la liste personnelle."""
    current_user = get_feed_user()
    post = get_post_or_404(post_id)

    saved_post = SavedPost.query.filter_by(
        user_id=current_user.id,
        post_id=post.id,
    ).first()

    if saved_post is None:
        db.session.add(SavedPost(user_id=current_user.id, post_id=post.id))
    else:
        db.session.delete(saved_post)

    db.session.commit()
    return feed_redirect()


@feed.post("/comment/<int:post_id>")
@role_required("user", "admin")
def create_comment(post_id):
    """Ajoute un commentaire ou une réponse, puis notifie l'auteur et les mentions."""
    current_user = get_feed_user()
    post = get_post_or_404(post_id)

    contenu = request.form.get("contenu", "").strip()
    parent_comment_id = request.form.get("parent_comment_id", type=int)

    if not contenu:
        flash("Le commentaire ne peut pas être vide.", "warning")
    elif len(contenu) > MAX_COMMENT_LENGTH:
        flash("Le commentaire ne peut pas dépasser 2 000 caractères.", "error")
    else:
        parent_comment = None
        reply_to_comment = None
        if parent_comment_id is not None:
            reply_to_comment = db.session.get(Comment, parent_comment_id)
            if reply_to_comment is None or reply_to_comment.post_id != post.id:
                abort(400)

            # Toutes les réponses restent rattachées au commentaire initial.
            parent_comment = reply_to_comment
            if reply_to_comment.parent is not None:
                parent_comment = reply_to_comment.parent

        comment = Comment(
            user_id=current_user.id,
            post_id=post.id,
            contenu=contenu,
            parent_id=parent_comment.id if parent_comment else None,
        )
        db.session.add(comment)
        db.session.flush()

        if reply_to_comment is not None:
            notification = create_notification(
                recipient_id=reply_to_comment.user_id,
                actor_id=current_user.id,
                notification_type="reply",
                content="a répondu à votre commentaire.",
                target_type="comment",
                target_id=comment.id,
            )
        else:
            notification = create_notification(
                recipient_id=post.user_id,
                actor_id=current_user.id,
                notification_type="comment",
                content="a commenté votre publication.",
                target_type="post",
                target_id=post.id,
            )

        create_mention_notifications(
            contenu,
            current_user.id,
            "comment",
            comment.id,
        )

        db.session.commit()

    return feed_redirect()


@feed.post("/comment/<int:comment_id>/like")
@role_required("user", "admin")
def toggle_comment_like(comment_id):
    """Ajoute ou retire un like de commentaire et notifie l'auteur lors de l'ajout."""
    current_user = get_feed_user()
    comment = db.session.get(Comment, comment_id)

    if comment is None:
        abort(404)

    like = CommentLike.query.filter_by(
        user_id=current_user.id,
        comment_id=comment.id,
    ).first()

    if like is None:
        db.session.add(CommentLike(user_id=current_user.id, comment_id=comment.id))
        notification = create_notification(
            recipient_id=comment.user_id,
            actor_id=current_user.id,
            notification_type="like",
            content="a aimé votre commentaire.",
            target_type="comment",
            target_id=comment.id,
        )
    else:
        db.session.delete(like)

    db.session.commit()
    return feed_redirect()


@feed.post("/comment/<int:comment_id>/edit")
@role_required("user", "admin")
def update_comment(comment_id):
    """Modifie le texte d'un commentaire appartenant à l'utilisateur connecté."""
    current_user = get_feed_user()
    comment = db.session.get(Comment, comment_id)

    if comment is None:
        abort(404)
    if comment.user_id != current_user.id:
        abort(403)

    contenu = request.form.get("contenu", "").strip()
    if not contenu:
        flash("Le commentaire ne peut pas être vide.", "warning")
        return feed_redirect(edit_comment=comment.id)
    if len(contenu) > MAX_COMMENT_LENGTH:
        flash("Le commentaire ne peut pas dépasser 2 000 caractères.", "error")
        return feed_redirect(edit_comment=comment.id)

    comment.contenu = contenu
    db.session.commit()
    flash("Commentaire modifié.", "success")
    return feed_redirect()


@feed.post("/post/<int:post_id>/edit")
@role_required("user", "admin")
def update_post(post_id):
    """Met à jour le texte, la localisation ou l'image d'une publication dont on est l'auteur."""
    current_user = get_feed_user()
    post = get_post_or_404(post_id)
    require_post_owner(post, current_user)

    contenu = request.form.get("contenu", "").strip()
    localisation = request.form.get("localisation", "").strip()
    image_file = request.files.get("image")

    if not contenu and not post.image and not (image_file and image_file.filename):
        flash("Une publication doit contenir un texte ou une image.", "warning")
        return feed_redirect(edit_post=post.id)

    if len(contenu) > MAX_POST_LENGTH:
        flash("La publication ne peut pas dépasser 5 000 caractères.", "error")
        return feed_redirect(edit_post=post.id)

    try:
        new_image = save_post_image(image_file)
    except ValueError as error:
        flash(str(error), "error")
        return feed_redirect(edit_post=post.id)

    post.contenu = contenu or None
    post.localisation = localisation or None

    if new_image:
        post.image = new_image

    db.session.commit()
    flash("Publication modifiée.", "success")
    return feed_redirect()


@feed.post("/post/<int:post_id>/delete")
@role_required("user", "admin")
def delete_post(post_id):
    """Supprime une publication de son auteur, sans rendre le quota gratuit."""
    current_user = get_feed_user()
    post = get_post_or_404(post_id)
    require_post_owner(post, current_user)

    db.session.delete(post)
    db.session.commit()

    flash("Publication supprimée.", "success")
    return feed_redirect()


@feed.post("/comment/<int:comment_id>/delete")
@role_required("user", "admin")
def delete_comment(comment_id):
    """Supprime un commentaire appartenant à l'utilisateur connecté."""
    current_user = get_feed_user()
    comment = db.session.get(Comment, comment_id)

    if comment is None:
        abort(404)

    if comment.user_id != current_user.id:
        abort(403)

    db.session.delete(comment)
    db.session.commit()

    flash("Commentaire supprimé.", "success")
    return feed_redirect()
