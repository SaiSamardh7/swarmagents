# Sandbox testing

A sandbox test takes a throwaway copy of the whole project and does what a new user or a server would do: installs it, builds it, runs its tests, starts it, uses it, loads it, and restarts it. `scripts/sandbox.py` does the mechanical part. The QA agents write the journeys, read the reports and give the verdict.

Use it at the Testing Gate for a software candidate that can be installed or run, and whenever the user asks for one. Do not offer it for a document, a research report, or a Direct-mode edit.

## Ask for the scale, every time

The user chooses the scale for each sandbox test. Before starting, show the detected commands (`python3 scripts/sandbox.py --show-plan --project <dir>`) and ask one question:

> What scale should the sandbox test run at?
>
> - **Quick**: install, build, run the project's own tests, start it, one smoke request.
> - **Standard**: Quick, plus the main user journeys, the page checks (clicks, forms, accessibility, layout), and the secret and dependency checks.
> - **Full**: Standard, plus every page check, the tests three times to expose flaky ones, a burst of requests, and a restart that checks saved data is still there.
> - **Custom**: name the parts you want.

Add which one you recommend and why, how many agents it will use, and whether it needs the network to install packages.

- Do not pick a scale for the user, reuse one from an earlier run or from memory, or infer it from the execution mode. The script has no default and exits 2 without `--scale`.
- A scale the user named in the request for this run is the answer; do not ask again.
- Retesting a repair in the same run keeps the scale already chosen. A larger scale is a new question.
- If the user declines or cannot answer, do not run it. Record `sandbox_test.ran: false` with the reason, and report the candidate as not sandbox-tested.

## Which agents do what

The scale sets how much is tested, not how many workers may run. The execution mode's launch limits still apply.

| Scale | Solo and Lean | Full and Persistent |
|---|---|---|
| Quick | The QA owner runs it | The QA owner runs it |
| Standard | The QA owner runs it and writes the journeys | QA owner, plus one helper for journeys |
| Full | The QA owner runs the lanes one after another | QA owner, plus up to two helpers, one lane each |

Lanes for a Full test. Each lane gets its own sandbox, port and report directory, so lanes can run at the same time:

| Lane | Owner | Command options |
|---|---|---|
| Build and resilience | QA owner | `--only install,build,test,start,load,restart` |
| Journeys and saved data | Helper 1 | `--only install,build,start,journeys,restart --tests <its test dir>` |
| Pages, data and security | Helper 2 | `--only install,build,start,checks` |

Run the page lane alone when its timing numbers matter, because other lanes slow the machine down. When one agent does everything, run `--scale full` once instead of three lanes. `after_restart` commands are judged only in the lane that also runs the journeys that saved the data; any other lane reports that part as not tested.

A helper's task packet holds the acceptance criteria it covers, the plan file, its lane's command, and this rule: test only inside the sandbox, never edit the project, and report failures with the log path instead of fixing them. Agents that wrote the code may help write journeys but do not judge them. Only the QA owner issues the verdict.

## Plan and journeys

Detection covers `package.json`, `requirements.txt`, a `tests/` directory and a static `index.html`. For anything else, write a plan file in the run directory; the top of `sandbox.py` lists every key. Commands see `PORT`, `HOST` and `BASE_URL`.

```json
{
  "start": "python3 server.py --port $PORT",
  "ready": "/health",
  "journeys": ["python3 .sandbox-tests/create_order.py"],
  "after_restart": ["python3 .sandbox-tests/order_still_there.py"],
  "env": {"SESSION_SECRET": "test-only"},
  "checks": {"api_audit": {"args": ["--spec", "{PROJECT}/openapi.json", "--base-url", "{BASE_URL}"]}}
}
```

- Derive one journey from each acceptance criterion a user can see. A journey is a script that exits non-zero when the result is wrong, not merely when the request fails.
- Put invented values in `env`. Never put a real key, password or production address in a plan. If the project cannot start without a real service, say what is missing and leave that part not verified.
- `allow_local_ports` opens a database port on the user's own machine, and a test may write to that database. Ask the user first, naming the port.

```bash
python3 scripts/sandbox.py --project . --scale full --plan <run-dir>/sandbox.json --tests <run-dir>/sandbox-tests --strict -o <run-dir>/sandbox
```

## What the sandbox protects, and what it does not

On macOS, project commands can write only inside the copy; cannot read home directories, the original project, your preferences or other processes’ environments; cannot launch apps, signal or inspect anything outside; and cannot reach the network after the install phase. The script probes this first and runs nothing if a wall is down. It is not a virtual machine: do not use it on code you believe is malicious.

On other systems there is no OS isolation, and the script exits 2. `--isolation copy` runs with only a copy and a clean environment. Use it inside a container or virtual machine that is itself disposable. Anywhere else, ask the user first and say plainly that the commands can reach their files and network.

## Reading the result

- `fail` goes to the Managerial Recovery Loop with its log from `<out>/logs/`.
- `tests-flaky` is a defect, not noise: the same tests passed and failed on the same code.
- `files-left-out` names secret files and outside links that were not copied. If the app fails to start because of one, supply a test value.
- `phase-not-run` means not verified. List those phases in the Verification Report; they are never a pass.
- The burst of requests looks for errors under concurrency. It says nothing about production capacity.
- `left-running` and `left-behind-processes` mean something the app started outlived it. The sandbox stops it and reports it; the defect is the app's. Anything still working inside the sandbox directory counts as the sandbox's own, a shell parked there included, so do not keep one open in it.
