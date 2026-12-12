import json, pathlib

def _norm(t):
    if isinstance(t, dict):
        t = dict(t)
        t["archived"] = bool(t.get("archived", False))
    return t

def load_tasks(path):
    p = pathlib.Path(path)
    if not p.exists():
        return []
    return [_norm(t) for t in json.loads(p.read_text(encoding="utf-8"))]

def save_tasks(path, tasks):
    pathlib.Path(path).write_text(json.dumps([_norm(t) for t in tasks], indent=2), encoding="utf-8")
