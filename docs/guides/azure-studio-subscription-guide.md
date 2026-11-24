# Azure Studio & Subscription Management Guide

MasterChief provides a dedicated, browser-native **Azure Studio** (`/azure-studio`) that allows you to manage subscriptions, provision cloud resources, execute audited Azure CLI commands, and run CI/CD deployment pipelines without dropping into a local terminal.

---

## 1. Connecting a Subscription

You can connect as many Azure subscriptions as you manage. All connected subscriptions are stored and become instantly switchable.

### Step-by-Step:
1. Navigate to **/azure-studio** in MasterChief.
2. In the top context strip, next to **Active Subscription**, click the **`+ Connect`** button.
3. In the modal:
   * **Subscription ID (UUID):** Enter your Azure Subscription ID (e.g. `5c8a97c6-d5b8-4665-9164-5da92f83509e`).
   * **Friendly Name / Label:** Enter a recognizable name (e.g. `Production Web Apps`, `Staging Cluster`).
   * **Tenant ID (Optional):** Enter your Microsoft Entra Tenant ID if targeting a specific directory.
4. *(Optional)* If the subscription belongs to a different tenant or requires dedicated credentials:
   * Expand **"Authenticate with Service Principal"**.
   * Enter your **App / Client ID**, **Client Secret**, and **Tenant ID**.
5. Click **Connect & Fetch Resources**.

The subscription will be saved, set as the active target, and its resource groups and live assets will immediately populate on the screen.

---

## 2. Switching Between Subscriptions Interchangeably

MasterChief makes jumping between subscriptions a **one-click operation**:

1. In the top context strip of **Azure Studio**, click the **Active Subscription** dropdown.
2. Select any of your connected subscriptions.
3. **What happens automatically:**
   * Azure Studio updates its active context.
   * The backend sets the server's active Azure CLI target to that subscription (`az account set --subscription <id>`).
   * The sidebar reloads all **Resource Groups** belonging to that subscription.
   * The resource table and KPI counters refresh with that subscription's live resources.
   * The embedded **AZ-CLI Console** prompt updates to `az (<sub-id>)>`.
   * **Pipeline Studio** (`/pipelines`) immediately inherits the newly selected subscription for any deployment steps.
   * **Multi-Cloud Dashboard** (`/cloud`) syncs to the newly selected subscription.

---

## 3. Creating Resources Directly from the UI

You can provision new cloud resources directly from the browser without writing CLI commands:

### Step-by-Step:
1. In the Command Bar at the top of Azure Studio, click **`+ Create Resource`**.
2. Select your **Resource Type**:
   * **Virtual Machine:** Ubuntu 22.04, Debian 11, or Windows Server 2022 (`Standard_B1s`, `Standard_B2s`, etc.) with automatic SSH key generation.
   * **Storage Account:** Standard LRS or Geo-Redundant GRS storage.
   * **Key Vault:** Dedicated secrets and certificate vault.
   * **Virtual Network:** VNet with configurable address prefix (e.g. `10.0.0.0/16`) and default subnet.
3. Select your **Target Resource Group** (e.g. `masterchief`).
4. Enter the **Resource Name** and select your **Location** (e.g. `westus2`, `eastus`).
5. Click **Provision Resource**.

The action executes with progress feedback, logs the command in the audited AZ-CLI console, and reloads your resource inventory upon completion.

---

## 4. Managing Existing Resources

* **Virtual Machine Power Controls:** In the resource table, click **▶ Start**, **■ Stop**, or **↻ Restart** next to any VM for instant power lifecycle management.
* **Inspect ARM Properties:** Click **Details** on any resource to open the JSON blade and view all provisioned ARM tags, SKUs, and network properties.
* **Resource Groups:** Click **`+ New Resource Group`** to create groups in your desired Azure region.
* **Resource Deletion:** Click the red **×** button on any resource to delete it with safety confirmation.

---

## 5. Running Scoped AZ-CLI Commands & Pipelines

* **AZ-CLI Operator Console:** Use the terminal at the bottom of the page to run any `az` command. Commands automatically inherit `--subscription <active_sub_id>`.
* **CI/CD Pipelines (`/pipelines`):** Build pipelines using `az_cli` and `arm_deploy` step types. They automatically deploy into your currently active subscription.
