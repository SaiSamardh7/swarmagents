from storage import load_tasks


def stats(path):
    tasks = load_tasks(path)
    total = len(tasks)
    done = sum(1 for t in tasks if t.get("done"))
    return {"total": total, "done": done, "open": total - done}
