"""
Zen BrowserSync — Native Messaging Host

This script runs as a native messaging host for the Zen BrowserSync
browser extension. It handles commands from the extension via stdin/stdout
using Firefox's native messaging protocol (4-byte length prefix + JSON).

Commands:
  - get_status: Returns profile info, session summary, and Drive status
  - export: Reads the session backup and uploads to Google Drive
  - import: Downloads from Google Drive and writes a new session file
  - authenticate: Triggers Google Drive OAuth flow
"""

import sys
import json
import struct
import os
import shutil
import time
import traceback
import configparser
from pathlib import Path
from datetime import datetime

# Add this directory to path for imports
sys.path.insert(0, str(Path(__file__).parent))

import session_codec
import gdrive


# ──────────────────────────────────────────────────────────────────
# Profile Discovery
# ──────────────────────────────────────────────────────────────────

def find_zen_profile() -> Path:
    """
    Auto-detect the Zen Browser default profile directory.
    
    Reads profiles.ini from the Zen app data directory and finds
    the default profile path.
    
    Returns:
        Path to the profile directory
        
    Raises:
        FileNotFoundError: If Zen Browser profile can't be found
    """
    if sys.platform == 'win32':
        zen_root = Path(os.environ.get('APPDATA', '')) / 'zen'
    elif sys.platform == 'darwin':
        zen_root = Path.home() / 'Library' / 'Application Support' / 'zen'
    else:
        zen_root = Path.home() / '.zen'
    
    profiles_ini = zen_root / 'profiles.ini'
    
    if not profiles_ini.exists():
        raise FileNotFoundError(
            f"Zen Browser profiles.ini not found at {profiles_ini}. "
            "Is Zen Browser installed?"
        )
    
    config = configparser.ConfigParser()
    config.read(str(profiles_ini))
    
    # Priority 1: Look for Profile sections with Default=1
    # This is the user's explicitly chosen default profile
    for section in config.sections():
        if section.startswith('Profile'):
            is_default = config.getint(section, 'Default', fallback=0)
            if not is_default:
                continue
            is_relative = config.getint(section, 'IsRelative', fallback=1)
            path_value = config.get(section, 'Path', fallback=None)
            if path_value:
                if is_relative:
                    profile_path = zen_root / path_value
                else:
                    profile_path = Path(path_value)
                if profile_path.exists():
                    return profile_path
    
    # Priority 2: Look for Install* sections
    for section in config.sections():
        if section.startswith('Install'):
            rel_path = config.get(section, 'Default', fallback=None)
            if rel_path:
                profile_path = zen_root / rel_path
                if profile_path.exists():
                    return profile_path
    
    # Priority 3: Any Profile section that exists on disk
    for section in config.sections():
        if section.startswith('Profile'):
            is_relative = config.getint(section, 'IsRelative', fallback=1)
            path_value = config.get(section, 'Path', fallback=None)
            if path_value:
                if is_relative:
                    profile_path = zen_root / path_value
                else:
                    profile_path = Path(path_value)
                if profile_path.exists():
                    return profile_path
    
    raise FileNotFoundError("Could not find a valid Zen Browser profile directory.")


def find_latest_backup(profile_path: Path) -> Path:
    """
    Find the most recent session backup file that's safe to read
    while the browser is running.
    
    Priority:
    1. zen-sessions-backup/recovery.baklz4 (most recent)
    2. zen-sessions-backup/clean.jsonlz4
    3. Latest timestamped backup
    
    Returns:
        Path to the backup file
    """
    backup_dir = profile_path / 'zen-sessions-backup'
    
    if not backup_dir.exists():
        raise FileNotFoundError(
            f"No session backup directory found at {backup_dir}"
        )
    
    # Prefer recovery.baklz4 (most up-to-date)
    recovery = backup_dir / 'recovery.baklz4'
    if recovery.exists():
        return recovery
    
    # Fallback to clean.jsonlz4
    clean = backup_dir / 'clean.jsonlz4'
    if clean.exists():
        return clean
    
    # Find latest timestamped backup
    backups = sorted(
        backup_dir.glob('zen-sessions-*.jsonlz4'),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )
    
    if backups:
        return backups[0]
    
    raise FileNotFoundError("No session backup files found.")


# ──────────────────────────────────────────────────────────────────
# Native Messaging Protocol
# ──────────────────────────────────────────────────────────────────

def read_message():
    """Read a message from stdin using the native messaging protocol."""
    # Read 4-byte message length
    raw_length = sys.stdin.buffer.read(4)
    if not raw_length or len(raw_length) < 4:
        return None
    
    message_length = struct.unpack('=I', raw_length)[0]
    
    # Read the message body
    message_bytes = sys.stdin.buffer.read(message_length)
    return json.loads(message_bytes.decode('utf-8'))


def send_message(message: dict):
    """Send a message to stdout using the native messaging protocol."""
    encoded = json.dumps(message, ensure_ascii=False).encode('utf-8')
    length = struct.pack('=I', len(encoded))
    
    sys.stdout.buffer.write(length)
    sys.stdout.buffer.write(encoded)
    sys.stdout.buffer.flush()


# ──────────────────────────────────────────────────────────────────
# Command Handlers
# ──────────────────────────────────────────────────────────────────

def handle_get_status():
    """
    Return current status: profile info, session summary, Drive status.
    """
    result = {
        'action': 'get_status_response',
        'success': True,
    }
    
    try:
        # Profile info
        profile_path = find_zen_profile()
        result['profile_path'] = str(profile_path)
        
        # Session summary from latest backup
        backup_path = find_latest_backup(profile_path)
        result['backup_path'] = str(backup_path)
        result['backup_modified'] = datetime.fromtimestamp(
            backup_path.stat().st_mtime
        ).isoformat()
        result['backup_size'] = backup_path.stat().st_size
        
        # Decode and summarize
        session = session_codec.decode_mozlz4(str(backup_path))
        result['session_summary'] = session_codec.get_session_summary(session)
        
    except Exception as e:
        result['profile_error'] = str(e)
    
    try:
        # Google Drive status
        result['drive_status'] = gdrive.get_sync_status()
    except Exception as e:
        result['drive_status'] = {
            'authenticated': False,
            'error': str(e)
        }
    
    return result


def handle_export():
    """
    Export: read the latest session backup and upload to Google Drive.
    """
    try:
        profile_path = find_zen_profile()
        backup_path = find_latest_backup(profile_path)
        
        # Get session summary for the response
        session = session_codec.decode_mozlz4(str(backup_path))
        summary = session_codec.get_session_summary(session)
        
        # Upload the raw backup file to Google Drive
        upload_result = gdrive.upload_session(str(backup_path))
        
        return {
            'action': 'export_response',
            'success': True,
            'session_summary': summary,
            'upload': upload_result,
            'source_file': str(backup_path),
            'timestamp': datetime.now().isoformat(),
        }
        
    except Exception as e:
        return {
            'action': 'export_response',
            'success': False,
            'error': str(e),
            'traceback': traceback.format_exc(),
        }


def handle_import():
    """
    Import: download from Google Drive and write as the session file.
    
    The browser should be restarted after import for changes to take effect.
    """
    try:
        profile_path = find_zen_profile()
        session_file = profile_path / 'zen-sessions.jsonlz4'
        
        # Create a backup of the current session file
        if session_file.exists():
            backup_name = f"zen-sessions-pre-import-{int(time.time())}.jsonlz4"
            backup_dest = profile_path / 'zen-sessions-backup' / backup_name
            shutil.copy2(str(session_file), str(backup_dest))
        
        # Download from Google Drive to a temp file first
        temp_file = profile_path / 'zen-sessions-import-temp.jsonlz4'
        download_result = gdrive.download_session(str(temp_file))
        
        # Validate the downloaded file
        try:
            session = session_codec.decode_mozlz4(str(temp_file))
            summary = session_codec.get_session_summary(session)
        except Exception as e:
            # Clean up invalid file
            temp_file.unlink(missing_ok=True)
            return {
                'action': 'import_response',
                'success': False,
                'error': f"Downloaded file is invalid: {e}",
            }
        
        # Replace the session file
        if session_file.exists():
            session_file.unlink()
        temp_file.rename(session_file)
        
        return {
            'action': 'import_response',
            'success': True,
            'session_summary': summary,
            'download': download_result,
            'target_file': str(session_file),
            'timestamp': datetime.now().isoformat(),
            'message': 'Import successful. Please restart Zen Browser to load the new session.',
        }
        
    except Exception as e:
        return {
            'action': 'import_response',
            'success': False,
            'error': str(e),
            'traceback': traceback.format_exc(),
        }


def handle_authenticate():
    """
    Trigger the Google Drive OAuth authentication flow.
    Opens a browser window for the user to sign in.
    """
    try:
        # This will open a browser window for OAuth consent
        service = gdrive.get_drive_service()
        
        # Verify by checking Drive access
        about = service.about().get(fields='user').execute()
        user_email = about.get('user', {}).get('emailAddress', 'unknown')
        
        return {
            'action': 'auth_response',
            'success': True,
            'email': user_email,
            'message': f'Authenticated as {user_email}',
        }
        
    except Exception as e:
        return {
            'action': 'auth_response',
            'success': False,
            'error': str(e),
        }


def _extract_essential_tab_data(session):
    """
    Extract only the essential data needed for live import.
    
    Returns a compact representation: spaces + tab URLs/titles/workspace assignments.
    This keeps the message well under native messaging's ~1MB limit.
    """
    tabs = session.get('tabs', [])
    spaces = session.get('spaces', [])
    folders = session.get('folders', [])
    
    # Build space UUID -> name lookup
    space_names = {s['uuid']: s['name'] for s in spaces}
    
    # Extract essential tab info
    essential_tabs = []
    for tab in tabs:
        entries = tab.get('entries', [])
        if not entries:
            continue
        
        # Get the current entry using the session index (1-indexed)
        # index points to the currently active history entry, NOT always the last one
        index = tab.get('index', len(entries))
        if index < 1 or index > len(entries):
            index = len(entries)
        current = entries[index - 1]
        url = current.get('url', '')
        
        # Skip internal pages
        if not url or url.startswith('about:') or url.startswith('chrome:'):
            continue
        
        essential_tabs.append({
            'url': url,
            'title': current.get('title', ''),
            'pinned': tab.get('pinned', False),
            'workspace': tab.get('zenWorkspace', ''),
            'groupId': tab.get('groupId', ''),
        })
    
    # Compact space info
    essential_spaces = []
    for s in spaces:
        essential_spaces.append({
            'uuid': s['uuid'],
            'name': s['name'],
            'icon': s.get('icon', None),
            'containerTabId': s.get('containerTabId', 0),
            'position': s.get('position', 0),
        })
    
    return {
        'spaces': essential_spaces,
        'tabs': essential_tabs,
        'folders': [
            {
                'id': f.get('id', ''),
                'name': f.get('name', ''),
                'workspaceId': f.get('workspaceId', ''),
                'pinned': f.get('pinned', False),
                'collapsed': f.get('collapsed', False),
                'saveOnWindowClose': f.get('saveOnWindowClose', False),
            }
            for f in folders
        ],
    }


def handle_get_session_data():
    """
    Return essential tab/workspace data from the local session backup.
    Used for live import (deduplication + workspace creation).
    """
    try:
        profile_path = find_zen_profile()
        backup_path = find_latest_backup(profile_path)
        
        session = session_codec.decode_mozlz4(str(backup_path))
        data = _extract_essential_tab_data(session)
        
        return {
            'action': 'get_session_data_response',
            'success': True,
            'session_data': data,
            'source': str(backup_path),
        }
        
    except Exception as e:
        return {
            'action': 'get_session_data_response',
            'success': False,
            'error': str(e),
            'traceback': traceback.format_exc(),
        }


def handle_get_drive_session_data():
    """
    Download the session file from Google Drive and return essential
    tab/workspace data for live import.
    """
    try:
        profile_path = find_zen_profile()
        
        # Download to a temp file
        temp_file = profile_path / 'zen-sync-temp-download.jsonlz4'
        download_result = gdrive.download_session(str(temp_file))
        
        # Decode and extract essential data
        session = session_codec.decode_mozlz4(str(temp_file))
        data = _extract_essential_tab_data(session)
        
        # Clean up temp file
        temp_file.unlink(missing_ok=True)
        
        return {
            'action': 'get_drive_session_data_response',
            'success': True,
            'session_data': data,
            'drive_info': download_result,
        }
        
    except Exception as e:
        return {
            'action': 'get_drive_session_data_response',
            'success': False,
            'error': str(e),
            'traceback': traceback.format_exc(),
        }


# ──────────────────────────────────────────────────────────────────
# Main Loop
# ──────────────────────────────────────────────────────────────────

COMMAND_HANDLERS = {
    'get_status': handle_get_status,
    'export': handle_export,
    'import': handle_import,
    'authenticate': handle_authenticate,
    'get_session_data': handle_get_session_data,
    'get_drive_session_data': handle_get_drive_session_data,
}


def main():
    """Main message processing loop."""
    # On Windows, set stdin/stdout to binary mode
    if sys.platform == 'win32':
        import msvcrt
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    
    while True:
        message = read_message()
        if message is None:
            break
        
        action = message.get('action', '')
        handler = COMMAND_HANDLERS.get(action)
        
        if handler:
            response = handler()
        else:
            response = {
                'action': 'error',
                'success': False,
                'error': f"Unknown action: {action}",
                'available_actions': list(COMMAND_HANDLERS.keys()),
            }
        
        send_message(response)


if __name__ == '__main__':
    main()
