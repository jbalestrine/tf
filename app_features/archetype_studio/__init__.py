"""Independently loadable architecture whiteboard feature."""
from __future__ import annotations

import base64
import binascii
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file, send_from_directory

from .iac import arm_json, arm_template, build, terraform_json

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,79}$")
MAX_BYTES = 4 * 1024 * 1024
MAX_REFERENCE_IMAGE_BYTES = 2 * 1024 * 1024


def _validate_document_metadata(document):
    purpose = document.get("purpose")
    if purpose is not None and (not isinstance(purpose, str)
                                or purpose not in {"architecture", "azure-resource-plan"}):
        raise ValueError("Unsupported map purpose.")
    image = document.get("referenceImage")
    if image is None:
        return
    if not isinstance(image, dict):
        raise ValueError("Invalid diagram reference image.")
    data = image.get("data")
    width, height, opacity = image.get("width"), image.get("height"), image.get("opacity")
    if not isinstance(data, str):
        raise ValueError("Invalid diagram reference image.")
    match = re.fullmatch(r"data:image/(png|jpeg);base64,([A-Za-z0-9+/=]+)", data or "")
    if (not match or not all(isinstance(value, int) and not isinstance(value, bool)
                             for value in (width, height, opacity))
            or not 1 <= width <= 8192 or not 1 <= height <= 8192
            or width * height > 16_000_000 or not 10 <= opacity <= 80
            or len(data) > 2_800_000):
        raise ValueError("Invalid diagram reference image.")
    try:
        content = base64.b64decode(match.group(2), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid diagram reference image encoding.") from exc
    valid_signature = (content.startswith(b"\x89PNG\r\n\x1a\n") if match.group(1) == "png"
                       else content.startswith(b"\xff\xd8\xff"))
    if not valid_signature or not content or len(content) > MAX_REFERENCE_IMAGE_BYTES:
        raise ValueError("Reference image must be a PNG or JPEG smaller than 2 MB.")


def _build_export_report(payload):
    diagram = payload.get("diagram")
    mode = payload.get("mode")
    target = payload.get("target", "terraform")
    if not isinstance(target, str) or target not in {"terraform", "arm"}:
        raise ValueError("Choose Terraform or ARM as the export target.")
    if not isinstance(diagram, dict) or diagram.get("purpose") != "azure-resource-plan":
        raise ValueError("Select Azure resource plan as the map purpose before exporting infrastructure.")
    _validate_document_metadata(diagram)
    report = build(diagram, mode)
    report["target"] = target
    if target == "arm":
        arm_report = arm_template(diagram, report)
        report["arm_template"] = arm_report
        report["can_export"] = arm_report["can_export"]
        report["issues"] = arm_report["issues"]
        report["warnings"] = arm_report["warnings"]
    return report


def init(app, ctx):
    bp = Blueprint("feature_archetype_studio", __name__, url_prefix="/ext/archetype_studio")
    storage = Path(ctx.root) / "data" / "archetype_studio"

    @bp.get("/")
    def index():
        denied = ctx.admin_page(False)
        if denied is not None:
            return denied
        return ctx.render_page("index.html")

    @bp.get("/assets/<path:name>")
    def asset(name):
        denied = ctx.admin_page(False)
        if denied is not None:
            return denied
        return send_from_directory(ctx.directory / "static", name)

    @bp.get("/api/diagrams")
    def list_diagrams():
        denied = ctx.admin_page(True)
        if denied is not None:
            return denied
        try:
            names = sorted((p.stem for p in storage.glob("*.json") if NAME.fullmatch(p.stem)), key=str.casefold)
        except OSError:
            app.logger.exception("Unable to list architecture diagrams")
            return jsonify(ok=False, error="Could not list server diagrams."), 500
        return jsonify(ok=True, diagrams=names)

    @bp.post("/api/iac/preview")
    def iac_preview():
        denied = ctx.admin_post()
        if denied is not None:
            return denied
        if request.content_length is None or request.content_length > MAX_BYTES:
            return jsonify(ok=False, error="Diagram exceeds the 4 MB limit."), 413
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(ok=False, error="A diagram and export mode are required."), 400
        try:
            result = _build_export_report(payload)
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc)), 400
        return jsonify(ok=True, report=result)

    @bp.post("/api/iac/export")
    def iac_export():
        denied = ctx.admin_post()
        if denied is not None:
            return denied
        if request.content_length is None or request.content_length > MAX_BYTES:
            return jsonify(ok=False, error="Diagram exceeds the 4 MB limit."), 413
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(ok=False, error="A diagram and export mode are required."), 400
        try:
            report = _build_export_report(payload)
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc)), 400
        if not report["can_export"]:
            return jsonify(ok=False, error="Export blocked; review the reported issues.", report=report), 422
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            if report["target"] == "arm":
                archive.writestr("azuredeploy.json", arm_json(report["arm_template"]["template"]))
                name = "azuredeploy.json"
            else:
                name = "main.tf.json" if report["mode"] == "validated" else "draft-resources.json"
                archive.writestr(name, terraform_json(report))
            summary = {k: v for k, v in report.items() if k not in {"terraform", "arm_template"}}
            archive.writestr("review-report.json", json.dumps(summary, indent=2, ensure_ascii=False))
            archive.writestr("README.txt", (
                "Generated Terraform configuration for review, not an automatic deployment.\n"
                "Read review-report.json for omissions and important limitations.\n"
                "Draft output is intentionally not named .tf.json; it is incomplete.\n"
                "Configure Azure authentication and ARM_SUBSCRIPTION_ID externally.\n"
                "Run terraform init, validate, and plan; review security and cost before apply.\n"
                "The exporter does not validate remote Azure policy, quotas, state or name availability.\n"
                if report["target"] == "terraform" else
                "Generated Azure Resource Manager template for review; deployment is not automatic.\n"
                "The target resource group must already exist and match the plan. The template does not create it.\n"
                "Run ARM validation and a What-If against a non-production subscription before deployment.\n"
                "Review review-report.json, resource availability, access, cost and policy first.\n"
            ))
        output.seek(0)
        ctx.audit("export_iac", mode=report["mode"], target=report["target"], count=len(report["resources"]))
        return send_file(output, mimetype="application/zip", as_attachment=True,
                         download_name=f"archetype-{report['mode']}-{report['target']}.zip")

    @bp.route("/api/diagrams/<name>", methods=["GET", "PUT"])
    def diagram(name):
        denied = ctx.admin_post() if request.method == "PUT" else ctx.admin_page(True)
        if denied is not None:
            return denied
        if not NAME.fullmatch(name):
            return jsonify(ok=False, error="Use 1–80 letters, numbers, spaces, underscores or hyphens."), 400
        path = storage / (name + ".json")
        if request.method == "GET":
            try:
                if not path.is_file():
                    return jsonify(ok=False, error="Diagram not found."), 404
                if path.stat().st_size > MAX_BYTES:
                    return jsonify(ok=False, error="Stored diagram exceeds the size limit."), 413
                document = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                app.logger.exception("Unable to read architecture diagram")
                return jsonify(ok=False, error="Could not read the saved diagram."), 500
            return jsonify(ok=True, diagram=document)

        if request.content_length is None or request.content_length > MAX_BYTES:
            return jsonify(ok=False, error="Diagram exceeds the 4 MB limit."), 413
        document = request.get_json(silent=True)
        if (not isinstance(document, dict) or document.get("version") != 1
                or not isinstance(document.get("nodes"), list)
                or not isinstance(document.get("edges"), list)):
            return jsonify(ok=False, error="Invalid whiteboard document."), 400
        try:
            _validate_document_metadata(document)
        except ValueError as exc:
            return jsonify(ok=False, error=str(exc)), 400
        if path.exists() and request.args.get("overwrite") != "1":
            return jsonify(ok=False, error="A diagram with this name already exists."), 409
        try:
            storage.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=storage, delete=False) as file:
                temporary = Path(file.name)
                json.dump(document, file, ensure_ascii=False)
            temporary.replace(path)
        except OSError:
            app.logger.exception("Unable to save architecture diagram")
            return jsonify(ok=False, error="Could not save the diagram on the server."), 500
        ctx.audit("save_diagram", name=name)
        return jsonify(ok=True)

    return bp
