# Archetype Studio

Archetype Studio is a separately loadable MasterChief feature. Restart the app
after adding it; the feature loader discovers it under `app_features` and adds
the **Archetype Studio** navigation entry. It uses the host's admin and
same-origin guards. It is also available at `/ext/archetype_studio/`.

Click a stencil to add it. Drag shapes, edit labels and dimensions in the
inspector, and use Connect to add labeled solid or dashed arrows. Boundaries
can be resized around other shapes. Pan with the Pan tool and zoom using the
mouse wheel or toolbar. The hub-and-spoke button replaces the canvas with an
editable starter; confirm replacement before continuing.

The searchable starter library covers diagramming, compute, networking, data,
integration, identity, security, operations, analytics, AI, DevOps and
governance. Its built-in entries are labeled generic shapes, not official
Azure artwork or deployable resource definitions. The library is a starter
set, not an exhaustive catalog of enterprise services.

Download JSON to back up or transfer a diagram and reopen it later. Server
saves are stored under `data/archetype_studio/` and are shared between users
who have feature access; back up this directory separately. Saving an existing
name requires explicit confirmation. The directory is Git-ignored, not
encrypted. Never store credentials or private keys in diagram content.

To use official Azure artwork, obtain SVG files from
[Microsoft's Azure icon library](https://learn.microsoft.com/en-us/azure/architecture/icons/)
and use **Import SVG / PNG**. Review Microsoft's usage terms. Imported image
data is embedded in the diagram; keep diagrams below 4 MB. Microsoft supplies
its Azure icons as SVGs, not VSSX stencils.

## Azure resource plans and IaC exports

Architecture diagrams are informational by default. Change **Map purpose** to
**Azure resource plan** to explicitly opt into infrastructure review and
export. The separate Azure resource plan starter includes a resource group,
VNet/subnet, Linux App Service plan and Web App, Log Analytics, and
workspace-based Application Insights. Review all example names and settings
before use. The resource-group shape is created by Terraform, but is only a
scope marker for ARM; an ARM deployment target resource group must already
exist and match the configured name.

The supported resource shapes are resource groups, VNets, subnets, directional
VNet peerings, NSGs/rules, storage accounts, storage private endpoints and DNS,
Linux App Service plans/Web Apps, API Management, Log Analytics workspaces,
and workspace-based Application Insights. Configure each supported shape in
the inspector. References are explicit; drawn lines do not create Azure
dependencies. The same opt-in purpose and review/report approach is intended
for future architecture maps, while each added Azure resource type still
requires explicit validation and a translator.

Use **Review IaC** to select Terraform or ARM and inspect the configuration,
output, omissions, and limitations. Validated mode blocks export if a resource
is unsupported or incomplete. Draft mode exports only complete supported
resources and lists every omitted shape. Draft Terraform JSON is deliberately
not named `.tf.json` to avoid accidental application; it is not
deployment-ready. Validated Terraform output is `main.tf.json` and uses
AzureRM provider 4.x; supply credentials and `ARM_SUBSCRIPTION_ID` separately.
ARM is a resource-group-scope template (`azuredeploy.json`) for one existing
resource group; it does not create that group. Do not store credentials in
diagrams.

PNG/JPEG reference images may be added as low-opacity tracing backgrounds
(under 2 MB and 16 megapixels). They are embedded in JSON/server saves and SVG
exports. Shapes are not recognized or proposed automatically from image
pixels; add and configure resource stencils yourself. Any future AI image
proposals must remain optional and require review before generating IaC.

Peerings are directional; configure two shapes for bidirectional peering.
Lines are visual only. To associate an NSG, select it in the subnet inspector.
Add individual NSG rule shapes for explicit allow/deny rules; Azure's default
rules remain in effect. Rules support IPv4/IPv6 addresses, CIDRs, `*` and the
VirtualNetwork, AzureLoadBalancer, and Internet service tags. Priority is
unique per NSG and direction.

Storage is provisioned with public network access disabled. For private access,
add a private DNS zone for each selected storage subresource (blob, file,
queue, table or dfs), a private endpoint selecting that zone, storage account
and subnet, and DNS VNet link shapes for every client VNet that needs to resolve
the name. DNS links do not enable VM autoregistration. For ADLS Gen2, both dfs
and blob endpoints may be needed; hierarchical namespace configuration is not
yet supported. Links and endpoint configuration are explicit; the exporter
does not infer them from visual lines or guarantee connectivity. Review route
tables, DNS forwarding, NSG rules, private endpoint network policies, firewall
and client access separately. Existing Azure resources are not imported into Terraform state.
The checks cover the supported fields, not every Azure naming rule, policy,
quota, regional availability, security control or production requirement.
Review the generated report, `terraform validate` and `terraform plan`, and
obtain appropriate approval before applying. Generating code never deploys.

VMs, databases, ExpressRoute, non-storage private endpoints, Entra ID, native
Visio stencil import and native VSDX export are not implemented. SVG is a
presentation-oriented vector export, not an editable Visio document. Generated
Terraform and ARM are review artifacts only; no Azure deployment is performed.
