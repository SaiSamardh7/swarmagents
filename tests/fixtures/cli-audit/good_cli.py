"""A well-behaved CLI: help, subcommands, version, proper exit codes, friendly errors."""
import argparse
import sys


def main():
    parser = argparse.ArgumentParser(prog="good_cli.py", description="Greets people and counts things.")
    parser.add_argument("--version", action="version", version="good_cli 1.2.0")
    sub = parser.add_subparsers(dest="command", required=True, title="commands")
    greet = sub.add_parser("greet", help="say hello to someone")
    greet.add_argument("name")
    greet.add_argument("--shout", action="store_true", help="use capital letters")
    count = sub.add_parser("count", help="count up to a number")
    count.add_argument("limit", type=int)
    args = parser.parse_args()
    if args.command == "greet":
        text = f"hello, {args.name}"
        print(text.upper() if args.shout else text)
    else:
        if args.limit < 0:
            print("good_cli.py: error: limit must not be negative", file=sys.stderr)
            return 3
        print(" ".join(str(i) for i in range(1, args.limit + 1)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
