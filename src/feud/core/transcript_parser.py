"""
Transcript Parser for Feud.

Parses markdown transcript files to extract prompt/response entries,
enabling the GUI to show agent conversations per build step.
"""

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

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "agent_type": self.agent_type,
            "direction": self.direction,
            "step_id": self.step_id,
            "phase": self.phase,
            "tokens": self.tokens,
            "content": self.content,
            "system_prompt": self.system_prompt,
        }


# Regex patterns for parsing transcript entries
ENTRY_DELIMITER = "=" * 80
# Match both "PROMPT" and "PROMPT (BATCH)", same for RESPONSE
HEADER_PATTERN = re.compile(
    r"\[(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)\]\s+(\w+)\s+-\s+(PROMPT|RESPONSE)(?:\s*\(BATCH\))?"
)
STEP_PATTERN = re.compile(r"Step:\s+([^\s|]+)(?:\s*\|\s*Phase:\s+(\w+))?")
TOKENS_PATTERN = re.compile(r"Tokens:\s+(\d+)")
SYSTEM_PROMPT_START = "--- SYSTEM PROMPT ---"
SYSTEM_PROMPT_END = "--- END SYSTEM PROMPT ---"


def parse_transcript_file(path: Path) -> list[TranscriptEntry]:
    """
    Parse a transcript markdown file into structured entries.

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

    # Split by delimiter (80 equal signs)
    sections = content.split(ENTRY_DELIMITER)

    # Process pairs of sections (header section + content section)
    i = 1  # Skip anything before first delimiter
    while i < len(sections) - 1:
        header_section = sections[i].strip()
        content_section = sections[i + 1] if i + 1 < len(sections) else ""

        # Parse header
        header_match = HEADER_PATTERN.search(header_section)
        if not header_match:
            i += 1
            continue

        timestamp_str = header_match.group(1)
        agent_type = header_match.group(2).lower()
        direction = header_match.group(3)

        # Parse timestamp
        try:
            # Handle optional microseconds
            if "." in timestamp_str:
                timestamp = datetime.fromisoformat(timestamp_str)
            else:
                timestamp = datetime.fromisoformat(timestamp_str)
        except ValueError:
            i += 1
            continue

        # Parse optional step/phase
        step_id: str | None = None
        phase: str | None = None
        step_match = STEP_PATTERN.search(header_section)
        if step_match:
            step_id = step_match.group(1)
            phase = step_match.group(2)

        # Parse optional tokens
        tokens: int | None = None
        tokens_match = TOKENS_PATTERN.search(header_section)
        if tokens_match:
            tokens = int(tokens_match.group(1))

        # Parse content section
        content_text = content_section.strip()

        # Extract system prompt if present
        system_prompt: str | None = None
        if SYSTEM_PROMPT_START in content_text:
            start_idx = content_text.find(SYSTEM_PROMPT_START)
            end_idx = content_text.find(SYSTEM_PROMPT_END)
            if start_idx != -1 and end_idx != -1:
                system_prompt = content_text[start_idx + len(SYSTEM_PROMPT_START) : end_idx].strip()
                # Remove system prompt block from content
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

        i += 2  # Move to next entry (skip content section)

    # Sort by timestamp, newest first
    entries.sort(key=lambda e: e.timestamp, reverse=True)

    return entries


def get_transcript_entries_for_step(transcripts_dir: Path, step_id: str) -> list[TranscriptEntry]:
    """
    Get all transcript entries for a specific step.

    Searches all transcript files in the directory and returns
    entries matching the given step_id.

    Args:
        transcripts_dir: Directory containing transcript files
        step_id: The step ID to filter by

    Returns:
        List of TranscriptEntry objects matching the step, newest first
    """
    if not transcripts_dir.exists():
        return []

    entries: list[TranscriptEntry] = []

    # Find all transcript files (sorted by name, newest first)
    transcript_files = sorted(
        transcripts_dir.glob("transcript_*.md"),
        key=lambda p: p.name,
        reverse=True,
    )

    for transcript_file in transcript_files:
        file_entries = parse_transcript_file(transcript_file)
        for entry in file_entries:
            if entry.step_id == step_id:
                entries.append(entry)

    # Re-sort all collected entries by timestamp
    entries.sort(key=lambda e: e.timestamp, reverse=True)

    return entries


def get_all_transcript_entries(transcripts_dir: Path) -> list[TranscriptEntry]:
    """
    Get all transcript entries from all files.

    Args:
        transcripts_dir: Directory containing transcript files

    Returns:
        List of all TranscriptEntry objects, newest first
    """
    if not transcripts_dir.exists():
        return []

    entries: list[TranscriptEntry] = []

    transcript_files = sorted(
        transcripts_dir.glob("transcript_*.md"),
        key=lambda p: p.name,
        reverse=True,
    )

    for transcript_file in transcript_files:
        file_entries = parse_transcript_file(transcript_file)
        entries.extend(file_entries)

    entries.sort(key=lambda e: e.timestamp, reverse=True)

    return entries


def get_latest_transcript_file(transcripts_dir: Path) -> Path | None:
    """
    Get the path to the most recent transcript file.

    Args:
        transcripts_dir: Directory containing transcript files

    Returns:
        Path to the latest transcript file, or None if no files exist
    """
    if not transcripts_dir.exists():
        return None

    transcript_files = sorted(
        transcripts_dir.glob("transcript_*.md"),
        key=lambda p: p.name,
        reverse=True,
    )

    return transcript_files[0] if transcript_files else None


@dataclass
class Invocation:
    """A prompt/response pair representing one agent invocation."""

    prompt: TranscriptEntry
    response: TranscriptEntry | None
    agent_type: str
    step_id: str | None
    phase: str | None
    started_at: datetime
    completed_at: datetime | None
    prompt_tokens: int | None
    response_tokens: int | None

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
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_seconds": self.duration_seconds,
            "prompt_tokens": self.prompt_tokens,
            "response_tokens": self.response_tokens,
            "total_tokens": self.total_tokens,
            "prompt": self.prompt.to_dict(),
            "response": self.response.to_dict() if self.response else None,
        }


def group_entries_into_invocations(entries: list[TranscriptEntry]) -> list[Invocation]:
    """
    Group transcript entries into invocation pairs (prompt + response).

    Assumes entries are sorted by timestamp (newest first).
    Pairs are matched by agent_type and step_id with timestamp proximity.

    Args:
        entries: List of TranscriptEntry objects, newest first

    Returns:
        List of Invocation objects, newest first
    """
    invocations: list[Invocation] = []

    # Sort by timestamp ascending for pairing
    sorted_entries = sorted(entries, key=lambda e: e.timestamp)

    # Find prompt entries and match with following response
    prompts_matched: set[int] = set()
    responses_matched: set[int] = set()

    for i, entry in enumerate(sorted_entries):
        if entry.direction != "PROMPT" or i in prompts_matched:
            continue

        # Look for matching response
        matching_response: TranscriptEntry | None = None
        response_idx: int | None = None

        for j in range(i + 1, len(sorted_entries)):
            candidate = sorted_entries[j]
            if j in responses_matched:
                continue
            if candidate.direction != "RESPONSE":
                continue
            # Must match agent type
            if candidate.agent_type != entry.agent_type:
                continue
            # Must match step_id (or both None)
            if candidate.step_id != entry.step_id:
                continue
            # Found a match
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
                started_at=entry.timestamp,
                completed_at=matching_response.timestamp if matching_response else None,
                prompt_tokens=entry.tokens,
                response_tokens=matching_response.tokens if matching_response else None,
            )
        )

    # Sort by started_at descending (newest first)
    invocations.sort(key=lambda inv: inv.started_at, reverse=True)

    return invocations


def get_invocations_for_step(transcripts_dir: Path, step_id: str) -> list[Invocation]:
    """
    Get all invocations for a specific step, grouped as prompt/response pairs.

    Args:
        transcripts_dir: Directory containing transcript files
        step_id: The step ID to filter by

    Returns:
        List of Invocation objects matching the step, newest first
    """
    entries = get_transcript_entries_for_step(transcripts_dir, step_id)
    return group_entries_into_invocations(entries)
