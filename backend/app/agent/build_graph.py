"""LangGraph workflow builder wiring input validation, parallel lead subgraphs, and LLM steps."""

from typing import Literal

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from app.agent.nodes.build_profile import build_profile
from app.agent.nodes.critique import critique
from app.agent.nodes.draft_email import draft_email
from app.agent.nodes.email_gate import email_gate
from app.agent.nodes.human_review import human_review
from app.agent.nodes.personalize import personalize
from app.agent.nodes.resolve_email import resolve_email
from app.agent.nodes.select_resume import select_resume
from app.agent.nodes.send_email import send_email
from app.agent.nodes.validate_input import validate_input
from app.agent.state import AgentState, Lead, LeadStatus, LeadSubgraphState
from app.core.logging import log_context

LeadSubgraphEntry = Literal["resolve_email", "build_profile", "select_resume", "draft_email"]


def _route_if_pending(state: LeadSubgraphState) -> Literal["build_profile", "__end__"]:
    if state["lead"].status == LeadStatus.PENDING:
        return "build_profile"
    return "__end__"


def _route_if_profile_ready(next_node: str):
    def _router(state: LeadSubgraphState) -> str:
        if state["lead"].status == LeadStatus.PROFILE_READY:
            return next_node
        return "__end__"

    return _router


def _route_after_critique(state: LeadSubgraphState) -> Literal["draft_email", "__end__"]:
    if state["lead"].status == LeadStatus.PROFILE_READY:
        return "draft_email"
    return "__end__"


def build_lead_subgraph(entry: LeadSubgraphEntry = "resolve_email") -> CompiledStateGraph:
    """Build the single-lead processing subgraph for full or partial re-runs."""
    sub = StateGraph(LeadSubgraphState)

    if entry == "resolve_email":
        sub.add_node("resolve_email", resolve_email)
        sub.add_node("email_gate", email_gate)
        sub.add_node("build_profile", build_profile)
        sub.add_edge(START, "resolve_email")
        sub.add_edge("resolve_email", "email_gate")
        sub.add_conditional_edges("email_gate", _route_if_pending)

    if entry in {"resolve_email", "build_profile"}:
        if entry == "build_profile":
            sub.add_node("build_profile", build_profile)
            sub.add_edge(START, "build_profile")
        sub.add_node("select_resume", select_resume)
        sub.add_conditional_edges(
            "build_profile",
            _route_if_profile_ready("select_resume"),
            ["select_resume", "__end__"],
        )

    if entry in {"resolve_email", "build_profile", "select_resume"}:
        if entry == "select_resume":
            sub.add_node("select_resume", select_resume)
            sub.add_edge(START, "select_resume")
        sub.add_node("personalize", personalize)
        sub.add_conditional_edges(
            "select_resume",
            _route_if_profile_ready("personalize"),
            ["personalize", "__end__"],
        )

    if entry in {"resolve_email", "build_profile", "select_resume"}:
        sub.add_node("draft_email", draft_email)
        sub.add_conditional_edges(
            "personalize",
            _route_if_profile_ready("draft_email"),
            ["draft_email", "__end__"],
        )
    else:
        sub.add_node("draft_email", draft_email)
        sub.add_edge(START, "draft_email")

    sub.add_node("critique", critique)
    sub.add_edge("draft_email", "critique")
    sub.add_conditional_edges(
        "critique",
        _route_after_critique,
        ["draft_email", "__end__"],
    )
    return sub.compile()


def _fan_out_leads(state: AgentState) -> list[Send] | str:
    pending = [
        Send(
            "process_profile",
            {
                "lead": lead,
                "role": state["role"],
                "job_description": state.get("job_description"),
                "tone": state["tone"],
                "resume_mode": state["resume_mode"],
                "pinned_resume_id": state.get("pinned_resume_id"),
                "resumes": state.get("resumes", []),
            },
        )
        for lead in state.get("leads", {}).values()
        if lead.status == LeadStatus.PENDING
    ]
    return pending if pending else "join_profiles"


async def _join_profiles(state: AgentState) -> dict[str, object]:
    """Join parallel lead branches (extension point for Part 5 review/send steps)."""
    return {}


def build_graph(checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    """Build the main Outreach Agent LangGraph with parallel per-lead execution."""
    lead_subgraph = build_lead_subgraph(entry="resolve_email")

    async def _run_process_profile(
        sub_state: LeadSubgraphState,
        config: RunnableConfig,
    ) -> dict[str, dict[str, Lead]]:
        configurable = config.get("configurable", {})
        on_lead_node = configurable.get("on_lead_node")
        run_id = configurable.get("thread_id")
        updated: Lead = sub_state["lead"]
        with log_context(run_id=str(run_id) if run_id else None, lead_id=updated.lead_id):
            try:
                async for update in lead_subgraph.astream(sub_state, stream_mode="updates"):
                    for node_name, node_output in update.items():
                        if isinstance(node_output, dict) and "lead" in node_output:
                            updated = node_output["lead"]
                            if on_lead_node is not None:
                                await on_lead_node(node_name, updated)
            except Exception as exc:
                updated = updated.model_copy(deep=True)
                updated.status = LeadStatus.FAILED
                updated.error = f"Lead execution failed: {exc}"
                if on_lead_node is not None:
                    await on_lead_node("process_profile", updated)
        return {"leads": {updated.lead_id: updated}}

    graph = StateGraph(AgentState)
    graph.add_node("validate_input", validate_input)
    graph.add_node("process_profile", _run_process_profile)
    graph.add_node("join_profiles", _join_profiles)
    graph.add_node("human_review", human_review)
    graph.add_node("send_email", send_email)

    graph.add_edge(START, "validate_input")
    graph.add_conditional_edges(
        "validate_input",
        _fan_out_leads,
        ["process_profile", "join_profiles"],
    )
    graph.add_edge("process_profile", "join_profiles")
    graph.add_edge("join_profiles", "human_review")
    graph.add_edge("human_review", "send_email")
    graph.add_edge("send_email", END)

    saver = checkpointer if checkpointer is not None else MemorySaver()
    return graph.compile(checkpointer=saver)
