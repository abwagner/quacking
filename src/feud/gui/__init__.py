"""
Feud GUI - Web-based dashboard for VDD orchestration.

This module provides a Streamlit-based GUI for monitoring and controlling
the Feud VDD orchestration process.
"""

from feud.gui.client import FeudDaemonClient

__all__ = ["FeudDaemonClient"]
