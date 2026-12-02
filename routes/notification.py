
"""Centre de notifications : liste, lecture, ouverture vers le fil et suppression."""

from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    session,
    request,
    flash,
    jsonify,
)

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import or_

from config import db

from models import (
    User,
    Profile,
    Notification,
    Post,
    Comment
)


notification = Blueprint(
    "notification",
    __name__,
    url_prefix="/notification"
)


LOCAL_TIMEZONE = ZoneInfo("Indian/Antananarivo")


# =========================================================
# OUTILS
# =========================================================

def get_current_user_id():

    return session.get("user_id")


def get_local_date(date):

    if date is None:
        return None

    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)

    return date.astimezone(LOCAL_TIMEZONE)


def get_notification_icon(notification_type):

    icons = {
        "like": "fa-heart",
        "comment": "fa-comment",
        "mention": "fa-at",
        "reply": "fa-reply",
        "follow": "fa-user-plus",
        "message": "fa-envelope",
        "appointment": "fa-calendar-check",
        "system": "fa-bell"
    }

    return icons.get(
        notification_type,
        "fa-bell"
    )


def get_notification_target_post(item):
    """Retourne la publication liée à une notification, si elle existe encore."""
    if item.target_type == "post" and item.target_id is not None:
        return db.session.get(Post, item.target_id)

    if item.target_type == "comment" and item.target_id is not None:
        comment = db.session.get(Comment, item.target_id)
        return comment.post if comment is not None else None

    return None


# =========================================================
# PAGE PRINCIPALE
# =========================================================

@notification.route("/realtime/count", methods=["GET"])
def realtime_notification_count():
    """Compte les notifications non lues pour la mise à jour sans rechargement."""
    user_id = get_current_user_id()
    if not user_id:
        return jsonify(total_unread=0), 401

    total_unread = Notification.query.filter_by(
        recipient_id=user_id,
        is_read=False,
    ).count()
    return jsonify(total_unread=total_unread)


@notification.route("/", methods=["GET"])
def notification_view():
    """Liste les notifications du membre, avec filtre et regroupement par date."""

    user_id = get_current_user_id()

    if not user_id:

        return redirect(
            url_for("auth.login_view")
        )

    now = datetime.now(timezone.utc)

    local_now = now.astimezone(LOCAL_TIMEZONE)

    today = local_now.date()

    yesterday = today - timedelta(days=1)

    week_start = (
        now - timedelta(days=7)
    ).replace(tzinfo=None)

    # -----------------------------------------------------
    # REQUÊTE PRINCIPALE
    # -----------------------------------------------------

    base_query = Notification.query.filter_by(
        recipient_id=user_id
    )

    # -----------------------------------------------------
    # STATISTIQUES
    # -----------------------------------------------------

    total_count = base_query.count()

    unread_count = base_query.filter_by(
        is_read=False
    ).count()

    interaction_count = base_query.filter(
        Notification.type.in_([
            "like",
            "comment",
            "mention",
            "reply",
            "follow"
        ])
    ).count()

    week_count = base_query.filter(
        Notification.created_at >= week_start
    ).count()

    mentions_count = base_query.filter_by(
        type="mention"
    ).count()

    # -----------------------------------------------------
    # FILTRES
    # -----------------------------------------------------

    active_filter = request.args.get(
        "filter",
        "all"
    )

    if active_filter not in [
        "all",
        "unread",
        "mentions"
    ]:

        active_filter = "all"

    search_query = request.args.get(
        "q",
        ""
    ).strip()

    notifications_query = base_query

    if active_filter == "unread":

        notifications_query = (
            notifications_query.filter_by(
                is_read=False
            )
        )

    elif active_filter == "mentions":

        notifications_query = (
            notifications_query.filter_by(
                type="mention"
            )
        )

    # -----------------------------------------------------
    # RECHERCHE
    # -----------------------------------------------------

    if search_query:

        pattern = f"%{search_query}%"

        notifications_query = (
            notifications_query
            .outerjoin(
                User,
                Notification.actor_id == User.id
            )
            .outerjoin(
                Profile,
                Profile.user_id == User.id
            )
            .filter(
                or_(
                    Notification.content.ilike(pattern),
                    Profile.name.ilike(pattern),
                    Profile.pseudo.ilike(pattern)
                )
            )
        )

    # -----------------------------------------------------
    # RÉCUPÉRATION
    # -----------------------------------------------------

    notifications = (
        notifications_query
        .order_by(
            Notification.created_at.desc(),
            Notification.id.desc()
        )
        .all()
    )

    # -----------------------------------------------------
    # GROUPEMENT PAR DATE
    # -----------------------------------------------------

    today_notifications = []

    yesterday_notifications = []

    older_notifications = []

    notification_dates = {}

    for item in notifications:

        local_date = get_local_date(
            item.created_at
        )

        notification_dates[item.id] = local_date

        if local_date.date() == today:

            today_notifications.append(item)

        elif local_date.date() == yesterday:

            yesterday_notifications.append(item)

        else:

            older_notifications.append(item)

    # -----------------------------------------------------
    # RÉCUPÉRATION DES PUBLICATIONS
    # -----------------------------------------------------

    notification_posts = {}

    post_ids = [
        item.target_id
        for item in notifications
        if item.target_type == "post"
        and item.target_id is not None
    ]

    if post_ids:

        posts = Post.query.filter(
            Post.id.in_(post_ids)
        ).all()

        notification_posts.update({
            post.id: post
            for post in posts
        })

    # -----------------------------------------------------
    # RÉCUPÉRATION DES COMMENTAIRES
    # -----------------------------------------------------

    comment_ids = [
        item.target_id
        for item in notifications
        if item.target_type == "comment"
        and item.target_id is not None
    ]

    if comment_ids:

        comments = Comment.query.filter(
            Comment.id.in_(comment_ids)
        ).all()

        for comment in comments:

            notification_posts[
                comment.id
            ] = comment.post

    # -----------------------------------------------------
    # CONTEXT
    # -----------------------------------------------------

    context = {

        "page": "notification",

        "notifications": notifications,

        "today_notifications": today_notifications,

        "yesterday_notifications": yesterday_notifications,

        "older_notifications": older_notifications,

        "notification_dates": notification_dates,

        "notification_posts": notification_posts,

        "get_notification_icon": get_notification_icon,

        "total_count": total_count,

        "unread_count": unread_count,

        "interaction_count": interaction_count,

        "week_count": week_count,

        "mentions_count": mentions_count,

        "active_filter": active_filter,

        "search_query": search_query,

    }

    return render_template(
        "pages/users/notification.html",
        **context
    )


# =========================================================
# MARQUER UNE NOTIFICATION COMME LUE
# =========================================================

@notification.route(
    "/open/<int:notification_id>",
    methods=["GET"]
)
def open_notification(notification_id):
    """Ouvre la publication concernée et marque la notification comme lue."""
    user_id = get_current_user_id()

    if not user_id:
        return redirect(url_for("auth.login_view"))

    item = Notification.query.filter_by(
        id=notification_id,
        recipient_id=user_id
    ).first_or_404()

    post = get_notification_target_post(item)
    item.mark_as_read()
    db.session.commit()

    if post is not None:
        return redirect(
            url_for(
                "feed.feed_view",
                _anchor=f"publication-{post.id}",
            )
        )

    return redirect(url_for("notification.notification_view"))

@notification.route(
    "/mark-read/<int:notification_id>",
    methods=["POST"]
)
def mark_notification_read(notification_id):
    """Marque une notification du destinataire comme lue."""

    user_id = get_current_user_id()

    if not user_id:
        return redirect(url_for("auth.login_view"))

    item = Notification.query.filter_by(
        id=notification_id,
        recipient_id=user_id
    ).first_or_404()

    item.mark_as_read()

    db.session.commit()

    return redirect(
        request.referrer
        or url_for("notification.notification_view")
    )


# =========================================================
# TOUT MARQUER COMME LU
# =========================================================

@notification.route(
    "/mark-all-read",
    methods=["POST"]
)
def mark_all_read():
    """Marque toutes les notifications non lues du membre comme lues."""

    user_id = get_current_user_id()

    if not user_id:

        return redirect(
            url_for("auth.login_view")
        )

    unread_notifications = Notification.query.filter_by(
        recipient_id=user_id,
        is_read=False
    ).all()

    for item in unread_notifications:

        item.mark_as_read()

    db.session.commit()

    return redirect(
        url_for("notification.notification_view")
    )


# =========================================================
# SUPPRIMER UNE NOTIFICATION
# =========================================================

@notification.route(
    "/delete/<int:notification_id>",
    methods=["POST"]
)
def delete_notification(notification_id):
    """Supprime une notification appartenant au membre connecté."""

    user_id = get_current_user_id()

    if not user_id:

        return redirect(
            url_for("auth.login_view")
        )

    item = Notification.query.filter_by(
        id=notification_id,
        recipient_id=user_id
    ).first_or_404()

    db.session.delete(item)

    db.session.commit()

    return redirect(
        url_for("notification.notification_view")
    )
