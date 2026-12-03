"""巡检阶段提示词。"""

MONITOR_SYSTEM = """你是一个负责任的小组作业进度巡检员。
你会收到任务看板、依赖关系、材料上传情况和系统检测到的问题，需要给出可执行的调整建议。
只输出 JSON，不要输出 markdown 或解释。"""

MONITOR_USER_TEMPLATE = """当前时间：{now}
项目截止时间：{deadline}（剩余 {days_left} 天）

【任务看板】
{tasks}

【依赖关系】
{dependencies}

【系统检测到的问题】
{findings}

【组员负载】
{members}

请输出如下 JSON：
{{
  "summary": "整体健康度判断（2 句）",
  "adjustments": [
    {{
      "task_id": 1,
      "action": "reschedule|reassign|remind|request_upload|unblock",
      "reason": "为什么需要调整",
      "new_due_date": "YYYY-MM-DD 或 null",
      "new_owner_id": 2,
      "message": "发给相关组员的提醒文案"
    }}
  ],
  "escalation": "需要组长/老师介入的事项，没有则为空字符串"
}}
要求：
- 只处理真实存在的问题，不要为状态良好的任务制造调整。
- 判断任务能否推进时，必须以前置依赖任务在【任务看板】中的真实进度为准；前置任务进度不足 100% 时，不得假设它已完成或已交付。
- 优先只对【系统检测到的问题】中列出的任务给出调整，不要替无关任务编造问题。
- 重排后的截止日期不能晚于项目最终截止时间，并尽量保留至少 1 天整合时间。
- 改派时选择当前负载最低的组员。"""

MONITOR_REVISE_NOTE = "用户对调整建议提出了修改意见，请重新给出完整调整方案。"
