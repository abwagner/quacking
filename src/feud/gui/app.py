"""
Feud GUI - Streamlit Dashboard for VDD Orchestration.

Launch with: streamlit run src/feud/gui/app.py
Or use: feud gui
"""

import time
from pathlib import Path
from typing import Optional

import streamlit as st

from feud.gui.client import FeudDaemonClient, DaemonStatus
from feud.skills.spec_writing import SpecWriterSkill, SpecWriterPhase

# Page config
st.set_page_config(
    page_title="Feud VDD Dashboard",
    page_icon="⚔️",
    layout="wide",
    initial_sidebar_state="expanded",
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

    .spec-preview {
        background-color: #f8f9fa;
        border: 1px solid #dee2e6;
        border-radius: 8px;
        padding: 20px;
        margin: 16px 0;
    }

    .conversation-bubble {
        background-color: #e9ecef;
        border-radius: 12px;
        padding: 12px 16px;
        margin: 8px 0;
        max-width: 80%;
    }

    .user-bubble {
        background-color: #0d6efd;
        color: white;
        margin-left: auto;
    }

    .assistant-bubble {
        background-color: #f8f9fa;
        border: 1px solid #dee2e6;
    }
</style>
""", unsafe_allow_html=True)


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
    # Streamlit supports mermaid in markdown code blocks
    st.markdown(f"```mermaid\n{mermaid_code}\n```")


def render_spec_markdown(spec_content: str) -> None:
    """Render specification markdown with mermaid diagram support."""
    # Split content by mermaid blocks and render separately
    import re

    # Pattern to find mermaid code blocks
    mermaid_pattern = r'```mermaid\n(.*?)```'

    parts = re.split(mermaid_pattern, spec_content, flags=re.DOTALL)

    is_mermaid = False
    for i, part in enumerate(parts):
        if i % 2 == 0:
            # Regular markdown content
            if part.strip():
                st.markdown(part)
        else:
            # Mermaid diagram content
            render_mermaid(part.strip())


def render_sidebar():
    """Render the sidebar with connection status and controls."""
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

    # Connection status
    status = client.get_status()

    if status.connected:
        st.sidebar.success("✓ Connected")
    else:
        st.sidebar.error("✗ Disconnected")
        st.sidebar.caption(status.error or "Check if daemon is running")
        if st.sidebar.button("🔄 Retry Connection"):
            client.disconnect()
            if "client" in st.session_state:
                del st.session_state.client
            st.rerun()
        st.sidebar.info("Run `feud daemon` first")

    st.sidebar.divider()

    # Project selector (future: multi-project support)
    st.sidebar.subheader("📁 Project")
    config = client.get_config() if status.connected else {}
    project_id = config.get("project_id", "No project")

    if project_id and project_id != "No project":
        st.sidebar.markdown(f"**{project_id}**")
        if status.phase not in ["unknown", "idle"]:
            phase_badge = {
                "planning": "🔵 Planning",
                "building": "🟢 Building",
                "reviewing": "🟡 Reviewing",
                "paused": "🟠 Paused",
                "complete": "✅ Complete",
                "failed": "🔴 Failed",
            }.get(status.phase, status.phase)
            st.sidebar.caption(phase_badge)
    else:
        st.sidebar.caption("No active project")

    st.sidebar.divider()

    # Navigation
    st.sidebar.subheader("Navigation")
    page = st.sidebar.radio(
        "View",
        ["Dashboard", "Create Spec", "Work Tree", "Escalations", "Metrics", "History", "Settings"],
        label_visibility="collapsed",
    )
    st.session_state.page = page

    # Auto-refresh (uses st.rerun with sleep at END of render cycle)
    st.sidebar.divider()
    auto_refresh = st.sidebar.checkbox("Auto-refresh", value=False, help="Auto-refresh every few seconds")
    refresh_interval = st.sidebar.slider("Interval (sec)", 2, 30, 5, disabled=not auto_refresh)

    # Store auto-refresh settings in session state for use at end of main()
    st.session_state.auto_refresh = auto_refresh
    st.session_state.refresh_interval = refresh_interval

    return status


def render_dashboard(status: DaemonStatus):
    """Render the main dashboard view."""
    st.title("Dashboard")

    # Check if we have an active project
    has_project = status.phase not in ["unknown", "not_started"] or status.steps_total > 0

    if not has_project and status.phase in ["unknown", "idle"]:
        # No project state - show welcome/create project UI
        render_no_project_state(status)
        return

    # Active project state - show normal dashboard
    render_active_project(status)


def render_no_project_state(status: DaemonStatus):
    """Render the welcome state when no project is active."""
    st.markdown("---")

    # Welcome message
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.markdown("""
        <div style="text-align: center; padding: 40px 0;">
            <h2>⚔️ Welcome to Feud</h2>
            <p style="color: #888; font-size: 1.1em;">
                No active project. Create a specification or load one to begin.
            </p>
        </div>
        """, unsafe_allow_html=True)

    st.markdown("---")

    # Quick start options
    col1, col2, col3 = st.columns(3)

    with col1:
        st.markdown("### 💬 Create New Spec")
        st.markdown("Describe your project through conversation. The AI will generate a structured specification with architecture diagrams.")
        if st.button("Start Conversation", use_container_width=True, type="primary"):
            reset_spec_writer()
            st.session_state.page = "Create Spec"
            st.rerun()

    with col2:
        st.markdown("### 📁 Load Existing Spec")
        st.markdown("Already have a canonical specification? Load it from a file to begin the VDD build process.")
        uploaded_file = st.file_uploader(
            "Choose a specification file",
            type=["md", "markdown", "txt"],
            key="load_spec_file",
            label_visibility="collapsed",
        )

    with col3:
        st.markdown("### 📋 Continue Draft")
        spec_writer = get_spec_writer()
        if spec_writer.state.spec_draft:
            st.markdown("You have a spec draft in progress. Continue editing or approve it to start building.")
            if st.button("Continue Editing", use_container_width=True):
                st.session_state.page = "Create Spec"
                st.rerun()
        else:
            st.markdown("No draft in progress. Start a new conversation to create your specification.")
            st.button("No Draft", use_container_width=True, disabled=True)

    # Show full-width preview and start button when file is uploaded
    if uploaded_file is not None:
        spec_content = uploaded_file.read().decode("utf-8")
        st.session_state.loaded_spec_content = spec_content

        st.markdown("---")
        with st.expander("📄 Preview Loaded Specification", expanded=True):
            render_spec_markdown(spec_content)

        col_left, col_center, col_right = st.columns([1, 1, 1])
        with col_center:
            if st.button("🚀 Load & Start Build", use_container_width=True, type="primary"):
                client = get_client()
                if client.start(spec_content=spec_content):
                    st.success("✓ Project started!")
                    time.sleep(1)
                    st.rerun()
                else:
                    st.error("Failed to start. Check daemon connection.")

    # Info section
    st.markdown("---")
    st.subheader("ℹ️ How Feud Works")

    col1, col2, col3 = st.columns(3)

    with col1:
        st.markdown("""
        **1. Describe Your Project**

        Tell the AI about your project in natural language:
        - What are you building?
        - Key features and requirements
        - Technical constraints
        """)

    with col2:
        st.markdown("""
        **2. Review Specification**

        The AI generates a structured spec with:
        - Numbered requirements
        - Architecture diagrams (Mermaid)
        - Acceptance criteria
        """)

    with col3:
        st.markdown("""
        **3. Start VDD Build**

        The orchestrator executes:
        - Builder agent writes code
        - Adversary agents review
        - Automated CI/CD validation
        """)

    # Refresh button
    st.markdown("---")
    col1, col2, col3 = st.columns([2, 1, 2])
    with col2:
        if st.button("🔄 Refresh", use_container_width=True):
            st.rerun()


def render_create_spec(status: DaemonStatus):
    """Render the conversational specification creation view."""
    st.title("📝 Create Specification")

    spec_writer = get_spec_writer()

    # Initialize conversation history in session state if needed
    if "spec_conversation" not in st.session_state:
        st.session_state.spec_conversation = []

    # Layout: conversation on left, preview on right
    col_conversation, col_preview = st.columns([1, 1])

    with col_conversation:
        st.subheader("💬 Describe Your Project")

        # Project name input (only show if not set)
        if not spec_writer.state.project_name:
            project_name = st.text_input(
                "Project Name",
                placeholder="My Awesome Project",
                key="project_name_input",
            )
            if project_name:
                spec_writer.start(project_name)
                st.rerun()
        else:
            st.markdown(f"**Project:** {spec_writer.state.project_name}")
            if st.button("🔄 Reset", help="Start over with a new project"):
                reset_spec_writer()
                st.rerun()

        st.markdown("---")

        # Show conversation history
        st.markdown("**Conversation:**")
        conversation_container = st.container()

        with conversation_container:
            if not st.session_state.spec_conversation:
                st.info("Describe your project. What are you building? What are the key features and requirements?")
            else:
                for msg in st.session_state.spec_conversation:
                    if msg["role"] == "user":
                        st.markdown(f"""
                        <div style="background-color: #0d6efd; color: white; padding: 12px; border-radius: 12px; margin: 8px 0; margin-left: 20%;">
                        {msg["content"]}
                        </div>
                        """, unsafe_allow_html=True)
                    else:
                        st.markdown(f"""
                        <div style="background-color: #f8f9fa; padding: 12px; border-radius: 12px; margin: 8px 0; margin-right: 20%; border: 1px solid #dee2e6;">
                        {msg["content"]}
                        </div>
                        """, unsafe_allow_html=True)

        # Input area
        st.markdown("---")
        user_input = st.text_area(
            "Your message",
            placeholder="I want to build a REST API for user management with authentication, profile management, and role-based access control...",
            height=120,
            key="spec_user_input",
            label_visibility="collapsed",
        )

        col1, col2, col3 = st.columns([1, 1, 1])

        with col1:
            if st.button("📤 Send", use_container_width=True, type="primary", disabled=not user_input):
                if user_input and spec_writer.state.project_name:
                    # Add to conversation
                    st.session_state.spec_conversation.append({
                        "role": "user",
                        "content": user_input,
                    })

                    # Process input
                    response = spec_writer.process_input(user_input)
                    st.session_state.spec_conversation.append({
                        "role": "assistant",
                        "content": response,
                    })

                    st.rerun()

        with col2:
            if st.button("📋 Generate Spec", use_container_width=True, disabled=not spec_writer.state.project_description):
                # Generate the specification
                spec_content = spec_writer.generate_spec()
                st.session_state.spec_preview = spec_content
                st.session_state.spec_conversation.append({
                    "role": "assistant",
                    "content": "I've generated a specification based on our conversation. Check the preview panel to review it!",
                })
                st.rerun()

        with col3:
            if st.button("🗑️ Clear", use_container_width=True):
                reset_spec_writer()
                st.rerun()

        # Quick prompts
        st.markdown("---")
        st.markdown("**Need help? Try these prompts:**")

        prompt_examples = [
            "What features should the authentication system have?",
            "Add a requirement for rate limiting on API endpoints",
            "Include a database component using PostgreSQL",
            "Add error handling requirements",
        ]

        for prompt in prompt_examples:
            if st.button(f"💡 {prompt}", key=f"prompt_{hash(prompt)}", use_container_width=True):
                st.session_state.spec_conversation.append({
                    "role": "user",
                    "content": prompt,
                })
                response = spec_writer.process_input(prompt)
                st.session_state.spec_conversation.append({
                    "role": "assistant",
                    "content": response,
                })
                st.rerun()

    with col_preview:
        st.subheader("📄 Specification Preview")

        # Check if we have a spec draft
        spec_content = st.session_state.get("spec_preview") or spec_writer.state.spec_draft

        if spec_content:
            # Preview tabs
            preview_tab, raw_tab = st.tabs(["📖 Rendered", "📝 Raw Markdown"])

            with preview_tab:
                # Render the markdown with mermaid diagrams
                with st.container():
                    render_spec_markdown(spec_content)

            with raw_tab:
                st.code(spec_content, language="markdown")

            st.markdown("---")

            # Action buttons
            col1, col2 = st.columns(2)

            with col1:
                if st.button("💾 Save Spec", use_container_width=True):
                    # Save to default path
                    save_path = Path(".feud/specs/canonical.md")
                    try:
                        saved_path = spec_writer.save_spec(save_path)
                        st.success(f"✓ Saved to {saved_path}")
                    except Exception as e:
                        st.error(f"Failed to save: {e}")

            with col2:
                if st.button("🚀 Approve & Start Build", use_container_width=True, type="primary"):
                    # Save spec and start build
                    save_path = Path(".feud/specs/canonical.md")
                    try:
                        saved_path = spec_writer.save_spec(save_path)
                        client = get_client()
                        if client.start(spec_content=spec_content):
                            st.success("✓ Build started!")
                            st.session_state.page = "Dashboard"
                            time.sleep(1)
                            st.rerun()
                        else:
                            st.error("Failed to start build. Check daemon connection.")
                    except Exception as e:
                        st.error(f"Error: {e}")

            # Download button
            st.download_button(
                label="⬇️ Download Spec",
                data=spec_content,
                file_name=f"{spec_writer.state.project_name.replace(' ', '_').lower()}_spec.md",
                mime="text/markdown",
                use_container_width=True,
            )

        else:
            # No spec yet - show placeholder
            st.markdown("""
            <div style="text-align: center; padding: 60px 20px; color: #888; background-color: #f8f9fa; border-radius: 8px;">
                <h3>No Specification Yet</h3>
                <p>Describe your project in the conversation panel, then click "Generate Spec" to create a structured specification.</p>
            </div>
            """, unsafe_allow_html=True)

            # Show what will be generated
            st.markdown("---")
            st.markdown("**Your specification will include:**")
            st.markdown("""
            - 📋 **Requirements** - Numbered, prioritized requirements with acceptance criteria
            - 🏗️ **Architecture** - Component descriptions with Mermaid diagrams
            - ⚠️ **Constraints** - Technical and business constraints
            - 🔄 **Edge Cases** - Known edge cases and error scenarios
            """)

        # Progress indicator
        st.markdown("---")
        progress = spec_writer.get_progress()
        st.markdown("**Specification Progress:**")

        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Requirements", progress["requirements_count"])
        with col2:
            st.metric("Components", progress["components_count"])
        with col3:
            st.metric("Constraints", progress["constraints_count"])


def render_active_project(status: DaemonStatus):
    """Render the dashboard for an active project."""
    # Phase indicator
    phase_colors = {
        "idle": "gray",
        "planning": "blue",
        "building": "cyan",
        "reviewing": "orange",
        "paused": "yellow",
        "complete": "green",
        "failed": "red",
    }

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        phase_emoji = {
            "idle": "⏸️",
            "planning": "📋",
            "building": "🔨",
            "reviewing": "🔍",
            "paused": "⏸️",
            "complete": "✅",
            "failed": "❌",
        }.get(status.phase, "❓")
        st.metric(
            "Phase",
            f"{phase_emoji} {status.phase.upper()}",
            help="Current orchestration phase",
        )

    with col2:
        progress = f"{status.steps_completed}/{status.steps_total}"
        pct = (status.steps_completed / status.steps_total * 100) if status.steps_total > 0 else 0
        st.metric("Progress", progress, f"{pct:.0f}%")

    with col3:
        st.metric(
            "Current Step",
            status.current_step or "—",
            help="Step currently being processed",
        )

    with col4:
        esc_delta = "⚠️ blocking" if status.pending_escalations > 0 else None
        st.metric(
            "Escalations",
            status.pending_escalations,
            esc_delta,
            delta_color="inverse" if status.pending_escalations > 0 else "off",
        )

    # Progress bar
    if status.steps_total > 0:
        st.progress(status.steps_completed / status.steps_total)
    else:
        st.progress(0)

    st.divider()

    # Control buttons
    col1, col2, col3, col4 = st.columns(4)

    client = get_client()

    with col1:
        if status.phase in ["building", "reviewing"]:
            if st.button("⏸️ Pause", use_container_width=True):
                if client.pause():
                    st.success("Pause signal sent")
                else:
                    st.error("Failed to pause")
        elif status.phase == "idle":
            if st.button("🚀 New Build", use_container_width=True):
                st.session_state.show_start_dialog = True

    with col2:
        if status.phase == "paused":
            if st.button("▶️ Resume", use_container_width=True):
                if client.resume():
                    st.success("Resume signal sent")
                else:
                    st.error("Failed to resume")

    with col3:
        pass  # Reserved for future controls

    with col4:
        if st.button("🔄 Refresh", use_container_width=True):
            st.rerun()

    # Start dialog
    if st.session_state.get("show_start_dialog"):
        with st.expander("Start New Build", expanded=True):
            spec_source = st.radio("Specification Source", ["Upload File", "Paste Content"], key="new_build_source")

            if spec_source == "Upload File":
                uploaded_file = st.file_uploader(
                    "Choose a specification file",
                    type=["md", "markdown", "txt"],
                    key="new_build_file",
                )
                if uploaded_file is not None:
                    spec_content = uploaded_file.read().decode("utf-8")
                    with st.expander("Preview", expanded=False):
                        st.markdown(spec_content[:500] + "..." if len(spec_content) > 500 else spec_content)

                    if st.button("Start Build", key="start_build_file"):
                        if client.start(spec_content=spec_content):
                            st.success("Orchestration started!")
                            st.session_state.show_start_dialog = False
                            st.rerun()
                        else:
                            st.error("Failed to start")
            else:
                spec_content = st.text_area("Paste specification", height=300, key="new_build_paste")
                if st.button("Start Build", key="start_build_paste"):
                    if spec_content and client.start(spec_content=spec_content):
                        st.success("Orchestration started!")
                        st.session_state.show_start_dialog = False
                        st.rerun()
                    else:
                        st.error("Failed to start")

    # Escalations preview
    if status.pending_escalations > 0:
        st.divider()
        st.subheader("⚠️ Pending Escalations")

        escalations = client.get_escalations()
        for esc in escalations[:3]:
            urgency_icon = {"high": "🔴", "medium": "🟡", "low": "⚪"}.get(esc.urgency, "⚪")
            with st.container():
                st.markdown(f"**{urgency_icon} {esc.id}**: {esc.question}")
                st.caption(f"Step: {esc.step_id} | Type: {esc.type}")

        if len(escalations) > 3:
            st.info(f"+ {len(escalations) - 3} more escalations")

        if st.button("View All Escalations"):
            st.session_state.page = "Escalations"
            st.rerun()


def render_work_tree(status: DaemonStatus):
    """Render the work tree view showing step progress."""
    st.title("Work Tree")

    client = get_client()
    steps = client.get_progress()

    if not steps:
        st.info("No build steps yet. Start a build to see progress.")
        return

    for step in steps:
        status_icons = {
            "pending": "⏳",
            "in_progress": "🔨",
            "review": "🔍",
            "completed": "✅",
            "failed": "❌",
        }
        icon = status_icons.get(step.status, "❓")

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


def render_escalations(status: DaemonStatus):
    """Render the escalations view."""
    st.title("Escalations")

    client = get_client()
    escalations = client.get_escalations()

    if not escalations:
        st.success("No pending escalations!")
        return

    for esc in escalations:
        urgency_colors = {"high": "red", "medium": "orange", "low": "gray"}
        urgency_color = urgency_colors.get(esc.urgency, "gray")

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

            st.markdown("**Options:**")

            selected_option = None
            for i, opt in enumerate(esc.options):
                col1, col2 = st.columns([3, 1])
                with col1:
                    st.markdown(f"**{opt.get('label', f'Option {i}')}**: {opt.get('description', '')}")
                with col2:
                    if st.button("Select", key=f"esc_{esc.id}_opt_{i}"):
                        selected_option = opt.get("id", str(i))

            if selected_option:
                rationale = st.text_input("Rationale (optional)", key=f"rationale_{esc.id}")
                if st.button("Confirm Resolution", key=f"resolve_{esc.id}"):
                    if client.resolve_escalation(esc.id, selected_option, rationale or None):
                        st.success(f"Resolved {esc.id}")
                        st.rerun()
                    else:
                        st.error("Failed to resolve escalation")

            st.divider()


def render_metrics(status: DaemonStatus):
    """Render the metrics view."""
    st.title("Metrics")

    client = get_client()
    metrics = client.get_metrics()

    # Summary metrics
    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("Total Tokens", f"{metrics.total_input_tokens + metrics.total_output_tokens:,}")
        st.caption(f"In: {metrics.total_input_tokens:,} | Out: {metrics.total_output_tokens:,}")

    with col2:
        st.metric("Estimated Cost", f"${metrics.total_cost:.2f}")

    with col3:
        if status.steps_completed > 0:
            avg_cost = metrics.total_cost / status.steps_completed
            st.metric("Cost per Step", f"${avg_cost:.2f}")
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


def render_history(status: DaemonStatus):
    """Render the history view."""
    st.title("Build History")

    client = get_client()
    history = client.get_history(limit=100)

    nodes = history.get("nodes", [])

    if not nodes:
        st.info("No history recorded yet.")
        return

    # Sort by timestamp descending
    nodes = sorted(nodes, key=lambda n: n.get("timestamp", ""), reverse=True)

    # Display as timeline
    for node in nodes[:50]:
        node_type = node.get("type", "unknown")
        step_id = node.get("step_id", "-")
        timestamp = node.get("timestamp", "")[:19]

        type_icons = {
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
        }
        icon = type_icons.get(node_type, "•")

        col1, col2, col3 = st.columns([1, 2, 2])

        with col1:
            st.text(timestamp)
        with col2:
            st.markdown(f"{icon} **{node_type.replace('_', ' ').title()}**")
        with col3:
            if step_id != "-":
                st.text(f"Step: {step_id}")


def render_settings(status: DaemonStatus):
    """Render the settings view."""
    st.title("Settings")

    client = get_client()
    config = client.get_config()

    if not config:
        st.info("Unable to load configuration from daemon.")
        return

    st.subheader("Project")
    st.json({
        "project_id": config.get("project_id", "N/A"),
    })

    if models := config.get("models"):
        st.subheader("Models")
        st.json(models)

    if ci := config.get("ci"):
        st.subheader("CI/CD")
        st.json(ci)

    if batching := config.get("batching"):
        st.subheader("Batching")
        st.json(batching)


def main():
    """Main entry point for the Streamlit app."""
    # Initialize session state
    if "page" not in st.session_state:
        st.session_state.page = "Dashboard"

    # Render sidebar and get status
    status = render_sidebar()

    # Render selected page
    page = st.session_state.page

    if page == "Dashboard":
        render_dashboard(status)
    elif page == "Create Spec":
        render_create_spec(status)
    elif page == "Work Tree":
        render_work_tree(status)
    elif page == "Escalations":
        render_escalations(status)
    elif page == "Metrics":
        render_metrics(status)
    elif page == "History":
        render_history(status)
    elif page == "Settings":
        render_settings(status)

    # Auto-refresh at the END of rendering (so page shows first)
    if st.session_state.get("auto_refresh", False):
        time.sleep(st.session_state.get("refresh_interval", 5))
        st.rerun()


if __name__ == "__main__":
    main()
