"""
Quacking GUI - Streamlit Dashboard for VDD Orchestration.

Launch with: streamlit run src/quacking/gui/app.py
Or use: quacking gui
"""

import time
from pathlib import Path
from typing import Any

import streamlit as st  # type: ignore[import-not-found]

from quacking.core.auth import (
    get_api_key,
    get_api_key_source,
    save_api_key,
    validate_api_key,
)
from quacking.gui.client import DaemonStatus, QuackingDaemonClient
from quacking.skills.spec_writing import SpecWriterSkill


def open_folder_dialog(initial_dir: str | None = None) -> str | None:
    """
    Open a native folder picker dialog using macOS AppleScript.

    Returns the selected folder path or None if cancelled.
    """
    import subprocess
    import sys

    if sys.platform != "darwin":
        # Fallback for non-macOS: just return None
        return None

    try:
        # Use AppleScript to open native Finder folder picker
        script = """
        tell application "System Events"
            activate
        end tell
        set chosenFolder to choose folder with prompt "Select Project Folder"
        return POSIX path of chosenFolder
        """

        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=120,
        )

        if result.returncode == 0 and result.stdout.strip():
            folder = result.stdout.strip()
            # Remove trailing slash if present
            return folder.rstrip("/")
        return None
    except Exception:
        return None


# Page config
st.set_page_config(
    page_title="Quacking VDD Dashboard",
    page_icon="⚔️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Custom CSS
st.markdown(
    """
<style>
    .status-idle { color: #6c757d; }
    .status-planning { color: #0d6efd; }
    .status-building { color: #0dcaf0; }
    .status-reviewing { color: #ffc107; }
    .status-paused { color: #fd7e14; }
    .status-complete { color: #198754; }
    .status-failed { color: #dc3545; }

    .metric-card {
        background-color: #f8f9fa;
        border-radius: 8px;
        padding: 16px;
        margin: 8px 0;
    }

    .escalation-high { border-left: 4px solid #dc3545; }
    .escalation-medium { border-left: 4px solid #ffc107; }
    .escalation-low { border-left: 4px solid #6c757d; }

    .step-pending { opacity: 0.6; }
    .step-in_progress { border-left: 4px solid #0dcaf0; }
    .step-completed { border-left: 4px solid #198754; }
    .step-failed { border-left: 4px solid #dc3545; }

    .project-card {
        background-color: #f8f9fa;
        border: 1px solid #dee2e6;
        border-radius: 8px;
        padding: 16px;
        margin: 8px 0;
        cursor: pointer;
    }

    .project-card:hover {
        border-color: #0d6efd;
        box-shadow: 0 2px 8px rgba(0,0,0,0.1);
    }

    .summary-panel {
        background-color: #f8f9fa;
        border: 1px solid #dee2e6;
        border-radius: 8px;
        padding: 16px;
        height: 100%;
    }

    .agent-active {
        background-color: #198754;
        color: #ffffff;
        border-radius: 4px;
        padding: 10px;
        margin: 4px 0;
    }

    .agent-active strong {
        color: #ffffff;
    }

    .agent-active small {
        color: #d1e7dd;
    }

    .agent-idle {
        background-color: #495057;
        color: #adb5bd;
        border-radius: 4px;
        padding: 10px;
        margin: 4px 0;
    }

    .agent-idle strong {
        color: #dee2e6;
    }

    .agent-totals {
        background-color: #212529;
        color: #ffffff;
        border-radius: 4px;
        padding: 12px;
        margin-top: 12px;
    }

    .agent-totals .metric-label {
        color: #6c757d;
        font-size: 0.85em;
    }

    .agent-totals .metric-value {
        color: #ffffff;
        font-size: 1.1em;
        font-weight: bold;
    }
</style>
""",
    unsafe_allow_html=True,
)


# =============================================================================
# CLIENT & STATE MANAGEMENT
# =============================================================================


def get_client() -> QuackingDaemonClient:
    """Get or create the daemon client."""
    if "client" not in st.session_state:
        daemon_url = st.session_state.get("daemon_url", "ws://localhost:8765")
        st.session_state.client = QuackingDaemonClient(daemon_url)
    client: QuackingDaemonClient = st.session_state.client
    return client


def get_spec_writer() -> SpecWriterSkill:
    """Get or create the spec writer skill instance."""
    if "spec_writer" not in st.session_state:
        st.session_state.spec_writer = SpecWriterSkill()
    spec_writer: SpecWriterSkill = st.session_state.spec_writer
    return spec_writer


def reset_spec_writer() -> None:
    """Reset the spec writer skill for a new project."""
    st.session_state.spec_writer = SpecWriterSkill()
    st.session_state.spec_conversation = []
    st.session_state.spec_preview = None


def render_mermaid(mermaid_code: str) -> None:
    """Render a mermaid diagram using Streamlit's native support."""
    st.markdown(f"```mermaid\n{mermaid_code}\n```")


def render_spec_markdown(spec_content: str) -> None:
    """Render specification markdown with mermaid diagram support."""
    import re

    mermaid_pattern = r"```mermaid\n(.*?)```"
    parts = re.split(mermaid_pattern, spec_content, flags=re.DOTALL)

    for i, part in enumerate(parts):
        if i % 2 == 0:
            if part.strip():
                st.markdown(part)
        else:
            render_mermaid(part.strip())


# =============================================================================
# SIDEBAR
# =============================================================================


def render_sidebar() -> DaemonStatus:
    """Render the sidebar with global navigation."""
    st.sidebar.title("⚔️ Quacking VDD")

    # Connection settings
    with st.sidebar.expander("🔌 Connection", expanded=False):
        daemon_url = st.text_input(
            "Daemon URL",
            value=st.session_state.get("daemon_url", "ws://localhost:8765"),
            key="daemon_url_input",
        )

        if daemon_url != st.session_state.get("daemon_url"):
            st.session_state.daemon_url = daemon_url
            if "client" in st.session_state:
                st.session_state.client.disconnect()
                del st.session_state.client

    client = get_client()
    status = client.get_status()

    # Connection status
    if status.connected:
        st.sidebar.success("✓ Connected")
    else:
        st.sidebar.error("✗ Disconnected")
        st.sidebar.caption(status.error or "Check if daemon is running")
        if st.sidebar.button("🔄 Retry"):
            client.disconnect()
            if "client" in st.session_state:
                del st.session_state.client
            st.rerun()

    st.sidebar.divider()

    # Global navigation - always visible
    current_page = st.session_state.get("global_page", "All Projects")
    pages = ["All Projects", "Approvals", "All Escalations", "All Metrics", "Settings"]
    page_index = pages.index(current_page) if current_page in pages else 0

    page = st.sidebar.radio(
        "Navigation",
        pages,
        index=page_index,
        label_visibility="collapsed",
        key="global_nav",
    )

    # Update global_page from radio selection
    if page != st.session_state.get("global_page"):
        st.session_state.global_page = page
        # Clear project context when navigating via sidebar
        st.session_state.current_project = None
        st.session_state.project_detail_page = None

    # Show current project context if viewing one
    current_project = st.session_state.get("current_project")
    if current_project:
        st.sidebar.divider()
        st.sidebar.info(f"📁 Viewing: **{current_project}**")
        if st.sidebar.button("← Back to All Projects", use_container_width=True):
            st.session_state.current_project = None
            st.session_state.project_detail_page = None
            st.session_state.global_page = "All Projects"
            st.rerun()

    # Auto-refresh (enabled by default for live updates)
    st.sidebar.divider()
    auto_refresh = st.sidebar.checkbox("Auto-refresh", value=True)
    refresh_interval = st.sidebar.slider("Interval (sec)", 2, 30, 5, disabled=not auto_refresh)
    st.session_state.auto_refresh = auto_refresh
    st.session_state.refresh_interval = refresh_interval

    return status


# =============================================================================
# HOME PAGE - PROJECT LIST
# =============================================================================


def render_home() -> None:
    """Render the home page with project list and create option."""
    st.title("⚔️ Quacking Projects")

    # Create new project section
    col1, col2, col3 = st.columns([2, 1, 1])
    with col2:
        if st.button("📂 Load Project", use_container_width=True):
            st.session_state.show_load_project = True
    with col3:
        if st.button("➕ New Project", use_container_width=True, type="primary"):
            st.session_state.show_create_project = True

    # Show create project dialog
    if st.session_state.get("show_create_project"):
        render_create_project_dialog()
        return

    # Show load project dialog
    if st.session_state.get("show_load_project"):
        render_load_project_dialog()
        return

    st.divider()

    # Get active projects list
    client = get_client()
    projects = get_projects_list(archived=False)

    # Get recoverable projects
    recoverable = client.get_recoverable_projects()

    if not projects and not recoverable:
        st.info("No active projects. Click 'New Project' to create one.")
        return

    # Render active project cards
    if projects:
        st.subheader("Active Projects")
        for project in projects:
            render_project_card(project)

    # Render recoverable projects
    if recoverable:
        st.subheader("Recoverable Projects")
        st.caption("These projects have saved build plans and can be resumed.")
        for project in recoverable:
            render_recoverable_project_card(project)


def get_projects_list(archived: bool = False) -> list[dict[str, Any]]:
    """Get list of projects from daemon."""
    # TODO: Implement proper project listing in daemon with multi-project support
    # For now, check if there's an active project with actual work
    client = get_client()
    status = client.get_status()

    # Only return a project if there's actual work:
    # - Has defined steps (steps_total > 0), OR
    # - Is in an active work phase (building, reviewing, paused, complete)
    # "planning" or "failed" with 0 steps = empty/failed-early project, don't show
    active_phases = ["building", "reviewing", "paused", "complete"]
    has_work = status.steps_total > 0 or status.phase in active_phases

    if has_work:
        # Get project name from status (set during start) or fall back to config
        config = client.get_config()
        project_id = config.get("project_id", "default")
        project_name = status.project_name or project_id
        return [
            {
                "id": project_id,
                "name": project_name,
                "phase": status.phase,
                "progress": f"{status.steps_completed}/{status.steps_total}",
                "last_activity": "Just now",
                "archived": False,
            }
        ]
    return []


def render_project_card(project: dict[str, Any]) -> None:
    """Render a project card."""
    with st.container():
        col1, col2, col3, col4 = st.columns([3, 1, 1, 1])

        with col1:
            st.markdown(f"### {project['name']}")
            st.caption(f"ID: {project['id']}")

        with col2:
            phase_emoji = {
                "not_started": "⏸️",
                "planning": "📋",
                "building": "🔨",
                "reviewing": "🔍",
                "paused": "⏸️",
                "complete": "✅",
                "failed": "❌",
            }.get(project["phase"], "❓")
            st.metric("Phase", f"{phase_emoji} {project['phase']}")

        with col3:
            st.metric("Progress", project["progress"])

        with col4:
            if st.button("Open →", key=f"open_{project['id']}", use_container_width=True):
                st.session_state.current_project = project["id"]
                st.session_state.project_page = "Dashboard"
                st.rerun()

        st.divider()


def render_recoverable_project_card(project: dict[str, Any]) -> None:
    """Render a card for a recoverable project."""
    with st.container():
        col1, col2, col3, col4 = st.columns([3, 1, 1, 1])

        with col1:
            st.markdown(f"### 🔄 {project['project_id']}")
            if project.get("error"):
                st.caption(f"⚠️ {project['error'][:50]}...")
            else:
                st.caption("Build plan saved, can be resumed")

        with col2:
            phase = project.get("phase", "unknown")
            phase_emoji = {
                "planning": "📋",
                "building": "🔨",
                "reviewing": "🔍",
                "paused": "⏸️",
                "complete": "✅",
                "failed": "❌",
            }.get(phase, "❓")
            st.metric("Last Phase", f"{phase_emoji} {phase}")

        with col3:
            completed = project.get("steps_completed", 0)
            total = project.get("steps_total", 0)
            st.metric("Progress", f"{completed}/{total}")

        with col4:
            if st.button(
                "▶️ Resume", key=f"resume_{project['project_id']}", use_container_width=True
            ):
                client = get_client()
                success, error = client.resume_project(project["project_id"])
                if success:
                    st.success("Resuming project...")
                    st.session_state.current_project = project["project_id"]
                    st.session_state.project_page = "Dashboard"
                    time.sleep(1)
                    st.rerun()
                else:
                    st.error(f"Failed to resume: {error}")

        st.divider()


def render_create_project_dialog() -> None:
    """Render the create project dialog with spec writer."""
    st.subheader("📝 Create New Project")

    if st.button("← Cancel"):
        st.session_state.show_create_project = False
        st.session_state.new_project_name = ""
        if "project_folder_input" in st.session_state:
            del st.session_state.project_folder_input
        reset_spec_writer()
        st.rerun()

    st.divider()

    # Step 1: Project name and folder (required for both methods)
    st.markdown("### Step 1: Project Details")

    col1, col2 = st.columns(2)

    with col1:
        project_name = st.text_input(
            "Project Name *",
            value=st.session_state.get("new_project_name", ""),
            placeholder="my-awesome-project",
            help="Required. A unique name for your project (used for folder and tracking).",
            key="project_name_input",
        )
        # Store in session state
        if project_name != st.session_state.get("new_project_name"):
            st.session_state.new_project_name = project_name

    with col2:
        # Initialize the widget key in session state if not set (only on first run)
        if "project_folder_input" not in st.session_state:
            st.session_state.project_folder_input = str(Path.home() / "Projects")

        # Folder input with browse button
        st.markdown("Project Folder *")
        folder_col1, folder_col2 = st.columns([3, 1])

        with folder_col2:
            browse_clicked = st.button("📁 Browse", key="browse_folder", use_container_width=True)

        # Handle browse button click BEFORE rendering the text input
        if browse_clicked:
            current_folder = st.session_state.get("project_folder_input", "")
            selected = open_folder_dialog(
                initial_dir=current_folder if Path(current_folder).exists() else None
            )
            if selected:
                st.session_state.project_folder_input = selected
                st.rerun()

        with folder_col1:
            project_folder = st.text_input(
                "Project Folder",
                placeholder="/path/to/projects",
                help="The folder where the new project repository will be created.",
                key="project_folder_input",
                label_visibility="collapsed",
            )

    # Validate and show full path
    if project_name and project_folder:
        full_path = Path(project_folder) / project_name.lower().replace(" ", "-")
        if Path(project_folder).exists():
            if full_path.exists():
                st.warning(f"⚠️ Directory already exists: `{full_path}`")
            else:
                st.success(f"✓ Will create: `{full_path}`")
        else:
            st.error(f"❌ Parent folder does not exist: `{project_folder}`")
    elif not project_name:
        st.info("Enter a project name to continue")
    elif not project_folder:
        st.info("Enter a project folder to continue")

    # Only show spec creation options if name and folder are valid
    can_proceed = project_name.strip() and project_folder.strip() and Path(project_folder).exists()

    if can_proceed:
        st.divider()
        st.markdown("### Step 2: Specification")

        # Tabs for different creation methods
        tab1, tab2 = st.tabs(["💬 Describe Project", "📁 Load Spec File"])

        with tab1:
            render_conversational_spec_creator()

        with tab2:
            render_file_spec_loader()


def render_conversational_spec_creator() -> None:
    """Render conversational spec creation interface."""
    spec_writer = get_spec_writer()

    # Get project name from session state (already validated in parent)
    project_name = st.session_state.get("new_project_name", "")
    project_folder = st.session_state.get("project_folder_input", "")

    # Initialize conversation
    if "spec_conversation" not in st.session_state:
        st.session_state.spec_conversation = []

    # Auto-start spec writer with project name if not started
    if not spec_writer.state.project_name and project_name:
        spec_writer.start(project_name.strip())

    col_conv, col_preview = st.columns([1, 1])

    with col_conv:
        st.markdown("**Describe your project:**")

        # Conversation history
        for msg in st.session_state.spec_conversation:
            if msg["role"] == "user":
                st.chat_message("user").write(msg["content"])
            else:
                st.chat_message("assistant").write(msg["content"])

        # Input
        user_input = st.chat_input("Describe features, requirements, constraints...")
        if user_input:
            st.session_state.spec_conversation.append({"role": "user", "content": user_input})
            response = spec_writer.process_input(user_input)
            st.session_state.spec_conversation.append({"role": "assistant", "content": response})
            st.rerun()

        # Generate button
        if spec_writer.state.project_description:
            if st.button("📋 Generate Specification", type="primary"):
                spec_content = spec_writer.generate_spec()
                st.session_state.spec_preview = spec_content
                st.rerun()

    with col_preview:
        st.markdown("**Specification Preview:**")
        spec_content = st.session_state.get("spec_preview") or spec_writer.state.spec_draft

        if spec_content:
            with st.container(height=400):
                render_spec_markdown(spec_content)

            col1, col2 = st.columns(2)
            with col1:
                st.download_button(
                    "⬇️ Download",
                    data=spec_content,
                    file_name=f"{project_name.replace(' ', '_').lower()}_spec.md",
                    mime="text/markdown",
                    use_container_width=True,
                )
            with col2:
                if st.button("🚀 Create Project", type="primary", use_container_width=True):
                    start_project_with_spec(spec_content, project_name, project_folder)
        else:
            st.info("Describe your project, then click 'Generate Specification'")


def render_file_spec_loader() -> None:
    """Render file-based spec loader."""
    # Get project details from session state (already validated in parent)
    project_name = st.session_state.get("new_project_name", "")
    project_folder = st.session_state.get("project_folder_input", "")

    uploaded_file = st.file_uploader(
        "Choose a specification file",
        type=["md", "markdown", "txt"],
    )

    if uploaded_file:
        spec_content = uploaded_file.read().decode("utf-8")

        st.markdown("**Preview:**")
        with st.container(height=400):
            render_spec_markdown(spec_content)

        if st.button("🚀 Create Project", type="primary", use_container_width=True):
            start_project_with_spec(spec_content, project_name.strip(), project_folder)


def start_project_with_spec(spec_content: str, project_name: str, project_folder: str) -> None:
    """Start a new project with the given spec."""
    client = get_client()
    result = client.start(
        spec_content=spec_content,
        project_name=project_name,
        project_folder=project_folder,
    )

    if isinstance(result, tuple):
        success, error = result
    else:
        success, error = result, None

    if success:
        st.success("✓ Project created!")
        st.session_state.show_create_project = False
        st.session_state.current_project = project_name
        st.session_state.project_page = "Dashboard"
        # Clear the new project form state (delete widget keys so they reinitialize)
        st.session_state.new_project_name = ""
        if "project_folder_input" in st.session_state:
            del st.session_state.project_folder_input
        reset_spec_writer()
        time.sleep(1)
        st.rerun()
    else:
        st.error(f"Failed to create project: {error or 'Unknown error'}")


def render_load_project_dialog() -> None:
    """Render the load existing project dialog."""
    st.subheader("📂 Load Existing Project")

    if st.button("← Cancel"):
        st.session_state.show_load_project = False
        if "load_project_path" in st.session_state:
            del st.session_state.load_project_path
        st.rerun()

    st.divider()

    st.markdown("Load an existing Quacking project directory to continue working on it.")

    # Initialize the widget key in session state if not set
    if "load_project_path" not in st.session_state:
        st.session_state.load_project_path = ""

    # Folder input with browse button
    st.markdown("**Project Directory**")
    folder_col1, folder_col2 = st.columns([4, 1])

    with folder_col2:
        browse_clicked = st.button("📁 Browse", key="browse_load_folder", use_container_width=True)

    # Handle browse button click BEFORE rendering the text input
    if browse_clicked:
        current_folder = st.session_state.get("load_project_path", "")
        selected = open_folder_dialog(
            initial_dir=current_folder if current_folder and Path(current_folder).exists() else None
        )
        if selected:
            st.session_state.load_project_path = selected
            st.rerun()

    with folder_col1:
        project_path = st.text_input(
            "Project Path",
            placeholder="/path/to/existing/project",
            help="Path to an existing Quacking project directory (should contain a .quacking folder or build_plan.json).",
            key="load_project_path",
            label_visibility="collapsed",
        )

    # Validate and show project info
    if project_path:
        project_dir = Path(project_path)

        if not project_dir.exists():
            st.error(f"❌ Directory does not exist: `{project_path}`")
        elif not project_dir.is_dir():
            st.error(f"❌ Not a directory: `{project_path}`")
        else:
            # Check for Quacking project markers
            quacking_dir = project_dir / ".quacking"
            build_plan_path = project_dir / ".quacking" / "build_plan.json"
            spec_files = list(project_dir.glob("*.md")) + list(project_dir.glob("spec*.md"))

            has_quacking_dir = quacking_dir.exists()
            has_build_plan = build_plan_path.exists()
            has_spec = len(spec_files) > 0

            # Show project status
            st.markdown("**Project Status:**")

            if has_build_plan:
                st.success("✓ Build plan found - can resume from saved state")
                # Try to read build plan info
                try:
                    import json

                    with open(build_plan_path) as f:
                        plan_data = json.load(f)
                    project_id = plan_data.get("project_id", project_dir.name)
                    steps_total = len(plan_data.get("steps", []))
                    steps_completed = sum(
                        1 for s in plan_data.get("steps", []) if s.get("status") == "completed"
                    )
                    st.info(
                        f"📋 Project: **{project_id}** | Progress: {steps_completed}/{steps_total} steps"
                    )
                except Exception:
                    pass
            elif has_quacking_dir:
                st.warning("⚠️ Quacking directory found but no build plan - may need to re-plan")
            elif has_spec:
                st.info("📄 Spec file(s) found - can start fresh orchestration")
            else:
                st.warning(
                    "⚠️ No Quacking project markers found - this may not be a Quacking project"
                )

            # Load button
            st.divider()
            if st.button("📂 Load Project", type="primary", use_container_width=True):
                client = get_client()
                success, error = client.load_project(str(project_dir))

                if success:
                    st.success("✓ Project loaded!")
                    st.session_state.show_load_project = False
                    st.session_state.current_project = project_dir.name
                    st.session_state.project_page = "Dashboard"
                    if "load_project_path" in st.session_state:
                        del st.session_state.load_project_path
                    time.sleep(1)
                    st.rerun()
                else:
                    st.error(f"Failed to load project: {error or 'Unknown error'}")
    else:
        st.info("Enter or browse to a project directory")


# =============================================================================
# PROJECT DASHBOARD
# =============================================================================


def render_project_dashboard(status: DaemonStatus) -> None:
    """Render the project dashboard with summary panels."""
    project_id = st.session_state.get("current_project", "Project")
    is_archived = st.session_state.get("viewing_archived", False)

    # Header
    col1, col2, col3 = st.columns([3, 1, 0.5])
    with col1:
        st.title(f"📁 {project_id}")
    with col2:
        if is_archived:
            st.warning("📦 Archived")
        elif status.error:
            st.error(f"❌ Error: {status.error}")
        else:
            phase_badge = {
                "not_started": "⏸️ Not Started",
                "planning": "📋 Planning",
                "building": "🔨 Building",
                "reviewing": "🔍 Reviewing",
                "paused": "⏸️ Paused",
                "complete": "✅ Complete",
                "failed": "❌ Failed",
            }.get(status.phase, status.phase)
            st.info(phase_badge)
    with col3:
        if st.button("🔄 Refresh", use_container_width=True):
            st.rerun()

    # Project folder and GitHub link
    if status.project_folder or status.github_url:
        info_parts = []
        if status.project_folder:
            info_parts.append(f"📂 `{status.project_folder}`")
        if status.github_url:
            info_parts.append(f"[🔗 GitHub]({status.github_url})")
        st.caption(" | ".join(info_parts))

    # Progress bar
    if status.steps_total > 0:
        progress = status.steps_completed / status.steps_total
        st.progress(progress, text=f"Progress: {status.steps_completed}/{status.steps_total} steps")
    else:
        st.progress(0, text="No steps defined yet")

    st.divider()

    # Summary panels - 2x2 grid
    col1, col2 = st.columns(2)

    with col1:
        # Escalations panel
        render_escalations_summary(status, is_archived)

        # Work Tree panel
        render_work_tree_summary(status)

    with col2:
        # Agent Activity panel
        render_agent_activity_summary(status)

        # Metrics panel
        render_metrics_summary(status)

    # Control buttons (only if not archived)
    if not is_archived:
        st.divider()
        render_project_controls(status)


def render_escalations_summary(status: DaemonStatus, is_archived: bool) -> None:
    """Render escalations and approvals summary panel."""
    with st.container():
        col1, col2 = st.columns([3, 1])
        with col1:
            st.subheader("⚠️ Attention Required")
        with col2:
            if st.button("View All →", key="view_escalations"):
                st.session_state.project_detail_page = "escalations"
                st.rerun()

        client = get_client()
        escalations = client.get_escalations()
        pending_approvals = client.get_pending_approvals()

        total_pending = len(escalations) + len(pending_approvals)

        if total_pending == 0:
            st.success("No pending items")
        else:
            # Show pending approvals first (they block progress)
            if pending_approvals and not is_archived:
                st.warning(f"🎫 {len(pending_approvals)} approval(s) waiting")
                for i, req in enumerate(pending_approvals[:2]):
                    request_id = req.get("id", "unknown")
                    agent_type = req.get("agent_type", "unknown")
                    token_est = req.get("token_estimate", {})
                    est_tokens = token_est.get("total_input", token_est.get("input_tokens", 0))
                    est_cost = token_est.get("estimated_cost", 0)

                    with st.expander(
                        f"🎫 {agent_type} - {est_tokens:,} tokens (~${est_cost:.3f})",
                        expanded=(i == 0),
                    ):
                        col1, col2 = st.columns([2, 1])
                        with col1:
                            st.caption(f"ID: {request_id[:12]}...")
                            if req.get("step_id"):
                                st.caption(f"Step: {req.get('step_id')}")
                        with col2:
                            if st.button(
                                "✓ Approve",
                                key=f"dash_appr_{request_id}",
                                type="primary",
                                use_container_width=True,
                            ):
                                if client.approve_request(request_id):
                                    st.success("Approved!")
                                    time.sleep(0.3)
                                    st.rerun()
                            if st.button(
                                "✗ Reject", key=f"dash_rej_{request_id}", use_container_width=True
                            ):
                                if client.reject_request(request_id):
                                    st.info("Rejected")
                                    time.sleep(0.3)
                                    st.rerun()

                if len(pending_approvals) > 2:
                    st.caption(f"+ {len(pending_approvals) - 2} more approvals")

            # Show escalations
            if escalations:
                if pending_approvals:
                    st.divider()
                st.warning(f"❓ {len(escalations)} escalation(s) pending")

                for i, esc in enumerate(escalations[:2]):
                    urgency_icon = {"high": "🔴", "medium": "🟡", "low": "⚪"}.get(
                        esc.urgency, "⚪"
                    )
                    question_display = (
                        f"{esc.question[:50]}..." if len(esc.question) > 50 else esc.question
                    )

                    with st.expander(
                        f"{urgency_icon} {question_display}",
                        expanded=(i == 0 and not pending_approvals),
                    ):
                        st.markdown(f"**{esc.question}**")

                        if esc.context:
                            st.caption(
                                esc.context[:150] + "..." if len(esc.context) > 150 else esc.context
                            )

                        if not is_archived and esc.options:
                            cols = st.columns(len(esc.options[:4]))
                            for j, opt in enumerate(esc.options[:4]):
                                with cols[j]:
                                    label = opt.get("label", f"Option {j + 1}")
                                    if st.button(
                                        label,
                                        key=f"dash_esc_{esc.id}_opt_{j}",
                                        use_container_width=True,
                                    ):
                                        if client.resolve_escalation(esc.id, opt.get("id", str(j))):
                                            st.success("Resolved!")
                                            time.sleep(0.5)
                                            st.rerun()

                if len(escalations) > 2:
                    st.caption(f"+ {len(escalations) - 2} more escalations")

        st.markdown("---")


def render_work_tree_summary(status: DaemonStatus) -> None:
    """Render work tree summary panel."""
    with st.container():
        col1, col2 = st.columns([3, 1])
        with col1:
            st.subheader("🌳 Work Tree")
        with col2:
            if st.button("View All →", key="view_worktree"):
                st.session_state.project_detail_page = "worktree"
                st.rerun()

        client = get_client()
        steps = client.get_progress()

        # Get approval counts by step
        all_approvals = client.get_pending_approvals()
        approval_counts: dict[str, int] = {}
        for appr in all_approvals:
            sid = appr.get("step_id")
            if sid:
                approval_counts[sid] = approval_counts.get(sid, 0) + 1

        if not steps:
            # Show phase-appropriate message
            if status.phase == "planning":
                st.info("⏳ Planning in progress - steps will appear after the plan is created")
            elif status.phase == "not_started":
                # Check if project has spec but no build plan
                project_info = client.get_project_info()
                if project_info.get("has_spec") and not project_info.get("has_build_plan"):
                    st.warning(
                        "📋 Specification found but no build plan. Start planning to continue."
                    )
                    if st.button(
                        "🚀 Start Planning",
                        type="primary",
                        use_container_width=True,
                        key="start_planning_btn",
                    ):
                        success, error = client.start_planning()
                        if success:
                            st.success("Planning started!")
                            time.sleep(1)
                            st.rerun()
                        else:
                            st.error(f"Failed to start planning: {error}")
                else:
                    st.info("Upload a specification to start")
            else:
                st.info("No steps defined yet")
        else:
            # Prioritize showing in-progress steps first
            in_progress = [s for s in steps if s.status == "in_progress"]
            other_steps = [s for s in steps if s.status != "in_progress"]

            # Show in-progress steps with detail
            for step in in_progress[:2]:
                icon = "🔨"
                appr_count = approval_counts.get(step.step_id, 0)
                appr_badge = f" 🎫{appr_count}" if appr_count else ""
                with st.expander(
                    f"{icon} **{step.step_id}**: {step.description[:40]}...{appr_badge}",
                    expanded=True,
                ):
                    component = getattr(step, "component", None)
                    current_activity = getattr(step, "current_activity", None)
                    sub_tasks = getattr(step, "sub_tasks", [])
                    started_at = getattr(step, "started_at", None)

                    if component:
                        st.caption(f"📦 Component: {component}")
                    if current_activity:
                        st.info(f"💭 {current_activity}")
                    if sub_tasks:
                        st.markdown("**Sub-tasks:**")
                        for task in sub_tasks[:5]:
                            task_status = task.get("status", "pending")
                            task_icon = {"done": "✅", "in_progress": "🔄", "pending": "⬜"}.get(
                                task_status, "⬜"
                            )
                            st.markdown(f"  {task_icon} {task.get('description', 'Task')}")
                    if started_at:
                        st.caption(f"⏱️ Started: {started_at[:19]}")

            # Show summary of other steps
            for step in other_steps[:3]:
                icon = {
                    "pending": "⏳",
                    "committed": "💾",
                    "ci_passed": "✅",
                    "ci_failed": "❌",
                    "reviewed": "✅",
                    "blocked": "🚫",
                    "completed": "✅",
                    "failed": "❌",
                }.get(step.status, "❓")
                st.markdown(f"{icon} **{step.step_id}**: {step.description[:30]}...")

            remaining = len(steps) - len(in_progress[:2]) - len(other_steps[:3])
            if remaining > 0:
                st.caption(f"+ {remaining} more steps")

        st.markdown("---")


def render_agent_activity_summary(status: DaemonStatus) -> None:
    """Render agent activity summary panel."""
    with st.container():
        st.subheader("🤖 Agent Activity")

        client = get_client()
        metrics = client.get_metrics()

        # Determine active agent based on phase
        active_agent = None
        if status.phase == "planning":
            active_agent = "planning"
        elif status.phase == "building":
            active_agent = "builder"
        elif status.phase == "reviewing":
            active_agent = "reviewer"

        # Agent data from metrics
        agents: list[dict[str, str | None]] = [
            {
                "name": "Builder",
                "icon": "🔨",
                "key": "builder",
                "task": status.current_step if active_agent == "builder" else None,
            },
            {
                "name": "Code Reviewer",
                "icon": "⚔️",
                "key": "code_reviewer",
                "task": "Reviewing code" if active_agent == "reviewer" else None,
            },
            {
                "name": "Spec Reviewer",
                "icon": "📋",
                "key": "spec_reviewer",
                "task": None,
            },
            {
                "name": "Spec Manager",
                "icon": "📝",
                "key": "spec_manager",
                "task": None,
            },
        ]

        for agent in agents:
            agent_key = agent["key"]
            assert agent_key is not None
            agent_metrics = metrics.by_agent.get(agent_key, {})
            is_active = agent["task"] is not None

            if is_active:
                st.markdown(
                    f"""
                <div class="agent-active">
                    {agent["icon"]} <strong>{agent["name"]}</strong><br/>
                    <small>Working on: {agent["task"]}</small>
                </div>
                """,
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f"""
                <div class="agent-idle">
                    {agent["icon"]} <strong>{agent["name"]}</strong>: Idle
                </div>
                """,
                    unsafe_allow_html=True,
                )

        # Totals section
        total_in = metrics.total_input_tokens
        total_out = metrics.total_output_tokens
        total_cost = metrics.total_cost

        st.markdown(
            f"""
        <div class="agent-totals">
            <div style="display: flex; justify-content: space-between;">
                <div>
                    <span class="metric-label">Tokens In</span><br/>
                    <span class="metric-value">{total_in:,}</span>
                </div>
                <div>
                    <span class="metric-label">Tokens Out</span><br/>
                    <span class="metric-value">{total_out:,}</span>
                </div>
                <div>
                    <span class="metric-label">Cost</span><br/>
                    <span class="metric-value">${total_cost:.2f}</span>
                </div>
            </div>
        </div>
        """,
            unsafe_allow_html=True,
        )

        # Recent activity timeline
        st.markdown("**Recent Activity:**")
        timeline_data = client.get_activity_timeline(limit=5)
        entries = timeline_data.get("entries", [])

        if entries:
            for entry in entries:
                agent = entry.get("agent_type", "?").upper()
                direction = entry.get("direction", "?")
                timestamp = entry.get("timestamp", "")
                step_id = entry.get("step_id", "")
                phase = entry.get("phase", "")
                tokens = entry.get("tokens")

                # Format time as just HH:MM:SS
                time_str = timestamp[11:19] if len(timestamp) > 19 else timestamp

                # Direction icon
                dir_icon = "➡️" if "PROMPT" in direction else "⬅️"

                # Build info parts
                info = f"{dir_icon} {time_str} {agent}"
                if phase:
                    info += f" [{phase}]"
                if step_id:
                    info += f" - {step_id}"
                if tokens:
                    info += f" ({tokens:,} tok)"

                st.caption(info)
        else:
            st.caption("No activity yet")

        st.markdown("---")


def render_metrics_summary(status: DaemonStatus) -> None:
    """Render metrics summary panel."""
    with st.container():
        col1, col2 = st.columns([3, 1])
        with col1:
            st.subheader("📊 Metrics")
        with col2:
            if st.button("Details →", key="view_metrics"):
                st.session_state.project_detail_page = "metrics"
                st.rerun()

        client = get_client()
        metrics = client.get_metrics()

        col1, col2, col3 = st.columns(3)
        with col1:
            total_tokens = metrics.total_input_tokens + metrics.total_output_tokens
            st.metric("Tokens", f"{total_tokens:,}")
        with col2:
            st.metric("Cost", f"${metrics.total_cost:.2f}")
        with col3:
            if status.steps_completed > 0:
                avg = metrics.total_cost / status.steps_completed
                st.metric("Avg/Step", f"${avg:.2f}")
            else:
                st.metric("Avg/Step", "$0.00")

        st.markdown("---")


def render_project_controls(status: DaemonStatus) -> None:
    """Render project control buttons."""
    col1, col2, col3, col4 = st.columns(4)
    client = get_client()

    with col1:
        if status.phase in ["building", "reviewing"]:
            if st.button("⏸️ Pause", use_container_width=True):
                client.pause()
                st.rerun()
        elif status.phase == "paused":
            if st.button("▶️ Resume", use_container_width=True):
                client.resume()
                st.rerun()

    with col2:
        pass  # Reserved

    with col3:
        pass  # Reserved

    with col4:
        if st.button("🔄 Refresh", use_container_width=True):
            st.rerun()


# =============================================================================
# FULL PAGE VIEWS
# =============================================================================


def render_step_transcript(client: "QuackingDaemonClient", step_id: str) -> None:
    """Render the prompt/response transcript for a step, grouped by invocation."""
    invocations_data = client.get_step_invocations(step_id)
    invocations = invocations_data.get("invocations", [])
    total = invocations_data.get("total", 0)

    st.markdown("### 💬 Invocations")

    if not invocations:
        st.caption("No invocations for this step yet.")
        return

    st.caption(f"{total} invocation(s)")

    for i, inv in enumerate(invocations):
        agent_type = inv.get("agent_type", "unknown").upper()
        phase = inv.get("phase", "")
        started_at = inv.get("started_at", "")[:19]
        duration = inv.get("duration_seconds")
        total_tokens = inv.get("total_tokens", 0)
        prompt = inv.get("prompt", {})
        response = inv.get("response")

        # Format duration
        duration_str = ""
        if duration:
            if duration >= 60:
                mins = int(duration // 60)
                secs = int(duration % 60)
                duration_str = f" ({mins}m {secs}s)"
            else:
                duration_str = f" ({duration:.1f}s)"

        # Format tokens
        tokens_str = f" [{total_tokens:,} tokens]" if total_tokens else ""

        # Phase badge
        phase_str = f" [{phase}]" if phase else ""

        # Invocation header
        header = f"🔄 {agent_type}{phase_str} - {started_at}{duration_str}{tokens_str}"

        with st.expander(header, expanded=False):
            # Prompt section
            st.markdown("**➡️ Prompt:**")
            prompt_content = prompt.get("content", "")
            prompt_tokens = prompt.get("tokens")
            system_prompt = prompt.get("system_prompt")

            if prompt_tokens:
                st.caption(f"Input: {prompt_tokens:,} tokens")

            # Show system prompt if present (collapsed by default)
            if system_prompt:
                with st.expander("System Prompt", expanded=False):
                    truncated = system_prompt[:2000] + ("..." if len(system_prompt) > 2000 else "")
                    st.code(truncated, language=None)

            # Show prompt content
            if len(prompt_content) > 3000:
                st.code(prompt_content[:3000] + "\n\n... (truncated)", language="markdown")
            else:
                st.code(prompt_content, language="markdown")

            st.divider()

            # Response section
            if response:
                st.markdown("**⬅️ Response:**")
                response_content = response.get("content", "")
                response_tokens = response.get("tokens")

                if response_tokens:
                    st.caption(f"Output: {response_tokens:,} tokens")

                if len(response_content) > 3000:
                    st.code(response_content[:3000] + "\n\n... (truncated)", language="markdown")
                else:
                    st.code(response_content, language="markdown")
            else:
                st.caption("⏳ Awaiting response...")


def render_work_tree_full(status: DaemonStatus) -> None:
    """Render full work tree page for current project."""
    project_name = st.session_state.get("current_project", "Project")

    col1, col2 = st.columns([1, 4])
    with col1:
        if st.button("← Back", key="worktree_back"):
            st.session_state.project_detail_page = None
            st.rerun()
    with col2:
        st.title(f"🌳 Work Tree - {project_name}")

    client = get_client()
    steps = client.get_progress()

    # Get all pending approvals and index by step_id
    all_approvals = client.get_pending_approvals()
    approvals_by_step: dict[str, list[dict[str, Any]]] = {}
    for appr in all_approvals:
        sid = appr.get("step_id")
        if sid:
            if sid not in approvals_by_step:
                approvals_by_step[sid] = []
            approvals_by_step[sid].append(appr)

    if not steps:
        if status.phase == "planning":
            st.info("⏳ **Planning in progress**")
            st.markdown("""
            The Planning Agent is analyzing your specification and creating a build plan.
            Once complete, the steps will appear here showing:
            - Each implementation step
            - Dependencies between steps
            - Build and review status
            """)
        elif status.phase == "not_started":
            st.info("No project started yet. Upload a specification to begin.")
        else:
            st.info("No build steps defined yet.")
        return

    # Show summary stats
    total = len(steps)
    completed = sum(1 for s in steps if s.status in ["completed", "ci_passed", "reviewed"])
    in_progress = sum(1 for s in steps if s.status == "in_progress")
    pending = sum(1 for s in steps if s.status == "pending")
    blocked = sum(1 for s in steps if s.status == "blocked")

    col1, col2, col3, col4, col5 = st.columns(5)
    with col1:
        st.metric("Total Steps", total)
    with col2:
        st.metric("Completed", completed)
    with col3:
        st.metric("In Progress", in_progress)
    with col4:
        st.metric("Pending", pending)
    with col5:
        if blocked > 0:
            st.metric("Blocked", blocked)

    st.divider()

    # Group steps by component
    components: dict[str, list[Any]] = {}
    for step in steps:
        comp = getattr(step, "component", None) or "Other"
        if comp not in components:
            components[comp] = []
        components[comp].append(step)

    for comp_name, comp_steps in components.items():
        st.markdown(f"### 📦 {comp_name}")

        for step in comp_steps:
            icon = {
                "pending": "⏳",
                "in_progress": "🔨",
                "committed": "💾",
                "ci_passed": "✅",
                "ci_failed": "❌",
                "reviewed": "✅",
                "blocked": "🚫",
                "completed": "✅",
                "failed": "❌",
            }.get(step.status, "❓")

            is_active = step.status == "in_progress"
            current_activity = getattr(step, "current_activity", None)
            sub_tasks = getattr(step, "sub_tasks", [])
            dependencies = getattr(step, "dependencies", [])
            retry_count = getattr(step, "retry_count", 0)
            estimated_loc = getattr(step, "estimated_loc", 0)
            testing_requirements = getattr(step, "testing_requirements", [])
            files_changed = getattr(step, "files_changed", [])

            # Get approvals for this step
            step_approvals = approvals_by_step.get(step.step_id, [])
            approval_badge = f" 🎫{len(step_approvals)}" if step_approvals else ""

            with st.expander(
                f"{icon} {step.step_id}: {step.description}{approval_badge}", expanded=is_active
            ):
                # Current activity banner for in-progress steps
                if is_active and current_activity:
                    st.info(f"💭 **Current Activity:** {current_activity}")

                # Sub-tasks for in-progress steps
                if is_active and sub_tasks:
                    st.markdown("**Sub-tasks:**")

                    # Fetch all invocations for this step to distribute across sub-tasks
                    step_invocations = client.get_step_invocations(step.step_id)
                    all_invocations = step_invocations.get("invocations", [])

                    # Group invocations by phase
                    invocations_by_phase: dict[str, list[dict[str, Any]]] = {}
                    for inv in all_invocations:
                        phase = inv.get("phase") or "unknown"
                        if phase not in invocations_by_phase:
                            invocations_by_phase[phase] = []
                        invocations_by_phase[phase].append(inv)

                    # Group approvals by phase too
                    approvals_by_phase: dict[str, list[dict[str, Any]]] = {}
                    for appr in step_approvals:
                        phase = appr.get("phase") or "unknown"
                        if phase not in approvals_by_phase:
                            approvals_by_phase[phase] = []
                        approvals_by_phase[phase].append(appr)

                    # Map sub-task descriptions to phases
                    phase_mapping = {
                        "Analyze step requirements": ["analyze"],
                        "Implement code changes": ["execute", "build"],
                        "Create/update tests": ["test", "tests"],
                        "Commit changes": ["commit"],
                    }

                    for task_idx, task in enumerate(sub_tasks):
                        task_status = task.get("status", "pending")
                        task_icon = {"done": "✅", "in_progress": "🔄", "pending": "⬜"}.get(
                            task_status, "⬜"
                        )
                        task_desc = task.get("description", "Task")
                        task_phase = task.get("phase")  # Might have explicit phase

                        # Find invocations and approvals for this sub-task
                        task_invocations: list[dict[str, Any]] = []
                        task_approvals: list[dict[str, Any]] = []
                        matched_phases: list[str] = []

                        if task_phase:
                            matched_phases = [task_phase]
                        else:
                            # Try to match by description
                            for desc_pattern, phases in phase_mapping.items():
                                if desc_pattern.lower() in task_desc.lower():
                                    matched_phases = phases
                                    break

                            # For dynamic sub-tasks (from planner), match by "execute" or "build"
                            if not matched_phases and task_idx > 0:
                                matched_phases = ["execute", "build", "plan_subtasks"]

                        # Collect matching invocations and approvals
                        for p in matched_phases:
                            task_invocations.extend(invocations_by_phase.get(p, []))
                            task_approvals.extend(approvals_by_phase.get(p, []))

                        # For approvals without a phase, add them to "unknown" phase
                        # which only shows under the first in-progress task (index 0)
                        if task_status == "in_progress" and task_idx == 0:
                            for appr in approvals_by_phase.get("unknown", []):
                                if appr not in task_approvals:
                                    task_approvals.append(appr)

                        invocation_count = len(task_invocations)
                        approval_count = len(task_approvals)
                        inv_badge = f" 💬{invocation_count}" if invocation_count > 0 else ""
                        appr_badge = f" 🎫{approval_count}" if approval_count > 0 else ""

                        with st.expander(
                            f"{task_icon} {task_desc}{appr_badge}{inv_badge}",
                            expanded=(task_status == "in_progress"),
                        ):
                            # Show approvals first (they block progress)
                            if task_approvals:
                                st.markdown("**🎫 Pending Approvals:**")
                                for appr in task_approvals:
                                    request_id = appr.get("id", "unknown")
                                    agent_type = appr.get("agent_type", "unknown")
                                    token_est = appr.get("token_estimate", {})
                                    est_tokens = token_est.get("total_input", 0)
                                    est_cost = token_est.get("estimated_cost", 0)

                                    col_info, col_approve, col_reject = st.columns([3, 1, 1])
                                    with col_info:
                                        st.markdown(
                                            f"**{agent_type}** - {est_tokens:,} tokens (~${est_cost:.3f})"
                                        )
                                    with col_approve:
                                        if st.button(
                                            "✓",
                                            key=f"st_appr_{step.step_id}_{task_idx}_{request_id}",
                                            type="primary",
                                            use_container_width=True,
                                            help="Approve",
                                        ):
                                            if client.approve_request(request_id):
                                                st.success("Approved!")
                                                time.sleep(0.3)
                                                st.rerun()
                                    with col_reject:
                                        if st.button(
                                            "✗",
                                            key=f"st_rej_{step.step_id}_{task_idx}_{request_id}",
                                            use_container_width=True,
                                            help="Reject",
                                        ):
                                            if client.reject_request(request_id):
                                                st.info("Rejected")
                                                time.sleep(0.3)
                                                st.rerun()
                                st.divider()

                            # Show invocations
                            if task_invocations:
                                st.markdown("**💬 Invocations:**")
                                for inv in task_invocations:
                                    agent = inv.get("agent_type", "?").upper()
                                    duration = inv.get("duration_seconds")
                                    total_tokens = inv.get("total_tokens", 0)
                                    started = inv.get("started_at", "")[:19]

                                    # Format duration
                                    dur_str = ""
                                    if duration:
                                        if duration >= 60:
                                            dur_str = (
                                                f" ({int(duration // 60)}m {int(duration % 60)}s)"
                                            )
                                        else:
                                            dur_str = f" ({duration:.1f}s)"

                                    tok_str = f" [{total_tokens:,} tok]" if total_tokens else ""
                                    st.caption(f"🔄 {agent} - {started}{dur_str}{tok_str}")

                                    # Show prompt/response in nested expander
                                    prompt = inv.get("prompt", {})
                                    response = inv.get("response")

                                    if prompt.get("content"):
                                        with st.expander("➡️ Prompt", expanded=False):
                                            content = prompt.get("content", "")
                                            if len(content) > 2000:
                                                st.code(content[:2000] + "\n...(truncated)")
                                            else:
                                                st.code(content)

                                    if response and response.get("content"):
                                        with st.expander("⬅️ Response", expanded=False):
                                            content = response.get("content", "")
                                            if len(content) > 2000:
                                                st.code(content[:2000] + "\n...(truncated)")
                                            else:
                                                st.code(content)
                            elif not task_approvals:
                                st.caption("No activity yet")

                    st.divider()

                # Step details
                col1, col2, col3 = st.columns(3)
                with col1:
                    st.markdown(f"**Status:** {step.status}")
                    commit_hash = getattr(step, "commit_hash", None)
                    if commit_hash:
                        st.markdown(f"**Commit:** `{commit_hash[:8]}`")
                    if retry_count > 0:
                        st.warning(f"Retries: {retry_count}")

                with col2:
                    started_at = getattr(step, "started_at", None)
                    completed_at = getattr(step, "completed_at", None)
                    if started_at:
                        st.markdown(f"**Started:** {started_at[:19]}")

                        # Calculate elapsed time for active or completed steps
                        try:
                            from datetime import datetime

                            start_dt = datetime.fromisoformat(started_at[:19])
                            if completed_at:
                                end_dt = datetime.fromisoformat(completed_at[:19])
                                st.markdown(f"**Completed:** {completed_at[:19]}")
                                elapsed = end_dt - start_dt
                            else:
                                elapsed = datetime.now() - start_dt

                            # Format elapsed time
                            total_secs = int(elapsed.total_seconds())
                            if total_secs >= 3600:
                                hours = total_secs // 3600
                                mins = (total_secs % 3600) // 60
                                elapsed_str = f"{hours}h {mins}m"
                            elif total_secs >= 60:
                                mins = total_secs // 60
                                secs = total_secs % 60
                                elapsed_str = f"{mins}m {secs}s"
                            else:
                                elapsed_str = f"{total_secs}s"

                            if is_active:
                                st.markdown(f"**⏱️ Elapsed:** {elapsed_str}")
                            elif completed_at:
                                st.caption(f"Duration: {elapsed_str}")
                        except Exception:
                            pass

                    if estimated_loc > 0:
                        st.caption(f"Est. LOC: ~{estimated_loc}")

                with col3:
                    if dependencies:
                        st.markdown("**Dependencies:**")
                        for dep in dependencies:
                            # Find dep status
                            dep_step = next((s for s in steps if s.step_id == dep), None)
                            dep_status = dep_step.status if dep_step else "unknown"
                            dep_icon = (
                                "✅"
                                if dep_status in ["completed", "ci_passed", "reviewed"]
                                else "⏳"
                            )
                            st.caption(f"  {dep_icon} {dep}")

                # Testing requirements
                if testing_requirements:
                    st.markdown("**Testing Requirements:**")
                    for req in testing_requirements:
                        st.caption(f"  • {req}")

                # Files changed
                if step.files_changed:
                    with st.expander("Files Changed", expanded=False):
                        for f in step.files_changed[:10]:
                            st.code(f, language=None)
                        if len(step.files_changed) > 10:
                            st.caption(f"+ {len(step.files_changed) - 10} more files")

                # Pending approvals for this step (only show when no sub-tasks visible)
                # Active steps with sub-tasks show approvals per sub-task above
                if step_approvals and not (is_active and sub_tasks):
                    st.divider()
                    st.markdown("### 🎫 Pending Approvals")
                    for appr in step_approvals:
                        request_id = appr.get("id", "unknown")
                        agent_type = appr.get("agent_type", "unknown")
                        token_est = appr.get("token_estimate", {})
                        est_tokens = token_est.get("total_input", 0)
                        est_cost = token_est.get("estimated_cost", 0)

                        col_info, col_approve, col_reject = st.columns([3, 1, 1])
                        with col_info:
                            st.markdown(
                                f"**{agent_type}** - {est_tokens:,} tokens (~${est_cost:.3f})"
                            )
                            st.caption(f"ID: {request_id[:12]}...")
                        with col_approve:
                            if st.button(
                                "✓ Approve",
                                key=f"wt_appr_{step.step_id}_{request_id}",
                                type="primary",
                                use_container_width=True,
                            ):
                                if client.approve_request(request_id):
                                    st.success("Approved!")
                                    time.sleep(0.3)
                                    st.rerun()
                        with col_reject:
                            if st.button(
                                "✗ Reject",
                                key=f"wt_rej_{step.step_id}_{request_id}",
                                use_container_width=True,
                            ):
                                if client.reject_request(request_id):
                                    st.info("Rejected")
                                    time.sleep(0.3)
                                    st.rerun()

                # Transcript viewer (only show for completed steps without sub-tasks)
                # Active steps show invocations per sub-task above
                if not (is_active and sub_tasks):
                    st.divider()
                    render_step_transcript(client, step.step_id)

        st.divider()


def render_escalations_full(status: DaemonStatus) -> None:
    """Render full escalations and approvals page for current project."""
    is_archived = st.session_state.get("viewing_archived", False)
    project_name = st.session_state.get("current_project", "Project")

    col1, col2 = st.columns([1, 4])
    with col1:
        if st.button("← Back"):
            st.session_state.project_detail_page = None
            st.rerun()
    with col2:
        st.title(f"⚠️ Attention Required - {project_name}")

    client = get_client()
    escalations = client.get_escalations()
    pending_approvals = client.get_pending_approvals()

    # Use tabs to organize
    tab_approvals, tab_escalations = st.tabs(
        [f"🎫 Approvals ({len(pending_approvals)})", f"❓ Escalations ({len(escalations)})"]
    )

    with tab_approvals:
        if not pending_approvals:
            st.success("No pending approval requests")
        else:
            st.warning(f"{len(pending_approvals)} request(s) waiting for approval")

            for req in pending_approvals:
                request_id = req.get("id", "unknown")
                agent_type = req.get("agent_type", "unknown")
                token_est = req.get("token_estimate", {})
                est_tokens = token_est.get("total_input", token_est.get("input_tokens", 0))
                est_output = token_est.get("estimated_output_tokens", 0)
                est_cost = token_est.get("estimated_cost", 0)
                created_at = req.get("created_at", "")[:19] if req.get("created_at") else ""

                with st.container():
                    st.markdown(f"### 🎫 {agent_type}")

                    col1, col2, col3, col4 = st.columns([2, 1, 1, 2])
                    with col1:
                        st.markdown(f"**Request ID:** `{request_id}`")
                        if created_at:
                            st.caption(f"Created: {created_at}")
                        if req.get("step_id"):
                            st.caption(f"Step: {req.get('step_id')}")
                    with col2:
                        st.metric("Est. Tokens", f"{est_tokens:,}")
                        st.caption(f"+ {est_output:,} max out")
                    with col3:
                        st.metric("Est. Cost", f"${est_cost:.3f}")
                        st.caption(f"Messages: {req.get('messages_count', 0)}")
                    with col4:
                        if not is_archived:
                            col_a, col_r = st.columns(2)
                            with col_a:
                                if st.button(
                                    "✓ Approve",
                                    key=f"full_appr_{request_id}",
                                    type="primary",
                                    use_container_width=True,
                                ):
                                    if client.approve_request(request_id):
                                        st.success("Approved!")
                                        time.sleep(0.3)
                                        st.rerun()
                                    else:
                                        st.error("Failed")
                            with col_r:
                                if st.button(
                                    "✗ Reject",
                                    key=f"full_rej_{request_id}",
                                    use_container_width=True,
                                ):
                                    if client.reject_request(request_id, "Rejected via GUI"):
                                        st.info("Rejected")
                                        time.sleep(0.3)
                                        st.rerun()
                                    else:
                                        st.error("Failed")

                    # Show message preview if available
                    if req.get("user_message_preview"):
                        with st.expander("Message Preview"):
                            st.text(req.get("user_message_preview", ""))

                    st.divider()

    with tab_escalations:
        if not escalations:
            st.success("No pending escalations!")
        else:
            for esc in escalations:
                urgency_color = {"high": "red", "medium": "orange", "low": "gray"}.get(
                    esc.urgency, "gray"
                )

                with st.container():
                    st.markdown(f"### {esc.id}")
                    st.markdown(f"**Question:** {esc.question}")

                    col1, col2, col3 = st.columns(3)
                    with col1:
                        st.markdown(f"**Type:** {esc.type}")
                    with col2:
                        st.markdown(f"**Urgency:** :{urgency_color}[{esc.urgency.upper()}]")
                    with col3:
                        st.markdown(f"**Step:** {esc.step_id}")

                    if esc.context:
                        with st.expander("Context"):
                            st.text(esc.context)

                    if not is_archived:
                        st.markdown("**Options:**")
                        for i, opt in enumerate(esc.options):
                            col1, col2 = st.columns([3, 1])
                            with col1:
                                st.markdown(f"**{opt.get('label', f'Option {i}')}**")
                            with col2:
                                if st.button("Select", key=f"esc_{esc.id}_opt_{i}"):
                                    rationale = st.text_input(
                                        "Rationale (optional)", key=f"rationale_{esc.id}"
                                    )
                                    if client.resolve_escalation(
                                        esc.id, opt.get("id", str(i)), rationale or None
                                    ):
                                        st.success(f"Resolved {esc.id}")
                                        st.rerun()

                    st.divider()


def render_metrics_full(status: DaemonStatus) -> None:
    """Render full metrics page for current project."""
    project_name = st.session_state.get("current_project", "Project")

    col1, col2 = st.columns([1, 4])
    with col1:
        if st.button("← Back", key="metrics_back"):
            st.session_state.project_detail_page = None
            st.rerun()
    with col2:
        st.title(f"📊 Metrics - {project_name}")

    client = get_client()
    metrics = client.get_metrics()

    # Summary
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Total Tokens", f"{metrics.total_input_tokens + metrics.total_output_tokens:,}")
        st.caption(f"In: {metrics.total_input_tokens:,} | Out: {metrics.total_output_tokens:,}")
    with col2:
        st.metric("Estimated Cost", f"${metrics.total_cost:.2f}")
    with col3:
        if status.steps_completed > 0:
            avg = metrics.total_cost / status.steps_completed
            st.metric("Cost per Step", f"${avg:.2f}")
        else:
            st.metric("Cost per Step", "$0.00")

    st.divider()

    # Per-agent breakdown
    st.subheader("By Agent")
    if metrics.by_agent:
        for agent_name, agent_data in metrics.by_agent.items():
            with st.expander(agent_name.replace("_", " ").title()):
                col1, col2, col3, col4 = st.columns(4)
                with col1:
                    st.metric("Input Tokens", f"{agent_data.get('input_tokens', 0):,}")
                with col2:
                    st.metric("Output Tokens", f"{agent_data.get('output_tokens', 0):,}")
                with col3:
                    st.metric("Cost", f"${agent_data.get('cost', 0):.2f}")
                with col4:
                    st.metric("Invocations", agent_data.get("invocations", 0))
    else:
        st.info("No agent metrics available yet.")


def render_history_full(status: DaemonStatus) -> None:
    """Render full history page for current project."""
    project_name = st.session_state.get("current_project", "Project")

    col1, col2 = st.columns([1, 4])
    with col1:
        if st.button("← Back", key="history_back"):
            st.session_state.project_detail_page = None
            st.rerun()
    with col2:
        st.title(f"📜 Build History - {project_name}")

    client = get_client()
    history = client.get_history(limit=100)
    nodes = history.get("nodes", [])

    if not nodes:
        st.info("No history recorded yet.")
        return

    nodes = sorted(nodes, key=lambda n: n.get("timestamp", ""), reverse=True)

    for node in nodes[:50]:
        node_type = node.get("type", "unknown")
        step_id = node.get("step_id", "-")
        timestamp = node.get("timestamp", "")[:19]

        icon = {
            "plan_created": "📋",
            "step_assigned": "📤",
            "step_committed": "💾",
            "spec_eval": "📝",
            "code_eval": "🔍",
            "spec_update": "📄",
            "feedback_gen": "💬",
            "human_decision": "👤",
            "step_reviewed": "✅",
            "context_reset": "🔄",
        }.get(node_type, "•")

        col1, col2, col3 = st.columns([1, 2, 2])
        with col1:
            st.text(timestamp)
        with col2:
            st.markdown(f"{icon} **{node_type.replace('_', ' ').title()}**")
        with col3:
            if step_id != "-":
                st.text(f"Step: {step_id}")


# =============================================================================
# ARCHIVE PAGE
# =============================================================================


def render_archive() -> None:
    """Render archive page with archived projects."""
    st.title("📦 Archived Projects")

    projects = get_projects_list(archived=True)

    if not projects:
        st.info("No archived projects.")
        return

    for project in projects:
        render_archived_project_card(project)


def render_archived_project_card(project: dict[str, Any]) -> None:
    """Render an archived project card."""
    with st.container():
        col1, col2, col3 = st.columns([3, 1, 1])

        with col1:
            st.markdown(f"### 📦 {project['name']}")
            st.caption(f"Archived | {project.get('archived_at', 'Unknown date')}")

        with col2:
            st.metric("Final Status", project.get("phase", "Unknown"))

        with col3:
            if st.button("View →", key=f"view_archived_{project['id']}"):
                st.session_state.current_project = project["id"]
                st.session_state.viewing_archived = True
                st.session_state.project_page = "Dashboard"
                st.rerun()

        st.divider()


# =============================================================================
# API KEY SETUP
# =============================================================================


def check_api_key() -> tuple[bool, str | None, str | None]:
    """
    Check if API key is configured and valid.

    Returns:
        Tuple of (is_valid, api_key, error_message)
    """
    api_key = get_api_key()

    if not api_key:
        return False, None, "No API key configured"

    # Only validate if we haven't validated recently (cache in session)
    cache_key = f"api_key_valid_{api_key[:10]}"
    if cache_key in st.session_state:
        return st.session_state[cache_key], api_key, None

    # Validate the key
    is_valid, error = validate_api_key(api_key)
    st.session_state[cache_key] = is_valid

    if not is_valid:
        return False, api_key, error

    return True, api_key, None


def render_api_key_setup() -> None:
    """Render the API key setup page."""
    st.title("🔑 API Key Setup")

    st.markdown("""
    Quacking requires an Anthropic API key to communicate with Claude.

    You can get an API key from the [Anthropic Console](https://console.anthropic.com/).
    """)

    # Check current status
    current_key = get_api_key()
    source = get_api_key_source()

    if current_key:
        masked_key = f"{current_key[:7]}...{current_key[-4:]}"
        if source:
            st.info(f"Current key: `{masked_key}` (from {source})")
        else:
            st.info(f"Current key: `{masked_key}`")

        # Show validation status
        is_valid, error = validate_api_key(current_key)
        if is_valid:
            st.success("✓ API key is valid")
            if st.button("Continue to Dashboard →", type="primary"):
                st.session_state.api_key_setup_complete = True
                st.rerun()
            st.divider()
            st.markdown("**Enter a new key to replace:**")
        else:
            st.error(f"✗ API key is invalid: {error}")
            st.markdown("**Enter a valid API key:**")
    else:
        st.warning("No API key found. Please enter your Anthropic API key below.")

    # Input form
    with st.form("api_key_form"):
        new_key = st.text_input(
            "Anthropic API Key",
            type="password",
            placeholder="sk-ant-...",
            help="Your API key from console.anthropic.com",
        )

        save_location = st.radio(
            "Save location",
            options=["user", "project"],
            format_func=lambda x: "User (~/.quacking/credentials) - available for all projects"
            if x == "user"
            else "Project (.quacking/.env) - only this project",
            index=0,
            help="Where to save the API key for future use",
        )

        submitted = st.form_submit_button("Save & Validate", type="primary")

        if submitted and new_key:
            with st.spinner("Validating API key..."):
                is_valid, error = validate_api_key(new_key)

            if is_valid:
                # Save the key
                success, save_error = save_api_key(new_key, save_location)
                if success:
                    st.success("✓ API key saved successfully!")
                    # Clear validation cache
                    for key in list(st.session_state.keys()):
                        if key.startswith("api_key_valid_"):
                            del st.session_state[key]
                    st.session_state.api_key_setup_complete = True
                    time.sleep(1)
                    st.rerun()
                else:
                    st.error(f"Failed to save API key: {save_error}")
                    st.info(
                        "You can still use the key for this session by setting the ANTHROPIC_API_KEY environment variable."
                    )
            else:
                st.error(f"Invalid API key: {error}")

    # Help text
    st.divider()
    with st.expander("Where does Quacking look for API keys?"):
        st.markdown("""
        Quacking checks for API keys in this order:

        1. **Environment variable**: `ANTHROPIC_API_KEY`
        2. **Project .env file**: `.quacking/.env` in the current directory
        3. **User .env file**: `~/.quacking/.env`
        4. **User credentials file**: `~/.quacking/credentials`

        The first key found is used. Environment variables take highest priority.
        """)


# =============================================================================
# SETTINGS PAGE
# =============================================================================


def render_settings() -> None:
    """Render settings page."""
    st.title("⚙️ Settings")

    # API Key section
    st.subheader("🔑 API Key")
    api_key = get_api_key()
    source = get_api_key_source()

    if api_key:
        masked_key = f"{api_key[:7]}...{api_key[-4:]}"
        col1, col2 = st.columns([3, 1])
        with col1:
            st.success(f"Configured: `{masked_key}`")
            if source:
                st.caption(f"Source: {source}")
        with col2:
            if st.button("Change Key"):
                st.session_state.api_key_setup_complete = False
                st.session_state.global_page = "API Setup"
                st.rerun()
    else:
        st.error("No API key configured")
        if st.button("Configure API Key", type="primary"):
            st.session_state.api_key_setup_complete = False
            st.session_state.global_page = "API Setup"
            st.rerun()

    st.divider()

    client = get_client()
    config = client.get_config()

    if not config:
        st.warning("Unable to load configuration from daemon.")
        return

    st.subheader("Project")
    st.json({"project_id": config.get("project_id", "N/A")})

    if models := config.get("models"):
        st.subheader("Models")
        st.json(models)

    if batching := config.get("batching"):
        st.subheader("Batching")
        st.json(batching)


# =============================================================================
# GLOBAL PAGES (All Escalations, All Metrics, Approvals)
# =============================================================================


def render_approvals() -> None:
    """Render the token approval management page."""
    st.title("🎫 Request Approvals")

    client = get_client()

    # Configuration section
    with st.expander("⚙️ Approval Configuration", expanded=False):
        config = client.get_approval_config()
        current_mode = config.get("mode", "always")
        current_threshold = config.get("threshold", 10000)

        col1, col2 = st.columns(2)
        with col1:
            mode = st.selectbox(
                "Approval Mode",
                options=["never", "threshold", "always"],
                index=["never", "threshold", "always"].index(current_mode),
                help="never: Auto-approve all | threshold: Approve above token limit | always: Manual approval for all",
            )
        with col2:
            threshold = st.number_input(
                "Token Threshold",
                min_value=1000,
                max_value=500000,
                value=current_threshold,
                step=1000,
                help="Requests above this token count require approval (only used in threshold mode)",
                disabled=(mode != "threshold"),
            )

        if st.button("Save Configuration", use_container_width=True):
            if client.set_approval_config(mode=mode, threshold=threshold):
                st.success("Configuration saved!")
                time.sleep(0.5)
                st.rerun()
            else:
                st.error("Failed to save configuration")

    st.divider()

    # Pending approvals section
    st.subheader("📋 Pending Requests")

    pending = client.get_pending_approvals()

    if not pending:
        st.success("No pending approval requests")
    else:
        st.warning(f"{len(pending)} request(s) waiting for approval")

        for req in pending:
            request_id = req.get("id", "unknown")
            agent_type = req.get("agent_type", "unknown")
            token_est = req.get("token_estimate", {})
            estimated_tokens = token_est.get("total_input", token_est.get("input_tokens", 0))
            est_output = token_est.get("estimated_output_tokens", 0)
            est_cost = token_est.get("estimated_cost", 0)
            created_at = req.get("created_at", "")[:19] if req.get("created_at") else ""

            with st.container():
                col1, col2, col3, col4 = st.columns([2, 1, 1, 2])

                with col1:
                    st.markdown(f"**{agent_type}**")
                    st.caption(f"ID: {request_id[:12]}...")
                    if created_at:
                        st.caption(f"⏰ {created_at}")
                    if req.get("step_id"):
                        st.caption(f"Step: {req.get('step_id')}")

                with col2:
                    st.metric("Est. Tokens", f"{estimated_tokens:,}")
                    st.caption(f"+ {est_output:,} max out")

                with col3:
                    st.metric("Est. Cost", f"${est_cost:.3f}")
                    st.caption(f"Messages: {req.get('messages_count', 0)}")

                with col4:
                    col_approve, col_reject = st.columns(2)
                    with col_approve:
                        if st.button(
                            "✓ Approve",
                            key=f"approve_{request_id}",
                            type="primary",
                            use_container_width=True,
                        ):
                            if client.approve_request(request_id):
                                st.success("Approved!")
                                time.sleep(0.5)
                                st.rerun()
                            else:
                                st.error("Failed to approve")

                    with col_reject:
                        if st.button(
                            "✗ Reject", key=f"reject_{request_id}", use_container_width=True
                        ):
                            if client.reject_request(request_id, "Rejected via GUI"):
                                st.info("Rejected")
                                time.sleep(0.5)
                                st.rerun()
                            else:
                                st.error("Failed to reject")

                # Show message preview if available
                if req.get("user_message_preview"):
                    with st.expander("Message Preview"):
                        st.text(req.get("user_message_preview", ""))

                st.divider()

    # History and statistics section
    st.subheader("📊 Token History")

    history_data = client.get_approval_history(limit=50)
    history = history_data.get("history", [])
    stats = history_data.get("stats", {})
    trend = history_data.get("trend", [])

    # Stats row
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Total Requests", stats.get("total_requests", 0))
    with col2:
        st.metric("Auto-Approved", stats.get("auto_approved", 0))
    with col3:
        st.metric("Manual Approved", stats.get("manually_approved", 0))
    with col4:
        st.metric("Rejected", stats.get("rejected", 0))

    # Token trend chart
    if trend:
        st.markdown("**Recent Token Usage:**")

        # Prepare data for chart
        chart_data = []
        for item in trend:
            chart_data.append(
                {
                    "request": item.get("request_id", "")[:8],
                    "tokens": item.get("actual_tokens", item.get("estimated_tokens", 0)),
                }
            )

        if chart_data:
            import pandas as pd  # type: ignore[import-untyped]

            df = pd.DataFrame(chart_data)
            st.bar_chart(df.set_index("request")["tokens"])

    # History table
    if history:
        st.markdown("**Request History:**")

        for entry in history[:20]:
            request_id = entry.get("request_id", "unknown")
            agent_name = entry.get("agent_name", "unknown")
            status = entry.get("status", "unknown")
            estimated = entry.get("estimated_tokens", 0)
            actual = entry.get("actual_tokens")
            resolved_at = entry.get("resolved_at", "")[:19] if entry.get("resolved_at") else ""

            status_icon = {
                "approved": "✅",
                "auto_approved": "🤖",
                "rejected": "❌",
            }.get(status, "❓")

            col1, col2, col3, col4 = st.columns([2, 1, 1, 1])
            with col1:
                st.text(f"{status_icon} {agent_name}")
            with col2:
                st.text(f"Est: {estimated:,}")
            with col3:
                if actual is not None:
                    st.text(f"Act: {actual:,}")
                else:
                    st.text("—")
            with col4:
                st.text(resolved_at)
    else:
        st.info("No request history yet")


def render_all_escalations() -> None:
    """Render all escalations across all projects."""
    st.title("⚠️ All Escalations")

    client = get_client()
    escalations = client.get_escalations()

    if not escalations:
        st.success("No pending escalations across any project!")
        return

    st.warning(f"{len(escalations)} pending escalation(s)")

    for esc in escalations:
        urgency_icon = {"high": "🔴", "medium": "🟡", "low": "⚪"}.get(esc.urgency, "⚪")

        with st.expander(
            f"{urgency_icon} {esc.question[:80]}{'...' if len(esc.question) > 80 else ''}",
            expanded=False,
        ):
            st.markdown(f"**Question:** {esc.question}")
            st.markdown(
                f"**Type:** {esc.type} | **Urgency:** {esc.urgency.upper()} | **Step:** {esc.step_id}"
            )

            if esc.context:
                st.markdown("**Context:**")
                st.text(esc.context[:500] + "..." if len(esc.context) > 500 else esc.context)

            if esc.options:
                st.markdown("**Options:**")
                cols = st.columns(len(esc.options[:4]))
                for j, opt in enumerate(esc.options[:4]):
                    with cols[j]:
                        label = opt.get("label", f"Option {j + 1}")
                        if st.button(
                            label, key=f"all_esc_{esc.id}_opt_{j}", use_container_width=True
                        ):
                            if client.resolve_escalation(esc.id, opt.get("id", str(j))):
                                st.success("Resolved!")
                                time.sleep(0.5)
                                st.rerun()


def render_all_metrics() -> None:
    """Render metrics across all projects."""
    st.title("📊 All Metrics")

    client = get_client()
    metrics = client.get_metrics()

    # Summary
    col1, col2, col3 = st.columns(3)
    with col1:
        total = metrics.total_input_tokens + metrics.total_output_tokens
        st.metric("Total Tokens", f"{total:,}")
        st.caption(f"In: {metrics.total_input_tokens:,} | Out: {metrics.total_output_tokens:,}")
    with col2:
        st.metric("Estimated Cost", f"${metrics.total_cost:.2f}")
    with col3:
        st.metric(
            "API Calls",
            metrics.total_invocations if hasattr(metrics, "total_invocations") else "N/A",
        )

    st.divider()

    # Per-agent breakdown
    st.subheader("By Agent")
    if metrics.by_agent:
        for agent_name, agent_data in metrics.by_agent.items():
            with st.expander(agent_name.replace("_", " ").title()):
                col1, col2, col3, col4 = st.columns(4)
                with col1:
                    st.metric("Input Tokens", f"{agent_data.get('input_tokens', 0):,}")
                with col2:
                    st.metric("Output Tokens", f"{agent_data.get('output_tokens', 0):,}")
                with col3:
                    st.metric("Cost", f"${agent_data.get('cost', 0):.4f}")
                with col4:
                    st.metric("Invocations", agent_data.get("invocations", 0))
    else:
        st.info("No agent metrics available yet.")


# =============================================================================
# MAIN
# =============================================================================


def main() -> None:
    """Main entry point for the Streamlit app."""
    # Initialize session state
    if "global_page" not in st.session_state:
        st.session_state.global_page = "All Projects"

    # Check API key on startup (unless explicitly skipped)
    if not st.session_state.get("api_key_setup_complete"):
        is_valid, api_key, error = check_api_key()
        if not is_valid:
            # Show API key setup page
            render_api_key_setup()
            return
        else:
            st.session_state.api_key_setup_complete = True

    # Handle explicit navigation to API Setup
    if st.session_state.get("global_page") == "API Setup":
        render_api_key_setup()
        return

    # Render sidebar and get status
    status = render_sidebar()

    # Route to appropriate view
    current_project = st.session_state.get("current_project")
    detail_page = st.session_state.get("project_detail_page")

    if current_project:
        # Project-specific views
        if detail_page == "escalations":
            render_escalations_full(status)
        elif detail_page == "worktree":
            render_work_tree_full(status)
        elif detail_page == "metrics":
            render_metrics_full(status)
        elif detail_page == "history":
            render_history_full(status)
        else:
            # Default to dashboard
            render_project_dashboard(status)
    else:
        # Global views (sidebar navigation)
        page = st.session_state.get("global_page", "All Projects")

        if page == "All Projects":
            render_home()
        elif page == "Approvals":
            render_approvals()
        elif page == "All Escalations":
            render_all_escalations()
        elif page == "All Metrics":
            render_all_metrics()
        elif page == "Settings":
            render_settings()

    # Auto-refresh
    if st.session_state.get("auto_refresh", False):
        time.sleep(st.session_state.get("refresh_interval", 5))
        st.rerun()


if __name__ == "__main__":
    main()
