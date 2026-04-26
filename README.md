# Benchmark Workspace

This repository collects three related benchmark and agent codebases in one place:

- `da-code-main/`: DA-Code benchmark runner and evaluator
- `DS-Star-main/`: DS-STAR data science agent
- `data-explorer-launchable-main/`: data-explorer benchmark/agent code

The repository is intentionally code-and-config only. Large benchmark datasets and generated outputs are excluded by `.gitignore`.

## Repository Layout

```text
benchmark/
├── README.md
├── .gitignore
├── da-code-main/
├── DS-Star-main/
└── data-explorer-launchable-main/
```

## DA-Code Adapters

The main integration in this repo is the adapter layer that lets `da-code-main` run tasks with:

- the original DA-Code prompt agent
- the DS-STAR backend
- the Data Explorer backend

The adapter entrypoint is:

- `da-code-main/da_agent/adapters/__init__.py`

The adapter interface is defined in:

- `da-code-main/da_agent/adapters/base.py`

Concrete backends:

- `da-code-main/da_agent/adapters/prompt_agent.py`
- `da-code-main/da_agent/adapters/dsstar.py`
- `da-code-main/da_agent/adapters/data_explorer.py`

### What the DS-STAR adapter does

`DSStarAdapter` runs `DS-Star-main/dsstar.py` as a subprocess, then converts the output into the DA-Code result layout expected by `evaluate.py`.

Compatibility logic included in the current version:

1. It writes a per-task DS-STAR runtime config into the DA-Code task output directory.
2. It launches DS-STAR with the DA-Code task instruction and source files.
3. It reads DS-STAR `final_output/result.json` and unwraps the common `{"final_answer": ...}` format into a DA-Code-friendly result string.
4. It syncs files generated in DS-STAR `exec_env/` back into the DA-Code task output directory.
5. It runs DA-Code `post_process` hooks when needed.
   For plot tasks this produces:
   `dabench/plot.json`
   `dabench/result.npy`
6. It writes DA-Code-compatible task metadata into:
   `output/<experiment>/<task_id>/dabench/result.json`

### Important DS-STAR fixes included here

The synced version of `DS-Star-main/dsstar.py` includes two practical fixes for adapter mode:

- `prompt.yaml` is loaded relative to the script location instead of the shell working directory.
- generated code now runs with `cwd=exec_env`, so relative output files like `result.csv` or `result.png` are created inside the task run area instead of the DS-STAR repo root.

### What the Data Explorer adapter does

`DataExplorerAdapter` runs `data-explorer-launchable-main/generic_qa_agent/solve.py` as a subprocess, then converts its output into the same DA-Code result layout.

Compatibility logic included in the current version:

1. It creates a per-task NAT config under the DA-Code task output directory.
2. It sets the Data Explorer Python executor workspace to that task output directory.
3. It launches the generic QA solver with the DA-Code task source directory and instruction.
4. It extracts the final `Answer:` line from stdout as the DA-Code result text.
5. It records files created or changed in the task output directory, so file tasks can be evaluated.
6. It runs DA-Code `post_process` hooks when needed, including plot metadata extraction.
7. It writes debug metadata to:
   `output/<experiment>/<task_id>/dabench/data_explorer_debug.json`

## Setup

### 1. DA-Code

From `da-code-main/`:

```bash
pip install -r requirements.txt
```

DA-Code uses Docker for the original prompt-agent backend.

Environment variables commonly used:

```bash
export OPENAI_API_KEY=your_openai_api_key
export GEMINI_API_KEY=your_gemini_api_key
export AZURE_API_KEY=your_azure_api_key
export AZURE_ENDPOINT=your_azure_endpoint
```

### 2. DS-STAR

From `DS-Star-main/`:

```bash
uv sync
```

or install dependencies however you normally manage Python environments.

Example model credentials:

```bash
export GEMINI_API_KEY=your_gemini_api_key
export OPENAI_API_KEY=your_openai_api_key
```

### 3. Data Explorer

From `data-explorer-launchable-main/`:

```bash
uv sync
```

Data Explorer uses NVIDIA NAT and LiteLLM through its `generic_qa_agent/config.yml`. Configure the model credentials required by the selected model. For the default config, make sure the provider key for `claude-haiku-4-5-20251001` is available in the environment.

You can override the model from DA-Code with `--data_explorer_model`.

### 4. Benchmark data

This repository does not include large benchmark datasets.

If you want to run DA-Code tasks end-to-end, place datasets under:

- `da-code-main/da_code/source/`
- `da-code-main/da_code/gold/`

These directories are ignored in git on purpose.

## Common Commands

### Run DA-Code with the original backend

From `da-code-main/`:

```bash
python run.py \
  --agent_backend prompt \
  --model gpt-4o \
  --task_config da_code/configs/task/visual.jsonl
```

### Run DA-Code with the DS-STAR backend

From `da-code-main/`:

```bash
python run.py \
  --agent_backend dsstar \
  --dsstar_root ../DS-Star-main \
  --dsstar_model gemini-2.5-flash \
  --task_config da_code/configs/task/visual.jsonl \
  --output_dir output
```

Useful DS-STAR adapter flags:

- `--dsstar_root`: path to the DS-STAR project
- `--dsstar_python`: Python interpreter used to launch DS-STAR
- `--dsstar_model`: model name written into the DS-STAR runtime config
- `--dsstar_max_rounds`: refinement rounds for DS-STAR
- `--dsstar_execution_timeout`: per-code execution timeout in seconds

### Run DA-Code with the Data Explorer backend

From `da-code-main/`:

```bash
python run.py \
  --agent_backend data_explorer \
  --data_explorer_root ../data-explorer-launchable-main \
  --data_explorer_model claude-haiku-4-5-20251001 \
  --task_config da_code/configs/task/visual.jsonl \
  --output_dir output
```

Useful Data Explorer adapter flags:

- `--data_explorer_root`: path to the data-explorer-launchable project
- `--data_explorer_python`: Python interpreter used to launch Data Explorer
- `--data_explorer_model`: optional NAT model_name override
- `--data_explorer_timeout`: Python executor timeout in seconds
- `--data_explorer_max_iterations`: approximate agent iteration budget

### Run a single DA-Code task

```bash
python run.py \
  --agent_backend data_explorer \
  --data_explorer_root ../data-explorer-launchable-main \
  --task_config da_code/configs/task/all.jsonl \
  --example_name plot-bar-006 \
  --output_dir output
```

### Retry only failed tasks

```bash
python run.py \
  --agent_backend data_explorer \
  --data_explorer_root ../data-explorer-launchable-main \
  --task_config da_code/configs/task/all.jsonl \
  --retry_failed \
  --output_dir output
```

### Evaluate DA-Code outputs

```bash
python evaluate.py \
  --output_dir output/<experiment_id> \
  --gold_dir da_code/gold \
  --eval_json da_code/configs/eval/eval_all.jsonl \
  --result_dir results \
  --timeout_seconds 300
```

### Run DS-STAR directly

From `DS-Star-main/`:

```bash
uv run python dsstar.py \
  --data-files file1.csv file2.csv \
  --query "What is the total sales by department?"
```

Resume a previous DS-STAR run:

```bash
uv run python dsstar.py --resume <run_id>
```

Edit the last generated DS-STAR code artifact:

```bash
uv run python dsstar.py --edit-last --resume <run_id>
```

## Output Layout

In DA-Code adapter mode, task outputs are expected under:

```text
da-code-main/output/<experiment_id>/<task_id>/
├── dabench/
│   ├── result.json
│   ├── dsstar_debug.json
│   ├── data_explorer_debug.json
│   ├── plot.json           # plot tasks only
│   └── result.npy          # plot tasks only
├── dsstar_config.yaml
├── dsstar_runs/
├── data_explorer_config.yml
└── data_explorer_workspace/
```

This layout is what `da-code-main/evaluate.py` reads.

## Notes

- The repository excludes large benchmark datasets and generated outputs to keep git history small.
- If DS-STAR evaluation fails on file-based tasks, first inspect:
  `output/<experiment_id>/<task_id>/dabench/dsstar_debug.json`
- If Data Explorer evaluation fails on file-based tasks, first inspect:
  `output/<experiment_id>/<task_id>/dabench/data_explorer_debug.json`
- Plot tasks rely on DA-Code post-processing, not just the image file itself.
