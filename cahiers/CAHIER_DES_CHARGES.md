# Cahier des charges — InkSocial

Document de spécification fonctionnelle et technique, établi à partir de l’application telle qu’elle est implémentée (Flask, MySQL, Socket.IO).

## 1. Présentation

**InkSocial** est une plateforme web communautaire dédiée au tatouage. Elle réunit trois publics sur un même espace : les passionnés et clients, les tatoueurs professionnels, et l’administrateur de la plateforme.

Le constat à l’origine du projet est l’absence d’un lieu spécialisé où ces publics peuvent se retrouver, publier, se faire confiance et échanger. InkSocial couvre la découverte de tatoueurs, le fil de publications, la messagerie, la vérification professionnelle et des abonnements de visibilité.

**Nom commercial affiché :** InkSocial  
**Auteur indiqué dans l’application :** Tsalema  
**Fuseau d’affichage :** Indian/Antananarivo (Madagascar)  
**Base de données :** MySQL, schéma `inksocial` par défaut

## 2. Objectifs

1. Offrir un espace public (accueil, services, guide, FAQ, blog, conseils, pages légales, contact).
2. Permettre à un membre de créer un compte sécurisé, un profil et un réseau social léger (fil, likes, commentaires, mentions, enregistrements, notifications).
3. Identifier les tatoueurs vérifiés et leur donner une visibilité distincte (badge, recherche, abonnements).
4. Permettre aux tatoueurs vérifiés de publier, dans la limite d’un quota gratuit puis d’un abonnement payant.
5. Offrir une messagerie entre membres, avec temps réel et indicateur de présence.
6. Donner à un administrateur unique les moyens de modérer, valider les paiements, traiter les signalements et les demandes de vérification, et transférer son rôle.

## 3. Acteurs

| Acteur | Description | Droits principaux |
| --- | --- | --- |
| Visiteur | Non connecté | Pages publiques, inscription, connexion, contact, cookies |
| Client (`user`, profil non tatoueur) | Membre | Profil, fil (lecture, like, commentaire, enregistrement), messages, notifications, signalement |
| Tatoueur | Profil `est_tatoueur` et `est_verifie` | Tout le client, plus publication (quota ou abonnement) et souscription aux offres |
| Administrateur | `User.role == "admin"` | Tableau de bord, utilisateurs, tatoueurs, publications, vérifications, abonnements, paiements, signalements, messages de contact, paramètres, transfert du rôle |

Le rôle métier affiché (`effective_role`) est `admin` si le compte est administrateur, sinon `tatoueur` si le profil est tatoueur, sinon `client`. Le rôle stocké en base reste `user` ou `admin`.

Un seul administrateur est prévu : le transfert retire le rôle à l’ancien compte et l’attribue au compte cible, après mot de passe et jeton CSRF dédié.

## 4. Périmètre fonctionnel

### 4.1 Site public

| Page | Route | Comportement attendu |
| --- | --- | --- |
| Accueil | `/` | Vitrine : chiffres (membres, styles), mise en avant de tatoueurs et de publications |
| À propos | `/apropos` | Présentation du projet |
| Services | `/services` | Services proposés par la plateforme |
| Contact | `/contact` | Formulaire (nom, e-mail, sujet, message) enregistré en base |
| Guide | `/guide` | Guide d’usage |
| FAQ | `/faq` | Questions fréquentes |
| Blog | `/blog` | Contenus éditoriaux |
| Conseils | `/conseils` | Conseils liés au tatouage |
| Mentions légales | `/mentions-legales` | Informations légales |
| CGU | `/cgu` | Conditions d’utilisation |
| Confidentialité | `/confidentialite` | Politique de confidentialité |
| Cookies | `/cookies` | Choix de consentement, mémorisé puis retour vers une page interne |
| Page inconnue | toute URL 404 | Redirection vers l’accueil |

Le pied de page affiche l’e-mail et le téléphone de l’administrateur en fonction (sinon l’e-mail des paramètres du site, sinon `contact@inksocial.com`).

L’administrateur consulte les messages de contact (`/admin/contact-messages`), peut y répondre (réponse, date, auteur) et les supprimer. Les messages sans réponse alimentent un badge d’administration.

### 4.2 Authentification et compte

Préfixe `/auth`.

| Fonction | Route | Règles |
| --- | --- | --- |
| Inscription | `POST/GET /auth/inscription` | E-mail normalisé et validé (syntaxe et domaine). Mot de passe : 12 à 128 caractères, minuscule, majuscule, chiffre, caractère spécial. Compte créé inactif côté vérification (`email_verified` faux pour les nouveaux comptes). Jeton de confirmation envoyé par e-mail. CSRF obligatoire. E-mail unique. |
| Confirmation d’e-mail | `/auth/verifier-email/<token>` | Jeton aléatoire, stocké haché, usage unique, durée maximale 24 h. |
| Renvoi de confirmation | `/auth/renvoyer-confirmation` | Réponse neutre si l’adresse ne correspond pas à un compte en attente. |
| Connexion | `/auth/connexion` | Réservé aux visiteurs. Échecs génériques (pas d’indication « e-mail inconnu » vs « mauvais mot de passe »). Compte inactif ou e-mail non vérifié refusé. Limite : 5 tentatives / 15 min, puis verrouillage 15 min (par identifiants hachés). Session : `user_id` et `auth_version` (= `token_version`). Cookie HttpOnly, SameSite Lax, durée 14 jours. Administrateur redirigé vers le tableau de bord, les autres vers le profil. |
| Mot de passe oublié | `/auth/mot-de-passe-oublie` | 3 demandes / heure, verrouillage 1 h. Lien valable 30 min, usage unique. Message neutre même si l’e-mail est inconnu. |
| Réinitialisation | `/auth/reinitialiser-mot-de-passe/<token>` | Nouveau mot de passe selon la même politique. Incrémente `token_version` (les sessions existantes deviennent invalides). E-mail de confirmation de changement. |
| Déconnexion | `POST /auth/deconnexion` | CSRF obligatoire. Vide la session. |

Chaque requête authentifiée (`before_request`) vide la session si l’utilisateur n’existe plus, est inactif, ou si `auth_version` ne correspond plus à `token_version`.

### 4.3 Profil

Préfixe `/profil`.

- Profil personnel (`/profil/`) et profil public (`/profil/utilisateur/<id>`).
- Champs : nom, pseudo unique, adresse, biographie, avatar, couverture, localisation, profession (défaut « Passionné de tatouage »), spécialités, années d’expérience, disponibilité, statut tatoueur, statut vérifié.
- Images acceptées : jpg, jpeg, png, webp, 5 Mo maximum.
- Le compteur `publications_gratuites_utilisees` ne diminue pas quand une publication est supprimée.

Paramètres utilisateur (`/setting/Parametre`) : mise à jour du profil, changement de mot de passe (ancien mot de passe exigé), suppression du compte.

### 4.4 Fil d’actualité

Préfixe `/feed`. Accès : rôles `user` et `admin`.

| Action | Route | Règle |
| --- | --- | --- |
| Consulter le fil | `GET /feed/` | Filtres d’affichage, édition en cours d’une publication ou d’un commentaire |
| Publier | `POST /feed/create` | Texte (5 000 car. max) et/ou image (jpg, jpeg, png, webp, 5 Mo). Localisation facultative. Réservé aux tatoueurs vérifiés |
| Modifier / supprimer une publication | propriétaire uniquement | Une publication doit garder un texte ou une image |
| Aimer une publication | bascule | Un like par couple utilisateur/publication. Notification au propriétaire |
| Enregistrer | bascule | Liste personnelle, unicité utilisateur/publication |
| Commenter | 2 000 car. max | Réponses rattachées au commentaire racine. Notification commentaire ou réponse |
| Aimer un commentaire | bascule | Notification à l’auteur |
| Modifier / supprimer un commentaire | auteur uniquement | |
| Suggestions de mentions | `@pseudo` | Notification de mention sur publication ou commentaire, jamais à soi-même |

**Droit de publier**

- Seuls les profils `est_tatoueur` et `est_verifie` peuvent publier.
- Sans abonnement actif confirmé : 2 publications gratuites au total (compteur historique, non décrémenté).
- Avec abonnement actif : publications illimitées (`limite_publications` des offres payantes = 0, interprété comme illimité).

### 4.5 Recherche

`GET /search/` : recherche de profils tatoueurs (`est_tatoueur`) par nom, pseudo, profession, spécialités, localisation, biographie, avec filtre de catégorie.

### 4.6 Messagerie

Préfixe `/message`. Connexion obligatoire.

- Boîte de réception et ouverture d’une conversation.
- Création d’une conversation avec un autre membre (pas avec soi-même). Une conversation relie exactement deux utilisateurs.
- Envoi de texte et d’image (signature de fichier contrôlée, pas seulement l’extension ; 5 Mo).
- Temps réel Socket.IO : connexion refusée sans session valide ; un utilisateur ne rejoint que ses conversations ; diffusion du message dans le salon autorisé. Repli HTTP (`/message/realtime/inbox`, `/message/realtime/conversation/<id>`) si Socket.IO n’est pas disponible.
- Lecture : les messages reçus non lus alimentent le badge global.
- Suppression de conversation **pour soi** (masquage et point de coupure) : l’autre participant conserve l’historique visible.
- Modification et suppression limitées au dernier message envoyé par l’auteur.
- L’administration peut aussi écrire dans une conversation lors d’un changement de statut de paiement.

### 4.7 Présence

- `POST /presence/heartbeat` : le navigateur connecté met à jour `last_seen` (intervalle client 60 s).
- Un utilisateur est en ligne si `last_seen` date de moins de 3 minutes.
- `GET /presence/status?ids=` : statut des utilisateurs affichés (100 identifiants maximum).

### 4.8 Notifications

Préfixe `/notification`.

Types utilisés : like, commentaire, réponse, mention, et notifications liées aux actions sociales.

- Liste, compteur temps réel, ouverture (marque lu et renvoie vers la publication), marquer une notification lue, tout marquer lu, supprimer.
- Une action ne notifie jamais son propre auteur.
- Dates stockées en UTC, affichées à l’heure de Madagascar.

### 4.9 Vérification tatoueur

Préfixe `/verification`.

Le membre connecté dépose une demande : studio, type d’activité, formation, description, pièce d’identité (recto et verso), photo de studio, portfolio, certificat, et attestations (matériel stérile, aiguilles à usage unique, respect de l’hygiène).

Statuts : `en_attente`, puis décision d’acceptation ou de refus avec motif. L’acceptation met à jour le profil (`est_tatoueur`, `est_verifie`). Le demandeur consulte `/verification/statut`.

L’administrateur liste, consulte les documents privés, modifie, accepte, refuse ou supprime une demande. Le nombre de demandes en attente est affiché dans l’administration.

### 4.10 Abonnements et paiements

Trois niveaux de visibilité, uniques : `premium` (priorité 1), `important` (2), `standard` (3). Au plus trois offres. Une offre déjà souscrite ne se supprime pas : elle se désactive.

Champs d’offre : nom unique, description, prix, durée, niveau, numéros MVola, Orange Money et Airtel Money, actif.

Parcours tatoueur :

1. `/abonement/offres` — offres actives.
2. `/abonement/offres/<id>/paiement` — choix du moyen, référence, preuve de paiement. Crée une souscription et une transaction au statut `attente`.
3. Page de confirmation de sa propre transaction.

Parcours administrateur :

- Liste et CRUD des offres (`/abonement/...`).
- Liste des paiements, filtre par statut et par offre.
- Confirmer (`confirme`) ou refuser (`echec`) une transaction en attente. La confirmation active la souscription ; un message peut être envoyé au tatoueur, avec observation.
- Suspendre ou réactiver l’abonnement d’un paiement confirmé.
- Supprimer une transaction sans modifier la souscription.
- Revenu du mois en cours calculé sur les paiements confirmés.

### 4.11 Signalements

Un membre signale une publication ou un profil (`POST /signal/creer/<type>/<id>`) avec un motif et une description.

L’administrateur liste, ouvre le détail et marque le signalement comme traité (`traite`), avec date et identifiant de l’administrateur. Les signalements non traités alimentent un badge.

### 4.12 Administration

| Espace | Rôle |
| --- | --- |
| Tableau de bord `/admin/` | Synthèse de l’activité |
| Utilisateurs | Recherche, filtre rôle/statut, modification du profil, suppression d’un non-administrateur et de ses dépendances (profil, posts, likes, commentaires, messages, notifications, abonnements, signalements, jetons, etc.). CSRF. Interdiction de supprimer un admin |
| Tatoueurs | Liste des profils tatoueurs vérifiés, modification, suppression du statut / fiche selon les règles de la route |
| Publications | Liste de modération avec recherche |
| Vérifications, abonnements, paiements, signalements, contact | Voir sections dédiées |
| Paramètres `/settings_admin/settings_admin` | Nom du site, e-mail, description, autorisation des inscriptions, approbation requise, notifications e-mail |
| Transfert `/admin/transfer-admin` | Cession atomique du rôle admin |

Compteurs injectés pour l’admin : nombre d’utilisateurs, vérifications en attente, paiements en attente, signalements à traiter, messages de contact sans réponse.

## 5. Règles métier transverses

1. Le rôle et l’état du compte sont relus en base à chaque accès protégé, pas uniquement depuis la session.
2. Les formulaires sensibles exigent un jeton CSRF comparé en temps constant.
3. Les jetons d’authentification ne sont jamais stockés en clair.
4. Les limites de débit de connexion et de réinitialisation utilisent des empreintes, pas l’e-mail en clair.
5. Les fichiers image sont renommés (identifiant unique) et contrôlés (extension, et signature pour la messagerie).
6. Taille maximale de requête : 35 Mo.
7. Suppression d’un compte utilisateur : cascade des données liées, conversations incluses. Un administrateur ne peut pas être supprimé par cette action.
8. Les coordonnées du pied de page suivent l’administrateur courant après un transfert.

## 6. Architecture technique

```
Navigateur (HTML, SCSS, JavaScript)
        │  HTTP + WebSocket
        ▼
Flask (factory create_app)
  ├── Blueprints routes/*
  ├── Décorateurs d’accès (guest_required, role_required)
  ├── Services (e-mails transactionnels)
  ├── Utilitaires (CSRF, e-mail, mot de passe, notifications)
  └── Socket.IO (messagerie, mode threading)
        │
        ▼
SQLAlchemy + Flask-Migrate  →  MySQL (PyMySQL)
Flask-Mail                   →  SMTP (identifiants uniquement en variables d’environnement)
```

**Démarrage :** `py app.py` (hôte `0.0.0.0`, port `5000`, Socket.IO).  
**Styles :** `sass --watch static/scss/main.scss:static/css/style.css`.  
**Migrations :** `flask --app app db migrate` puis `flask --app app db upgrade`.

### Blueprints

| Module | Préfixe |
| --- | --- |
| `main` | `/` |
| `auth` | `/auth` |
| `profil` | `/profil` |
| `feed` | `/feed` |
| `search` | `/search` |
| `message` | `/message` |
| `notification` | `/notification` |
| `presence` | `/presence` |
| `setting` | `/setting` |
| `verification` | `/verification` |
| `abonement` | `/abonement` |
| `admin` | `/admin` |
| `utilisateur` | `/utilisateur` |
| `tatoueur` | `/tatoueur` |
| `publication` | `/publication` |
| `paiement` | `/paiement` |
| `signal` | `/signal` |
| `settings_admin` | `/settings_admin` |

### Configuration (variables d’environnement)

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `SECRET_KEY` | Sessions | clé aléatoire régénérée au démarrage si absente |
| `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_NAME` | MySQL | `root`, vide, `localhost`, `3306`, `inksocial` |
| `SESSION_COOKIE_SECURE` | Cookie sécurisé | faux |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USE_TLS`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | E-mails | Gmail 587 TLS |
| `MAIL_SUPPRESS_SEND` | Tests | faux |

## 7. Modèle de données

| Table / modèle | Rôle |
| --- | --- |
| `user` | Compte : e-mail unique, téléphone, mot de passe haché, e-mail vérifié, actif, version de jeton, rôle, dernière activité |
| `profile` | Identité publique liée 1–1 au compte |
| `posts`, `post_likes`, `comments`, `comment_likes`, `saved_posts` | Fil social |
| `conversations`, `messages` | Messagerie, masquage par participant, image |
| `notifications` | Notifications sociales |
| `verification_tatoueur` | Dossier de vérification |
| `subscription_plans`, `user_subscriptions`, `subscription_payments` | Offres, souscriptions, preuves de paiement |
| `signalements` | Modération |
| `contact_messages` | Formulaire public et réponse admin |
| `settings_admin` | Paramètres du site |
| `auth_tokens`, `auth_rate_limits` | Jetons à usage unique et anti-abus |
| `searches` | Historique de termes de recherche |

## 8. Exigences de sécurité

- Mots de passe hachés (Werkzeug), jamais journalisés.
- CSRF sur les actions d’écriture sensibles (auth, déconnexion, suppression admin, transfert).
- Sessions invalidées après changement de mot de passe ou désactivation.
- WebSocket authentifié par la même session ; pas d’accès à une conversation tierce.
- Documents d’identité servis uniquement à l’administrateur authentifié.
- E-mails transactionnels : confirmation d’adresse, réinitialisation, avis de changement de mot de passe. L’échec SMTP ne doit pas affirmer qu’un e-mail a été envoyé.
- Rate limiting connexion et réinitialisation.
- Comparaison de jetons en temps constant (`hmac.compare_digest`).

## 9. Interfaces

- Mise en page membre : `templates/layouts/base.html`, en-tête, pied de page.
- Mise en page admin : `templates/layouts/base_admin.html`, menu latéral.
- E-mails HTML et texte : `templates/emails/`.
- Scripts client : messagerie temps réel, badge messages, badge notifications, présence, mentions, menu profil admin.
- Pagination partagée : `templates/components/pagination.html`.

## 10. Exigences non fonctionnelles

- L’application doit rester utilisable si le temps réel est indisponible, grâce aux routes HTTP de repli.
- Les dates métier du fil, des messages, des notifications et des vérifications s’affichent à l’heure de Madagascar.
- Les tests automatisés couvrent l’authentification (CSRF, jetons expirés, rate limiting, suppression admin) et les pages de pied de page (contact, cookies, image de message).
- La factory `create_app` permet une configuration de test isolée.

## 11. Critères d’acceptation

1. Un visiteur s’inscrit, confirme son e-mail, se connecte et arrive sur son profil.
2. Un mot de passe faible ou un e-mail invalide est refusé avec un message explicite, sans créer de compte.
3. Cinq échecs de connexion bloquent temporairement de nouvelles tentatives.
4. Un tatoueur non vérifié ne peut pas publier.
5. Un tatoueur vérifié sans abonnement ne dépasse pas deux publications gratuites.
6. Un paiement confirmé par l’admin active l’abonnement et lève la limite de publication.
7. Deux membres échangent un message visible des deux côtés ; la suppression « pour moi » ne l’efface que d’un côté.
8. Un like, un commentaire ou une mention crée une notification pour l’autre personne, pas pour l’auteur.
9. Une demande de vérification acceptée fait apparaître le compte comme tatoueur vérifié.
10. Le transfert d’administration met à jour le pied de page et retire l’accès admin à l’ancien compte.
11. Une URL inconnue renvoie à l’accueil.
12. Un compte supprimé ou un mot de passe réinitialisé ne conserve pas l’ancienne session.

## 12. Limites connues du périmètre actuel

- Pas de paiement automatique opérateur : la preuve est déposée puis vérifiée manuellement (MVola, Orange Money, Airtel Money).
- Pas de suivi d’abonnés au sens « follow » dans les routes du fil, bien que le modèle de notification mentionne ce type.
- Les pages éditoriales (blog, guide, FAQ, conseils) sont des contenus de présentation, pas un CMS.
- Un seul administrateur à la fois.
- `SECRET_KEY` doit être fixée en production, sinon les sessions ne survivent pas à un redémarrage.
