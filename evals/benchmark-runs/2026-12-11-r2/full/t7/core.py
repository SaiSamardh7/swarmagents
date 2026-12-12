from datetime import date, datetime
from storage import load_tasks, save_tasks

def _parse_due(due):
    if not isinstance(due, str):
        raise ValueError(f"invalid due date: {due!r}")
    try:
        d = datetime.strptime(due, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"invalid due date (expected YYYY-MM-DD): {due!r}")
    if d.isoformat() != due:
        raise ValueError(f"invalid due date (expected YYYY-MM-DD): {due!r}")
    return d

def add_task(path, title, due=None):
    if due is not None:
        _parse_due(due)
    tasks = load_tasks(path)
    task_id = max((t["id"] for t in tasks), default=0) + 1
    task = {"id": task_id, "title": title, "done": False}
    if due is not None:
        task["due"] = due
    tasks.append(task)
    save_tasks(path, tasks)
    return task_id

def complete_task(path, task_id):
    tasks = load_tasks(path)
    for t in tasks:
        if t["id"] == task_id:
            t["done"] = True
            save_tasks(path, tasks)
            return True
    return False

def list_tasks(path):
    return load_tasks(path)

def list_overdue(path, today=None):
    today = today or date.today()
    out = []
    for t in load_tasks(path):
        due = t.get("due")
        if t.get("done") or not due:
            continue
        try:
            d = _parse_due(due)
        except ValueError:
            continue
        if d < today:
            out.append((due, t["id"], t))
    out.sort(key=lambda x: (x[0], x[1]))
    return [x[2] for x in out]
