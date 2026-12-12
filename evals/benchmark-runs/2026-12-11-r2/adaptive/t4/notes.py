from auth import AuthError


def _user(store, token):
    user = store["tokens"].get(token)
    if user is None:
        raise AuthError("invalid token")
    return user


def add_note(store, token, text):
    store["notes"].setdefault(_user(store, token), []).append(text)


def list_notes(store, token):
    return list(store["notes"].get(_user(store, token), []))
