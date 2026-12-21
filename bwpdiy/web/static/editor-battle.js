// ================= 制作页对局预览（小卡卡图持久化，其余状态不写盘、不置脏） =================
let battleCardState = null;
let battleEntityState = null;
let battleOwner = null;
let battlePreviewTimer = null;
let battlePreviewSeq = 0;
let battlePreviewAppliedSeq = 0;
let battlePreviewUrl = null;
let battleExporting = false;

function battleStyles(card) {
  if (!card) return [];
  if (card.type === '式神') return ['entity'];
  return card.type === '形态' || card.evolve === true ? ['card', 'entity'] : ['card'];
}

function battleEnabled() {
  return !!(extOptions.marker && formData && curProject && curCard && !curMech &&
    !(typeof tutorialMode !== 'undefined' && tutorialMode));
}
function battleOwnerKey() { return battleEnabled() ? `${curProject}\0${curCard}` : null; }

function battleRenderCard() {
  if (!formData || !extOptions.marker || !battleCardState) return formData;
  const merged = {...formData};
  const keys = ['level', 'level_color', 'burst', 'status', 'power_color', 'health_color',
    'power+_color', 'shield+_color', 'health+_color', 'durability_color',
    'combat_power_color', 'shield_color'];
  for (const key of keys) {
    if (!(key in battleCardState)) continue;
    const value = battleCardState[key];
    if (value === null && key !== 'status') delete merged[key];
    else merged[key] = value;
  }
  return merged;
}

function makeEntityState(card) {
  const level = Number.isInteger(card.level) && ENTITY_LEVELS.includes(card.level) ? card.level : 1;
  const color = LEVEL_COLOR_VALUES.has(card.level_color) ? card.level_color : 'yellow';
  const main = cards.shikigami.find(e => e.name === card.shikigami) || {};
  const derived = card.entity_shikigami && card.entity_shikigami !== card.shikigami
    ? cards.cards.find(e => e.name === card.entity_shikigami
      && e.shikigami === card.shikigami && e.versions?.[0]?.type === '式神')
    : null;
  const base = card.evolve === true ? (derived || main) : card;
  const nonneg = (source, key) => Number.isInteger(source[key]) && source[key] >= 0 ? source[key] : 0;
  let power = nonneg(base, 'power'), health = nonneg(base, 'health');
  if (card.type === '法术' && card.evolve === true) {
    power = Math.max(0, power + (Number.isInteger(card['power+']) ? card['power+'] : 0));
    health = Math.max(0, health + (Number.isInteger(card['health+']) ? card['health+'] : 0));
  }
  power = Math.min(9999999999, power);
  health = Math.min(9999999999, health);
  const art = card.entity_art && typeof card.entity_art === 'object' ? card.entity_art : {};
  const number = (key, fallback) => typeof art[key] === 'number' && Number.isFinite(art[key])
    ? art[key] : fallback;
  const state = {level, level_color: color,
    frame_variant: FRAME_VARIANT_VALUES.has(card.frame_variant) ? card.frame_variant : 'norm',
    power, health, combat_power: 0, shield: 0, energy: null, countdown: null,
    defeated_countdown: null, art_scale: number('scale', 1),
    art_offset_x: number('offset_x', 0), art_offset_y: number('offset_y', 0),
    art_rotate: number('rotate', 0)};
  for (const field of ['power', 'health', 'combat_power', 'shield']) {
    const key = `${field}_color`;
    state[key] = STAT_VALUE_COLOR_VALUES.has(card[key]) ? card[key] : null;
  }
  return state;
}

function syncBattleFormField(key) {
  if (key === 'level' && battleCardState) {
    battleCardState.level = Number.isInteger(formData.level) && ENTITY_LEVELS.includes(formData.level)
      ? formData.level : null;
  }
  if (!battleEntityState) return;
  if (key === 'level') {
    battleEntityState.level = makeEntityState(formData).level;
  } else if (key === 'frame_variant') {
    battleEntityState.frame_variant = FRAME_VARIANT_VALUES.has(formData.frame_variant)
      ? formData.frame_variant : 'norm';
  } else if (['power', 'health', 'power+', 'health+', 'evolve', 'shikigami',
              'entity_shikigami'].includes(key)) {
    const defaults = makeEntityState(formData);
    battleEntityState.power = defaults.power;
    battleEntityState.health = defaults.health;
  }
}

function resetBattleState() {
  const owner = battleOwnerKey();
  battleOwner = owner;
  clearTimeout(battlePreviewTimer);
  battlePreviewTimer = null;
  battlePreviewSeq++;
  battlePreviewAppliedSeq = battlePreviewSeq;
  if (!owner) {
    battleCardState = null;
    battleEntityState = null;
  } else {
    battleCardState = deepCopy(formData);
    battleCardState.level = Number.isInteger(formData.level) && ENTITY_LEVELS.includes(formData.level)
      ? formData.level : null;
    battleCardState.level_color = LEVEL_COLOR_VALUES.has(formData.level_color)
      ? formData.level_color : 'yellow';
    battleCardState.burst = Number.isInteger(formData.burst) ? formData.burst : 0;
    battleCardState.status = ['bless', 'eclipse', 'bond', 'curse', 'radiance', 'nightmare',
      'eternal', 'endless', 'unused', 'multi_status', 'shown'].includes(formData.status)
      ? formData.status : null;
    battleEntityState = battleStyles(formData).includes('entity') ? makeEntityState(formData) : null;
  }
  buildBattleForm();
  scheduleBattlePreview();
}
function ensureBattleState() {
  const owner = battleOwnerKey();
  if (owner !== battleOwner || (owner && !battleCardState)) resetBattleState();
  if (battleEntityState) {
    const defaults = makeEntityState(formData);
    for (const key of ['art_scale', 'art_offset_x', 'art_offset_y', 'art_rotate']) {
      battleEntityState[key] = defaults[key];
    }
  }
  return !!owner;
}
function leaveBattlePreview() {
  battleOwner = null;
  battleCardState = null;
  battleEntityState = null;
  clearTimeout(battlePreviewTimer);
  battlePreviewTimer = null;
  battlePreviewSeq++;
  battlePreviewAppliedSeq = battlePreviewSeq;
  const img = document.getElementById('b-preview');
  img.style.display = 'none';
  img.removeAttribute('src');
  if (battlePreviewUrl) {
    URL.revokeObjectURL(battlePreviewUrl);
    battlePreviewUrl = null;
  }
  document.getElementById('b-error').textContent = '';
  const button = document.getElementById('b-btn-export');
  if (button) {
    button.disabled = true;
    button.style.display = 'none';
  }
  buildBattleForm();
  syncSubpreviews();
}

function setBattleCardField(key, value) {
  if (!battleCardState) return;
  battleCardState[key] = value;
  scheduleCardPreview();
}
function setBattleEntityField(key, value) {
  if (!battleEntityState) return;
  battleEntityState[key] = value;
  if (['art_scale', 'art_offset_x', 'art_offset_y', 'art_rotate'].includes(key)) {
    formData.entity_art = {...(formData.entity_art || {}), [key.slice(4)]: value};
    afterMouseEdit('entity');
    return;
  }
  scheduleBattlePreview();
}
function battleSelectRow(div, label, options, value, set) {
  const row = document.createElement('label');
  row.textContent = label + ' ';
  const select = document.createElement('select');
  for (const [option, text] of options) {
    const el = document.createElement('option');
    el.value = option;
    el.textContent = text;
    if (option === value) el.selected = true;
    select.appendChild(el);
  }
  select.onchange = () => set(select.value);
  row.appendChild(select);
  div.appendChild(row);
  return select;
}
function battleNumberRow(div, label, value, set, min = null, id = null, disabled = false,
                         max = 9999999999) {
  const row = document.createElement('label');
  row.textContent = label + ' ';
  const input = document.createElement('input');
  input.type = 'number';
  input.value = value;
  input.disabled = disabled;
  input.max = max;
  if (min !== null) input.min = min;
  if (id) input.id = id;
  let current = value;
  input.onchange = () => {
    const parsed = parseInt(input.value, 10);
    if (!Number.isFinite(parsed) || (min !== null && parsed < min)) {
      input.value = current;
      return;
    }
    current = Math.max(min === null ? -9999999999 : min, Math.min(max, parsed));
    input.value = current;
    set(current);
  };
  row.appendChild(input);
  div.appendChild(row);
  return input;
}
function battleColorOptions() { return STAT_VALUE_COLORS.map(([value, text]) => [value, text]); }
function battleColorField(style, field, value) {
  const color = value === 'white' ? null : value;
  if (style === 'card') setBattleCardField(field, color);
  else setBattleEntityField(field, color);
}
function battleCheckbox(div, label, checked, set, disabled = false) {
  const row = document.createElement('label');
  row.className = 'inline';
  row.textContent = label + ' ';
  const input = document.createElement('input');
  input.type = 'checkbox';
  input.checked = checked;
  input.disabled = disabled;
  input.onchange = () => set(input.checked);
  row.appendChild(input);
  div.appendChild(row);
  return input;
}
function battleCounterMode() {
  if (!battleEntityState) return 'none';
  if (battleEntityState.energy !== null) return 'energy';
  if (battleEntityState.countdown !== null) return 'countdown';
  return 'none';
}
function setBattleCounterMode(mode) {
  if (!battleEntityState) return;
  if (mode === 'energy') {
    battleEntityState.energy = Number.isInteger(battleEntityState.energy)
      ? Math.max(0, battleEntityState.energy) : 0;
    battleEntityState.countdown = null;
  } else if (mode === 'countdown') {
    battleEntityState.countdown = Number.isInteger(battleEntityState.countdown)
      ? Math.max(0, battleEntityState.countdown) : 0;
    battleEntityState.energy = null;
  } else {
    battleEntityState.energy = null;
    battleEntityState.countdown = null;
  }
  buildBattleForm();
  scheduleBattlePreview();
}
function setBattleDefeated(enabled) {
  if (!battleEntityState) return;
  battleEntityState.defeated_countdown = enabled ? 3 : null;
  buildBattleForm();
  scheduleBattlePreview();
}
function setBattlePermanent(permanent) {
  if (!battleEntityState || battleEntityState.defeated_countdown === null) return;
  battleEntityState.defeated_countdown = permanent ? 'infinity' : 3;
  buildBattleForm();
  scheduleBattlePreview();
}

function buildBattleForm() {
  const div = document.getElementById('b-form');
  const panel = document.getElementById('b-panel');
  div.innerHTML = '';
  if (!battleEnabled() || !battleCardState) {
    panel.style.display = 'none';
    return;
  }
  panel.style.display = 'block';
  const heading = text => {
    const h = document.createElement('h4');
    h.textContent = text;
    div.appendChild(h);
  };
  heading('大卡临时状态');
  const card = battleCardState;
  battleSelectRow(div, '等级', ENTITY_LEVELS.map(v => [String(v), String(v)]),
    String(card.level ?? 0), value => setBattleCardField(
      'level', value === '0' ? null : parseInt(value, 10)));
  battleSelectRow(div, '勾玉颜色', LEVEL_COLORS, card.level_color,
    value => setBattleCardField('level_color', value));
  if (EVOLVE_TYPES.has(card.type)) battleNumberRow(
    div, '爆能', card.burst, value => setBattleCardField('burst', value),
    -9999999999, null, false, 0);
  battleSelectRow(div, '特殊状态', [['', '无'], ['bless', '加护'], ['eclipse', '蚀印'],
    ['bond', '缘结'], ['curse', '诅咒'], ['radiance', '天晖'], ['nightmare', '梦魇'],
    ['eternal', '无始无终'], ['endless', '无穷无尽'], ['unused', '未使用'],
    ['multi_status', '多状态'], ['shown', '已展示']], card.status || '',
    value => setBattleCardField('status', value || null));
  for (const field of STATS_BY_TYPE[card.type] || []) {
    const key = `${field}_color`;
    battleSelectRow(div, `${STAT_MATRIX[card.type][field]}颜色`, battleColorOptions(),
      card[key] || 'white', value => battleColorField('card', key, value));
  }
  if (!battleEntityState) return;
  heading('对局小卡临时状态');
  const state = battleEntityState;
  battleSelectRow(div, '小卡等级', ENTITY_LEVELS.map(v => [String(v), String(v)]), String(state.level),
    value => setBattleEntityField('level', parseInt(value, 10)));
  battleSelectRow(div, '小卡勾玉颜色', LEVEL_COLORS, state.level_color,
    value => setBattleEntityField('level_color', value));
  battleSelectRow(div, '边框', FRAME_VARIANTS, state.frame_variant,
    value => setBattleEntityField('frame_variant', value));
  for (const [field, label, nonneg] of [
    ['power', '力量', true], ['health', '生命', true],
    ['combat_power', '战力/乏力', false], ['shield', '护甲/破甲', false],
  ]) {
    battleNumberRow(div, label, state[field], value => setBattleEntityField(field, value),
      nonneg ? 0 : null);
    battleSelectRow(div, `${label}颜色`, battleColorOptions(), state[`${field}_color`] || 'white',
      value => battleColorField('entity', `${field}_color`, value));
  }
  const mode = battleCounterMode();
  battleSelectRow(div, '右上状态', [['none', '无'], ['energy', '能量'], ['countdown', '倒计时']],
    mode, setBattleCounterMode);
  if (mode !== 'none') {
    battleNumberRow(div, '右上数值', state[mode], value => setBattleEntityField(mode, value),
      0, 'b-counter-value');
  }
  const defeated = state.defeated_countdown !== null;
  const permanent = state.defeated_countdown === 'infinity';
  battleCheckbox(div, '气绝', defeated, setBattleDefeated);
  battleCheckbox(div, '永久', permanent, setBattlePermanent, !defeated);
  if (defeated) {
    battleNumberRow(div, '气绝倒计时', permanent ? 3 : state.defeated_countdown,
      value => setBattleEntityField('defeated_countdown', value), 0,
      'b-defeated-value', permanent);
  }
}

function scheduleBattlePreview() {
  clearTimeout(battlePreviewTimer);
  battlePreviewTimer = null;
  if (!battleEnabled() || !battleEntityState) {
    battlePreviewSeq++;
    const img = document.getElementById('b-preview');
    img.style.display = 'none';
    const button = document.getElementById('b-btn-export');
    if (button) {
      button.disabled = true;
      button.style.display = 'none';
    }
    syncSubpreviews();
    return;
  }
  const button = document.getElementById('b-btn-export');
  if (button) {
    button.disabled = false;
    button.style.display = '';
  }
  battlePreviewTimer = setTimeout(() => {
    battlePreviewTimer = null;
    return battlePreview();
  }, 300);
}
function battleRequest(style, project, stem, card, state) {
  if (style === 'entity') {
    return fetch('/api/entity-preview', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({project, card, state}),
    });
  }
  const renderCard = {...card};
  if (renderCard.level === 0) delete renderCard.level;
  return fetch(`/api/projects/${enc(project)}/cards/${enc(stem)}/preview`, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({card: renderCard}),
  });
}
async function handleBattlePreviewResponse(r, seq, owner) {
  if (owner !== battleOwner || !battleEnabled() || seq <= battlePreviewAppliedSeq) return;
  if (!r.ok) {
    const detail = await parseErrorDetail(r);
    if (owner !== battleOwner || !battleEnabled() || seq <= battlePreviewAppliedSeq) return;
    battlePreviewAppliedSeq = seq;
    document.getElementById('b-error').textContent = '小卡预览失败：' + detail.join('\n');
    return;
  }
  const blob = await r.blob();
  if (owner !== battleOwner || !battleEnabled() || seq <= battlePreviewAppliedSeq) return;
  battlePreviewAppliedSeq = seq;
  const url = URL.createObjectURL(blob);
  const previous = battlePreviewUrl;
  battlePreviewUrl = url;
  const img = document.getElementById('b-preview');
  img.src = url;
  img.style.display = 'block';
  document.getElementById('b-error').textContent = '';
  syncSubpreviews();
  if (previous) URL.revokeObjectURL(previous);
}
async function battlePreview() {
  if (!battleEnabled() || !battleEntityState) return;
  const seq = ++battlePreviewSeq;
  const owner = battleOwner;
  let response;
  try {
    response = await battleRequest('entity', curProject, curCard,
      deepCopy(formData), deepCopy(battleEntityState));
  } catch (e) {
    if (owner === battleOwner && battleEnabled() && seq > battlePreviewAppliedSeq) {
      battlePreviewAppliedSeq = seq;
      document.getElementById('b-error').textContent = '小卡预览请求失败: ' + e;
    }
    return;
  }
  await handleBattlePreviewResponse(response, seq, owner);
}
async function exportBattlePreview() {
  if (!battleEnabled() || battleExporting || !battleEntityState) return false;
  const owner = battleOwner;
  const card = deepCopy(formData);
  const state = deepCopy(battleEntityState);
  const base = String(card.name || curCard).replace(/[<>:"/\\|?*]/g, '').trim() || 'card';
  const button = document.getElementById('b-btn-export');
  const error = document.getElementById('b-error');
  battleExporting = true;
  button.disabled = true;
  error.textContent = '';
  try {
    const response = await battleRequest('entity', curProject, curCard, card, state);
    if (!response.ok) {
      const detail = await parseErrorDetail(response);
      if (owner === battleOwner && battleEnabled()) error.textContent = '导出失败：' + detail.join('\n');
      return false;
    }
    const blob = await response.blob();
    if (owner !== battleOwner || !battleEnabled()) return false;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = base + '_对局.png';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    return true;
  } catch (e) {
    if (owner === battleOwner && battleEnabled()) error.textContent = '导出请求失败: ' + e;
    return false;
  } finally {
    battleExporting = false;
    if (owner === battleOwner && battleEnabled()) button.disabled = false;
  }
}

document.getElementById('b-btn-reset').onclick = () => {
  resetBattleState();
  scheduleCardPreview();
};
