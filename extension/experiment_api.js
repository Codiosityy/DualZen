/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Zen BrowserSync — Extension Experiment API
 *
 * Runs in the privileged chrome context with full access to
 * gZenWorkspaces, gBrowser, and other internal browser APIs.
 * This bridges the gap between the WebExtension sandbox and
 * Zen Browser's internal workspace management.
 */

"use strict";

/* global ExtensionAPI, ExtensionCommon, Services, ChromeUtils */

this.zenSync = class extends ExtensionAPI {
  getAPI(context) {
    return {
      zenSync: {
        /**
         * Get all current Zen workspaces.
         */
        async getWorkspaces() {
          const win = Services.wm.getMostRecentWindow("navigator:browser");
          if (!win || !win.gZenWorkspaces) {
            throw new Error("Zen workspaces not available");
          }
          const workspaces = win.gZenWorkspaces.getWorkspaces();
          return workspaces.map(ws => ({
            uuid: ws.uuid,
            name: ws.name,
            icon: ws.icon || null,
            containerTabId: ws.containerTabId || 0,
            position: ws.position || 0,
          }));
        },

        /**
         * Get all currently open tab URLs grouped by workspace UUID.
         * Returns full arrays (preserving duplicates) for count-based dedup.
         */
        async getOpenTabUrls() {
          const win = Services.wm.getMostRecentWindow("navigator:browser");
          if (!win || !win.gBrowser) {
            throw new Error("Browser not available");
          }

          const result = {};
          for (const tab of win.gBrowser.tabs) {
            if (tab.closing) continue;

            const wsId = tab.getAttribute("zen-workspace-id") || "unknown";
            const url = tab.linkedBrowser?.currentURI?.spec || "";

            if (!result[wsId]) {
              result[wsId] = [];
            }
            if (url && !url.startsWith("about:") && !url.startsWith("chrome:")) {
              result[wsId].push(url);
            }
          }
          return result;
        },

        /**
         * Create a new Zen workspace.
         */
        async createWorkspace(name, icon, uuid) {
          const win = Services.wm.getMostRecentWindow("navigator:browser");
          if (!win || !win.gZenWorkspaces) {
            throw new Error("Zen workspaces not available");
          }

          const gZW = win.gZenWorkspaces;

          const existing = gZW.getWorkspaces();
          const match = existing.find(ws => ws.name === name);
          if (match) {
            return {
              uuid: match.uuid,
              name: match.name,
              icon: match.icon || null,
              created: false,
            };
          }

          const workspaceData = {
            uuid: uuid || win.gZenUIManager.generateUuidv4(),
            name: name,
            icon: icon || undefined,
            containerTabId: 0,
            theme: {
              type: "gradient",
              gradientColors: [],
              opacity: 0.5,
              rotation: 45,
              texture: null,
            },
          };

          const container = win.document.getElementById("tabbrowser-arrowscrollbox");
          if (container) {
            const workspaceWrapper = win.document.createXULElement("zen-workspace");
            workspaceWrapper.id = workspaceData.uuid;
            container.appendChild(workspaceWrapper);
          }

          gZW.saveWorkspace(workspaceData);

          return {
            uuid: workspaceData.uuid,
            name: workspaceData.name,
            icon: workspaceData.icon || null,
            created: true,
          };
        },

        /**
         * Open tabs in a workspace, with folder support.
         *
         * Switches to the workspace, creates folders first with their tabs
         * inside, then creates remaining non-folder tabs.
         *
         * @param {string} workspaceUuid - Target workspace UUID
         * @param {Array} tabs - Tab objects with url, title, pinned, groupId
         * @param {Array} folders - Folder definitions for this workspace
         */
        async openTabsInWorkspace(workspaceUuid, tabs, folders) {
          const win = Services.wm.getMostRecentWindow("navigator:browser");
          if (!win || !win.gBrowser) {
            throw new Error("Browser not available");
          }

          const gB = win.gBrowser;
          const gZW = win.gZenWorkspaces;
          const gZF = win.gZenFolders;
          let opened = 0;
          let foldersCreated = 0;
          let errors = [];

          // Import SessionStore for proper lazy tab creation
          const { SessionStore } = ChromeUtils.importESModule(
            "resource:///modules/sessionstore/SessionStore.sys.mjs"
          );

          // System principal for SessionStore entries
          const SYSTEM_PRINCIPAL =
            "SmIS26zLEdO3ZQBgsLbOywAAAAAAAAAAwAAAAAAAAEYB3pRy0IA0EdOTmQAQS6D9QJIHOlRteE8wkTq4cYEyCMYAAAAC/////wAAAbsBAAAAHQ==";

          /**
           * Create a single lazy tab using SessionStore.
           * Returns the tab element or null on failure.
           */
          function createLazyTab(tabInfo) {
            const url = tabInfo.url;
            if (!url || url.startsWith("about:") || url.startsWith("chrome:")) {
              return null;
            }

            // Create a blank tab first
            const newTab = gB.addTrustedTab("about:blank", {
              inBackground: true,
              skipAnimation: true,
            });

            newTab.setAttribute("zen-workspace-id", workspaceUuid);

            // Build SessionStore state with the real URL
            const tabState = {
              entries: [
                {
                  url: url,
                  title: tabInfo.title || url,
                  triggeringPrincipal_base64: SYSTEM_PRINCIPAL,
                },
              ],
              index: 1,
              attributes: {},
            };

            // Set label before SessionStore (it may override)
            if (tabInfo.title) {
              newTab.label = tabInfo.title;
            }

            // Restore via SessionStore — this makes the tab lazy with the correct URL
            SessionStore.setTabState(newTab, JSON.stringify(tabState));

            // Re-set workspace ID (SessionStore may clear attributes)
            newTab.setAttribute("zen-workspace-id", workspaceUuid);

            return newTab;
          }

          // Switch to target workspace
          if (gZW) {
            const targetWs = gZW.getWorkspaceFromId(workspaceUuid);
            if (targetWs) {
              await gZW.changeWorkspace(targetWs);
            }
          }

          // Separate tabs into folder groups and non-folder tabs
          const folderMap = {};
          const looseTabs = [];

          for (const tabInfo of tabs) {
            if (tabInfo.groupId && folders && folders.some(f => f.id === tabInfo.groupId)) {
              if (!folderMap[tabInfo.groupId]) {
                folderMap[tabInfo.groupId] = [];
              }
              folderMap[tabInfo.groupId].push(tabInfo);
            } else {
              looseTabs.push(tabInfo);
            }
          }

          // --- Create folders with their tabs ---
          if (gZF && folders) {
            for (const folderDef of folders) {
              try {
                const existing = win.document.getElementById(folderDef.id);
                if (existing) {
                  continue;
                }

                const folderTabs = folderMap[folderDef.id] || [];
                const createdTabElements = [];

                for (const tabInfo of folderTabs) {
                  try {
                    const newTab = createLazyTab(tabInfo);
                    if (newTab) {
                      createdTabElements.push(newTab);
                      opened++;
                    }
                  } catch (e) {
                    if (errors.length < 5) {
                      errors.push(`folder-tab ${tabInfo.url}: ${e.message}`);
                    }
                  }
                }

                gZF.createFolder(createdTabElements, {
                  id: folderDef.id,
                  label: folderDef.name || "New Folder",
                  workspaceId: workspaceUuid,
                  saveOnWindowClose: folderDef.saveOnWindowClose || false,
                });

                foldersCreated++;

                if (folderDef.collapsed) {
                  const folderEl = win.document.getElementById(folderDef.id);
                  if (folderEl) {
                    folderEl.collapsed = true;
                  }
                }
              } catch (e) {
                if (errors.length < 5) {
                  errors.push(`folder ${folderDef.name}: ${e.message}`);
                }
                console.error(`zenSync: Failed to create folder ${folderDef.name}:`, e);
              }
            }
          }

          // --- Create non-folder tabs ---
          for (const tabInfo of looseTabs) {
            try {
              const newTab = createLazyTab(tabInfo);
              if (!newTab) continue;

              if (tabInfo.pinned) {
                gB.pinTab(newTab);
              }

              opened++;
            } catch (e) {
              if (errors.length < 5) {
                errors.push(`${tabInfo.url}: ${e.message}`);
              }
              console.error(`zenSync: Failed to open tab ${tabInfo.url}:`, e);
            }
          }

          // Invalidate tab caches
          gB.tabContainer._invalidateCachedTabs?.();
          gB.tabContainer._invalidateCachedVisibleTabs?.();
          if (gZW) {
            gZW.updateTabsContainers?.();
          }

          return { opened, foldersCreated, errors };
        },

        /**
         * Switch to a workspace by UUID.
         */
        async switchToWorkspace(uuid) {
          const win = Services.wm.getMostRecentWindow("navigator:browser");
          if (!win || !win.gZenWorkspaces) {
            throw new Error("Zen workspaces not available");
          }

          const workspace = win.gZenWorkspaces.getWorkspaceFromId(uuid);
          if (workspace) {
            await win.gZenWorkspaces.changeWorkspace(workspace);
          }
        },
      },
    };
  }
};
