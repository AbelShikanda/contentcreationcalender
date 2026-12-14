// Shared shell behavior for the Content Calendar workspace.
(function () {
  const body = document.body;
  const STORAGE_KEY = "cc.sidebarCollapsed";
  let lastFocused = null;

  if (localStorage.getItem(STORAGE_KEY) === "1") {
    body.classList.add("sidebar-collapsed");
  }

  window.toggleSidebar = function () {
    body.classList.toggle("sidebar-open");
  };

  window.toggleSidebarCollapse = function () {
    body.classList.toggle("sidebar-collapsed");
    localStorage.setItem(STORAGE_KEY, body.classList.contains("sidebar-collapsed") ? "1" : "0");
  };

  document.querySelectorAll(".side-link").forEach(function (link) {
    link.addEventListener("click", function () {
      body.classList.remove("sidebar-open");
    });
  });

  const todayPill = document.getElementById("today-pill");
  if (todayPill) {
    todayPill.textContent = new Date().toLocaleDateString(undefined, {
      weekday: "short",
      month: "short",
      day: "numeric",
    });
  }

  const orgSelect = document.getElementById("org-select");
  if (orgSelect) {
    orgSelect.addEventListener("change", function () {
      const id = orgSelect.value;
      fetch("/api/orgs/switch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ org_id: id }),
      }).then(function () {
        location.href = "/org/" + id + "/dashboard";
      });
    });
  }

  const addOrg = document.getElementById("add-org");
  if (addOrg) {
    addOrg.addEventListener("click", function () {
      openOrgModal();
    });
  }

  window.openOrgModal = function () {
    const modal = document.getElementById("org-modal");
    if (!modal) return;
    lastFocused = document.activeElement;
    const input = document.getElementById("new-org-name");
    const error = document.getElementById("org-modal-error");
    if (input) input.value = "";
    if (error) error.textContent = "";
    modal.style.display = "block";
    if (input) setTimeout(function () { input.focus(); }, 30);
  };

  window.closeOrgModal = function () {
    const modal = document.getElementById("org-modal");
    if (modal) modal.style.display = "none";
    if (lastFocused && typeof lastFocused.focus === "function") lastFocused.focus();
    lastFocused = null;
  };

  window.createOrg = function () {
    const input = document.getElementById("new-org-name");
    const error = document.getElementById("org-modal-error");
    const btn = document.getElementById("org-create-btn");
    const name = input ? input.value.trim() : "";
    if (!name) {
      if (error) error.textContent = "Enter an organization name.";
      return;
    }
    if (error) error.textContent = "";
    if (btn) { btn.disabled = true; btn.textContent = "Creating..."; }
    fetch("/api/orgs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name }),
    })
      .then(function (r) {
        return r.json().then(function (data) {
          return { ok: r.ok, data: data };
        });
      })
      .then(function (result) {
        if (result.ok && result.data.id) {
          location.href = "/org/" + result.data.id + "/dashboard";
        } else {
          if (error) error.textContent = (result.data && result.data.error) || "Could not create organization.";
        }
      })
      .catch(function () {
        if (error) error.textContent = "Could not create organization — server unreachable.";
      })
      .finally(function () {
        if (btn) { btn.disabled = false; btn.textContent = "Create"; }
      });
  };

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      const modal = document.getElementById("org-modal");
      if (modal && modal.style.display === "block") window.closeOrgModal();
      const installModal = document.getElementById("pwa-install-modal");
      if (installModal && installModal.style.display === "block") window.closeInstallHelp();
    }
    if (event.key === "Enter") {
      const modal = document.getElementById("org-modal");
      if (modal && modal.style.display === "block" && event.target.id === "new-org-name") {
        event.preventDefault();
        window.createOrg();
      }
    }
    if (event.key === "Tab") {
      const modal = document.getElementById("org-modal");
      if (!modal || modal.style.display !== "block") return;
      const focusable = modal.querySelectorAll('button, input, select, textarea, a[href]');
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  window.showToast = function (message, kind) {
    let host = document.getElementById("toast-host");
    if (!host) {
      host = document.createElement("div");
      host.id = "toast-host";
      host.className = "toast-host";
      host.setAttribute("role", "status");
      host.setAttribute("aria-live", "polite");
      document.body.appendChild(host);
    }
    const toast = document.createElement("div");
    toast.className = "toast " + (kind === "error" ? "toast-error" : "toast-success");
    toast.textContent = message;
    host.appendChild(toast);
    setTimeout(function () {
      toast.classList.add("toast-out");
      setTimeout(function () { toast.remove(); }, 250);
    }, 3200);
  };

  // ---------- Installable app (PWA) ----------
  const INSTALL_BANNER_KEY = "cc.installBannerDismissed";
  let deferredInstallPrompt = null;

  function isStandaloneApp() {
    return (
      window.matchMedia("(display-mode: standalone)").matches ||
      window.matchMedia("(display-mode: minimal-ui)").matches ||
      window.navigator.standalone === true
    );
  }

  function installUiElements() {
    return {
      button: document.getElementById("pwa-install-btn"),
      banner: document.getElementById("pwa-install-banner"),
      modal: document.getElementById("pwa-install-modal"),
    };
  }

  function installBannerDismissed() {
    try {
      return localStorage.getItem(INSTALL_BANNER_KEY) === "1";
    } catch (e) {
      return false;
    }
  }

  function refreshInstallUi() {
    const els = installUiElements();
    if (!els.button) return;
    if (isStandaloneApp()) {
      body.classList.add("pwa-standalone");
      els.button.hidden = true;
      if (els.banner) els.banner.hidden = true;
      return;
    }
    els.button.hidden = false;
    if (els.banner) {
      els.banner.hidden = installBannerDismissed();
    }
  }

  function installHelpContent() {
    const ua = navigator.userAgent.toLowerCase();
    const isIOS = /iphone|ipad|ipod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const isMac = /macintosh|mac os x/.test(ua) && !isIOS;
    const isAndroid = /android/.test(ua);
    if (isIOS) {
      return {
        lead: "Add Content Calendar to your Home Screen:",
        steps: [
          "Open this page in Safari.",
          "Tap the Share button, then choose “Add to Home Screen”.",
          "Tap Add — the app opens full screen from the new icon.",
        ],
      };
    }
    if (isAndroid) {
      return {
        lead: "Install Content Calendar on your device:",
        steps: [
          "Open the browser menu (⋮).",
          "Choose “Install app” or “Add to Home screen”.",
          "Confirm — the shortcut is added to your home screen and app drawer.",
        ],
      };
    }
    if (isMac) {
      return {
        lead: "Install Content Calendar on your Mac:",
        steps: [
          "Safari: choose File → Add to Dock.",
          "Chrome or Edge: click the install icon in the address bar, or open the menu and choose Install Content Calendar.",
          "To pin it to the Dock, right-click the installed app in the Dock and choose Options → Keep in Dock.",
        ],
      };
    }
    return {
      lead: "Install Content Calendar on your desktop:",
      steps: [
        "Chrome or Edge: click the install icon in the address bar, or open the browser menu → Install Content Calendar (Apps → Install this site as an app).",
        "Windows: the install dialog can create a desktop shortcut — tick “Pin to taskbar” or “Create desktop shortcut” if those options are shown.",
        "If the taskbar option wasn't offered, right-click the installed app on the taskbar or in the Start menu → Pin to taskbar.",
        "Linux: the installed app appears in your applications menu, where you can add it to the dock/taskbar.",
      ],
    };
  }

  function openInstallHelp() {
    const els = installUiElements();
    if (!els.modal) return;
    const content = installHelpContent();
    const lead = document.getElementById("pwa-install-lead");
    const steps = document.getElementById("pwa-install-steps");
    const note = document.getElementById("pwa-install-note");
    const nativeBtn = document.getElementById("pwa-install-native-btn");
    if (lead) lead.textContent = content.lead;
    if (steps) {
      steps.textContent = "";
      content.steps.forEach(function (step) {
        const li = document.createElement("li");
        li.textContent = step;
        steps.appendChild(li);
      });
    }
    if (note) {
      const localHost = ["localhost", "127.0.0.1", "::1"].indexOf(location.hostname) !== -1;
      if (!window.isSecureContext && !localHost) {
        note.textContent = "Automatic install needs HTTPS or localhost. On a LAN address, open the app via localhost or serve it over HTTPS to enable the install prompt.";
      } else {
        note.textContent = "Your browser controls the install dialog and shortcut placement; the app will ask before creating one.";
      }
    }
    if (nativeBtn) nativeBtn.hidden = !deferredInstallPrompt;
    els.modal.style.display = "block";
  }

  window.closeInstallHelp = function () {
    const els = installUiElements();
    if (els.modal) els.modal.style.display = "none";
  };

  window.dismissInstallBanner = function () {
    const els = installUiElements();
    try {
      localStorage.setItem(INSTALL_BANNER_KEY, "1");
    } catch (e) {
      // Ignore storage failures; hide for this session.
    }
    if (els.banner) els.banner.hidden = true;
  };

  window.promptInstallApp = function () {
    if (deferredInstallPrompt) {
      const promptEvent = deferredInstallPrompt;
      deferredInstallPrompt = null;
      const nativeBtn = document.getElementById("pwa-install-native-btn");
      if (nativeBtn) nativeBtn.hidden = true;
      promptEvent.prompt();
      promptEvent.userChoice
        .then(function (choice) {
          if (choice && choice.outcome === "accepted") {
            window.closeInstallHelp();
            refreshInstallUi();
            if (window.showToast) window.showToast("Installation requested — check your desktop or app list.");
          }
        })
        .catch(function () {});
      return;
    }
    openInstallHelp();
  };

  window.addEventListener("beforeinstallprompt", function (event) {
    event.preventDefault();
    deferredInstallPrompt = event;
    refreshInstallUi();
  });

  window.addEventListener("appinstalled", function () {
    deferredInstallPrompt = null;
    try {
      localStorage.removeItem(INSTALL_BANNER_KEY);
    } catch (e) {
      // Ignore storage failures.
    }
    window.closeInstallHelp();
    refreshInstallUi();
    if (window.showToast) window.showToast("Content Calendar installed.");
  });

  refreshInstallUi();
  const standaloneQuery = window.matchMedia("(display-mode: standalone)");
  if (standaloneQuery && standaloneQuery.addEventListener) {
    standaloneQuery.addEventListener("change", refreshInstallUi);
  }

  // ---------- Application update notification ----------
  async function checkForAppUpdate() {
    const link = document.getElementById("update-available-link");
    if (!link || typeof fetch !== "function") return;
    try {
      const response = await fetch("/api/updates/check", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) return;
      const data = await response.json();
      if (!data || !data.update_available) {
        link.hidden = true;
        document.querySelectorAll("[data-update-badge]").forEach(function (el) { el.hidden = true; });
        return;
      }
      const label = document.getElementById("update-available-text");
      if (label) label.textContent = "Update v" + data.latest_version;
      link.hidden = false;
      link.title = "Version " + data.latest_version + " is available — open Settings → Updates";
      document.querySelectorAll("[data-update-badge]").forEach(function (el) { el.hidden = false; });
      try {
        const notifiedKey = "cc.updateNotified";
        if (localStorage.getItem(notifiedKey) !== data.latest_version) {
          localStorage.setItem(notifiedKey, data.latest_version);
          if (window.showToast) {
            window.showToast(
              "Update available: v" + data.latest_version + " — review it in Settings → Updates.",
              "success"
            );
          }
        }
      } catch (e) {
        // Notification dedupe storage is optional.
      }
    } catch (e) {
      // Update checks are non-blocking; ignore offline/server errors.
    }
  }

  window.checkForAppUpdate = checkForAppUpdate;
  window.addEventListener("load", function () {
    setTimeout(checkForAppUpdate, 900);
  });

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () {});
    });
  }
})();
