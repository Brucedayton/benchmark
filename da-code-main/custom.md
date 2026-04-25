base,py
prompt_agent.py
dsstar.py
README.md
run.py

已完成适配层改造，da-code 现在可以通过统一接口切换到 ds-star，并为未来接入其他 agent 预留了标准扩展点。

我做了什么
新增统一适配层目录：da_agent/adapters/

base.py：定义通用返回结构 TaskRunResult 和接口 AgentAdapter
prompt_agent.py：封装原始 DA-Code 流程（Docker env + PromptAgent），保持原行为
dsstar.py：新增 DSStarAdapter，通过子进程调用 DS-Star-main/dsstar.py 执行任务
__init__.py：提供 build_agent_adapter(args) 工厂方法（懒加载，避免不必要依赖冲突）
改造 run.py

从“写死 PromptAgent”改成“按 backend 选择 adapter”
新增参数：
--agent_backend：prompt / dsstar
--dsstar_root
--dsstar_python
--dsstar_model
--dsstar_max_rounds
--dsstar_execution_timeout
每个 task 执行时统一调用：
task_result = adapter.run_task(...)
最终仍写入 DA-Code 兼容的 dabench/result.json 结构，兼容现有 evaluate.py
更新文档 README.md

增加 DS-Star 运行示例和新参数说明
关键设计点（满足你的“可扩展”目标）
现在 benchmark 层只依赖 AgentAdapter 接口，不再耦合某个具体 agent。
后续接入新 agent，只需要新增一个类（例如 MyAgentAdapter）并在工厂里注册即可，不需要再改主流程。
ds-star 适配采用 CLI 子进程方式，避免强耦合其内部模块与相对路径行为（如 prompt.yaml/运行目录问题），稳定性更好。
使用方式
在 da-code-main 下运行：


python run.py \
  --agent_backend dsstar \
  --dsstar_root ../DS-Star-main \
  --dsstar_model gemini-2.5-flash \
  --task_config da_code/configs/task/examples.jsonl
保留原流程：

python run.py --agent_backend prompt