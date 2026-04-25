from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class TaskRunResult:
    finished: bool
    result: str
    trajectory: Dict[str, Any]
    result_files: Dict[str, Any] = field(default_factory=dict)


class AgentAdapter:
    """Unified adapter interface for benchmark agents."""

    def run_task(self, task_config: Dict[str, Any], output_dir: str, instance_id: str) -> TaskRunResult:
        raise NotImplementedError
