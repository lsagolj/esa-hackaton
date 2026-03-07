'use strict';

// ===== State =====
const state = {
  country: null,       // { name, code }
  layers: [],          // ['atmospheric','environmental','soil']
  activeLayer: null,
  map: null,
  boundary: null,      // GeoJSON
  layerData: {},       // { layerKey: heatmapData }
  circleGroups: {},    // { layerKey: L.LayerGroup }
  boundaryLayer: null,
  currentDate: new Date(),
};

// ===== Country flags (emoji via ISO code) =====
function countryFlag(code) {
  if (!code || code.length !== 2) return '';
  return code.toUpperCase().replace(/./g, c =>
    String.fromCodePoint(c.charCodeAt(0) + 127397));
}

// ===== Color scales =====
const COLOR_SCALES = {
  thermal:    [[0,'#2166ac'],[0.25,'#4393c3'],[0.5,'#fddbc7'],[0.75,'#d6604d'],[1,'#b2182b']],
  vegetation: [[0,'#d73027'],[0.35,'#fc8d59'],[0.5,'#ffffbf'],[0.7,'#91cf60'],[1,'#1a9850']],
  earth:      [[0,'#8c510a'],[0.25,'#bf812d'],[0.5,'#f6e8c3'],[0.75,'#80cdc1'],[1,'#01665e']],
};

function hexToRgb(hex) {
  const r = parseInt(hex.slice(1,3),16);
  const g = parseInt(hex.slice(3,5),16);
  const b = parseInt(hex.slice(5,7),16);
  return [r,g,b];
}

function lerpColor(c1, c2, t) {
  const [r1,g1,b1] = hexToRgb(c1);
  const [r2,g2,b2] = hexToRgb(c2);
  const r = Math.round(r1 + (r2-r1)*t);
  const g = Math.round(g1 + (g2-g1)*t);
  const b = Math.round(b1 + (b2-b1)*t);
  return `#${r.toString(16).padStart(2,'0')}${g.toString(16).padStart(2,'0')}${b.toString(16).padStart(2,'0')}`;
}

function valueToColor(value, scaleName) {
  const stops = COLOR_SCALES[scaleName] || COLOR_SCALES.thermal;
  for (let i = 0; i < stops.length - 1; i++) {
    if (value <= stops[i+1][0]) {
      const t = (value - stops[i][0]) / (stops[i+1][0] - stops[i][0]);
      return lerpColor(stops[i][1], stops[i+1][1], Math.max(0, Math.min(1, t)));
    }
  }
  return stops[stops.length - 1][1];
}

function legendCss(scaleName) {
  const stops = COLOR_SCALES[scaleName] || COLOR_SCALES.thermal;
  const parts = stops.map(([pos, col]) => `${col} ${Math.round(pos * 100)}%`).join(', ');
  return `linear-gradient(to right, ${parts})`;
}

// ===== API helpers =====
async function apiGet(url) {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`API error ${resp.status} for ${url}`);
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
  const input = document.getElementById('country-input');
  const dropdown = document.getElementById('country-dropdown');
  const btnClear = document.getElementById('btn-clear');
  const btnGo = document.getElementById('btn-to-screen2');

  allCountries = await apiGet('/api/countries');

  function renderDropdown(list) {
    dropdown.innerHTML = '';
    if (!list.length) {
      dropdown.classList.add('hidden');
      return;
    }
    list.forEach((c, i) => {
      const div = document.createElement('div');
      div.className = 'dropdown-item';
      div.dataset.index = i;
      div.innerHTML = `<span class="flag">${countryFlag(c.code)}</span> ${c.name}`;
      div.addEventListener('mousedown', e => {
        e.preventDefault();
        selectCountry(c);
      });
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
    if (!q) {
      dropdown.classList.add('hidden');
      return;
    }
    filteredCountries = allCountries.filter(c =>
      c.name.toLowerCase().includes(q)
    );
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
        document.getElementById('btn-to-screen2').click();
      }
      return;
    } else if (e.key === 'Escape') {
      dropdown.classList.add('hidden');
      return;
    }
    items.forEach((el, i) => el.classList.toggle('highlighted', i === dropdownHighlight));
    if (items[dropdownHighlight]) items[dropdownHighlight].scrollIntoView({ block: 'nearest' });
  });

  input.addEventListener('blur', () => {
    setTimeout(() => dropdown.classList.add('hidden'), 150);
  });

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
  const btnGo = document.getElementById('btn-to-screen3');
  const checkboxes = document.querySelectorAll('.layer-cb');

  function updateBtn() {
    const selected = [...checkboxes].filter(cb => cb.checked);
    btnGo.disabled = selected.length === 0;
  }

  checkboxes.forEach(cb => cb.addEventListener('change', updateBtn));

  document.getElementById('btn-back-1').addEventListener('click', () => {
    showScreen('screen-1');
  });

  btnGo.addEventListener('click', () => {
    state.layers = [...document.querySelectorAll('.layer-cb:checked')].map(cb => cb.value);
    state.activeLayer = state.layers[0];
    state.layerData = {};
    state.circleGroups = {};
    document.getElementById('s3-country-name').textContent = state.country.name;
    showScreen('screen-3');
    initMap();
  });
}

// ===== Screen 3 — Map =====
const LAYER_META = {
  atmospheric:   { label: 'Atmospheric State', dotColor: '#00b4d8' },
  environmental: { label: 'Environmental Health', dotColor: '#2ed573' },
  soil:          { label: 'Soil Quality', dotColor: '#bf9464' },
};

function initMap() {
  if (state.map) {
    state.map.remove();
    state.map = null;
  }

  state.map = L.map('map', {
    zoomControl: true,
    attributionControl: true,
  });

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
    const btn = document.createElement('button');
    btn.className = 'layer-btn' + (key === state.activeLayer ? ' active' : '');
    btn.dataset.layer = key;
    btn.innerHTML = `<span class="dot" style="background:${meta.dotColor}"></span>${meta.label}`;
    btn.addEventListener('click', () => switchLayer(key));
    list.appendChild(btn);
  });
}

function switchLayer(key) {
  state.activeLayer = key;
  // Update sidebar buttons
  document.querySelectorAll('.layer-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.layer === key);
  });
  // Show/hide circle groups
  Object.entries(state.circleGroups).forEach(([k, grp]) => {
    if (k === key) grp.addTo(state.map);
    else state.map.removeLayer(grp);
  });
  // Update legend & info
  if (state.layerData[key]) updateLegendAndInfo(key, state.layerData[key]);
}

function setLoading(msg) {
  const bar = document.getElementById('loading-bar');
  const txt = document.getElementById('loading-text');
  if (msg) {
    txt.textContent = msg;
    bar.classList.remove('hidden');
  } else {
    bar.classList.add('hidden');
  }
}

async function loadBoundaryAndData() {
  setLoading('Loading boundary…');
  try {
    const geojson = await apiGet(`/api/boundary/${state.country.code}`);
    state.boundary = geojson;

    state.boundaryLayer = L.geoJSON(geojson, {
      style: {
        color: '#00b4d8',
        weight: 1.5,
        fillColor: '#00b4d8',
        fillOpacity: 0.03,
        dashArray: '4 4',
      },
    }).addTo(state.map);

    state.map.fitBounds(state.boundaryLayer.getBounds(), { padding: [20, 20] });
  } catch (e) {
    setLoading('');
    console.error('Boundary error', e);
  }

  // Load all selected layers
  for (const layer of state.layers) {
    await loadLayerData(layer);
  }
  setLoading('');

  // Show active layer
  switchLayer(state.activeLayer);
}

async function loadLayerData(key, dateStr) {
  const url = dateStr
    ? `/api/heatmap/${state.country.code}/${key}?date=${dateStr}`
    : `/api/heatmap/${state.country.code}/${key}`;

  setLoading(`Loading ${LAYER_META[key].label}…`);
  try {
    const data = await apiGet(url);
    state.layerData[key] = data;
    renderLayer(key, data);
    if (key === state.activeLayer) updateLegendAndInfo(key, data);
  } catch (e) {
    console.error(`Layer ${key} error`, e);
  }
}

function renderLayer(key, data) {
  // Remove old group if exists
  if (state.circleGroups[key]) {
    state.map.removeLayer(state.circleGroups[key]);
  }

  const grp = L.layerGroup();

  data.points.forEach(pt => {
    const color = valueToColor(pt.value, data.colorscale);
    const circle = L.circleMarker([pt.lat, pt.lon], {
      radius: 14,
      fillColor: color,
      fillOpacity: 0.72,
      color: 'transparent',
      weight: 0,
    });

    // Popup
    let popupHtml = `<div class="popup-title">${data.label}</div>`;
    popupHtml += `<div class="popup-row"><span class="popup-key">Score</span><span class="popup-val">${(pt.value * 100).toFixed(0)}%</span></div>`;
    if (pt.raw) {
      Object.entries(pt.raw).forEach(([k, v]) => {
        popupHtml += `<div class="popup-row"><span class="popup-key">${k}</span><span class="popup-val">${v}</span></div>`;
      });
    }
    circle.bindPopup(popupHtml);
    grp.addLayer(circle);
  });

  state.circleGroups[key] = grp;
}

function updateLegendAndInfo(key, data) {
  const legendSection = document.getElementById('legend-section');
  const infoSection = document.getElementById('info-section');

  legendSection.style.display = '';
  document.getElementById('legend-title').textContent = data.label;
  document.getElementById('legend-gradient').style.background = legendCss(data.colorscale);
  document.getElementById('legend-low').textContent = 'Low';
  document.getElementById('legend-high').textContent = 'High';

  if (data.description || data.sources) {
    infoSection.style.display = '';
    const tagsEl = document.getElementById('info-sources');
    tagsEl.innerHTML = (data.sources || []).map(s => `<span>${s}</span>`).join('');
    document.getElementById('info-desc').textContent = data.description || '';
  }
}

// ===== Screen 3 — Timeline =====
let timelineTimer = null;

function initTimeline() {
  const slider = document.getElementById('timeline-slider');
  const dateLabel = document.getElementById('timeline-date');

  slider.addEventListener('input', () => {
    const days = parseInt(slider.value, 10);
    const d = offsetDate(days);
    dateLabel.textContent = formatDate(d);

    clearTimeout(timelineTimer);
    timelineTimer = setTimeout(() => {
      const dateStr = dateToISO(d);
      state.layers.forEach(key => {
        // Soil layer has no time series — skip if historical/future
        if (key === 'soil' && days !== 0) return;
        loadLayerData(key, days === 0 ? null : dateStr).then(() => {
          if (key === state.activeLayer) switchLayer(key);
        });
      });
    }, 600);
  });
}

// ===== Back buttons =====
function initBackButtons() {
  document.getElementById('btn-back-2').addEventListener('click', () => {
    showScreen('screen-2');
    if (state.map) {
      state.map.remove();
      state.map = null;
    }
    // Reset layer selections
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
