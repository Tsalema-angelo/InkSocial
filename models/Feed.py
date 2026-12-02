
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from config import db


LOCAL_TIMEZONE = ZoneInfo("Indian/Antananarivo")


def date_utc():
    """Enregistre les dates du feed en UTC pour un affichage local fiable."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_local_time(date):
    """Convertit une date UTC (stockée sans fuseau) en heure de Madagascar."""
    if date is None:
        return None

    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)

    return date.astimezone(LOCAL_TIMEZONE)



# PUBLICATION


class Post(db.Model):
    """Publication du fil : texte, image et localisation."""

    __tablename__ = "posts"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    contenu = db.Column(db.Text, nullable=True)

    image = db.Column(db.String(255), nullable=True)

    localisation = db.Column(db.String(150), nullable=True)

    date_creation = db.Column(
        db.DateTime,
        default=date_utc,
        nullable=False
    )

    date_modification = db.Column(
        db.DateTime,
        default=date_utc,
        onupdate=date_utc
    )

    # Relations
    user = db.relationship("User")

    commentaires = db.relationship(
        "Comment",
        back_populates="post",
        cascade="all, delete-orphan"
    )

    likes = db.relationship(
        "PostLike",
        back_populates="post",
        cascade="all, delete-orphan"
    )

    sauvegardes = db.relationship(
        "SavedPost",
        back_populates="post",
        cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<Post {self.id}>"

    @property
    def date_locale(self):
        return to_local_time(self.date_creation)



# J'AIME


class PostLike(db.Model):
    """Like unique d'un membre sur une publication."""

    __tablename__ = "post_likes"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    post_id = db.Column(
        db.Integer,
        db.ForeignKey("posts.id"),
        nullable=False
    )

    date_creation = db.Column(
        db.DateTime,
        default=date_utc,
        nullable=False
    )

    user = db.relationship("User")

    post = db.relationship(
        "Post",
        back_populates="likes"
    )

    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "post_id",
            name="unique_post_like"
        ),
    )

    def __repr__(self):
        return f"<PostLike {self.id}>"



# COMMENTAIRE


class Comment(db.Model):
    """Commentaire ou réponse rattachée à une publication."""

    __tablename__ = "comments"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    post_id = db.Column(
        db.Integer,
        db.ForeignKey("posts.id"),
        nullable=False
    )

    parent_id = db.Column(
        db.Integer,
        db.ForeignKey("comments.id"),
        nullable=True
    )

    contenu = db.Column(db.Text, nullable=False)

    date_creation = db.Column(
        db.DateTime,
        default=date_utc,
        nullable=False
    )

    date_modification = db.Column(
        db.DateTime,
        default=date_utc,
        onupdate=date_utc
    )

    user = db.relationship("User")

    post = db.relationship(
        "Post",
        back_populates="commentaires"
    )

    parent = db.relationship(
        "Comment",
        remote_side=[id],
        back_populates="replies"
    )

    replies = db.relationship(
        "Comment",
        back_populates="parent",
        cascade="all, delete-orphan"
    )

    likes = db.relationship(
        "CommentLike",
        back_populates="comment",
        cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<Comment {self.id}>"

    @property
    def date_locale(self):
        return to_local_time(self.date_creation)


class CommentLike(db.Model):
    """Like unique d'un membre sur un commentaire."""

    __tablename__ = "comment_likes"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    comment_id = db.Column(
        db.Integer,
        db.ForeignKey("comments.id"),
        nullable=False
    )

    date_creation = db.Column(
        db.DateTime,
        default=date_utc,
        nullable=False
    )

    user = db.relationship("User")

    comment = db.relationship(
        "Comment",
        back_populates="likes"
    )

    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "comment_id",
            name="unique_comment_like"
        ),
    )

    def __repr__(self):
        return f"<CommentLike {self.id}>"



# PUBLICATION ENREGISTREE


class SavedPost(db.Model):
    """Publication enregistrée dans la liste personnelle d'un membre."""

    __tablename__ = "saved_posts"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    post_id = db.Column(
        db.Integer,
        db.ForeignKey("posts.id"),
        nullable=False
    )

    date_creation = db.Column(
        db.DateTime,
        default=date_utc,
        nullable=False
    )

    user = db.relationship("User")

    post = db.relationship(
        "Post",
        back_populates="sauvegardes"
    )

    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "post_id",
            name="unique_saved_post"
        ),
    )

    def __repr__(self):
        return f"<SavedPost {self.id}>"
