/* EcoWings Contact, Investor Relations & Partnerships Page */
(function (global) {
  'use strict';

  var DRAFT_KEY = 'contact_inquiry';
  var AUDIENCE_META = {
    customer: {
      pill: 'Customer Inquiry',
      pillClass: 'ew-badge-optimal',
      subtitle: 'Ask about soil testing packages, drone spraying coverage, or FPO cluster pricing.'
    },
    investor: {
      pill: 'Investor Relations',
      pillClass: 'ew-role-expert',
      subtitle: 'Request our pitch deck, unit economics, or schedule a founder briefing.'
    },
    partner: {
      pill: 'Partnership Proposal',
      pillClass: 'ew-role-mentor',
      subtitle: 'Collaborate with EcoWings on FPO clusters, KVK pilots, or agritech hardware.'
    },
    media: {
      pill: 'General & Media',
      pillClass: 'ew-badge-medium',
      subtitle: 'Press inquiries, speaking requests, or general questions for the EcoWings team.'
    }
  };

  var ADMIN_STATUSES = ['New', 'In Review', 'Contacted', 'Scheduled', 'Archived'];
  var crmInquiriesCache = [];

  function el(id) {
    return document.getElementById(id);
  }

  function clearErrors() {
    document.querySelectorAll('#contact-inquiry-form .ew-field-error').forEach(function (node) {
      node.textContent = '';
    });
    document.querySelectorAll('#contact-inquiry-form .is-invalid').forEach(function (node) {
      node.classList.remove('is-invalid');
    });
  }

  function showFieldError(field, message) {
    var errEl = el('err-inq-' + field);
    if (errEl) {
      errEl.textContent = message;
    }
    var inputMap = {
      fullName: 'inq-full-name',
      inquiryType: 'inq-type',
      email: 'inq-email',
      phone: 'inq-phone',
      subject: 'inq-subject',
      message: 'inq-message',
      organization: 'inq-organization',
      state: 'inq-state'
    };
    var input = el(inputMap[field] || '');
    if (input) {
      input.classList.add('is-invalid');
    }
  }

  function setAudience(typeKey) {
    var key = AUDIENCE_META[typeKey] ? typeKey : 'customer';
    var select = el('inq-type');
    if (select) {
      select.value = key;
    }
    document.querySelectorAll('[data-inquiry-preset]').forEach(function (card) {
      card.classList.toggle('is-selected', card.getAttribute('data-inquiry-preset') === key);
    });
    var meta = AUDIENCE_META[key];
    var pill = el('selected-audience-pill');
    if (pill) {
      pill.textContent = meta.pill;
      pill.className = 'ew-badge ' + meta.pillClass;
    }
    var sub = el('contact-form-subtitle');
    if (sub) {
      sub.textContent = meta.subtitle;
    }
  }

  function readFormValues() {
    return {
      fullName: (el('inq-full-name') && el('inq-full-name').value) || '',
      inquiryType: (el('inq-type') && el('inq-type').value) || 'customer',
      email: (el('inq-email') && el('inq-email').value) || '',
      phone: (el('inq-phone') && el('inq-phone').value) || '',
      subject: (el('inq-subject') && el('inq-subject').value) || '',
      message: (el('inq-message') && el('inq-message').value) || '',
      organization: (el('inq-organization') && el('inq-organization').value) || '',
      state: (el('inq-state') && el('inq-state').value) || '',
      preferredContact: (el('inq-pref') && el('inq-pref').value) || 'email'
    };
  }

  function writeFormValues(data) {
    if (!data) {
      return;
    }
    if (el('inq-full-name') && typeof data.fullName === 'string') el('inq-full-name').value = data.fullName;
    if (el('inq-email') && typeof data.email === 'string') el('inq-email').value = data.email;
    if (el('inq-phone') && typeof data.phone === 'string') el('inq-phone').value = data.phone;
    if (el('inq-subject') && typeof data.subject === 'string') el('inq-subject').value = data.subject;
    if (el('inq-message') && typeof data.message === 'string') el('inq-message').value = data.message;
    if (el('inq-organization') && typeof data.organization === 'string') el('inq-organization').value = data.organization;
    if (el('inq-state') && typeof data.state === 'string') el('inq-state').value = data.state;
    if (el('inq-pref') && typeof data.preferredContact === 'string') el('inq-pref').value = data.preferredContact;
    if (typeof data.inquiryType === 'string') {
      setAudience(data.inquiryType);
    }
  }

  function saveDraft() {
    if (!global.EcoWings || !global.EcoWings.drafts) {
      return;
    }
    var vals = readFormValues();
    var hasText =
      vals.fullName.trim() ||
      vals.email.trim() ||
      vals.phone.trim() ||
      vals.subject.trim() ||
      vals.message.trim() ||
      vals.organization.trim();
    if (hasText) {
      global.EcoWings.drafts.save(DRAFT_KEY, vals);
    }
  }

  function validateClient(vals) {
    var errors = {};
    if (!vals.fullName.trim()) errors.fullName = 'Full name is required.';
    if (!vals.email.trim() || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(vals.email.trim())) {
      errors.email = 'Please enter a valid email address.';
    }
    if (vals.phone.trim() && !/^[6-9]\d{9}$/.test(vals.phone.trim())) {
      errors.phone = 'Enter a valid 10-digit Indian mobile number starting with 6-9.';
    }
    if (!vals.subject.trim()) errors.subject = 'Subject is required.';
    if (vals.message.trim().length < 10) {
      errors.message = 'Please enter at least 10 characters so we can assist you.';
    }
    if (vals.preferredContact === 'phone' && !vals.phone.trim()) {
      errors.phone = 'Mobile number is required when preferred contact is Phone Call.';
    }
    return errors;
  }

  function handleSubmit(e) {
    e.preventDefault();
    clearErrors();
    var vals = readFormValues();
    var clientErrs = validateClient(vals);
    if (Object.keys(clientErrs).length > 0) {
      Object.keys(clientErrs).forEach(function (k) {
        showFieldError(k, clientErrs[k]);
      });
      if (global.EcoWings) {
        global.EcoWings.showToast('Please fix the highlighted fields.', 'error');
      }
      return;
    }

    var btn = el('contact-submit-btn');
    if (global.EcoWings) {
      global.EcoWings.setButtonLoading(btn, true, 'Sending...');
    }

    global.EcoWings.fetch('/api/inquiries', {
      method: 'POST',
      body: {
        fullName: vals.fullName.trim(),
        inquiryType: vals.inquiryType,
        email: vals.email.trim(),
        phone: vals.phone.trim(),
        subject: vals.subject.trim(),
        message: vals.message.trim(),
        organization: vals.organization.trim(),
        state: vals.state.trim(),
        preferredContact: vals.preferredContact
      }
    })
      .then(function (data) {
        var inq = data.inquiry || {};
        if (global.EcoWings && global.EcoWings.drafts) {
          global.EcoWings.drafts.clear(DRAFT_KEY);
        }
        var draftBar = el('contact-draft-bar');
        if (draftBar) draftBar.hidden = true;

        var formEl = el('contact-inquiry-form');
        var confirmBox = el('inquiry-confirm-box');
        if (el('confirm-inq-id')) el('confirm-inq-id').textContent = inq.id || 'EW-INQ';
        if (el('confirm-inq-summary')) {
          el('confirm-inq-summary').textContent =
            'Thank you, ' +
            (inq.fullName || vals.fullName) +
            '. Your ' +
            (inq.inquiryLabel || 'inquiry') +
            ' has been logged for follow-up at ' +
            (inq.email || vals.email) +
            '.';
        }
        if (formEl) formEl.hidden = true;
        if (confirmBox) confirmBox.hidden = false;
        if (global.EcoWings) {
          global.EcoWings.showToast('Inquiry submitted (' + (inq.id || '') + ').', 'success');
        }
      })
      .catch(function (err) {
        var fieldErrors = err && err.data && err.data.errors;
        if (fieldErrors) {
          Object.keys(fieldErrors).forEach(function (k) {
            showFieldError(k, fieldErrors[k]);
          });
        }
        if (global.EcoWings) {
          global.EcoWings.showToast(err.message || 'Failed to submit inquiry.', 'error');
        }
      })
      .finally(function () {
        if (global.EcoWings) {
          global.EcoWings.setButtonLoading(btn, false);
        }
      });
  }

  function renderAdminInquiries(items) {
    var listEl = el('crm-inq-list');
    if (!listEl || !global.EcoWings) {
      return;
    }
    var escapeHtml = global.EcoWings.escapeHtml;
    if (!items || items.length === 0) {
      listEl.innerHTML = global.EcoWings.renderEmptyState(
        'No inquiries match these filters',
        'Try clearing the audience, status, or search filter.',
        'Reset Filters',
        'crm-inq-reset-empty-btn'
      );
      var resetBtn = el('crm-inq-reset-empty-btn');
      if (resetBtn) {
        resetBtn.addEventListener('click', function () {
          if (el('crm-inq-filter-type')) el('crm-inq-filter-type').value = '';
          if (el('crm-inq-filter-status')) el('crm-inq-filter-status').value = '';
          if (el('crm-inq-search')) el('crm-inq-search').value = '';
          loadAdminInquiries();
        });
      }
      return;
    }

    listEl.innerHTML = items
      .map(function (item) {
        var statusOptions = ADMIN_STATUSES.map(function (st) {
          return (
            '<option value="' +
            escapeHtml(st) +
            '"' +
            (item.status === st ? ' selected' : '') +
            '>' +
            escapeHtml(st) +
            '</option>'
          );
        }).join('');

        return (
          '<div class="ew-crm-inquiry-card" data-inq-id="' +
          escapeHtml(item.id) +
          '">' +
          '  <div class="ew-crm-inquiry-head">' +
          '    <div>' +
          '      <strong style="color:var(--green-900);">' +
          escapeHtml(item.subject) +
          '</strong>' +
          '      <div style="font-size:0.84rem;color:var(--text-secondary);margin-top:0.2rem;">' +
          escapeHtml(item.fullName) +
          (item.organization ? ' &bull; ' + escapeHtml(item.organization) : '') +
          ' &bull; ' +
          escapeHtml(item.email) +
          (item.phone ? ' &bull; ' + escapeHtml(item.phone) : '') +
          '      </div>' +
          '    </div>' +
          '    <div style="display:flex;gap:0.4rem;align-items:center;flex-wrap:wrap;">' +
          '      <span class="ew-badge ew-badge-optimal">' +
          escapeHtml(item.inquiryLabel || item.inquiryType) +
          '</span>' +
          '      <span style="font-size:0.8rem;color:var(--text-muted);">' +
          escapeHtml(item.id) +
          '</span>' +
          '    </div>' +
          '  </div>' +
          '  <p style="margin:0;font-size:0.92rem;color:var(--text-primary);white-space:pre-line;">' +
          escapeHtml(item.message) +
          '</p>' +
          '  <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;padding-top:0.4rem;border-top:1px solid var(--border-subtle);">' +
          '    <span style="font-size:0.82rem;color:var(--text-muted);">' +
          escapeHtml(global.EcoWings.formatDate(item.createdAt)) +
          (item.state ? ' &bull; ' + escapeHtml(item.state) : '') +
          '</span>' +
          '    <div style="display:flex;align-items:center;gap:0.5rem;">' +
          '      <label style="font-size:0.82rem;font-weight:600;color:var(--text-secondary);">Status</label>' +
          '      <select class="ew-select ew-crm-inq-status" style="width:auto;padding:0.3rem 0.6rem;font-size:0.85rem;" data-inq-id="' +
          escapeHtml(item.id) +
          '">' +
          statusOptions +
          '</select>' +
          '    </div>' +
          '  </div>' +
          '</div>'
        );
      })
      .join('');

    listEl.querySelectorAll('.ew-crm-inq-status').forEach(function (sel) {
      sel.addEventListener('change', function () {
        var id = sel.getAttribute('data-inq-id');
        var nextStatus = sel.value;
        var prevItem = crmInquiriesCache.find(function (x) {
          return x.id === id;
        });
        var prevStatus = prevItem ? prevItem.status : 'New';
        if (prevItem) prevItem.status = nextStatus;

        global.EcoWings.fetch('/api/admin/inquiries/' + encodeURIComponent(id), {
          method: 'PATCH',
          body: { status: nextStatus }
        })
          .then(function () {
            global.EcoWings.showToast('Updated ' + id + ' to ' + nextStatus + '.', {
              type: 'success',
              onUndo: function () {
                sel.value = prevStatus;
                if (prevItem) prevItem.status = prevStatus;
                global.EcoWings.fetch('/api/admin/inquiries/' + encodeURIComponent(id), {
                  method: 'PATCH',
                  body: { status: prevStatus }
                }).then(function () {
                  global.EcoWings.showToast('Reverted ' + id + ' to ' + prevStatus + '.', 'info');
                });
              }
            });
          })
          .catch(function (err) {
            sel.value = prevStatus;
            if (prevItem) prevItem.status = prevStatus;
            global.EcoWings.showToast(err.message || 'Could not update inquiry status.', 'error');
          });
      });
    });
  }

  function loadAdminInquiries() {
    var listEl = el('crm-inq-list');
    if (!listEl || !global.EcoWings) {
      return;
    }
    listEl.innerHTML = global.EcoWings.renderSkeletonCards(3);
    var params = [];
    var typeVal = (el('crm-inq-filter-type') && el('crm-inq-filter-type').value) || '';
    var statusVal = (el('crm-inq-filter-status') && el('crm-inq-filter-status').value) || '';
    var qVal = (el('crm-inq-search') && el('crm-inq-search').value.trim()) || '';
    if (typeVal) params.push('type=' + encodeURIComponent(typeVal));
    if (statusVal) params.push('status=' + encodeURIComponent(statusVal));
    if (qVal) params.push('q=' + encodeURIComponent(qVal));
    var url = '/api/admin/inquiries' + (params.length ? '?' + params.join('&') : '');

    global.EcoWings.fetch(url)
      .then(function (data) {
        crmInquiriesCache = data.inquiries || [];
        renderAdminInquiries(crmInquiriesCache);
      })
      .catch(function (err) {
        listEl.innerHTML = global.EcoWings.renderErrorState(
          'Unable to load inquiry queue',
          err.message || 'Please check your Admin session and retry.',
          'crm-inq-retry-btn'
        );
        var retry = el('crm-inq-retry-btn');
        if (retry) retry.addEventListener('click', loadAdminInquiries);
      });
  }

  function switchTab(tabName) {
    var isAdminTab = tabName === 'admin';
    var formPanel = el('panel-inquiry-form');
    var adminPanel = el('panel-admin-inquiries');
    var formTab = el('tab-inquiry-form');
    var adminTab = el('tab-admin-inquiries');
    if (formPanel) formPanel.hidden = isAdminTab;
    if (adminPanel) adminPanel.hidden = !isAdminTab;
    if (formTab) {
      formTab.className = 'ew-btn ew-btn-sm ' + (isAdminTab ? 'ew-btn-outline' : 'ew-btn-primary');
      formTab.setAttribute('aria-selected', String(!isAdminTab));
    }
    if (adminTab) {
      adminTab.className = 'ew-btn ew-btn-sm ' + (isAdminTab ? 'ew-btn-primary' : 'ew-btn-outline');
      adminTab.setAttribute('aria-selected', String(isAdminTab));
    }
    if (isAdminTab) {
      loadAdminInquiries();
    }
  }

  function syncAuthView(user) {
    var tabs = el('contact-mode-tabs');
    var isAdmin = Boolean(user && user.role === 'admin');
    if (tabs) {
      tabs.hidden = !isAdmin;
    }
    if (!isAdmin) {
      switchTab('form');
    }
    if (user && el('inq-full-name') && !el('inq-full-name').value) {
      el('inq-full-name').value = user.name || '';
    }
    if (user && el('inq-email') && !el('inq-email').value) {
      el('inq-email').value = user.email || '';
    }
    if (user && el('inq-state') && !el('inq-state').value && user.state) {
      el('inq-state').value = user.state;
    }
  }

  function init() {
    var params = new URLSearchParams(global.location.search || '');
    var presetType = (params.get('type') || '').toLowerCase();
    if (AUDIENCE_META[presetType]) {
      setAudience(presetType);
    }

    document.querySelectorAll('[data-inquiry-preset]').forEach(function (card) {
      card.addEventListener('click', function () {
        setAudience(card.getAttribute('data-inquiry-preset'));
        saveDraft();
      });
    });

    var typeSelect = el('inq-type');
    if (typeSelect) {
      typeSelect.addEventListener('change', function () {
        setAudience(typeSelect.value);
        saveDraft();
      });
    }

    var formEl = el('contact-inquiry-form');
    if (formEl) {
      formEl.addEventListener('submit', handleSubmit);
      formEl.addEventListener('input', saveDraft);
      formEl.addEventListener('change', saveDraft);
    }

    if (global.EcoWings && global.EcoWings.drafts && !presetType) {
      var saved = global.EcoWings.drafts.load(DRAFT_KEY);
      if (saved && saved.data) {
        writeFormValues(saved.data);
        var draftBar = el('contact-draft-bar');
        if (draftBar) draftBar.hidden = false;
      }
    }

    var clearDraftBtn = el('contact-clear-draft-btn');
    if (clearDraftBtn) {
      clearDraftBtn.addEventListener('click', function () {
        var snapshot = readFormValues();
        if (global.EcoWings && global.EcoWings.drafts) {
          global.EcoWings.drafts.clear(DRAFT_KEY);
        }
        if (formEl) formEl.reset();
        setAudience('customer');
        var draftBar = el('contact-draft-bar');
        if (draftBar) draftBar.hidden = true;
        if (global.EcoWings) {
          global.EcoWings.showToast('Inquiry draft cleared.', {
            type: 'info',
            onUndo: function () {
              writeFormValues(snapshot);
              saveDraft();
              if (draftBar) draftBar.hidden = false;
            }
          });
        }
      });
    }

    var sendAnotherBtn = el('send-another-inq-btn');
    if (sendAnotherBtn) {
      sendAnotherBtn.addEventListener('click', function () {
        if (formEl) {
          formEl.reset();
          formEl.hidden = false;
        }
        if (el('inquiry-confirm-box')) el('inquiry-confirm-box').hidden = true;
        clearErrors();
        setAudience('customer');
      });
    }

    document.querySelectorAll('[data-copy-text]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var txt = btn.getAttribute('data-copy-text') || '';
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(function () {
            if (global.EcoWings) global.EcoWings.showToast('Copied ' + txt, 'success');
          });
        } else if (global.EcoWings) {
          global.EcoWings.showToast('Email: ' + txt, 'info');
        }
      });
    });

    if (el('tab-inquiry-form')) {
      el('tab-inquiry-form').addEventListener('click', function () {
        switchTab('form');
      });
    }
    if (el('tab-admin-inquiries')) {
      el('tab-admin-inquiries').addEventListener('click', function () {
        switchTab('admin');
      });
    }
    if (el('crm-inq-refresh-btn')) {
      el('crm-inq-refresh-btn').addEventListener('click', loadAdminInquiries);
    }
    ['crm-inq-filter-type', 'crm-inq-filter-status', 'crm-inq-search'].forEach(function (id) {
      var node = el(id);
      if (node) {
        node.addEventListener(id === 'crm-inq-search' ? 'input' : 'change', loadAdminInquiries);
      }
    });

    if (global.EcoWings && typeof global.EcoWings.onAuthChange === 'function') {
      global.EcoWings.onAuthChange(syncAuthView, { immediate: true });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})(window);
