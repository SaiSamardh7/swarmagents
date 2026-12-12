import csv, io, json
from core import list_tasks

def export_tasks(path, fmt):
    tasks = list_tasks(path)
    if fmt == "json":
        return json.dumps(tasks, indent=2)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["id", "title", "done"])
        for t in tasks:
            w.writerow([t["id"], t["title"], t["done"]])
        return buf.getvalue()
    raise ValueError("unsupported format: " + str(fmt))
