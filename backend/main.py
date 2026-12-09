"""Policy pipeline.

    uv run python main.py [--strict]

Hyperparameters live in hyperparams.py. This file wires the graph.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # hyperparams.py is in the project root

from langgraph.graph import END, START, StateGraph

import hyperparams
from pipeline.app import cli
from pipeline.cached import step
from pipeline.evaluate import evaluate_policy, score_run
from pipeline.graph import PolicyOutput, PolicyState, RunState, compile_graph, fan_out, list_pdfs
from pipeline.handoff import handoff
from pipeline.nodes.check import check_policy
from pipeline.nodes.cover import extract_cover
from pipeline.nodes.parse import parse_pdf
from pipeline.nodes.policy import extract_policy


def policy_graph(cfg, evaluate=False):
    """One PDF: parse -> {policy -> check, cover} -> handoff [-> evaluate].
    A step reads the output of the step before it; its name is its hyperparameter section."""
    g = StateGraph(PolicyState, output_schema=PolicyOutput)
    g.add_node(step("parse", parse_pdf, cfg.parse))
    g.add_node(step("policy", extract_policy, cfg.policy))  # who, which policy, period, amounts
    g.add_node(step("cover", extract_cover, cfg.cover))  # coverage lines, exclusions, issues
    g.add_node(step("check", check_policy, cfg.check))  # complete and consistent? (no LLM)
    g.add_node("handoff", handoff)  # to the downstream agent
    g.add_edge(START, "parse")
    g.add_edge("parse", "policy")
    g.add_edge("parse", "cover")
    g.add_edge("policy", "check")
    g.add_edge(["cover", "check"], "handoff")
    if evaluate:  # development only: compare with the answer file next to the PDF
        g.add_node("evaluate", evaluate_policy)
        g.add_edge("handoff", "evaluate")
        g.add_edge("evaluate", END)
    else:
        g.add_edge("handoff", END)
    return compile_graph(g, cfg)


def build_graph(cfg, evaluate=False):
    """The whole run: find the PDFs, then one parallel branch per PDF [-> score].
    evaluate=True for development runs (CLI); the Docker server never sets it."""
    g = StateGraph(RunState)
    g.add_node("discover", list_pdfs)
    g.add_node("process_policy", policy_graph(cfg, evaluate))
    g.add_edge(START, "discover")
    g.add_conditional_edges("discover", fan_out, ["process_policy"])
    if evaluate:  # development only: accuracy per key over the whole run
        g.add_node("score", score_run)
        g.add_edge("process_policy", "score")
        g.add_edge("score", END)
    else:
        g.add_edge("process_policy", END)
    return g.compile()


def main(argv=None):
    return cli(build_graph, hyperparams, argv)


if __name__ == "__main__":
    raise SystemExit(main())
