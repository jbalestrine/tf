# MasterChief Platform and Maintainer Guide

Updated: 2026-11-23

This guide is the human-readable starting point for understanding and maintaining MasterChief. It is intentionally an index and workflow, not a claim that every route or integration is production-ready. Use the application source, tests, live route inventory, and Manager work items as evidence.

## Start here

- [About](/about) summarizes the product and current delivery status.
- [Features](/features#capability-catalog) combines the curated capability index with configured feature-handler management.
- [Source Map](/source-map) connects selected pages and components to files and routes. Its code-level view requires platform-admin access.
- [Site Map](/site-map) inventories registered routes and workspace files and reports route/file relationship gaps.
- [Manager](/manager) is the source of truth for planned, active, completed, blocked, and dependency-linked work.
- [Project Workspace](/project-workspace), [Pipelines](/pipelines), [Deployment Center](/deploy-center), and [Archetype Studio](/ext/archetype_studio/) are examples of product work surfaces.

## What MasterChief is today

MasterChief is a broad, locally operated Flask application and DevOps workbench. It combines a web UI, Python services and managers, registered Flask blueprints, older inline routes, extension packages, optional integrations, infrastructure templates, and imported user/project content.

It is not one uniform plugin system or a conventional operating-system kernel. In particular:

- `main.py` remains an application entry point and contains some legacy routes and templates. Many other routes live in `blueprints/`.
- `app_features/` contains manifest-based extension packages discovered by `managers/feature_loader.py`.
- `features/manager.py` manages a separate set of configurable feature handlers. It is not the same extension mechanism as `app_features/`.
- `addons/`, `modules/`, `pipelines/`, `core/`, and `managers/` each have different responsibilities and maturity. Do not assume that a directory name means every item is loaded or production-ready.
- `data/` contains runtime state, settings, and imported artifacts. It is not all source code; uploaded or extracted project content must not be presented as first-party MasterChief capability.
- Optional cloud, identity, model, and observability integrations require their own credentials, permissions, local tools, and live validation.

## Where to look in the repository

| Area | Primary location | What to expect |
|---|---|---|
| Application and route wiring | `main.py`, `blueprints/` | Flask startup, routes, APIs, and some compatibility/legacy code |
| Core services | `core/`, `managers/` | Shared configuration, validation, orchestration, state, and platform services |
| Extension packages | `app_features/` | Manifest-driven pages and routes; each package has a `feature.json` |
| Configured handlers | `features/` | Feature-handler configuration, creation, and enable/disable management |
| Add-ons and IaC modules | `addons/`, `modules/`, `pipelines/` | Optional automation, Terraform/Ansible/DSC content, and delivery definitions |
| Browser UI | `templates/`, root-level HTML, `static/`, extension templates/static | Shared layout plus standalone and extension-specific interfaces |
| Runtime state and imported content | `data/` | JSON, SQLite-backed stores, generated output, credentials/configuration, and user imports; inspect the specific store before editing |
| Automated checks | `tests/`, `.github/workflows/` | Focused tests and CI workflows; coverage differs by subsystem |
| Human documentation | `docs/`, root-level `README`/setup guides | Guides and maps; some older documents describe intended architecture and need reconciliation |

Use the [live Source Map](/source-map) to trace selected pages to code. Use the [live Site Map](/site-map) for the broader route/file inventory. The curated source map is maintained in `docs/source_map.json`; the route list is derived from the running Flask app. These tools are more useful than a manually copied list of every file, especially because the repository contains uploaded projects and generated artifacts.

## Evidence and status language

Use these labels consistently in About, Features, and Manager:

- **Available**: the relevant page or behavior exists in the current app. This does not by itself prove production readiness.
- **Partial**: some of the described workflow exists, while named scope, complete user journeys, or verification is missing.
- **Configuration-dependent**: code exists, but an external account, credential, permission, service, model, or local executable is needed.
- **Planned**: tracked as future work; do not describe it as an existing capability.
- **Backburner**: intentionally deferred. In Manager, use To Do with a low priority and a `backburner` tag; do not use Done.

For integrations, record separately whether code exists, configuration is present, and a live end-to-end operation was tested. A UI, route, or template is not proof of a successful external deployment.

## Work-completion workflow

Use this workflow for every capability, with or without AI:

1. **Find the owning component.** Start in Features, then use Source Map or Site Map to identify the page, route, source files, state store, and existing tests.
2. **State the user outcome and boundary.** Write what should happen, what must not happen, which permissions are needed, and which external systems are in scope.
3. **Record the work in Manager.** Use an epic/story/task hierarchy where useful. Add only real prerequisites, observable acceptance criteria, blockers, and a responsible next step.
4. **Implement one vertical slice.** Keep changes local to the owning subsystem and preserve existing behavior. Do not copy application code into diagrams or chat history.
5. **Verify the exact behavior.** Run the smallest relevant test set, then exercise the user workflow. Report unavailable credentials or untested provider behavior explicitly.
6. **Update the references.** When a page, route, or ownership relationship changes, update `docs/source_map.json`. Update this guide and the About/Features status only when the evidence changes.
7. **Close the loop.** Record test evidence and remaining limitations in Manager before marking the work Done. If it is deferred, keep it visible as Backburner rather than claiming completion.

## Keeping AI optional

The source code, configuration schema, tests, and persisted application data must remain the source of truth. Echo or another assistant can help navigate references, explain dependencies, or draft a change, but:

- the feature must remain usable without an AI service;
- a person must be able to inspect and edit the same source through normal development tools;
- AI-generated changes must have a reviewable diff and focused verification;
- no critical workflow, permission rule, or project decision may exist only in conversation history.

## Azure Marketplace readiness

The files under `infra/azure/` are deployment-template work, not evidence of a certified, successfully deployed, or transactable Marketplace offer. Offer type, packaging, security, operations, customer identity, licensing, and Partner Center validation are separate work. See the [Marketplace readiness assessment](guides/azure-marketplace-readiness-guide.md) and current Microsoft documentation before making a readiness or sales claim.
