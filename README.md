# DualZen

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10+-blue.svg" alt="Python Version">
  <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License">
</p>

Sync tabs, workspaces, pinned tabs, and tab groups between two Zen Browser instances via Google Drive. Built for dual-boot and cross-OS users who need their browser state available on multiple machines.

## Features

- **Full Workspace Sync** — Preserves Zen Browser's workspace (spaces) structure
- **Pinned Tabs** — Syncs pinned tabs and tab groups/folders
- **One-Way Sync** — Export from one instance, import on another
- **Google Drive** — Uses your personal Google Drive for cloud storage
- **Full Replace Import** — Target browser gets an exact mirror of source

## Architecture

```
┌─────────────────────┐                    ┌─────────────────────┐
│   Zen Browser (A)   │                    │   Zen Browser (B)   │
│   ┌───────────┐     │                    │     ┌───────────┐   │
│   │ Extension │     │                    │     │ Extension │   │
│   └─────┬─────┘     │                    │     └─────┬─────┘   │
│         │            │                    │           │         │
│   ┌─────▼─────┐     │    Google Drive    │     ┌─────▼─────┐   │
│   │  Python   │─────┼───── Upload ──────►│     │  Python   │   │
│   │  Native   │     │                    │     │  Native   │   │
│   │  Host     │◄────┼──── Download ──────┼─────│  Host     │   │
│   └───────────┘     │                    │     └───────────┘   │
└─────────────────────┘                    └─────────────────────┘
```

## Quick Start

### Prerequisites

- [Python 3.10+](https://python.org) installed and in PATH
- [Zen Browser](https://zen-browser.app/) installed
- A Google account

### 1. Clone / Download

```bash
git clone <your-repo-url>
cd DualZen
```

### 2. Set Up Google Drive API Credentials

This is a one-time setup. You need a **Google Cloud project** (free) to get OAuth credentials:

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Click **Select a project** → **New Project**
   - Name: `ZenBrowserSync`
   - Click **Create**
3. Enable the Google Drive API:
   - Go to **APIs & Services** → **Library**
   - Search for **"Google Drive API"**
   - Click **Enable**
4. Configure OAuth Consent Screen:
   - Go to **APIs & Services** → **OAuth consent screen**
   - Select **External** → **Create**  
   - Fill in: App name = `ZenBrowserSync`, User support email = your email
   - Add your email as a test user
   - Click **Save and Continue** through all steps
5. Create OAuth Credentials:
   - Go to **APIs & Services** → **Credentials**
   - Click **Create Credentials** → **OAuth client ID**
   - Application type: **Desktop app**
   - Name: `ZenBrowserSync`
   - Click **Create**
6. **Download** the credentials JSON file
7. Save it as `native_host/credentials.json`

### 3. Run the Installer

```bash
python install.py
```

This will:
- Install Python dependencies (`lz4`, `google-api-python-client`, etc.)
- Create the native messaging host manifest
- Register the host in the Windows Registry

### 4. Authenticate with Google Drive

```bash
python install.py --auth
```

This opens your browser for Google sign-in. After granting access, a `token.json` is saved locally.

### 5. Install the Extension in Zen Browser

#### Option A: Permanent Installation (Recommended)

1. Zip the `extension/` folder into a file named `dualzen.zip`
   - On Windows: Right-click the folder → Send to → Compressed (zip)
   - Make sure the `manifest.json` is at the root of the zip, not in a subfolder
2. Open Zen Browser
3. Navigate to `about:addons`
4. Click the **gear icon** (Tools for all add-ons)
5. Select **"Install Add-on From File..."**
6. Select your `dualzen.zip` file
7. Click **"Add"** to confirm permissions

The extension icon will appear in your toolbar and persist across browser restarts.

#### Option B: Temporary Installation (Quick Test)

1. Open Zen Browser
2. Navigate to `about:debugging#/runtime/this-firefox`
3. Click **"Load Temporary Add-on..."**
4. Navigate to the `extension/` folder
5. Select `manifest.json`

> ⚠️ **Note**: Temporary add-ons are removed when Zen Browser closes. Use Option A for permanent installation.

## Usage

### Exporting (Source Browser)

1. Click the **Zen BrowserSync** icon in the toolbar
2. Verify your session info is displayed (tab count, workspaces)
3. Click **"Export to Drive"**
4. Wait for the upload to complete

### Importing (Target Browser)

1. Click the **Zen BrowserSync** icon in the toolbar
2. Click **"Import from Drive"**
3. Confirm the full replace
4. **Close and reopen Zen Browser** to load the imported session

> ⚠️ **Import replaces ALL tabs and workspaces** on the target browser. Make sure you're okay with losing the current session on that machine.

## File Structure

```
DualZen/
├── extension/                  # Browser extension
│   ├── manifest.json           # Extension manifest (Manifest V2)
│   ├── background.js           # Native messaging bridge
│   ├── popup.html/css/js       # Extension popup UI
│   └── icons/                  # Extension icons
├── native_host/                # Python native messaging host
│   ├── zen_browsersync.py      # Main host script
│   ├── session_codec.py        # mozLz4 file encoder/decoder
│   ├── gdrive.py               # Google Drive API integration
│   ├── zen_browsersync.json    # Host manifest (auto-generated)
│   ├── zen_browsersync_wrapper.bat
│   ├── credentials.json        # Your OAuth credentials (YOU provide this)
│   └── token.json              # OAuth token (auto-generated)
├── install.py                  # Setup script
└── README.md
```

## How It Works

1. **Export** reads the latest session backup from Zen's profile directory:
   ```
   %APPDATA%\zen\Profiles\<profile>\zen-sessions-backup\recovery.baklz4
   ```

2. This file contains the complete session state:
   - All tabs with URLs, titles, and browsing history
   - Workspace (space) definitions with names, icons, and themes
   - Pinned tabs and tab groups/folders
   - Tab-to-workspace assignments

3. The file is uploaded as-is to Google Drive (in a `ZenBrowserSync` folder)

4. **Import** downloads the file and writes it as:
   ```
   %APPDATA%\zen\Profiles\<profile>\zen-sessions.jsonlz4
   ```

5. A backup of the existing session is saved before overwriting

## Troubleshooting

### "Failed to connect to native host"
- Run `python install.py` again to re-register the host
- Check if Python is in your PATH: `python --version`
- Verify the registry key exists: `HKCU\Software\Mozilla\NativeMessagingHosts\zen_browsersync`

### "credentials.json not found"
- Download OAuth credentials from Google Cloud Console
- Save as `native_host/credentials.json`
- Run `python install.py --auth`

### Import doesn't take effect
- You must **fully close and reopen** Zen Browser after import
- Check that `zen-sessions.jsonlz4` was updated in your profile directory

### Uninstall
```bash
python install.py --uninstall
```

## Future Plans

- [ ] Two-way sync with conflict resolution
- [ ] Automatic periodic sync
- [ ] Selective workspace sync
- [ ] Bookmark sync
- [ ] Persistent extension installation (not temporary add-on)

## License

MIT
