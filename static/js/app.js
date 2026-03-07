'use strict';

// ===== State =====
const state = {
  country: null,
  layers: [],
  activeLayer: null,
  map: null,
  layerData: {},
  overlays: {},         // { key: L.imageOverlay }
  popupGroups: {},      // { key: L.layerGroup of invisible click markers }
  boundaryLayer: null,
  landPriceOverlay: null,
  landPriceGroup: null,
  landPriceVisible: false,
  landPriceData: null,
  selectedQuadrant: null,
};

// ===== Flags =====
function countryFlag(code) {
  if (!code || code.length !== 2) return '';
  return code.toUpperCase().replace(/./g, c => String.fromCodePoint(c.charCodeAt(0) + 127397));
}

// ===== Color scales (must match Python) =====
const COLOR_SCALES = {
  thermal:    [[0,'#2166ac'],[0.25,'#4393c3'],[0.50,'#fddbc7'],[0.75,'#d6604d'],[1,'#b2182b']],
  vegetation: [[0,'#d73027'],[0.35,'#fc8d59'],[0.50,'#ffffbf'],[0.70,'#91cf60'],[1,'#1a9850']],
  earth:      [[0,'#8c510a'],[0.25,'#bf812d'],[0.50,'#f6e8c3'],[0.75,'#80cdc1'],[1,'#01665e']],
  price:      [[0,'#ffffdc'],[0.33,'#ffc832'],[0.67,'#c87814'],[1,'#783205']],
};

function legendCss(scaleName) {
  const stops = COLOR_SCALES[scaleName] || COLOR_SCALES.thermal;
  const parts = stops.map(([pos, col]) => `${col} ${Math.round(pos * 100)}%`).join(', ');
  return `linear-gradient(to right, ${parts})`;
}

// ===== API =====
async function apiGet(url) {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}

// ===== Date helpers =====
function offsetDate(days) {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d;
}
function offsetMonths(months) {
  const d = new Date();
  d.setDate(1); // avoid month-end overflow (e.g. Jan 31 + 1 month)
  d.setMonth(d.getMonth() + months);
  return d;
}
function formatDate(d) {
  if (d.toDateString() === new Date().toDateString()) return 'Today';
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
function dateToISO(d) {
  return d.toISOString().slice(0, 10);
}

// ===== Parameter explanatory notes (for toggleable info boxes) =====
const PARAM_NOTES = {
  'NDVI': 'NDVI = (NIR − Red) / (NIR + Red), using Sentinel-2 bands B08 and B04. Ranges from −1 to +1. Dense healthy vegetation: >0.6 · Sparse vegetation: 0.2–0.6 · Bare soil: ~0.1 · Water: negative.',
  'Air Quality': 'European AQI aggregates PM2.5, PM10, NO2, O3 and SO2 into a 0–100+ index. 0–20: Good · 20–40: Fair · 40–60: Moderate · 60–80: Poor · 80+: Very Poor. Source: Copernicus CAMS.',
  'Emissions': 'NO2 and CO concentrations (μg/m³) from Copernicus CAMS. Elevated NO2 indicates road traffic or industrial activity. Elevated CO indicates biomass burning or incomplete combustion.',
  'Org. Carbon': 'Soil Organic Carbon (SOC) measures decomposed organic matter in g/kg. Values >20 g/kg are highly fertile. Sourced from ISRIC SoilGrids 250 m model, trained on 230,000+ real soil profiles.',
  'PM2.5': 'Fine particulate matter ≤2.5 μm (μg/m³) from Copernicus CAMS. Values below 10 μg/m³ are good. WHO annual guideline is 5 μg/m³. High PM2.5 reduces crop yields and soil biota health.',
  'Moisture Proxy': 'Water balance = precipitation − reference evapotranspiration (ET₀), normalised 0–1. Above 0.5 means moisture surplus (good for crops). Below 0.5 means drought stress.',
};

function findParamNote(paramKey) {
  const entry = Object.entries(PARAM_NOTES).find(([k]) => paramKey.includes(k));
  return entry ? entry[1] : null;
}

// ===== Grid helpers =====
function computeHalfCellSizes(points) {
  function medianGap(sorted) {
    if (sorted.length < 2) return 1.0;
    const gaps = sorted.slice(1).map((v, i) => v - sorted[i]).filter(g => g > 0);
    if (!gaps.length) return 1.0;
    gaps.sort((a, b) => a - b);
    return gaps[Math.floor(gaps.length / 2)];
  }
  const lats = [...new Set(points.map(p => p.lat))].sort((a, b) => a - b);
  const lons = [...new Set(points.map(p => p.lon))].sort((a, b) => a - b);
  return { dlat: medianGap(lats) / 2, dlon: medianGap(lons) / 2 };
}

// ===== Screen transitions =====
function showScreen(id) {
  document.querySelectorAll('.screen').forEach(s => {
    s.classList.remove('active');
    s.classList.add('hidden');
  });
  const el = document.getElementById(id);
  el.classList.remove('hidden');
  requestAnimationFrame(() => el.classList.add('active'));
}

// ===== Screen 1 =====
let allCountries = [];
let filteredCountries = [];
let dropdownHighlight = -1;

async function initScreen1() {
  const input    = document.getElementById('country-input');
  const dropdown = document.getElementById('country-dropdown');
  const btnClear = document.getElementById('btn-clear');
  const btnGo    = document.getElementById('btn-to-screen2');

  allCountries = await apiGet('/api/countries');

  function renderDropdown(list) {
    dropdown.innerHTML = '';
    if (!list.length) { dropdown.classList.add('hidden'); return; }
    list.forEach((c, i) => {
      const div = document.createElement('div');
      div.className = 'dropdown-item';
      div.dataset.index = i;
      div.innerHTML = `<span class="flag">${countryFlag(c.code)}</span> ${c.name}`;
      div.addEventListener('mousedown', e => { e.preventDefault(); selectCountry(c); });
      dropdown.appendChild(div);
    });
    dropdownHighlight = -1;
    dropdown.classList.remove('hidden');
  }

  function selectCountry(c) {
    state.country = c;
    input.value = c.name;
    dropdown.classList.add('hidden');
    btnClear.classList.remove('hidden');
    btnGo.disabled = false;
  }

  input.addEventListener('input', () => {
    const q = input.value.trim().toLowerCase();
    btnClear.classList.toggle('hidden', !q);
    btnGo.disabled = true;
    state.country = null;
    if (!q) { dropdown.classList.add('hidden'); return; }
    filteredCountries = allCountries.filter(c => c.name.toLowerCase().includes(q));
    renderDropdown(filteredCountries);
  });

  input.addEventListener('keydown', e => {
    const items = dropdown.querySelectorAll('.dropdown-item');
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      dropdownHighlight = Math.min(dropdownHighlight + 1, items.length - 1);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      dropdownHighlight = Math.max(dropdownHighlight - 1, 0);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (dropdownHighlight >= 0 && filteredCountries[dropdownHighlight]) {
        selectCountry(filteredCountries[dropdownHighlight]);
      } else if (state.country) {
        btnGo.click();
      }
      return;
    } else if (e.key === 'Escape') {
      dropdown.classList.add('hidden'); return;
    }
    items.forEach((el, i) => el.classList.toggle('highlighted', i === dropdownHighlight));
    if (items[dropdownHighlight]) items[dropdownHighlight].scrollIntoView({ block: 'nearest' });
  });

  input.addEventListener('blur', () => setTimeout(() => dropdown.classList.add('hidden'), 150));

  btnClear.addEventListener('click', () => {
    input.value = '';
    btnClear.classList.add('hidden');
    btnGo.disabled = true;
    state.country = null;
    dropdown.classList.add('hidden');
    input.focus();
  });

  btnGo.addEventListener('click', () => {
    if (!state.country) return;
    document.getElementById('s2-country-name').textContent = state.country.name;
    showScreen('screen-2');
  });

  document.getElementById('btn-about').addEventListener('click', () => window.open('/about', '_blank'));
}

// ===== Screen 4 (About) =====
function initScreen4() {
  document.getElementById('btn-back-about').addEventListener('click', () => showScreen('screen-1'));
}

// ===== Screen 2 =====
function initScreen2() {
  const btnGo     = document.getElementById('btn-to-screen3');
  const checkboxes = document.querySelectorAll('.layer-cb');

  checkboxes.forEach(cb => cb.addEventListener('change', () => {
    btnGo.disabled = ![...checkboxes].some(c => c.checked);
  }));

  document.getElementById('btn-back-1').addEventListener('click', () => showScreen('screen-1'));

  btnGo.addEventListener('click', () => {
    state.layers      = [...document.querySelectorAll('.layer-cb:checked')].map(cb => cb.value);
    state.activeLayer = state.layers[0];
    state.layerData   = {};
    state.overlays    = {};
    state.popupGroups = {};
    document.getElementById('s3-country-name').textContent = state.country.name;
    showScreen('screen-3');
    initMap();
  });
}

// ===== Screen 3 =====
const LAYER_META = {
  atmospheric:   { label: 'Atmospheric State',   dotColor: '#00b4d8' },
  environmental: { label: 'Environmental Health', dotColor: '#2ed573' },
  soil:          { label: 'Soil Quality',         dotColor: '#bf9464' },
};

function initMap() {
  if (state.map) { state.map.remove(); state.map = null; }

  // Reset land price state
  state.landPriceOverlay = null;
  state.landPriceGroup   = null;
  state.landPriceVisible = false;
  state.landPriceData    = null;

  state.map = L.map('map', { zoomControl: true });

  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '© OpenStreetMap contributors',
    maxZoom: 18,
  }).addTo(state.map);

  buildSidebar();
  loadBoundaryAndData();
}

function buildSidebar() {
  const list = document.getElementById('active-layers');
  list.innerHTML = '';
  state.layers.forEach(key => {
    const meta = LAYER_META[key];
    const btn  = document.createElement('button');
    btn.className  = 'layer-btn' + (key === state.activeLayer ? ' active' : '');
    btn.dataset.layer = key;
    btn.innerHTML = `<span class="dot" style="background:${meta.dotColor}"></span>${meta.label}`;
    btn.addEventListener('click', () => switchLayer(key));
    list.appendChild(btn);
  });

  // Reset land price button state
  const lpBtn = document.getElementById('land-price-toggle');
  lpBtn.classList.remove('active');
  lpBtn.onclick = () => {
    const slider = document.getElementById('timeline-slider');
    const months = parseInt(slider.value, 10);
    const year   = offsetMonths(months).getFullYear();
    toggleLandPrice(year);
  };

  // Reset quadrant panel
  document.getElementById('quadrant-section').classList.add('hidden');
}

function setLoading(msg) {
  const bar = document.getElementById('loading-bar');
  document.getElementById('loading-text').textContent = msg || '';
  bar.classList.toggle('hidden', !msg);
}

async function loadBoundaryAndData() {
  setLoading('Loading boundary…');
  try {
    const geojson = await apiGet(`/api/boundary/${state.country.code}`);
    state.boundaryLayer = L.geoJSON(geojson, {
      style: { color: '#00b4d8', weight: 1.5, fillOpacity: 0, dashArray: '5 5' },
    }).addTo(state.map);
    state.map.fitBounds(state.boundaryLayer.getBounds(), { padding: [20, 20] });
  } catch (e) {
    console.error('Boundary error', e);
  }

  for (const layer of state.layers) {
    await loadLayerData(layer, null);
  }
  setLoading('');
  switchLayer(state.activeLayer);
}

async function loadLayerData(key, dateStr) {
  const url = `/api/heatmap/${state.country.code}/${key}` + (dateStr ? `?date=${dateStr}` : '');
  setLoading(`Loading ${LAYER_META[key].label}…`);
  try {
    const resp = await fetch(url);
    const data = await resp.json();

    if (data.error === 'ml_not_trained') {
      setLoading('');
      showMlNotice(data.message);
      return;
    }

    state.layerData[key] = data;
    renderLayer(key, data);
    if (key === state.activeLayer) updateSidebarInfo(key, data);
  } catch (e) {
    console.error(`Layer ${key} error`, e);
    setLoading('');
  }
}

function showMlNotice(msg) {
  // Replace the loading bar with a one-time warning in the header
  const bar = document.getElementById('loading-bar');
  bar.classList.remove('hidden');
  document.getElementById('loading-text').textContent =
    'ML models not trained — run: python train.py';
  // Auto-hide after 6 seconds
  setTimeout(() => bar.classList.add('hidden'), 6000);
}

function renderLayer(key, data) {
  // Remove old overlay + popup group
  if (state.overlays[key])    { state.map.removeLayer(state.overlays[key]); }
  if (state.popupGroups[key]) { state.map.removeLayer(state.popupGroups[key]); }

  // 1) Image overlay (the actual heatmap)
  const overlay = L.imageOverlay(data.image, data.bounds, { opacity: 0.82, interactive: false });
  state.overlays[key] = overlay;

  // 2) Visible grid quadrant rectangles — click updates sidebar quadrant panel
  const { dlat, dlon } = computeHalfCellSizes(data.points);
  const popupGrp = L.layerGroup();
  data.points.forEach(pt => {
    const rect = L.rectangle(
      [[pt.lat - dlat, pt.lon - dlon], [pt.lat + dlat, pt.lon + dlon]],
      { color: 'rgba(255,255,255,0.25)', weight: 0.5, fillColor: '#ffffff', fillOpacity: 0.001, interactive: true }
    );
    rect.on('click', () => {
      if (key === state.activeLayer) updateQuadrantInfo(key, pt);
    });
    rect.on('mouseover', function () { this.setStyle({ fillOpacity: 0.12 }); });
    rect.on('mouseout',  function () { this.setStyle({ fillOpacity: 0.001 }); });
    popupGrp.addLayer(rect);
  });
  state.popupGroups[key] = popupGrp;
}

function updateQuadrantInfo(key, pt) {
  state.selectedQuadrant = { lat: pt.lat, lon: pt.lon };
  const section = document.getElementById('quadrant-section');
  section.classList.remove('hidden');

  const score = Math.max(1, Math.min(10, Math.round(pt.value * 9) + 1));
  document.getElementById('quadrant-score-num').textContent = score;

  // Colour the score circle based on value (red 1-3, amber 4-6, green 7-10)
  const circle = document.getElementById('quadrant-score-circle');
  circle.className = 'quadrant-score-circle ' +
    (score >= 7 ? 'score-good' : score >= 4 ? 'score-mid' : 'score-bad');

  const labels = {
    atmospheric:   'Atmospheric score',
    environmental: 'Environmental score',
    soil:          'Soil quality score',
  };
  document.getElementById('quadrant-score-label').textContent = labels[key] || 'Score';

  const paramsEl = document.getElementById('quadrant-params');
  paramsEl.innerHTML = '';
  if (pt.raw) {
    const entries = Object.entries(pt.raw);
    function buildParamBlock(k, v) {
      const note = findParamNote(k);
      const noteHtml = note
        ? `<details class="qp-note"><summary>How is this calculated?</summary><p>${note}</p></details>`
        : '';
      return `<div class="quadrant-param-wrap">
        <div class="quadrant-param"><span class="qp-key">${k}</span><span class="qp-val">${v}</span></div>
        ${noteHtml}
      </div>`;
    }
    const visible = entries.slice(0, 4);
    const hidden  = entries.slice(4);
    visible.forEach(([k, v]) => { paramsEl.innerHTML += buildParamBlock(k, v); });
    if (hidden.length) {
      const details = document.createElement('details');
      details.className = 'quadrant-more';
      details.innerHTML = `<summary>${hidden.length} more…</summary>`;
      hidden.forEach(([k, v]) => { details.innerHTML += buildParamBlock(k, v); });
      paramsEl.appendChild(details);
    }
  }
}

// ===== Land price overlay =====
async function loadLandPriceLayer(year) {
  setLoading('Loading land prices…');
  try {
    const resp = await fetch(`/api/land-prices/${state.country.code}?year=${year}`);
    const data = await resp.json();
    if (data.error) {
      setLoading('');
      document.getElementById('loading-text').textContent =
        data.message || 'No land price data available';
      document.getElementById('loading-bar').classList.remove('hidden');
      setTimeout(() => document.getElementById('loading-bar').classList.add('hidden'), 5000);
      return;
    }
    renderLandPriceLayer(data);
    state.landPriceData = data;
  } catch (e) {
    console.error('Land price error', e);
  }
  setLoading('');
}

function renderLandPriceLayer(data) {
  if (state.landPriceOverlay) { state.map.removeLayer(state.landPriceOverlay); }
  if (state.landPriceGroup)   { state.map.removeLayer(state.landPriceGroup); }

  state.landPriceOverlay = L.imageOverlay(data.image, data.bounds, { opacity: 0.75, interactive: false });
  state.landPriceOverlay.addTo(state.map);

  const { dlat: lpDlat, dlon: lpDlon } = computeHalfCellSizes(data.points);
  const grp = L.layerGroup();
  data.points.forEach(pt => {
    const rect = L.rectangle(
      [[pt.lat - lpDlat, pt.lon - lpDlon], [pt.lat + lpDlat, pt.lon + lpDlon]],
      { color: 'rgba(255,220,100,0.5)', weight: 0.8, fillColor: '#ffd700', fillOpacity: 0.001, interactive: true }
    );
    let html = `<div class="popup-title">${data.label}</div>`;
    if (pt.raw) {
      Object.entries(pt.raw).forEach(([k, v]) => {
        html += `<div class="popup-row"><span class="popup-key">${k}</span><span class="popup-val">${v}</span></div>`;
      });
    }
    rect.bindPopup(html);
    rect.on('mouseover', function () { this.setStyle({ fillColor: '#ffd700', fillOpacity: 0.15 }); });
    rect.on('mouseout',  function () { this.setStyle({ fillOpacity: 0.001 }); });
    grp.addLayer(rect);
  });
  grp.addTo(state.map);
  state.landPriceGroup = grp;

  if (state.boundaryLayer) state.boundaryLayer.bringToFront();
}

function toggleLandPrice(year) {
  const btn = document.getElementById('land-price-toggle');
  if (state.landPriceVisible) {
    if (state.landPriceOverlay) state.map.removeLayer(state.landPriceOverlay);
    if (state.landPriceGroup)   state.map.removeLayer(state.landPriceGroup);
    state.landPriceVisible = false;
    btn.classList.remove('active');
  } else {
    state.landPriceVisible = true;
    btn.classList.add('active');
    loadLandPriceLayer(year);
  }
}

function switchLayer(key) {
  state.activeLayer = key;

  // Update sidebar buttons
  document.querySelectorAll('.layer-btn').forEach(btn =>
    btn.classList.toggle('active', btn.dataset.layer === key));

  // Show only this layer's overlay + popups, hide others
  Object.keys(state.overlays).forEach(k => {
    if (k === key) {
      state.overlays[k].addTo(state.map);
      state.popupGroups[k].addTo(state.map);
      // Keep boundary on top
      if (state.boundaryLayer) state.boundaryLayer.bringToFront();
    } else {
      if (state.map.hasLayer(state.overlays[k]))    state.map.removeLayer(state.overlays[k]);
      if (state.map.hasLayer(state.popupGroups[k])) state.map.removeLayer(state.popupGroups[k]);
    }
  });

  if (state.layerData[key]) updateSidebarInfo(key, state.layerData[key]);
}

function updateSidebarInfo(key, data) {
  document.getElementById('legend-section').style.display = '';
  document.getElementById('legend-title').textContent     = data.label;
  document.getElementById('legend-gradient').style.background = legendCss(data.colorscale);
  document.getElementById('legend-low').textContent  = data.legend_lo || 'Low';
  document.getElementById('legend-high').textContent = data.legend_hi || 'High';

  const infoSection = document.getElementById('info-section');
  infoSection.style.display = '';
  document.getElementById('info-sources').innerHTML =
    (data.sources || []).map(s => `<span>${s}</span>`).join('');
  document.getElementById('info-desc').textContent = data.description || '';

  // Show/hide ML badge depending on whether this is a model forecast
  document.getElementById('ml-badge').classList.toggle('hidden', !data.ml_forecast);
}

// ===== Timeline =====
let timelineTimer = null;

function initTimeline() {
  const slider    = document.getElementById('timeline-slider');
  const dateLabel = document.getElementById('timeline-date');

  // Cover 2000-01 through 2050-12 in monthly steps
  const now = new Date();
  slider.min   = (2000 - now.getFullYear()) * 12 - now.getMonth();         // months to 2000-01
  slider.max   = (2050 - now.getFullYear()) * 12 + (11 - now.getMonth());  // months to 2050-12
  slider.value = 0;

  slider.addEventListener('input', () => {
    const months = parseInt(slider.value, 10);
    dateLabel.textContent = months === 0 ? 'Today' : formatDate(offsetMonths(months));

    clearTimeout(timelineTimer);
    timelineTimer = setTimeout(async () => {
      const dateStr = months === 0 ? null : dateToISO(offsetMonths(months));
      const year    = offsetMonths(months).getFullYear();
      for (const key of state.layers) {
        await loadLayerData(key, dateStr);
      }
      // Reload land prices if overlay is active and year changed
      if (state.landPriceVisible) {
        const prevYear = state.landPriceData?.year;
        if (String(year) !== String(prevYear)) {
          await loadLandPriceLayer(year);
        }
      }
      setLoading('');
      switchLayer(state.activeLayer);
    }, 700);
  });
}

// ===== Crop Planning Modal =====
function initCropPlanning() {
  const btnOpen = document.getElementById('btn-crop-planning');
  const btnClose = document.getElementById('btn-close-modal');
  const modal = document.getElementById('crop-modal');

  btnOpen.addEventListener('click', async () => {
    if (!state.selectedQuadrant) return;
    
    const slider = document.getElementById('timeline-slider');
    const months = parseInt(slider.value, 10);
    const dateStr = months === 0 ? dateToISO(new Date()) : dateToISO(offsetMonths(months));
    
    modal.classList.remove('hidden');
    const listEl = document.getElementById('crop-list');
    listEl.innerHTML = '<div class="loading-bar"><span class="loading-spinner"></span> Analysing environment...</div>';

    try {
      const url = `/api/crop-planning/${state.country.code}?lat=${state.selectedQuadrant.lat}&lon=${state.selectedQuadrant.lon}&date=${dateStr}`;
      const crops = await apiGet(url);
      
      listEl.innerHTML = '';
      crops.forEach(crop => {
        const scoreColor = crop.score >= 70 ? '#2ed573' : crop.score >= 40 ? '#ffa502' : '#ff4757';
        const item = document.createElement('div');
        item.className = 'crop-item';
        item.innerHTML = `
          <div class="crop-img">${crop.icon}</div>
          <div class="crop-info">
            <span class="crop-name">${crop.name}</span>
            <span class="crop-desc">${crop.desc}</span>
            <div style="font-size: 11px; color: var(--text-m); margin-top: 4px;">${crop.analysis}</div>
          </div>
          <div class="crop-score-wrap">
            <span class="crop-score-val" style="color: ${scoreColor}">${crop.score}%</span>
            <div class="crop-score-bar">
              <div class="crop-score-fill" style="width: ${crop.score}%; background: ${scoreColor}"></div>
            </div>
          </div>
        `;
        listEl.appendChild(item);
      });
    } catch (e) {
      console.error('Crop planning error', e);
      listEl.innerHTML = '<div class="info-desc">Error loading crop analysis.</div>';
    }
  });

  btnClose.addEventListener('click', () => modal.classList.add('hidden'));
  modal.addEventListener('click', (e) => { if (e.target === modal) modal.classList.add('hidden'); });
}

// ===== Back buttons =====
function initBackButtons() {
  document.getElementById('btn-back-2').addEventListener('click', () => {
    showScreen('screen-2');
    if (state.map) { state.map.remove(); state.map = null; }
    document.querySelectorAll('.layer-cb').forEach(cb => cb.checked = false);
    document.getElementById('btn-to-screen3').disabled = true;
  });
}

// ===== Boot =====
async function boot() {
  await initScreen1();
  initScreen2();
  initScreen4();
  initTimeline();
  initCropPlanning();
  initBackButtons();
}

boot();
