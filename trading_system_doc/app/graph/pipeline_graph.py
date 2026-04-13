"""
Trading Pipeline Graph
======================
Assembles the LangGraph `StateGraph` for the 3-minute trading cycle.

Graph topology:
    START
      │
      ▼
  check_market_open ──(closed)──► END
      │ (open)
      ▼
  fetch_data ──(no data)──► END
      │
      ▼
  build_context
      │
      ▼
  compute_features
      │
      ▼
  generate_signal
      │
      ▼
  check_exit ──(hold/low-conf)──► store_candle
      │ (actionable signal)          │
      ▼                              │
  execute_trade                      │
      │                              │
      └──────────────────────────────┘
                     │
                     ▼
               store_candle
                     │
                     ▼
               log_cycle
                     │
                     ▼
                    END

Usage:
    from app.graph.pipeline_graph import trading_graph
    result = trading_graph.invoke({})   # run one complete 3-min cycle
"""

from langgraph.graph import StateGraph, END

from app.graph.state import TradingState
from app.graph.nodes import (
    node_check_market_open,
    node_fetch_data,
    node_build_context,
    node_compute_features,
    node_generate_signal,
    node_check_exit,
    node_execute_trade,
    node_store_candle,
    node_log_cycle,
)
from app.graph.edges import (
    route_after_market_check,
    route_after_fetch,
    route_after_signal,
    route_after_exit_check,
)


def build_trading_graph() -> StateGraph:
    """Construct and compile the trading pipeline StateGraph."""

    graph = StateGraph(TradingState)

    # ── Register nodes ────────────────────────────────────────────────────
    graph.add_node("check_market_open", node_check_market_open)
    graph.add_node("fetch_data",        node_fetch_data)
    graph.add_node("build_context",     node_build_context)
    graph.add_node("compute_features",  node_compute_features)
    graph.add_node("generate_signal",   node_generate_signal)
    graph.add_node("check_exit",        node_check_exit)
    graph.add_node("execute_trade",     node_execute_trade)
    graph.add_node("store_candle",      node_store_candle)
    graph.add_node("log_cycle",         node_log_cycle)

    # ── Entry point ───────────────────────────────────────────────────────
    graph.set_entry_point("check_market_open")

    # ── Conditional edges ─────────────────────────────────────────────────
    graph.add_conditional_edges(
        "check_market_open",
        route_after_market_check,
        {"fetch_data": "fetch_data", END: END},
    )
    graph.add_conditional_edges(
        "fetch_data",
        route_after_fetch,
        {"build_context": "build_context", END: END},
    )
    graph.add_conditional_edges(
        "generate_signal",
        route_after_signal,
        {"check_exit": "check_exit", "store_candle": "store_candle"},
    )
    graph.add_conditional_edges(
        "check_exit",
        route_after_exit_check,
        {"execute_trade": "execute_trade", "store_candle": "store_candle"},
    )

    # ── Linear edges ──────────────────────────────────────────────────────
    graph.add_edge("build_context",    "compute_features")
    graph.add_edge("compute_features", "generate_signal")
    graph.add_edge("execute_trade",    "store_candle")
    graph.add_edge("store_candle",     "log_cycle")
    graph.add_edge("log_cycle",        END)

    return graph.compile()


# Module-level singleton — compiled once, reused each 3-min cycle
trading_graph = build_trading_graph()
