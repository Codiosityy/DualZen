"""
Zen BrowserSync — Installer

Sets up the native messaging host:
1. Installs Python dependencies (lz4, google-api-python-client, etc.)
2. Creates the native messaging host manifest with the correct path
3. Registers the host in the Windows Registry (for Firefox/Zen)
4. Optionally runs Google Drive authentication

Usage:
    python install.py          # Full setup
    python install.py --auth   # Only run Google Drive auth
    python install.py --uninstall  # Remove registry entry
"""

import sys
import os
import io
import json
import subprocess
import winreg
import argparse
from pathlib import Path

# Fix Windows console encoding
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')


# -- Configuration --------------------------------------------------------

NATIVE_HOST_NAME = 'zen_browsersync'
EXTENSION_ID = 'zen-browsersync@cody'
REGISTRY_KEY_PATH = rf'Software\Mozilla\NativeMessagingHosts\{NATIVE_HOST_NAME}'

REQUIRED_PACKAGES = [
    'lz4',
    'google-api-python-client',
    'google-auth-httplib2',
    'google-auth-oauthlib',
]


def get_native_host_dir():
    """Get the absolute path to the native_host directory."""
    return Path(__file__).parent / 'native_host'


# -- Step 1: Install Dependencies -----------------------------------------

def install_dependencies():
    print('\n[*] Installing Python dependencies...')
    for package in REQUIRED_PACKAGES:
        print(f'   Installing {package}...')
        result = subprocess.run(
            [sys.executable, '-m', 'pip', 'install', '--upgrade', package],
            capture_output=True, text=True
        )
        if result.returncode != 0:
            print(f'   [!] Warning: Failed to install {package}')
            print(f'      {result.stderr.strip()}')
        else:
            print(f'   [OK] {package} installed')
    print('   Done!')


# -- Step 2: Create Native Host Manifest ----------------------------------

def create_manifest():
    print('\n[*] Creating native messaging host manifest...')
    
    host_dir = get_native_host_dir()
    wrapper_path = host_dir / 'zen_browsersync_wrapper.bat'
    manifest_path = host_dir / 'zen_browsersync.json'
    
    manifest = {
        'name': NATIVE_HOST_NAME,
        'description': 'Zen BrowserSync - Native messaging host for tab sync via Google Drive',
        'path': str(wrapper_path.resolve()),
        'type': 'stdio',
        'allowed_extensions': [EXTENSION_ID],
    }
    
    with open(manifest_path, 'w') as f:
        json.dump(manifest, f, indent=2)
    
    print(f'   [OK] Manifest written to: {manifest_path}')
    print(f'   [OK] Host path set to: {wrapper_path.resolve()}')
    return manifest_path


# -- Step 3: Register in Windows Registry ---------------------------------

def register_native_host(manifest_path: Path):
    print('\n[*] Registering native messaging host in Windows Registry...')
    
    try:
        key = winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            REGISTRY_KEY_PATH,
            0,
            winreg.KEY_WRITE
        )
        winreg.SetValueEx(key, '', 0, winreg.REG_SZ, str(manifest_path.resolve()))
        winreg.CloseKey(key)
        
        print(f'   [OK] Registry key created: HKCU\\{REGISTRY_KEY_PATH}')
        print(f'   [OK] Value set to: {manifest_path.resolve()}')
    except PermissionError:
        print('   [FAIL] Permission denied. Try running as Administrator.')
        sys.exit(1)


def unregister_native_host():
    print('\n[*] Removing native messaging host from Windows Registry...')
    
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY_PATH)
        print(f'   [OK] Registry key removed: HKCU\\{REGISTRY_KEY_PATH}')
    except FileNotFoundError:
        print(f'   [INFO] Registry key not found (already removed)')
    except PermissionError:
        print('   [FAIL] Permission denied. Try running as Administrator.')


# -- Step 4: Google Drive Authentication ----------------------------------

def run_auth():
    print('\n[*] Google Drive Authentication')
    
    host_dir = get_native_host_dir()
    creds_path = host_dir / 'credentials.json'
    
    if not creds_path.exists():
        print(f'   [FAIL] credentials.json not found at: {creds_path}')
        print()
        print('   To set up Google Drive authentication:')
        print('   1. Go to https://console.cloud.google.com/')
        print('   2. Create a new project (or select existing)')
        print('   3. Enable the Google Drive API:')
        print('      -> APIs & Services -> Library -> search "Google Drive API" -> Enable')
        print('   4. Create OAuth credentials:')
        print('      -> APIs & Services -> Credentials -> Create Credentials -> OAuth client ID')
        print('      -> Application type: Desktop app')
        print('      -> Name: Zen BrowserSync')
        print('   5. Download the credentials JSON file')
        print(f'   6. Save it as: {creds_path}')
        print()
        print('   Then run: python install.py --auth')
        return False
    
    # Add native_host to Python path and run auth
    sys.path.insert(0, str(host_dir))
    import gdrive
    
    try:
        service = gdrive.get_drive_service()
        about = service.about().get(fields='user').execute()
        email = about.get('user', {}).get('emailAddress', 'unknown')
        print(f'   [OK] Authenticated as: {email}')
        return True
    except Exception as e:
        print(f'   [FAIL] Authentication failed: {e}')
        return False


# -- Main -----------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description='Zen BrowserSync Installer')
    parser.add_argument('--auth', action='store_true', help='Only run Google Drive authentication')
    parser.add_argument('--uninstall', action='store_true', help='Remove native host registration')
    args = parser.parse_args()
    
    print('============================================')
    print('      Zen BrowserSync -- Installer          ')
    print('============================================')
    
    if args.uninstall:
        unregister_native_host()
        print('\n[OK] Uninstall complete!')
        return
    
    if args.auth:
        run_auth()
        return
    
    # Full setup
    install_dependencies()
    manifest_path = create_manifest()
    register_native_host(manifest_path)
    
    print('\n' + '-' * 44)
    print('Next steps:')
    print('-' * 44)
    print()
    print('1. Set up Google Drive credentials (if not done):')
    print('   -> See instructions at: README.md')
    print('   -> Then run: python install.py --auth')
    print()
    print('2. Install the extension in Zen Browser:')
    print('   -> Open Zen Browser')
    print('   -> Go to: about:debugging#/runtime/this-firefox')
    print('   -> Click "Load Temporary Add-on..."')
    print(f'   -> Navigate to: {Path(__file__).parent / "extension"}')
    print('   -> Select manifest.json')
    print()
    print('[OK] Setup complete!')


if __name__ == '__main__':
    main()
