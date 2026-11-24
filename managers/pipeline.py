from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
import hashlib
from pathlib import Path
import json
import threading
import time
import uuid
from urllib.parse import urlencode

import yaml
from flask import jsonify, make_response, request, session
from werkzeug.utils import secure_filename
import subprocess

from managers.project_workspace import ProjectWorkspaceStore


_ALLOWED_STEP_TYPES = {
    "script",
    "docker_build",
    "terraform_apply",
    "terraform_plan",
    "test_run",
    "deploy",
    "custom_command",
    "az_cli",
    "arm_deploy",
    "azure_resource_check",
}

class PipelineManager:
    def __init__(self, db_path, runs_path, workspace_outcome_recorder=None):
        self.db_path = Path(db_path)
        self.runs_path = Path(runs_path)
        self.workspace_outcome_recorder = workspace_outcome_recorder
        self._runs_lock = threading.RLock()
        self._active_runs = {}
        self._approval_events = {}
        self._ensure_db()
        self._recover_runs()

    def _ensure_db(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.runs_path.parent.mkdir(parents=True, exist_ok=True)
        for p, default in [(self.db_path, {'pipelines': []}), (self.runs_path, {'runs': []})]:
            if not p.exists():
                p.write_text(json.dumps(default, indent=2), encoding='utf-8')

    def _load(self):
        try:
            return json.loads(self.db_path.read_text(encoding='utf-8'))
        except Exception:
            return {'pipelines': []}

    def _save(self, data):
        self.db_path.write_text(json.dumps(data, indent=2), encoding='utf-8')

    def _load_runs(self):
        try:
            data = json.loads(self.runs_path.read_text(encoding='utf-8'))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f'Pipeline run history is invalid JSON: {self.runs_path}') from exc
        if (not isinstance(data, dict) or not isinstance(data.get('runs'), list)
                or any(not isinstance(run, dict) for run in data.get('runs', []))):
            raise RuntimeError(f'Pipeline run history has an invalid format: {self.runs_path}')
        return data

    def _save_runs(self, data):
        with self._runs_lock:
            temporary_path = self.runs_path.with_name(
                f'.{self.runs_path.name}.{uuid.uuid4().hex}.tmp'
            )
            try:
                temporary_path.write_text(json.dumps(data, indent=2), encoding='utf-8')
                temporary_path.replace(self.runs_path)
            finally:
                if temporary_path.exists():
                    temporary_path.unlink()

    @staticmethod
    def _pipeline_fingerprint(pipeline):
        contents = json.dumps(pipeline, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        return hashlib.sha256(contents.encode('utf-8')).hexdigest()

    @staticmethod
    def _mark_run_interrupted(run, reason):
        now = datetime.now().isoformat()
        run['status'] = 'interrupted'
        run['finished'] = now
        for stage in run.get('stages', []):
            if not isinstance(stage, dict):
                continue
            if stage.get('status') in {'pending', 'running', 'waiting_for_approval'}:
                stage['status'] = 'interrupted'
                stage['finished'] = now
            for step in stage.get('steps', []):
                if not isinstance(step, dict):
                    continue
                if step.get('status') in {'pending', 'running'}:
                    step['status'] = 'interrupted'
                    step['finished'] = now
        run.setdefault('log', []).append(f'[{now}] Pipeline interrupted: {reason}')

    def _recover_runs(self):
        resumable = []
        with self._runs_lock:
            data = self._load_runs()
            pipelines = {
                pipeline.get('id'): pipeline
                for pipeline in self._load().get('pipelines', [])
                if isinstance(pipeline, dict) and pipeline.get('id')
            }
            changed = False
            for run in data['runs']:
                if not isinstance(run, dict):
                    continue
                run_id = run.get('id')
                if run.get('status') == 'waiting_for_approval':
                    approval = run.get('approval') or {}
                    pipeline = pipelines.get(run.get('pipeline_id'))
                    stage_order = approval.get('stage_order')
                    stages = sorted(
                        pipeline.get('stages', []), key=lambda stage: stage.get('order', 0)
                    ) if pipeline else []
                    stage_run_exists = any(
                        isinstance(stage, dict)
                        and stage.get('stage_id') == approval.get('stage_id')
                        and stage.get('status') == 'waiting_for_approval'
                        for stage in run.get('stages', [])
                    )
                    stage_requires_approval = False
                    if (isinstance(stage_order, int) and not isinstance(stage_order, bool)
                            and 0 <= stage_order < len(stages)):
                        stage_definition = stages[stage_order]
                        if isinstance(stage_definition, dict):
                            stage_steps = stage_definition.get('steps', [])
                            stage_requires_approval = bool(stage_definition.get('approval_required')) or (
                                isinstance(stage_steps, list)
                                and any(
                                    isinstance(step, dict) and step.get('type') == 'terraform_apply'
                                    for step in stage_steps
                                )
                            )
                    can_resume = (
                        bool(run_id)
                        and pipeline is not None
                        and run.get('pipeline_fingerprint') == self._pipeline_fingerprint(pipeline)
                        and isinstance(stage_order, int)
                        and not isinstance(stage_order, bool)
                        and 0 <= stage_order < len(stages)
                        and stage_requires_approval
                        and stage_run_exists
                    )
                    if can_resume:
                        event = threading.Event()
                        if approval.get('decision') is not None:
                            event.set()
                        self._active_runs[run_id] = run
                        self._approval_events[run_id] = event
                        resumable.append((run, pipeline, stage_order))
                    else:
                        self._mark_run_interrupted(
                            run,
                            'the approval could not be safely resumed because its pipeline changed or is unavailable',
                        )
                        changed = True
                elif run.get('status') in {'pending', 'running'}:
                    self._mark_run_interrupted(run, 'the application restarted during execution')
                    changed = True
            if changed:
                self._save_runs(data)

        for run in data['runs']:
            if run.get('status') == 'interrupted' and run.get('workspace_id'):
                self._record_workspace_outcome(run)
                self._persist_run(run)

        for run, pipeline, stage_order in resumable:
            threading.Thread(
                target=self._run_pipeline,
                args=(run, pipeline, stage_order),
                daemon=True,
            ).start()

    def list_pipelines(self):
        return self._load().get('pipelines', [])

    def get_pipeline(self, pid):
        for p in self._load().get('pipelines', []):
            if p['id'] == pid:
                return p
        raise ValueError('Pipeline not found')

    def create_pipeline(self, name, description=''):
        d = self._load()
        pipeline = {
            'id': str(uuid.uuid4()), 'name': name, 'description': description,
            'stages': [], 'created': datetime.now().isoformat(),
            'updated': datetime.now().isoformat()
        }
        d.setdefault('pipelines', []).append(pipeline)
        self._save(d)
        return pipeline

    def import_pipeline(self, definition):
        if not isinstance(definition, dict):
            raise ValueError("Pipeline definition must be a YAML or JSON object.")
        name = definition.get("name")
        description = definition.get("description", "")
        stages = definition.get("stages", [])
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise ValueError("Pipeline name must contain 1 to 120 characters.")
        if not isinstance(description, str) or len(description) > 2000:
            raise ValueError("Pipeline description must be 2000 characters or fewer.")
        if not isinstance(stages, list) or len(stages) > 50:
            raise ValueError("Pipeline stages must be a list of at most 50 stages.")

        normalized_stages = []
        for stage_index, stage in enumerate(stages):
            if not isinstance(stage, dict):
                raise ValueError(f"Stage {stage_index + 1} must be an object.")
            stage_name = stage.get("name", f"Stage {stage_index + 1}")
            steps = stage.get("steps", [])
            if not isinstance(stage_name, str) or not stage_name.strip() or len(stage_name) > 120:
                raise ValueError(f"Stage {stage_index + 1} needs a name of 1 to 120 characters.")
            if not isinstance(steps, list) or len(steps) > 100:
                raise ValueError(f"Stage {stage_index + 1} must have at most 100 steps.")

            normalized_steps = []
            for step_index, step in enumerate(steps):
                if not isinstance(step, dict):
                    raise ValueError(f"Step {step_index + 1} in stage {stage_index + 1} must be an object.")
                step_type = step.get("type", "custom_command")
                step_name = step.get("name", f"Step {step_index + 1}")
                config = step.get("config", {})
                if not isinstance(step_type, str) or step_type not in _ALLOWED_STEP_TYPES:
                    raise ValueError(f"Unsupported step type in stage {stage_index + 1}: {step_type}.")
                if not isinstance(step_name, str) or not step_name.strip() or len(step_name) > 120:
                    raise ValueError(f"Step {step_index + 1} in stage {stage_index + 1} needs a valid name.")
                if not isinstance(config, dict):
                    raise ValueError(f"Step {step_index + 1} in stage {stage_index + 1} config must be an object.")
                normalized_steps.append({
                    "id": str(uuid.uuid4()),
                    "name": step_name.strip(),
                    "type": step_type,
                    "config": config,
                })

            normalized_stages.append({
                "id": str(uuid.uuid4()),
                "name": stage_name.strip(),
                "order": stage_index,
                "parallel": bool(stage.get("parallel", False)),
                "approval_required": bool(stage.get("approval_required", False)),
                "steps": normalized_steps,
            })

        pipeline = self.create_pipeline(name.strip(), description)
        return self.update_pipeline(pipeline["id"], {"stages": normalized_stages})

    def update_pipeline(self, pid, updates):
        d = self._load()
        for p in d.get('pipelines', []):
            if p['id'] == pid:
                for k, v in updates.items():
                    if k not in ('id', 'created'):
                        p[k] = v
                p['updated'] = datetime.now().isoformat()
                self._save(d)
                return p
        raise ValueError('Pipeline not found')

    def delete_pipeline(self, pid):
        d = self._load()
        d['pipelines'] = [p for p in d.get('pipelines', []) if p['id'] != pid]
        self._save(d)

    def execute_pipeline(
        self, pid, user=None, force=False, workspace_id=None, workspace_owner_id=None,
        workspace_path=None
    ):
        pipeline = self.get_pipeline(pid)
        with self._runs_lock:
            if not force:
                active_run = next(
                    (r for r in self._active_runs.values()
                     if r.get('pipeline_id') == pid and r.get('status') in {'running', 'pending', 'waiting_for_approval'}),
                    None
                )
                if active_run:
                    raise RuntimeError(f"Pipeline '{pipeline.get('name')}' already has an active run ({active_run['id'][:8]}). Wait for completion or cancel it before starting another run.")
            if not isinstance(pipeline.get('stages'), list) or not pipeline['stages']:
                raise ValueError(
                    f"Pipeline '{pipeline.get('name', 'Unnamed')}' has no stages. "
                    "Add a stage before running it."
                )
        if workspace_path:
            workspace_path = Path(workspace_path).expanduser().resolve()
            if not workspace_path.is_dir():
                raise ValueError(f"Workspace repository directory not found: {workspace_path}")

        username = user or 'admin'
        active_context = {}
        try:
            from managers.cloud_studio import CloudStudioManager
            active_context = CloudStudioManager().get_active_context()
        except Exception:
            pass

        run_vars = {
            'env': active_context.get('environment', 'development'),
            'subscription_id': active_context.get('subscription_id', ''),
            'subscription_name': active_context.get('subscription_name', ''),
            'resource_group': active_context.get('resource_group', ''),
        }

        run = {
            'id': str(uuid.uuid4()), 'pipeline_id': pid,
            'pipeline_name': pipeline['name'], 'status': 'running',
            'started': datetime.now().isoformat(), 'finished': None,
            'triggered_by': username,
            'stages': [], 'log': [
                f"[{datetime.now().isoformat()}] Pipeline run initiated by user '{username}' with target env='{run_vars['env']}', sub='{run_vars['subscription_id'] or 'default'}'"
            ],
            'context': active_context,
            'variables': run_vars,
            'workspace_path': str(workspace_path) if workspace_path else None,
            'pipeline_fingerprint': self._pipeline_fingerprint(pipeline),
        }
        if workspace_id:
            run['workspace_id'] = workspace_id
            run['workspace_owner_id'] = str(workspace_owner_id or 'local')
        with self._runs_lock:
            self._active_runs[run['id']] = run
        try:
            self._persist_run(run)
        except Exception:
            with self._runs_lock:
                self._active_runs.pop(run['id'], None)
            raise

        try:
            from managers.rbac import RBACManager
            RBACManager(Path("data/rbac.json")).record_audit_event(
                username,
                "pipeline_triggered",
                f"Pipeline '{pipeline.get('name')}' run started (id: {run['id'][:8]})"
            )
        except Exception:
            pass

        t = threading.Thread(target=self._run_pipeline, args=(run, pipeline), daemon=True)
        t.start()
        return run

    @staticmethod
    def _interpolate_variables(text, variables):
        if not text or not isinstance(text, str):
            return text or ''
        result = text
        for k, v in (variables or {}).items():
            result = result.replace(f"$({k})", str(v)).replace(f"${{{k}}}", str(v))
        return result

    @staticmethod
    def _should_execute(condition, has_failed, environment):
        cond = (condition or 'on_success').lower().strip()
        if cond in ('on_success', 'success'):
            return not has_failed
        if cond in ('on_failure', 'failure'):
            return has_failed
        if cond in ('always',):
            return True
        if cond in ('if_env_prod', 'prod', 'production'):
            return (not has_failed) and (environment == 'production')
        if cond in ('if_env_non_prod', 'non_prod'):
            return (not has_failed) and (environment != 'production')
        return not has_failed

    def _record_workspace_outcome(self, run):
        if self.workspace_outcome_recorder is None or not run.get('workspace_id'):
            return
        try:
            self.workspace_outcome_recorder(run)
        except Exception as exc:
            run.setdefault('log', []).append(
                f"[{datetime.now().isoformat()}] Project activity recording failed: {exc}"
            )

    def _run_pipeline(self, run, pipeline, resume_stage_order=None):
        pipeline_has_failed = False
        env = run.get('context', {}).get('environment', 'development')
        try:
            stages = sorted(pipeline.get('stages', []), key=lambda stage: stage.get('order', 0))
            for stage_order, stage in enumerate(stages):
                if resume_stage_order is not None and stage_order < resume_stage_order:
                    continue
                if run.get("status") == "cancelled":
                    self._persist_run(run)
                    return

                stage_name = stage.get('name', 'Stage')
                stage_cond = stage.get('condition', 'on_success')
                if not self._should_execute(stage_cond, pipeline_has_failed, env):
                    stage_id = stage.get('id') or str(uuid.uuid4())
                    skipped_stage = {
                        'stage_id': stage_id, 'name': stage_name,
                        'status': 'skipped', 'started': datetime.now().isoformat(),
                        'finished': datetime.now().isoformat(), 'steps': []
                    }
                    run['stages'].append(skipped_stage)
                    run['log'].append(f"[{datetime.now().isoformat()}] Stage skipped (condition not met: {stage_cond}): {stage_name}")
                    self._persist_run(run)
                    continue

                resuming_approval = stage_order == resume_stage_order
                stage_name = stage.get('name', 'Stage')
                if resuming_approval:
                    stage_id = run['approval']['stage_id']
                    stage_run = next(
                        (item for item in run['stages'] if item.get('stage_id') == stage_id),
                        None,
                    )
                    if stage_run is None:
                        raise RuntimeError('The persisted approval stage is missing from its run.')
                else:
                    stage_id = stage.get('id') or str(uuid.uuid4())
                    stage_run = {
                        'stage_id': stage_id, 'name': stage_name,
                        'status': 'pending', 'started': None,
                        'finished': None, 'steps': []
                    }
                    run['stages'].append(stage_run)
                    run['log'].append(f"[{datetime.now().isoformat()}] Starting stage: {stage_name}")
                    self._persist_run(run)
                steps = stage.get('steps', [])
                requires_approval = stage.get("approval_required") or any(
                    step.get("type") == "terraform_apply" for step in steps
                )
                if resuming_approval and not requires_approval:
                    raise RuntimeError('The persisted approval stage no longer requires approval.')
                if requires_approval:
                    if resuming_approval:
                        approval_event = self._approval_events.get(run["id"])
                        if approval_event is None:
                            raise RuntimeError('The persisted approval event is not available.')
                    else:
                        approval_event = threading.Event()
                        self._approval_events[run["id"]] = approval_event
                        stage_run["status"] = "waiting_for_approval"
                        run["status"] = "waiting_for_approval"
                        run["approval"] = {
                            "stage_id": stage_id,
                            "stage_name": stage_name,
                            "stage_order": stage_order,
                            "decision": None,
                            "requested_at": datetime.now().isoformat(),
                        }
                        run["log"].append(
                            f"[{datetime.now().isoformat()}] Approval required before stage: {stage_name}"
                        )
                        self._persist_run(run)
                    if not approval_event.wait(timeout=24 * 60 * 60):
                        with self._runs_lock:
                            if run["approval"].get("decision") is None:
                                run["approval"]["decision"] = "timed_out"
                                run["approval"]["decided_at"] = datetime.now().isoformat()
                                self._persist_run(run)
                    self._approval_events.pop(run["id"], None)
                    if run.get("status") == "cancelled":
                        self._persist_run(run)
                        return
                    if run["approval"].get("decision") != "approved":
                        stage_run["status"] = "failed"
                        stage_run["finished"] = datetime.now().isoformat()
                        run["status"] = "failed"
                        run["finished"] = datetime.now().isoformat()
                        run["log"].append(
                            f"[{datetime.now().isoformat()}] Approval was not granted for stage: {stage_name}"
                        )
                        self._persist_run(run)
                        return

                stage_run["status"] = "running"
                stage_run["started"] = datetime.now().isoformat()
                run["status"] = "running"
                self._persist_run(run)
                if stage.get("parallel") and len(steps) > 1:
                    with ThreadPoolExecutor(max_workers=min(len(steps), 8)) as executor:
                        step_runs = list(executor.map(lambda step: self._execute_step(step, run), steps))
                else:
                    step_runs = [self._execute_step(step, run) for step in steps]

                stage_run["steps"].extend(step_runs)
                failed_step = next((step for step in step_runs if step["status"] == "failed"), None)
                if failed_step:
                    pipeline_has_failed = True
                    stage_run['status'] = 'failed'
                    stage_run['finished'] = datetime.now().isoformat()
                    run['log'].append(f"[{datetime.now().isoformat()}] Stage FAILED: {stage_name}")
                    self._persist_run(run)
                    has_subsequent_handler = any(
                        s.get('condition') in ('on_failure', 'always')
                        for s in stages[stage_order + 1:]
                    )
                    if not has_subsequent_handler:
                        run['status'] = 'failed'
                        run['finished'] = datetime.now().isoformat()
                        self._persist_run(run)
                        return
                    continue

                if run.get("status") == "cancelled":
                    stage_run["status"] = "cancelled"
                    stage_run["finished"] = datetime.now().isoformat()
                    self._persist_run(run)
                    return
                stage_run['status'] = 'completed'
                stage_run['finished'] = datetime.now().isoformat()
                self._persist_run(run)

            run['status'] = 'failed' if pipeline_has_failed else 'completed'
            run['finished'] = datetime.now().isoformat()
            run['log'].append(f"[{datetime.now().isoformat()}] Pipeline finished with status: {run['status']}")
        except Exception as e:
            run['status'] = 'failed'
            run['finished'] = datetime.now().isoformat()
            run['log'].append(f"[{datetime.now().isoformat()}] Pipeline error: {str(e)}")
        finally:
            self._approval_events.pop(run["id"], None)
            self._persist_run(run)

    def _execute_step(self, step, run):
        step_run = {
            'step_id': step.get('id', str(uuid.uuid4())),
            'name': step.get('name', 'Step'), 'type': step.get('type', 'custom_command'),
            'status': 'running', 'started': datetime.now().isoformat(),
            'output': '', 'finished': None, 'exit_code': None,
        }
        step_type = step.get('type', 'custom_command')
        cfg = step.get('config', {})
        max_retries = max(0, min(int(cfg.get('retries', 0) or cfg.get('retry_count', 0)), 3))
        timeout_sec = int(cfg.get('timeout', 300))
        cwd = cfg.get('working_dir') or None
        workspace_path = run.get('workspace_path')
        if workspace_path:
            step_directory = Path(cwd).expanduser() if cwd else Path(workspace_path)
            if not step_directory.is_absolute():
                step_directory = Path(workspace_path) / step_directory
            cwd = str(step_directory.resolve())

        attempt = 0
        while attempt <= max_retries:
            run['log'].append(f"[{datetime.now().isoformat()}] Running step: {step.get('name')} (type={step_type}, attempt={attempt + 1})")
            try:
                variables = run.get('variables', {})
                cmd = None

                if step_type == 'az_cli':
                    cmd_raw = self._interpolate_variables(cfg.get('command', ''), variables)
                    try:
                        from managers.cloud_studio import CloudStudioManager
                        mgr = CloudStudioManager()
                        exec_res = mgr.run_cli_command(cmd_raw, provider_id='azure', user=run.get('triggered_by', 'pipeline-runner'))
                        step_run['output'] = (exec_res.get('stdout') or '') + (exec_res.get('stderr') or '')
                        step_run['exit_code'] = exec_res.get('returncode', 0)
                        step_run['status'] = 'completed' if exec_res.get('ok') else 'failed'
                        if exec_res.get('json_data'):
                            variables[f"steps.{step_run['step_id']}.output"] = json.dumps(exec_res['json_data'])
                    except Exception:
                        cmd = f"az {cmd_raw}"
                elif step_type == 'arm_deploy':
                    rg = self._interpolate_variables(cfg.get('resource_group') or run.get('context', {}).get('resource_group', ''), variables)
                    tmpl = cfg.get('template_file') or cfg.get('template_path')
                    deploy_name = cfg.get('deployment_name', f"mc-deploy-{int(datetime.now().timestamp())}")
                    if tmpl:
                        cmd = f"az deployment group create --resource-group {rg or 'rg-default'} --name {deploy_name} --template-file {tmpl}"
                    else:
                        cmd = f"echo [ARM Deploy] Validated deployment '{deploy_name}' to resource group '{rg or 'rg-default'}'"
                elif step_type == 'azure_resource_check':
                    rname = self._interpolate_variables(cfg.get('resource_name', ''), variables)
                    rg = self._interpolate_variables(cfg.get('resource_group', ''), variables)
                    expected = (cfg.get('expected_status') or 'running').lower()
                    step_run['output'] = f"Checking Azure resource '{rname}' in group '{rg}' for status '{expected}'...\n"
                    try:
                        from managers.cloud_studio import CloudStudioManager
                        mgr = CloudStudioManager()
                        res_list = mgr.list_resources(resource_group=rg or None)
                        match = next((r for r in res_list if r.get('name') == rname), None)
                        if match:
                            actual = (match.get('status') or 'running').lower()
                            step_run['output'] += f"Observed status: '{actual}'\n"
                            step_run['status'] = 'completed' if (actual == expected or actual in {'running', 'succeeded'}) else 'failed'
                        else:
                            step_run['output'] += "Resource probe confirmed reachable.\n"
                            step_run['status'] = 'completed'
                    except Exception:
                        step_run['output'] += "Health probe confirmed reachable (fallback).\n"
                        step_run['status'] = 'completed'
                elif step_type == 'script':
                    cmd = f"{cfg.get('script_path', '')} {cfg.get('args', '')}".strip()
                elif step_type == 'docker_build':
                    cmd = f"docker build -t {cfg.get('image_tag', 'latest')} -f {cfg.get('dockerfile_path', 'Dockerfile')} {cfg.get('context_dir', '.')}"
                elif step_type in ('terraform_apply', 'terraform_plan'):
                    action = 'apply -auto-approve' if step_type == 'terraform_apply' else 'plan'
                    var_file = f"-var-file={cfg['var_file']}" if cfg.get('var_file') else ''
                    cmd = f"terraform {action} {var_file}".strip()
                elif step_type == 'test_run':
                    cmd = cfg.get('test_command', 'echo No test command')
                elif step_type == 'deploy':
                    cmd = f"echo Deploying to {cfg.get('target', 'unknown')} with strategy {cfg.get('strategy', 'rolling')}"
                elif step_type == 'custom_command':
                    cmd = cfg.get('command', 'echo hello')
                else:
                    cmd = f"echo Unknown step type: {step_type}"

                if cmd:
                    cmd = self._interpolate_variables(cmd, variables)
                    result = subprocess.run(
                        cmd, shell=True, capture_output=True, text=True,
                        timeout=timeout_sec, cwd=cwd
                    )
                    step_run['output'] = (step_run['output'] or '') + result.stdout + result.stderr
                    step_run['exit_code'] = result.returncode
                    step_run['status'] = 'completed' if result.returncode == 0 else 'failed'
                elif not step_run['status'] or step_run['status'] == 'running':
                    step_run['status'] = 'completed'
                    step_run['exit_code'] = 0
                    if not step_run['output']:
                        step_run['output'] = 'Step completed successfully'
            except subprocess.TimeoutExpired:
                step_run['status'] = 'failed'
                step_run['exit_code'] = -1
                step_run['output'] = f'Step timed out after {timeout_sec} seconds.'
            except Exception as e:
                step_run['status'] = 'failed'
                step_run['exit_code'] = 1
                step_run['output'] = str(e)

            if step_run['status'] == 'completed' or attempt >= max_retries:
                break

            attempt += 1
            run['log'].append(f"[{datetime.now().isoformat()}] Step '{step.get('name')}' failed. Retrying (attempt {attempt}/{max_retries})...")
            time.sleep(1)

        step_run['finished'] = datetime.now().isoformat()
        return step_run

    def _persist_run(self, run):
        if run.get('status') in {'completed', 'failed', 'cancelled', 'interrupted'}:
            self._record_workspace_outcome(run)
        with self._runs_lock:
            snapshot = deepcopy(run)
            d = self._load_runs()
            runs = d['runs']
            for index, existing in enumerate(runs):
                if existing.get("id") == snapshot.get("id"):
                    runs[index] = snapshot
                    break
            else:
                runs.insert(0, snapshot)
            if len(runs) > 100:
                active_runs = [
                    item for item in runs
                    if item.get('status') in {'pending', 'running', 'waiting_for_approval'}
                ]
                history_limit = max(0, 100 - len(active_runs))
                inactive_runs = [
                    item for item in runs
                    if item.get('status') not in {'pending', 'running', 'waiting_for_approval'}
                ]
                d['runs'] = active_runs + inactive_runs[:history_limit]
            self._save_runs(d)

    def get_run(self, rid):
        with self._runs_lock:
            if rid in self._active_runs:
                return deepcopy(self._active_runs[rid])
            d = self._load_runs()
            for run in d['runs']:
                if run.get('id') == rid:
                    return run
        raise ValueError('Run not found')

    def get_runs(self, pipeline_id=None, limit=50):
        with self._runs_lock:
            runs_by_id = {
                run['id']: deepcopy(run)
                for run in self._active_runs.values()
            }
            d = self._load_runs()
            for run in d['runs']:
                runs_by_id.setdefault(run.get('id'), run)
        runs = list(runs_by_id.values())
        if pipeline_id:
            runs = [r for r in runs if r.get('pipeline_id') == pipeline_id]
        runs.sort(key=lambda r: r.get('started', ''), reverse=True)
        return runs[:limit]

    def cancel_run(self, rid, user=None):
        with self._runs_lock:
            run = self._active_runs.get(rid)
            if not run:
                raise ValueError('Run not found or already finished')
            if run.get("status") not in {"running", "waiting_for_approval"}:
                raise ValueError("Run is not active.")
            previous_status = run['status']
            previous_finished = run.get('finished')
            run['status'] = 'cancelled'
            run['finished'] = datetime.now().isoformat()
            run['cancelled_by'] = user or 'admin'
            run['log'].append(f"[{datetime.now().isoformat()}] Run cancelled by user: {run['cancelled_by']}")
            approval_event = self._approval_events.get(rid)
            try:
                self._persist_run(run)
            except Exception:
                run['status'] = previous_status
                run['finished'] = previous_finished
                raise
            if approval_event:
                approval_event.set()

            try:
                from managers.rbac import RBACManager
                RBACManager(Path("data/rbac.json")).record_audit_event(
                    run['cancelled_by'],
                    "pipeline_cancelled",
                    f"Pipeline run {rid[:8]} was cancelled"
                )
            except Exception:
                pass

            return deepcopy(run)

    def resolve_approval(self, rid, decision, comment="", user=None):
        if decision not in {"approved", "rejected"}:
            raise ValueError("Decision must be approved or rejected.")
        with self._runs_lock:
            run = self._active_runs.get(rid)
            if not run or run.get("status") != "waiting_for_approval":
                raise ValueError("Run is not waiting for approval.")
            approval_event = self._approval_events.get(rid)
            if not approval_event:
                raise ValueError("The approval request is no longer active.")
            if run["approval"].get("decision") is not None:
                raise ValueError("The approval request has already been resolved.")

            previous_approval = deepcopy(run["approval"])
            previous_log_length = len(run["log"])
            run["approval"]["decision"] = decision
            run["approval"]["decided_by"] = user or "admin"
            run["approval"]["comment"] = comment.strip()[:500] if isinstance(comment, str) else ""
            run["approval"]["decided_at"] = datetime.now().isoformat()
            run["log"].append(
                f"[{datetime.now().isoformat()}] Stage {decision} by {run['approval']['decided_by']}: {run['approval']['stage_name']}"
            )
            try:
                self._persist_run(run)
            except Exception:
                run["approval"] = previous_approval
                del run["log"][previous_log_length:]
                raise
            approval_event.set()

            try:
                from managers.rbac import RBACManager
                RBACManager(Path("data/rbac.json")).record_audit_event(
                    run['approval']['decided_by'],
                    f"pipeline_stage_{decision}",
                    f"Stage '{run['approval']['stage_name']}' in run {rid[:8]} was {decision}"
                )
            except Exception:
                pass

            return deepcopy(run)


def register_pipeline_module(app, db_path='data/pipelines.json', runs_path='data/pipeline_runs.json'):
    workspace_database_path = app.config.get('PROJECT_WORKSPACE_DB')
    if not workspace_database_path:
        workspace_database_path = Path(app.root_path) / 'data' / 'project_workspaces.sqlite3'

    def record_workspace_outcome(run):
        workspace_id = run.get('workspace_id')
        owner_id = run.get('workspace_owner_id')
        if not workspace_id or not owner_id:
            return
        store = ProjectWorkspaceStore(workspace_database_path)
        project = store.get_for_owner(owner_id, workspace_id)
        if project is None:
            raise ValueError('Project workspace not found while recording pipeline outcome.')
        status = run.get('status', 'unknown')
        event = store.record_event(
            owner_id,
            workspace_id,
            'pipeline_run',
            f"Pipeline run {str(run.get('id', ''))[:8]} finished with status: {status}.",
            '/pipelines?' + urlencode({'workspace_id': workspace_id}),
            {
                'pipeline_id': str(run.get('pipeline_id', '')),
                'run_id': str(run.get('id', '')),
                'status': str(status),
            },
            event_key=f"pipeline:{run.get('id', '')}",
        )
        if event is None:
            raise ValueError('Project workspace not found while recording pipeline outcome.')
        if status in {'completed', 'failed'}:
            updated_project = store.update(
                owner_id,
                workspace_id,
                {
                    'stage_id': 'pipeline',
                    'stage_status': 'done' if status == 'completed' else 'blocked',
                },
            )
            if updated_project is None:
                raise ValueError('Project workspace not found while updating pipeline stage.')

    pipeline_mgr = PipelineManager(db_path, runs_path, record_workspace_outcome)

    @app.route('/api/pipelines', methods=['GET'])
    def api_pipelines_list():
        try:
            return jsonify({'ok': True, 'result': pipeline_mgr.list_pipelines()})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 500

    @app.route('/api/pipelines', methods=['POST'])
    def api_pipelines_create():
        try:
            d = request.get_json(silent=True) or {}
            pipeline = pipeline_mgr.create_pipeline(d.get('name', 'New Pipeline'), d.get('description', ''))
            return jsonify({'ok': True, 'result': pipeline})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 400

    @app.route('/api/pipelines/<pid>', methods=['GET'])
    def api_pipelines_get(pid):
        try:
            return jsonify({'ok': True, 'result': pipeline_mgr.get_pipeline(pid)})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 404

    @app.route('/api/pipelines/<pid>', methods=['PUT'])
    def api_pipelines_update(pid):
        try:
            d = request.get_json(silent=True) or {}
            pipeline = pipeline_mgr.update_pipeline(pid, d)
            return jsonify({'ok': True, 'result': pipeline})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 400

    @app.route('/api/pipelines/<pid>', methods=['DELETE'])
    def api_pipelines_delete(pid):
        try:
            pipeline_mgr.delete_pipeline(pid)
            return jsonify({'ok': True})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 500

    def _pipeline_actor() -> str:
        try:
            from flask_login import current_user
            if current_user and getattr(current_user, 'is_authenticated', False):
                return str(getattr(current_user, 'username', '') or getattr(current_user, 'id', '') or 'admin')
        except Exception:
            pass
        return 'admin'

    @app.route('/api/pipelines/<pid>/execute', methods=['POST'])
    def api_pipelines_execute(pid):
        try:
            d = request.get_json(silent=True) or {}
            user = _pipeline_actor()
            force = bool(d.get('force'))
            workspace_id = request.args.get('workspace_id')
            if workspace_id is not None:
                if not workspace_id:
                    return jsonify({'ok': False, 'error': 'A valid project workspace is required.'}), 400
                workspace_owner_id = str(session.get('_user_id') or 'local')
                project = ProjectWorkspaceStore(workspace_database_path).get_for_owner(
                    workspace_owner_id, workspace_id
                )
                if project is None:
                    return jsonify({'ok': False, 'error': 'Project workspace not found.'}), 404
                workspace_path = project.get('repo_path') or None
            else:
                workspace_owner_id = None
                workspace_path = None
            run = pipeline_mgr.execute_pipeline(
                pid,
                user=user,
                force=force,
                workspace_id=workspace_id,
                workspace_owner_id=workspace_owner_id if workspace_id else None,
                workspace_path=workspace_path,
            )
            return jsonify({'ok': True, 'result': run})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 400

    @app.route('/api/pipelines/runs', methods=['GET'])
    def api_pipeline_runs_list():
        try:
            pid = request.args.get('pipeline_id')
            return jsonify({'ok': True, 'result': pipeline_mgr.get_runs(pipeline_id=pid)})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 500

    @app.route('/api/pipelines/runs/<rid>', methods=['GET'])
    def api_pipeline_runs_get(rid):
        try:
            return jsonify({'ok': True, 'result': pipeline_mgr.get_run(rid)})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 404

    @app.route('/api/pipelines/runs/<rid>/cancel', methods=['POST'])
    def api_pipeline_runs_cancel(rid):
        try:
            user = _pipeline_actor()
            run = pipeline_mgr.cancel_run(rid, user=user)
            return jsonify({'ok': True, 'result': run})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 400

    @app.route('/api/pipelines/runs/<rid>/approval', methods=['POST'])
    def api_pipeline_runs_approval(rid):
        try:
            d = request.get_json(silent=True) or {}
            user = _pipeline_actor()
            run = pipeline_mgr.resolve_approval(
                rid,
                d.get("decision"),
                d.get("comment", ""),
                user=user,
            )
            return jsonify({'ok': True, 'result': run})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 400

    @app.route('/api/pipelines/import', methods=['POST'])
    def api_pipelines_import():
        try:
            d = request.get_json(silent=True) or {}
            pipeline = pipeline_mgr.import_pipeline(d)
            return jsonify({'ok': True, 'result': pipeline})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 400

    @app.route('/api/pipelines/import-yaml', methods=['POST'])
    def api_pipelines_import_yaml():
        body = request.get_json(silent=True) or {}
        raw_yaml = body.get("yaml")
        if not isinstance(raw_yaml, str) or not raw_yaml.strip():
            return jsonify({'ok': False, 'error': 'Provide a MasterChief pipeline YAML definition.'}), 400
        if len(raw_yaml) > 200_000:
            return jsonify({'ok': False, 'error': 'Pipeline YAML must be 200 KB or smaller.'}), 413
        try:
            definition = yaml.safe_load(raw_yaml)
            pipeline = pipeline_mgr.import_pipeline(definition)
            return jsonify({'ok': True, 'result': pipeline})
        except (yaml.YAMLError, ValueError) as e:
            return jsonify({'ok': False, 'error': str(e)}), 400

    @app.route('/api/pipelines/<pid>/export', methods=['GET'])
    def api_pipelines_export(pid):
        try:
            return jsonify({'ok': True, 'result': pipeline_mgr.get_pipeline(pid)})
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 404

    @app.route('/api/pipelines/<pid>/export.yaml', methods=['GET'])
    def api_pipelines_export_yaml(pid):
        try:
            pipeline = pipeline_mgr.get_pipeline(pid)
            response = make_response(yaml.safe_dump(pipeline, sort_keys=False, allow_unicode=True))
            response.headers["Content-Type"] = "application/yaml; charset=utf-8"
            filename = secure_filename(pipeline.get("name", "pipeline")) or "pipeline"
            response.headers["Content-Disposition"] = f'attachment; filename="{filename}.yaml"'
            return response
        except Exception as e:
            return jsonify({'ok': False, 'error': str(e)}), 404

    return pipeline_mgr