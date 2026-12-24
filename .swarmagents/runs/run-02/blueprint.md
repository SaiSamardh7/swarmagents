# Run 02: sandbox test in the skill

Mode: Solo, inline builder, one independent verifier. Evidence: one script, one reference and the skill text that calls it.

User request (2026-12-24): add full-size sandbox testing to the skill, run by its agents; whenever it runs, it asks the user what scale they want.

Acceptance criteria
- AC-1: the skill tells the orchestrator to ask Quick, Standard, Full or Custom before every sandbox test, and the script cannot start without a scale.
- AC-2: the script installs, builds, tests, starts, uses, loads and restarts a throwaway copy; the original project is not modified.
- AC-3: on macOS, project commands cannot write outside the copy, read home or the original project, or reach the network after install; if a wall is down nothing runs.
- AC-4: a phase that did not run is reported as not tested, never as a pass.
- AC-5: QA agents have lanes that fit the existing launch limits.
- AC-6: planted defects are caught, a healthy app stays clean, existing tests stay green.

Assumptions: macOS sandbox-exec, because Docker is not installed on the user's machine. No live model run: the user has not approved the spend.
