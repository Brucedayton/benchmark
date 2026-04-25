from .base import AgentAdapter, TaskRunResult


def build_agent_adapter(args):
    backend = getattr(args, "agent_backend", "prompt")
    if backend == "prompt":
        from .prompt_agent import PromptAgentAdapter
        return PromptAgentAdapter(args)
    if backend == "dsstar":
        from .dsstar import DSStarAdapter
        return DSStarAdapter(args)
    raise ValueError(f"Unsupported agent backend: {backend}")
