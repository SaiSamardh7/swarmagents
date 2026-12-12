import argparse
import sys
from datetime import date
from core import add_task, complete_task, list_tasks, list_overdue

def main(argv=None):
    parser = argparse.ArgumentParser(prog="taskman")
    parser.add_argument("--db", default="tasks.json")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add"); p_add.add_argument("title")
    p_add.add_argument("--due", default=None, metavar="YYYY-MM-DD")
    p_done = sub.add_parser("done"); p_done.add_argument("id", type=int)
    p_list = sub.add_parser("list")
    p_list.add_argument("--overdue", action="store_true", default=False)
    args = parser.parse_args(argv)
    if args.cmd == "add":
        if args.due is not None:
            try:
                date.fromisoformat(args.due)
            except ValueError:
                parser.error(f"invalid --due date {args.due!r}; expected YYYY-MM-DD")
            print(add_task(args.db, args.title, due=args.due))
        else:
            print(add_task(args.db, args.title))
    elif args.cmd == "done":
        print("ok" if complete_task(args.db, args.id) else "not found")
    elif args.cmd == "list":
        tasks = list_overdue(args.db, today=date.today()) if args.overdue else list_tasks(args.db)
        for t in tasks:
            mark = "x" if t["done"] else " "
            suffix = f' (due {t["due"]})' if t.get("due") else ""
            print(f'[{mark}] {t["id"]} {t["title"]}{suffix}')

if __name__ == "__main__":
    main()
