import os
from typing import Any, Dict

from da_agent.agent.agents import PromptAgent
from da_agent.envs.da_agent import DA_Agent_Env

from .base import AgentAdapter, TaskRunResult


class PromptAgentAdapter(AgentAdapter):
    """Original DA-Code prompt-agent pipeline adapter."""

    def __init__(self, args):
        self.args = args
        self.env_config = {
            "image_name": "da_agent-image",
            "init_args": {
                "name": "benchmark-runner",
                "work_dir": "/workspace",
            },
        }
        self.agent = PromptAgent(
            model=args.model,
            max_tokens=args.max_tokens,
            top_p=args.top_p,
            temperature=args.temperature,
            max_memory_length=args.max_memory_length,
            max_steps=args.max_steps,
        )

    def run_task(self, task_config: Dict[str, Any], output_dir: str, instance_id: str) -> TaskRunResult:
        env_config = {
            "image_name": self.env_config["image_name"],
            "init_args": dict(self.env_config["init_args"]),
        }
        env_config["init_args"]["name"] = instance_id.replace("/", "-")

        env = DA_Agent_Env(
            env_config=env_config,
            task_config=task_config,
            source_dir=self.args.source_dir,
            cache_dir="./cache",
            mnt_dir=output_dir,
        )
        try:
            self.agent.set_env_and_task(env)
            done, result_output = self.agent.run()
            trajectory = self.agent.get_trajectory()

            os.makedirs(os.path.join(output_dir, "dabench"), exist_ok=True)
            result_files = env.post_process()
            env._cleanup_source_files()

            return TaskRunResult(
                finished=done,
                result=result_output,
                trajectory=trajectory,
                result_files=result_files,
            )
        finally:
            env.close()
