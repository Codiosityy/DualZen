/**
 * Zen BrowserSync — Background Script
 * 
 * Handles communication between the popup UI and the Python native
 * messaging host. Acts as a bridge, forwarding commands and responses.
 */

const NATIVE_HOST_NAME = 'zen_browsersync';

// Track connection state
let port = null;
let pendingCallbacks = new Map();
let requestId = 0;
let lastStatus = null;


/**
 * Connect to the native messaging host.
 * Uses a long-lived port connection for efficiency.
 */
function connectNativeHost() {
  if (port) {
    return port;
  }

  try {
    port = browser.runtime.connectNative(NATIVE_HOST_NAME);

    port.onMessage.addListener((message) => {
      // Route response to the pending callback
      const action = message.action;
      if (action && pendingCallbacks.has(action)) {
        const callback = pendingCallbacks.get(action);
        pendingCallbacks.delete(action);
        callback(message);
      }

      // Cache status responses
      if (action === 'get_status_response') {
        lastStatus = message;
      }
    });

    port.onDisconnect.addListener((p) => {
      const error = p.error || browser.runtime.lastError;
      console.error('Native host disconnected:', error?.message || 'unknown reason');
      port = null;

      // Reject any pending callbacks
      for (const [action, callback] of pendingCallbacks) {
        callback({
          action: action,
          success: false,
          error: `Native host disconnected: ${error?.message || 'unknown'}`,
        });
      }
      pendingCallbacks.clear();
    });

    return port;
  } catch (e) {
    console.error('Failed to connect to native host:', e);
    port = null;
    throw e;
  }
}


/**
 * Send a command to the native host and wait for a response.
 * Returns a Promise that resolves with the response.
 */
function sendNativeCommand(action) {
  return new Promise((resolve, reject) => {
    try {
      const p = connectNativeHost();
      const responseAction = action + '_response';

      // Set up the callback for this action's response
      pendingCallbacks.set(responseAction, resolve);

      // Set a timeout
      setTimeout(() => {
        if (pendingCallbacks.has(responseAction)) {
          pendingCallbacks.delete(responseAction);
          resolve({
            action: responseAction,
            success: false,
            error: 'Request timed out (60s)',
          });
        }
      }, 60000);

      // Send the command
      p.postMessage({ action: action });
    } catch (e) {
      resolve({
        action: action + '_response',
        success: false,
        error: `Failed to connect: ${e.message}. Is the native host installed?`,
      });
    }
  });
}


/**
 * Handle messages from the popup or other extension pages.
 */
browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === 'native_command') {
    sendNativeCommand(message.action).then(sendResponse);
    return true; // Keep the message channel open for async response
  }

  if (message.type === 'get_cached_status') {
    sendResponse(lastStatus);
    return false;
  }

  if (message.type === 'live_import') {
    performLiveImport().then(sendResponse);
    return true;
  }
});


/**
 * Perform a live import: download session from Drive, deduplicate,
 * create missing workspaces, and open unique tabs in batches.
 *
 * Deduplication is count-based: if source has 2x URL-A and target has 1x,
 * it opens 1 more (preserving intentional duplicates).
 */
async function performLiveImport() {
  const BATCH_SIZE = 20;
  const BATCH_DELAY_MS = 200;

  try {
    // Step 1: Get session data from Google Drive
    sendProgress('Downloading session data from Google Drive...');
    const driveResponse = await sendNativeCommand('get_drive_session_data');

    if (!driveResponse?.success) {
      return {
        success: false,
        error: driveResponse?.error || 'Failed to get session data from Drive',
      };
    }

    const sessionData = driveResponse.session_data;
    const sourceSpaces = sessionData.spaces || [];
    const sourceTabs = sessionData.tabs || [];
    const sourceFolders = sessionData.folders || [];

    sendProgress(`Downloaded: ${sourceTabs.length} tabs, ${sourceSpaces.length} workspaces, ${sourceFolders.length} folders`);

    // Step 2: Get existing open tabs (full URL arrays for count-based dedup)
    sendProgress('Checking existing tabs...');
    let existingTabUrls = {};
    try {
      existingTabUrls = await browser.zenSync.getOpenTabUrls();
    } catch (e) {
      console.warn('Could not get existing tabs (zenSync API):', e);
    }

    // Build per-workspace URL count maps
    // { wsUuid: { url: count } }
    const existingUrlCounts = {};
    let totalExisting = 0;
    for (const [wsId, urls] of Object.entries(existingTabUrls)) {
      existingUrlCounts[wsId] = {};
      for (const url of urls) {
        existingUrlCounts[wsId][url] = (existingUrlCounts[wsId][url] || 0) + 1;
        totalExisting++;
      }
    }

    sendProgress(`Found ${totalExisting} existing tabs`);

    // Step 3: Create missing workspaces
    let existingWorkspaces = [];
    try {
      existingWorkspaces = await browser.zenSync.getWorkspaces();
    } catch (e) {}

    const workspaceUuidMap = {};
    let workspacesCreated = 0;

    for (const space of sourceSpaces) {
      try {
        const result = await browser.zenSync.createWorkspace(
          space.name,
          space.icon || undefined,
          space.uuid
        );
        workspaceUuidMap[space.uuid] = result.uuid;
        if (result.created) {
          workspacesCreated++;
        }
      } catch (e) {
        console.error(`Failed to create workspace ${space.name}:`, e);
        workspaceUuidMap[space.uuid] = space.uuid;
      }
    }

    sendProgress(`Workspaces ready (${workspacesCreated} new)`);

    // Step 4: Count-based deduplication per workspace
    // Group source tabs by target workspace
    const sourceByWorkspace = {};
    for (const tab of sourceTabs) {
      const targetUuid = workspaceUuidMap[tab.workspace] || tab.workspace;
      if (!sourceByWorkspace[targetUuid]) {
        sourceByWorkspace[targetUuid] = [];
      }
      sourceByWorkspace[targetUuid].push(tab);
    }

    // For each workspace, compute which tabs are NEW
    const uniqueByWorkspace = {};
    let totalSkipped = 0;
    let totalUnique = 0;

    for (const [wsUuid, wsTabs] of Object.entries(sourceByWorkspace)) {
      // Clone the existing count map for this workspace (we'll decrement as we match)
      const countMap = { ...(existingUrlCounts[wsUuid] || {}) };

      const unique = [];
      for (const tab of wsTabs) {
        if (countMap[tab.url] && countMap[tab.url] > 0) {
          // This URL already exists in this workspace — skip it
          countMap[tab.url]--;
          totalSkipped++;
        } else {
          // New tab — needs to be imported
          unique.push(tab);
          totalUnique++;
        }
      }

      if (unique.length > 0) {
        uniqueByWorkspace[wsUuid] = unique;
      }
    }

    sendProgress(`${totalUnique} new tabs to import (${totalSkipped} already open)`);

    if (totalUnique === 0) {
      return {
        success: true,
        workspacesCreated,
        tabsOpened: 0,
        tabsSkipped: totalSkipped,
        foldersCreated: 0,
        message: 'Everything is already synced!',
      };
    }

    // Step 5: Open tabs per workspace (skip unchanged ones)
    let originalWorkspaceUuid = existingWorkspaces[0]?.uuid || null;
    let totalOpened = 0;
    let totalFolders = 0;
    const workspacesProcessed = Object.keys(uniqueByWorkspace).length;
    const workspacesSkipped = Object.keys(sourceByWorkspace).length - workspacesProcessed;

    if (workspacesSkipped > 0) {
      sendProgress(`Skipping ${workspacesSkipped} unchanged workspaces`);
    }

    for (const [wsUuid, wsTabs] of Object.entries(uniqueByWorkspace)) {
      // Get folders for THIS workspace
      const wsFolders = sourceFolders
        .filter(f => {
          const mappedWsId = workspaceUuidMap[f.workspaceId] || f.workspaceId;
          return mappedWsId === wsUuid;
        })
        .map(f => ({
          id: f.id,
          name: f.name,
          collapsed: f.collapsed || false,
          saveOnWindowClose: f.saveOnWindowClose || false,
        }));

      // Process in batches
      for (let i = 0; i < wsTabs.length; i += BATCH_SIZE) {
        const batch = wsTabs.slice(i, i + BATCH_SIZE);

        // Only pass folders on the FIRST batch (so they're created once)
        const batchFolders = (i === 0 && wsFolders.length > 0) ? wsFolders : undefined;

        sendProgress(
          `Importing: ${totalOpened + batch.length}/${totalUnique} ` +
          `(${getWorkspaceName(sourceSpaces, wsUuid)})`
        );

        try {
          const result = await browser.zenSync.openTabsInWorkspace(wsUuid, batch, batchFolders);
          totalOpened += result.opened;
          totalFolders += result.foldersCreated || 0;
          if (result.errors && result.errors.length > 0) {
            console.warn(`Tab errors in ${wsUuid}:`, result.errors);
          }
        } catch (e) {
          console.error(`Failed to open batch in workspace ${wsUuid}:`, e);
          sendProgress(`Error: ${e.message}`);
        }

        if (i + BATCH_SIZE < wsTabs.length) {
          await new Promise(resolve => setTimeout(resolve, BATCH_DELAY_MS));
        }
      }

      await new Promise(resolve => setTimeout(resolve, BATCH_DELAY_MS));
    }

    // Switch back to original workspace
    if (originalWorkspaceUuid) {
      try {
        await browser.zenSync.switchToWorkspace(originalWorkspaceUuid);
      } catch (e) {}
    }

    return {
      success: true,
      workspacesCreated,
      tabsOpened: totalOpened,
      tabsSkipped: totalSkipped,
      foldersCreated: totalFolders,
      workspacesSkipped,
      totalSource: sourceTabs.length,
      message: `Imported ${totalOpened} tabs across ${workspacesProcessed} workspaces`,
    };

  } catch (e) {
    console.error('Live import failed:', e);
    return {
      success: false,
      error: e.message || String(e),
    };
  }
}


/**
 * Helper to get workspace name from source spaces array.
 */
function getWorkspaceName(spaces, uuid) {
  const space = spaces.find(s => s.uuid === uuid);
  return space?.name || 'Unknown';
}


/**
 * Send a progress update to any listening popup.
 */
function sendProgress(text) {
  browser.runtime.sendMessage({
    type: 'import_progress',
    text: text,
  }).catch(() => {
    // Popup may not be open — that's fine
  });
}


// Fetch initial status when the extension starts
setTimeout(() => {
  sendNativeCommand('get_status').then((status) => {
    lastStatus = status;
    console.log('Initial status:', status);
  });
}, 1000);
