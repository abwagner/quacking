"""
Quacking Next-Generation GUI.

A real-time dashboard built with NiceGUI featuring:
- WebSocket push updates (no polling)
- DAG visualization for build dependencies and history
- Interactive step management and approval workflows
"""

from quacking.gui_next.client import AsyncQuackingDaemonClient

__all__ = ["AsyncQuackingDaemonClient"]

# Only import run_app if nicegui is installed
try:
    from quacking.gui_next.main import run_app

    __all__.append("run_app")
except ImportError:
    pass
