# InkSocial — Documentation des grandes fonctionnalités

Ce document explique le rôle des principaux modules du projet InkSocial : ce que fait chaque fonctionnalité, où elle se trouve dans le code et quelles règles métier elle applique.


## 1. Présentation générale

InkSocial est une application Flask de mise en relation entre clients et tatoueurs. Elle permet :

- de créer un compte et de confirmer son adresse e-mail ;
- de publier et découvrir des créations ;
- de rechercher des tatoueurs **et des clients** ;
- de discuter en privé, y compris **client ↔ client** ;
- de suivre les tatoueurs vérifiés et d’envoyer une demande de vérification ;
- de gérer des abonnements et des paiements validés manuellement ;
- d’administrer les comptes, publications, signalements et réglages du site.

La persistance utilise exclusivement **SQLite** (`instance/inksocial.db`) via Flask-SQLAlchemy. Les évolutions de schéma sont gérées par **Flask-Migrate / Alembic**.

---

## 2. Démarrage et configuration

### `app.py`

Point d’entrée de l’application.

- `create_app(config_object=Config)` construit l’application Flask.
- Initialise :
  - `db` (SQLAlchemy),
  - `mail` (Flask-Mail),
  - `socketio` (Flask-SocketIO),
  - `migrate` (Flask-Migrate).
- Enregistre les 18 blueprints.
- Injecte dans tous les templates :
  - l’utilisateur connecté,
  - les compteurs de messages et notifications non lus,
  - les compteurs administrateur,
  - les coordonnées du footer,
  - le helper `csrf_token()`.
- Vérifie à chaque requête que la session est encore valide :
  - le compte existe toujours ;
  - il est actif ;
  - `auth_version` correspond à `token_version`.

### `config.py`

Contient la configuration globale.

- Base de données : `sqlite:///inksocial.db`.
- PRAGMAs activés sur chaque connexion SQLite :
  - `foreign_keys = ON`,
  - `busy_timeout = 5000`.
- Chargement du fichier `.env` pour les secrets :
  - `SECRET_KEY`,
  - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`,
  - `MAIL_SUPPRESS_SEND`.
- Cookies de session :
  - `HTTPONLY`,
  - `SameSite=Lax`,
  - durée de 14 jours.
- Délais de sécurité :
  - confirmation e-mail : 24 h ;
  - réinitialisation du mot de passe : 30 min ;
  - verrouillage après plusieurs échecs de connexion.

---

## 3. Architecture par blueprints

| Blueprint | Préfixe | Rôle principal |
|---|---|---|
| `main` | `/` | Accueil, contact, FAQ, guide, pages légales, cookies |
| `auth` | `/auth` | Inscription, confirmation e-mail, connexion, mot de passe oublié |
| `profil` | `/profil` | Profil personnel et public, modification du profil |
| `feed` | `/feed` | Fil social, publications, likes, commentaires, mentions |
| `search` | `/search` | Recherche de tatoueurs et de clients |
| `message` | `/message` | Messagerie privée et recherche de nouveaux contacts |
| `notification` | `/notification` | Centre de notifications |
| `verification` | `/verification` | Dossier de vérification tatoueur |
| `abonement` | `/abonement` | Offres d’abonnement et souscriptions |
| `paiement` | `/paiement` | Validation administrative des paiements |
| `admin` | `/admin` | Tableau de bord, contact, transfert du rôle admin |
| `utilisateur` | `/utilisateur` | Gestion administrative des comptes |
| `tatoueur` | `/tatoueur` | Annuaire administratif des tatoueurs vérifiés |
| `publication` | `/publication` | Modération des publications |
| `signal` | `/signal` | Signalements et traitement |
| `setting` | `/setting` | Paramètres du compte |
| `settings_admin` | `/settings_admin` | Réglages globaux du site |
| `presence` | `/presence` | Présence en ligne (heartbeat) |

Tous les blueprints sont ré-exportés dans `routes/__init__.py` puis enregistrés dans `app.py`.

---

## 4. Modèle de données

Les modèles sont définis dans `models/` et ré-exportés par `models/__init__.py`.

| Modèle | Table | Rôle |
|---|---|---|
| `User` | `user` | Compte, rôle, mot de passe, e-mail vérifié, présence |
| `Profile` | `profile` | Identité publique, adresse, spécialités, années d’expérience, statut tatoueur |
| `AuthToken` | `auth_tokens` | Jetons hachés pour confirmation et reset |
| `AuthRateLimit` | `auth_rate_limits` | Limitation des tentatives par IP et e-mail |
| `Post` | `post` | Publication avec image, texte et localisation |
| `PostLike`, `Comment`, `CommentLike`, `SavedPost` | — | Interactions du fil |
| `Conversation`, `Message` | — | Messagerie privée |
| `Notification` | `notifications` | Notifications sociales et système |
| `VerificationTatoueur` | — | Dossier de vérification et documents |
| `SubscriptionPlan`, `UserSubscription`, `SubscriptionPayment` | — | Abonnements et paiements |
| `Signalement` | — | Signalements de contenu |
| `SettingsAdmin` | `settings_admin` | Réglages globaux du site |
| `ContactMessage` | — | Messages envoyés depuis le formulaire de contact |
| `Search` | — | Historique de recherche (non utilisé par les routes actuelles) |

### Règles importantes

- Le rôle `admin` est porté par `User.role`.
- Le statut tatoueur est porté par `Profile.est_tatoueur` et `Profile.est_verifie`.
- `User.effective_role` synthétise l’affichage : `admin` > tatoueur vérifié > client.
- `publications_gratuites_utilisees` ne diminue jamais, même si une publication est supprimée.
- Les dates sont stockées en UTC puis affichées en `Indian/Antananarivo` via les propriétés `date_locale`.

---

## 5. Comptes et authentification

### Fichier : `routes/auth.py`

Gère :

- `/auth/inscription`
- `/auth/verifier-email/<token>`
- `/auth/renvoyer-confirmation`
- `/auth/connexion`
- `/auth/mot-de-passe-oublie`
- `/auth/reinitialiser-mot-de-passe/<token>`
- `/auth/deconnexion`

Règles :

- Les jetons sont aléatoires, **hachés en base**, à usage unique et expirables.
- L’e-mail est normalisé et validé avec `email-validator`.
- Le mot de passe doit contenir :
  - 12 à 128 caractères,
  - une minuscule,
  - une majuscule,
  - un chiffre,
  - un caractère spécial.
- La connexion exige un compte actif et un e-mail confirmé.
- La session stocke `user_id` et `auth_version`.
- La réinitialisation du mot de passe incrémente `token_version`, ce qui invalide les autres sessions.
- Les réponses de confirmation et de reset restent neutres pour ne pas révéler l’existence d’un compte.

### Fichier : `services/email_service.py`

- Rend les modèles `templates/emails/*.html` et `*.txt`.
- Envoie via Flask-Mail.
- Si les identifiants SMTP sont absents, journalise une erreur claire et n’envoie rien.
- Retourne `True` ou `False` selon le résultat.

### Fichier : `utils/security.py`

Fournit :

- `normalize_and_validate_email()` ;
- `password_errors()` ;
- `csrf_token()` ;
- `csrf_is_valid()` avec comparaison constante `hmac.compare_digest`.

---

## 6. Profils

### Fichier : `routes/profil.py`

Endpoints :

- `/profil/` : profil de l’utilisateur connecté ;
- `/profil/utilisateur/<id>` : profil public ;
- `/profil/modifier` : création/mise à jour du profil.

Champs gérés :

- nom, pseudo, localisation, adresse ;
- profession, spécialités, biographie ;
- **années d’expérience** (0 à 60) ;
- avatar et couverture ;
- informations de l’abonnement actif.

Règles :

- Le pseudo est unique, insensible à la casse, et autorise seulement lettres, chiffres, `_`, `-`, `.`.
- Les images acceptées sont JPG, JPEG, PNG et WEBP, jusqu’à 5 Mo.
- Un profil est créé automatiquement s’il n’existe pas encore.
- Le profil public renvoie 404 si le membre ou son profil n’existe pas.

### Adresses et cartes

Un composant commun `templates/components/location.html` génère un lien Google Maps avec l’adresse et la ville.

Les localisations cliquables se trouvent sur :

- l’accueil ;
- les résultats de recherche ;
- le profil personnel et public ;
- la page de contact ;
- l’administration des vérifications.

---

## 7. Fil social, publications et interactions

### Fichier : `routes/feed.py`

Endpoints principaux :

- `/feed/` : fil ;
- `/feed/create` : publication ;
- `/feed/like/<id>` ;
- `/feed/save/<id>` ;
- `/feed/comment/<id>` ;
- `/feed/comment/<id>/like` ;
- modification et suppression des publications/commentaires.

Règles :

- Seuls les tatoueurs vérifiés peuvent publier.
- Deux publications gratuites sont autorisées ; un abonnement actif donne un nombre illimité.
- Le quota gratuit n’est pas restitué après suppression d’une publication.
- Le tri du fil prend en compte la priorité de l’abonnement, les likes, les commentaires et la date.
- Les mentions `@pseudo` génèrent des notifications.
- Texte d’une publication : 5 000 caractères maximum.
- Texte d’un commentaire : 2 000 caractères maximum.
- Seul l’auteur peut modifier ou supprimer son contenu.

### Fichier : `routes/publication.py`

Page de modération des publications. Le modèle `Post` ne possède pas de statut de modération : les filtres `pending` et `hidden` renvoient donc une liste vide.

---

## 8. Recherche et messagerie

### Fichier : `routes/search.py`

Recherche publique des profils.

- Recherche les membres actifs.
- Filtre `type=tatoueur|client`.
- Recherche sur : nom, pseudo, profession, spécialités, localisation, biographie.
- Chaque résultat propose :
  - le profil public ;
  - un bouton **Message** vers `/message/nouveau/<user_id>`.

### Fichier : `routes/message.py`

Messagerie privée entre deux membres, sans restriction de statut : **client ↔ client** est autorisé.

Endpoints :

- `/message/` : boîte de réception ;
- `/message/nouveau/<user_id>` : ouverture ou création d’une conversation ;
- `/message/conversation/<id>` : lecture et envoi ;
- `/message/supprimer/<id>` : masquage unilatéral ;
- `/message/modifier/<message_id>` ;
- `/message/supprimer-message/<message_id>` ;
- endpoints JSON pour le polling temps réel.

Règles :

- Une conversation est toujours stockée avec les identifiants triés `min/max`.
- Seuls les deux participants y ont accès.
- Supprimer une conversation la masque uniquement pour le membre courant.
- Un nouveau message réaffiche automatiquement la conversation chez le destinataire.
- Les messages peuvent contenir du texte (1 à 5 000 caractères) ou une image.
- La modification/suppression ne concerne que le dernier message envoyé par soi-même.
- La recherche de la boîte de réception trouve aussi de **nouveaux contacts** afin de démarrer une discussion.

---

## 9. Notifications et présence

### Fichier : `routes/notification.py`

- Centre de notifications avec filtres : toutes, non lues, mentions.
- Marquage individuel ou global comme lu.
- Suppression.
- Regroupement par jour et heure locale.
- Types : `like`, `comment`, `reply`, `mention`, `message`, `follow`, `appointment`, `system`.
- Aucune notification n’est créée lorsqu’un membre agit sur son propre contenu.

### Fichier : `routes/presence.py`

- `/presence/heartbeat` met à jour `last_seen`.
- `/presence/status` renvoie l’état en ligne de plusieurs utilisateurs.
- La présence est considérée active pendant 3 minutes après le dernier heartbeat.

### Fichier : `realtime.py`

Infrastructure Socket.IO :

- connexion refusée sans session valide ;
- salons par utilisateur et par conversation ;
- événement `send_message` ;
- émission de `message_created` et `inbox_updated` ;
- compteurs de messages non lus recalculés après chaque envoi.

Un repli HTTP par polling existe pour les environnements où Socket.IO n’est pas disponible.

---

## 10. Vérification des tatoueurs

### Fichier : `routes/verification.py`

Parcours membre :

- `/verification/demande` : dépôt du dossier ;
- `/verification/statut` : suivi.

Parcours admin :

- `/verification/admin` : liste ;
- `/verification/admin/<id>/decision` : acceptation ou refus ;
- modification et suppression des dossiers.

Règles :

- Un profil est obligatoire avant le dépôt.
- Un tatoueur déjà vérifié ou ayant une demande en attente ne peut pas redéposer.
- Le dossier exige :
  - 2 photos d’identité,
  - au moins 5 photos de portfolio,
  - un certificat PDF ou image,
  - des déclarations hygiène/matériel/aiguilles.
- Les documents sont enregistrés dans `instance/documents_verification` avec des noms UUID.
- Une décision acceptée passe `est_tatoueur` et `est_verifie` à `True`.
- Un refus exige un motif.

---

## 11. Abonnements et paiements

### Fichier : `routes/abonement.py`

- Catalogue des offres pour les tatoueurs.
- Administration des offres pour l’admin.
- Niveaux possibles : `standard`, `important`, `premium`.
- Priorité d’affichage associée.
- Chaque offre définit : prix, durée, numéros MVola / Orange Money / Airtel Money.
- Un seul paiement en attente par utilisateur.
- Le justificatif de paiement est une image.

### Fichier : `routes/paiement.py`

- Validation manuelle des transactions par l’admin.
- Statuts : `attente`, `confirme`, `echec`.
- Un refus exige une observation.
- La confirmation active la souscription et expire les anciennes.
- Une conversation admin ↔ tatoueur est créée ou réutilisée pour informer le membre de la décision.
- Les abonnements peuvent être désactivés puis réactivés, sauf si la date de fin est dépassée.

---

## 12. Administration

### `routes/admin.py`

- Tableau de bord avec statistiques.
- Messagerie de contact : réponse et suppression.
- Transfert du rôle admin vers un autre compte.
- Le transfert exige le mot de passe de l’admin actuel et vérifie qu’il n’existe qu’un seul admin.

### `routes/utilisateur.py`

- Liste et filtrage des comptes.
- Modification et suppression.
- Un compte admin ne peut pas être supprimé depuis cette page.
- `supprimer_dependances_utilisateur()` nettoie explicitement les dépendances :
  - jetons,
  - abonnements et paiements,
  - notifications,
  - signalements,
  - likes, commentaires, publications,
  - conversations.
- Les références historiques sont soit supprimées, soit anonymisées.

### `routes/tatoueur.py`

- Annuaire des tatoueurs vérifiés.
- Modification et suppression des profils vérifiés.

### `routes/signal.py`

- Création de signalements par les membres.
- Types : `publication` ou `profil`.
- Impossible de signaler son propre contenu ou de créer un doublon en attente.
- Traitement admin avec statut `en_attente`, `en_cours` ou `traite`.

### `routes/settings_admin.py`

- Singleton `SettingsAdmin(id=1)`.
- Nom du site, e-mail, description.
- Options : inscription ouverte, approbation requise, notifications e-mail.

---

## 13. Pages publiques et compte

### `routes/main.py`

- Accueil avec tatoueurs vérifiés, publications récentes et compteurs.
- Contact avec formulaire sécurisé.
- FAQ, guide, conseils, blog.
- Pages légales : mentions légales, CGU, confidentialité.
- Gestion du consentement aux cookies via le cookie `inksocial_cookies`.

### `routes/setting.py`

- Modification du pseudo, e-mail et téléphone.
- Changement de mot de passe.
- Suppression du compte avec confirmation littérale `SUPPRIMER` et mot de passe.

---

## 14. Contrôle d’accès et sécurité transverse

### `decorators/decorators.py`

- `get_session_user()` relit l’utilisateur en base.
- `guest_required` redirige un membre connecté vers l’accueil.
- `role_required(*roles)` applique le contrôle de rôle.

### Règles globales

- Session invalidée automatiquement si le compte est supprimé, désactivé ou si `auth_version` ne correspond plus.
- CSRF vérifié explicitement dans les formulaires sensibles.
- Rôle relu à chaque requête, donc un changement de rôle prend effet immédiatement.
- Fichiers uploadés :
  - JPG, JPEG, PNG, WEBP ;
  - 5 Mo maximum ;
  - noms générés avec UUID.
- Les documents de vérification sont privés et servis uniquement à l’admin.

---

## 15. Migration SQLite

### `migrate_mysql_to_sqlite.py`

Outil ponctuel de migration MySQL → SQLite.

- Lit la source MySQL en transaction **read-only**.
- Crée le schéma SQLite depuis les modèles.
- Copie les lignes en conservant les identifiants.
- Vérifie :
  - les comptages,
  - les clés primaires,
  - `PRAGMA foreign_key_check`,
  - `PRAGMA integrity_check`,
  - la révision Alembic.
- Sauvegarde la base SQLite existante avant remplacement.
- PyMySQL est isolé dans `requirements-migration.txt`.

La sauvegarde MySQL conservée dans le projet est :

```text
backups/inksocial_mysql_20261117_063500.sql
```

---

## 16. Tests

### `tests/test_auth.py`

Sécurité des comptes : validation, confirmation, reset, rate limiting, suppression et footer.

### `tests/test_footer_pages.py`

Pages publiques, formulaire de contact, cookies, transfert admin et cohérence du footer.

### `tests/test_sqlite_features.py`

Couverture fonctionnelle SQLite :

- PRAGMAs et contraintes ;
- inscription, connexion, profil ;
- publications, likes, commentaires ;
- abonnements et paiements ;
- messagerie HTTP et Socket.IO ;
- notifications ;
- vérification tatoueur ;
- administration ;
- recherche clients, années d’expérience, liens Maps et discussion client ↔ client.

Commande :

```powershell
.\venv\Scripts\python.exe -m pytest -q
```

Dernier résultat observé : **29 passed**.

---

## 17. Fonctionnalités ajoutées récemment

### Recherche des clients

`routes/search.py` ne limite plus les résultats aux tatoueurs. Un filtre permet de choisir :

- `Tous`,
- `Tatoueurs`,
- `Clients`.

### Discussion client ↔ client

La route `/message/nouveau/<user_id>` accepte tout membre autre que soi-même. La messagerie permet de rechercher un membre et d’ouvrir une nouvelle conversation.

### Années d’expérience

- Champ ajouté dans `/profil/modifier`.
- Validation entre 0 et 60.
- Stockage dans `Profile.annees_experience`.
- Affichage sur le profil personnel et public.

### Adresses sur la carte

Toutes les localisations publiques ouvrent Google Maps avec l’adresse du tatoueur. Le composant commun est `templates/components/location.html`.

### Animations et effets de défilement

- `static/js/animations.js` gère les apparitions au scroll, la barre de progression, le bouton « remonter en haut » et le défilement doux des ancres.
- `static/scss/animations/_animations.scss` contient les transitions et les animations.
- Les styles sont compilés dans `static/css/style.css`.
- Le script est chargé dans `templates/layouts/base.html` et `templates/layouts/base_admin.html`.
- Le réglage système « réduire les animations » est respecté.

### Correction du jeton CSRF visible

Le champ CSRF du formulaire de profil était affiché en texte brut dans `templates/pages/users/edit_profil.html`. Il est désormais rendu dans un `<input type="hidden">`.

---

## 18. Fichiers utiles

| Fichier | Usage |
|---|---|
| `app.py` | Factory Flask et registre des blueprints |
| `config.py` | Configuration SQLite, SMTP, sessions, PRAGMAs |
| `realtime.py` | Socket.IO et événements temps réel |
| `models/` | Schéma de données |
| `routes/` | Endpoints métier |
| `templates/` | Interface Jinja |
| `static/scss/` | Sources des styles |
| `static/scss/animations/_animations.scss` | Animations et effets de scroll |
| `static/js/animations.js` | Comportement des animations côté navigateur |
| `static/css/style.css` | CSS compilé utilisé par l’application |
| `services/email_service.py` | Envoi des e-mails transactionnels |
| `utils/security.py` | Validation et CSRF |
| `decorators/decorators.py` | Contrôle d’accès |
| `migrate_mysql_to_sqlite.py` | Migration ponctuelle MySQL → SQLite |
| `tests/` | Suite fonctionnelle |
| `.env` | Secrets locaux, non versionné |
| `.env.example` | Modèle de configuration |
| `requirements.txt` | Dépendances d’exécution |
| `requirements-migration.txt` | Dépendances nécessaires à la migration MySQL |
