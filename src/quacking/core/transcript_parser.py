"""
Transcript Parser for Quacking.

Reads per-invocation transcript files and the manifest index to provide
structured access to agent prompts and responses, organized by step/subtask.

Supports both:
- New per-invocation files (.quacking/transcripts/<step>/<phase>/<NNN>_<agent>.md)
- Legacy monolith files (.quacking/transcripts/transcript_*.md) for backward compat
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass
class TranscriptEntry:
    """A single prompt or response entry from a transcript file."""

    timestamp: datetime
    agent_type: str
    direction: str  # "PROMPT" or "RESPONSE"
    step_id: str | None
    phase: str | None
    tokens: int | None
    content: str
    system_prompt: str | None = None
    subtask_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "agent_type": self.agent_type,
            "direction": self.direction,
            "step_id": self.step_id,
            "phase": self.phase,
            "subtask_id": self.subtask_id,
            "tokens": self.tokens,
            "content": self.content,
            "system_prompt": self.system_prompt,
        }


@dataclass
class Invocation:
    """A prompt/response pair representing one agent invocation."""

    prompt: TranscriptEntry
    response: TranscriptEntry | None
    agent_type: str
    step_id: str | None
    phase: str | None
    subtask_id: str | None
    started_at: datetime
    completed_at: datetime | None
    prompt_tokens: int | None
    response_tokens: int | None
    file_path: str | None = None

    @property
    def duration_seconds(self) -> float | None:
        """Duration of the invocation in seconds."""
        if self.completed_at and self.started_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None

    @property
    def total_tokens(self) -> int:
        """Total tokens used in this invocation."""
        total = 0
        if self.prompt_tokens:
            total += self.prompt_tokens
        if self.response_tokens:
            total += self.response_tokens
        return total

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "agent_type": self.agent_type,
            "step_id": self.step_id,
            "phase": self.phase,
            "subtask_id": self.subtask_id,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_seconds": self.duration_seconds,
            "prompt_tokens": self.prompt_tokens,
            "response_tokens": self.response_tokens,
            "total_tokens": self.total_tokens,
            "file_path": self.file_path,
            "prompt": self.prompt.to_dict(),
            "response": self.response.to_dict() if self.response else None,
        }


# =========================================================================
# MANIFEST-BASED ACCESS (new per-invocation file format)
# =========================================================================


def parse_manifest(transcripts_dir: Path) -> list[dict[str, Any]]:
    """
    Read the manifest.jsonl index for fast lookups.

    Returns:
        List of manifest entries sorted by sequence number (oldest first)
    """
    manifest_path = transcripts_dir / "manifest.jsonl"
    if not manifest_path.exists():
        return []

    entries: list[dict[str, Any]] = []
    try:
        with open(manifest_path) as f:
            for line in f:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
    except Exception:
        return []

    entries.sort(key=lambda e: e.get("seq", 0))
    return entries


# Regex patterns for parsing per-invocation markdown files
_METADATA_PATTERN = re.compile(r"- \*\*(.+?)\*\*:\s*(.+)")
_SECTION_PATTERN = re.compile(r"^## (.+)$", re.MULTILINE)


def read_invocation_file(path: Path) -> Invocation | None:
    """
    Parse a single per-invocation markdown file into an Invocation.

    Expected format:
        # agent @ step / phase / subtask  [#NNN]
        - **Timestamp**: ...
        - **Input Tokens**: ...
        - **Output Tokens**: ...
        ## System Prompt
        (text)
        ## Prompt
        (text)
        ## Response
        (text)
    """
    if not path.exists():
        return None

    try:
        content = path.read_text(encoding="utf-8")
    except Exception:
        return None

    # Parse metadata
    metadata: dict[str, str] = {}
    for match in _METADATA_PATTERN.finditer(content):
        metadata[match.group(1)] = match.group(2).strip()

    timestamp = datetime.now()
    if "Timestamp" in metadata:
        try:
            timestamp = datetime.fromisoformat(metadata["Timestamp"])
        except ValueError:
            pass

    input_tokens = int(metadata.get("Input Tokens", "0"))
    output_tokens = int(metadata.get("Output Tokens", "0"))

    # Split by ## sections
    sections: dict[str, str] = {}
    section_starts = list(_SECTION_PATTERN.finditer(content))
    for idx, match in enumerate(section_starts):
        name = match.group(1).strip()
        start = match.end()
        end = section_starts[idx + 1].start() if idx + 1 < len(section_starts) else len(content)
        sections[name] = content[start:end].strip()

    prompt_text = sections.get("Prompt", "")
    response_text = sections.get("Response", "")
    system_prompt = sections.get("System Prompt")

    # Infer agent type from filename (NNN_agenttype.md)
    agent_type = path.stem.split("_", 1)[1] if "_" in path.stem else "unknown"

    # Infer step/phase/subtask from directory structure
    # e.g., step-01/execute/sub-1/001_builder.md
    step_id: str | None = None
    phase: str | None = None
    subtask_id: str | None = None

    prompt_entry = TranscriptEntry(
        timestamp=timestamp,
        agent_type=agent_type,
        direction="PROMPT",
        step_id=step_id,
        phase=phase,
        subtask_id=subtask_id,
        tokens=input_tokens,
        content=prompt_text,
        system_prompt=system_prompt,
    )

    response_entry = TranscriptEntry(
        timestamp=timestamp,
        agent_type=agent_type,
        direction="RESPONSE",
        step_id=step_id,
        phase=phase,
        subtask_id=subtask_id,
        tokens=output_tokens,
        content=response_text,
    )

    return Invocation(
        prompt=prompt_entry,
        response=response_entry,
        agent_type=agent_type,
        step_id=step_id,
        phase=phase,
        subtask_id=subtask_id,
        started_at=timestamp,
        completed_at=timestamp,
        prompt_tokens=input_tokens,
        response_tokens=output_tokens,
        file_path=str(path),
    )


def _read_invocation_from_manifest(
    transcripts_dir: Path, entry: dict[str, Any]
) -> Invocation | None:
    """Read an invocation file using manifest metadata for step/phase/subtask."""
    file_path = transcripts_dir / entry["file"]
    inv = read_invocation_file(file_path)
    if inv is None:
        return None

    # Override with manifest metadata (authoritative source)
    inv.step_id = entry.get("step_id")
    inv.phase = entry.get("phase")
    inv.subtask_id = entry.get("subtask_id")
    inv.prompt.step_id = inv.step_id
    inv.prompt.phase = inv.phase
    inv.prompt.subtask_id = inv.subtask_id
    if inv.response:
        inv.response.step_id = inv.step_id
        inv.response.phase = inv.phase
        inv.response.subtask_id = inv.subtask_id
    inv.file_path = entry["file"]

    return inv


def get_invocations_for_step(transcripts_dir: Path, step_id: str) -> list[Invocation]:
    """
    Get all invocations for a specific step.

    Uses manifest.jsonl if available, falls back to legacy monolith parsing.

    Args:
        transcripts_dir: Directory containing transcript files
        step_id: The step ID to filter by

    Returns:
        List of Invocation objects matching the step, oldest first
    """
    manifest = parse_manifest(transcripts_dir)
    if manifest:
        matching = [e for e in manifest if e.get("step_id") == step_id]
        invocations = []
        for entry in matching:
            inv = _read_invocation_from_manifest(transcripts_dir, entry)
            if inv:
                invocations.append(inv)
        return invocations

    # Fallback to legacy monolith
    entries = _get_legacy_entries_for_step(transcripts_dir, step_id)
    return _group_legacy_entries(entries)


def get_invocations_for_subtask(
    transcripts_dir: Path, step_id: str, subtask_id: str
) -> list[Invocation]:
    """
    Get all invocations for a specific subtask within a step.

    Args:
        transcripts_dir: Directory containing transcript files
        step_id: The step ID to filter by
        subtask_id: The subtask ID to filter by

    Returns:
        List of Invocation objects, oldest first
    """
    manifest = parse_manifest(transcripts_dir)
    matching = [
        e for e in manifest if e.get("step_id") == step_id and e.get("subtask_id") == subtask_id
    ]
    invocations = []
    for entry in matching:
        inv = _read_invocation_from_manifest(transcripts_dir, entry)
        if inv:
            invocations.append(inv)
    return invocations


def get_all_invocations(transcripts_dir: Path) -> list[Invocation]:
    """
    Get all invocations from the manifest.

    Returns:
        List of all Invocation objects, oldest first
    """
    manifest = parse_manifest(transcripts_dir)
    if manifest:
        invocations = []
        for entry in manifest:
            inv = _read_invocation_from_manifest(transcripts_dir, entry)
            if inv:
                invocations.append(inv)
        return invocations

    # Fallback to legacy monolith
    entries = _get_all_legacy_entries(transcripts_dir)
    return _group_legacy_entries(entries)


# =========================================================================
# LEGACY MONOLITH FILE SUPPORT (backward compatibility)
# =========================================================================

# Regex patterns for parsing old-format transcript entries
ENTRY_DELIMITER = "=" * 80
HEADER_PATTERN = re.compile(
    r"\[(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)\]\s+(\w+)\s+-\s+(PROMPT|RESPONSE)(?:\s*\(BATCH\))?"
)
STEP_PATTERN = re.compile(r"Step:\s+([^\s|]+)(?:\s*\|\s*Phase:\s+(\w+))?")
TOKENS_PATTERN = re.compile(r"Tokens:\s+(\d+)")
SYSTEM_PROMPT_START = "--- SYSTEM PROMPT ---"
SYSTEM_PROMPT_END = "--- END SYSTEM PROMPT ---"


def parse_transcript_file(path: Path) -> list[TranscriptEntry]:
    """
    Parse a legacy monolith transcript markdown file into structured entries.

    Args:
        path: Path to the transcript file

    Returns:
        List of TranscriptEntry objects, newest first
    """
    if not path.exists():
        return []

    try:
        content = path.read_text(encoding="utf-8")
    except Exception:
        return []

    entries: list[TranscriptEntry] = []
    sections = content.split(ENTRY_DELIMITER)

    i = 1
    while i < len(sections) - 1:
        header_section = sections[i].strip()
        content_section = sections[i + 1] if i + 1 < len(sections) else ""

        header_match = HEADER_PATTERN.search(header_section)
        if not header_match:
            i += 1
            continue

        timestamp_str = header_match.group(1)
        agent_type = header_match.group(2).lower()
        direction = header_match.group(3)

        try:
            timestamp = datetime.fromisoformat(timestamp_str)
        except ValueError:
            i += 1
            continue

        step_id: str | None = None
        phase: str | None = None
        step_match = STEP_PATTERN.search(header_section)
        if step_match:
            step_id = step_match.group(1)
            phase = step_match.group(2)

        tokens: int | None = None
        tokens_match = TOKENS_PATTERN.search(header_section)
        if tokens_match:
            tokens = int(tokens_match.group(1))

        content_text = content_section.strip()

        system_prompt: str | None = None
        if SYSTEM_PROMPT_START in content_text:
            start_idx = content_text.find(SYSTEM_PROMPT_START)
            end_idx = content_text.find(SYSTEM_PROMPT_END)
            if start_idx != -1 and end_idx != -1:
                system_prompt = content_text[start_idx + len(SYSTEM_PROMPT_START) : end_idx].strip()
                content_text = (
                    content_text[:start_idx] + content_text[end_idx + len(SYSTEM_PROMPT_END) :]
                ).strip()

        entries.append(
            TranscriptEntry(
                timestamp=timestamp,
                agent_type=agent_type,
                direction=direction,
                step_id=step_id,
                phase=phase,
                tokens=tokens,
                content=content_text,
                system_prompt=system_prompt,
            )
        )

        i += 2

    entries.sort(key=lambda e: e.timestamp, reverse=True)
    return entries


def _get_legacy_entries_for_step(transcripts_dir: Path, step_id: str) -> list[TranscriptEntry]:
    """Get entries from legacy monolith files for a step."""
    if not transcripts_dir.exists():
        return []

    entries: list[TranscriptEntry] = []
    transcript_files = sorted(
        transcripts_dir.glob("transcript_*.md"),
        key=lambda p: p.name,
        reverse=True,
    )

    for transcript_file in transcript_files:
        for entry in parse_transcript_file(transcript_file):
            if entry.step_id == step_id:
                entries.append(entry)

    entries.sort(key=lambda e: e.timestamp, reverse=True)
    return entries


def _get_all_legacy_entries(transcripts_dir: Path) -> list[TranscriptEntry]:
    """Get all entries from legacy monolith files."""
    if not transcripts_dir.exists():
        return []

    entries: list[TranscriptEntry] = []
    transcript_files = sorted(
        transcripts_dir.glob("transcript_*.md"),
        key=lambda p: p.name,
        reverse=True,
    )

    for transcript_file in transcript_files:
        entries.extend(parse_transcript_file(transcript_file))

    entries.sort(key=lambda e: e.timestamp, reverse=True)
    return entries


def _group_legacy_entries(entries: list[TranscriptEntry]) -> list[Invocation]:
    """Group legacy transcript entries into invocations."""
    invocations: list[Invocation] = []
    sorted_entries = sorted(entries, key=lambda e: e.timestamp)

    prompts_matched: set[int] = set()
    responses_matched: set[int] = set()

    for i, entry in enumerate(sorted_entries):
        if entry.direction != "PROMPT" or i in prompts_matched:
            continue

        matching_response: TranscriptEntry | None = None
        response_idx: int | None = None

        for j in range(i + 1, len(sorted_entries)):
            candidate = sorted_entries[j]
            if j in responses_matched:
                continue
            if candidate.direction != "RESPONSE":
                continue
            if candidate.agent_type != entry.agent_type:
                continue
            if candidate.step_id != entry.step_id:
                continue
            matching_response = candidate
            response_idx = j
            break

        prompts_matched.add(i)
        if response_idx is not None:
            responses_matched.add(response_idx)

        invocations.append(
            Invocation(
                prompt=entry,
                response=matching_response,
                agent_type=entry.agent_type,
                step_id=entry.step_id,
                phase=entry.phase or (matching_response.phase if matching_response else None),
                subtask_id=entry.subtask_id,
                started_at=entry.timestamp,
                completed_at=matching_response.timestamp if matching_response else None,
                prompt_tokens=entry.tokens,
                response_tokens=matching_response.tokens if matching_response else None,
            )
        )

    invocations.sort(key=lambda inv: inv.started_at, reverse=True)
    return invocations


# =========================================================================
# CONVENIENCE FUNCTIONS (work with both old and new formats)
# =========================================================================


def get_transcript_entries_for_step(transcripts_dir: Path, step_id: str) -> list[TranscriptEntry]:
    """
    Get all transcript entries for a step.

    Uses manifest if available, falls back to legacy monolith parsing.
    """
    manifest = parse_manifest(transcripts_dir)
    if manifest:
        matching = [e for e in manifest if e.get("step_id") == step_id]
        entries = []
        for m_entry in matching:
            inv = _read_invocation_from_manifest(transcripts_dir, m_entry)
            if inv:
                entries.append(inv.prompt)
                if inv.response:
                    entries.append(inv.response)
        entries.sort(key=lambda e: e.timestamp, reverse=True)
        return entries

    return _get_legacy_entries_for_step(transcripts_dir, step_id)


def get_all_transcript_entries(transcripts_dir: Path) -> list[TranscriptEntry]:
    """
    Get all transcript entries.

    Uses manifest if available, falls back to legacy monolith parsing.
    """
    manifest = parse_manifest(transcripts_dir)
    if manifest:
        entries = []
        for m_entry in manifest:
            inv = _read_invocation_from_manifest(transcripts_dir, m_entry)
            if inv:
                entries.append(inv.prompt)
                if inv.response:
                    entries.append(inv.response)
        entries.sort(key=lambda e: e.timestamp, reverse=True)
        return entries

    return _get_all_legacy_entries(transcripts_dir)


def get_latest_transcript_file(transcripts_dir: Path) -> Path | None:
    """
    Get the path to the most recent legacy transcript file.

    Deprecated: use parse_manifest() for the new format.
    """
    if not transcripts_dir.exists():
        return None

    transcript_files = sorted(
        transcripts_dir.glob("transcript_*.md"),
        key=lambda p: p.name,
        reverse=True,
    )

    return transcript_files[0] if transcript_files else None


def group_entries_into_invocations(entries: list[TranscriptEntry]) -> list[Invocation]:
    """Group transcript entries into invocations. Legacy compat wrapper."""
    return _group_legacy_entries(entries)
