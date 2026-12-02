"""Migration unique MySQL -> SQLite3 pour InkSocial.

Le script :

1. lit la base MySQL **uniquement en lecture** (aucune écriture, aucune
   suppression) ;
2. crée le schéma SQLite à partir des modèles SQLAlchemy actuels ;
3. copie toutes les lignes en conservant les identifiants, les dates, les
   montants et les relations ;
4. conserve la revision Alembic pour éviter de rejouer les migrations ;
5. vérifie les comptes, les clés primaires et l'intégrité des clés étrangères.

La base MySQL doit avoir été sauvegardée séparément avec mysqldump avant
l'exécution (voir le rapport de migration). PyMySQL est nécessaire uniquement
pour cet outil ponctuel : ``pip install -r requirements-migration.txt``.

Usage::

    python migrate_mysql_to_sqlite.py
    python migrate_mysql_to_sqlite.py --verify-only
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

import pymysql
from sqlalchemy import text

from app import create_app
from config import DATABASE_URI, db


MYSQL_SETTINGS = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", ""),
    "database": os.environ.get("DB_NAME", "inksocial"),
    "charset": "utf8mb4",
    "cursorclass": pymysql.cursors.DictCursor,
}

# Ordre de insertion : les tables référencées avant les tables qui les
# référencent, afin de respecter PRAGMA foreign_keys=ON pendant la copie.
TABLE_ORDER = [
    "user",
    "profile",
    "subscription_plans",
    "user_subscriptions",
    "subscription_payments",
    "posts",
    "comments",
    "post_likes",
    "comment_likes",
    "saved_posts",
    "conversations",
    "messages",
    "notifications",
    "signalements",
    "contact_messages",
    "verification_tatoueur",
    "searches",
    "settings_admin",
    "auth_tokens",
    "auth_rate_limits",
]

# Colonnes MySQL stockées en JSON et devant être converties en objets Python
# pour le type db.JSON de SQLAlchemy.
JSON_COLUMNS = {("verification_tatoueur", "portfolio")}


def sqlite_target_path() -> Path:
    """Résout le chemin réel du fichier SQLite de l'application."""
    application = create_app()
    with application.app_context():
        return Path(db.engine.url.database)


def read_mysql():
    """Lit toutes les tables MySQL sans jamais modifier la source."""
    connection = pymysql.connect(**MYSQL_SETTINGS)
    data = {}
    try:
        with connection.cursor() as cursor:
            # Garde-fou : la session entière est en lecture seule.
            cursor.execute("SET TRANSACTION READ ONLY")

            cursor.execute("SELECT version_num FROM alembic_version")
            revisions = [row["version_num"] for row in cursor.fetchall()]
            data["_alembic_revisions"] = revisions

            for table in TABLE_ORDER:
                cursor.execute("SELECT * FROM `" + table + "`")
                data[table] = cursor.fetchall()
    finally:
        connection.close()
    return data


def prepare_row(table, row, sqlalchemy_table):
    """Adapte une ligne MySQL aux types attendus par le modèle SQLAlchemy."""
    prepared = {}
    for column_name, value in row.items():
        if column_name not in sqlalchemy_table.columns:
            raise ValueError(f"Colonne MySQL inattendue : {table}.{column_name}")
        if (table, column_name) in JSON_COLUMNS and isinstance(value, str):
            value = json.loads(value) if value else None
        prepared[column_name] = value
    return prepared


def create_sqlite_schema(application):
    """Crée toutes les tables du schéma courant et la table Alembic."""
    with application.app_context():
        db.create_all()
        db.session.execute(
            text(
                "CREATE TABLE IF NOT EXISTS alembic_version ("
                "version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            )
        )
        db.session.commit()


def copy_data(application, data):
    """Insère les données en conservant les identifiants primaires."""
    with application.app_context():
        for table_name in TABLE_ORDER:
            sqlalchemy_table = db.metadata.tables[table_name]
            rows = data[table_name]
            if not rows:
                continue
            prepared = [prepare_row(table_name, row, sqlalchemy_table) for row in rows]
            db.session.execute(sqlalchemy_table.insert(), prepared)
            print(f"  {table_name:30s} {len(prepared):>5} lignes copiées")

        revisions = data["_alembic_revisions"]
        if len(revisions) != 1:
            raise ValueError(f"Revision Alembic MySQL inattendue : {revisions}")
        db.session.execute(
            text("INSERT INTO alembic_version (version_num) VALUES (:revision)"),
            {"revision": revisions[0]},
        )
        db.session.commit()
        return revisions[0]


def verify(application, data):
    """Contrôle que la copie est complète et cohérente."""
    problems = []
    with application.app_context():
        with db.engine.connect() as connection:
            for table_name in TABLE_ORDER:
                expected = len(data[table_name])
                actual = connection.exec_driver_sql(
                    "SELECT COUNT(*) FROM `" + table_name + "`"
                ).scalar()
                if expected != actual:
                    problems.append(
                        f"{table_name}: {expected} lignes attendues, {actual} trouvées"
                    )

                sqlalchemy_table = db.metadata.tables[table_name]
                primary_keys = [
                    column.name for column in sqlalchemy_table.primary_key.columns
                ]
                for key in primary_keys:
                    source_ids = {row[key] for row in data[table_name]}
                    target_ids = {
                        row[0]
                        for row in connection.exec_driver_sql(
                            "SELECT `" + key + "` FROM `" + table_name + "`"
                        ).fetchall()
                    }
                    if source_ids != target_ids:
                        problems.append(
                            f"{table_name}.{key}: identifiants différents"
                        )

            foreign_key_errors = connection.exec_driver_sql(
                "PRAGMA foreign_key_check"
            ).fetchall()
            if foreign_key_errors:
                problems.append(
                    f"clés étrangères invalides : {foreign_key_errors[:5]}"
                )

            integrity = connection.exec_driver_sql("PRAGMA integrity_check").scalar()
            if integrity != "ok":
                problems.append(f"intégrité SQLite : {integrity}")

            stamped = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar()
            if stamped != data["_alembic_revisions"][0]:
                problems.append(f"revision Alembic : {stamped}")

    if problems:
        raise RuntimeError("Vérification échouée :\n- " + "\n- ".join(problems))
    print("Vérification OK : lignes, identifiants, clés étrangères et revision Alembic.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="vérifie une migration déjà effectuée sans rien écrire",
    )
    arguments = parser.parse_args()

    target = sqlite_target_path()
    print("Base SQLite cible :", target)

    if arguments.verify_only:
        data = read_mysql()
        application = create_app()
        verify(application, data)
        return

    if target.exists() and target.stat().st_size > 0:
        backup = target.with_name(
            target.name + ".bak-" + datetime.now().strftime("%Y%m%d_%H%M%S")
        )
        shutil.copy2(target, backup)
        print("Base SQLite existante sauvegardée :", backup)
        target.unlink()

    target.parent.mkdir(parents=True, exist_ok=True)
    data = read_mysql()
    print(f"Lecture MySQL OK : {sum(len(v) for k, v in data.items() if not k.startswith('_'))} lignes.")

    application = create_app()
    create_sqlite_schema(application)
    print("Schéma SQLite créé depuis les modèles.")
    revision = copy_data(application, data)
    print("Revision Alembic conservée :", revision)
    verify(application, data)


if __name__ == "__main__":
    main()
