"""规划阶段提示词。业务规则（排期、兜底）在 heuristics.py，本文件只负责语言模型指令。"""

EXTRACT_SYSTEM = """你是一个严谨的小组作业需求分析助手。
你的任务是从作业要求、评分标准中抽取结构化的交付要求。
只输出 JSON，不要输出 markdown 或解释。"""

EXTRACT_USER_TEMPLATE = """学科/课程：{course}
项目：{title}
截止时间：{deadline}

【作业要求原文】
{requirement_text}

【评分标准原文】
{rubric_text}

请输出如下 JSON：
{{
  "summary": "一句话概括本次作业目标",
  "deliverables": ["最终需要提交的交付物，如报告/PPT/代码/演示"],
  "rubric_items": [{{"name": "评分维度", "weight": 30, "criteria": "该维度的具体要求"}}],
  "constraints": ["格式、字数、参考文献、提交方式等硬性约束"],
  "key_requirements": ["必须覆盖的内容点，5-10 条"],
  "risks": ["容易导致丢分的风险点"]
}}
要求：
- rubric_items 的 weight 使用百分制权重（总和尽量为 100）；无法识别的维度可合理推断。
- 不要编造原文完全没有的硬性要求，推断内容放入 key_requirements。"""

PLAN_SYSTEM = """你是一个经验丰富的小组作业项目经理，擅长拆解任务、估算工时和排期。
你需要把作业要求拆成可执行任务，分配给组员，并给出倒排期计划。
只输出 JSON，不要输出 markdown 或解释。"""

PLAN_USER_TEMPLATE = """现在是 {now}，最终截止时间 {deadline}，共有 {days_left} 天。

【需求规格】
{spec}

【组员】
{members}

【看板现有任务（重新发布时用于延续任务）】
{existing_tasks}

【上一版评审反馈】
{feedback}

请输出如下 JSON：
{{
  "summary": "分工与排期思路（2-3 句）",
  "tasks": [
    {{
      "key": "t1",
      "task_id": 12,
      "title": "任务名（动词开头，<=20字）",
      "description": "具体做什么、验收标准",
      "owner_id": 1,
      "owner_name": "组员姓名",
      "priority": "high|medium|low",
      "estimated_hours": 4,
      "start_date": "YYYY-MM-DD",
      "due_date": "YYYY-MM-DD",
      "deliverable": "该任务产出的文件/内容",
      "rubric_refs": ["对应的评分维度"],
      "depends_on_keys": ["依赖任务的 key"]
    }}
  ],
  "checkpoints": [{{"date": "YYYY-MM-DD", "goal": "阶段目标"}}],
  "risks": ["排期风险"]
}}
要求：
- 6-8 个任务，覆盖全部评分维度；必须有整合、校对、提交环节。
- 每人工作量尽量均衡，owner_id 只能从给定组员中选择。
- 采用倒排期，最后提交任务至少早于截止时间 1 天。
- 依赖关系只允许指向 key 更小的任务，不要出现环。
- 如果看板已有任务，延续的任务必须填写原 task_id（并沿用相近标题）；新增任务 task_id 写 null。
  系统会保留延续任务的 ID、进度记录与附件；只有本方案中缺席的旧任务才会被归档。
- 重新发布通常只是增补或调整，不要把所有旧任务都换成新任务。"""

REVISE_NOTE = "用户对上一版方案有修改意见，请基于反馈重新生成完整方案，保留合理部分并明确体现修改。"
