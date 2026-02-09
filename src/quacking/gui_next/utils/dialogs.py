"""Native file and folder dialog utilities."""

import platform
import subprocess


def open_folder_dialog() -> str | None:
    """Open a native folder selection dialog using AppleScript on macOS."""
    if platform.system() == "Darwin":
        # Use AppleScript on macOS
        script = """
        tell application "System Events"
            activate
            set theFolder to choose folder with prompt "Select Folder"
            return POSIX path of theFolder
        end tell
        """
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0 and result.stdout.strip():
                path = result.stdout.strip()
                # Remove trailing slash if present
                return path.rstrip("/")
            return None
        except Exception:
            return None
    else:
        # Fallback for other platforms - use zenity or kdialog if available
        try:
            result = subprocess.run(
                ["zenity", "--file-selection", "--directory"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except Exception:
            pass
        return None


def open_file_dialog(filetypes: list[tuple[str, str]] | None = None) -> str | None:
    """Open a native file selection dialog using AppleScript on macOS."""
    if platform.system() == "Darwin":
        # Use AppleScript on macOS
        script = """
        tell application "System Events"
            activate
            set theFile to choose file with prompt "Select File"
            return POSIX path of theFile
        end tell
        """
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
            return None
        except Exception:
            return None
    else:
        # Fallback for other platforms
        try:
            result = subprocess.run(
                ["zenity", "--file-selection"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except Exception:
            pass
        return None
