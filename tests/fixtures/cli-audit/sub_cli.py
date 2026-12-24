"""Click-style listing: `broken` has no working --help, `run` does."""
import sys

args = sys.argv[1:]
ROOT = "Usage: sub_cli [OPTIONS] COMMAND [ARGS]...\n\nOptions:\n  --help  Show this message and exit.\n\nCommands:\n  run     Run the thing, with a long\n          description that wraps\n  broken  Does something\n"
if args in (["--help"], ["-h"]):
    print(ROOT)
elif args == ["--version"]:
    print("sub_cli, version 3.1.4")
elif args[:1] == ["run"] and args[1:] in ([], ["--help"], ["-h"]):
    print("Usage: sub_cli run [OPTIONS]\n\nOptions:\n  --help  Show this message and exit.")
elif args[:1] == ["broken"] and args[1:] in (["--help"], ["-h"]):
    sys.exit(1)
elif args[:1] in (["run"], ["broken"]) and args[-1].startswith("--"):
    print("Error: no such option: " + args[-1], file=sys.stderr)
    sys.exit(2)
elif not args:
    print(ROOT, file=sys.stderr)
    sys.exit(2)
else:
    print("Error: no such command or option: " + args[0], file=sys.stderr)
    sys.exit(2)
