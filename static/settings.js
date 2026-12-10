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
      copy: 'Control generation behavior and review the organization signals that ground every draft.',
    },
    scheduling: {
      title: 'Scheduling preferences',
      copy: 'See the scheduler runtime and per-platform publishing defaults currently used by the workspace.',
    },
    security: {
      title: 'Security & data',
      copy: 'Understand the workspace access model, storage footprint and organization data controls.',
    },
    activity: {
      title: 'Activity',
      copy: 'Review recent real record changes across knowledge and content. No immutable audit log is configured.',
    },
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
        await api('/api/orgs/' + SETTINGS_ORG_ID + '/generation-settings', 'POST', values);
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
    updateBrandPreview();
    const initialSection = (location.hash || '').replace('#', '');
    setSection(help[initialSection] ? initialSection : 'profile', true);
  }

  bind();
})();
