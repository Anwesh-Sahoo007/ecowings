/* EcoWings Bilingual Pan-India & State-Wise Community Forum (M3) */
(function (global) {
  'use strict';

  var ROLE_LABELS = {
    farmer: 'Farmer',
    expert: 'Agricultural Expert',
    mentor: 'Mentor',
    admin: 'Admin / CRM',
    stakeholder: 'Stakeholder',
    guest: 'Guest'
  };

  var KNOWN_ROLES = ['farmer', 'expert', 'mentor', 'admin', 'stakeholder'];

  var LANG_META = {
    en: { label: 'English', cls: 'ew-lang-en' },
    hi: { label: 'हिंदी (Hindi)', cls: 'ew-lang-hi' },
    bilingual: { label: 'Bilingual (EN + हिंदी)', cls: 'ew-lang-bilingual' }
  };

  var state = {
    channels: [],
    channelMap: {},
    activeChannel: 'pan-india',
    channelQuery: '',
    searchQuery: '',
    roleFilter: '',
    langFilter: '',
    sortOrder: 'newest',
    replyStatusFilter: 'all',
    posts: [],
    user: null,
    postsSeq: 0,
    searchTimer: null
  };

  function escapeHtml(value) {
    if (global.EcoWings && typeof global.EcoWings.escapeHtml === 'function') {
      return global.EcoWings.escapeHtml(value);
    }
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

  function formatDate(isoString) {
    if (global.EcoWings && typeof global.EcoWings.formatDate === 'function') {
      return global.EcoWings.formatDate(isoString);
    }
    return String(isoString || '');
  }

  function formatRoleLabel(role) {
    var normalized = String(role || '').toLowerCase();
    if (Object.prototype.hasOwnProperty.call(ROLE_LABELS, normalized)) {
      return ROLE_LABELS[normalized];
    }
    if (global.EcoWings && typeof global.EcoWings.getRoleLabel === 'function') {
      return global.EcoWings.getRoleLabel(normalized);
    }
    return 'Guest';
  }

  function formatRoleClass(role) {
    var normalized = String(role || '').toLowerCase();
    if (KNOWN_ROLES.indexOf(normalized) !== -1) {
      return 'ew-role-' + normalized;
    }
    return 'ew-role-guest';
  }

  function formatLangMeta(lang) {
    var normalized = String(lang || 'en').toLowerCase();
    return LANG_META[normalized] || LANG_META.en;
  }

  function getChannelName(channelId) {
    if (channelId === 'all') {
      return 'All India & States';
    }
    var ch = state.channelMap[channelId];
    return ch ? ch.name : String(channelId || 'Pan-India');
  }

  function readInitialChannelFromUrl() {
    try {
      var params = new URLSearchParams(global.location.search);
      var ch = (params.get('channel') || '').trim();
      return ch || 'pan-india';
    } catch (_err) {
      return 'pan-india';
    }
  }

  function syncUrlChannel(channelId) {
    if (!global.history || typeof global.history.replaceState !== 'function') {
      return;
    }
    try {
      var basePath = global.location.pathname || '/forum';
      if (!channelId || channelId === 'pan-india') {
        global.history.replaceState(null, '', basePath);
      } else {
        global.history.replaceState(null, '', basePath + '?channel=' + encodeURIComponent(channelId));
      }
    } catch (_err) {
      // Ignore history errors in restricted contexts
    }
  }

  function showToast(message, type) {
    if (global.EcoWings && typeof global.EcoWings.showToast === 'function') {
      global.EcoWings.showToast(message, type);
    }
  }

  function renderChannelList() {
    var listEl = document.getElementById('forum-channel-list');
    var allBtn = document.getElementById('btn-channel-all');
    var totalStat = document.getElementById('stat-total-channels');
    var activeStat = document.getElementById('stat-active-channel');

    if (totalStat) {
      totalStat.textContent = String(state.channels.length || 37);
    }
    if (activeStat) {
      activeStat.textContent = getChannelName(state.activeChannel);
    }
    if (allBtn) {
      if (state.activeChannel === 'all') {
        allBtn.classList.add('ew-btn-primary');
        allBtn.classList.remove('ew-btn-outline');
        allBtn.setAttribute('aria-pressed', 'true');
      } else {
        allBtn.classList.remove('ew-btn-primary');
        allBtn.classList.add('ew-btn-outline');
        allBtn.setAttribute('aria-pressed', 'false');
      }
    }
    if (!listEl) {
      return;
    }

    var filterText = state.channelQuery.trim().toLowerCase();
    var filtered = state.channels.filter(function (ch) {
      if (!filterText) {
        return true;
      }
      return (
        ch.name.toLowerCase().indexOf(filterText) !== -1 ||
        ch.id.toLowerCase().indexOf(filterText) !== -1
      );
    });

    if (filtered.length === 0) {
      listEl.innerHTML =
        '<div style="padding: 0.75rem; color: var(--text-muted); font-size: 0.9rem;">No matching states or union territories.</div>';
      return;
    }

    var groups = [
      { key: 'national', label: 'National' },
      { key: 'state', label: 'States (28)' },
      { key: 'ut', label: 'Union Territories (8)' }
    ];

    var htmlParts = [];
    groups.forEach(function (group) {
      var items = filtered.filter(function (ch) {
        return ch.type === group.key;
      });
      if (items.length === 0) {
        return;
      }
      htmlParts.push('<div class="ew-channel-group-label">' + escapeHtml(group.label) + '</div>');
      items.forEach(function (ch) {
        var isActive = state.activeChannel === ch.id;
        var count = typeof ch.postCount === 'number' ? ch.postCount : 0;
        htmlParts.push(
          '<button type="button" class="ew-channel-btn ew-channel-item' +
            (isActive ? ' active' : '') +
            '" data-channel-id="' +
            escapeHtml(ch.id) +
            '" data-channel-type="' +
            escapeHtml(ch.type) +
            '" aria-pressed="' +
            (isActive ? 'true' : 'false') +
            '">' +
            '<span class="ew-channel-name">' +
            escapeHtml(ch.name) +
            '</span>' +
            '<span class="ew-channel-count">' +
            escapeHtml(String(count)) +
            '</span>' +
            '</button>'
        );
      });
    });

    listEl.innerHTML = htmlParts.join('');
  }

  function populateChannelSelect() {
    var selectEl = document.getElementById('post-channel-select');
    if (!selectEl || state.channels.length === 0) {
      return;
    }
    var currentVal = selectEl.value;
    var groups = [
      { key: 'national', label: 'National' },
      { key: 'state', label: 'States' },
      { key: 'ut', label: 'Union Territories' }
    ];

    var html = groups
      .map(function (group) {
        var items = state.channels.filter(function (ch) {
          return ch.type === group.key;
        });
        if (items.length === 0) {
          return '';
        }
        var opts = items
          .map(function (ch) {
            return (
              '<option value="' +
              escapeHtml(ch.id) +
              '">' +
              escapeHtml(ch.name) +
              '</option>'
            );
          })
          .join('');
        return '<optgroup label="' + escapeHtml(group.label) + '">' + opts + '</optgroup>';
      })
      .join('');

    selectEl.innerHTML = html;

    if (currentVal && state.channelMap[currentVal]) {
      selectEl.value = currentVal;
    } else if (state.activeChannel !== 'all' && state.channelMap[state.activeChannel]) {
      selectEl.value = state.activeChannel;
    } else {
      selectEl.value = 'pan-india';
    }
  }

  function syncAuthorUI() {
    var signedInBox = document.getElementById('post-author-signed-in');
    var guestFields = document.getElementById('post-author-guest-fields');
    var signedInName = document.getElementById('post-signed-in-name');
    var signedInRole = document.getElementById('post-signed-in-role');

    var user = state.user;
    if (signedInBox && guestFields) {
      if (user) {
        signedInBox.hidden = false;
        guestFields.hidden = true;
        if (signedInName) {
          signedInName.textContent = user.name || 'Authenticated User';
        }
        if (signedInRole) {
          signedInRole.textContent = formatRoleLabel(user.role);
          signedInRole.className = 'ew-role-badge ' + formatRoleClass(user.role);
        }
      } else {
        signedInBox.hidden = true;
        guestFields.hidden = false;
      }
    }

    var replyForms = document.querySelectorAll('.ew-reply-form');
    replyForms.forEach(function (form) {
      var authNote = form.querySelector('.ew-reply-auth-note');
      var replyGuest = form.querySelector('.ew-reply-guest-fields');
      var authNameEl = form.querySelector('.ew-reply-auth-name');
      var authRoleEl = form.querySelector('.ew-reply-auth-role');
      if (authNote && replyGuest) {
        if (user) {
          authNote.hidden = false;
          replyGuest.hidden = true;
          if (authNameEl) {
            authNameEl.textContent = user.name || 'Authenticated User';
          }
          if (authRoleEl) {
            authRoleEl.textContent = formatRoleLabel(user.role);
            authRoleEl.className = 'ew-role-badge ' + formatRoleClass(user.role);
          }
        } else {
          authNote.hidden = true;
          replyGuest.hidden = false;
        }
      }
    });
  }

  function buildReplyAuthorBlockHtml() {
    var user = state.user;
    var userName = user ? user.name : '';
    var userRole = user ? user.role : 'guest';
    return (
      '<div class="ew-reply-auth-note ew-auth-identity-box"' +
      (user ? '' : ' hidden') +
      '>' +
      '  <div>Replying as <strong class="ew-reply-auth-name">' +
      escapeHtml(userName) +
      '</strong> <span class="ew-role-badge ew-reply-auth-role ' +
      escapeHtml(formatRoleClass(userRole)) +
      '">' +
      escapeHtml(formatRoleLabel(userRole)) +
      '</span></div>' +
      '  <span style="font-size:0.78rem;color:var(--text-secondary);">Verified session</span>' +
      '</div>' +
      '<div class="ew-reply-guest-fields"' +
      (user ? ' hidden' : '') +
      '>' +
      '  <input class="ew-input" name="authorName" type="text" maxlength="100" placeholder="Your name (optional, default Guest Farmer)" aria-label="Reply author name">' +
      '  <select class="ew-select" name="authorRole" aria-label="Reply author role">' +
      '    <option value="farmer">Farmer</option>' +
      '    <option value="expert">Agricultural Expert</option>' +
      '    <option value="mentor">Mentor</option>' +
      '    <option value="stakeholder">Stakeholder</option>' +
      '  </select>' +
      '</div>'
    );
  }

  function renderPosts() {
    var listEl = document.getElementById('forum-posts-list');
    var titleEl = document.getElementById('forum-feed-title');
    var statusEl = document.getElementById('forum-posts-status');
    var visibleStat = document.getElementById('stat-visible-posts');

    var displayPosts = state.posts.slice();
    if (state.replyStatusFilter === 'answered') {
      displayPosts = displayPosts.filter(function (p) {
        return Array.isArray(p.replies) && p.replies.length > 0;
      });
    } else if (state.replyStatusFilter === 'unanswered') {
      displayPosts = displayPosts.filter(function (p) {
        return !Array.isArray(p.replies) || p.replies.length === 0;
      });
    }
    if (state.sortOrder === 'most_replies') {
      displayPosts.sort(function (a, b) {
        var ra = Array.isArray(a.replies) ? a.replies.length : 0;
        var rb = Array.isArray(b.replies) ? b.replies.length : 0;
        return rb - ra;
      });
    } else if (state.sortOrder === 'oldest') {
      displayPosts.reverse();
    }

    var count = displayPosts.length;
    if (visibleStat) {
      visibleStat.textContent = String(count);
    }
    if (titleEl) {
      titleEl.textContent =
        state.activeChannel === 'all'
          ? 'All India & States Discussions'
          : getChannelName(state.activeChannel) + ' Discussions';
    }
    if (statusEl) {
      statusEl.textContent = count + (count === 1 ? ' thread' : ' threads');
    }
    if (!listEl) {
      return;
    }

    if (count === 0) {
      if (global.EcoWings && typeof global.EcoWings.renderEmptyState === 'function') {
        global.EcoWings.renderEmptyState(listEl, {
          icon: '?',
          title: 'No threads match your filters',
          message: 'Try switching channels, clearing search filters, or start a new English / हिंदी discussion above.',
          actionLabel: 'Reset Filters',
          onAction: function () {
            var resetBtn = document.getElementById('forum-filter-reset');
            if (resetBtn) {
              resetBtn.click();
            }
          }
        });
      } else {
        listEl.innerHTML =
          '<div class="ew-card ew-empty-state">' +
          '  <h3 style="margin:0 0 0.4rem;color:var(--green-900);">No threads found</h3>' +
          '  <p style="margin:0;">Try switching channels, clearing filters, or start a new English / हिंदी discussion above.</p>' +
          '</div>';
      }
      return;
    }

    var cardsHtml = displayPosts
      .map(function (post) {
        var postId = post.id || '';
        var channelId = post.channelId || post.channel_id || 'pan-india';
        var channelLabel = getChannelName(channelId);
        var langMeta = formatLangMeta(post.language);
        var cropTag = post.cropTag || post.crop_tag || 'General';
        var authorName = post.authorName || post.author_name || 'Guest Farmer';
        var authorRole = post.authorRole || post.author_role || 'farmer';
        var createdAt = post.createdAt || post.created_at || '';
        var replies = Array.isArray(post.replies) ? post.replies : [];

        var repliesHtml = '';
        if (replies.length > 0) {
          repliesHtml =
            '<div class="ew-replies-list">' +
            replies
              .map(function (rep) {
                var repLang = formatLangMeta(rep.language);
                var repAuthor = rep.authorName || rep.author_name || 'Guest Farmer';
                var repRole = rep.authorRole || rep.author_role || 'farmer';
                var repCreated = rep.createdAt || rep.created_at || '';
                return (
                  '<div class="ew-reply-card" data-reply-id="' +
                  escapeHtml(rep.id || '') +
                  '">' +
                  '  <div class="ew-reply-meta">' +
                  '    <div class="ew-thread-author-row">' +
                  '      <strong>' +
                  escapeHtml(repAuthor) +
                  '</strong>' +
                  '      <span class="ew-role-badge ' +
                  escapeHtml(formatRoleClass(repRole)) +
                  '">' +
                  escapeHtml(formatRoleLabel(repRole)) +
                  '</span>' +
                  '      <span class="ew-lang-badge ' +
                  escapeHtml(repLang.cls) +
                  '">' +
                  escapeHtml(repLang.label) +
                  '</span>' +
                  '    </div>' +
                  '    <span>' +
                  escapeHtml(formatDate(repCreated)) +
                  '</span>' +
                  '  </div>' +
                  '  <p class="ew-reply-body">' +
                  escapeHtml(rep.body || '') +
                  '</p>' +
                  '</div>'
                );
              })
              .join('') +
            '</div>';
        } else {
          repliesHtml =
            '<div style="font-size:0.88rem;color:var(--text-muted);">No replies yet. Be the first to answer!</div>';
        }

        return (
          '<article class="ew-card ew-thread-card" data-post-id="' +
          escapeHtml(postId) +
          '">' +
          '  <div class="ew-thread-meta">' +
          '    <div class="ew-thread-badges">' +
          '      <span class="ew-badge ew-channel-pill">' +
          escapeHtml(channelLabel) +
          '</span>' +
          '      <span class="ew-lang-badge ' +
          escapeHtml(langMeta.cls) +
          '">' +
          escapeHtml(langMeta.label) +
          '</span>' +
          '      <span class="ew-badge ew-crop-badge">' +
          escapeHtml(cropTag) +
          '</span>' +
          '    </div>' +
          '    <span style="font-size:0.84rem;color:var(--text-muted);">' +
          escapeHtml(formatDate(createdAt)) +
          '</span>' +
          '  </div>' +
          '  <h3 class="ew-thread-title">' +
          escapeHtml(post.title || '') +
          '</h3>' +
          '  <p class="ew-thread-body">' +
          escapeHtml(post.body || '') +
          '</p>' +
          '  <div class="ew-thread-author-row">' +
          '    <span>Posted by <strong>' +
          escapeHtml(authorName) +
          '</strong></span>' +
          '    <span class="ew-role-badge ' +
          escapeHtml(formatRoleClass(authorRole)) +
          '">' +
          escapeHtml(formatRoleLabel(authorRole)) +
          '</span>' +
          '  </div>' +
          '  <div class="ew-replies-section">' +
          '    <h4 class="ew-replies-heading">Replies (' +
          escapeHtml(String(replies.length)) +
          ')</h4>' +
          repliesHtml +
          '    <form class="ew-reply-form" data-post-id="' +
          escapeHtml(postId) +
          '" novalidate>' +
          '      <div class="ew-reply-form-row">' +
          '        <strong style="font-size:0.88rem;color:var(--green-900);">Write a Reply</strong>' +
          '        <select class="ew-select" name="language" aria-label="Reply language" style="width:auto;min-width:170px;padding:0.35rem 0.6rem;">' +
          '          <option value="en">English</option>' +
          '          <option value="hi">Hindi (हिंदी)</option>' +
          '          <option value="bilingual">Bilingual (EN + हिंदी)</option>' +
          '        </select>' +
          '      </div>' +
          buildReplyAuthorBlockHtml() +
          '      <textarea class="ew-textarea ew-reply-textarea" name="body" maxlength="5000" required placeholder="Write your answer in English or हिंदी..." aria-label="Reply text"></textarea>' +
          '      <div class="ew-alert ew-alert-error ew-reply-error" hidden></div>' +
          '      <div style="display:flex;justify-content:flex-end;">' +
          '        <button type="submit" class="ew-btn ew-btn-secondary ew-btn-sm ew-reply-submit-btn">Post Reply</button>' +
          '      </div>' +
          '    </form>' +
          '  </div>' +
          '</article>'
        );
      })
      .join('');

    listEl.innerHTML = cardsHtml;
  }

  function setFeedError(message) {
    var errEl = document.getElementById('forum-feed-error');
    if (!errEl) {
      return;
    }
    if (message) {
      errEl.textContent = String(message);
      errEl.hidden = false;
    } else {
      errEl.textContent = '';
      errEl.hidden = true;
    }
  }

  function loadChannels() {
    return global
      .ecowingsFetch('/api/forum/channels')
      .then(function (data) {
        var channels = (data && Array.isArray(data.channels) ? data.channels : []);
        state.channels = channels;
        state.channelMap = {};
        channels.forEach(function (ch) {
          state.channelMap[ch.id] = ch;
        });

        if (
          state.activeChannel !== 'all' &&
          !Object.prototype.hasOwnProperty.call(state.channelMap, state.activeChannel)
        ) {
          state.activeChannel = 'pan-india';
          syncUrlChannel('pan-india');
        }

        renderChannelList();
        populateChannelSelect();
        return channels;
      })
      .catch(function (err) {
        setFeedError('Unable to load forum channels: ' + (err && err.message ? err.message : 'Unknown error'));
        var chList = document.getElementById('forum-channel-list');
        if (chList && global.EcoWings && typeof global.EcoWings.renderErrorState === 'function') {
          global.EcoWings.renderErrorState(chList, {
            title: 'Channels unavailable',
            message: (err && err.message) || 'Could not load Pan-India and State channels.',
            onRetry: loadChannels
          });
        }
      });
  }

  function loadPosts() {
    var seq = ++state.postsSeq;
    var statusEl = document.getElementById('forum-posts-status');
    var listEl = document.getElementById('forum-posts-list');
    if (statusEl) {
      statusEl.textContent = 'Loading threads...';
    }
    setFeedError('');
    if (listEl && state.posts.length === 0 && global.EcoWings && typeof global.EcoWings.renderSkeletonCards === 'function') {
      global.EcoWings.renderSkeletonCards(listEl, 3);
    }

    var params = new URLSearchParams();
    params.set('channel', state.activeChannel || 'pan-india');
    if (state.searchQuery.trim()) {
      params.set('q', state.searchQuery.trim());
    }
    if (state.roleFilter) {
      params.set('role', state.roleFilter);
    }
    if (state.langFilter) {
      params.set('language', state.langFilter);
    }

    return global
      .ecowingsFetch('/api/forum/posts?' + params.toString())
      .then(function (data) {
        if (seq !== state.postsSeq) {
          return;
        }
        state.posts = (data && Array.isArray(data.posts) ? data.posts : []);
        var update = function () {
          renderChannelList();
          renderPosts();
        };
        if (global.EcoWings && typeof global.EcoWings.preserveScrollDuring === 'function') {
          global.EcoWings.preserveScrollDuring(update);
        } else {
          update();
        }
      })
      .catch(function (err) {
        if (seq !== state.postsSeq) {
          return;
        }
        setFeedError('Unable to load forum posts: ' + (err && err.message ? err.message : 'Unknown error'));
        if (statusEl) {
          statusEl.textContent = 'Failed to load threads';
        }
        if (listEl && global.EcoWings && typeof global.EcoWings.renderErrorState === 'function') {
          global.EcoWings.renderErrorState(listEl, {
            title: 'Could not load discussions',
            message: (err && err.message) || 'Network error while fetching forum threads.',
            onRetry: loadPosts
          });
        }
      });
  }

  function selectChannel(channelId) {
    var nextId = channelId || 'pan-india';
    if (
      nextId !== 'all' &&
      Object.keys(state.channelMap).length > 0 &&
      !Object.prototype.hasOwnProperty.call(state.channelMap, nextId)
    ) {
      return;
    }
    state.activeChannel = nextId;
    syncUrlChannel(nextId);

    var postChannelSelect = document.getElementById('post-channel-select');
    if (postChannelSelect && nextId !== 'all' && state.channelMap[nextId]) {
      postChannelSelect.value = nextId;
    }

    renderChannelList();
    loadPosts();
  }

  function bindEvents() {
    var channelList = document.getElementById('forum-channel-list');
    if (channelList) {
      channelList.addEventListener('click', function (event) {
        var btn = event.target.closest('[data-channel-id]');
        if (!btn) {
          return;
        }
        selectChannel(btn.getAttribute('data-channel-id'));
      });
      channelList.addEventListener('keydown', function (event) {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') {
          return;
        }
        var items = Array.from(channelList.querySelectorAll('.ew-channel-btn'));
        var idx = items.indexOf(document.activeElement);
        if (idx === -1 || !items.length) {
          return;
        }
        event.preventDefault();
        var nextIdx = event.key === 'ArrowDown' ? (idx + 1) % items.length : (idx - 1 + items.length) % items.length;
        items[nextIdx].focus();
      });
    }

    var allBtn = document.getElementById('btn-channel-all');
    if (allBtn) {
      allBtn.addEventListener('click', function () {
        selectChannel('all');
      });
    }

    var channelFilterInput = document.getElementById('forum-channel-filter');
    if (channelFilterInput) {
      channelFilterInput.addEventListener('input', function () {
        state.channelQuery = channelFilterInput.value || '';
        renderChannelList();
      });
    }

    var searchInput = document.getElementById('forum-search-input');
    var roleSelect = document.getElementById('forum-role-filter');
    var langSelect = document.getElementById('forum-lang-filter');
    var filterForm = document.getElementById('forum-filter-form');
    var resetBtn = document.getElementById('forum-filter-reset');

    if (searchInput) {
      searchInput.addEventListener('input', function () {
        state.searchQuery = searchInput.value || '';
        if (state.searchTimer) {
          global.clearTimeout(state.searchTimer);
        }
        state.searchTimer = global.setTimeout(function () {
          loadPosts();
        }, 250);
      });
    }

    if (roleSelect) {
      roleSelect.addEventListener('change', function () {
        state.roleFilter = roleSelect.value || '';
        loadPosts();
      });
    }

    if (langSelect) {
      langSelect.addEventListener('change', function () {
        state.langFilter = langSelect.value || '';
        loadPosts();
      });
    }

    if (filterForm) {
      filterForm.addEventListener('submit', function (event) {
        event.preventDefault();
        if (state.searchTimer) {
          global.clearTimeout(state.searchTimer);
          state.searchTimer = null;
        }
        state.searchQuery = searchInput ? searchInput.value || '' : '';
        state.roleFilter = roleSelect ? roleSelect.value || '' : '';
        state.langFilter = langSelect ? langSelect.value || '' : '';
        loadPosts();
      });
    }

    var sortSelect = document.getElementById('forum-sort-filter');
    var statusSelect = document.getElementById('forum-unanswered-only');
    if (sortSelect) {
      sortSelect.addEventListener('change', function () {
        state.sortOrder = sortSelect.value || 'newest';
        renderPosts();
      });
    }
    if (statusSelect) {
      statusSelect.addEventListener('change', function () {
        state.replyStatusFilter = statusSelect.value || 'all';
        renderPosts();
      });
    }

    if (resetBtn) {
      resetBtn.addEventListener('click', function () {
        var prevFilters = {
          q: state.searchQuery,
          role: state.roleFilter,
          lang: state.langFilter,
          sort: state.sortOrder,
          status: state.replyStatusFilter
        };
        if (state.searchTimer) {
          global.clearTimeout(state.searchTimer);
          state.searchTimer = null;
        }
        state.searchQuery = '';
        state.roleFilter = '';
        state.langFilter = '';
        state.sortOrder = 'newest';
        state.replyStatusFilter = 'all';
        if (searchInput) searchInput.value = '';
        if (roleSelect) roleSelect.value = '';
        if (langSelect) langSelect.value = '';
        if (sortSelect) sortSelect.value = 'newest';
        if (statusSelect) statusSelect.value = 'all';
        loadPosts();
        if (prevFilters.q || prevFilters.role || prevFilters.lang || prevFilters.sort !== 'newest' || prevFilters.status !== 'all') {
          showToast('Forum filters reset', {
            type: 'info',
            undoLabel: 'Undo',
            onUndo: function () {
              state.searchQuery = prevFilters.q;
              state.roleFilter = prevFilters.role;
              state.langFilter = prevFilters.lang;
              state.sortOrder = prevFilters.sort;
              state.replyStatusFilter = prevFilters.status;
              if (searchInput) searchInput.value = prevFilters.q;
              if (roleSelect) roleSelect.value = prevFilters.role;
              if (langSelect) langSelect.value = prevFilters.lang;
              if (sortSelect) sortSelect.value = prevFilters.sort;
              if (statusSelect) statusSelect.value = prevFilters.status;
              loadPosts();
            }
          });
        }
      });
    }

    var draftBar = document.getElementById('forum-draft-bar');
    var clearDraftBtn = document.getElementById('forum-clear-draft-btn');
    function saveForumDraft() {
      if (!global.EcoWings || !global.EcoWings.drafts) return;
      var t = (document.getElementById('post-title') && document.getElementById('post-title').value) || '';
      var b = (document.getElementById('post-body') && document.getElementById('post-body').value) || '';
      var c = (document.getElementById('post-crop-tag') && document.getElementById('post-crop-tag').value) || '';
      var l = (document.getElementById('post-language-select') && document.getElementById('post-language-select').value) || 'en';
      if (!t.trim() && !b.trim() && !c.trim()) {
        global.EcoWings.drafts.clear('forum_post');
        if (draftBar) draftBar.hidden = true;
        return;
      }
      global.EcoWings.drafts.save('forum_post', { title: t, body: b, cropTag: c, language: l });
    }

    ['post-title', 'post-body', 'post-crop-tag', 'post-language-select'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) {
        el.addEventListener('input', saveForumDraft);
        el.addEventListener('change', saveForumDraft);
      }
    });

    if (clearDraftBtn) {
      clearDraftBtn.addEventListener('click', function () {
        var titleEl = document.getElementById('post-title');
        var bodyEl = document.getElementById('post-body');
        var cropEl = document.getElementById('post-crop-tag');
        var prev = {
          title: titleEl ? titleEl.value : '',
          body: bodyEl ? bodyEl.value : '',
          cropTag: cropEl ? cropEl.value : ''
        };
        if (titleEl) titleEl.value = '';
        if (bodyEl) bodyEl.value = '';
        if (cropEl) cropEl.value = '';
        if (global.EcoWings && global.EcoWings.drafts) {
          global.EcoWings.drafts.clear('forum_post');
        }
        if (draftBar) draftBar.hidden = true;
        showToast('Draft cleared', {
          type: 'info',
          undoLabel: 'Undo',
          onUndo: function () {
            if (titleEl) titleEl.value = prev.title;
            if (bodyEl) bodyEl.value = prev.body;
            if (cropEl) cropEl.value = prev.cropTag;
            saveForumDraft();
            if (draftBar) draftBar.hidden = false;
          }
        });
      });
    }

    var newPostForm = document.getElementById('forum-new-post-form');
    if (newPostForm) {
      newPostForm.addEventListener('submit', function (event) {
        event.preventDefault();
        var alertEl = document.getElementById('new-post-alert');
        var submitBtn = document.getElementById('submit-post-btn');
        var channelEl = document.getElementById('post-channel-select');
        var langEl = document.getElementById('post-language-select');
        var cropEl = document.getElementById('post-crop-tag');
        var titleEl = document.getElementById('post-title');
        var bodyEl = document.getElementById('post-body');
        var authorNameEl = document.getElementById('post-author-name');
        var authorRoleEl = document.getElementById('post-author-role');

        if (alertEl) {
          alertEl.textContent = '';
          alertEl.hidden = true;
        }
        var errTitle = document.getElementById('err-post-title');
        var errBody = document.getElementById('err-post-body');
        if (errTitle) { errTitle.textContent = ''; errTitle.hidden = true; }
        if (errBody) { errBody.textContent = ''; errBody.hidden = true; }
        if (titleEl) { titleEl.classList.remove('is-invalid'); titleEl.removeAttribute('aria-invalid'); }
        if (bodyEl) { bodyEl.classList.remove('is-invalid'); bodyEl.removeAttribute('aria-invalid'); }

        var channelId = channelEl ? channelEl.value.trim() : '';
        var language = langEl ? langEl.value.trim() : 'en';
        var cropTag = cropEl ? cropEl.value.trim() : '';
        var title = titleEl ? titleEl.value.trim() : '';
        var body = bodyEl ? bodyEl.value.trim() : '';

        if (!channelId) {
          if (alertEl) {
            alertEl.textContent = 'Please select a valid forum channel.';
            alertEl.hidden = false;
          }
          return;
        }
        if (!title) {
          if (errTitle) { errTitle.textContent = 'Please enter a question title.'; errTitle.hidden = false; }
          if (alertEl) { alertEl.textContent = 'Please enter a question title.'; alertEl.hidden = false; }
          if (titleEl) { titleEl.classList.add('is-invalid'); titleEl.setAttribute('aria-invalid', 'true'); titleEl.focus(); }
          return;
        }
        if (!body) {
          if (errBody) { errBody.textContent = 'Please enter your question details or field context.'; errBody.hidden = false; }
          if (alertEl) { alertEl.textContent = 'Please enter your question details or field context.'; alertEl.hidden = false; }
          if (bodyEl) { bodyEl.classList.add('is-invalid'); bodyEl.setAttribute('aria-invalid', 'true'); bodyEl.focus(); }
          return;
        }

        var payload = {
          channelId: channelId,
          language: language || 'en',
          cropTag: cropTag || 'General',
          title: title,
          body: body
        };

        if (!state.user) {
          payload.authorName = authorNameEl && authorNameEl.value.trim() ? authorNameEl.value.trim() : 'Guest Farmer';
          payload.authorRole = authorRoleEl ? authorRoleEl.value : 'farmer';
        }

        if (global.EcoWings && typeof global.EcoWings.setButtonLoading === 'function') {
          global.EcoWings.setButtonLoading(submitBtn, true, 'Posting...');
        } else if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.textContent = 'Posting...';
        }

        // Optimistic UI preview
        var prevPosts = state.posts.slice();
        var optimisticPost = {
          id: 'optimistic-' + Date.now(),
          channelId: channelId,
          language: payload.language,
          cropTag: payload.cropTag,
          title: title,
          body: body,
          authorName: state.user ? state.user.name : payload.authorName,
          authorRole: state.user ? state.user.role : payload.authorRole,
          createdAt: new Date().toISOString(),
          replies: []
        };
        state.posts = [optimisticPost].concat(prevPosts);
        renderPosts();

        global
          .ecowingsFetch('/api/forum/posts', {
            method: 'POST',
            body: payload
          })
          .then(function (res) {
            if (titleEl) titleEl.value = '';
            if (bodyEl) bodyEl.value = '';
            if (cropEl) cropEl.value = '';
            if (global.EcoWings && global.EcoWings.drafts) {
              global.EcoWings.drafts.clear('forum_post');
            }
            var draftBarEl = document.getElementById('forum-draft-bar');
            if (draftBarEl) draftBarEl.hidden = true;

            var createdChannelId = (res && res.post && res.post.channelId) || channelId;
            if (state.activeChannel !== 'all' && state.activeChannel !== createdChannelId) {
              state.activeChannel = createdChannelId;
              syncUrlChannel(createdChannelId);
            }

            return Promise.all([loadChannels(), loadPosts()]).then(function () {
              showToast('Question posted to the community forum!', 'success');
            });
          })
          .catch(function (err) {
            state.posts = prevPosts;
            renderPosts();
            if (alertEl) {
              alertEl.textContent = (err && err.message) || 'Could not create post.';
              alertEl.hidden = false;
            }
          })
          .finally(function () {
            if (global.EcoWings && typeof global.EcoWings.setButtonLoading === 'function') {
              global.EcoWings.setButtonLoading(submitBtn, false);
            } else if (submitBtn) {
              submitBtn.disabled = false;
              submitBtn.textContent = 'Post Question';
            }
          });
      });
    }

    var postsList = document.getElementById('forum-posts-list');
    if (postsList) {
      postsList.addEventListener('submit', function (event) {
        var form = event.target;
        if (!form || !form.classList || !form.classList.contains('ew-reply-form')) {
          return;
        }
        event.preventDefault();

        var postId = form.getAttribute('data-post-id') || '';
        var errEl = form.querySelector('.ew-reply-error');
        var submitBtn = form.querySelector('.ew-reply-submit-btn');
        var bodyEl = form.querySelector('textarea[name="body"]');
        var langEl = form.querySelector('select[name="language"]');
        var authorNameEl = form.querySelector('input[name="authorName"]');
        var authorRoleEl = form.querySelector('select[name="authorRole"]');

        if (errEl) {
          errEl.textContent = '';
          errEl.hidden = true;
        }

        var bodyText = bodyEl ? bodyEl.value.trim() : '';
        if (!bodyText) {
          if (errEl) {
            errEl.textContent = 'Please write a reply before submitting.';
            errEl.hidden = false;
          }
          if (bodyEl) {
            bodyEl.focus();
          }
          return;
        }

        var payload = {
          body: bodyText,
          language: langEl ? langEl.value : 'en'
        };
        if (!state.user) {
          payload.authorName =
            authorNameEl && authorNameEl.value.trim() ? authorNameEl.value.trim() : 'Guest Farmer';
          payload.authorRole = authorRoleEl ? authorRoleEl.value : 'farmer';
        }

        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.textContent = 'Posting...';
        }

        global
          .ecowingsFetch('/api/forum/posts/' + encodeURIComponent(postId) + '/replies', {
            method: 'POST',
            body: payload
          })
          .then(function () {
            if (bodyEl) {
              bodyEl.value = '';
            }
            return loadPosts().then(function () {
              showToast('Reply posted successfully!', 'success');
            });
          })
          .catch(function (err) {
            if (errEl) {
              errEl.textContent = (err && err.message) || 'Could not post reply.';
              errEl.hidden = false;
            }
          })
          .finally(function () {
            if (submitBtn) {
              submitBtn.disabled = false;
              submitBtn.textContent = 'Post Reply';
            }
          });
      });
    }
  }

  function handleAuthChange(user) {
    state.user = user || null;
    syncAuthorUI();
  }

  function restoreForumDraft() {
    if (!global.EcoWings || !global.EcoWings.drafts) {
      return;
    }
    var saved = global.EcoWings.drafts.load('forum_post');
    if (!saved || !saved.data) {
      return;
    }
    var d = saved.data;
    var titleEl = document.getElementById('post-title');
    var bodyEl = document.getElementById('post-body');
    var cropEl = document.getElementById('post-crop-tag');
    var langEl = document.getElementById('post-language-select');
    if (titleEl && d.title) titleEl.value = d.title;
    if (bodyEl && d.body) bodyEl.value = d.body;
    if (cropEl && d.cropTag) cropEl.value = d.cropTag;
    if (langEl && d.language) langEl.value = d.language;
    var bar = document.getElementById('forum-draft-bar');
    if (bar && (d.title || d.body)) {
      bar.hidden = false;
    }
  }

  function initForum() {
    state.activeChannel = readInitialChannelFromUrl();
    if (global.EcoWings) {
      state.user = global.EcoWings.getUser();
      global.EcoWings.onAuthChange(handleAuthChange, { immediate: true });
      if (typeof global.EcoWings.registerCommands === 'function') {
        global.EcoWings.registerCommands([
          { id: 'forum-pan-india', label: 'Forum: Switch to Pan-India Channel', group: 'Forum', action: function () { selectChannel('pan-india'); } },
          { id: 'forum-all', label: 'Forum: Show All India & States', group: 'Forum', action: function () { selectChannel('all'); } },
          { id: 'forum-new', label: 'Forum: Focus New Question Title', group: 'Forum', action: function () { var el = document.getElementById('post-title'); if (el) el.focus(); } }
        ]);
      }
    }
    syncAuthorUI();
    bindEvents();
    restoreForumDraft();

    loadChannels().then(function () {
      return loadPosts();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initForum);
  } else {
    initForum();
  }
})(window);
