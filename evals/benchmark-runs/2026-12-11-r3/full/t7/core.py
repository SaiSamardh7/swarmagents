from datetime import date
from storage import load_tasks, save_tasks

def add_task(path, title, due=None):
    if due is not None:
        if not isinstance(due, str):
            raise ValueError(f"invalid due date: {due!r}")
        try:
            date.fromisoformat(due)
        except ValueError:
            raise ValueError(f"invalid due date: {due!r}") from None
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
    return [t for t in load_tasks(path)
            if not t.get("done") and t.get("due")
            and date.fromisoformat(t["due"]) < today]
