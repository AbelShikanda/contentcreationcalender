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
        location.href = "/org/" + id + "/monthly-calendar";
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
          location.href = "/org/" + result.data.id + "/monthly-calendar";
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
})();
