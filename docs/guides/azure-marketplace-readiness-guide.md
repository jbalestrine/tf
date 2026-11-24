# Azure Marketplace Readiness: MasterChief

**Assessment date:** 2026-11-23
**Status:** Engineering assessment only. This is not a Microsoft certification, deployment result, legal opinion, or Partner Center approval.

## Bottom line

MasterChief is **not ready to publish as a dependable commercial Azure Marketplace product today**. The repository contains an Azure deployment-template draft and many useful platform capabilities, but there is no evidence here of a repeatable production deployment, Marketplace package validation, customer-isolated SaaS lifecycle, or completed Partner Center certification.

Treat `infra/azure/azuredeploy.json` and `infra/azure/createUiDefinition.json` as a starting point for a deployment experiment, not as a verified Marketplace package. Do not upload them or describe them as production-ready until the checks below pass.

## Choose the offer model before building the package

Microsoft's current publishing guide distinguishes Azure Application plans from SaaS:

| Model | What it means | Fit to investigate |
|---|---|---|
| **Azure Application — Solution Template** | Customer deploys and manages resources. The plan is not transactable through Microsoft Marketplace. | Possible deployment path for a customer-operated installation, but it does not by itself sell a software subscription through Marketplace. |
| **Azure Application — Managed Application** | Deploys into a customer's Azure subscription and can be transactable. Managed-application monthly/metered pricing is for the management fee, not software/IP, Azure infrastructure, or add-ons. | A possible first commercial deployment experiment if the product is deliberately designed for a customer tenant and its management model fits. |
| **SaaS** | Publisher hosts the application and operates its customer data and service. | A larger product change: transactable SaaS requires Marketplace fulfillment lifecycle integration. Its landing page must support the Marketplace Entra ID or Microsoft account identity context, and buyers must be able to sign in to the SaaS app with Microsoft Entra SSO. |

These are not interchangeable packaging choices. Select based on the customer, deployment boundary, licensing, and who operates the service. Review Microsoft's current requirements before creating an offer; offer types and technical requirements can change.

## What is evidenced in this repository

- ARM deployment artifacts exist under `infra/azure/`. They describe Azure resources such as App Service, Storage, Key Vault, and Application Insights.
- The app is a broad Flask workbench with local operations and optional provider integrations. Some capabilities depend on local tools, operating-system access, credentials, or external services; the repository does not establish that all of them work in the proposed App Service environment.
- Authentication code includes local RBAC sign-in and optional identity-provider configuration. That is not evidence of Marketplace subscription fulfillment, a SaaS tenant lifecycle, or tested customer isolation.
- Automated tests and CI workflows exist, but no Marketplace package validation, successful clean Azure deployment, scale/recovery test, or certification result was found as evidence for this assessment.
- `setup.py` classifies the package as Beta. A commercial offer needs a sharply defined supported product and operating envelope, not merely a large feature list.
- The ARM draft derives its default Flask secret with ARM `uniqueString(...)`. This is deterministic and should not be used as a production secret-generation strategy. `auth_config.py` also contains placeholder fallback values that must be reviewed in the actual deployment configuration.
- The `data/` directory contains multiple kinds of mutable state and user/imported content. A production deployment needs explicit data ownership, durable storage, migration, backup, restore, and tenant-isolation behavior.

## Blocking work before a public offer

1. **Pick one sellable product outcome.** Define the target buyer, supported tasks, edition, boundaries, and which of the current workbench's optional tools are included. Avoid marketing the entire repository as a uniform enterprise control plane.
2. **Choose and prove the deployment model.** Deploy from a clean environment with only documented prerequisites. Verify startup, persistent state, identity, upgrades, rollback, and failure recovery in the chosen Azure architecture.
3. **Harden identity and secrets.** Remove insecure/placeholder defaults from production paths, use cryptographically secure secret provisioning, establish least privilege, test authorization boundaries, and document identity/data handling.
4. **Define the supported runtime.** Separate required from optional dependencies; document local OS features that are unavailable in hosted Azure; produce a supported configuration and health checks.
5. **Make operations supportable.** Establish versioned data migrations, backup/restore drills, logs/metrics, patch/update strategy, incident response, support contacts, and a release process.
6. **Build the chosen Marketplace integration.** For an Azure Application package, use the exact required root filenames `mainTemplate.json` and `createUiDefinition.json`, validate with Microsoft's ARM Template Test Toolkit and the relevant portal/deployment workflow, and test the resulting app. For transactable SaaS, implement the Marketplace fulfillment and sign-in/onboarding requirements.
7. **Complete Partner Center and business readiness.** Publisher enrollment, listing content, pricing, support commitments, privacy/legal terms, and Microsoft's review are separate from code readiness.

## Recommended sequence

1. Use the Manager work plan to finish the architecture catalog's Deployment Center vertical slice.
2. Select one narrow, demonstrable customer workflow and make it fully testable without AI.
3. Define a minimal Azure-hosted profile and validate clean install, configuration, security, persistence, updates, and recovery.
4. Interview prospective users and select Solution Template, Managed Application, or SaaS based on real operating needs and the desired transaction model.
5. Build only the corresponding Marketplace integration, then validate privately before considering a public listing.

The customer-hosted Azure Application/Managed Application path is the most plausible **deployment experiment** suggested by the current ARM draft. It is not yet a recommendation to sell that plan: product scope, package validation, operating costs, license model, customer support, and safe hosting remain unproven. SaaS is a substantially larger step because it changes how identity, tenancy, provisioning, data, and service operations work.

## Microsoft references

- [Publishing guide by offer type](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/publisher-guide-by-offer-type)
- [Plan an Azure managed application](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/plan-azure-app-managed-app)
- [Metered billing for managed applications](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/azure-app-metered-billing)
- [Plan a SaaS offer](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/plan-saas-offer)
- [Microsoft Entra ID and transactable SaaS offers](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/azure-ad-saas)
- [SaaS fulfillment APIs](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/pc-saas-fulfillment-apis)
- [Test and publish an Azure application offer](https://learn.microsoft.com/en-us/partner-center/marketplace-offers/azure-app-test-publish)
- [Microsoft Marketplace certification policies](https://learn.microsoft.com/en-us/legal/marketplace/certification-policies)
