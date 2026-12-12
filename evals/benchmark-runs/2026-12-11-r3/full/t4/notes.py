from auth import AuthError, resolve_token  # noqa: F401


def add_note(store, token, text):
    username = resolve_token(store, token)
    store["notes"].setdefault(username, []).append(text)


def list_notes(store, token):
    username = resolve_token(store, token)
    return list(store["notes"].get(username, []))
