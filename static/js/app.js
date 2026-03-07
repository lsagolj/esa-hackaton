'use strict';

// ===== State =====
const state = {
  country: null,
  layers: [],
  activeLayer: null,
  map: null,
  layerData: {},
  overlays: {},      // { key: L.imageOverlay }
  popupGroups: {},   // { key: L.layerGroup of invisible click markers }
  boundaryLayer: null,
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
function formatDate(d) {
  if (d.toDateString() === new Date().toDateString()) return 'Today';
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
function dateToISO(d) {
  return d.toISOString().slice(0, 10);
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

  // 2) Invisible circle markers at each data point for click-popup info
  const popupGrp = L.layerGroup();
  data.points.forEach(pt => {
    const marker = L.circleMarker([pt.lat, pt.lon], {
      radius: 10, fillOpacity: 0, opacity: 0, interactive: true,
    });
    let html = `<div class="popup-title">${data.label}</div>`;
    html += `<div class="popup-row"><span class="popup-key">Score</span><span class="popup-val">${(pt.value * 100).toFixed(0)}%</span></div>`;
    if (pt.raw) {
      Object.entries(pt.raw).forEach(([k, v]) => {
        html += `<div class="popup-row"><span class="popup-key">${k}</span><span class="popup-val">${v}</span></div>`;
      });
    }
    marker.bindPopup(html);
    popupGrp.addLayer(marker);
  });
  state.popupGroups[key] = popupGrp;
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

  slider.addEventListener('input', () => {
    const days = parseInt(slider.value, 10);
    dateLabel.textContent = formatDate(offsetDate(days));

    clearTimeout(timelineTimer);
    timelineTimer = setTimeout(async () => {
      const dateStr = days === 0 ? null : dateToISO(offsetDate(days));
      for (const key of state.layers) {
        // SoilGrids has no time series — skip time changes for soil
        if (key === 'soil' && days !== 0) continue;
        await loadLayerData(key, dateStr);
      }
      setLoading('');
      switchLayer(state.activeLayer);
    }, 700);
  });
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
  initTimeline();
  initBackButtons();
}

boot();
