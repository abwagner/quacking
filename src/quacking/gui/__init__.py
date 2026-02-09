"""
Quacking GUI - Web-based dashboard for VDD orchestration.

This module provides a Streamlit-based GUI for monitoring and controlling
the Quacking VDD orchestration process.
"""

from quacking.gui.client import QuackingDaemonClient

__all__ = ["QuackingDaemonClient"]
