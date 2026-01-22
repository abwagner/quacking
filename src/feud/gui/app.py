"""
Feud GUI - Streamlit Dashboard for VDD Orchestration.

Launch with: streamlit run src/feud/gui/app.py
Or use: feud gui
"""

import time
from pathlib import Path
from typing import Optional

import streamlit as st

from feud.core.auth import (
    get_api_key,
    get_api_key_source,
    validate_api_key,
    save_api_key,
    is_authenticated,
)
from feud.gui.client import FeudDaemonClient, DaemonStatus
from feud.skills.spec_writing import SpecWriterSkill, SpecWriterPhase


def open_folder_dialog(initial_dir: str = None) -> Optional[str]:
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
        script = '''
        tell application "System Events"
            activate
        end tell
        set chosenFolder to choose folder with prompt "Select Project Folder"
        return POSIX path of chosenFolder
        '''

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
    page_title="Feud VDD Dashboard",
    page_icon="⚔️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Custom CSS
st.markdown("""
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
""", unsafe_allow_html=True)


# =============================================================================
# CLIENT & STATE MANAGEMENT
# =============================================================================

def get_client() -> FeudDaemonClient:
    """Get or create the daemon client."""
    if "client" not in st.session_state:
        daemon_url = st.session_state.get("daemon_url", "ws://localhost:8765")
        st.session_state.client = FeudDaemonClient(daemon_url)
    return st.session_state.client


def get_spec_writer() -> SpecWriterSkill:
    """Get or create the spec writer skill instance."""
    if "spec_writer" not in st.session_state:
        st.session_state.spec_writer = SpecWriterSkill()
    return st.session_state.spec_writer


def reset_spec_writer():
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
    mermaid_pattern = r'```mermaid\n(.*?)```'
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

def render_sidebar():
    """Render the sidebar with global navigation."""
    st.sidebar.title("⚔️ Feud VDD")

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
    pages = ["All Projects", "All Escalations", "All Metrics", "Settings"]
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

    # Auto-refresh
    st.sidebar.divider()
    auto_refresh = st.sidebar.checkbox("Auto-refresh", value=False)
    refresh_interval = st.sidebar.slider("Interval (sec)", 2, 30, 5, disabled=not auto_refresh)
    st.session_state.auto_refresh = auto_refresh
    st.session_state.refresh_interval = refresh_interval

    return status


# =============================================================================
# HOME PAGE - PROJECT LIST
# =============================================================================

def render_home():
    """Render the home page with project list and create option."""
    st.title("⚔️ Feud Projects")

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


def get_projects_list(archived: bool = False) -> list[dict]:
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
        return [{
            "id": project_id,
            "name": project_name,
            "phase": status.phase,
            "progress": f"{status.steps_completed}/{status.steps_total}",
            "last_activity": "Just now",
            "archived": False,
        }]
    return []


def render_project_card(project: dict):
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


def render_recoverable_project_card(project: dict):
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
            if st.button("▶️ Resume", key=f"resume_{project['project_id']}", use_container_width=True):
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


def render_create_project_dialog():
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
            selected = open_folder_dialog(initial_dir=current_folder if Path(current_folder).exists() else None)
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
    can_proceed = (
        project_name.strip()
        and project_folder.strip()
        and Path(project_folder).exists()
    )

    if can_proceed:
        st.divider()
        st.markdown("### Step 2: Specification")

        # Tabs for different creation methods
        tab1, tab2 = st.tabs(["💬 Describe Project", "📁 Load Spec File"])

        with tab1:
            render_conversational_spec_creator()

        with tab2:
            render_file_spec_loader()


def render_conversational_spec_creator():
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


def render_file_spec_loader():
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


def start_project_with_spec(spec_content: str, project_name: str, project_folder: str):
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


def render_load_project_dialog():
    """Render the load existing project dialog."""
    st.subheader("📂 Load Existing Project")

    if st.button("← Cancel"):
        st.session_state.show_load_project = False
        if "load_project_path" in st.session_state:
            del st.session_state.load_project_path
        st.rerun()

    st.divider()

    st.markdown("Load an existing Feud project directory to continue working on it.")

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
        selected = open_folder_dialog(initial_dir=current_folder if current_folder and Path(current_folder).exists() else None)
        if selected:
            st.session_state.load_project_path = selected
            st.rerun()

    with folder_col1:
        project_path = st.text_input(
            "Project Path",
            placeholder="/path/to/existing/project",
            help="Path to an existing Feud project directory (should contain a .feud folder or build_plan.json).",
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
            # Check for Feud project markers
            feud_dir = project_dir / ".feud"
            build_plan_path = project_dir / ".feud" / "build_plan.json"
            spec_files = list(project_dir.glob("*.md")) + list(project_dir.glob("spec*.md"))

            has_feud_dir = feud_dir.exists()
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
                    steps_completed = sum(1 for s in plan_data.get("steps", []) if s.get("status") == "completed")
                    st.info(f"📋 Project: **{project_id}** | Progress: {steps_completed}/{steps_total} steps")
                except Exception:
                    pass
            elif has_feud_dir:
                st.warning("⚠️ Feud directory found but no build plan - may need to re-plan")
            elif has_spec:
                st.info("📄 Spec file(s) found - can start fresh orchestration")
            else:
                st.warning("⚠️ No Feud project markers found - this may not be a Feud project")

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

def render_project_dashboard(status: DaemonStatus):
    """Render the project dashboard with summary panels."""
    project_id = st.session_state.get("current_project", "Project")
    is_archived = st.session_state.get("viewing_archived", False)

    # Header
    col1, col2 = st.columns([3, 1])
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

    # Project folder location
    if status.project_folder:
        st.caption(f"📂 `{status.project_folder}`")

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


def render_escalations_summary(status: DaemonStatus, is_archived: bool):
    """Render escalations summary panel with inline resolution for first 3."""
    with st.container():
        col1, col2 = st.columns([3, 1])
        with col1:
            st.subheader("⚠️ Escalations")
        with col2:
            if st.button("View All →", key="view_escalations"):
                st.session_state.project_detail_page = "escalations"
                st.rerun()

        client = get_client()
        escalations = client.get_escalations()

        if not escalations:
            st.success("No pending escalations")
        else:
            st.warning(f"{len(escalations)} pending")

            # Show first 3 with inline resolution
            for i, esc in enumerate(escalations[:3]):
                urgency_icon = {"high": "🔴", "medium": "🟡", "low": "⚪"}.get(esc.urgency, "⚪")
                question_display = f"{esc.question[:60]}..." if len(esc.question) > 60 else esc.question

                with st.expander(f"{urgency_icon} {question_display}", expanded=(i == 0)):
                    st.markdown(f"**{esc.question}**")

                    if esc.context:
                        st.caption(esc.context[:200] + "..." if len(esc.context) > 200 else esc.context)

                    # Inline resolution options (only if not archived)
                    if not is_archived and esc.options:
                        cols = st.columns(len(esc.options[:4]))  # Max 4 options
                        for j, opt in enumerate(esc.options[:4]):
                            with cols[j]:
                                label = opt.get("label", f"Option {j+1}")
                                if st.button(label, key=f"dash_esc_{esc.id}_opt_{j}", use_container_width=True):
                                    if client.resolve_escalation(esc.id, opt.get("id", str(j))):
                                        st.success("Resolved!")
                                        time.sleep(0.5)
                                        st.rerun()
                                    else:
                                        st.error("Failed to resolve")

            if len(escalations) > 3:
                st.caption(f"+ {len(escalations) - 3} more - click 'View All' to see all")

        st.markdown("---")


def render_work_tree_summary(status: DaemonStatus):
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

        if not steps:
            # Show phase-appropriate message
            if status.phase == "planning":
                st.info("⏳ Planning in progress - steps will appear after the plan is created")
            elif status.phase == "not_started":
                # Check if project has spec but no build plan
                project_info = client.get_project_info()
                if project_info.get("has_spec") and not project_info.get("has_build_plan"):
                    st.warning("📋 Specification found but no build plan. Start planning to continue.")
                    if st.button("🚀 Start Planning", type="primary", use_container_width=True, key="start_planning_btn"):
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
            # Show current and recent steps
            for step in steps[:4]:
                icon = {
                    "pending": "⏳",
                    "in_progress": "🔨",
                    "review": "🔍",
                    "completed": "✅",
                    "failed": "❌",
                }.get(step.status, "❓")
                st.markdown(f"{icon} **{step.step_id}**: {step.description[:30]}...")

            if len(steps) > 4:
                st.caption(f"+ {len(steps) - 4} more steps")

        st.markdown("---")


def render_agent_activity_summary(status: DaemonStatus):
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
            active_agent = "adversary"

        # Agent data from metrics
        agents = [
            {
                "name": "Builder",
                "icon": "🔨",
                "key": "builder",
                "task": status.current_step if active_agent == "builder" else None,
            },
            {
                "name": "Code Adversary",
                "icon": "⚔️",
                "key": "code_adversary",
                "task": "Reviewing code" if active_agent == "adversary" else None,
            },
            {
                "name": "Spec Adversary",
                "icon": "📋",
                "key": "spec_adversary",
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
            agent_metrics = metrics.by_agent.get(agent["key"], {})
            is_active = agent["task"] is not None

            if is_active:
                st.markdown(f"""
                <div class="agent-active">
                    {agent['icon']} <strong>{agent['name']}</strong><br/>
                    <small>Working on: {agent['task']}</small>
                </div>
                """, unsafe_allow_html=True)
            else:
                st.markdown(f"""
                <div class="agent-idle">
                    {agent['icon']} <strong>{agent['name']}</strong>: Idle
                </div>
                """, unsafe_allow_html=True)

        # Totals section
        total_in = metrics.total_input_tokens
        total_out = metrics.total_output_tokens
        total_cost = metrics.total_cost

        st.markdown(f"""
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
        """, unsafe_allow_html=True)

        st.markdown("---")


def render_metrics_summary(status: DaemonStatus):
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


def render_project_controls(status: DaemonStatus):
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

def render_work_tree_full(status: DaemonStatus):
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
    completed = sum(1 for s in steps if s.status == "completed")
    in_progress = sum(1 for s in steps if s.status == "in_progress")
    pending = sum(1 for s in steps if s.status == "pending")

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Total Steps", total)
    with col2:
        st.metric("Completed", completed)
    with col3:
        st.metric("In Progress", in_progress)
    with col4:
        st.metric("Pending", pending)

    st.divider()

    for step in steps:
        icon = {
            "pending": "⏳",
            "in_progress": "🔨",
            "review": "🔍",
            "completed": "✅",
            "failed": "❌",
        }.get(step.status, "❓")

        with st.expander(f"{icon} {step.step_id}: {step.description}", expanded=step.status == "in_progress"):
            col1, col2 = st.columns(2)
            with col1:
                st.markdown(f"**Status:** {step.status}")
                if step.commit_hash:
                    st.markdown(f"**Commit:** `{step.commit_hash[:8]}`")
            with col2:
                if step.started_at:
                    st.markdown(f"**Started:** {step.started_at[:19]}")
                if step.completed_at:
                    st.markdown(f"**Completed:** {step.completed_at[:19]}")


def render_escalations_full(status: DaemonStatus):
    """Render full escalations page for current project."""
    is_archived = st.session_state.get("viewing_archived", False)
    project_name = st.session_state.get("current_project", "Project")

    col1, col2 = st.columns([1, 4])
    with col1:
        if st.button("← Back"):
            st.session_state.project_detail_page = None
            st.rerun()
    with col2:
        st.title(f"⚠️ Escalations - {project_name}")

    client = get_client()
    escalations = client.get_escalations()

    if not escalations:
        st.success("No pending escalations!")
        return

    for esc in escalations:
        urgency_color = {"high": "red", "medium": "orange", "low": "gray"}.get(esc.urgency, "gray")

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
                            rationale = st.text_input("Rationale (optional)", key=f"rationale_{esc.id}")
                            if client.resolve_escalation(esc.id, opt.get("id", str(i)), rationale or None):
                                st.success(f"Resolved {esc.id}")
                                st.rerun()

            st.divider()


def render_metrics_full(status: DaemonStatus):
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


def render_history_full(status: DaemonStatus):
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

def render_archive():
    """Render archive page with archived projects."""
    st.title("📦 Archived Projects")

    projects = get_projects_list(archived=True)

    if not projects:
        st.info("No archived projects.")
        return

    for project in projects:
        render_archived_project_card(project)


def render_archived_project_card(project: dict):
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

def check_api_key() -> tuple[bool, Optional[str], Optional[str]]:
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


def render_api_key_setup():
    """Render the API key setup page."""
    st.title("🔑 API Key Setup")

    st.markdown("""
    Feud requires an Anthropic API key to communicate with Claude.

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
            format_func=lambda x: "User (~/.feud/credentials) - available for all projects" if x == "user" else "Project (.feud/.env) - only this project",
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
                    st.info("You can still use the key for this session by setting the ANTHROPIC_API_KEY environment variable.")
            else:
                st.error(f"Invalid API key: {error}")

    # Help text
    st.divider()
    with st.expander("Where does Feud look for API keys?"):
        st.markdown("""
        Feud checks for API keys in this order:

        1. **Environment variable**: `ANTHROPIC_API_KEY`
        2. **Project .env file**: `.feud/.env` in the current directory
        3. **User .env file**: `~/.feud/.env`
        4. **User credentials file**: `~/.feud/credentials`

        The first key found is used. Environment variables take highest priority.
        """)


# =============================================================================
# SETTINGS PAGE
# =============================================================================

def render_settings():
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
# GLOBAL PAGES (All Escalations, All Metrics)
# =============================================================================

def render_all_escalations():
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

        with st.expander(f"{urgency_icon} {esc.question[:80]}{'...' if len(esc.question) > 80 else ''}", expanded=False):
            st.markdown(f"**Question:** {esc.question}")
            st.markdown(f"**Type:** {esc.type} | **Urgency:** {esc.urgency.upper()} | **Step:** {esc.step_id}")

            if esc.context:
                st.markdown("**Context:**")
                st.text(esc.context[:500] + "..." if len(esc.context) > 500 else esc.context)

            if esc.options:
                st.markdown("**Options:**")
                cols = st.columns(len(esc.options[:4]))
                for j, opt in enumerate(esc.options[:4]):
                    with cols[j]:
                        label = opt.get("label", f"Option {j+1}")
                        if st.button(label, key=f"all_esc_{esc.id}_opt_{j}", use_container_width=True):
                            if client.resolve_escalation(esc.id, opt.get("id", str(j))):
                                st.success("Resolved!")
                                time.sleep(0.5)
                                st.rerun()


def render_all_metrics():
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
        st.metric("API Calls", metrics.total_invocations if hasattr(metrics, 'total_invocations') else "N/A")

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

def main():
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
