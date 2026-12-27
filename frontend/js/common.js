/* EcoWings Shared Frontend Utilities, Navbar & Role-Based Auth Store (M1) */
(function (global) {
  'use strict';

  var FALLBACK_PRESETS = [
    {
      id: 'usr-farmer-1',
      email: 'ramesh.farmer@ecowings.in',
      password: 'Farmer@123',
      role: 'farmer',
      name: 'Ramesh Kumar',
      state: 'Uttar Pradesh'
    },
    {
      id: 'usr-admin-1',
      email: 'admin.crm@ecowings.in',
      password: 'Admin@123',
      role: 'admin',
      name: 'Priya Sharma (EcoWings CRM)',
      state: 'Delhi'
    },
    {
      id: 'usr-expert-1',
      email: 'dr.patel@ecowings.in',
      password: 'Expert@123',
      role: 'expert',
      name: 'Dr. Anand Patel',
      state: 'Gujarat'
    },
    {
      id: 'usr-mentor-1',
      email: 'meena.mentor@ecowings.in',
      password: 'Mentor@123',
      role: 'mentor',
      name: 'Meena Devi',
      state: 'Maharashtra'
    }
  ];

  var NAV_ITEMS = [
    { label: 'Home', href: '/', matches: ['/', '/index.html'] },
    { label: 'Community Forum', href: '/forum', matches: ['/forum', '/forum.html'] },
    { label: 'Book Service', href: '/booking', matches: ['/booking', '/booking.html'] },
    {
      label: 'Soil Dashboard',
      href: '/soil-dashboard',
      matches: ['/soil-dashboard', '/soil-dashboard.html']
    },
    { label: 'Contact & Partners', href: '/contact', matches: ['/contact', '/contact.html'] }
  ];

  var ROLE_LABELS = {
    farmer: 'Farmer',
    admin: 'Admin / CRM',
    expert: 'Agricultural Expert',
    mentor: 'Mentor',
    guest: 'Guest'
  };

  var state = {
    user: null,
    presets: FALLBACK_PRESETS.slice(),
    initialized: false,
    readyPromise: null,
    customCommands: [],
    paletteIndex: 0
  };

  function prefersReducedMotion() {
    try {
      return Boolean(
        global.matchMedia && global.matchMedia('(prefers-reduced-motion: reduce)').matches
      );
    } catch (_err) {
      return false;
    }
  }

  function getScrollKey(customKey) {
    return 'ecowings_scroll:' + (customKey || normalizePathname(global.location.pathname));
  }

  function saveScrollPosition(customKey) {
    try {
      if (global.history && typeof global.history.replaceState === 'function') {
        var nextState = Object.assign({}, global.history.state || {});
        nextState[getScrollKey(customKey)] = global.scrollY || 0;
        global.history.replaceState(nextState, '', global.location.href);
      }
    } catch (_err) {
      // Ignore history errors
    }
  }

  function restoreScrollPosition(customKey) {
    try {
      var st = global.history && global.history.state;
      var raw = st ? st[getScrollKey(customKey)] : null;
      if (raw !== null && raw !== undefined) {
        var y = Number(raw);
        if (Number.isFinite(y) && y > 0) {
          global.requestAnimationFrame(function () {
            global.scrollTo({ top: y, behavior: prefersReducedMotion() ? 'auto' : 'instant' in document.documentElement ? 'instant' : 'auto' });
          });
        }
      }
    } catch (_err) {
      // Ignore history errors
    }
  }

  function preserveScrollDuring(fn) {
    var x = global.scrollX || 0;
    var y = global.scrollY || 0;
    var result = typeof fn === 'function' ? fn() : undefined;
    global.requestAnimationFrame(function () {
      if (Math.abs((global.scrollY || 0) - y) > 4) {
        global.scrollTo(x, y);
      }
    });
    return result;
  }

  function setButtonLoading(btn, isLoading, loadingText) {
    if (!btn) {
      return;
    }
    if (isLoading) {
      if (!btn.dataset.origText) {
        btn.dataset.origText = btn.textContent;
      }
      btn.classList.add('is-loading');
      btn.setAttribute('aria-busy', 'true');
      btn.disabled = true;
      if (loadingText) {
        btn.textContent = loadingText;
      }
    } else {
      btn.classList.remove('is-loading');
      btn.removeAttribute('aria-busy');
      btn.disabled = false;
      if (btn.dataset.origText) {
        btn.textContent = btn.dataset.origText;
        delete btn.dataset.origText;
      }
    }
  }

  function escapeHtml(value) {
    if (value === null || value === undefined) {
      return '';
    }
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function isPlainObject(val) {
    if (!val || typeof val !== 'object') {
      return false;
    }
    if (typeof FormData !== 'undefined' && val instanceof FormData) {
      return false;
    }
    if (typeof Blob !== 'undefined' && val instanceof Blob) {
      return false;
    }
    var proto = Object.getPrototypeOf(val);
    return proto === Object.prototype || proto === null;
  }

  function ecowingsFetch(url, options) {
    var opts = Object.assign({}, options || {});
    var headers = new Headers(opts.headers || {});
    if (!headers.has('Accept')) {
      headers.set('Accept', 'application/json');
    }

    if (isPlainObject(opts.body)) {
      opts.body = JSON.stringify(opts.body);
      if (!headers.has('Content-Type')) {
        headers.set('Content-Type', 'application/json; charset=utf-8');
      }
    }

    if (!opts.credentials) {
      opts.credentials = 'same-origin';
    }
    opts.headers = headers;

    return global.fetch(url, opts).then(function (res) {
      var contentType = res.headers.get('Content-Type') || '';
      var parsePromise = contentType.indexOf('application/json') !== -1
        ? res.json().catch(function () { return {}; })
        : res.text().then(function (txt) {
            try {
              return JSON.parse(txt);
            } catch (_e) {
              return { message: txt };
            }
          });

      return parsePromise.then(function (payload) {
        if (!res.ok) {
          var message =
            (payload && (payload.error || payload.message)) ||
            'Request failed with status ' + res.status;
          var err = new Error(message);
          err.status = res.status;
          err.data = payload;
          throw err;
        }
        return payload;
      });
    });
  }

  function formatDate(isoString) {
    if (!isoString) {
      return '';
    }
    var parsed = new Date(isoString);
    if (isNaN(parsed.getTime())) {
      return String(isoString);
    }
    try {
      return parsed.toLocaleString('en-IN', {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit'
      });
    } catch (_err) {
      return parsed.toISOString();
    }
  }

  function getRoleLabel(role) {
    return ROLE_LABELS[role] || 'Guest';
  }

  function getRoleBadgeClass(role) {
    if (role === 'admin' || role === 'farmer' || role === 'expert' || role === 'mentor') {
      return 'ew-role-' + role;
    }
    return 'ew-role-guest';
  }

  function normalizePathname(pathname) {
    if (!pathname || pathname === '/') {
      return '/';
    }
    return pathname.replace(/\/+$/, '') || '/';
  }

  function ensureToastRegion() {
    var region = document.getElementById('ew-toast-region');
    if (!region) {
      region = document.createElement('div');
      region.id = 'ew-toast-region';
      region.className = 'ew-toast-region';
      region.setAttribute('aria-live', 'polite');
      document.body.appendChild(region);
    }
    return region;
  }

  function showToast(message, typeOrOptions, maybeOptions) {
    var opts = {};
    if (typeOrOptions && typeof typeOrOptions === 'object') {
      opts = Object.assign({}, typeOrOptions);
    } else {
      opts = Object.assign({ type: typeOrOptions || 'info' }, maybeOptions || {});
    }
    var kind = opts.type || 'info';
    var duration = Number(opts.duration) > 0 ? Number(opts.duration) : opts.onUndo ? 6000 : 3800;
    var region = ensureToastRegion();
    var toast = document.createElement('div');
    toast.className = 'ew-toast ew-toast--' + kind;
    toast.setAttribute('role', kind === 'error' ? 'alert' : 'status');

    var inner = document.createElement('div');
    inner.className = 'ew-toast-inner';

    var textSpan = document.createElement('span');
    textSpan.textContent = String(message || '');
    inner.appendChild(textSpan);

    var actions = document.createElement('span');
    actions.className = 'ew-toast-actions';

    if (typeof opts.onUndo === 'function') {
      var undoBtn = document.createElement('button');
      undoBtn.type = 'button';
      undoBtn.className = 'ew-toast-undo';
      undoBtn.textContent = opts.undoLabel || 'Undo';
      undoBtn.addEventListener('click', function () {
        if (toast.parentNode) {
          toast.parentNode.removeChild(toast);
        }
        opts.onUndo();
      });
      actions.appendChild(undoBtn);
    }

    var closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'ew-toast-close';
    closeBtn.setAttribute('aria-label', 'Dismiss notification');
    closeBtn.innerHTML = '&times;';
    closeBtn.addEventListener('click', function () {
      if (toast.parentNode) {
        toast.parentNode.removeChild(toast);
      }
    });
    actions.appendChild(closeBtn);

    inner.appendChild(actions);
    toast.appendChild(inner);
    region.appendChild(toast);

    global.setTimeout(function () {
      if (toast.parentNode) {
        toast.parentNode.removeChild(toast);
      }
    }, duration);
  }

  function renderSkeletonCards(container, count) {
    if (!container) {
      return;
    }
    var n = Number(count) > 0 ? Number(count) : 3;
    var html = '';
    for (var i = 0; i < n; i += 1) {
      html +=
        '<div class="ew-skeleton-card" aria-hidden="true">' +
        '  <div class="ew-skeleton ew-skeleton-line ew-skeleton-line--short"></div>' +
        '  <div class="ew-skeleton ew-skeleton-line ew-skeleton-line--title"></div>' +
        '  <div class="ew-skeleton ew-skeleton-line"></div>' +
        '  <div class="ew-skeleton ew-skeleton-line" style="width:82%;"></div>' +
        '</div>';
    }
    container.innerHTML = html;
  }

  function renderSkeletonRows(tbody, rows, cols) {
    if (!tbody) {
      return;
    }
    var rCount = Number(rows) > 0 ? Number(rows) : 4;
    var cCount = Number(cols) > 0 ? Number(cols) : 5;
    var html = '';
    for (var r = 0; r < rCount; r += 1) {
      html += '<tr aria-hidden="true">';
      for (var c = 0; c < cCount; c += 1) {
        html += '<td><div class="ew-skeleton ew-skeleton-line" style="width:' + (c === 0 ? '70%' : '90%') + ';"></div></td>';
      }
      html += '</tr>';
    }
    tbody.innerHTML = html;
  }

  function renderEmptyState(container, opts) {
    if (!container) {
      return;
    }
    var cfg = opts || {};
    var actionHtml = cfg.actionLabel
      ? '<button type="button" class="ew-btn ew-btn-outline ew-btn-sm" data-ew-empty-action>' +
        escapeHtml(cfg.actionLabel) +
        '</button>'
      : '';
    container.innerHTML =
      '<div class="ew-empty-box" role="status">' +
      '  <div class="ew-empty-icon" aria-hidden="true">' + escapeHtml(cfg.icon || 'i') + '</div>' +
      '  <h3 class="ew-empty-title">' + escapeHtml(cfg.title || 'Nothing to display') + '</h3>' +
      '  <p class="ew-empty-desc">' + escapeHtml(cfg.message || '') + '</p>' +
      actionHtml +
      '</div>';
    var btn = container.querySelector('[data-ew-empty-action]');
    if (btn && typeof cfg.onAction === 'function') {
      btn.addEventListener('click', cfg.onAction);
    }
  }

  function renderErrorState(container, opts) {
    if (!container) {
      return;
    }
    var cfg = opts || {};
    var retryHtml =
      typeof cfg.onRetry === 'function'
        ? '<button type="button" class="ew-btn ew-btn-primary ew-btn-sm" data-ew-retry-btn>' +
          escapeHtml(cfg.retryLabel || 'Retry') +
          '</button>'
        : '';
    container.innerHTML =
      '<div class="ew-error-box" role="alert">' +
      '  <div class="ew-empty-icon" aria-hidden="true">!</div>' +
      '  <h3 class="ew-empty-title">' + escapeHtml(cfg.title || 'Something went wrong') + '</h3>' +
      '  <p class="ew-empty-desc">' + escapeHtml(cfg.message || 'Unable to load data right now. Please try again.') + '</p>' +
      retryHtml +
      '</div>';
    var btn = container.querySelector('[data-ew-retry-btn]');
    if (btn && typeof cfg.onRetry === 'function') {
      btn.addEventListener('click', cfg.onRetry);
    }
  }

  var drafts = {
    save: function (key, payload) {
      try {
        if (global.localStorage) {
          global.localStorage.setItem(
            'ecowings_draft:' + key,
            JSON.stringify({ updatedAt: Date.now(), data: payload })
          );
        }
      } catch (_err) {
        // Ignore storage errors
      }
    },
    load: function (key) {
      try {
        if (!global.localStorage) {
          return null;
        }
        var raw = global.localStorage.getItem('ecowings_draft:' + key);
        if (!raw) {
          return null;
        }
        var parsed = JSON.parse(raw);
        return parsed && parsed.data ? parsed : null;
      } catch (_err) {
        return null;
      }
    },
    clear: function (key) {
      try {
        if (global.localStorage) {
          global.localStorage.removeItem('ecowings_draft:' + key);
        }
      } catch (_err) {
        // Ignore storage errors
      }
    }
  };

  function dispatchAuthChange(reason) {
    var evt = new CustomEvent('ecowings:auth-changed', {
      detail: {
        user: state.user ? Object.assign({}, state.user) : null,
        reason: reason || 'update'
      }
    });
    global.dispatchEvent(evt);
  }

  function renderNavbar() {
    var navHost = document.getElementById('ew-navbar');
    if (!navHost) {
      navHost = document.createElement('header');
      navHost.id = 'ew-navbar';
      navHost.className = 'ew-navbar';
      if (document.body.firstChild) {
        document.body.insertBefore(navHost, document.body.firstChild);
      } else {
        document.body.appendChild(navHost);
      }
    } else if (!navHost.classList.contains('ew-navbar')) {
      navHost.classList.add('ew-navbar');
    }

    var currentPath = normalizePathname(global.location.pathname);
    var linksHtml = NAV_ITEMS.map(function (item) {
      var isActive = item.matches.indexOf(currentPath) !== -1;
      return (
        '<a class="ew-nav-link' +
        (isActive ? ' active' : '') +
        '" href="' +
        escapeHtml(item.href) +
        '">' +
        escapeHtml(item.label) +
        '</a>'
      );
    }).join('');

    var user = state.user;
    var role = user ? user.role : 'guest';
    var displayName = user ? user.name : 'Guest Visitor';
    var roleLabel = getRoleLabel(role);
    var roleBadgeClass = getRoleBadgeClass(role);

    navHost.innerHTML =
      '<div class="ew-navbar-inner">' +
      '  <a class="ew-brand" href="/">' +
      '    <span class="ew-brand-mark" aria-hidden="true">' +
      '      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
      '        <path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"></path>' +
      '        <path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"></path>' +
      '      </svg>' +
      '    </span>' +
      '    <span>EcoWings<span class="ew-brand-sub">Sustainable Indian Agriculture</span></span>' +
      '  </a>' +
      '  <button type="button" class="ew-nav-toggle" id="ew-nav-toggle" aria-expanded="false" aria-label="Toggle navigation">&#9776;</button>' +
      '  <div class="ew-nav-menu" id="ew-nav-menu">' +
      '    <nav class="ew-nav-links" aria-label="Primary Navigation">' +
      linksHtml +
      '    </nav>' +
      '    <div class="ew-nav-auth">' +
      '      <span class="ew-user-summary">' +
      '        <span class="ew-user-name" id="ew-current-user-name">' +
      escapeHtml(displayName) +
      '</span>' +
      '        <span class="ew-role-badge ' +
      escapeHtml(roleBadgeClass) +
      '" id="ew-current-role-badge">' +
      escapeHtml(roleLabel) +
      '</span>' +
      '      </span>' +
      '      <button type="button" class="ew-btn ew-btn-outline ew-btn-sm ew-nav-util-btn" id="ew-open-palette-btn" title="Quick Command Palette (Ctrl+K)">' +
      '        <span>Search</span><span class="ew-kbd-hint">Ctrl+K</span>' +
      '      </button>' +
      '      <button type="button" class="ew-btn ew-btn-outline ew-btn-sm ew-nav-util-btn" id="ew-start-tour-btn" title="Start Interactive Guided Tour">' +
      '        Tour' +
      '      </button>' +
      '      <button type="button" class="ew-btn ew-btn-outline ew-btn-sm ew-switch-role-btn" id="ew-open-auth-modal">' +
      (user ? 'Switch Role / Account' : 'Switch Role / Login') +
      '      </button>' +
      '    </div>' +
      '  </div>' +
      '</div>';

    var toggleBtn = document.getElementById('ew-nav-toggle');
    var navMenu = document.getElementById('ew-nav-menu');
    if (toggleBtn && navMenu) {
      toggleBtn.addEventListener('click', function () {
        var expanded = navMenu.classList.toggle('is-open');
        toggleBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
      });
    }

    var paletteBtn = document.getElementById('ew-open-palette-btn');
    if (paletteBtn) {
      paletteBtn.addEventListener('click', openCommandPalette);
    }

    var tourBtn = document.getElementById('ew-start-tour-btn');
    if (tourBtn) {
      tourBtn.addEventListener('click', function () {
        startTour(true);
      });
    }

    var openModalBtn = document.getElementById('ew-open-auth-modal');
    if (openModalBtn) {
      openModalBtn.addEventListener('click', openAuthModal);
    }
  }

  function renderModalContent() {
    var modalRoot = document.getElementById('ew-auth-modal');
    if (!modalRoot) {
      return;
    }

    var user = state.user;
    var activeBanner = user
      ? '<div class="ew-alert ew-alert-success" style="display:flex;align-items:center;justify-content:space-between;gap:0.75rem;flex-wrap:wrap;">' +
        '  <div>Signed in as <strong>' +
        escapeHtml(user.name) +
        '</strong> (' +
        escapeHtml(getRoleLabel(user.role)) +
        ' &middot; ' +
        escapeHtml(user.state) +
        ')</div>' +
        '  <button type="button" class="ew-btn ew-btn-outline ew-btn-sm" id="ew-logout-btn">Sign Out</button>' +
        '</div>'
      : '<div class="ew-alert ew-alert-info">Select any preset demo account below to validate Farmer, Admin / CRM, Agricultural Expert, or Mentor views.</div>';

    var presetsHtml = state.presets
      .map(function (preset) {
        var isCurrent = user && user.email === preset.email;
        return (
          '<div class="ew-preset-card">' +
          '  <div class="ew-preset-card-top">' +
          '    <span class="ew-role-badge ' +
          escapeHtml(getRoleBadgeClass(preset.role)) +
          '">' +
          escapeHtml(getRoleLabel(preset.role)) +
          '</span>' +
          '    <span style="font-size:0.8rem;color:var(--text-muted);">' +
          escapeHtml(preset.state) +
          '</span>' +
          '  </div>' +
          '  <div style="font-weight:700;color:var(--text-primary);">' +
          escapeHtml(preset.name) +
          '</div>' +
          '  <div class="ew-preset-creds">' +
          '    <div>Email: ' +
          escapeHtml(preset.email) +
          '</div>' +
          '    <div>Password: ' +
          escapeHtml(preset.password) +
          '</div>' +
          '  </div>' +
          '  <button type="button" class="ew-btn ' +
          (isCurrent ? 'ew-btn-secondary' : 'ew-btn-primary') +
          ' ew-btn-sm ew-preset-login-btn" data-preset-email="' +
          escapeHtml(preset.email) +
          '" data-preset-password="' +
          escapeHtml(preset.password) +
          '">' +
          (isCurrent ? 'Active Session' : 'Sign In as ' + escapeHtml(getRoleLabel(preset.role))) +
          '</button>' +
          '</div>'
        );
      })
      .join('');

    modalRoot.innerHTML =
      '<div class="ew-modal" role="dialog" aria-modal="true" aria-labelledby="ew-auth-modal-title">' +
      '  <div class="ew-modal-header">' +
      '    <h2 class="ew-modal-title" id="ew-auth-modal-title">EcoWings Role-Based Access &amp; Demo Accounts</h2>' +
      '    <button type="button" class="ew-btn ew-btn-outline ew-btn-sm" id="ew-close-auth-modal" aria-label="Close modal">Close</button>' +
      '  </div>' +
      '  <div class="ew-modal-body">' +
      activeBanner +
      '    <div id="ew-auth-modal-error" class="ew-alert ew-alert-error" hidden></div>' +
      '    <h3 style="margin:0 0 0.75rem;font-size:1rem;color:var(--green-900);">One-Click Preset Showcase Accounts</h3>' +
      '    <div class="ew-preset-grid">' +
      presetsHtml +
      '    </div>' +
      '    <hr class="ew-modal-divider">' +
      '    <h3 style="margin:0 0 0.75rem;font-size:1rem;color:var(--green-900);">Manual Sign In</h3>' +
      '    <form id="ew-manual-login-form">' +
      '      <div class="ew-grid-2">' +
      '        <div class="ew-form-group">' +
      '          <label class="ew-label" for="ew-login-email">Email</label>' +
      '          <input class="ew-input" id="ew-login-email" name="email" type="email" required placeholder="admin.crm@ecowings.in">' +
      '        </div>' +
      '        <div class="ew-form-group">' +
      '          <label class="ew-label" for="ew-login-password">Password</label>' +
      '          <input class="ew-input" id="ew-login-password" name="password" type="password" required placeholder="Password">' +
      '        </div>' +
      '      </div>' +
      '      <button type="submit" class="ew-btn ew-btn-primary">Sign In with Credentials</button>' +
      '    </form>' +
      '  </div>' +
      '</div>';

    var closeBtn = document.getElementById('ew-close-auth-modal');
    if (closeBtn) {
      closeBtn.addEventListener('click', closeAuthModal);
    }

    var logoutBtn = document.getElementById('ew-logout-btn');
    if (logoutBtn) {
      logoutBtn.addEventListener('click', function () {
        logout().catch(function (err) {
          showModalError(err.message);
        });
      });
    }

    var presetBtns = modalRoot.querySelectorAll('.ew-preset-login-btn');
    presetBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        var email = btn.getAttribute('data-preset-email');
        var password = btn.getAttribute('data-preset-password');
        login(email, password).catch(function (err) {
          showModalError(err.message);
        });
      });
    });

    var manualForm = document.getElementById('ew-manual-login-form');
    if (manualForm) {
      manualForm.addEventListener('submit', function (event) {
        event.preventDefault();
        var emailEl = document.getElementById('ew-login-email');
        var passEl = document.getElementById('ew-login-password');
        login(emailEl.value, passEl.value).catch(function (err) {
          showModalError(err.message);
        });
      });
    }
  }

  function showModalError(message) {
    var errBox = document.getElementById('ew-auth-modal-error');
    if (errBox) {
      errBox.textContent = String(message || 'Authentication failed');
      errBox.hidden = false;
    }
  }

  function ensureAuthModal() {
    var modalRoot = document.getElementById('ew-auth-modal');
    if (!modalRoot) {
      modalRoot = document.createElement('div');
      modalRoot.id = 'ew-auth-modal';
      modalRoot.className = 'ew-modal-backdrop';
      modalRoot.hidden = true;
      document.body.appendChild(modalRoot);
    }
    if (!modalRoot.dataset.boundBackdrop) {
      modalRoot.dataset.boundBackdrop = '1';
      modalRoot.addEventListener('click', function (event) {
        if (event.target === modalRoot) {
          closeAuthModal();
        }
      });
      document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && !modalRoot.hidden) {
          closeAuthModal();
        }
      });
    }
    renderModalContent();
    return modalRoot;
  }

  function openAuthModal() {
    var modalRoot = ensureAuthModal();
    var errBox = document.getElementById('ew-auth-modal-error');
    if (errBox) {
      errBox.hidden = true;
    }
    modalRoot.hidden = false;
    var closeBtn = document.getElementById('ew-close-auth-modal');
    if (closeBtn) {
      closeBtn.focus();
    }
  }

  function closeAuthModal() {
    var modalRoot = document.getElementById('ew-auth-modal');
    if (modalRoot) {
      modalRoot.hidden = true;
    }
  }

  function login(email, password) {
    return ecowingsFetch('/api/auth/login', {
      method: 'POST',
      body: { email: email, password: password }
    }).then(function (res) {
      state.user = (res && res.user) || null;
      renderNavbar();
      renderModalContent();
      closeAuthModal();
      if (state.user) {
        showToast(
          'Signed in as ' + state.user.name + ' (' + getRoleLabel(state.user.role) + ')',
          'success'
        );
      }
      dispatchAuthChange('login');
      return state.user;
    });
  }

  function logout() {
    return ecowingsFetch('/api/auth/logout', { method: 'POST', body: {} }).then(function () {
      state.user = null;
      renderNavbar();
      renderModalContent();
      closeAuthModal();
      showToast('Signed out to Guest view', 'info');
      dispatchAuthChange('logout');
      return null;
    });
  }

  function getBaseCommands() {
    var cmds = [
      { id: 'nav-home', label: 'Go to Home / Landing Page', group: 'Navigation', action: function () { global.location.href = '/'; } },
      { id: 'nav-forum', label: 'Go to Community Forum (Pan-India & States)', group: 'Navigation', action: function () { global.location.href = '/forum'; } },
      { id: 'nav-booking', label: 'Go to Service Booking & Admin CRM', group: 'Navigation', action: function () { global.location.href = '/booking'; } },
      { id: 'nav-soil', label: 'Go to 3-Column Soil Health Dashboard', group: 'Navigation', action: function () { global.location.href = '/soil-dashboard'; } },
      { id: 'nav-contact', label: 'Go to Contact, Investors & Partnerships', group: 'Navigation', action: function () { global.location.href = '/contact'; } },
      { id: 'ui-tour', label: 'Start Interactive Onboarding Tour', group: 'Help', action: function () { startTour(true); } },
      { id: 'ui-auth', label: 'Open Role Switcher / Demo Login', group: 'Account', action: function () { openAuthModal(); } }
    ];
    state.presets.forEach(function (preset) {
      cmds.push({
        id: 'role-' + preset.role,
        label: 'Switch to ' + getRoleLabel(preset.role) + ' (' + preset.name + ')',
        group: 'Demo Roles',
        action: function () {
          login(preset.email, preset.password).catch(function (err) {
            showToast(err.message || 'Switch failed', 'error');
          });
        }
      });
    });
    if (state.user) {
      cmds.push({
        id: 'role-logout',
        label: 'Sign Out to Guest View',
        group: 'Account',
        action: function () {
          logout();
        }
      });
    }
    return cmds.concat(state.customCommands || []);
  }

  function registerCommands(cmds) {
    if (!Array.isArray(cmds)) {
      return;
    }
    state.customCommands = cmds.slice();
  }

  function ensureCommandPalette() {
    var backdrop = document.getElementById('ew-command-palette');
    if (backdrop) {
      return backdrop;
    }
    backdrop = document.createElement('div');
    backdrop.id = 'ew-command-palette';
    backdrop.className = 'ew-palette-backdrop';
    backdrop.hidden = true;
    backdrop.innerHTML =
      '<div class="ew-palette" role="dialog" aria-modal="true" aria-label="Quick Command Palette">' +
      '  <div class="ew-palette-head">' +
      '    <input type="search" id="ew-palette-input" class="ew-palette-input" placeholder="Type a command, page, or role (e.g. Soil, Forum, Admin)..." autocomplete="off">' +
      '    <span class="ew-kbd-hint">Esc</span>' +
      '  </div>' +
      '  <div class="ew-palette-list" id="ew-palette-list" role="listbox"></div>' +
      '</div>';
    document.body.appendChild(backdrop);

    backdrop.addEventListener('click', function (e) {
      if (e.target === backdrop) {
        closeCommandPalette();
      }
    });

    var input = document.getElementById('ew-palette-input');
    if (input) {
      input.addEventListener('input', function () {
        state.paletteIndex = 0;
        renderCommandPaletteList(input.value);
      });
      input.addEventListener('keydown', function (e) {
        var items = backdrop.querySelectorAll('.ew-palette-item');
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          if (items.length) {
            state.paletteIndex = (state.paletteIndex + 1) % items.length;
            updatePaletteSelection(items);
          }
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          if (items.length) {
            state.paletteIndex = (state.paletteIndex - 1 + items.length) % items.length;
            updatePaletteSelection(items);
          }
        } else if (e.key === 'Enter') {
          e.preventDefault();
          if (items[state.paletteIndex]) {
            items[state.paletteIndex].click();
          }
        } else if (e.key === 'Escape') {
          e.preventDefault();
          closeCommandPalette();
        }
      });
    }
    return backdrop;
  }

  function updatePaletteSelection(items) {
    items.forEach(function (el, idx) {
      if (idx === state.paletteIndex) {
        el.classList.add('is-selected');
        el.setAttribute('aria-selected', 'true');
        if (typeof el.scrollIntoView === 'function') {
          el.scrollIntoView({ block: 'nearest' });
        }
      } else {
        el.classList.remove('is-selected');
        el.setAttribute('aria-selected', 'false');
      }
    });
  }

  function renderCommandPaletteList(query) {
    var listEl = document.getElementById('ew-palette-list');
    if (!listEl) {
      return;
    }
    var q = String(query || '').trim().toLowerCase();
    var commands = getBaseCommands().filter(function (c) {
      if (!q) {
        return true;
      }
      return (c.label + ' ' + (c.group || '')).toLowerCase().indexOf(q) !== -1;
    });

    if (commands.length === 0) {
      listEl.innerHTML = '<div style="padding:1rem;text-align:center;color:var(--text-muted);font-size:0.9rem;">No matching commands found.</div>';
      return;
    }

    listEl.innerHTML = commands
      .map(function (c, idx) {
        return (
          '<button type="button" class="ew-palette-item' +
          (idx === state.paletteIndex ? ' is-selected' : '') +
          '" role="option" data-cmd-idx="' +
          idx +
          '">' +
          '<span>' + escapeHtml(c.label) + '</span>' +
          '<span class="ew-palette-item-meta">' + escapeHtml(c.group || 'Action') + '</span>' +
          '</button>'
        );
      })
      .join('');

    listEl.querySelectorAll('.ew-palette-item').forEach(function (btn, idx) {
      btn.addEventListener('click', function () {
        closeCommandPalette();
        if (commands[idx] && typeof commands[idx].action === 'function') {
          commands[idx].action();
        }
      });
    });
  }

  function openCommandPalette() {
    var backdrop = ensureCommandPalette();
    state.paletteIndex = 0;
    backdrop.hidden = false;
    var input = document.getElementById('ew-palette-input');
    if (input) {
      input.value = '';
      renderCommandPaletteList('');
      input.focus();
    }
  }

  function closeCommandPalette() {
    var backdrop = document.getElementById('ew-command-palette');
    if (backdrop) {
      backdrop.hidden = true;
    }
  }

  function clearTourHighlights() {
    document.querySelectorAll('.ew-tour-highlight').forEach(function (el) {
      el.classList.remove('ew-tour-highlight');
    });
  }

  function startTour() {
    var existing = document.getElementById('ew-tour-overlay');
    if (existing && existing.parentNode) {
      existing.parentNode.removeChild(existing);
    }
    clearTourHighlights();

    var steps = [
      {
        selector: '.ew-nav-links',
        title: '1. Navigate All EcoWings Pillars',
        body: 'Jump between the Landing Page, Pan-India & State-Wise Bilingual Community Forum, Service Booking, and the 3-Column Soil Health Dashboard.'
      },
      {
        selector: '#ew-open-auth-modal',
        title: '2. Role-Based Access Switcher',
        body: 'Switch instantly between Farmer, Admin / CRM, Agricultural Expert, and Mentor demo accounts to test restricted queues and workflows.'
      },
      {
        selector: '#ew-open-palette-btn',
        title: '3. Quick Command Palette (Ctrl+K)',
        body: 'Press Ctrl+K (or Cmd+K on Mac) anytime to search pages, switch roles, or trigger quick actions from your keyboard.'
      }
    ];

    var path = normalizePathname(global.location.pathname);
    if (path === '/forum') {
      steps.push({
        selector: '#forum-channel-filter',
        title: '4. Pan-India & 36 State/UT Channels',
        body: 'Filter Indian states with arrow-key navigation, search in English or Hindi, and auto-save question drafts.'
      });
    } else if (path === '/booking') {
      steps.push({
        selector: '#booking-form-card',
        title: '4. Step-by-Step Service Booking',
        body: 'Complete your booking in 3 guided steps with automatic draft saving, or switch to Admin/CRM to manage follow-ups with Undo support.'
      });
    } else if (path === '/soil-dashboard') {
      steps.push({
        selector: '#soil-col-input',
        title: '4. 3-Column ICAR Soil Health Engine',
        body: 'Use live/simulated sensor data or manual entry to compare against ICAR Soil Health Card safe limits and compute exact fertilizer reductions.'
      });
    }

    var stepIndex = 0;
    var overlay = document.createElement('div');
    overlay.id = 'ew-tour-overlay';
    overlay.className = 'ew-tour-backdrop';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-label', 'EcoWings Guided Tour');
    document.body.appendChild(overlay);

    function finishTour() {
      clearTourHighlights();
      if (overlay.parentNode) {
        overlay.parentNode.removeChild(overlay);
      }
      try {
        if (global.localStorage) {
          global.localStorage.setItem('ecowings_tour_done_v1', '1');
        }
      } catch (_e) {
        // Ignore storage errors
      }
    }

    function renderTourStep() {
      clearTourHighlights();
      var step = steps[stepIndex];
      var target = step.selector ? document.querySelector(step.selector) : null;
      if (target) {
        target.classList.add('ew-tour-highlight');
        if (typeof target.scrollIntoView === 'function') {
          target.scrollIntoView({ block: 'center', behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
        }
      }

      overlay.innerHTML =
        '<div class="ew-tour-popover">' +
        '  <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;">' +
        '    <span class="ew-tour-step-badge">Step ' + (stepIndex + 1) + ' of ' + steps.length + '</span>' +
        '    <button type="button" class="ew-btn ew-btn-outline ew-btn-sm" id="ew-tour-skip">Skip Tour</button>' +
        '  </div>' +
        '  <h3 style="margin:0;color:var(--green-900);font-size:1.1rem;">' + escapeHtml(step.title) + '</h3>' +
        '  <p style="margin:0;color:var(--text-secondary);font-size:0.93rem;">' + escapeHtml(step.body) + '</p>' +
        '  <div style="display:flex;justify-content:space-between;gap:0.5rem;margin-top:0.25rem;">' +
        '    <button type="button" class="ew-btn ew-btn-outline ew-btn-sm" id="ew-tour-prev"' + (stepIndex === 0 ? ' disabled' : '') + '>Back</button>' +
        '    <button type="button" class="ew-btn ew-btn-primary ew-btn-sm" id="ew-tour-next">' +
        (stepIndex === steps.length - 1 ? 'Finish Tour' : 'Next Step') +
        '    </button>' +
        '  </div>' +
        '</div>';

      var skipBtn = document.getElementById('ew-tour-skip');
      var prevBtn = document.getElementById('ew-tour-prev');
      var nextBtn = document.getElementById('ew-tour-next');
      if (skipBtn) skipBtn.addEventListener('click', finishTour);
      if (prevBtn) prevBtn.addEventListener('click', function () {
        if (stepIndex > 0) {
          stepIndex -= 1;
          renderTourStep();
        }
      });
      if (nextBtn) nextBtn.addEventListener('click', function () {
        if (stepIndex < steps.length - 1) {
          stepIndex += 1;
          renderTourStep();
        } else {
          finishTour();
          showToast('Tour completed! Press Ctrl+K anytime for quick navigation.', 'success');
        }
      });
    }

    overlay.addEventListener('click', function (e) {
      if (e.target === overlay) {
        finishTour();
      }
    });
    renderTourStep();
  }

  function setupGlobalEnhancements() {
    if (document.body && !document.querySelector('.ew-skip-link')) {
      var mainEl = document.querySelector('main');
      if (mainEl) {
        if (!mainEl.id) {
          mainEl.id = 'ew-main-content';
        }
        if (!prefersReducedMotion()) {
          mainEl.classList.add('ew-page-enter');
        }
        var skipLink = document.createElement('a');
        skipLink.className = 'ew-skip-link';
        skipLink.href = '#' + mainEl.id;
        skipLink.textContent = 'Skip to main content';
        document.body.insertBefore(skipLink, document.body.firstChild);
      }
    }

    if (!document.body.dataset.ewGlobalBound) {
      document.body.dataset.ewGlobalBound = '1';

      // Click micro-feedback on buttons
      document.addEventListener('click', function (e) {
        var btn = e.target && e.target.closest ? e.target.closest('.ew-btn, .ew-tab-btn, .ew-mode-btn') : null;
        if (btn && !btn.disabled && !prefersReducedMotion()) {
          btn.classList.remove('is-clicked');
          void btn.offsetWidth;
          btn.classList.add('is-clicked');
          global.setTimeout(function () {
            btn.classList.remove('is-clicked');
          }, 260);
        }
      });

      // Global Ctrl+K / Cmd+K & Tablist arrow-key navigation
      document.addEventListener('keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && String(e.key || '').toLowerCase() === 'k') {
          e.preventDefault();
          var pal = document.getElementById('ew-command-palette');
          if (pal && !pal.hidden) {
            closeCommandPalette();
          } else {
            openCommandPalette();
          }
          return;
        }
        if (e.key === 'Escape') {
          var tourOverlay = document.getElementById('ew-tour-overlay');
          if (tourOverlay) {
            clearTourHighlights();
            tourOverlay.remove();
            return;
          }
          var palEl = document.getElementById('ew-command-palette');
          if (palEl && !palEl.hidden) {
            closeCommandPalette();
            return;
          }
        }
        var targetTab = e.target && e.target.closest ? e.target.closest('[role="tab"]') : null;
        if (targetTab && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
          var tablist = targetTab.closest('[role="tablist"]');
          if (tablist) {
            var tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
            var idx = tabs.indexOf(targetTab);
            if (idx !== -1 && tabs.length > 1) {
              e.preventDefault();
              var nextIdx = e.key === 'ArrowRight' ? (idx + 1) % tabs.length : (idx - 1 + tabs.length) % tabs.length;
              tabs[nextIdx].focus();
              tabs[nextIdx].click();
            }
          }
        }
      });

      // Save scroll position before leaving page
      global.addEventListener('pagehide', function () {
        saveScrollPosition();
      });
    }

    restoreScrollPosition();
  }

  function init() {
    if (state.readyPromise) {
      return state.readyPromise;
    }

    setupGlobalEnhancements();
    renderNavbar();
    ensureAuthModal();
    ensureToastRegion();

    state.readyPromise = Promise.allSettled([
      ecowingsFetch('/api/auth/me'),
      ecowingsFetch('/api/auth/presets')
    ]).then(function (results) {
      if (results[0].status === 'fulfilled' && results[0].value) {
        state.user = results[0].value.user || null;
      }
      if (
        results[1].status === 'fulfilled' &&
        results[1].value &&
        Array.isArray(results[1].value.presets) &&
        results[1].value.presets.length > 0
      ) {
        state.presets = results[1].value.presets;
      }
      state.initialized = true;
      renderNavbar();
      renderModalContent();
      initScrollReveals();
      dispatchAuthChange('init');
      return state.user;
    });

    return state.readyPromise;
  }

  function initScrollReveals() {
    if (prefersReducedMotion() || typeof global.IntersectionObserver !== 'function') {
      return;
    }
    var targets = document.querySelectorAll(
      '.ew-section .ew-card, .ew-stat-card, .ew-audience-card, .ew-landing-closing-band'
    );
    if (!targets.length) {
      return;
    }
    var observer = new global.IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add('is-visible');
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.08, rootMargin: '0px 0px -24px 0px' }
    );
    targets.forEach(function (el) {
      var rect = el.getBoundingClientRect();
      if (rect.top < (global.innerHeight || 800) * 0.95) {
        el.classList.add('is-visible');
      } else {
        el.classList.add('ew-reveal');
        observer.observe(el);
      }
    });
  }

  function onAuthChange(callback, options) {
    if (typeof callback !== 'function') {
      return function () {};
    }
    var opts = options || {};
    var handler = function (event) {
      callback(event.detail ? event.detail.user : state.user, event.detail || {});
    };
    global.addEventListener('ecowings:auth-changed', handler);
    if (opts.immediate && state.initialized) {
      callback(state.user ? Object.assign({}, state.user) : null, { reason: 'immediate' });
    }
    return function () {
      global.removeEventListener('ecowings:auth-changed', handler);
    };
  }

  var EcoWings = {
    init: init,
    get ready() {
      return state.readyPromise || init();
    },
    fetch: ecowingsFetch,
    escapeHtml: escapeHtml,
    formatDate: formatDate,
    getRoleLabel: getRoleLabel,
    getUser: function () {
      return state.user ? Object.assign({}, state.user) : null;
    },
    isAdmin: function () {
      return Boolean(state.user && state.user.role === 'admin');
    },
    getPresets: function () {
      return state.presets.slice();
    },
    login: login,
    logout: logout,
    onAuthChange: onAuthChange,
    openAuthModal: openAuthModal,
    closeAuthModal: closeAuthModal,
    showToast: showToast,
    prefersReducedMotion: prefersReducedMotion,
    saveScrollPosition: saveScrollPosition,
    restoreScrollPosition: restoreScrollPosition,
    preserveScrollDuring: preserveScrollDuring,
    setButtonLoading: setButtonLoading,
    renderSkeletonCards: renderSkeletonCards,
    renderSkeletonRows: renderSkeletonRows,
    renderEmptyState: renderEmptyState,
    renderErrorState: renderErrorState,
    drafts: drafts,
    openCommandPalette: openCommandPalette,
    closeCommandPalette: closeCommandPalette,
    registerCommands: registerCommands,
    startTour: startTour
  };

  global.EcoWings = EcoWings;
  global.ecowingsFetch = ecowingsFetch;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      EcoWings.init();
    });
  } else {
    EcoWings.init();
  }
})(window);
