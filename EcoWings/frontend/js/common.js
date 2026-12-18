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
    }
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
    readyPromise: null
  };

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

  function showToast(message, type) {
    var kind = type || 'info';
    var region = ensureToastRegion();
    var toast = document.createElement('div');
    toast.className = 'ew-toast ew-toast--' + kind;
    toast.setAttribute('role', 'status');
    toast.textContent = String(message || '');
    region.appendChild(toast);
    global.setTimeout(function () {
      if (toast.parentNode) {
        toast.parentNode.removeChild(toast);
      }
    }, 3800);
  }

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

  function init() {
    if (state.readyPromise) {
      return state.readyPromise;
    }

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
      dispatchAuthChange('init');
      return state.user;
    });

    return state.readyPromise;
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
    showToast: showToast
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
