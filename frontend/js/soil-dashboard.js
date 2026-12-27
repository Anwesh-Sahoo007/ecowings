/* EcoWings 3-Column Soil Health Dashboard & Admin Soil Analytics (M5) */
(function (global) {
  'use strict';

  var PARAM_INPUT_IDS = {
    area: 'land-area',
    soilType: 'soil-type',
    targetCrop: 'target-crop',
    nitrogen: 'param-nitrogen',
    phosphorus: 'param-phosphorus',
    potassium: 'param-potassium',
    ph: 'param-ph',
    ec: 'param-ec',
    moisture: 'param-moisture',
    humidity: 'param-humidity',
    temperature: 'param-temperature'
  };

  var state = {
    mode: 'sensor',
    sensorSource: 'simulated',
    sensorFetchSeq: 0,
    analysisSeq: 0,
    metadata: null,
    lastAnalysis: null,
    isAdmin: false,
    activeTab: 'dashboard',
    analyzeTimer: null,
    adminLoaded: false
  };

  function byId(id) {
    return document.getElementById(id);
  }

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

  function clearValidationErrors() {
    var formErr = byId('soil-form-error');
    if (formErr) {
      formErr.textContent = '';
      formErr.hidden = true;
    }
    Object.keys(PARAM_INPUT_IDS).forEach(function (key) {
      var input = byId(PARAM_INPUT_IDS[key]);
      var errEl = byId('err-' + key);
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

  function showValidationErrors(errors, summaryMsg) {
    var formErr = byId('soil-form-error');
    if (formErr) {
      formErr.textContent = summaryMsg || 'Please correct the highlighted soil input fields.';
      formErr.hidden = false;
    }
    if (!errors) {
      return;
    }
    Object.keys(errors).forEach(function (key) {
      var input = byId(PARAM_INPUT_IDS[key]);
      var errEl = byId('err-' + key);
      if (input) {
        input.classList.add('is-invalid');
        input.setAttribute('aria-invalid', 'true');
      }
      if (errEl) {
        errEl.textContent = String(errors[key]);
        errEl.hidden = false;
      }
    });
  }

  function setSaveFeedback(message, kind) {
    var box = byId('soil-save-feedback');
    if (!box) {
      return;
    }
    if (!message) {
      box.textContent = '';
      box.className = 'ew-alert';
      box.hidden = true;
      return;
    }
    box.textContent = String(message);
    box.className = 'ew-alert ew-alert-' + (kind || 'info');
    box.hidden = false;
  }

  function readAndValidatePayload() {
    var errors = {};

    var soilType = (byId('soil-type') && byId('soil-type').value) || '';
    var areaUnit = (byId('area-unit') && byId('area-unit').value) || 'acre';
    var targetCrop = (byId('target-crop') && byId('target-crop').value) || '';
    var farmerName = ((byId('farmer-name') && byId('farmer-name').value) || '').trim();
    var location = ((byId('farm-location') && byId('farm-location').value) || '').trim();

    if (!soilType) {
      errors.soilType = 'Select an ICAR soil type.';
    }
    if (!targetCrop) {
      errors.targetCrop = 'Select a target crop.';
    }

    function readNum(key, minVal, maxVal, strictPositive, label) {
      var el = byId(PARAM_INPUT_IDS[key]);
      var raw = el ? String(el.value || '').trim() : '';
      var num = Number(raw);
      if (!raw || !Number.isFinite(num)) {
        errors[key] = label + ' must be a valid number.';
        return NaN;
      }
      if (strictPositive && num <= 0) {
        errors[key] = label + ' must be greater than 0.';
        return NaN;
      }
      if (minVal !== null && num < minVal) {
        errors[key] = label + ' must be >= ' + minVal + '.';
        return NaN;
      }
      if (maxVal !== null && num > maxVal) {
        errors[key] = label + ' must be <= ' + maxVal + '.';
        return NaN;
      }
      return num;
    }

    var area = readNum('area', null, 1000000, true, 'Land area');
    var nitrogen = readNum('nitrogen', 0, 10000, false, 'Nitrogen');
    var phosphorus = readNum('phosphorus', 0, 5000, false, 'Phosphorus');
    var potassium = readNum('potassium', 0, 10000, false, 'Potassium');
    var ph = readNum('ph', 0, 14, false, 'Soil pH');
    var ec = readNum('ec', 0, 100, false, 'EC');
    var moisture = readNum('moisture', 0, 100, false, 'Moisture');
    var humidity = readNum('humidity', 0, 100, false, 'Humidity');
    var temperature = readNum('temperature', -10, 65, false, 'Temperature');

    return {
      valid: Object.keys(errors).length === 0,
      errors: errors,
      payload: {
        mode: state.mode,
        sensorSource: state.mode === 'manual' ? 'manual' : state.sensorSource,
        soilType: soilType,
        area: area,
        areaUnit: areaUnit,
        targetCrop: targetCrop,
        nitrogen: nitrogen,
        phosphorus: phosphorus,
        potassium: potassium,
        ph: ph,
        ec: ec,
        moisture: moisture,
        humidity: humidity,
        temperature: temperature,
        farmerName: farmerName,
        location: location
      }
    };
  }

  function updateSourceBadges(source, note, isManualOverride) {
    var badge = byId('sensor-source-badge');
    var ribbonBadge = byId('ribbon-mode-badge');
    var noteEl = byId('sensor-status-note');

    if (state.mode === 'manual') {
      var overrideActive = Boolean(isManualOverride);
      if (badge) {
        badge.textContent = overrideActive ? 'Manual Override' : 'Manual Entry';
        badge.className = 'ew-badge ew-badge-low';
      }
      if (ribbonBadge) {
        ribbonBadge.textContent = overrideActive ? 'Manual Override Mode' : 'Manual Entry Mode';
        ribbonBadge.className = 'ew-badge ew-badge-low';
      }
      if (noteEl && note) {
        noteEl.textContent = note;
      }
      return;
    }

    if (source === 'loading') {
      if (badge) {
        badge.textContent = 'Reading Sensor...';
        badge.className = 'ew-badge ew-badge-low';
      }
      if (ribbonBadge) {
        ribbonBadge.textContent = 'Reading Sensor...';
        ribbonBadge.className = 'ew-badge ew-badge-optimal';
      }
      if (noteEl && note) {
        noteEl.textContent = note;
      }
      return;
    }

    var isRemote = source === 'remote';
    if (badge) {
      badge.textContent = isRemote ? 'Remote Sensor Live' : 'Simulated Fallback';
      badge.className = isRemote ? 'ew-badge ew-badge-optimal' : 'ew-badge ew-badge-low';
    }
    if (ribbonBadge) {
      ribbonBadge.textContent = isRemote ? 'Remote Sensor Active' : 'Simulated Sensor Mode';
      ribbonBadge.className = 'ew-badge ew-badge-optimal';
    }
    if (noteEl && note) {
      noteEl.textContent = note;
    }
  }

  function setMode(nextMode, opts) {
    var options = opts || {};
    var isManual = nextMode === 'manual';
    if (state.analyzeTimer) {
      global.clearTimeout(state.analyzeTimer);
      state.analyzeTimer = null;
    }
    state.analysisSeq += 1;
    state.mode = isManual ? 'manual' : 'sensor';

    var sensorBtn = byId('btn-mode-sensor');
    var manualBtn = byId('btn-mode-manual');
    var sensorControls = byId('sensor-controls');

    if (sensorBtn) {
      sensorBtn.classList.toggle('active', !isManual);
      sensorBtn.setAttribute('aria-pressed', !isManual ? 'true' : 'false');
    }
    if (manualBtn) {
      manualBtn.classList.toggle('active', isManual);
      manualBtn.setAttribute('aria-pressed', isManual ? 'true' : 'false');
    }
    if (sensorControls) {
      sensorControls.hidden = isManual;
    }

    if (isManual) {
      state.sensorFetchSeq += 1;
      state.sensorSource = 'manual';
      var readBtn = byId('btn-read-sensor');
      if (readBtn) {
        readBtn.disabled = false;
        readBtn.textContent = 'Read / Simulate Sensor';
      }
      updateSourceBadges(
        'manual',
        options.manualOverride
          ? 'Sensor reading edited manually — switched to Manual Override.'
          : '',
        Boolean(options.manualOverride)
      );
      if (!options.manualOverride && !state.lastAnalysis) {
        runAnalysis();
      }
    } else {
      if (state.sensorSource === 'manual') {
        state.sensorSource = 'simulated';
      }
      if (options.fetchOnSensor) {
        fetchSensorReading();
      } else {
        updateSourceBadges(state.sensorSource, '');
      }
    }
  }

  function applyReadingToInputs(reading) {
    if (!reading) {
      return;
    }
    if (reading.soilType && byId('soil-type')) {
      var soilSelect = byId('soil-type');
      for (var i = 0; i < soilSelect.options.length; i += 1) {
        if (soilSelect.options[i].value === reading.soilType) {
          soilSelect.value = reading.soilType;
          break;
        }
      }
    }
    var map = {
      nitrogen: 'param-nitrogen',
      phosphorus: 'param-phosphorus',
      potassium: 'param-potassium',
      ph: 'param-ph',
      ec: 'param-ec',
      moisture: 'param-moisture',
      humidity: 'param-humidity',
      temperature: 'param-temperature'
    };
    Object.keys(map).forEach(function (k) {
      var el = byId(map[k]);
      if (el && reading[k] !== undefined && reading[k] !== null) {
        el.value = String(reading[k]);
      }
    });
  }

  function applySoilTypeDefaults(soilName) {
    if (!state.metadata || !Array.isArray(state.metadata.soilTypes)) {
      return;
    }
    var found = state.metadata.soilTypes.find(function (s) {
      return s.name === soilName || s.id === soilName;
    });
    if (found && found.defaultReading) {
      applyReadingToInputs(found.defaultReading);
    }
  }

  function getBadgeClassForSeverity(severity, status) {
    var sev = String(severity || '').toLowerCase();
    if (sev === 'low') {
      return 'ew-badge-low';
    }
    if (sev === 'high') {
      return 'ew-badge-high';
    }
    if (sev === 'optimal') {
      return 'ew-badge-optimal';
    }
    var st = String(status || '').toLowerCase();
    if (st.indexOf('low') !== -1 || st.indexOf('acidic') !== -1) {
      return 'ew-badge-low';
    }
    if (st.indexOf('optimal') !== -1 || st.indexOf('normal') !== -1) {
      return 'ew-badge-optimal';
    }
    return 'ew-badge-high';
  }

  function renderSafeLimits(comparisons) {
    var container = byId('safe-limits-list');
    var summaryBadge = byId('col2-summary-badge');
    if (!container) {
      return;
    }
    var list = Array.isArray(comparisons) ? comparisons : [];
    var optimalCount = list.filter(function (item) {
      return item.severity === 'optimal';
    }).length;

    if (summaryBadge) {
      summaryBadge.textContent = optimalCount + ' / ' + list.length + ' Optimal';
      summaryBadge.className =
        'ew-badge ' + (optimalCount === list.length ? 'ew-badge-optimal' : 'ew-badge-low');
    }

    container.innerHTML = list
      .map(function (item) {
        var minVal = Number(item.displayMin);
        var maxVal = Number(item.displayMax);
        var span = maxVal > minVal ? maxVal - minVal : 100;
        var rawVal = Number(item.value);
        var pct = Math.max(0, Math.min(100, ((rawVal - minVal) / span) * 100));
        var optMinPct = Math.max(
          0,
          Math.min(100, ((Number(item.optimalMin) - minVal) / span) * 100)
        );
        var optMaxPct = Math.max(
          0,
          Math.min(100, ((Number(item.optimalMax) - minVal) / span) * 100)
        );
        var optWidthPct = Math.max(4, optMaxPct - optMinPct);

        var isIcar = String(item.category || '').toLowerCase().indexOf('icar') !== -1;
        var sourceShort = isIcar ? 'ICAR SHC' : 'Prototype Threshold';
        var sourceCls = isIcar ? 'ew-source-icar' : 'ew-source-proto';
        var badgeCls = getBadgeClassForSeverity(item.severity, item.status);
        var markerCls =
          item.severity === 'optimal'
            ? 'ew-range-marker--optimal'
            : item.severity === 'low'
              ? 'ew-range-marker--low'
              : 'ew-range-marker--high';

        return (
          '<div class="ew-limit-item">' +
          '  <div class="ew-limit-top">' +
          '    <div>' +
          '      <div class="ew-limit-name">' + escapeHtml(item.name) + '</div>' +
          '      <span class="ew-source-tag ' + sourceCls + '">' + escapeHtml(sourceShort) + '</span>' +
          '    </div>' +
          '    <span class="ew-badge ' + escapeHtml(badgeCls) + '">' + escapeHtml(item.label || item.status) + '</span>' +
          '  </div>' +
          '  <div class="ew-limit-val-row">' +
          '    <span class="ew-limit-reading">' + escapeHtml(item.value) + ' ' + escapeHtml(item.unit) + '</span>' +
          '    <span class="ew-limit-safe-text">Safe: ' + escapeHtml(item.safeRangeText) + '</span>' +
          '  </div>' +
          '  <div class="ew-range-track" aria-hidden="true">' +
          '    <div class="ew-range-zone" style="left:' + optMinPct.toFixed(1) + '%;width:' + optWidthPct.toFixed(1) + '%;"></div>' +
          '    <div class="ew-range-marker ' + markerCls + '" style="left:' + pct.toFixed(1) + '%;"></div>' +
          '  </div>' +
          '  <div class="ew-limit-guidance">' + escapeHtml(item.guidance) + '</div>' +
          '</div>'
        );
      })
      .join('');
  }

  function renderRecommendations(inputs, recs) {
    var savingsBox = byId('chemical-savings-box');
    var fertBox = byId('fertilizer-plan');
    var produceBox = byId('suitable-produce-list');
    var actionsList = byId('recommended-actions-list');
    var cropBadge = byId('col3-crop-badge');

    var safeInputs = inputs || {};
    var safeRecs = recs || {};
    var fert = safeRecs.fertilizers || {};

    if (cropBadge) {
      cropBadge.textContent =
        (safeInputs.targetCrop || 'Crop') +
        ' · ' +
        (safeInputs.area || '') +
        ' ' +
        (safeInputs.areaUnit || 'acre');
    }

    if (savingsBox) {
      savingsBox.innerHTML =
        '<div class="ew-savings-headline">Chemical Saved: ' +
        escapeHtml(fert.chemicalSavedKg) +
        ' kg (' +
        escapeHtml(fert.reductionPercent) +
        '% Reduction)</div>' +
        '<div class="ew-savings-meta">Recommended NPK Products: <strong>' +
        escapeHtml(fert.recommendedChemicalKg) +
        ' kg</strong> vs Blanket Practice <strong>' +
        escapeHtml(fert.blanketChemicalKg) +
        ' kg</strong> for ' +
        escapeHtml(safeInputs.area) +
        ' ' +
        escapeHtml(safeInputs.areaUnit) +
        ' (' +
        escapeHtml(safeInputs.areaHectares) +
        ' ha).</div>';
    }

    if (fertBox) {
      var items = [
        {
          name: 'Urea (46% N)',
          qty: fert.ureaKg + ' kg',
          sub: fert.ureaBags45kg + ' bags (45 kg bag)'
        },
        {
          name: 'DAP (18-46-0)',
          qty: fert.dapKg + ' kg',
          sub: fert.dapBags50kg + ' bags (50 kg bag)'
        },
        {
          name: 'MOP (60% K2O)',
          qty: fert.mopKg + ' kg',
          sub: fert.mopBags50kg + ' bags (50 kg bag)'
        },
        {
          name: 'Nano-Urea (500 ml)',
          qty: fert.nanoUreaBottles + ' bottles',
          sub: 'Drone / foliar top-dress option'
        },
        {
          name: 'Agricultural Lime',
          qty: fert.limeKg + ' kg',
          sub: fert.limeKg > 0 ? 'Apply for acidic pH (< 6.5)' : 'Not needed (pH >= 6.5)'
        },
        {
          name: 'Gypsum Amendment',
          qty: fert.gypsumKg + ' kg',
          sub: fert.gypsumKg > 0 ? 'Apply for alkaline/saline remediation' : 'Not needed (pH <= 7.5 & EC <= 2.0)'
        },
        {
          name: 'Zinc Sulphate',
          qty: fert.zincSulphateKg + ' kg',
          sub: fert.zincSulphateKg > 0 ? 'Micronutrient correction' : 'Maintenance only'
        }
      ];

      fertBox.innerHTML = items
        .map(function (item) {
          return (
            '<div class="ew-fert-item">' +
            '  <div class="ew-fert-name">' + escapeHtml(item.name) + '</div>' +
            '  <div class="ew-fert-qty">' + escapeHtml(item.qty) + '</div>' +
            '  <div class="ew-fert-sub">' + escapeHtml(item.sub) + '</div>' +
            '</div>'
          );
        })
        .join('');
    }

    if (produceBox) {
      var produce = Array.isArray(safeRecs.suitableProduce) ? safeRecs.suitableProduce : [];
      produceBox.innerHTML = produce
        .map(function (p) {
          var badgeCls =
            p.score >= 80
              ? 'ew-badge-optimal'
              : p.score >= 60
                ? 'ew-badge-low'
                : 'ew-badge-high';
          return (
            '<div class="ew-produce-card">' +
            '  <div class="ew-produce-top">' +
            '    <span class="ew-produce-name">' +
            escapeHtml(p.crop) +
            ' <span style="font-weight:500;color:var(--text-muted);">(' +
            escapeHtml(p.hindiName) +
            ')</span></span>' +
            '    <span class="ew-badge ' + badgeCls + '">' + escapeHtml(p.score) + '/100 · ' + escapeHtml(p.suitability) + '</span>' +
            '  </div>' +
            '  <div class="ew-produce-meta">' +
            escapeHtml(p.season) +
            ' &middot; ' +
            escapeHtml(p.reason) +
            '</div>' +
            '</div>'
          );
        })
        .join('');
    }

    if (actionsList) {
      var actions = Array.isArray(safeRecs.actions) ? safeRecs.actions : [];
      actionsList.innerHTML = actions
        .map(function (act) {
          return '<li>' + escapeHtml(act) + '</li>';
        })
        .join('');
    }
  }

  function runAnalysis() {
    if (state.analyzeTimer) {
      global.clearTimeout(state.analyzeTimer);
      state.analyzeTimer = null;
    }
    var seq = ++state.analysisSeq;
    clearValidationErrors();
    var check = readAndValidatePayload();
    if (!check.valid) {
      showValidationErrors(check.errors, 'Please correct the highlighted soil parameter fields.');
      return Promise.resolve(null);
    }

    return global.ecowingsFetch('/api/soil/analyze', {
      method: 'POST',
      body: check.payload
    })
      .then(function (result) {
        if (seq !== state.analysisSeq) {
          return null;
        }
        state.lastAnalysis = result;
        renderSafeLimits(result.safeLimitsComparison);
        renderRecommendations(result.inputs, result.recommendations);
        return result;
      })
      .catch(function (err) {
        if (seq !== state.analysisSeq) {
          return null;
        }
        showValidationErrors(null, err.message || 'Unable to analyze soil parameters.');
        return null;
      });
  }

  function scheduleAnalysis() {
    state.analysisSeq += 1;
    if (state.analyzeTimer) {
      global.clearTimeout(state.analyzeTimer);
    }
    state.analyzeTimer = global.setTimeout(function () {
      state.analyzeTimer = null;
      runAnalysis();
    }, 240);
  }

  function fetchSensorReading() {
    var seq = ++state.sensorFetchSeq;
    var soilSelect = byId('soil-type');
    var preset = (soilSelect && soilSelect.value) || 'alluvial';
    var btn = byId('btn-read-sensor');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Reading Sensor...';
    }
    if (state.mode === 'sensor') {
      updateSourceBadges('loading', 'Fetching soil sensor telemetry...');
    }

    return global.ecowingsFetch(
      '/api/soil/sensor-reading?preset=' + encodeURIComponent(preset)
    )
      .then(function (data) {
        if (seq !== state.sensorFetchSeq || state.mode !== 'sensor') {
          return null;
        }
        state.sensorSource = data.source === 'remote' ? 'remote' : 'simulated';
        if (data.reading) {
          applyReadingToInputs(data.reading);
        }
        var noteText = data.sensorNote || '';
        if (data.reading && data.reading.capturedAt) {
          noteText += ' (Captured: ' + formatDate(data.reading.capturedAt) + ')';
        }
        updateSourceBadges(state.sensorSource, noteText);
        return runAnalysis();
      })
      .catch(function (err) {
        if (seq !== state.sensorFetchSeq || state.mode !== 'sensor') {
          return null;
        }
        state.sensorSource = 'simulated';
        updateSourceBadges('simulated', (err && err.message) || 'Sensor read fallback active.');
        return null;
      })
      .finally(function () {
        if (btn && (seq === state.sensorFetchSeq || state.mode === 'manual')) {
          btn.disabled = false;
          btn.textContent = 'Read / Simulate Sensor';
        }
      });
  }

  function handleSaveRecord() {
    clearValidationErrors();
    setSaveFeedback('', 'info');

    var check = readAndValidatePayload();
    if (!check.valid) {
      showValidationErrors(check.errors, 'Correct the highlighted fields before saving the record.');
      setSaveFeedback('Cannot save record until all soil parameters are valid.', 'error');
      return;
    }

    var saveBtn = byId('btn-save-record');
    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.textContent = 'Saving Record...';
    }

    global.ecowingsFetch('/api/soil/records', {
      method: 'POST',
      body: check.payload
    })
      .then(function (res) {
        if (res && res.record) {
          renderSafeLimits(res.record.safe_limits);
          renderRecommendations(
            {
              targetCrop: res.record.targetCrop,
              area: res.record.area,
              areaUnit: res.record.areaUnit,
              areaHectares: Number((res.record.areaAcres * 0.404686).toFixed(6))
            },
            res.record.recommendations
          );
        }
        var msg =
          'Saved soil health record ' +
          (res && res.recordId ? res.recordId : '') +
          ' to Soil Analytics DB.';
        setSaveFeedback(msg, 'success');
        if (global.EcoWings && typeof global.EcoWings.showToast === 'function') {
          global.EcoWings.showToast(msg, 'success');
        }
        if (state.isAdmin) {
          loadAdminSoilRecords();
        }
      })
      .catch(function (err) {
        setSaveFeedback(err.message || 'Failed to save soil record.', 'error');
      })
      .finally(function () {
        if (saveBtn) {
          saveBtn.disabled = false;
          saveBtn.textContent = 'Save Record to Soil Analytics DB';
        }
      });
  }

  function clearAdminDom() {
    state.adminLoaded = false;
    var kpis = byId('admin-soil-kpis');
    var tbody = byId('admin-soil-tbody');
    var empty = byId('admin-soil-empty');
    var errBox = byId('admin-soil-error');
    var countEl = byId('admin-soil-count');
    var topBadge = byId('admin-soil-top-crops-badge');
    if (kpis) {
      kpis.innerHTML = '';
    }
    if (tbody) {
      tbody.innerHTML = '';
    }
    if (empty) {
      empty.hidden = true;
    }
    if (errBox) {
      errBox.textContent = '';
      errBox.hidden = true;
    }
    if (countEl) {
      countEl.textContent = '0 records';
    }
    if (topBadge) {
      topBadge.textContent = 'Top Crops';
    }
  }

  function renderAdminAnalytics(data) {
    var kpis = byId('admin-soil-kpis');
    var tbody = byId('admin-soil-tbody');
    var empty = byId('admin-soil-empty');
    var countEl = byId('admin-soil-count');
    var topBadge = byId('admin-soil-top-crops-badge');

    var summary = (data && data.summary) || {};
    var sortVal = (byId('admin-filter-sort') && byId('admin-filter-sort').value) || 'newest';
    var records = (data && Array.isArray(data.records) && data.records.slice()) || [];
    if (sortVal === 'saved_desc') {
      records.sort(function (a, b) {
        return (Number(b.chemicalSavedKg) || 0) - (Number(a.chemicalSavedKg) || 0);
      });
    } else if (sortVal === 'ph_asc') {
      records.sort(function (a, b) {
        return (Number(a.ph) || 0) - (Number(b.ph) || 0);
      });
    }

    var topCropText = 'None yet';
    if (Array.isArray(summary.topCrops) && summary.topCrops.length > 0) {
      topCropText = summary.topCrops
        .slice(0, 2)
        .map(function (c) {
          return c.crop + ' (' + c.count + ')';
        })
        .join(', ');
    }
    if (topBadge) {
      topBadge.textContent = 'Top: ' + topCropText;
    }

    if (kpis) {
      var cards = [
        { label: 'Total Soil Records', value: summary.totalRecords || 0 },
        { label: 'Avg Nitrogen (kg/ha)', value: summary.avgNitrogen || 0 },
        { label: 'Avg Phosphorus (kg/ha)', value: summary.avgPhosphorus || 0 },
        { label: 'Avg Potassium (kg/ha)', value: summary.avgPotassium || 0 },
        { label: 'Total Chemical Saved', value: (summary.totalChemicalSavedKg || 0) + ' kg' }
      ];
      kpis.innerHTML = cards
        .map(function (c) {
          return (
            '<div class="ew-stat-card">' +
            '  <div class="ew-stat-label">' + escapeHtml(c.label) + '</div>' +
            '  <div class="ew-stat-value">' + escapeHtml(c.value) + '</div>' +
            '</div>'
          );
        })
        .join('');
    }

    if (countEl) {
      countEl.textContent = records.length + ' record' + (records.length === 1 ? '' : 's');
    }

    if (!tbody) {
      return;
    }

    if (records.length === 0) {
      tbody.innerHTML = '';
      if (empty) {
        empty.hidden = false;
        if (global.EcoWings && typeof global.EcoWings.renderEmptyState === 'function') {
          global.EcoWings.renderEmptyState(empty, {
            icon: '🌱',
            title: 'No soil health records found',
            message: 'Save a soil analysis from the 3-column dashboard or reset your admin filters.',
            actionLabel: 'Reset Analytics Filters',
            onAction: function () {
              var resetBtn = byId('btn-admin-reset-soil');
              if (resetBtn) resetBtn.click();
            }
          });
        }
      }
      return;
    }

    if (empty) {
      empty.hidden = true;
    }

    tbody.innerHTML = records
      .map(function (rec) {
        return (
          '<tr>' +
          '  <td>' +
          '    <div class="ew-mono" style="font-weight:700;color:var(--green-900);">' + escapeHtml(rec.id) + '</div>' +
          '    <div style="font-size:0.8rem;color:var(--text-muted);">' + escapeHtml(formatDate(rec.createdAt)) + '</div>' +
          '  </td>' +
          '  <td>' +
          '    <div style="font-weight:700;">' + escapeHtml(rec.farmerName || 'Field Plot Entry') + '</div>' +
          '    <div style="font-size:0.83rem;color:var(--text-secondary);">' + escapeHtml(rec.location || 'Location not specified') + '</div>' +
          '  </td>' +
          '  <td>' +
          '    <div style="font-weight:600;">' + escapeHtml(rec.soilType) + '</div>' +
          '    <div style="font-size:0.83rem;color:var(--text-secondary);">' +
          escapeHtml(rec.area) +
          ' ' +
          escapeHtml(rec.areaUnit) +
          ' &middot; ' +
          escapeHtml(rec.mode) +
          ' (' +
          escapeHtml(rec.sensorSource) +
          ')</div>' +
          '  </td>' +
          '  <td><span class="ew-badge ew-badge-optimal">' + escapeHtml(rec.targetCrop) + '</span></td>' +
          '  <td>' +
          '    <div class="ew-mono" style="font-size:0.83rem;">N:' +
          escapeHtml(rec.nitrogen) +
          ' P:' +
          escapeHtml(rec.phosphorus) +
          ' K:' +
          escapeHtml(rec.potassium) +
          '</div>' +
          '    <div style="font-size:0.82rem;color:var(--text-secondary);">pH ' +
          escapeHtml(rec.ph) +
          ' &middot; EC ' +
          escapeHtml(rec.ec) +
          ' dS/m &middot; Moist ' +
          escapeHtml(rec.moisture) +
          '%</div>' +
          '  </td>' +
          '  <td>' +
          '    <div style="font-weight:700;color:var(--green-900);">' + escapeHtml(rec.chemicalSavedKg) + ' kg</div>' +
          '    <div style="font-size:0.8rem;color:var(--text-muted);">' + escapeHtml(rec.reductionPercent) + '% reduction</div>' +
          '  </td>' +
          '</tr>'
        );
      })
      .join('');
  }

  function loadAdminSoilRecords() {
    if (!state.isAdmin) {
      clearAdminDom();
      return Promise.resolve();
    }

    var params = new URLSearchParams();
    var cropVal = (byId('admin-filter-crop') && byId('admin-filter-crop').value) || '';
    var soilVal = (byId('admin-filter-soil') && byId('admin-filter-soil').value) || '';
    var modeVal = (byId('admin-filter-mode') && byId('admin-filter-mode').value) || '';
    var qVal = ((byId('admin-filter-search') && byId('admin-filter-search').value) || '').trim();

    if (cropVal) {
      params.set('crop', cropVal);
    }
    if (soilVal) {
      params.set('soilType', soilVal);
    }
    if (modeVal) {
      params.set('mode', modeVal);
    }
    if (qVal) {
      params.set('q', qVal);
    }

    var qs = params.toString();
    var url = '/api/admin/soil-records' + (qs ? '?' + qs : '');
    var errBox = byId('admin-soil-error');
    var errRetryBox = byId('admin-soil-error-box');
    var tbody = byId('admin-soil-tbody');
    if (errBox) {
      errBox.hidden = true;
    }
    if (errRetryBox) {
      errRetryBox.hidden = true;
      errRetryBox.innerHTML = '';
    }
    if (tbody && global.EcoWings && typeof global.EcoWings.renderSkeletonRows === 'function') {
      global.EcoWings.renderSkeletonRows(tbody, 4, 6);
    }

    return global.ecowingsFetch(url)
      .then(function (data) {
        if (!state.isAdmin) {
          clearAdminDom();
          return;
        }
        state.adminLoaded = true;
        state.lastAdminData = data;
        if (global.EcoWings && typeof global.EcoWings.preserveScrollDuring === 'function') {
          global.EcoWings.preserveScrollDuring(function () {
            renderAdminAnalytics(data);
          });
        } else {
          renderAdminAnalytics(data);
        }
      })
      .catch(function (err) {
        if (err && (err.status === 401 || err.status === 403)) {
          state.isAdmin = false;
          syncAdminGate(null);
          return;
        }
        if (errBox) {
          errBox.textContent = err.message || 'Failed to load Admin Soil Analytics.';
          errBox.hidden = false;
        }
        if (errRetryBox && global.EcoWings && typeof global.EcoWings.renderErrorState === 'function') {
          errRetryBox.hidden = false;
          global.EcoWings.renderErrorState(errRetryBox, {
            title: 'Could not load Soil Analytics',
            message: err.message || 'Network error while fetching saved soil records.',
            onRetry: loadAdminSoilRecords
          });
        }
      });
  }

  function syncAdminGate(user) {
    var isAdmin = Boolean(user && user.role === 'admin');
    state.isAdmin = isAdmin;

    var restricted = byId('admin-soil-restricted');
    var authorized = byId('admin-soil-authorized');

    if (!isAdmin) {
      clearAdminDom();
      if (authorized) {
        authorized.hidden = true;
      }
      if (restricted) {
        restricted.hidden = false;
      }
      return;
    }

    if (restricted) {
      restricted.hidden = true;
    }
    if (authorized) {
      authorized.hidden = false;
    }
    if (state.activeTab === 'admin' || !state.adminLoaded) {
      loadAdminSoilRecords();
    }
  }

  function switchTab(tabName) {
    var isAdminTab = tabName === 'admin';
    state.activeTab = isAdminTab ? 'admin' : 'dashboard';

    var btnDash = byId('tab-btn-dashboard');
    var btnAdmin = byId('tab-btn-admin-analytics');
    var panelDash = byId('tab-panel-dashboard');
    var panelAdmin = byId('tab-panel-admin-analytics');

    if (btnDash) {
      btnDash.classList.toggle('active', !isAdminTab);
      btnDash.setAttribute('aria-selected', !isAdminTab ? 'true' : 'false');
    }
    if (btnAdmin) {
      btnAdmin.classList.toggle('active', isAdminTab);
      btnAdmin.setAttribute('aria-selected', isAdminTab ? 'true' : 'false');
    }
    if (panelDash) {
      panelDash.hidden = isAdminTab;
    }
    if (panelAdmin) {
      panelAdmin.hidden = !isAdminTab;
    }

    if (isAdminTab && state.isAdmin) {
      loadAdminSoilRecords();
    }
  }

  function populateMetadataSelects(metadata) {
    var soilSelect = byId('soil-type');
    var cropSelect = byId('target-crop');
    var adminSoilFilter = byId('admin-filter-soil');
    var adminCropFilter = byId('admin-filter-crop');

    var soils = (metadata && Array.isArray(metadata.soilTypes) && metadata.soilTypes) || [];
    var crops = (metadata && Array.isArray(metadata.crops) && metadata.crops) || [];

    if (soilSelect) {
      soilSelect.innerHTML = soils
        .map(function (s) {
          return (
            '<option value="' +
            escapeHtml(s.name) +
            '">' +
            escapeHtml(s.name) +
            ' (' +
            escapeHtml(s.hindiName) +
            ')</option>'
          );
        })
        .join('');
    }

    if (cropSelect) {
      cropSelect.innerHTML = crops
        .map(function (c) {
          return (
            '<option value="' +
            escapeHtml(c.name) +
            '">' +
            escapeHtml(c.name) +
            ' (' +
            escapeHtml(c.hindiName) +
            ')</option>'
          );
        })
        .join('');
    }

    if (adminSoilFilter) {
      adminSoilFilter.innerHTML =
        '<option value="">All Soil Types</option>' +
        soils
          .map(function (s) {
            return '<option value="' + escapeHtml(s.name) + '">' + escapeHtml(s.name) + '</option>';
          })
          .join('');
    }

    if (adminCropFilter) {
      adminCropFilter.innerHTML =
        '<option value="">All Crops</option>' +
        crops
          .map(function (c) {
            return '<option value="' + escapeHtml(c.name) + '">' + escapeHtml(c.name) + '</option>';
          })
          .join('');
    }
  }

  function bindEvents() {
    var tabDash = byId('tab-btn-dashboard');
    var tabAdmin = byId('tab-btn-admin-analytics');
    if (tabDash) {
      tabDash.addEventListener('click', function () {
        switchTab('dashboard');
      });
    }
    if (tabAdmin) {
      tabAdmin.addEventListener('click', function () {
        switchTab('admin');
      });
    }

    var modeSensorBtn = byId('btn-mode-sensor');
    var modeManualBtn = byId('btn-mode-manual');
    var readSensorBtn = byId('btn-read-sensor');
    if (modeSensorBtn) {
      modeSensorBtn.addEventListener('click', function () {
        setMode('sensor', { fetchOnSensor: true });
      });
    }
    if (modeManualBtn) {
      modeManualBtn.addEventListener('click', function () {
        setMode('manual');
      });
    }
    if (readSensorBtn) {
      readSensorBtn.addEventListener('click', function () {
        setMode('sensor', { fetchOnSensor: true });
      });
    }

    var soilSelect = byId('soil-type');
    if (soilSelect) {
      soilSelect.addEventListener('change', function () {
        if (state.mode === 'manual') {
          applySoilTypeDefaults(soilSelect.value);
          runAnalysis();
        } else {
          fetchSensorReading();
        }
      });
    }

    var form = byId('soil-input-form');
    if (form) {
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        runAnalysis();
      });

      var plotFieldIds = [
        'land-area',
        'area-unit',
        'target-crop'
      ];
      plotFieldIds.forEach(function (fid) {
        var el = byId(fid);
        if (el) {
          el.addEventListener('input', scheduleAnalysis);
          el.addEventListener('change', scheduleAnalysis);
        }
      });

      var sensorParamIds = [
        'param-nitrogen',
        'param-phosphorus',
        'param-potassium',
        'param-ph',
        'param-ec',
        'param-moisture',
        'param-humidity',
        'param-temperature'
      ];

      function saveSoilDraft() {
        if (!global.EcoWings || !global.EcoWings.drafts || state.mode !== 'manual') {
          return;
        }
        var data = {};
        Object.keys(PARAM_INPUT_IDS).forEach(function (k) {
          var el = byId(PARAM_INPUT_IDS[k]);
          if (el) data[k] = el.value;
        });
        global.EcoWings.drafts.save('soil_manual', data);
      }

      sensorParamIds.forEach(function (fid) {
        var el = byId(fid);
        if (el) {
          var onParamEdit = function () {
            if (state.mode === 'sensor') {
              setMode('manual', { manualOverride: true });
            }
            saveSoilDraft();
            scheduleAnalysis();
          };
          el.addEventListener('input', onParamEdit);
          el.addEventListener('change', onParamEdit);
        }
      });
    }

    var resetSoilBtn = byId('btn-reset-soil-params');
    if (resetSoilBtn) {
      resetSoilBtn.addEventListener('click', function () {
        var snapshot = {};
        Object.keys(PARAM_INPUT_IDS).forEach(function (k) {
          var el = byId(PARAM_INPUT_IDS[k]);
          if (el) snapshot[k] = el.value;
        });
        if (global.EcoWings && global.EcoWings.drafts) {
          global.EcoWings.drafts.clear('soil_manual');
        }
        var bar = byId('soil-draft-bar');
        if (bar) bar.hidden = true;
        setMode('sensor');
        fetchSensorReading();
        if (global.EcoWings && typeof global.EcoWings.showToast === 'function') {
          global.EcoWings.showToast('Reset to live/simulated sensor readings', {
            type: 'info',
            undoLabel: 'Undo',
            onUndo: function () {
              setMode('manual', { manualOverride: true });
              Object.keys(snapshot).forEach(function (k) {
                var el = byId(PARAM_INPUT_IDS[k]);
                if (el) el.value = snapshot[k];
              });
              runAnalysis();
            }
          });
        }
      });
    }

    var saveBtn = byId('btn-save-record');
    if (saveBtn) {
      saveBtn.addEventListener('click', handleSaveRecord);
    }

    var adminAuthBtn = byId('btn-admin-open-auth');
    if (adminAuthBtn) {
      adminAuthBtn.addEventListener('click', function () {
        if (global.EcoWings && typeof global.EcoWings.openAuthModal === 'function') {
          global.EcoWings.openAuthModal();
        }
      });
    }

    var adminRefreshBtn = byId('btn-admin-refresh-soil');
    var adminResetBtn = byId('btn-admin-reset-soil');
    if (byId('admin-filter-crop')) { byId('admin-filter-crop').addEventListener('change', loadAdminSoilRecords); }
    if (byId('admin-filter-soil')) { byId('admin-filter-soil').addEventListener('change', loadAdminSoilRecords); }
    if (byId('admin-filter-mode')) { byId('admin-filter-mode').addEventListener('change', loadAdminSoilRecords); }
    if (byId('admin-filter-sort')) {
      byId('admin-filter-sort').addEventListener('change', function () {
        if (state.lastAdminData) {
          renderAdminAnalytics(state.lastAdminData);
        }
      });
    }
    var adminSearchInput = byId('admin-filter-search');
    if (adminSearchInput) {
      adminSearchInput.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') {
          event.preventDefault();
          loadAdminSoilRecords();
        }
      });
    }
    if (adminRefreshBtn) {
      adminRefreshBtn.addEventListener('click', loadAdminSoilRecords);
    }
    if (adminResetBtn) {
      adminResetBtn.addEventListener('click', function () {
        if (byId('admin-filter-crop')) {
          byId('admin-filter-crop').value = '';
        }
        if (byId('admin-filter-soil')) {
          byId('admin-filter-soil').value = '';
        }
        if (byId('admin-filter-mode')) {
          byId('admin-filter-mode').value = '';
        }
        if (byId('admin-filter-search')) {
          byId('admin-filter-search').value = '';
        }
        loadAdminSoilRecords();
      });
    }
  }

  function initImpactEstimator() {
    var slider = byId('impact-acres-slider');
    var cropSel = byId('impact-crop-select');
    var applyBtn = byId('btn-apply-impact');
    if (!slider || !cropSel) {
      return;
    }

    var CROP_FACTORS = {
      Wheat: { fert: 18, hrs: 2.8, water: 82, price: 22 },
      Rice: { fert: 22, hrs: 3.1, water: 84, price: 21 },
      Cotton: { fert: 20, hrs: 3.4, water: 80, price: 24 },
      Sugarcane: { fert: 26, hrs: 3.8, water: 78, price: 23 },
      Maize: { fert: 17, hrs: 2.7, water: 81, price: 21 },
      Potato: { fert: 24, hrs: 3.2, water: 79, price: 23 },
      Mustard: { fert: 15, hrs: 2.5, water: 83, price: 22 },
      Soybean: { fert: 14, hrs: 2.6, water: 82, price: 21 },
      Tomato: { fert: 21, hrs: 3.0, water: 80, price: 24 },
      Chickpea: { fert: 12, hrs: 2.4, water: 85, price: 22 }
    };

    function renderImpact() {
      var acres = Number(slider.value) || 1;
      var f = CROP_FACTORS[cropSel.value] || CROP_FACTORS.Wheat;
      var fertKg = Math.round(acres * f.fert);
      var hrs = (acres * f.hrs).toFixed(1);
      var costInr = Math.round(fertKg * f.price).toLocaleString('en-IN');

      if (byId('impact-acres-readout')) {
        byId('impact-acres-readout').textContent = acres + (acres === 1 ? ' acre' : ' acres');
      }
      if (byId('impact-fert-val')) byId('impact-fert-val').textContent = fertKg.toLocaleString('en-IN') + ' kg';
      if (byId('impact-time-val')) byId('impact-time-val').textContent = hrs + ' hrs';
      if (byId('impact-water-val')) byId('impact-water-val').textContent = f.water + '%';
      if (byId('impact-cost-val')) byId('impact-cost-val').textContent = '\u20B9' + costInr;

      if (byId('impact-fert-bar')) byId('impact-fert-bar').style.width = Math.min(100, Math.round((fertKg / 1300) * 100)) + '%';
      if (byId('impact-time-bar')) byId('impact-time-bar').style.width = Math.min(100, Math.round((Number(hrs) / 190) * 100)) + '%';
      if (byId('impact-water-bar')) byId('impact-water-bar').style.width = f.water + '%';
      if (byId('impact-cost-bar')) byId('impact-cost-bar').style.width = Math.min(100, Math.round((fertKg * f.price / 30000) * 100)) + '%';
    }

    slider.addEventListener('input', renderImpact);
    cropSel.addEventListener('change', renderImpact);

    if (applyBtn) {
      applyBtn.addEventListener('click', function () {
        var areaInput = byId('input-area');
        var unitSelect = byId('input-unit');
        var cropInput = byId('input-crop');
        if (areaInput) areaInput.value = slider.value;
        if (unitSelect) unitSelect.value = 'acre';
        if (cropInput) cropInput.value = cropSel.value;
        runAnalysis();
        var col1 = byId('soil-col-input');
        if (col1 && typeof col1.scrollIntoView === 'function') {
          col1.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
        if (global.EcoWings && typeof global.EcoWings.showToast === 'function') {
          global.EcoWings.showToast('Applied ' + slider.value + ' acres (' + cropSel.value + ') to Soil Dashboard.', 'success');
        }
      });
    }

    renderImpact();
  }

  function initSoilDashboard() {
    bindEvents();
    initImpactEstimator();

    var readyPromise =
      global.EcoWings && global.EcoWings.ready
        ? global.EcoWings.ready
        : Promise.resolve(null);

    readyPromise.then(function () {
      if (global.EcoWings && typeof global.EcoWings.onAuthChange === 'function') {
        global.EcoWings.onAuthChange(syncAdminGate, { immediate: true });
      }
    });

    var limitsList = byId('safe-limits-list');
    if (limitsList && global.EcoWings && typeof global.EcoWings.renderSkeletonCards === 'function') {
      global.EcoWings.renderSkeletonCards(limitsList, 3);
    }

    function loadSoilMetadata() {
      global.ecowingsFetch('/api/soil/metadata')
        .then(function (metadata) {
          state.metadata = metadata;
          populateMetadataSelects(metadata);
          return fetchSensorReading();
        })
        .catch(function (err) {
          showValidationErrors(null, err.message || 'Unable to load soil dashboard metadata.');
          if (limitsList && global.EcoWings && typeof global.EcoWings.renderErrorState === 'function') {
            global.EcoWings.renderErrorState(limitsList, {
              title: 'Could not load ICAR soil metadata',
              message: (err && err.message) || 'Network error while initializing soil dashboard.',
              onRetry: loadSoilMetadata
            });
          }
        });
    }

    loadSoilMetadata();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initSoilDashboard);
  } else {
    initSoilDashboard();
  }
})(window);
