(function () {
  const navLinks = Array.from(document.querySelectorAll('[data-settings-target]'));
  const sections = Array.from(document.querySelectorAll('[data-settings-section]'));
  const savebar = document.getElementById('settings-savebar');
  const dirtyLabel = document.getElementById('settings-dirty-section');
  const saveButton = document.getElementById('settings-save');
  const discardButton = document.getElementById('settings-discard');
  const forms = Array.from(document.querySelectorAll('[data-settings-form]'));
  const initial = new Map();
  let activeSection = 'profile';
  let currentOrgName = window.SETTINGS_ORG_NAME || '';
  let editingPillarId = null;
  let updatesCheck = null;

  const help = {
    profile: {
      title: 'Organization profile',
      copy: 'Keep legal and contact details current so reports, approvals and generated content point to the right organization.',
    },
    brand: {
      title: 'Brand identity',
      copy: 'Centralize visual and language guidance so every generated draft stays aligned with the organization brand.',
    },
    strategy: {
      title: 'Content strategy',
      copy: 'Define the audience, objectives and recurring pillars that guide scheduling, ideas and generation.',
    },
    integrations: {
      title: 'Integrations',
      copy: 'Review the social profiles and intelligence sources available to this organization. Secrets are never shown.',
    },
    ai: {
      title: 'AI configuration',
      copy: 'Connect a model provider, then choose which generation and intelligence features it may assist. Keys stay encrypted.',
    },
    scheduling: {
      title: 'Scheduling preferences',
      copy: 'See the scheduler runtime and per-platform publishing defaults currently used by the workspace.',
    },
    security: {
      title: 'Security & data',
      copy: 'Understand the workspace access model, storage footprint and organization data controls.',
    },
    updates: {
      title: 'Application updates',
      copy: 'Check whether a newer release is available and install it only when you choose. Your workspace data is preserved.',
    },
    activity: {
      title: 'Activity',
      copy: 'Review recent real record changes across knowledge and content. No immutable audit log is configured.',
    },
  };

  const PROVIDER_DEFAULTS = {
    openai: 'https://api.openai.com/v1',
    'opencode-go': 'https://opencode.ai/inference/go/openai/v1',
    opencode: 'https://opencode.ai/inference/v1',
    deepseek: 'https://api.deepseek.com/v1',
    anthropic: 'https://api.anthropic.com/v1',
    google: 'https://generativelanguage.googleapis.com/v1beta',
    ollama: 'http://localhost:11434/v1',
    lmstudio: 'http://localhost:1234/v1',
  };

  const PROVIDER_MODELS = {
    openai: 'Model ID from your OpenAI console',
    'opencode-go': 'deepseek-v4-pro',
    opencode: 'Model ID from OpenCode Console',
    deepseek: 'deepseek-chat',
    anthropic: 'Model ID from your Anthropic console',
    google: 'Gemini model ID from AI Studio',
    ollama: 'llama3.1',
    lmstudio: 'Local model ID',
  };

  const PROVIDER_HINTS = {
    openai: 'OpenAI-compatible chat API: Bearer auth against /chat/completions.',
    'opencode-go': 'OpenCode Go uses Bearer auth plus the x-opencode-session header. Confirm deepseek-v4-pro at /v1/models, and enable the Global region for DeepSeek V4 Pro in Console → Settings → Privacy.',
    opencode: 'OpenCode Console pay-as-you-go endpoint: Bearer auth against /chat/completions.',
    deepseek: 'Direct DeepSeek API: Bearer auth. Model IDs include deepseek-chat and deepseek-reasoner.',
    anthropic: 'Anthropic Messages API: sends x-api-key and anthropic-version headers.',
    google: 'Google generateContent API: sends x-goog-api-key. Use a Gemini model ID.',
    ollama: 'Local Ollama server: no API key required. Start it with ollama serve.',
    lmstudio: 'Local LM Studio server: no API key required. Enable its OpenAI-compatible server.',
  };

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function toast(message, kind) {
    if (window.showToast) window.showToast(message, kind || 'success');
  }
  async function api(url, method, body) {
    const response = await fetch(url, {
      method: method || 'GET',
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || ('HTTP ' + response.status));
    return payload;
  }

  function formByName(name) {
    return forms.find((form) => form.dataset.settingsForm === name) || null;
  }

  function capture(form) {
    const result = {};
    Array.from(form.elements).forEach((field) => {
      if (!field.name) return;
      if (field.type === 'checkbox') result[field.name] = field.checked;
      else if (field.type === 'radio') { if (field.checked) result[field.name] = field.value; }
      else result[field.name] = field.value;
    });
    return result;
  }

  function captureKey(form) {
    return JSON.stringify(capture(form));
  }

  function setFormValues(form, values) {
    Array.from(form.elements).forEach((field) => {
      if (!field.name || !(field.name in values)) return;
      if (field.type === 'checkbox') field.checked = !!values[field.name];
      else if (field.type !== 'radio') field.value = values[field.name];
    });
  }

  function isDirty(form) {
    return !!form && captureKey(form) !== initial.get(form);
  }

  function anyDirty() {
    return forms.some((form) => isDirty(form));
  }

  function activeForm() {
    const section = document.querySelector('[data-settings-section="' + activeSection + '"]');
    return section ? section.querySelector('[data-settings-form]') : null;
  }

  function showSavebar() {
    const form = activeForm();
    if (!form) {
      if (savebar) savebar.hidden = true;
      return;
    }
    const dirty = isDirty(form);
    if (savebar) savebar.hidden = !dirty;
    const label = navLinks.find((link) => link.dataset.settingsTarget === activeSection);
    if (dirtyLabel) dirtyLabel.textContent = label ? label.textContent.trim() : 'this section';
  }

  function clearErrors(form) {
    form.querySelectorAll('[data-error-for]').forEach((el) => { el.textContent = ''; });
    form.querySelectorAll('.is-invalid').forEach((el) => el.classList.remove('is-invalid'));
  }

  function setError(form, name, message) {
    const target = form.querySelector('[data-error-for="' + name + '"]');
    if (target) target.textContent = message;
    const field = form.querySelector('[name="' + name + '"]');
    if (field) field.classList.add('is-invalid');
  }

  function validUrl(value) {
    if (!value) return true;
    try {
      const url = new URL(value);
      return url.protocol === 'http:' || url.protocol === 'https:';
    } catch (err) { return false; }
  }

  function validEmail(value) {
    return !value || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
  }

  function validateForm(name, form) {
    clearErrors(form);
    const values = capture(form);
    let valid = true;
    if (name === 'profile') {
      if (!String(values.org_name || '').trim()) { setError(form, 'org_name', 'Organization name is required.'); valid = false; }
      if (!String(values.company_name || '').trim()) { setError(form, 'company_name', 'Company name is required.'); valid = false; }
      if (!validUrl(values.website)) { setError(form, 'website', 'Enter a valid http or https URL.'); valid = false; }
      if (!validEmail(values.contact_email)) { setError(form, 'contact_email', 'Enter a valid email address.'); valid = false; }
    }
    if (name === 'brand') {
      if (!validUrl(values.brand_logo_url)) { setError(form, 'brand_logo_url', 'Enter a valid http or https URL.'); valid = false; }
      ['brand_primary_color', 'brand_secondary_color', 'brand_accent_color'].forEach((field) => {
        if (!/^#[0-9a-fA-F]{6}$/.test(String(values[field] || ''))) {
          setError(form, field, 'Use a six-digit hex color such as #818CF8.');
          valid = false;
        }
      });
    }
    if (name === 'ai') {
      const max = Number(values.max_generations_per_day);
      if (!Number.isInteger(max) || max < 1 || max > 100) {
        setError(form, 'max_generations_per_day', 'Enter a whole number between 1 and 100.');
        valid = false;
      }
      if (values.llm_enabled) {
        if (!String(values.llm_model || '').trim()) {
          setError(form, 'llm_model', 'A model name is required when LLM assistance is enabled.');
          valid = false;
        }
        const provider = String(values.llm_provider || '');
        const base = String(values.llm_base_url || '').trim() || PROVIDER_DEFAULTS[provider] || '';
        if (!validUrl(base)) {
          setError(form, 'llm_base_url', 'Enter a valid http or https URL.');
          valid = false;
        }
      }
      if (values.llm_base_url && !validUrl(values.llm_base_url)) {
        setError(form, 'llm_base_url', 'Enter a valid http or https URL.');
        valid = false;
      }
      const temp = Number(values.llm_temperature);
      if (!Number.isFinite(temp) || temp < 0 || temp > 2) {
        setError(form, 'llm_temperature', 'Temperature must be between 0 and 2.');
        valid = false;
      }
      ['llm_max_tokens', 'llm_intel_daily_cap'].forEach((field) => {
        const value = Number(values[field]);
        if (!Number.isInteger(value) || value < 0) {
          setError(form, field, 'Enter a whole number of 0 or more.');
          valid = false;
        }
      });
    }
    return valid;
  }

  async function saveForm(name, form) {
    if (!validateForm(name, form)) return;
    const values = capture(form);
    saveButton.disabled = true;
    saveButton.textContent = 'Saving…';
    try {
      if (name === 'profile') {
        const orgName = String(values.org_name || '').trim();
        delete values.org_name;
        if (orgName !== currentOrgName) {
          await api('/api/orgs/' + SETTINGS_ORG_ID, 'POST', { name: orgName });
          currentOrgName = orgName;
          const titleChip = document.querySelector('.ws-title-chip');
          if (titleChip) titleChip.textContent = orgName;
          const pageSub = document.querySelector('.page-sub');
          if (pageSub) pageSub.textContent = orgName;
          const navOrg = document.querySelector('.settings-nav-head strong');
          if (navOrg) navOrg.textContent = orgName;
        }
        await api('/api/orgs/' + SETTINGS_ORG_ID + '/profile', 'POST', values);
      } else if (name === 'brand' || name === 'strategy') {
        await api('/api/orgs/' + SETTINGS_ORG_ID + '/profile', 'POST', values);
      } else if (name === 'ai') {
        values.prioritize_global = values.prioritize_global ? 1 : 0;
        values.auto_generate = values.auto_generate ? 1 : 0;
        values.max_generations_per_day = Number(values.max_generations_per_day);
        ['llm_enabled', 'llm_use_content', 'llm_use_ideas', 'llm_use_intelligence'].forEach((field) => {
          values[field] = values[field] ? 1 : 0;
        });
        values.llm_temperature = Number(values.llm_temperature);
        values.llm_max_tokens = Number(values.llm_max_tokens);
        values.llm_intel_daily_cap = Number(values.llm_intel_daily_cap);
        const result = await api('/api/orgs/' + SETTINGS_ORG_ID + '/generation-settings', 'POST', values);
        if (result && result.settings) {
          const status = document.querySelector('[data-llm-status]');
          if (status) {
            const ready = !!result.settings.llm_ready;
            status.textContent = ready ? 'Connected' : 'Not configured';
            status.className = 'ws-status ' + (ready ? 'level-green' : 'level-muted');
          }
          const keyField = form.querySelector('[name="llm_api_key"]');
          if (keyField) {
            keyField.value = '';
            keyField.placeholder = result.settings.llm_api_key_masked || 'Paste provider key';
          }
          const clearField = form.querySelector('[name="llm_clear_api_key"]');
          if (clearField) clearField.checked = false;
        }
      }
      initial.set(form, captureKey(form));
      showSavebar();
      toast('Settings saved');
    } catch (error) {
      toast(error.message, 'error');
      if (name === 'profile') setError(form, 'org_name', error.message);
    } finally {
      saveButton.disabled = false;
      saveButton.textContent = 'Save changes';
    }
  }

  function discardActive() {
    const form = activeForm();
    if (!form) return;
    const snapshot = JSON.parse(initial.get(form) || '{}');
    setFormValues(form, snapshot);
    clearErrors(form);
    updateBrandPreview();
    showSavebar();
    toast('Unsaved changes discarded');
  }

  function setSection(name, skipConfirm) {
    if (!name || !help[name]) name = 'profile';
    if (name === activeSection && skipConfirm) {
      // still refresh help
    }
    const form = activeForm();
    if (!skipConfirm && form && isDirty(form)) {
      if (!confirm('Discard unsaved changes in this section?')) return;
      discardActive();
    }
    activeSection = name;
    sections.forEach((section) => {
      const isActive = section.dataset.settingsSection === name;
      section.hidden = !isActive;
      section.classList.toggle('active', isActive);
    });
    navLinks.forEach((link) => link.classList.toggle('active', link.dataset.settingsTarget === name));
    const meta = help[name];
    const title = document.getElementById('settings-help-title');
    const copy = document.getElementById('settings-help-copy');
    if (title) title.textContent = meta.title;
    if (copy) copy.textContent = meta.copy;
    if (window.location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
    showSavebar();
    if (name === 'updates' && typeof updatesCheck === 'function') updatesCheck();
  }

  function updateBrandPreview() {
    const primary = document.getElementById('brand-primary-color');
    const secondary = document.getElementById('brand-secondary-color');
    const accent = document.getElementById('brand-accent-color');
    const logo = document.getElementById('settings-brand-logo');
    const preview = document.getElementById('settings-brand-preview');
    const mark = document.getElementById('settings-brand-mark');
    const tagline = document.getElementById('settings-brand-tagline');
    const name = document.getElementById('settings-brand-name');
    if (primary) {
      const swatch = document.getElementById('settings-swatch-primary');
      if (swatch) swatch.style.background = primary.value;
    }
    if (secondary) {
      const swatch = document.getElementById('settings-swatch-secondary');
      if (swatch) swatch.style.background = secondary.value;
    }
    if (accent) {
      const swatch = document.getElementById('settings-swatch-accent');
      if (swatch) swatch.style.background = accent.value;
    }
    if (preview && primary) preview.style.setProperty('--brand-preview', primary.value);
    if (mark && primary) {
      mark.style.background = 'linear-gradient(135deg,' + primary.value + ',' + (secondary ? secondary.value : primary.value) + ')';
      mark.style.color = '#08101f';
    }
    if (logo && mark) {
      const safe = validUrl(logo.value) ? logo.value : '';
      mark.textContent = safe ? '' : (currentOrgName || 'CC').slice(0, 2).toUpperCase();
    }
    if (tagline) {
      const brand = formByName('brand');
      const positioning = brand ? brand.querySelector('[name="brand_positioning"]') : null;
      tagline.textContent = (positioning && positioning.value) || 'Brand positioning will appear here.';
    }
    if (name) name.textContent = currentOrgName;
  }

  function bindColorControls() {
    document.querySelectorAll('[data-color-picker]').forEach((picker) => {
      const target = document.getElementById(picker.dataset.colorPicker);
      if (!target) return;
      picker.addEventListener('input', () => { target.value = picker.value.toUpperCase(); updateBrandPreview(); showSavebar(); });
      target.addEventListener('input', () => {
        if (/^#[0-9a-fA-F]{6}$/.test(target.value)) picker.value = target.value;
        updateBrandPreview();
        showSavebar();
      });
    });
  }

  function pillarRow(pillar) {
    return '<div class="settings-pillar-row" data-pillar-id="' + esc(pillar.id) + '" data-pillar-name="' + esc(pillar.name) + '" data-pillar-type="' + esc(pillar.pillar_type) + '" data-pillar-active="' + (pillar.active === 0 || pillar.active === false ? '0' : '1') + '" data-pillar-description="' + esc(pillar.description || '') + '">' +
      '<span class="settings-pillar-mark">' + esc(String(pillar.name).slice(0, 2).toUpperCase()) + '</span>' +
      '<div><strong>' + esc(pillar.name) + '</strong><small>' + esc(String(pillar.pillar_type || 'primary').charAt(0).toUpperCase() + String(pillar.pillar_type || 'primary').slice(1)) + (pillar.description ? ' · ' + esc(String(pillar.description).slice(0, 90)) : '') + '</small></div>' +
      '<span class="ws-status ' + (pillar.active === 0 ? 'level-muted' : 'level-green') + '">' + (pillar.active === 0 ? 'Paused' : 'Active') + '</span>' +
      '<button type="button" class="ws-icon-btn" data-pillar-edit="' + esc(pillar.id) + '" aria-label="Edit ' + esc(pillar.name) + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4l10-10-4-4L4 16Z"/><path d="m14 6 4 4"/></svg></button>' +
      '<button type="button" class="ws-icon-btn ws-icon-btn-danger" data-pillar-delete="' + esc(pillar.id) + '" aria-label="Delete ' + esc(pillar.name) + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M7 7l1 14h8l1-14"/></svg></button>' +
      '</div>';
  }

  function bindPillars() {
    const form = document.getElementById('settings-pillar-form');
    const list = document.getElementById('settings-pillar-list');
    if (!form || !list) return;
    const idField = document.getElementById('settings-pillar-id');
    const nameField = document.getElementById('settings-pillar-name');
    const typeField = document.getElementById('settings-pillar-type');
    const activeField = document.getElementById('settings-pillar-active');
    const descriptionField = document.getElementById('settings-pillar-description');
    const save = document.getElementById('settings-pillar-save');
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const name = (nameField.value || '').trim();
      if (!name) { toast('Pillar name is required', 'error'); nameField.focus(); return; }
      const payload = { name, pillar_type: typeField.value, description: descriptionField.value || '', active: activeField.value === '1' };
      save.disabled = true;
      save.textContent = 'Saving…';
      try {
        if (editingPillarId) {
          await api('/api/pillars/' + editingPillarId, 'PUT', payload);
          const existing = list.querySelector('[data-pillar-id="' + editingPillarId + '"]');
          if (existing) existing.outerHTML = pillarRow({ id: editingPillarId, ...payload });
          toast('Pillar updated');
        } else {
          const result = await api('/api/orgs/' + SETTINGS_ORG_ID + '/pillars', 'POST', payload);
          const row = pillarRow(result.pillar || { id: result.id, ...payload });
          const empty = list.querySelector('.ws-empty-copy');
          if (empty) empty.remove();
          list.insertAdjacentHTML('beforeend', row);
          toast('Pillar added');
        }
        editingPillarId = null;
        idField.value = '';
        form.reset();
        save.textContent = 'Add pillar';
      } catch (error) {
        toast(error.message, 'error');
      } finally {
        save.disabled = false;
        if (!save.textContent.includes('…')) save.textContent = editingPillarId ? 'Update pillar' : 'Add pillar';
      }
    });
    list.addEventListener('click', async (event) => {
      const edit = event.target.closest('[data-pillar-edit]');
      if (edit) {
        const row = edit.closest('[data-pillar-row]') || edit.closest('.settings-pillar-row');
        if (!row) return;
        editingPillarId = Number(row.dataset.pillarId);
        nameField.value = row.dataset.pillarName || '';
        typeField.value = row.dataset.pillarType || 'primary';
        activeField.value = row.dataset.pillarActive === '0' ? '0' : '1';
        descriptionField.value = row.dataset.pillarDescription || '';
        idField.value = String(editingPillarId);
        save.textContent = 'Update pillar';
        nameField.focus();
        return;
      }
      const remove = event.target.closest('[data-pillar-delete]');
      if (remove) {
        const row = remove.closest('.settings-pillar-row');
        if (!row) return;
        if (!confirm('Delete this content pillar?')) return;
        try {
          await api('/api/pillars/' + remove.dataset.pillarDelete, 'DELETE');
          row.remove();
          if (editingPillarId === Number(remove.dataset.pillarDelete)) {
            editingPillarId = null;
            form.reset();
            save.textContent = 'Add pillar';
          }
          toast('Pillar deleted');
        } catch (error) { toast(error.message, 'error'); }
      }
    });
  }

  function bindLlm() {
    const card = document.querySelector('[data-llm-card]');
    const form = formByName('ai');
    if (!card || !form) return;
    const provider = form.querySelector('[data-llm-provider]');
    const base = form.querySelector('[data-llm-base]');
    const model = form.querySelector('[data-llm-model]');
    const hint = card.querySelector('[data-llm-hint]');
    let lastProvider = provider ? provider.value : 'openai';

    function providerDefault(name) {
      return PROVIDER_DEFAULTS[name] || '';
    }

    function refreshProviderHints(fillBase) {
      const name = provider ? provider.value : 'openai';
      if (base) {
        const current = base.value.trim();
        const previousDefault = providerDefault(lastProvider);
        if (fillBase && (!current || current === previousDefault)) {
          base.value = providerDefault(name);
        }
        base.placeholder = providerDefault(name) || 'Provider default';
      }
      if (model) model.placeholder = PROVIDER_MODELS[name] || 'Model ID from provider';
      if (hint) hint.textContent = PROVIDER_HINTS[name] || '';
      lastProvider = name;
    }

    if (provider) provider.addEventListener('change', () => {
      refreshProviderHints(true);
      showSavebar();
    });
    refreshProviderHints(false);
    const test = card.querySelector('[data-llm-test]');
    const resultEl = card.querySelector('[data-llm-test-result]');
    if (test) test.addEventListener('click', async () => {
      const values = capture(form);
      test.disabled = true;
      test.textContent = 'Testing…';
      try {
        const payload = {
          provider: values.llm_provider,
          base_url: values.llm_base_url,
          model: values.llm_model,
          api_key: values.llm_api_key,
        };
        if (!payload.api_key) delete payload.api_key;
        const result = await api('/api/orgs/' + SETTINGS_ORG_ID + '/llm/test', 'POST', payload);
        if (resultEl) resultEl.textContent = 'Connection succeeded using ' + (result.model || 'the configured model') + '.';
        toast('LLM connection works');
      } catch (error) {
        if (resultEl) resultEl.textContent = error.message;
        toast(error.message, 'error');
      } finally {
        test.disabled = false;
        test.textContent = 'Test connection';
      }
    });
  }

  function bindUpdates() {
    const section = document.querySelector('[data-settings-section="updates"]');
    if (!section) return;
    const checkBtn = section.querySelector('[data-updates-check]');
    const applyBtn = section.querySelector('[data-updates-apply]');
    const statusBadge = document.getElementById('settings-update-status-badge');
    const currentEl = document.getElementById('settings-current-version');
    const latestEl = document.getElementById('settings-latest-version');
    const checkedEl = document.getElementById('settings-update-checked');
    const messageEl = document.getElementById('settings-update-message');
    const notesEl = document.getElementById('settings-update-notes');
    const notesBody = document.getElementById('settings-update-notes-body');
    const releaseLink = section.querySelector('[data-updates-release-link]');
    const restartEl = document.getElementById('settings-update-restart');
    const pill = document.getElementById('update-available-link');
    let latestStatus = null;
    let loaded = false;

    function setBadge(text, level) {
      if (!statusBadge) return;
      statusBadge.textContent = text;
      statusBadge.className = 'ws-status ' + (level || 'level-muted');
    }

    function formatChecked(value) {
      if (!value) return 'Never';
      const parsed = new Date(value);
      if (Number.isNaN(parsed.getTime())) return value;
      return parsed.toLocaleString();
    }

    function setUpdateBadges(visible) {
      document.querySelectorAll('[data-update-badge]').forEach((el) => { el.hidden = !visible; });
      if (pill) pill.hidden = !visible;
    }

    function renderStatus(data) {
      latestStatus = data;
      if (currentEl) currentEl.textContent = 'v' + (data.current_version || '0.0.0');
      if (latestEl) latestEl.textContent = data.latest_version ? 'v' + data.latest_version : '—';
      if (checkedEl) checkedEl.textContent = formatChecked(data.checked_at);
      if (releaseLink && data.release_url) releaseLink.href = data.release_url;
      if (notesEl && notesBody) {
        if (data.release_notes) {
          notesEl.hidden = false;
          notesBody.textContent = data.release_notes;
        } else {
          notesEl.hidden = true;
          notesBody.textContent = '';
        }
      }
      if (data.update_available) {
        setBadge('Update available', 'level-medium');
        if (messageEl) {
          messageEl.textContent = 'Version ' + data.latest_version + ' is available. Install it whenever you are ready — nothing updates automatically.';
        }
        if (applyBtn) {
          applyBtn.hidden = false;
          applyBtn.disabled = false;
          applyBtn.textContent = 'Update to v' + data.latest_version;
        }
        if (restartEl) restartEl.hidden = true;
        setUpdateBadges(true);
      } else {
        setBadge('Up to date', 'level-green');
        if (messageEl) messageEl.textContent = 'You are running the latest available version.';
        if (applyBtn) applyBtn.hidden = true;
        if (restartEl) restartEl.hidden = true;
        setUpdateBadges(false);
      }
    }

    async function checkUpdates(force, silent) {
      if (checkBtn) {
        checkBtn.disabled = true;
        checkBtn.textContent = 'Checking…';
      }
      setBadge('Checking…', 'level-muted');
      try {
        const data = await api('/api/updates/check' + (force ? '?force=1' : ''), 'GET');
        loaded = true;
        renderStatus(data);
        if (!silent) toast(data.update_available ? 'Update v' + data.latest_version + ' is available.' : 'You are up to date.');
      } catch (error) {
        setBadge('Check failed', 'level-high');
        if (messageEl) messageEl.textContent = error.message || 'Could not check for updates.';
        if (!silent) toast(error.message || 'Could not check for updates.', 'error');
      } finally {
        if (checkBtn) {
          checkBtn.disabled = false;
          checkBtn.textContent = 'Check for updates';
        }
      }
    }

    if (checkBtn) checkBtn.addEventListener('click', () => checkUpdates(true, false));

    if (applyBtn) applyBtn.addEventListener('click', async () => {
      if (!latestStatus || !latestStatus.update_available) return;
      const version = latestStatus.latest_version;
      const confirmed = confirm(
        'Download and install Content Calendar v' + version + '? ' +
        'Your database, uploads and secret key will be preserved. ' +
        'You will need to restart the app afterwards.'
      );
      if (!confirmed) return;
      applyBtn.disabled = true;
      applyBtn.textContent = 'Updating…';
      if (restartEl) restartEl.hidden = true;
      try {
        const result = await api('/api/updates/apply', 'POST');
        latestStatus = Object.assign({}, latestStatus, {
          current_version: result.version || version,
          latest_version: result.version || version,
          update_available: false,
        });
        if (currentEl) currentEl.textContent = 'v' + (result.version || version);
        if (latestEl) latestEl.textContent = 'v' + (result.version || version);
        setBadge('Update installed', 'level-medium');
        if (messageEl) messageEl.textContent = result.message || ('Updated to v' + (result.version || version) + '. Restart the app to finish.');
        if (applyBtn) applyBtn.hidden = true;
        if (restartEl) {
          restartEl.hidden = false;
          restartEl.textContent = result.message || ('Updated to v' + (result.version || version) + '. Restart Content Calendar to load the new version.');
        }
        setUpdateBadges(false);
        toast('Update installed — restart the app to finish.');
      } catch (error) {
        setBadge('Update failed', 'level-high');
        if (messageEl) messageEl.textContent = error.message || 'Update could not be installed.';
        toast(error.message || 'Update could not be installed.', 'error');
        applyBtn.disabled = false;
        applyBtn.textContent = 'Update to v' + version;
      }
    });

    updatesCheck = () => {
      if (!loaded) checkUpdates(false, true);
    };
  }

  function bindMetaPerformance() {
    const saveBtn = document.getElementById('meta-save-integration');
    const testBtn = document.getElementById('meta-test-integration');
    const syncBtn = document.getElementById('meta-sync-all');
    const statusEl = document.getElementById('meta-integration-status');
    const resultEl = document.getElementById('meta-integration-result');
    if (!saveBtn && !testBtn && !syncBtn) return;

    function currentPayload() {
      return {
        account_id: (document.getElementById('meta-account-id') || {}).value || '',
        currency: (document.getElementById('meta-currency') || {}).value || '',
        access_token: (document.getElementById('meta-access-token') || {}).value || '',
        clear_token: !!(document.getElementById('meta-clear-token') || {}).checked,
      };
    }

    function renderIntegration(integration, extra) {
      if (statusEl && integration) {
        statusEl.textContent = integration.connected ? 'Connected' : 'Not configured';
        statusEl.className = 'ws-status ' + (integration.connected ? 'level-green' : 'level-muted');
      }
      if (resultEl) {
        const bits = [];
        if (extra) bits.push(extra);
        if (integration && integration.account_name) bits.push(integration.account_name);
        if (integration && integration.last_sync_at) bits.push('Last sync ' + integration.last_sync_at.slice(0, 16));
        if (integration && integration.last_error) bits.push(integration.last_error);
        resultEl.textContent = bits.join(' · ');
      }
    }

    if (saveBtn) saveBtn.addEventListener('click', async () => {
      saveBtn.disabled = true;
      try {
        const result = await api('/api/orgs/' + SETTINGS_ORG_ID + '/performance-integration', 'POST', currentPayload());
        renderIntegration(result.integration, 'Saved');
        const tokenInput = document.getElementById('meta-access-token');
        if (tokenInput) tokenInput.value = '';
        if (document.getElementById('meta-clear-token')) document.getElementById('meta-clear-token').checked = false;
        toast('Meta performance integration saved.');
      } catch (error) {
        toast(error.message || 'Could not save Meta integration.', 'error');
      } finally {
        saveBtn.disabled = false;
      }
    });

    if (testBtn) testBtn.addEventListener('click', async () => {
      testBtn.disabled = true;
      try {
        const payload = currentPayload();
        const result = await api('/api/orgs/' + SETTINGS_ORG_ID + '/performance-integration/test', 'POST', {
          account_id: payload.account_id, access_token: payload.access_token,
        });
        renderIntegration(result.integration, 'Connection OK: ' + ((result.account && (result.account.name || result.account.id)) || 'account verified'));
        toast('Meta connection successful.');
      } catch (error) {
        toast(error.message || 'Meta connection failed.', 'error');
        if (resultEl) resultEl.textContent = error.message || 'Meta connection failed.';
      } finally {
        testBtn.disabled = false;
      }
    });

    if (syncBtn) syncBtn.addEventListener('click', async () => {
      syncBtn.disabled = true;
      syncBtn.textContent = 'Syncing…';
      try {
        const result = await api('/api/orgs/' + SETTINGS_ORG_ID + '/performance-integration/sync', 'POST');
        const rows = result.results || [];
        const okCount = rows.filter((item) => item.ok).length;
        const failed = rows.filter((item) => !item.ok);
        renderIntegration(result.integration, rows.length
          ? 'Synced ' + okCount + ' of ' + rows.length + ' linked task(s)' + (failed.length ? ' · ' + failed[0].error : '')
          : 'No linked Meta ad tasks to sync');
        toast(rows.length ? 'Synced ' + okCount + ' of ' + rows.length + ' linked task(s).' : 'No linked Meta ad tasks to sync.');
      } catch (error) {
        toast(error.message || 'Sync failed.', 'error');
      } finally {
        syncBtn.disabled = false;
        syncBtn.textContent = 'Sync linked tasks';
      }
    });
  }

  function bindServerRestart() {
    const button = document.getElementById('settings-restart-server');
    if (!button) return;
    const statusEl = document.getElementById('settings-server-status');
    const messageEl = document.getElementById('settings-restart-message');
    const manualLink = document.getElementById('settings-restart-manual-link');

    function sleep(ms) {
      return new Promise((resolve) => setTimeout(resolve, ms));
    }

    async function waitForServerAndReload() {
      if (manualLink) manualLink.hidden = true;
      await sleep(1300);
      const deadline = Date.now() + 25000;
      while (Date.now() < deadline) {
        try {
          const response = await fetch('/api/health?t=' + Date.now(), { cache: 'no-store' });
          if (response.ok) {
            if (messageEl) messageEl.textContent = 'Server restarted. Reloading…';
            if (statusEl) {
              statusEl.textContent = 'Restarted';
              statusEl.className = 'ws-status level-green';
            }
            await sleep(350);
            const nextUrl = new URL(window.location.href);
            nextUrl.searchParams.set('restarted', String(Date.now()));
            window.location.replace(nextUrl.toString());
            return;
          }
        } catch (error) {
          // Expected while the server process is being replaced.
        }
        await sleep(500);
      }
      if (statusEl) {
        statusEl.textContent = 'Restart timed out';
        statusEl.className = 'ws-status level-high';
      }
      if (messageEl) messageEl.textContent = 'The server did not come back within 25 seconds. Check the server log or reload manually.';
      if (manualLink) manualLink.hidden = false;
      button.disabled = false;
      button.textContent = 'Restart server & app';
    }

    button.addEventListener('click', async () => {
      const confirmed = confirm(
        'Restart the local server and reload the application? ' +
        'The app will be briefly unavailable. Your data is preserved.'
      );
      if (!confirmed) return;
      button.disabled = true;
      button.textContent = 'Restarting…';
      if (statusEl) {
        statusEl.textContent = 'Restarting…';
        statusEl.className = 'ws-status level-medium';
      }
      if (messageEl) messageEl.textContent = 'Waiting for the server to restart…';
      try {
        await api('/api/system/restart', 'POST');
        await waitForServerAndReload();
      } catch (error) {
        if (messageEl) messageEl.textContent = error.message || 'Restart request failed.';
        if (statusEl) {
          statusEl.textContent = 'Restart failed';
          statusEl.className = 'ws-status level-high';
        }
        button.disabled = false;
        button.textContent = 'Restart server & app';
      }
    });
  }

  function bind() {
    forms.forEach((form) => initial.set(form, captureKey(form)));
    navLinks.forEach((link) => link.addEventListener('click', () => setSection(link.dataset.settingsTarget)));
    forms.forEach((form) => {
      form.addEventListener('input', showSavebar);
      form.addEventListener('change', showSavebar);
    });
    if (saveButton) saveButton.addEventListener('click', () => {
      const form = activeForm();
      if (form) saveForm(activeSection, form);
    });
    if (discardButton) discardButton.addEventListener('click', discardActive);
    document.querySelectorAll('[data-check-social]').forEach((button) => {
      button.addEventListener('click', async () => {
        button.disabled = true;
        button.textContent = 'Checking…';
        try {
          const result = await api('/api/social-profiles/' + button.dataset.checkSocial + '/check', 'POST');
          toast(result.error ? 'Check result: ' + result.error : 'Connection checked', result.error ? 'error' : 'success');
        } catch (error) {
          toast(error.message, 'error');
        } finally {
          button.disabled = false;
          button.textContent = 'Check connection';
        }
      });
    });
    const deleteOrg = document.getElementById('settings-delete-org');
    if (deleteOrg) deleteOrg.addEventListener('click', async () => {
      const typed = prompt('Type the organization name to confirm deletion: ' + currentOrgName);
      if (typed === null) return;
      if (typed.trim() !== currentOrgName) {
        toast('Organization name did not match. Nothing was deleted.', 'error');
        return;
      }
      if (!confirm('Delete "' + currentOrgName + '" and all of its data? This cannot be undone.')) return;
      try {
        await api('/api/orgs/' + SETTINGS_ORG_ID, 'DELETE');
        location.href = '/';
      } catch (error) { toast(error.message, 'error'); }
    });
    window.addEventListener('beforeunload', (event) => {
      if (!anyDirty()) return;
      event.preventDefault();
      event.returnValue = '';
    });
    bindColorControls();
    bindPillars();
    bindLlm();
    bindMetaPerformance();
    bindUpdates();
    bindServerRestart();
    updateBrandPreview();
    const initialSection = (location.hash || '').replace('#', '');
    setSection(help[initialSection] ? initialSection : 'profile', true);
  }

  bind();
})();
