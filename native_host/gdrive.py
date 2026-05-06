"""
Google Drive integration for Zen BrowserSync.

Handles OAuth2 authentication and file upload/download using the
Google Drive API v3. Stores sync data as a single file in a dedicated
'ZenBrowserSync' folder on the user's Google Drive.
"""

import os
import io
import json
from pathlib import Path

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

# Only need access to files created by this app
SCOPES = ['https://www.googleapis.com/auth/drive.file']

SYNC_FOLDER_NAME = 'ZenBrowserSync'
SYNC_FILE_NAME = 'zen-session-sync.jsonlz4'

# Paths for credentials and token storage
# These are stored alongside the native host script
_HOST_DIR = Path(__file__).parent
CREDENTIALS_PATH = _HOST_DIR / 'credentials.json'
TOKEN_PATH = _HOST_DIR / 'token.json'


def get_drive_service():
    """
    Get an authenticated Google Drive service instance.
    
    On first run, opens a browser for OAuth consent.
    On subsequent runs, uses the saved token (refreshing if expired).
    
    Returns:
        Google Drive API service object
        
    Raises:
        FileNotFoundError: If credentials.json doesn't exist
    """
    if not CREDENTIALS_PATH.exists():
        raise FileNotFoundError(
            f"Google Drive credentials not found at {CREDENTIALS_PATH}. "
            "Please download your OAuth2 credentials from Google Cloud Console "
            "and save them as 'credentials.json' in the native_host folder."
        )
    
    creds = None
    
    # Load existing token
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    
    # If no valid credentials, authenticate
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_PATH), SCOPES
            )
            creds = flow.run_local_server(port=0)
        
        # Save the token for future use
        with open(TOKEN_PATH, 'w') as token_file:
            token_file.write(creds.to_json())
    
    return build('drive', 'v3', credentials=creds)


def is_authenticated() -> bool:
    """Check if we have valid saved credentials."""
    if not TOKEN_PATH.exists():
        return False
    try:
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
        if creds and creds.valid:
            return True
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            # Save refreshed token
            with open(TOKEN_PATH, 'w') as token_file:
                token_file.write(creds.to_json())
            return True
    except Exception:
        pass
    return False


def _find_or_create_folder(service, folder_name: str) -> str:
    """
    Find the ZenBrowserSync folder on Drive, or create it.
    
    Returns:
        The folder's file ID on Google Drive
    """
    # Search for existing folder
    query = (
        f"name = '{folder_name}' and "
        f"mimeType = 'application/vnd.google-apps.folder' and "
        f"trashed = false"
    )
    results = service.files().list(
        q=query, spaces='drive', fields='files(id, name)'
    ).execute()
    
    files = results.get('files', [])
    if files:
        return files[0]['id']
    
    # Create the folder
    folder_metadata = {
        'name': folder_name,
        'mimeType': 'application/vnd.google-apps.folder'
    }
    folder = service.files().create(
        body=folder_metadata, fields='id'
    ).execute()
    
    return folder['id']


def _find_sync_file(service, folder_id: str, filename: str):
    """
    Find the sync file in the ZenBrowserSync folder.
    
    Returns:
        File ID if found, None otherwise
    """
    query = (
        f"name = '{filename}' and "
        f"'{folder_id}' in parents and "
        f"trashed = false"
    )
    results = service.files().list(
        q=query, spaces='drive', fields='files(id, name, modifiedTime, size)'
    ).execute()
    
    files = results.get('files', [])
    return files[0] if files else None


def upload_session(local_filepath: str) -> dict:
    """
    Upload a session file to Google Drive.
    
    The file is stored in a 'ZenBrowserSync' folder. If a previous
    sync file exists, it's updated (overwritten). Otherwise, a new
    file is created.
    
    Args:
        local_filepath: Path to the local .jsonlz4 file to upload
        
    Returns:
        Dict with upload details (file_id, modified_time, size)
    """
    service = get_drive_service()
    
    # Find or create the sync folder
    folder_id = _find_or_create_folder(service, SYNC_FOLDER_NAME)
    
    # Check if sync file already exists
    existing = _find_sync_file(service, folder_id, SYNC_FILE_NAME)
    
    media = MediaFileUpload(
        local_filepath,
        mimetype='application/octet-stream',
        resumable=True
    )
    
    if existing:
        # Update existing file
        file = service.files().update(
            fileId=existing['id'],
            media_body=media,
            fields='id, name, modifiedTime, size'
        ).execute()
    else:
        # Create new file in the sync folder
        file_metadata = {
            'name': SYNC_FILE_NAME,
            'parents': [folder_id]
        }
        file = service.files().create(
            body=file_metadata,
            media_body=media,
            fields='id, name, modifiedTime, size'
        ).execute()
    
    return {
        'file_id': file['id'],
        'name': file['name'],
        'modified_time': file['modifiedTime'],
        'size': file.get('size', 'unknown'),
    }


def download_session(local_filepath: str) -> dict:
    """
    Download the latest sync file from Google Drive.
    
    Args:
        local_filepath: Path where the downloaded file will be saved
        
    Returns:
        Dict with download details (file_id, modified_time, size)
        
    Raises:
        FileNotFoundError: If no sync file exists on Drive
    """
    service = get_drive_service()
    
    # Find the sync folder
    folder_id = _find_or_create_folder(service, SYNC_FOLDER_NAME)
    
    # Find the sync file
    existing = _find_sync_file(service, folder_id, SYNC_FILE_NAME)
    
    if not existing:
        raise FileNotFoundError(
            "No sync data found on Google Drive. "
            "Export from the source browser first."
        )
    
    # Download the file
    request = service.files().get_media(fileId=existing['id'])
    fh = io.BytesIO()
    downloader = MediaIoBaseDownload(fh, request)
    
    done = False
    while not done:
        _, done = downloader.next_chunk()
    
    # Write to local file
    with open(local_filepath, 'wb') as f:
        f.write(fh.getvalue())
    
    return {
        'file_id': existing['id'],
        'name': existing.get('name', SYNC_FILE_NAME),
        'modified_time': existing.get('modifiedTime', 'unknown'),
        'size': existing.get('size', str(len(fh.getvalue()))),
    }


def get_sync_status() -> dict:
    """
    Check if sync data exists on Google Drive and return its metadata.
    
    Returns:
        Dict with sync file status or None if not found
    """
    if not is_authenticated():
        return {'authenticated': False, 'has_sync_data': False}
    
    try:
        service = get_drive_service()
        folder_id = _find_or_create_folder(service, SYNC_FOLDER_NAME)
        existing = _find_sync_file(service, folder_id, SYNC_FILE_NAME)
        
        if existing:
            return {
                'authenticated': True,
                'has_sync_data': True,
                'file_id': existing['id'],
                'modified_time': existing.get('modifiedTime'),
                'size': existing.get('size'),
            }
        else:
            return {
                'authenticated': True,
                'has_sync_data': False,
            }
    except Exception as e:
        return {
            'authenticated': True,
            'has_sync_data': False,
            'error': str(e),
        }
