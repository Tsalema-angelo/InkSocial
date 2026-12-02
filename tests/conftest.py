"""Infrastructure de test : injecte le jeton CSRF sur les POST.

Les tests de routes vérifient la logique métier, pas la protection CSRF elle-même.
Le serveur applique bien `enforce_csrf()` en production ; ici on fournit simplement
un jeton valide pour ne pas avoir à le répéter dans chaque appel `client.post`.
Les routes qui vérifient déjà leur jeton (messages d'erreur dédiés) sont exclues.
"""

from flask.testing import FlaskClient

from utils.security import CSRF_MANUAL_ENDPOINTS

_original_post = FlaskClient.post


def _post_with_csrf(self, path, *args, **kwargs):
    endpoint = None
    try:
        adapter = self.application.url_map.bind("localhost")
        endpoint, _ = adapter.match(path, method="POST")
    except Exception:
        pass

    if endpoint not in CSRF_MANUAL_ENDPOINTS:
        with self.session_transaction() as browser_session:
            token = browser_session.get("_csrf_token")
            if not token:
                token = "tests-csrf-token"
                browser_session["_csrf_token"] = token

        data = kwargs.get("data")
        if data is None:
            kwargs["data"] = {"csrf_token": token}
        elif isinstance(data, dict):
            data = dict(data)
            data.setdefault("csrf_token", token)
            kwargs["data"] = data

    return _original_post(self, path, *args, **kwargs)


FlaskClient.post = _post_with_csrf
