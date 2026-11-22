from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional


SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")
CLEAN_NAME = re.compile(r"[^a-z0-9]")


def sanitize_id(raw_id: str) -> str:
    cleaned = SAFE_ID.sub("_", raw_id).strip("_")
    return cleaned[:60] if cleaned else "res_1"


def export_subscription_to_archetype(
    resources: List[Dict[str, Any]],
    resource_groups: List[Dict[str, Any]],
    diagram_name: str,
    root_dir: str | Path = ".",
) -> Dict[str, Any]:
    """Convert live Azure subscription resources into an Archetype Studio diagram and IaC templates."""
    clean_diagram_name = re.sub(r"[^A-Za-z0-9 _-]", "", diagram_name).strip() or "Azure_Live_Archetype"
    clean_diagram_name = clean_diagram_name[:75]

    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []

    x_cursor = 80
    y_cursor = 80
    rg_id_map: Dict[str, str] = {}

    # 1. Map Resource Groups to Archetype Nodes
    for idx, rg in enumerate(resource_groups):
        rg_name = rg.get("name", f"rg_{idx + 1}")
        node_id = f"rg_{sanitize_id(rg_name)}"
        rg_id_map[rg_name.lower()] = node_id

        nodes.append({
            "id": node_id,
            "kind": "resource-group",
            "label": f"RG: {rg_name}",
            "x": x_cursor,
            "y": y_cursor,
            "w": 180,
            "h": 90,
            "iac": {
                "name": rg_name,
                "location": rg.get("location", "westus2"),
            },
        })
        x_cursor += 220
        if x_cursor > 800:
            x_cursor = 80
            y_cursor += 150

    # Reset cursor for resources
    x_cursor = 80
    y_cursor = max(y_cursor + 140, 220)

    # 2. Map Resources to Archetype Nodes
    tf_resources: Dict[str, Any] = {
        "azurerm_resource_group": {},
        "azurerm_storage_account": {},
        "azurerm_virtual_network": {},
        "azurerm_key_vault": {},
        "azurerm_virtual_machine": {},
    }

    for rg in resource_groups:
        rg_name = rg.get("name", "rg_default")
        tf_resources["azurerm_resource_group"][sanitize_id(rg_name)] = {
            "name": rg_name,
            "location": rg.get("location", "westus2"),
        }

    arm_resources: List[Dict[str, Any]] = []

    for idx, res in enumerate(resources):
        raw_name = res.get("name", f"res_{idx + 1}")
        res_type = (res.get("type") or "").lower()
        rg_name = res.get("resource_group", "")
        loc = res.get("location", "westus2")
        parent_rg_id = rg_id_map.get(rg_name.lower())

        node_kind = "external"
        iac_data: Dict[str, Any] = {"name": raw_name, "location": loc}

        if "storageaccounts" in res_type:
            node_kind = "storage"
            storage_name = CLEAN_NAME.sub("", raw_name.lower())[:24]
            sku = (res.get("sku") or "Standard_LRS").replace("Standard_", "")
            sku_full = f"Standard_{sku}" if not sku.startswith("Standard_") else sku
            if sku_full not in {"Standard_LRS", "Standard_ZRS", "Standard_GRS"}:
                sku_full = "Standard_LRS"

            iac_data = {
                "name": storage_name or "stexamplestudio",
                "location": loc,
                "resource_group": parent_rg_id or "rg_masterchief",
                "sku": sku_full,
            }
            tf_resources["azurerm_storage_account"][sanitize_id(raw_name)] = {
                "name": storage_name or "stexamplestudio",
                "resource_group_name": rg_name or "masterchief",
                "location": loc,
                "account_tier": "Standard",
                "account_replication_type": "LRS",
            }
            arm_resources.append({
                "type": "Microsoft.Storage/storageAccounts",
                "apiVersion": "2023-01-01",
                "name": storage_name or "stexamplestudio",
                "location": loc,
                "sku": {"name": sku_full},
                "kind": "StorageV2",
                "properties": {"supportsHttpsTrafficOnly": True},
            })

        elif "virtualnetworks" in res_type:
            node_kind = "network"
            iac_data = {
                "name": raw_name,
                "location": loc,
                "resource_group": parent_rg_id or "rg_masterchief",
                "address": "10.0.0.0/16",
            }
            tf_resources["azurerm_virtual_network"][sanitize_id(raw_name)] = {
                "name": raw_name,
                "resource_group_name": rg_name or "masterchief",
                "location": loc,
                "address_space": ["10.0.0.0/16"],
            }
            arm_resources.append({
                "type": "Microsoft.Network/virtualNetworks",
                "apiVersion": "2023-05-01",
                "name": raw_name,
                "location": loc,
                "properties": {
                    "addressSpace": {"addressPrefixes": ["10.0.0.0/16"]},
                },
            })

        elif "keyvault" in res_type:
            node_kind = "note"
            tf_resources["azurerm_key_vault"][sanitize_id(raw_name)] = {
                "name": raw_name,
                "resource_group_name": rg_name or "masterchief",
                "location": loc,
                "sku_name": "standard",
            }
            arm_resources.append({
                "type": "Microsoft.KeyVault/vaults",
                "apiVersion": "2023-07-01",
                "name": raw_name,
                "location": loc,
                "properties": {
                    "sku": {"family": "A", "name": "standard"},
                    "tenantId": "[subscription().tenantId]",
                    "accessPolicies": [],
                },
            })

        elif "virtualmachines" in res_type:
            node_kind = "note"
            tf_resources["azurerm_virtual_machine"][sanitize_id(raw_name)] = {
                "name": raw_name,
                "resource_group_name": rg_name or "masterchief",
                "location": loc,
                "vm_size": "Standard_B1s",
            }
            arm_resources.append({
                "type": "Microsoft.Compute/virtualMachines",
                "apiVersion": "2023-09-01",
                "name": raw_name,
                "location": loc,
                "properties": {
                    "hardwareProfile": {"vmSize": "Standard_B1s"},
                },
            })
        else:
            arm_resources.append({
                "type": res.get("type", "Microsoft.Resources/custom"),
                "apiVersion": "2022-09-01",
                "name": raw_name,
                "location": loc,
                "properties": {},
            })

        node_id = f"node_{sanitize_id(raw_name)}_{idx}"
        nodes.append({
            "id": node_id,
            "kind": node_kind,
            "label": f"{raw_name}\n({res.get('type', '').split('/')[-1]})",
            "x": x_cursor,
            "y": y_cursor,
            "w": 190,
            "h": 85,
            "iac": iac_data,
        })

        if parent_rg_id:
            edges.append({
                "id": f"edge_{parent_rg_id}_{node_id}",
                "from": parent_rg_id,
                "to": node_id,
                "label": "contains",
                "dashed": False,
            })

        x_cursor += 220
        if x_cursor > 800:
            x_cursor = 80
            y_cursor += 130

    diagram = {
        "version": 1,
        "title": clean_diagram_name,
        "nodes": nodes,
        "edges": edges,
    }

    # Save to data/archetype_studio directory
    storage_dir = Path(root_dir) / "data" / "archetype_studio"
    storage_dir.mkdir(parents=True, exist_ok=True)
    diagram_file = storage_dir / f"{clean_diagram_name}.json"
    diagram_file.write_text(json.dumps(diagram, indent=2), encoding="utf-8")

    # Generate Terraform HCL Representation
    tf_hcl_parts = [
        '# Generated by MasterChief Azure Studio Archetype Exporter',
        'terraform {',
        '  required_version = ">= 1.3.0"',
        '  required_providers {',
        '    azurerm = {',
        '      source  = "hashicorp/azurerm"',
        '      version = "~> 3.80"',
        '    }',
        '  }',
        '}',
        '',
        'provider "azurerm" {',
        '  features {}',
        '}',
        '',
    ]

    for rg_key, rg_val in tf_resources.get("azurerm_resource_group", {}).items():
        tf_hcl_parts.extend([
            f'resource "azurerm_resource_group" "{rg_key}" {{',
            f'  name     = "{rg_val["name"]}"',
            f'  location = "{rg_val["location"]}"',
            '}',
            '',
        ])

    for st_key, st_val in tf_resources.get("azurerm_storage_account", {}).items():
        tf_hcl_parts.extend([
            f'resource "azurerm_storage_account" "{st_key}" {{',
            f'  name                     = "{st_val["name"]}"',
            f'  resource_group_name      = "{st_val["resource_group_name"]}"',
            f'  location                 = "{st_val["location"]}"',
            f'  account_tier             = "{st_val["account_tier"]}"',
            f'  account_replication_type = "{st_val["account_replication_type"]}"',
            '}',
            '',
        ])

    for vn_key, vn_val in tf_resources.get("azurerm_virtual_network", {}).items():
        tf_hcl_parts.extend([
            f'resource "azurerm_virtual_network" "{vn_key}" {{',
            f'  name                = "{vn_val["name"]}"',
            f'  resource_group_name = "{vn_val["resource_group_name"]}"',
            f'  location            = "{vn_val["location"]}"',
            f'  address_space       = ["10.0.0.0/16"]',
            '}',
            '',
        ])

    tf_hcl_string = "\n".join(tf_hcl_parts)

    # Generate ARM Template
    arm_template = {
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
        "contentVersion": "1.0.0.0",
        "metadata": {
            "_generator": "MasterChief Azure Studio Archetype Exporter",
            "source_subscription": clean_diagram_name,
        },
        "parameters": {
            "location": {
                "type": "string",
                "defaultValue": "[resourceGroup().location]",
                "metadata": {"description": "Deployment region"},
            },
        },
        "resources": arm_resources,
    }

    return {
        "ok": True,
        "diagram_name": clean_diagram_name,
        "diagram_file": str(diagram_file),
        "archetype_url": f"/ext/archetype_studio/?diagram={clean_diagram_name}",
        "resource_count": len(resources),
        "group_count": len(resource_groups),
        "diagram": diagram,
        "terraform_hcl": tf_hcl_string,
        "terraform_json": {"resource": {k: v for k, v in tf_resources.items() if v}},
        "arm_template": arm_template,
    }
