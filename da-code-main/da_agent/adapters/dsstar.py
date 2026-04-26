import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

from da_agent import configs

from .base import AgentAdapter, TaskRunResult


class DSStarAdapter(AgentAdapter):
    """Adapter that runs DS-STAR via its CLI."""

    def __init__(self, args):
        self.args = args
        self.dsstar_root = Path(args.dsstar_root).resolve()
        self.python_bin = args.dsstar_python or sys.executable
        self.default_model = args.dsstar_model
        self.max_rounds = args.dsstar_max_rounds
        self.execution_timeout = args.dsstar_execution_timeout

        if not self.dsstar_root.exists():
            raise FileNotFoundError(f"DS-Star root does not exist: {self.dsstar_root}")
        if not (self.dsstar_root / "dsstar.py").exists():
            raise FileNotFoundError(f"Cannot find dsstar.py under: {self.dsstar_root}")

    def _collect_data_files(self, task_source_dir: Path) -> List[str]:
        files: List[str] = []
        for file_path in sorted(task_source_dir.rglob("*")):
            if file_path.is_file():
                rel_path = file_path.relative_to(task_source_dir).as_posix()
                files.append(rel_path)
        return files

    def _build_config(self, run_id: str, runs_dir: Path, data_dir: Path) -> Dict[str, Any]:
        config: Dict[str, Any] = {
            "run_id": run_id,
            "model_name": self.default_model,
            "interactive": False,
            "max_refinement_rounds": self.max_rounds,
            "preserve_artifacts": True,
            "runs_dir": str(runs_dir),
            "data_dir": str(data_dir),
            "execution_timeout": self.execution_timeout,
        }
        return config

    def _load_final_result(self, final_output_file: Path) -> str:
        raw_text = final_output_file.read_text(encoding="utf-8").strip()
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            return raw_text

        if isinstance(parsed, dict) and set(parsed.keys()) == {"final_answer"}:
            final_answer = parsed["final_answer"]
            if isinstance(final_answer, (dict, list)):
                return json.dumps(final_answer, ensure_ascii=False)
            return str(final_answer)

        if isinstance(parsed, (dict, list)):
            return json.dumps(parsed, ensure_ascii=False)
        return str(parsed)

    def _sync_exec_artifacts(self, exec_dir: Path, output_path: Path) -> Tuple[List[str], List[str]]:
        added_files: List[str] = []
        changed_files: List[str] = []
        if not exec_dir.exists():
            return added_files, changed_files

        for src_path in sorted(exec_dir.rglob("*")):
            if not src_path.is_file():
                continue
            rel_path = src_path.relative_to(exec_dir)
            dest_path = output_path / rel_path
            dest_path.parent.mkdir(parents=True, exist_ok=True)

            existed = dest_path.exists()
            src_bytes = src_path.read_bytes()
            dest_bytes = dest_path.read_bytes() if existed else None
            if existed and dest_bytes == src_bytes:
                continue

            shutil.copy2(src_path, dest_path)
            rel_str = rel_path.as_posix()
            if existed:
                changed_files.append(rel_str)
            else:
                added_files.append(rel_str)

        return added_files, changed_files

    def _run_post_process(self, task_config: Dict[str, Any], output_path: Path) -> Tuple[List[str], List[str]]:
        class _LocalContainer:
            def __init__(self, cwd: Path):
                self.cwd = cwd

            def exec_run(self, cmd: str):
                process = subprocess.run(
                    cmd,
                    cwd=str(self.cwd),
                    shell=True,
                    capture_output=True,
                    text=True,
                )
                return process.returncode, process.stdout + process.stderr

        class _LocalController:
            def __init__(self, cwd: Path):
                self.container = _LocalContainer(cwd)

        post_process_files: List[str] = []
        errors: List[str] = []
        controller = _LocalController(output_path)

        for post_process_name in task_config.get("post_process", []):
            process_function = getattr(configs, post_process_name, None)
            if process_function is None:
                errors.append(f"Unknown post_process function: {post_process_name}")
                continue

            files, error = process_function(str(output_path), controller)
            file_list = files if isinstance(files, list) else list(files)
            post_process_files.extend(
                Path(file_path).relative_to(output_path).as_posix()
                for file_path in file_list
                if file_path
            )
            if error:
                errors.append(error)

        return post_process_files, errors

    def run_task(self, task_config: Dict[str, Any], output_dir: str, instance_id: str) -> TaskRunResult:
        output_path = Path(output_dir)
        task_source_dir = Path(self.args.source_dir) / task_config["id"]
        data_files = self._collect_data_files(task_source_dir)

        run_id = task_config["id"]
        ds_runs_dir = output_path / "dsstar_runs"
        ds_runs_dir.mkdir(parents=True, exist_ok=True)

        runtime_config = self._build_config(run_id=run_id, runs_dir=ds_runs_dir, data_dir=task_source_dir)
        config_path = output_path / "dsstar_config.yaml"
        with open(config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(runtime_config, f, sort_keys=False, allow_unicode=True)

        cmd = [
            self.python_bin,
            "dsstar.py",
            "--config",
            str(config_path.resolve()),
            "--query",
            task_config["instruction"],
            "--data-files",
            *data_files,
        ]
        process = subprocess.run(
            cmd,
            cwd=str(self.dsstar_root),
            capture_output=True,
            text=True,
        )

        stderr = (process.stderr or "").strip()
        stdout = (process.stdout or "").strip()
        run_dir = ds_runs_dir / run_id
        final_output_file = run_dir / "final_output" / "result.json"
        exec_dir = run_dir / "exec_env"

        done = process.returncode == 0 and final_output_file.exists()
        if done:
            result_text = self._load_final_result(final_output_file)
        else:
            result_text = f"DS-STAR execution failed (exit={process.returncode}).\nSTDOUT:\n{stdout}\n\nSTDERR:\n{stderr}"

        trajectory = {
            "Task": task_config["instruction"],
            "system_message": f"backend=dsstar, dsstar_root={self.dsstar_root}",
            "trajectory": [],
        }
        added_files, changed_files = self._sync_exec_artifacts(exec_dir, output_path) if done else ([], [])
        post_process_files, post_process_errors = self._run_post_process(task_config, output_path) if done else ([], [])
        result_files = {
            "added_files": added_files,
            "changed_files": changed_files,
            "post_process_files": post_process_files,
            "error": post_process_errors,
        }

        if done:
            materialized_files = [
                rel_path for rel_path in added_files + changed_files + post_process_files
                if rel_path.endswith((".txt", ".json", ".png", ".jpg", ".jpeg", ".csv", ".npy"))
            ]
            if materialized_files:
                result_text = "\n".join([result_text, *materialized_files]).strip()

        # Keep a concise execution log in task output for debugging/repro.
        debug_log = {
            "command": cmd,
            "cwd": str(self.dsstar_root),
            "return_code": process.returncode,
            "stdout_tail": stdout[-4000:],
            "stderr_tail": stderr[-4000:],
            "run_dir": str(run_dir),
            "synced_files": added_files + changed_files,
            "post_process_files": post_process_files,
            "post_process_errors": post_process_errors,
        }
        os.makedirs(os.path.join(output_dir, "dabench"), exist_ok=True)
        with open(os.path.join(output_dir, "dabench", "dsstar_debug.json"), "w", encoding="utf-8") as f:
            json.dump(debug_log, f, ensure_ascii=False, indent=2)

        return TaskRunResult(
            finished=done,
            result=result_text,
            trajectory=trajectory,
            result_files=result_files,
        )
