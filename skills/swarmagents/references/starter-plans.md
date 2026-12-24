# Starter Plans

Five plans the Orchestrator can adapt instead of planning from scratch. They are starting points, not staffing targets: size every plan from the real work, merge or drop items the task does not need, and let the mode follow the count of genuinely independent items (see "Execution Mode and Team Model" in SKILL.md). A plan that fits on one builder runs Solo even if its template lists four items.

Each plan gives when it fits, the usual mode and why, a work graph in the inline format that `tools/plan_check.py` reads, the contracts to fix before parallel work starts, and the check scripts for the testing gate. Replace the paths with the project's real ones, then run `python3 tools/plan_check.py` on the graph before launching anyone.

## Landing page

**Fits:** one marketing or announcement page, a few sections, a form or a call to action, no accounts or stored data.

**Mode:** Solo. One builder owns the page, because layout, tokens, and copy are tightly coupled and splitting them creates integration work, not speed. Go Lean only if a second page or a real form backend appears.

```yaml
items:
  - {id: LP-01, title: page and styles, status: ready, wave: 1, depends_on: [], writes: [site/index.html, site/styles.css]}
  - {id: LP-02, title: verification and review, status: blocked, wave: 2, depends_on: [LP-01], writes: [.swarmagents/runs/run-01/verification.yml]}
```

**Fix first:** section list and copy outline, design tokens (colors, type scale, breakpoints), the call-to-action target.

**Testing gate:** `click_audit.py`, `layout_audit.py`, `a11y_audit.py`, `visual_diff.py` against the approved mockup, `doc_audit.py` if there is a README.

## Small CRUD web app

**Fits:** one entity or a few, list/create/edit/delete screens, a small server, a database file or a single table, one user role.

**Mode:** Lean. The data layer and the screens have separate write scopes and meet at one API schema, so two builders are real parallelism; more than that is not.

```yaml
items:
  - {id: CR-01, title: data model and API, status: ready, wave: 1, depends_on: [], writes: [server/api/**, server/models/**, db/migrations/**]}
  - {id: CR-02, title: screens and client state, status: ready, wave: 1, depends_on: [], writes: [web/src/**]}
  - {id: CR-03, title: wire client to API, status: blocked, wave: 2, depends_on: [CR-01, CR-02], writes: [web/api-client.js, tests/e2e/**]}
  - {id: CR-04, title: verification and review, status: blocked, wave: 3, depends_on: [CR-03], writes: [.swarmagents/runs/run-01/verification.yml]}
```

**Fix first:** entity fields and types, the API request, response, and error schema (versioned), route map, validation rules, empty/loading/error states.

**Testing gate:** `click_audit.py` (every button and form), `api_audit.py` against the running server, `a11y_audit.py`, `layout_audit.py`, `secret_scan.py`, `dep_audit.py`.

## REST API with a database

**Fits:** a service with several resources, authentication, migrations, and consumers that exist outside this repo.

**Mode:** Lean as drawn: at most two items run at once. Go Full only when there are three or more resources with separate ownership, so five or more items can run at once. The schema and the API contract gate everything else, so they come first and alone.

```yaml
items:
  - {id: API-01, title: schema and migrations, status: ready, wave: 1, depends_on: [], writes: [db/schema.sql, db/migrations/**]}
  - {id: API-02, title: OpenAPI contract, status: ready, wave: 1, depends_on: [], writes: [api/openapi.yml]}
  - {id: API-03, title: auth and session handling, status: blocked, wave: 2, depends_on: [API-01, API-02], writes: [server/auth/**]}
  - {id: API-04, title: resource handlers, status: blocked, wave: 2, depends_on: [API-01, API-02], writes: [server/resources/**]}
  - {id: API-05, title: integration tests, status: blocked, wave: 3, depends_on: [API-03, API-04], writes: [tests/integration/**]}
  - {id: API-06, title: verification and review, status: blocked, wave: 4, depends_on: [API-05], writes: [.swarmagents/runs/run-01/verification.yml]}
```

**Fix first:** the OpenAPI document and error format (versioned), table definitions and migration ownership, the auth scheme and its failure responses, pagination and id conventions.

**Testing gate:** `api_audit.py`, `secret_scan.py`, `dep_audit.py`, `doc_audit.py` for the API docs.

## Research report

**Fits:** a question or comparison that needs several sources, a cited answer, a recommendation. Not software; follow `general-tasks.md` for the role mapping.

**Mode:** Lean as drawn, with two independent sub-questions; Solo for one, Lean for up to four. Researchers each own distinct sub-questions so no two touch the same section.

```yaml
items:
  - {id: RR-01, title: brief and criteria, status: ready, wave: 1, depends_on: [], writes: [report/brief.md]}
  - {id: RR-02, title: sub-question A notes, status: blocked, wave: 2, depends_on: [RR-01], writes: [report/notes-a.md]}
  - {id: RR-03, title: sub-question B notes, status: blocked, wave: 2, depends_on: [RR-01], writes: [report/notes-b.md]}
  - {id: RR-04, title: integrate and write, status: blocked, wave: 3, depends_on: [RR-02, RR-03], writes: [report/report.md]}
  - {id: RR-05, title: citation verification, status: blocked, wave: 4, depends_on: [RR-04], writes: [.swarmagents/runs/run-01/verification.yml]}
```

**Fix first:** the questions the report must answer, audience and length, the source quality bar, one citation format.

**Testing gate:** `cite_audit.py` (every citation resolves and says what is claimed), `doc_audit.py` (headings, table of contents, links).

## Data analysis

**Fits:** a dataset and a question: clean it, compute, chart, explain. The deliverable is a short written finding with reproducible numbers.

**Mode:** Lean as drawn, because the metrics and the charts are independent once the data is clean. Solo if one builder can do both. Cleaning must finish before anyone computes, so the graph is otherwise sequential; parallelism appears only across independent slices or charts.

```yaml
items:
  - {id: DA-01, title: load and clean data, status: ready, wave: 1, depends_on: [], writes: [analysis/clean.py, data/clean.csv]}
  - {id: DA-02, title: compute the metrics, status: blocked, wave: 2, depends_on: [DA-01], writes: [analysis/metrics.py, out/metrics.json]}
  - {id: DA-03, title: charts, status: blocked, wave: 2, depends_on: [DA-01], writes: [analysis/charts.py, out/charts/**]}
  - {id: DA-04, title: write findings, status: blocked, wave: 3, depends_on: [DA-02, DA-03], writes: [report/findings.md]}
  - {id: DA-05, title: recompute and review, status: blocked, wave: 4, depends_on: [DA-04], writes: [.swarmagents/runs/run-01/verification.yml]}
```

**Fix first:** the cleaned data schema (column names and types), the metric definitions, the file the charts read, the chart style.

**Testing gate:** `doc_audit.py` on the findings, `cite_audit.py` if sources are cited, and a recompute of every headline number from `out/metrics.json` by someone who did not write it. No script does that last check yet.
