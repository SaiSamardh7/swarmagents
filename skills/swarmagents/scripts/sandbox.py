"""Full-size test of a project in a throwaway sandbox: install, build, test, start, use, load, restart.

    sandbox.py --show-plan --project .              # what would run; runs nothing
    sandbox.py --scale standard --project . -o out --strict
    sandbox.py --scale full --project . --plan sandbox.json --tests qa-tests -o out
    sandbox.py --scale full --project . --only install,build,start,journeys -o lane-b

There is no default --scale: the user chooses it every time, so without one the
script exits 2 and prints the question to ask.

  quick     install, build, project tests, start, smoke request
  standard  quick + journeys + page, secret and dependency checks (check.py)
  full      standard + every page check, tests three times (flakiness), a burst
            of requests, and a stop-and-start with `after_restart` commands

--only names the phases to run instead of the scale's own set (a custom scale,
or one QA agent's lane). `start` is added when a named phase needs the app.

--plan FILE (JSON) fills in or replaces what detection finds. Commands are shell strings:

    {"install": ["npm ci"], "build": ["npm run build"], "test": ["npm test"],
     "start": "npm start", "ready": "/health", "site": "/",
     "journeys": ["python3 .sandbox-tests/signup.py"],
     "after_restart": ["python3 .sandbox-tests/still_there.py"],
     "env": {"SESSION_SECRET": "test-only"}, "network": ["install"],
     "port": 3000, "include": ["certs/test.pem"], "allow_read": ["~/.sdkman"],
     "allow_local_ports": [5432], "repeat_tests": 3, "load_requests": 200,
     "checks": {"api_audit": {"args": ["--spec", "{PROJECT}/openapi.json", "--base-url", "{BASE_URL}"]}}}

"checks" takes the same entries as check.py's --config file; {BASE_URL} and
{PROJECT} become the sandboxed app's address and copy.

Commands see PORT, HOST and BASE_URL. Leave "port" out unless the app ignores
PORT. --tests DIR is copied to .sandbox-tests/ so an agent's tests need not be
added to the project.

What the sandbox does
  - Works on a copy in a temporary directory. In a git project that is what a
    fresh clone plus uncommitted work holds: ignored files are left out. Secret
    files (.env, private keys) and links that leave the project are left out too.
  - Starts commands with a clean environment and an empty home directory.
  - On macOS, runs them under sandbox-exec: they can write only inside the
    sandbox; cannot read /Users, the original project (language toolchains
    on PATH excepted), your preferences or other processes' environments;
    can signal and see only each other; cannot launch anything with `open`;
    and reach only this machine, except in the phases listed under "network". Local database
    and Docker ports stay blocked unless "allow_local_ports" names them. A probe
    confirms this before any project command runs; if it fails, nothing runs.
  - Stops every process group it started, hunts processes that escaped their
    group, and deletes the copy (--keep keeps it).

What it does not do
  - It is not a virtual machine. Do not use it on code you believe is malicious.
  - There is no OS isolation outside macOS. There it exits 2 unless you pass
    --isolation copy, which gives the copy and clean environment only, and says
    so in the report. Use that inside a container or VM that is itself disposable.
  - check.py and its browser run outside the sandbox and visit the app over
    localhost, so a link the project's commands plant in the copy can point a
    scan at outside files.
  - During install the network is open to any host, not just package registries.
  - The burst is a check for errors under concurrency, not a capacity test.

A phase that did not run is a `skip`, never a pass. Exit codes and results.json
follow _report.py. Standard library only.
"""
import argparse
import concurrent.futures
import fnmatch
import json
import os
import shutil
import signal
import socket
import stat
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

# checks come last: the click audit presses delete buttons, which would spoil after_restart's data.
PHASES = ["install", "build", "test", "start", "journeys", "load", "restart", "checks"]
SCALES = {"quick": PHASES[:4], "standard": PHASES[:5] + ["checks"], "full": PHASES}
NEEDS_APP = {"journeys", "load", "restart"}
QUESTION = """--scale is required, and the user picks it for every sandbox test. Ask them:
  What scale should the sandbox test run at?
    quick     install, build, run the project's tests, start it, one smoke request
    standard  quick + user journeys + page, secret and dependency checks
    full      standard + every page check, repeated tests, a burst of requests, a restart
    custom    name the phases with --only: """ + ", ".join(PHASES)
STANDARD_CHECKS = "click_audit,form_audit,a11y_audit,layout_audit,secret_scan,dep_audit"
SKIP_DIRS = {".git", ".hg", ".svn", ".swarmagents", "node_modules", ".venv", "venv", "__pycache__"}
SECRET_FILES = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", ".netrc", "credentials.json")
SAFE_SECRET_FILES = ("*.example", "*.sample", "*.template", "*.pub")
# Databases, queues and Docker: a project's tests must not reach the developer's own.
LOCAL_SERVICE_PORTS = (1433, 1521, 2375, 2376, 3306, 5432, 5672, 6379, 9092, 9200, 11211, 27017)
TOOLCHAINS = (".nvm", ".pyenv", ".rustup", ".volta", ".asdf", ".bun", ".deno", ".rbenv")
LIST_KEYS = {"install", "build", "test", "journeys", "after_restart", "network", "include", "allow_read"}
INT_KEYS = {"port", "repeat_tests", "load_requests"}


# ---------- plan ----------

def detect(project):
    """Guess the commands from the project's files; an unknown phase stays empty."""
    plan = {}
    pkg = project / "package.json"
    if pkg.is_file():
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}
        except (ValueError, AttributeError) as err:
            _report.cannot_run(f"package.json is not readable JSON: {err}")
        tool, install = "npm", "npm install"
        for lock, name, command in (("package-lock.json", "npm", "npm ci"),
                                    ("pnpm-lock.yaml", "pnpm", "pnpm install --frozen-lockfile"),
                                    ("yarn.lock", "yarn", "yarn install --frozen-lockfile")):
            if (project / lock).is_file():
                tool, install = name, command
                break
        plan["install"] = [install]
        if "build" in scripts:
            plan["build"] = [f"{tool} run build"]
        if "test" in scripts and "no test specified" not in str(scripts["test"]):
            plan["test"] = [f"{tool} test"]
        if "start" in scripts:
            plan["start"] = f"{tool} start"
        return plan
    python = "python3"
    if (project / "requirements.txt").is_file():
        python = ".venv/bin/python"
        plan["install"] = [f"python3 -m venv .venv && {python} -m pip install -r requirements.txt"]
    if (project / "tests").is_dir() and any((project / "tests").glob("test*.py")):
        reqs = "".join(p.read_text(encoding="utf-8", errors="replace") for p in project.glob("requirements*.txt"))
        plan["test"] = [f"{python} -m pytest" if "pytest" in reqs else f"{python} -m unittest discover -s tests"]
    if (project / "index.html").is_file():
        plan["start"] = 'python3 -m http.server "$PORT" --bind 127.0.0.1'
    return plan


def load_plan(project, path):
    plan = detect(project)
    if path:
        try:
            given = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(given, dict):
                raise ValueError("expected a JSON object")
            validate(given)
        except (OSError, ValueError) as err:
            _report.cannot_run(f"--plan {path}: {err}")
        plan.update(given)
    return plan


def validate(plan):
    for key, value in plan.items():
        if key in LIST_KEYS:
            ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
        elif key == "allow_local_ports":
            ok = isinstance(value, list) and all(type(v) is int for v in value)
        elif key in INT_KEYS:
            ok = type(value) is int and value > 0
        elif key == "checks":
            ok = isinstance(value, dict) and all(isinstance(v, dict) for v in value.values())
            if ok and "cli_audit" in value:
                raise ValueError('checks: cli_audit would run the audited program outside the sandbox; '
                                 'run it as a "test" or "journeys" command instead')
        elif key == "env":
            ok = isinstance(value, dict) and all(isinstance(v, str) for v in value.values())
        elif key == "start":
            ok = isinstance(value, str)
        elif key in ("ready", "site"):
            ok = isinstance(value, str) and value.startswith("/")
        else:
            raise ValueError(f"unknown key {key!r}")
        if not ok:
            raise ValueError(f"{key!r} has the wrong type or value")
    unknown = set(plan.get("network", [])) - set(PHASES)
    if unknown:
        raise ValueError(f"network: unknown phase {', '.join(sorted(unknown))}")


# ---------- the copy ----------

def is_secret(name):
    name = name.lower()
    return (any(fnmatch.fnmatch(name, p) for p in SECRET_FILES)
            and not any(fnmatch.fnmatch(name, p) for p in SAFE_SECRET_FILES))


def project_files(project):
    """Relative paths a fresh clone plus uncommitted work would hold (or every file outside git)."""
    git = None
    if shutil.which("git"):
        git = subprocess.run(["git", "-C", str(project), "ls-files", "-z", "-co", "--exclude-standard"],
                             capture_output=True)
    if git is not None and git.returncode == 0:
        names = {os.fsdecode(n) for n in git.stdout.split(b"\0") if n}
    else:
        names = set()
        for root, dirs, files in os.walk(project):
            links = [d for d in dirs if os.path.islink(os.path.join(root, d))]
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and d not in links]
            names.update(os.path.relpath(os.path.join(root, f), project) for f in files + links)
    return sorted(n for n in names if not SKIP_DIRS.intersection(Path(n).parts))


def within(path, parent):
    return path == parent or parent in path.parents


def copy_project(project, dest, out, include):
    """Copy the project; return (state of the copied originals, names left out)."""
    state, left_out = {}, []
    for name in sorted(set(project_files(project)) | set(include)):
        src = project / name
        if within(Path(os.path.abspath(src)), out):
            continue
        if not os.path.lexists(src):  # deleted but still tracked
            continue
        if not within(src.resolve(), project):
            left_out.append(f"{name} (outside the project)")
            continue
        if is_secret(src.name) and name not in include:
            left_out.append(name)
            continue
        target = dest / name
        if src.is_symlink():
            if os.path.isabs(os.readlink(src)):
                left_out.append(f"{name} (absolute link)")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(os.readlink(src))
        elif src.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
            state[name] = fingerprint(src)
        elif src.is_dir():
            left_out.append(f"{name} (git submodule or nested repository)")
        else:
            left_out.append(f"{name} (not a regular file)")
    return state, left_out


def copy_tests(tests, dest):
    """Copy an agent's test directory with the same care as the project: no secrets, no links."""
    left_out = []
    for root, dirs, files in os.walk(tests):
        links = [d for d in dirs if os.path.islink(os.path.join(root, d))]
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and d not in links]
        left_out += [str((Path(root) / d).relative_to(tests)) for d in links]
        for name in files:
            src = Path(root) / name
            rel = str(src.relative_to(tests))
            if src.is_symlink() or is_secret(name):
                left_out.append(rel)
                continue
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
    return left_out


def fingerprint(path):
    try:
        st = path.stat()
        return st.st_size, st.st_mtime_ns
    except OSError:
        return None


def remove_tree(path):
    def retry(func, name, _):  # package caches can be read-only
        try:
            os.chmod(os.path.dirname(name), stat.S_IRWXU)
            os.chmod(name, stat.S_IRWXU)
            func(name)
        except OSError:
            pass
    shutil.rmtree(path, onerror=retry)
    return not path.exists()


# ---------- isolation ----------

def sb(path):
    return json.dumps(str(path), ensure_ascii=False)


def seatbelt(box, project, network, plan):
    """A sandbox-exec profile. The last matching rule wins."""
    home = Path.home()
    readable = [box]
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry)
        # Anything on PATH inside a home directory is a toolchain; "~/bin" must not open "~/lib".
        if entry and folder.is_absolute() and folder not in (home, home.parent):
            readable.append(folder)
            if folder.name == "bin" and folder.parent != home:
                readable += [folder.parent / d for d in ("lib", "libexec", "include")]
    readable += [home / t for t in TOOLCHAINS]
    readable.append(home / "Library/Caches/ms-playwright")
    readable += [Path(p).expanduser() for p in plan.get("allow_read", [])]
    reads = {str(p) for r in readable for p in (r, r.resolve())
             if not within(project, p) and not within(home, p) and not within(p, project)}
    ports = [p for p in LOCAL_SERVICE_PORTS if p not in plan.get("allow_local_ports", [])]
    lines = [
        "(version 1)", "(allow default)",
        "(deny file-write*)",
        f"(allow file-write* (subpath {sb(box)}) (subpath \"/dev/fd\") (literal \"/dev/null\") (literal \"/dev/zero\")"
        " (literal \"/dev/tty\") (literal \"/dev/ptmx\") (literal \"/dev/dtracehelper\"))",
        "(allow pseudo-tty)",
        "(allow file-read* file-write* file-ioctl"
        " (require-all (regex #\"^/dev/ttys[0-9]+\") (extension \"com.apple.sandbox.pty\")))",
        f"(deny file-read-data (subpath \"/Users\") (subpath {sb(home.resolve())}))",
        "(allow file-read-data " + " ".join(f"(subpath {sb(p)})" for p in sorted(reads)) + ")",
        f"(deny file-read-data (subpath {sb(project)}))",
        "(deny signal)", "(allow signal (target same-sandbox))",
        "(deny lsopen)",  # `open` would launch the app outside the sandbox
        "(deny process-info*)", "(allow process-info* (target same-sandbox))",
        "(deny sysctl-read (sysctl-name-prefix \"kern.procargs2\"))",  # other processes' environments
        "(deny user-preference-read)",
        "(deny appleevent-send)",
        "(deny mach-lookup (global-name \"com.apple.SecurityServer\") (global-name \"com.apple.securityd.xpc\")"
        " (global-name \"com.apple.pasteboard.1\") (global-name-regex #\"^com\\.apple\\.cfprefsd\"))",
    ]
    if not network:
        lines += ["(deny network*)",
                  "(allow network-bind network-inbound (local ip \"localhost:*\"))",
                  "(allow network-outbound (remote ip \"localhost:*\"))"]
    # Unix sockets reach Docker, ssh-agent and local databases; only the sandbox's own stay open.
    lines += ["(deny network-outbound (remote unix-socket))"]
    lines += [f"(allow network* (local unix-socket (subpath {sb(box)})) (remote unix-socket (subpath {sb(box)})))"]
    if network:
        lines += ["(allow network-outbound (literal \"/private/var/run/mDNSResponder\"))"]  # DNS
    lines += [f"(deny network-outbound (remote ip \"localhost:{p}\"))" for p in ports]
    return "\n".join(lines)


PROBE = r"""
import json, os, socket, subprocess, sys
outside, home = sys.argv[1:]
leaks = []
try:
    open(os.path.join(outside, "leak"), "w").close(); leaks.append("wrote outside the sandbox")
except OSError: pass
try:
    os.listdir(home); leaks.append("read the home directory")
except OSError: pass
s = socket.socket(); s.settimeout(2)
try:
    s.connect(("192.0.2.1", 9)); leaks.append("reached another host")
except PermissionError: pass
except OSError as err: leaks.append("an outside connection was not refused (%s)" % err)
try:
    import ctypes
    size = ctypes.c_size_t(1 << 16)
    buf = ctypes.create_string_buffer(size.value)
    mib = (ctypes.c_int * 3)(1, 49, os.getppid())  # CTL_KERN, KERN_PROCARGS2, the unsandboxed parent
    if ctypes.CDLL(None).sysctl(mib, 3, buf, ctypes.byref(size), None, 0) == 0 and home.encode() in buf.raw:
        leaks.append("read another process's environment")
except Exception: pass
try:
    pref = subprocess.run(["defaults", "read", "com.apple.finder"], capture_output=True, text=True, timeout=3)
    if pref.returncode == 0 and pref.stdout.strip(): leaks.append("read user preferences")
except Exception: pass
print(json.dumps(leaks))
"""


class Box:
    """The temporary directory, the environment and the way commands are started in it."""

    def __init__(self, project, plan, isolation, logs, port):
        self.root = Path(tempfile.mkdtemp(prefix="swarm-sandbox-")).resolve()
        self.box = self.root / "box"
        self.app, self.home, self.tmp = self.box / "app", self.box / "home", self.box / "tmp"
        for d in (self.app, self.home, self.tmp):
            d.mkdir(parents=True)
        self.project, self.plan, self.isolation, self.logs, self.port = project, plan, isolation, logs, port
        self.url = f"http://127.0.0.1:{port}"
        self.count, self.live = 0, []
        logs.mkdir(parents=True, exist_ok=True)

    def env(self):
        env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TERM") if k in os.environ}
        env.update(HOME=str(self.home), TMPDIR=str(self.tmp), PORT=str(self.port), HOST="127.0.0.1",
                   BASE_URL=self.url, CI="1", PYTHONUNBUFFERED="1")
        browsers = Path.home() / "Library/Caches/ms-playwright"
        if browsers.is_dir():
            env["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers)
        env.update(self.plan.get("env", {}))
        return env

    def argv(self, argv, network):
        if self.isolation == "copy":
            return argv
        return ["/usr/bin/sandbox-exec", "-p", seatbelt(self.box, self.project, network, self.plan)] + argv

    def probe(self):
        """Prove the walls hold before any project code runs."""
        if self.isolation == "copy":
            return
        proc = subprocess.run(self.argv([sys.executable, "-I", "-c", PROBE, str(self.root), str(Path.home())], False),
                              cwd=self.box, env=self.env(), capture_output=True, text=True, timeout=30)
        try:
            leaks = json.loads(proc.stdout)
        except ValueError:
            _report.cannot_run(f"the sandbox did not start: {(proc.stderr or proc.stdout).strip()[-300:]}")
        if leaks:
            _report.cannot_run(f"the sandbox leaks, so nothing was run: {'; '.join(leaks)}")

    def spawn(self, command, phase):
        self.count += 1
        log = self.logs / f"{self.count:02d}-{phase}.log"
        network = phase in self.plan.get("network", ["install"])
        with open(log, "wb") as fh:
            proc = subprocess.Popen(self.argv(["/bin/sh", "-c", command], network), cwd=self.app, env=self.env(),
                                    stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        self.live.append(proc)
        return proc, log

    def run(self, command, phase, timeout):
        """Run one command to the end; return (exit code or None on timeout, log path, seconds)."""
        t0 = time.time()
        proc, log = self.spawn(command, phase)
        try:
            code = proc.wait(timeout)
        except subprocess.TimeoutExpired:
            code = None
        self.stop(proc)
        return code, log, round(time.time() - t0, 1)

    def stop(self, proc):
        """End the whole process group, including children that outlived the command."""
        for sig, grace in ((signal.SIGTERM, 5), (signal.SIGKILL, 2)):
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError):  # nobody left (macOS says EPERM for zombies)
                break
            end = time.time() + grace
            while time.time() < end and group_alive(proc):
                time.sleep(0.05)
        proc.poll()
        if proc in self.live:
            self.live.remove(proc)

    def _cwds(self):
        """[(pid, working directory)] for this user's processes, via /proc or lsof.
        None when neither answered, so the caller can say the look was not made."""
        proc = Path("/proc")
        if proc.is_dir():
            pairs = []
            for entry in proc.iterdir():
                if entry.name.isdigit():
                    try:
                        pairs.append((int(entry.name), os.readlink(entry / "cwd")))
                    except OSError:
                        continue
            return pairs
        for lsof in ("lsof", "/usr/sbin/lsof"):
            try:
                out = subprocess.run([lsof, "-a", "-d", "cwd", "-u", str(os.getuid()), "-F", "pn"],
                                     capture_output=True, text=True, timeout=15).stdout
            except (OSError, subprocess.SubprocessError):
                continue
            pairs, pid = [], None
            for line in out.splitlines():
                if line[:1] == "p" and line[1:].isdigit():
                    pid = int(line[1:])
                elif line[:1] == "n" and pid:
                    pairs.append((pid, line[1:]))
            if pairs:
                return pairs
        return None

    def reap(self):
        """Stop what was started here, then hunt strays. Only a process whose working directory is
        inside the sandbox is stopped, because it was started there; one that merely names the sandbox
        on its command line may be an unrelated program reading a file, so it is reported and left
        alone. A stray that changed its working directory away is not seen, and anything still working
        inside the sandbox directory counts as the sandbox's own, a shell parked there included."""
        for proc in list(self.live):
            self.stop(proc)
        me = os.getpid()
        cwds = self._cwds()
        stopped = {pid: f"stopped (pid {pid}, started in {cwd})" for pid, cwd in cwds or []
                   if pid != me and within(Path(cwd), self.box)}
        for sig in (signal.SIGTERM, signal.SIGKILL):
            for pid in stopped:
                try:
                    os.kill(pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
            if stopped and sig == signal.SIGTERM:
                time.sleep(0.5)
        try:
            out = subprocess.run(["ps", "axww", "-o", "pid=,command="], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        suspects = []
        for line in out.splitlines():
            pid, _, command = line.strip().partition(" ")
            if str(self.box) in command and pid.isdigit() and int(pid) != me and int(pid) not in stopped:
                suspects.append(f"left alone, only its command line names the sandbox: {command.strip()[:100]}")
        return cwds is not None, list(stopped.values()), suspects

    def close(self, keep):
        for proc in list(self.live):
            self.stop(proc)
        return True if keep else remove_tree(self.root)


def group_alive(proc):
    proc.poll()  # reap the leader, or the group never looks empty
    try:
        os.killpg(proc.pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


# ---------- talking to the app ----------

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(url, timeout=10):
    """(status, content type); status 0 when nothing answered."""
    try:
        with OPENER.open(url, timeout=timeout) as resp:
            resp.read(1 << 20)
            return resp.status, resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as err:
        err.close()
        return err.code, err.headers.get("Content-Type", "")
    except (OSError, ValueError, urllib.error.URLError):
        return 0, ""
    except Exception:  # http.client errors: something answered, but not HTTP
        return 0, ""


def port_open(port):
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family) as s:
                s.settimeout(1)
                if s.connect_ex((host, port)) == 0:
                    return True
        except OSError:
            pass
    return False


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tail(log, limit=300):
    return log.read_text(encoding="utf-8", errors="replace").strip()[-limit:]


def one_line(command):
    return " ".join(command.split())[:120]


# ---------- the run ----------

class Run:
    def __init__(self, box, plan, phases, scale, rep, out, args):
        self.box, self.plan, self.phases, self.scale = box, plan, phases, scale
        self.rep, self.out, self.args = rep, out, args
        self.server, self.ran = None, set()

    def commands(self, phase, commands, check, label):
        """Run each command; return True when all succeeded."""
        good = True
        for command in commands:
            code, log, seconds = self.box.run(command, phase, self.args.timeout)
            where = f"logs/{log.name}"
            if code == 0:
                self.rep.add(check, "pass", f"{label} succeeded in {seconds}s: {one_line(command)}", where)
            else:
                good = False
                why = f"did not finish within {self.args.timeout}s" if code is None else f"exited with {code}"
                self.rep.add(check, "fail", f"{label} {why}: {one_line(command)}", where, tail(log))
        return good

    def skip(self, phase, why):
        self.rep.add("phase-not-run", "skip", f"{phase} was not tested: {why}", phase)

    def go(self):
        blocked = ""
        for phase in PHASES:
            if phase not in self.phases:
                self.skip(phase, "left out by --only" if self.args.only else f"not part of the {self.scale} scale")
            elif blocked and phase != "checks":
                self.skip(phase, blocked)
            elif phase in NEEDS_APP and not self.server:
                self.skip(phase, "the app is not running")
            else:
                result = getattr(self, phase)()
                if result is False and phase in ("install", "build"):
                    blocked = f"the {phase} phase failed"
        if self.server:
            why = self.health()
            died_before = any(f["check"] == "app-died" for f in self.rep.findings)
            if why:
                self.rep.add("app-died", "fail",
                             f"The app was started but is no longer healthy at the end of the run: {why}.", self.box.url)
            elif not died_before:
                self.rep.add("app-died", "pass", "The app still answered at the end of the run.")
            self.box.stop(self.server)
        if "start" in self.ran:
            if port_open(self.box.port):
                self.rep.add("left-running", "fail", "Something still listens on the app's port after it was stopped.",
                             self.box.url)
            else:
                self.rep.add("left-running", "pass", "The app stopped and released its port.")

    def simple(self, phase, label):
        if not self.plan.get(phase):
            return self.skip(phase, f"no {phase} command was detected; name one in --plan")
        self.ran.add(phase)
        return self.commands(phase, self.plan[phase], f"{phase}-failed", label)

    def install(self):
        return self.simple("install", "Install")

    def build(self):
        return self.simple("build", "Build")

    def test(self):
        repeat = self.plan.get("repeat_tests", 3 if self.scale == "full" else 1)
        for command in self.plan.get("test") or []:
            self.ran.add("test")
            runs = [self.box.run(command, "test", self.args.timeout) for _ in range(repeat)]
            bad = [r for r in runs if r[0] != 0]
            if not bad:
                text = tail(runs[-1][1], 2000)
                if "Ran 0 tests" in text or "no tests ran" in text:
                    self.rep.add("tests-none-found", "warn",
                                 f"The test command succeeded but ran 0 tests: {one_line(command)}",
                                 f"logs/{runs[-1][1].name}")
                else:
                    self.rep.add("tests-failed", "pass",
                                 f"Tests passed {repeat} of {repeat} times: {one_line(command)}",
                                 f"logs/{runs[-1][1].name}")
                continue
            code, log, _ = bad[0]
            why = f"no result within {self.args.timeout}s" if code is None else f"exit {code}"
            flaky = len(bad) < repeat
            self.rep.add("tests-flaky" if flaky else "tests-failed", "fail",
                         f"Tests failed {len(bad)} of {repeat} times ({why}): {one_line(command)}", f"logs/{log.name}", tail(log))
        if "test" not in self.ran:
            self.skip("test", "no test command was detected; name one in --plan")

    def boot(self):
        """Start the app and wait for an answer; return an error message or None."""
        if port_open(self.box.port):
            return f"port {self.box.port} is already in use, so the answers would come from another program", ""
        proc, log = self.box.spawn(self.plan["start"], "start")
        ready, end = self.box.url + self.plan.get("ready", "/"), time.time() + self.args.ready_timeout
        while time.time() < end:
            if get(ready, 3)[0]:
                self.server = proc
                return None, f"logs/{log.name}"
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        exited = proc.poll()
        self.box.stop(proc)
        why = (f"exited with {exited} before it answered" if exited is not None
               else f"did not answer {ready} within {self.args.ready_timeout}s")
        return f"the app {why}. {tail(log)}", f"logs/{log.name}"

    def start(self):
        if not self.plan.get("start"):
            return self.skip("start", "no start command was detected; name one in --plan")
        self.ran.add("start")
        error, log = self.boot()
        if error:
            self.rep.add("start-failed", "fail", error[:200], log, error)
            return False
        self.rep.add("start-failed", "pass", f"The app started: {self.plan['start']}", log)
        return self.smoke(log)

    def smoke(self, log):
        url = self.box.url + self.plan.get("ready", "/")
        status, _ = get(url)
        level = "fail" if status == 0 or status >= 500 else "warn" if status >= 400 else "pass"
        self.rep.add("smoke", level, f"GET {self.plan.get('ready', '/')} answered {status or 'nothing'}", url,
                     tail(self.out / log) if level == "fail" else "")
        return level != "fail"

    def journeys(self):
        return self.simple("journeys", "Journey")

    def checks(self):
        """check.py against the running app and the copied source, merged into this report."""
        self.ran.add("checks")
        argv = [sys.executable, str(Path(__file__).with_name("check.py")), "run", "--project", str(self.box.app),
                "-o", str(self.out / "checks"), "--quiet"]
        page = self.box.url + self.plan.get("site", "/")
        status, kind = get(page) if self.server else (0, "")
        if self.server and status < 400 and "html" in kind:
            argv += ["--site", page]
        else:
            why = "the app is not running" if not self.server else f"{page} answered {status} ({kind or 'no type'}), not a page"
            self.skip("page checks", why)
        config = self.plan.get("checks", {})
        if self.scale != "full":
            argv += ["--only", ",".join([STANDARD_CHECKS, *config])]
        if config:
            text = json.dumps({"checks": config}).replace("{BASE_URL}", self.box.url).replace("{PROJECT}", str(self.box.app))
            path = self.box.root / "checks.json"
            path.write_text(text, encoding="utf-8")
            argv += ["--config", str(path)]
        results = self.out / "checks" / "results.json"
        results.unlink(missing_ok=True)
        proc = subprocess.run(argv, capture_output=True, text=True)
        if not results.is_file():
            self.rep.add("checks-crashed", "fail", "check.py wrote no results.", "", (proc.stderr or proc.stdout)[-300:])
            return False
        idle = []
        for f in json.loads(results.read_text(encoding="utf-8"))["findings"]:
            if f["check"] == "not-configured":
                idle.append(f["tool"])
                continue
            self.rep.add(f"{f['tool']}:{f['check']}", f["status"], f["message"],
                         f["location"].replace(str(self.box.app), "."), f["evidence"], f.get("idea"),
                         f"checks/{f['shot']}" if f.get("shot") else None)
        if idle:
            self.skip("other checks", f"not configured in --plan: {', '.join(idle)}")

    def load(self):
        self.ran.add("load")
        total, url = self.plan.get("load_requests", 200), self.box.url + self.plan.get("ready", "/")

        def one(_):
            t0 = time.time()
            return get(url, 30)[0], time.time() - t0
        with concurrent.futures.ThreadPoolExecutor(20) as pool:
            answers = list(pool.map(one, range(total)))
        bad = sum(status == 0 or status >= 500 for status, _ in answers)
        limited = sum(status == 429 for status, _ in answers)
        times = sorted(t for _, t in answers)
        note = (f"median {statistics.median(times) * 1000:.0f} ms, slowest {times[-1] * 1000:.0f} ms"
                + (f", {limited} rate-limited" if limited else ""))
        notfound = sum(400 <= status < 500 for status, _ in answers)
        level = "fail" if bad else "warn" if notfound > total // 2 else "pass"
        message = f"{bad} of {total} requests failed, 20 at a time ({note})"
        if level == "warn":
            message += f"; {notfound} answered with a 4xx error, so the burst may have hit an error page"
        self.rep.add("load-errors", level, message, url)

    def health(self):
        """A problem description for the running app, or None."""
        exited = self.server.poll()
        if exited is not None:
            return f"its process exited with {exited}"
        status, _ = get(self.box.url + self.plan.get("ready", "/"))
        if not status or status >= 500:
            return f"{self.plan.get('ready', '/')} answers {status or 'nothing'}"
        return None

    def restart(self):
        self.ran.add("restart")
        why = self.health()
        if why:
            self.rep.add("app-died", "fail", f"The app was already down before the restart: {why}.", self.box.url)
        self.box.stop(self.server)
        self.server = None
        end = time.time() + 5
        while port_open(self.box.port) and time.time() < end:
            time.sleep(0.1)
        error, log = self.boot()
        if error:
            self.rep.add("restart-failed", "fail", error[:200], log, error)
            return False
        self.rep.add("restart-failed", "pass", "The app came back after a stop and start.", log)
        if not self.plan.get("after_restart"):
            return self.skip("data after a restart", "no after_restart command in --plan")
        if "journeys" not in self.ran:
            return self.skip("data after a restart",
                             "after_restart checks what the journeys saved, and no journey ran in this lane")
        return self.commands("restart", self.plan["after_restart"], "after-restart-failed", "After-restart check")


def parser():
    p = argparse.ArgumentParser(prog="sandbox.py", description="Test a whole project in a throwaway sandbox.")
    p.add_argument("--project", default=".", help="project directory (default: .)")
    p.add_argument("--scale", choices=[*SCALES, "custom"], help="how much to test; the user chooses, there is no default")
    p.add_argument("--only", help="comma-separated phases to run instead of the scale's own set")
    p.add_argument("--plan", help="JSON file with the commands to run (see the top of this file)")
    p.add_argument("--tests", help="directory of extra tests, copied to .sandbox-tests/ in the sandbox")
    p.add_argument("--show-plan", action="store_true", help="print the commands that would run, and stop")
    p.add_argument("--isolation", choices=("os", "copy"), default="os",
                   help="os: macOS sandbox (default); copy: no OS isolation, for use inside a disposable machine")
    p.add_argument("--timeout", type=int, default=900, help="seconds per command (default 900)")
    p.add_argument("--ready-timeout", type=int, default=60, help="seconds to wait for the app (default 60)")
    p.add_argument("--keep", action="store_true", help="keep the sandbox directory for debugging")
    return _report.base_args(p, "sandbox-report")


def pick_phases(args):
    if args.scale == "custom" and not args.only:
        _report.cannot_run("--scale custom names its phases with --only")
    if not args.only:
        return set(SCALES[args.scale])
    chosen = {n.strip() for n in args.only.split(",") if n.strip()}
    unknown = chosen - set(PHASES)
    if unknown or not chosen:
        _report.cannot_run(f"--only: unknown phase {', '.join(sorted(unknown)) or '(none given)'}; "
                           f"choose from {', '.join(PHASES)}")
    return chosen | ({"start"} if chosen & (NEEDS_APP | {"checks"}) else set())


def main(argv=None):
    args = parser().parse_args(argv)
    project = Path(args.project).resolve()
    if not project.is_dir():
        _report.cannot_run(f"not a directory: {args.project}")
    plan = load_plan(project, args.plan)
    if args.show_plan:
        print(json.dumps(plan, indent=2))
        return 0
    if not args.scale:
        _report.cannot_run(QUESTION)
    phases = pick_phases(args)
    if args.isolation == "os" and not (sys.platform == "darwin" and os.access("/usr/bin/sandbox-exec", os.X_OK)):
        _report.cannot_run("OS isolation needs macOS. Run this inside a disposable container or VM with "
                           "--isolation copy, which copies the project but does not wall it off.")
    if not any(plan.get(p) for p in ("install", "build", "test", "start")):
        _report.cannot_run("no install, build, test or start command was detected; describe them in a --plan file")
    tests = Path(args.tests).resolve() if args.tests else None
    if tests and not tests.is_dir():
        _report.cannot_run(f"--tests: not a directory: {args.tests}")
    out = Path(args.out).resolve()
    if within(project, out):
        _report.cannot_run("--out must not be the project directory or a parent of it")
    marker = out / ".swarm-sandbox"
    if out.exists() and any(out.iterdir()) and not marker.exists():
        owned = False
        try:
            owned = json.loads((out / "results.json").read_text(encoding="utf-8")).get("tool") == "sandbox"
        except (OSError, ValueError, AttributeError):
            pass
        if not owned:
            _report.cannot_run(f"--out {args.out} already holds files that are not a sandbox report; "
                               "give a new directory so nothing is overwritten")
    out.mkdir(parents=True, exist_ok=True)
    marker.touch()  # owns the directory for reruns, even interrupted ones

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so `finally` cleans up
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, lambda *_: sys.exit(129))
    rep = _report.Report("sandbox", project, quiet=args.quiet)
    box = Box(project, plan, args.isolation, out / "logs", plan.get("port") or free_port())
    try:
        box.probe()
        if args.isolation == "copy":
            rep.add("isolation", "warn", "Copy only: commands could read and write this machine and use the network.")
        else:
            opened = ", ".join(plan.get("network", ["install"])) or "no phase"
            rep.add("isolation", "pass", "Writes, home-directory reads and outside connections were refused in a probe. "
                                         f"Network allowed in: {opened}.")
        state, left_out = copy_project(project, box.app, out, plan.get("include", []))
        if tests:
            left_out += [f"--tests {name}" for name in copy_tests(tests, box.app / ".sandbox-tests")]
        if left_out:
            rep.add("files-left-out", "warn", f"{len(left_out)} files were not copied; list one under \"include\" if "
                                              "the project needs it", "", ", ".join(left_out))
        Run(box, plan, phases, args.scale, rep, out, args).go()
        looked, stopped, suspects = box.reap()
        if not looked:
            rep.add("left-behind-processes", "skip",
                    "Processes could not be listed (no /proc and no lsof), so leftovers were not checked.")
        else:
            level = "fail" if stopped else "warn" if suspects else "pass"
            message = (f"{len(stopped)} processes that started in the sandbox outlived the test and were stopped."
                       if stopped else
                       f"{len(suspects)} processes name the sandbox in their command line but did not start in it; "
                       "they were left alone." if suspects else "No process outlived the test.")
            rep.add("left-behind-processes", level, message, "", "; ".join(stopped + suspects))
        changed = [n for n, was in state.items() if fingerprint(project / n) != was]
        rep.add("project-changed", "warn" if changed else "pass",
                f"{len(changed)} project files changed during the test; something else may be editing them" if changed
                else "The original project files are unchanged.", "", ", ".join(changed))
    finally:
        if not box.close(args.keep):
            print(f"could not delete {box.root}", file=sys.stderr)
        elif args.keep:
            print(f"sandbox kept: {box.root}")
    return rep.finish(out, args.strict, f"<p>Scale: {args.scale}. Phases: {', '.join(p for p in PHASES if p in phases)}.</p>")


if __name__ == "__main__":
    sys.exit(main())
