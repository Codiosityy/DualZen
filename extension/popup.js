/**
 * Zen BrowserSync — Popup Script
 * 
 * Handles all UI interactions in the extension popup. Communicates
 * with the background script which in turn talks to the native host.
 */

// ── DOM References ──────────────────────────────────────────────

const els = {
  driveStatus: document.getElementById('driveStatus'),
  driveBadge: document.getElementById('driveBadge'),
  tabCount: document.getElementById('tabCount'),
  spaceCount: document.getElementById('spaceCount'),
  pinnedCount: document.getElementById('pinnedCount'),
  workspaceList: document.getElementById('workspaceList'),
  btnExport: document.getElementById('btnExport'),
  btnLiveImport: document.getElementById('btnLiveImport'),
  statusMessage: document.getElementById('statusMessage'),
  lastSync: document.getElementById('lastSync'),
  overlay: document.getElementById('overlay'),
  overlayText: document.getElementById('overlayText'),
  confirmOverlay: document.getElementById('confirmOverlay'),
  confirmOk: document.getElementById('confirmOk'),
  confirmCancel: document.getElementById('confirmCancel'),
};


// ── Workspace Colors ────────────────────────────────────────────

const WORKSPACE_COLORS = [
  '#8b5cf6', // purple
  '#06b6d4', // cyan
  '#10b981', // green
  '#f59e0b', // amber
  '#ef4444', // red
  '#ec4899', // pink
  '#3b82f6', // blue
  '#14b8a6', // teal
];


// ── Communication ───────────────────────────────────────────────

/**
 * Send a command to the background script → native host.
 */
function sendCommand(action) {
  return browser.runtime.sendMessage({
    type: 'native_command',
    action: action,
  });
}


// ── UI Updates ──────────────────────────────────────────────────

function showOverlay(text) {
  els.overlayText.textContent = text;
  els.overlay.hidden = false;
}

function hideOverlay() {
  els.overlay.hidden = true;
}

function setStatus(text, type = '') {
  els.statusMessage.textContent = text;
  els.statusMessage.className = 'status-message' + (type ? ` ${type}` : '');
}

function setDriveStatus(connected, label) {
  els.driveStatus.textContent = label;
  const dot = els.driveBadge.querySelector('.dot');
  dot.className = connected
    ? 'dot dot-connected'
    : 'dot dot-disconnected';
}

function updateSessionInfo(summary) {
  if (!summary) {
    els.tabCount.textContent = '—';
    els.spaceCount.textContent = '—';
    els.pinnedCount.textContent = '—';
    return;
  }

  els.tabCount.textContent = summary.total_tabs || 0;
  els.spaceCount.textContent = summary.total_spaces || 0;
  els.pinnedCount.textContent = summary.pinned_tabs || 0;

  // Build workspace list
  const workspaces = summary.workspaces || {};
  const names = Object.keys(workspaces);

  if (names.length === 0) {
    els.workspaceList.innerHTML = '<div class="workspace-item placeholder">No workspaces found</div>';
    return;
  }

  els.workspaceList.innerHTML = names.map((name, i) => {
    const ws = workspaces[name];
    const color = WORKSPACE_COLORS[i % WORKSPACE_COLORS.length];
    const tabLabel = ws.total === 1 ? '1 tab' : `${ws.total} tabs`;
    const pinnedLabel = ws.pinned > 0 ? `, ${ws.pinned} pinned` : '';

    return `
      <div class="workspace-item">
        <span class="workspace-name">
          <span class="workspace-dot" style="background: ${color}"></span>
          ${escapeHtml(name)}
        </span>
        <span class="workspace-count">${tabLabel}${pinnedLabel}</span>
      </div>
    `;
  }).join('');
}

function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

function formatTime(isoString) {
  if (!isoString) return '';
  try {
    const date = new Date(isoString);
    const now = new Date();
    const diffMs = now - date;
    const diffMin = Math.floor(diffMs / 60000);

    if (diffMin < 1) return 'just now';
    if (diffMin < 60) return `${diffMin}m ago`;
    if (diffMin < 1440) return `${Math.floor(diffMin / 60)}h ago`;
    return date.toLocaleDateString();
  } catch {
    return isoString;
  }
}


// ── Status Refresh ──────────────────────────────────────────────

async function refreshStatus() {
  setStatus('Connecting to native host...');
  els.btnExport.disabled = true;
  els.btnLiveImport.disabled = true;

  try {
    const response = await sendCommand('get_status');

    if (!response || !response.success) {
      const error = response?.error || 'Failed to connect to native host';
      setStatus(error, 'error');
      setDriveStatus(false, 'Not connected');
      return;
    }

    // Update session info
    if (response.session_summary) {
      updateSessionInfo(response.session_summary);
    }

    if (response.profile_error) {
      setStatus(`Profile error: ${response.profile_error}`, 'error');
      return;
    }

    // Update Drive status
    const drive = response.drive_status || {};
    if (drive.authenticated) {
      setDriveStatus(true, 'Connected');
      els.btnExport.disabled = false;

      if (drive.has_sync_data) {
        els.btnLiveImport.disabled = false;
        if (drive.modified_time) {
          els.lastSync.textContent = `Last sync: ${formatTime(drive.modified_time)}`;
        }
      } else {
        els.lastSync.textContent = 'No sync data on Drive';
      }
    } else {
      setDriveStatus(false, 'Not authenticated');
      els.btnExport.disabled = false; // Allow export to trigger auth
      els.lastSync.textContent = 'Run setup to authenticate';
    }

    setStatus('Ready', 'success');

  } catch (e) {
    setStatus(`Error: ${e.message}`, 'error');
    setDriveStatus(false, 'Error');
  }
}


// ── Button Handlers ─────────────────────────────────────────────

els.btnExport.addEventListener('click', async () => {
  if (els.btnExport.disabled) return;

  els.btnExport.disabled = true;
  els.btnLiveImport.disabled = true;
  showOverlay('Exporting session to Google Drive...');

  try {
    const response = await sendCommand('export');

    if (response?.success) {
      const tabs = response.session_summary?.total_tabs || '?';
      const spaces = response.session_summary?.total_spaces || '?';
      setStatus(`Exported ${tabs} tabs, ${spaces} spaces ✓`, 'success');

      if (response.timestamp) {
        els.lastSync.textContent = `Last sync: just now`;
      }

      // Save last export time
      await browser.storage.local.set({
        lastExport: new Date().toISOString(),
      });
    } else {
      setStatus(`Export failed: ${response?.error || 'Unknown error'}`, 'error');
    }
  } catch (e) {
    setStatus(`Export error: ${e.message}`, 'error');
  } finally {
    hideOverlay();
    // Re-enable buttons after a short delay
    setTimeout(() => refreshStatus(), 500);
  }
});


// ── Live Import Handler ─────────────────────────────────────────

/**
 * Show inline confirm dialog. Returns a Promise<boolean>.
 */
function showConfirm() {
  return new Promise((resolve) => {
    els.confirmOverlay.hidden = false;
    const onOk = () => { cleanup(); resolve(true); };
    const onCancel = () => { cleanup(); resolve(false); };
    function cleanup() {
      els.confirmOverlay.hidden = true;
      els.confirmOk.removeEventListener('click', onOk);
      els.confirmCancel.removeEventListener('click', onCancel);
    }
    els.confirmOk.addEventListener('click', onOk);
    els.confirmCancel.addEventListener('click', onCancel);
  });
}

els.btnLiveImport.addEventListener('click', async () => {
  if (els.btnLiveImport.disabled) return;

  const confirmed = await showConfirm();
  if (!confirmed) return;

  els.btnExport.disabled = true;
  els.btnLiveImport.disabled = true;
  showOverlay('Starting live import...');

  try {
    const response = await browser.runtime.sendMessage({ type: 'live_import' });

    if (response?.success) {
      const msg = response.message || 'Import complete';
      const details = [
        `${response.tabsOpened || 0} tabs imported`,
        `${response.tabsSkipped || 0} duplicates skipped`,
        `${response.workspacesCreated || 0} workspaces`,
        `${response.foldersCreated || 0} folders`,
      ].join(', ');

      setStatus(`✓ ${msg}`, 'success');
      els.lastSync.textContent = details;
    } else {
      setStatus(`Import failed: ${response?.error || 'Unknown error'}`, 'error');
    }
  } catch (e) {
    setStatus(`Import error: ${e.message}`, 'error');
  } finally {
    hideOverlay();
    setTimeout(() => refreshStatus(), 1000);
  }
});


// ── Progress Listener ───────────────────────────────────────────

browser.runtime.onMessage.addListener((message) => {
  if (message.type === 'import_progress') {
    els.overlayText.textContent = message.text;
    setStatus(message.text);
  }
});


// ── Initialize ──────────────────────────────────────────────────

document.addEventListener('DOMContentLoaded', () => {
  refreshStatus();
});
