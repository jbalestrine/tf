# MasterChief Architecture: Current Runtime

Updated: 2026-11-23

This is a current-state orientation, not a claim that every route or integration has been independently tested. For the maintainer workflow and evidence labels, see the [Platform and Maintainer Guide](masterchief-platform-guide.md). For live route/file evidence, use the app's [Source Map](/source-map) and [Site Map](/site-map).

## Product shape

MasterChief is a broad Flask web application and DevOps workbench. It is best understood as a **modular monolith with extensions**, not as a uniform service platform or operating-system kernel. Some subsystems have explicit boundaries; others remain legacy routes, standalone pages, or integrations with different runtime assumptions.

The normal request path is:

```text
Browser page or API client
    -> Flask route (main.py or a registered blueprint)
    -> subsystem manager/core service where present
    -> local state store, cloud/provider API, or operating-system tool
    -> response to the page/client
```

Not every route follows every layer in this diagram. Confirm the real route with the live route map before changing code.

## Main runtime layers

| Layer | Locations | Responsibility |
|---|---|---|
| App startup and compatibility routes | [main.py](../main.py) | Flask application setup, shared configuration, and some legacy or inline page/API handlers |
| Route groups | [blueprints/](../blueprints/) | Feature-specific pages and APIs registered with the Flask app |
| Browser interfaces | [templates/](../templates/), root-level HTML, [static/](../static/), [app_features/](../app_features/) | Shared layout, standalone screens, scripts, styles, and extension UIs |
| Shared services | [core/](../core/), [managers/](../managers/) | Reusable state, configuration, validation, orchestration, integrations, and helpers |
| Extension packages | [app_features/](../app_features/) | Manifest-based packages discovered by [managers/feature_loader.py](../managers/feature_loader.py) |
| Configured feature handlers | [features/](../features/) | A separate handler/configuration system with create, enable, disable, and export operations |
| Add-ons, IaC, and pipelines | [addons/](../addons/), [modules/](../modules/), [pipelines/](../pipelines/) | Optional automation, reusable infrastructure/configuration content, and delivery workflows |
| State and user content | [data/](../data/) | Runtime settings and state, generated output, and imported/uploaded material; inspect the specific store before editing |
| Verification | [tests/](../tests/), [.github/workflows/](../.github/workflows/) | Automated checks with subsystem-dependent coverage |

### Extension systems are distinct

`app_features/` packages, the `features/manager.py` handler system, uploaded add-ons, and the IaC modules do not share one universal load/permission/deployment contract. A new component should follow the mechanism used by its closest maintained peer, and its route, configuration, permissions, and tests should be documented.

### Data and integrations

The repository uses multiple state mechanisms, including JSON files and SQLite-backed stores. Some operations also call cloud APIs, external identity providers, local executables, or services such as Prometheus/Grafana/Loki. Consequently, source code alone does not establish whether an integration is usable: credentials, roles, feature flags, local dependencies, network access, and provider-side resources must be checked separately.

Treat imported project files under `data/uploads/` and generated artifacts as user/runtime content unless a maintained manifest and route prove otherwise. Do not count those files as first-party features or commit secrets from runtime data.

## Find the authoritative implementation

1. Open [Features](/features#capability-catalog) for the curated component list and configured feature handlers.
2. Search the [Source Map](/source-map) by page URL or component; it connects selected UI areas to code and tests.
3. Use the [Site Map](/site-map) to search the current Flask route table and workspace files.
4. Inspect the owning implementation and focused tests before changing behavior.
5. Use [Manager](/manager) to understand planned work, dependencies, blockers, and completion evidence.

The curated page-to-file index is [docs/source_map.json](source_map.json). It is intentionally not a copy of every workspace file; the running site map supplies the broad inventory, including legacy and imported content.

## Change boundary

Prefer a focused change within the owning subsystem. Do not move code into a new service, make every module use a new abstraction, or rewrite `main.py` as a prerequisite to ordinary feature work. First add traceability and tests at a real boundary, then refactor only where a specific change or operational need justifies it.

The earlier versions of this document described a more uniform module API and lifecycle as design intent. They should not be read as proof that all current pages and workflows use those mechanisms.
