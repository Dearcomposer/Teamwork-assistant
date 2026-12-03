from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agents.nodes import monitoring, planning, review
from app.agents.state import MonitoringState, PlanningState, ReviewState


def build_planning_graph(checkpointer):
    """需求提取 → 拆解排期 → 人工确认(interrupt) → 写入看板。"""
    graph = StateGraph(PlanningState)
    graph.add_node("extract_requirements", planning.extract_requirements)
    graph.add_node("generate_plan", planning.generate_plan)
    graph.add_node("await_confirmation", planning.await_confirmation)
    graph.add_node("persist_plan", planning.persist_plan)
    graph.add_node("finalize_rejected", planning.finalize_rejected)

    graph.add_edge(START, "extract_requirements")
    graph.add_edge("extract_requirements", "generate_plan")
    graph.add_edge("generate_plan", "await_confirmation")
    graph.add_conditional_edges(
        "await_confirmation",
        planning.route_after_confirmation,
        {
            "persist": "persist_plan",
            "revise": "generate_plan",
            "reject": "finalize_rejected",
        },
    )
    graph.add_edge("persist_plan", END)
    graph.add_edge("finalize_rejected", END)
    return graph.compile(checkpointer=checkpointer)


def build_monitoring_graph(checkpointer):
    """巡检 → 调整建议 → 人工确认(interrupt) → 应用调整。"""
    graph = StateGraph(MonitoringState)
    graph.add_node("collect_health", monitoring.collect_health)
    graph.add_node("propose_adjustments", monitoring.propose_adjustments)
    graph.add_node("await_confirmation", monitoring.await_adjustment_confirmation)
    graph.add_node("apply_adjustments", monitoring.apply_adjustments)
    graph.add_node("finalize_rejected", monitoring.finalize_adjustment_rejected)

    graph.add_edge(START, "collect_health")
    graph.add_edge("collect_health", "propose_adjustments")
    graph.add_edge("propose_adjustments", "await_confirmation")
    graph.add_conditional_edges(
        "await_confirmation",
        monitoring.route_after_adjustment,
        {
            "apply": "apply_adjustments",
            "revise": "propose_adjustments",
            "reject": "finalize_rejected",
        },
    )
    graph.add_edge("apply_adjustments", END)
    graph.add_edge("finalize_rejected", END)
    return graph.compile(checkpointer=checkpointer)


def build_review_graph(checkpointer):
    """收集材料 → 按评分标准检查 → 持久化评审结果。"""
    graph = StateGraph(ReviewState)
    graph.add_node("collect_submission", review.collect_submission)
    graph.add_node("rubric_review", review.rubric_review)
    graph.add_node("persist_review", review.persist_review)

    graph.add_edge(START, "collect_submission")
    graph.add_edge("collect_submission", "rubric_review")
    graph.add_edge("rubric_review", "persist_review")
    graph.add_edge("persist_review", END)
    return graph.compile(checkpointer=checkpointer)


GRAPH_BUILDERS = {
    "planning": build_planning_graph,
    "monitoring": build_monitoring_graph,
    "review": build_review_graph,
}
