# MasterChief Documentation

This index separates current maintenance references from subsystem guides and older design material. For the live state, use the running app's route and source catalogs as well as the repository.

## Current platform references

- [MasterChief Platform and Maintainer Guide](masterchief-platform-guide.md) — what the platform is, where code lives, how to classify evidence, and a repeatable workflow that does not require AI.
- [Architecture](ARCHITECTURE.md) — current runtime shape and caveats about the earlier target-architecture design.
- [Source Map registry](source_map.json) — curated page/component-to-file references. The running [Source Map](/source-map) also adds route information and clickable code links.
- [Route baseline](route_baseline.json) and [template map](template_map.json) — generated inventories; verify against the running application because registrations can change.
- [API documentation index](api/README.md) — API references.

## Development and operations

- [Getting Started](GETTING_STARTED.md)
- [Installation](installation.md)
- [Configuration](configuration.md)
- [Module Development](MODULE_DEVELOPMENT.md)
- [Runbooks](runbooks/README.md)
- [Best Practices](BEST_PRACTICES.md)

Some setup and module guides describe particular tools or earlier layouts. Before copying commands, confirm that their paths and prerequisites match the current runtime and target environment.

## Major subsystems

- **Echo:** [overview](ECHO.md), [chat](ECHO_CHAT.md), [usage](ECHO_USAGE.md), [persistent memory](ECHO_PERSISTENT_MEMORY.md)
- **Data upload and ingestion:** [upload quickstart](UPLOAD_QUICKSTART.md), [upload API](DATA_UPLOAD_API.md), [implementation notes](../DATA_UPLOAD_IMPLEMENTATION.md)
- **Azure:** [Azure Studio subscription guide](guides/azure-studio-subscription-guide.md), [Azure deployment example](examples/azure-deployment.md)
- **Marketplace:** [evidence-based Azure Marketplace readiness assessment](guides/azure-marketplace-readiness-guide.md)

## Live in-app references

The local application provides richer clickable references than a static file list:

- [Features](/features#capability-catalog) — curated capability/source catalog plus configured feature handlers.
- [Source Map](/source-map) — selected components and files, with Web IDE/VS Code links (platform-admin access required).
- [Site Map](/site-map) — registered routes, workspace files, and route/file connection checks.
- [Manager](/manager) — epics, work items, completion, blockers, and dependencies.

## Status and contribution rule

Source code establishes what exists; tests establish which behavior is checked; runtime configuration establishes which integrations are usable; Manager establishes planned and blocked work. Keep those claims separate. When a route or page changes, update the source map. When behavior changes, add or update focused tests. Change About/Features status only when the evidence changes.
