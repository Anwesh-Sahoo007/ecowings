/* EcoWings Service Booking & Admin/CRM Queue Logic (M4) */
(function (global) {
  'use strict';

  var INDIAN_STATES = [
    'Andhra Pradesh',
    'Arunachal Pradesh',
    'Assam',
    'Bihar',
    'Chhattisgarh',
    'Goa',
    'Gujarat',
    'Haryana',
    'Himachal Pradesh',
    'Jharkhand',
    'Karnataka',
    'Kerala',
    'Madhya Pradesh',
    'Maharashtra',
    'Manipur',
    'Meghalaya',
    'Mizoram',
    'Nagaland',
    'Odisha',
    'Punjab',
    'Rajasthan',
    'Sikkim',
    'Tamil Nadu',
    'Telangana',
    'Tripura',
    'Uttar Pradesh',
    'Uttarakhand',
    'West Bengal'
  ];

  var INDIAN_UTS = [
    'Andaman and Nicobar Islands',
    'Chandigarh',
    'Dadra and Nagar Haveli and Daman and Diu',
    'Delhi',
    'Jammu and Kashmir',
    'Ladakh',
    'Lakshadweep',
    'Puducherry'
  ];

  var VALID_STATE_SET = new Set(INDIAN_STATES.concat(INDIAN_UTS));

  var SERVICE_TYPES = {
    soil_testing: 'Soil Testing & ICAR Analytics',
    drone_spraying: 'Precision Drone Spraying',
    machinery_spraying: 'Precision Machinery Spraying',
    combo_soil_and_spray: 'Soil Testing + Precision Spraying Combo'
  };

  var BOOKING_STATUSES = [
    'Pending',
    'Contacted',
    'Confirmed',
    'Scheduled',
    'Completed',
    'Cancelled'
  ];

  var FIELD_INPUT_IDS = {
    fullName: 'booking-full-name',
    phone: 'booking-phone',
    email: 'booking-email',
    state: 'booking-state',
    district: 'booking-district',
    village: 'booking-village',
    pincode: 'booking-pincode',
    coordinates: 'booking-coordinates',
    landAreaAcres: 'booking-land-area',
    serviceType: 'booking-service-type',
    preferredDate: 'booking-preferred-date',
    targetCrop: 'booking-target-crop',
    notes: 'booking-notes'
  };

  var crmState = {
    activeTab: 'book',
    bookings: [],
    counts: {},
    loading: false,
    isAdmin: false
  };

  function byId(id) {
    return document.getElementById(id);
  }

  function escapeHtml(val) {
    if (global.EcoWings && typeof global.EcoWings.escapeHtml === 'function') {
      return global.EcoWings.escapeHtml(val);
    }
    if (val === null || val === undefined) {
      return '';
    }
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatTimestamp(isoString) {
    if (global.EcoWings && typeof global.EcoWings.formatDate === 'function') {
      return global.EcoWings.formatDate(isoString);
    }
    return String(isoString || '');
  }

  function getTodayUtcYmd() {
    return new Date().toISOString().slice(0, 10);
  }

  function getMinAllowedDateYmd() {
    return getTodayUtcYmd();
  }

  function statusBadgeClass(status) {
    var key = String(status || 'Pending').toLowerCase();
    if (
      key === 'pending' ||
      key === 'contacted' ||
      key === 'confirmed' ||
      key === 'scheduled' ||
      key === 'completed' ||
      key === 'cancelled'
    ) {
      return 'ew-status-' + key;
    }
    return 'ew-status-pending';
  }

  function populateStateSelect(selectEl, includeAllOption) {
    if (!selectEl) {
      return;
    }
    var html = includeAllOption
      ? '<option value="">All States / UTs</option>'
      : '<option value="">Select State / Union Territory</option>';

    html += '<optgroup label="States (28)">';
    INDIAN_STATES.forEach(function (st) {
      html += '<option value="' + escapeHtml(st) + '">' + escapeHtml(st) + '</option>';
    });
    html += '</optgroup>';

    html += '<optgroup label="Union Territories (8)">';
    INDIAN_UTS.forEach(function (ut) {
      html += '<option value="' + escapeHtml(ut) + '">' + escapeHtml(ut) + '</option>';
    });
    html += '</optgroup>';

    selectEl.innerHTML = html;
  }

  function populateServiceSelect(selectEl, defaultLabel) {
    if (!selectEl) {
      return;
    }
    var html = '<option value="">' + escapeHtml(defaultLabel) + '</option>';
    Object.keys(SERVICE_TYPES).forEach(function (key) {
      html +=
        '<option value="' +
        escapeHtml(key) +
        '">' +
        escapeHtml(SERVICE_TYPES[key]) +
        '</option>';
    });
    selectEl.innerHTML = html;
  }

  function populateStatusSelect(selectEl) {
    if (!selectEl) {
      return;
    }
    var html = '<option value="">All Statuses</option>';
    BOOKING_STATUSES.forEach(function (st) {
      html += '<option value="' + escapeHtml(st) + '">' + escapeHtml(st) + '</option>';
    });
    selectEl.innerHTML = html;
  }

  function clearFieldErrors() {
    var summaryBox = byId('booking-form-error');
    if (summaryBox) {
      summaryBox.textContent = '';
      summaryBox.hidden = true;
    }
    Object.keys(FIELD_INPUT_IDS).forEach(function (fieldKey) {
      var input = byId(FIELD_INPUT_IDS[fieldKey]);
      var errEl = byId('err-' + fieldKey);
      if (input) {
        input.classList.remove('is-invalid');
        input.removeAttribute('aria-invalid');
      }
      if (errEl) {
        errEl.textContent = '';
        errEl.hidden = true;
      }
    });
  }

  function applyFieldErrors(fieldErrors, summaryMessage) {
    var summaryBox = byId('booking-form-error');
    if (summaryBox) {
      summaryBox.textContent =
        summaryMessage || 'Please review and correct the highlighted fields.';
      summaryBox.hidden = false;
    }

    var firstInvalidInput = null;
    if (fieldErrors && typeof fieldErrors === 'object') {
      Object.keys(fieldErrors).forEach(function (fieldKey) {
        var input = byId(FIELD_INPUT_IDS[fieldKey]);
        var errEl = byId('err-' + fieldKey);
        if (input) {
          input.classList.add('is-invalid');
          input.setAttribute('aria-invalid', 'true');
          if (!firstInvalidInput) {
            firstInvalidInput = input;
          }
        }
        if (errEl) {
          errEl.textContent = String(fieldErrors[fieldKey] || '');
          errEl.hidden = false;
        }
      });
    }
    if (firstInvalidInput && typeof firstInvalidInput.focus === 'function') {
      firstInvalidInput.focus();
    }
  }

  function validateBookingForm() {
    var errors = {};
    var fullName = (byId('booking-full-name').value || '').trim();
    var phone = (byId('booking-phone').value || '').trim();
    var email = (byId('booking-email').value || '').trim();
    var state = (byId('booking-state').value || '').trim();
    var district = (byId('booking-district').value || '').trim();
    var village = (byId('booking-village').value || '').trim();
    var pincode = (byId('booking-pincode').value || '').trim();
    var coordinates = (byId('booking-coordinates').value || '').trim();
    var rawArea = (byId('booking-land-area').value || '').trim();
    var serviceType = (byId('booking-service-type').value || '').trim();
    var preferredDate = (byId('booking-preferred-date').value || '').trim();
    var targetCrop = (byId('booking-target-crop').value || '').trim();
    var notes = (byId('booking-notes').value || '').trim();

    if (!fullName) {
      errors.fullName = 'Full name is required.';
    } else if (fullName.length > 150) {
      errors.fullName = 'Full name must be at most 150 characters.';
    }

    if (!/^[6-9]\d{9}$/.test(phone)) {
      errors.phone = 'Enter a valid 10-digit Indian mobile number starting with 6-9.';
    }

    if (email && (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || email.indexOf('..') !== -1)) {
      errors.email = 'Enter a valid email address.';
    }

    if (!state || !VALID_STATE_SET.has(state)) {
      errors.state = 'Select a valid Indian State or Union Territory.';
    }

    if (!district) {
      errors.district = 'District is required.';
    }

    if (!village) {
      errors.village = 'Village / Town is required.';
    }

    if (!/^[1-9]\d{5}$/.test(pincode)) {
      errors.pincode = 'Enter a valid 6-digit Indian PIN code (first digit 1-9).';
    }

    var areaNum = Number(rawArea);
    var roundedArea = Number.isFinite(areaNum) ? Math.round(areaNum * 10000) / 10000 : NaN;
    if (!rawArea || !Number.isFinite(areaNum) || roundedArea <= 0) {
      errors.landAreaAcres = 'Land area in acres must be at least 0.0001.';
    }

    if (!serviceType || !Object.prototype.hasOwnProperty.call(SERVICE_TYPES, serviceType)) {
      errors.serviceType = 'Select a valid EcoWings service type.';
    }

    var minYmd = getMinAllowedDateYmd();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(preferredDate)) {
      errors.preferredDate = 'Preferred date must be in YYYY-MM-DD format.';
    } else if (preferredDate < minYmd) {
      errors.preferredDate = 'Preferred date cannot be in the past.';
    }

    if (!targetCrop) {
      errors.targetCrop = 'Target crop is required.';
    }

    return {
      valid: Object.keys(errors).length === 0,
      errors: errors,
      payload: {
        fullName: fullName,
        phone: phone,
        email: email,
        state: state,
        district: district,
        village: village,
        pincode: pincode,
        coordinates: coordinates,
        landAreaAcres: areaNum,
        serviceType: serviceType,
        preferredDate: preferredDate,
        targetCrop: targetCrop,
        notes: notes
      }
    };
  }

  function renderConfirmation(responsePayload) {
    var booking = (responsePayload && responsePayload.booking) || {};
    var bookingId = (responsePayload && responsePayload.bookingId) || booking.id || '';
    var status = (responsePayload && responsePayload.status) || booking.status || 'Pending';

    var idEl = byId('confirm-booking-id');
    var statusEl = byId('confirm-booking-status');
    var summaryEl = byId('confirm-booking-summary');
    var cardEl = byId('booking-confirmation');
    var formCardEl = byId('booking-form-card');

    if (idEl) {
      idEl.textContent = bookingId;
    }
    if (statusEl) {
      statusEl.textContent = status;
      statusEl.className = 'ew-badge ' + statusBadgeClass(status);
    }

    if (summaryEl) {
      var locationParts = [
        booking.village || '',
        booking.district || '',
        booking.state || '',
        booking.pincode ? 'PIN ' + booking.pincode : ''
      ].filter(Boolean);

      var items = [
        ['Farmer Name', booking.fullName || ''],
        ['Mobile Number', booking.phone || ''],
        ['Email', booking.email || 'Not provided'],
        ['Land Location', locationParts.join(', ')],
        ['Coordinates / Plot Ref', booking.coordinates || 'Not provided'],
        ['Land Area', (booking.landAreaAcres != null ? booking.landAreaAcres : '') + ' Acres'],
        ['Service Type', booking.serviceLabel || SERVICE_TYPES[booking.serviceType] || booking.serviceType || ''],
        ['Preferred Date', booking.preferredDate || ''],
        ['Target Crop', booking.targetCrop || ''],
        ['Field Notes', booking.notes || 'None']
      ];

      summaryEl.innerHTML = items
        .map(function (pair) {
          return (
            '<div class="ew-summary-item">' +
            '  <dt>' + escapeHtml(pair[0]) + '</dt>' +
            '  <dd>' + escapeHtml(pair[1]) + '</dd>' +
            '</div>'
          );
        })
        .join('');
    }

    if (formCardEl) {
      formCardEl.hidden = true;
    }
    if (cardEl) {
      cardEl.hidden = false;
      if (typeof cardEl.scrollIntoView === 'function') {
        cardEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }
  }

  function handleBookingSubmit(event) {
    event.preventDefault();
    clearFieldErrors();

    var validation = validateBookingForm();
    if (!validation.valid) {
      applyFieldErrors(
        validation.errors,
        'Validation failed. Please correct the highlighted fields.'
      );
      return;
    }

    var submitBtn = byId('booking-submit-btn');
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = 'Submitting Booking...';
    }

    global.ecowingsFetch('/api/bookings', {
      method: 'POST',
      body: validation.payload
    })
      .then(function (data) {
        renderConfirmation(data);
        if (global.EcoWings && typeof global.EcoWings.showToast === 'function') {
          global.EcoWings.showToast(
            'Booking confirmed: ' + (data.bookingId || ''),
            'success'
          );
        }
        if (crmState.isAdmin && crmState.activeTab === 'crm') {
          loadCrmBookings({ silent: true });
        }
      })
      .catch(function (err) {
        var fieldMap = (err.data && (err.data.fields || err.data.fieldErrors)) || null;
        applyFieldErrors(fieldMap, err.message || 'Unable to submit booking.');
      })
      .finally(function () {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = 'Submit Service Booking';
        }
      });
  }

  function resetBookingFormView() {
    var form = byId('booking-form');
    var formCard = byId('booking-form-card');
    var confirmCard = byId('booking-confirmation');
    if (form) {
      form.reset();
    }
    clearFieldErrors();
    if (confirmCard) {
      confirmCard.hidden = true;
    }
    if (formCard) {
      formCard.hidden = false;
    }
  }

  function setCrmFeedback(message, kind) {
    var el = byId('crm-feedback');
    if (!el) {
      return;
    }
    if (!message) {
      el.textContent = '';
      el.hidden = true;
      el.className = 'ew-alert';
      return;
    }
    el.textContent = String(message);
    el.className = 'ew-alert ew-alert-' + (kind || 'info');
    el.hidden = false;
  }

  function renderCrmSummaryCards(counts) {
    var container = byId('crm-status-cards');
    if (!container) {
      return;
    }
    var safeCounts = counts || {};
    var cards = [
      { label: 'Total Bookings', value: Number(safeCounts.total || 0), badge: '' }
    ];
    BOOKING_STATUSES.forEach(function (st) {
      cards.push({
        label: st,
        value: Number(safeCounts[st] || 0),
        badge: statusBadgeClass(st)
      });
    });

    container.innerHTML = cards
      .map(function (c) {
        var labelHtml = c.badge
          ? '<span class="ew-badge ' + escapeHtml(c.badge) + '">' + escapeHtml(c.label) + '</span>'
          : escapeHtml(c.label);
        return (
          '<div class="ew-stat-card">' +
          '  <div class="ew-stat-label">' + labelHtml + '</div>' +
          '  <div class="ew-stat-value">' + escapeHtml(c.value) + '</div>' +
          '</div>'
        );
      })
      .join('');
  }

  function renderCrmTable(bookings, counts) {
    var tbody = byId('crm-table-body');
    var emptyState = byId('crm-empty-state');
    var countLabel = byId('crm-record-count');
    var filterSummary = byId('crm-filter-summary');

    if (!tbody) {
      return;
    }

    var list = Array.isArray(bookings) ? bookings : [];
    var totalCount = counts && typeof counts.total === 'number' ? counts.total : list.length;

    if (countLabel) {
      countLabel.textContent =
        list.length + ' shown' + (totalCount !== list.length ? ' (of ' + totalCount + ' total)' : '');
    }
    if (filterSummary) {
      filterSummary.textContent =
        list.length === totalCount
          ? 'All Bookings (' + totalCount + ')'
          : list.length + ' of ' + totalCount + ' Matching';
    }

    if (list.length === 0) {
      tbody.innerHTML = '';
      if (emptyState) {
        emptyState.hidden = false;
      }
      return;
    }

    if (emptyState) {
      emptyState.hidden = true;
    }

    tbody.innerHTML = list
      .map(function (b) {
        var statusOptionsHtml = BOOKING_STATUSES.map(function (st) {
          var selected = st === b.status ? ' selected' : '';
          return '<option value="' + escapeHtml(st) + '"' + selected + '>' + escapeHtml(st) + '</option>';
        }).join('');

        var serviceLabel = b.serviceLabel || SERVICE_TYPES[b.serviceType] || b.serviceType || '';
        var notesHtml = b.notes
          ? '<div class="ew-crm-cell-sub"><strong>Farmer note:</strong> ' + escapeHtml(b.notes) + '</div>'
          : '';
        var coordsHtml = b.coordinates
          ? '<div class="ew-crm-cell-sub">Coords: ' + escapeHtml(b.coordinates) + '</div>'
          : '';
        var emailHtml = b.email
          ? '<div class="ew-crm-cell-sub">' + escapeHtml(b.email) + '</div>'
          : '';

        return (
          '<tr data-booking-id="' + escapeHtml(b.id) + '">' +
          '  <td>' +
          '    <div class="ew-crm-cell-title ew-mono">' + escapeHtml(b.id) + '</div>' +
          '    <div class="ew-crm-cell-sub">Preferred: ' + escapeHtml(b.preferredDate) + '</div>' +
          '    <div class="ew-crm-cell-sub">Created: ' + escapeHtml(formatTimestamp(b.createdAt)) + '</div>' +
          '  </td>' +
          '  <td>' +
          '    <div class="ew-crm-cell-title">' + escapeHtml(b.fullName) + '</div>' +
          '    <div class="ew-crm-cell-sub ew-mono">' + escapeHtml(b.phone) + '</div>' +
          emailHtml +
          '  </td>' +
          '  <td>' +
          '    <div class="ew-crm-cell-title">' + escapeHtml(b.village) + ', ' + escapeHtml(b.district) + '</div>' +
          '    <div class="ew-crm-cell-sub">' + escapeHtml(b.state) + ' · PIN ' + escapeHtml(b.pincode) + '</div>' +
          '    <div class="ew-crm-cell-sub">Area: ' + escapeHtml(b.landAreaAcres) + ' acres</div>' +
          coordsHtml +
          '  </td>' +
          '  <td>' +
          '    <div class="ew-crm-cell-title">' + escapeHtml(serviceLabel) + '</div>' +
          '    <div class="ew-crm-cell-sub">Crop: ' + escapeHtml(b.targetCrop) + '</div>' +
          notesHtml +
          '  </td>' +
          '  <td>' +
          '    <span class="ew-badge ' + escapeHtml(statusBadgeClass(b.status)) + '">' +
          escapeHtml(b.status) +
          '</span>' +
          '    <div class="ew-crm-cell-sub" style="margin-top:0.35rem;">Updated: ' +
          escapeHtml(formatTimestamp(b.updatedAt)) +
          '</div>' +
          '  </td>' +
          '  <td>' +
          '    <div class="ew-crm-row-controls">' +
          '      <select class="ew-select ew-crm-status-select" aria-label="Status for ' + escapeHtml(b.id) + '">' +
          statusOptionsHtml +
          '      </select>' +
          '      <textarea class="ew-textarea ew-crm-notes-input" rows="2" maxlength="2000" aria-label="CRM notes for ' +
          escapeHtml(b.id) +
          '" placeholder="Add CRM follow-up notes...">' +
          escapeHtml(b.crmNotes || '') +
          '</textarea>' +
          '      <button type="button" class="ew-btn ew-btn-primary ew-btn-sm ew-crm-save-btn">Save Update</button>' +
          '    </div>' +
          '  </td>' +
          '</tr>'
        );
      })
      .join('');
  }

  function clearCrmDom() {
    crmState.bookings = [];
    crmState.counts = {};
    crmState.loading = false;

    var tbody = byId('crm-table-body');
    var cards = byId('crm-status-cards');
    var emptyState = byId('crm-empty-state');
    var loadingEl = byId('crm-loading');
    var countLabel = byId('crm-record-count');

    if (tbody) {
      tbody.innerHTML = '';
    }
    if (cards) {
      cards.innerHTML = '';
    }
    if (emptyState) {
      emptyState.hidden = true;
    }
    if (loadingEl) {
      loadingEl.hidden = true;
    }
    if (countLabel) {
      countLabel.textContent = '0 records';
    }
    setCrmFeedback('', 'info');
  }

  function loadCrmBookings(options) {
    if (!crmState.isAdmin) {
      clearCrmDom();
      return Promise.resolve();
    }

    var opts = options || {};
    var params = new URLSearchParams();
    var statusVal = (byId('crm-filter-status') && byId('crm-filter-status').value) || '';
    var serviceVal = (byId('crm-filter-service') && byId('crm-filter-service').value) || '';
    var stateVal = (byId('crm-filter-state') && byId('crm-filter-state').value) || '';
    var qVal = ((byId('crm-filter-search') && byId('crm-filter-search').value) || '').trim();

    if (statusVal) {
      params.set('status', statusVal);
    }
    if (serviceVal) {
      params.set('serviceType', serviceVal);
    }
    if (stateVal) {
      params.set('state', stateVal);
    }
    if (qVal) {
      params.set('q', qVal);
    }

    var queryStr = params.toString();
    var url = '/api/admin/bookings' + (queryStr ? '?' + queryStr : '');

    var loadingEl = byId('crm-loading');
    if (loadingEl && !opts.silent) {
      loadingEl.hidden = false;
    }
    crmState.loading = true;

    return global.ecowingsFetch(url)
      .then(function (data) {
        if (!crmState.isAdmin) {
          clearCrmDom();
          return;
        }
        crmState.bookings = Array.isArray(data.bookings) ? data.bookings : [];
        crmState.counts = data.counts || {};
        renderCrmSummaryCards(crmState.counts);
        renderCrmTable(crmState.bookings, crmState.counts);
      })
      .catch(function (err) {
        if (err && (err.status === 401 || err.status === 403)) {
          crmState.isAdmin = false;
          syncAdminGate(null);
          return;
        }
        setCrmFeedback(err.message || 'Failed to load CRM queue.', 'error');
      })
      .finally(function () {
        crmState.loading = false;
        if (loadingEl) {
          loadingEl.hidden = true;
        }
      });
  }

  function handleCrmSaveRow(saveBtn) {
    if (!crmState.isAdmin) {
      return;
    }
    var row = saveBtn.closest('tr[data-booking-id]');
    if (!row) {
      return;
    }
    var bookingId = row.getAttribute('data-booking-id');
    var statusSelect = row.querySelector('.ew-crm-status-select');
    var notesInput = row.querySelector('.ew-crm-notes-input');
    if (!bookingId || !statusSelect || !notesInput) {
      return;
    }

    var payload = {
      status: statusSelect.value,
      crmNotes: notesInput.value
    };

    saveBtn.disabled = true;
    saveBtn.textContent = 'Saving...';
    setCrmFeedback('', 'info');

    global.ecowingsFetch('/api/admin/bookings/' + encodeURIComponent(bookingId), {
      method: 'PATCH',
      body: payload
    })
      .then(function (data) {
        var updated = data && data.booking;
        if (updated) {
          setCrmFeedback(
            'Updated booking ' + updated.id + ' to status "' + updated.status + '".',
            'success'
          );
          if (global.EcoWings && typeof global.EcoWings.showToast === 'function') {
            global.EcoWings.showToast(
              'Booking ' + updated.id + ' updated to ' + updated.status,
              'success'
            );
          }
        }
        return loadCrmBookings({ silent: true });
      })
      .catch(function (err) {
        setCrmFeedback(err.message || 'Unable to update booking.', 'error');
      })
      .finally(function () {
        saveBtn.disabled = false;
        saveBtn.textContent = 'Save Update';
      });
  }

  function syncAdminGate(user) {
    var isAdmin = Boolean(user && user.role === 'admin');
    crmState.isAdmin = isAdmin;

    var restrictedPanel = byId('crm-restricted-panel');
    var authorizedPanel = byId('crm-authorized-panel');

    if (!isAdmin) {
      clearCrmDom();
      if (authorizedPanel) {
        authorizedPanel.hidden = true;
      }
      if (restrictedPanel) {
        restrictedPanel.hidden = false;
      }
      return;
    }

    if (restrictedPanel) {
      restrictedPanel.hidden = true;
    }
    if (authorizedPanel) {
      authorizedPanel.hidden = false;
    }
    loadCrmBookings();
  }

  function switchTab(tabName) {
    var isCrm = tabName === 'crm';
    crmState.activeTab = isCrm ? 'crm' : 'book';

    var btnBook = byId('tab-btn-book');
    var btnCrm = byId('tab-btn-crm');
    var panelBook = byId('tab-panel-book');
    var panelCrm = byId('tab-panel-crm');

    if (btnBook) {
      btnBook.classList.toggle('active', !isCrm);
      btnBook.setAttribute('aria-selected', !isCrm ? 'true' : 'false');
    }
    if (btnCrm) {
      btnCrm.classList.toggle('active', isCrm);
      btnCrm.setAttribute('aria-selected', isCrm ? 'true' : 'false');
    }
    if (panelBook) {
      panelBook.hidden = isCrm;
    }
    if (panelCrm) {
      panelCrm.hidden = !isCrm;
    }

    if (isCrm && crmState.isAdmin) {
      loadCrmBookings({ silent: true });
    }
  }

  function initBookingPage() {
    populateStateSelect(byId('booking-state'), false);
    populateServiceSelect(byId('booking-service-type'), 'Select Service Type');
    populateStatusSelect(byId('crm-filter-status'));
    populateServiceSelect(byId('crm-filter-service'), 'All Services');
    populateStateSelect(byId('crm-filter-state'), true);

    var dateInput = byId('booking-preferred-date');
    if (dateInput) {
      dateInput.min = getMinAllowedDateYmd();
    }

    var tabBook = byId('tab-btn-book');
    var tabCrm = byId('tab-btn-crm');
    if (tabBook) {
      tabBook.addEventListener('click', function () {
        switchTab('book');
      });
    }
    if (tabCrm) {
      tabCrm.addEventListener('click', function () {
        switchTab('crm');
      });
    }

    var form = byId('booking-form');
    if (form) {
      form.addEventListener('submit', handleBookingSubmit);
    }

    var bookAnotherBtn = byId('btn-book-another');
    if (bookAnotherBtn) {
      bookAnotherBtn.addEventListener('click', resetBookingFormView);
    }

    var openAuthBtn = byId('crm-open-auth-btn');
    if (openAuthBtn) {
      openAuthBtn.addEventListener('click', function () {
        if (global.EcoWings && typeof global.EcoWings.openAuthModal === 'function') {
          global.EcoWings.openAuthModal();
        }
      });
    }

    var applyBtn = byId('crm-apply-filters-btn');
    if (applyBtn) {
      applyBtn.addEventListener('click', function () {
        loadCrmBookings();
      });
    }

    var resetBtn = byId('crm-reset-filters-btn');
    if (resetBtn) {
      resetBtn.addEventListener('click', function () {
        if (byId('crm-filter-status')) byId('crm-filter-status').value = '';
        if (byId('crm-filter-service')) byId('crm-filter-service').value = '';
        if (byId('crm-filter-state')) byId('crm-filter-state').value = '';
        if (byId('crm-filter-search')) byId('crm-filter-search').value = '';
        loadCrmBookings();
      });
    }

    ['crm-filter-status', 'crm-filter-service', 'crm-filter-state'].forEach(function (id) {
      var el = byId(id);
      if (el) {
        el.addEventListener('change', function () {
          loadCrmBookings();
        });
      }
    });

    var searchInput = byId('crm-filter-search');
    if (searchInput) {
      searchInput.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') {
          event.preventDefault();
          loadCrmBookings();
        }
      });
    }

    var tbody = byId('crm-table-body');
    if (tbody) {
      tbody.addEventListener('click', function (event) {
        var btn = event.target.closest('.ew-crm-save-btn');
        if (btn) {
          handleCrmSaveRow(btn);
        }
      });
    }

    if (global.EcoWings && typeof global.EcoWings.onAuthChange === 'function') {
      global.EcoWings.onAuthChange(
        function (user) {
          syncAdminGate(user);
        },
        { immediate: true }
      );
    } else {
      syncAdminGate(null);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initBookingPage);
  } else {
    initBookingPage();
  }
})(window);
