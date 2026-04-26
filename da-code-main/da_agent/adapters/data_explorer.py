import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

from da_agent import configs

from .base import AgentAdapter, TaskRunResult


class DataExplorerAdapter(AgentAdapter):
    """Adapter that runs data-explorer-launchable's generic QA agent."""

    def __init__(self, args):
        self.args = args
        self.data_explorer_root = Path(args.data_explorer_root).resolve()
        self.python_bin = args.data_explorer_python or sys.executable
        self.model = args.data_explorer_model
        self.timeout = args.data_explorer_timeout

        self.solve_script = self.data_explorer_root / "generic_qa_agent" / "solve.py"
        self.base_config = self.data_explorer_root / "generic_qa_agent" / "config.yml"
        self.src_dir = self.data_explorer_root / "src"

        if not self.data_explorer_root.exists():
            raise FileNotFoundError(f"Data Explorer root does not exist: {self.data_explorer_root}")
        if not self.solve_script.exists():
            raise FileNotFoundError(f"Cannot find generic QA solver: {self.solve_script}")
        if not self.base_config.exists():
            raise FileNotFoundError(f"Cannot find generic QA config: {self.base_config}")

    def _snapshot_files(self, output_path: Path) -> Dict[Path, bytes]:
        files: Dict[Path, bytes] = {}
        if not output_path.exists():
            return files
        for file_path in output_path.rglob("*"):
            if file_path.is_file():
                try:
                    files[file_path.relative_to(output_path)] = file_path.read_bytes()
                except OSError:
                    pass
        return files

    def _diff_files(self, output_path: Path, before: Dict[Path, bytes]) -> Tuple[List[str], List[str]]:
        added_files: List[str] = []
        changed_files: List[str] = []
        for file_path in sorted(output_path.rglob("*")):
            if not file_path.is_file():
                continue
            rel_path = file_path.relative_to(output_path)
            if rel_path.parts and rel_path.parts[0] == "dabench":
                continue
            rel_str = rel_path.as_posix()
            try:
                content = file_path.read_bytes()
            except OSError:
                continue
            if rel_path not in before:
                added_files.append(rel_str)
            elif before[rel_path] != content:
                changed_files.append(rel_str)
        return added_files, changed_files

    def _build_config(self, output_path: Path) -> Path:
        with open(self.base_config, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}

        workspace_dir = output_path / "data_explorer_workspace"
        config.setdefault("function_groups", {}).setdefault("python_executor", {})
        config["function_groups"]["python_executor"]["workspace_dir"] = str(workspace_dir.resolve())
        config["function_groups"]["python_executor"]["timeout"] = self.timeout

        if self.model:
            config.setdefault("llms", {}).setdefault("agent_llm", {})
            config["llms"]["agent_llm"]["model_name"] = self.model
        config.setdefault("workflow", {})["max_iterations"] = self.args.data_explorer_max_iterations

        config_path = output_path / "data_explorer_config.yml"
        with open(config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(config, f, sort_keys=False, allow_unicode=True)
        return config_path

    def _extract_answer(self, stdout: str) -> str:
        matches = re.findall(r"(?m)^Answer:\s*(.*)$", stdout or "")
        if matches:
            return matches[-1].strip()
        return (stdout or "").strip()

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
        output_path.mkdir(parents=True, exist_ok=True)
        task_source_dir = Path(self.args.source_dir) / task_config["id"]
        workspace_dir = output_path / "data_explorer_workspace"
        workspace_dir.mkdir(parents=True, exist_ok=True)

        config_path = self._build_config(output_path)
        before = self._snapshot_files(output_path)

        cmd = [
            self.python_bin,
            str(self.solve_script),
            "--data-dir",
            str(task_source_dir.resolve()),
            "--question",
            task_config["instruction"],
            "--config-file",
            str(config_path.resolve()),
            "--workspace-dir",
            str(workspace_dir.resolve()),
        ]

        env = os.environ.copy()
        python_path = str(self.src_dir)
        if env.get("PYTHONPATH"):
            python_path = python_path + os.pathsep + env["PYTHONPATH"]
        env["PYTHONPATH"] = python_path

        try:
            process = subprocess.run(
                cmd,
                cwd=str(output_path),
                env=env,
                capture_output=True,
                text=True,
                timeout=self.timeout * max(2, self.args.data_explorer_max_iterations),
            )
            return_code = process.returncode
            stdout = (process.stdout or "").strip()
            stderr = (process.stderr or "").strip()
        except subprocess.TimeoutExpired as exc:
            return_code = 124
            stdout = (exc.stdout or "").strip() if isinstance(exc.stdout, str) else ""
            stderr = f"Timeout after {exc.timeout}s"

        result_text = self._extract_answer(stdout)

        solution_file = workspace_dir / "solution.py"
        if solution_file.exists():
            shutil.copy2(solution_file, output_path / "solution.py")

        added_files, changed_files = self._diff_files(output_path, before)
        if return_code == 0:
            post_process_files, post_process_errors = self._run_post_process(task_config, output_path)
        else:
            post_process_files, post_process_errors = [], []

        materialized_files = [
            rel_path for rel_path in added_files + changed_files + post_process_files
            if rel_path.endswith((".txt", ".json", ".png", ".jpg", ".jpeg", ".csv", ".npy", ".py"))
        ]
        if materialized_files:
            result_text = "\n".join([result_text, *materialized_files]).strip()

        done = return_code == 0 and bool(result_text.strip()) and not post_process_errors
        if return_code != 0:
            result_text = (
                f"Data Explorer execution failed (exit={return_code}).\n"
                f"STDOUT:\n{stdout}\n\nSTDERR:\n{stderr}"
            )
        elif not result_text.strip():
            result_text = f"Data Explorer did not produce an answer.\nSTDOUT:\n{stdout}\n\nSTDERR:\n{stderr}"

        trajectory = {
            "Task": task_config["instruction"],
            "system_message": f"backend=data_explorer, data_explorer_root={self.data_explorer_root}",
            "trajectory": [],
        }
        result_files = {
            "added_files": added_files,
            "changed_files": changed_files,
            "post_process_files": post_process_files,
            "error": post_process_errors,
        }

        debug_log = {
            "command": cmd,
            "cwd": str(output_path),
            "return_code": return_code,
            "stdout_tail": stdout[-4000:],
            "stderr_tail": stderr[-4000:],
            "synced_files": added_files + changed_files,
            "post_process_files": post_process_files,
            "post_process_errors": post_process_errors,
        }
        os.makedirs(os.path.join(output_dir, "dabench"), exist_ok=True)
        with open(os.path.join(output_dir, "dabench", "data_explorer_debug.json"), "w", encoding="utf-8") as f:
            json.dump(debug_log, f, ensure_ascii=False, indent=2)

        return TaskRunResult(
            finished=done,
            result=result_text,
            trajectory=trajectory,
            result_files=result_files,
        )
