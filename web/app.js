'use strict';

const view = document.querySelector('#view');
const notice = document.querySelector('#notice');
const connection = document.querySelector('#connection');
const confirmDialog = document.querySelector('#confirm-dialog');
const replayDialog = document.querySelector('#replay-dialog');

const pages = ['today', 'hero', 'expedition', 'hearth', 'chronicle'];
const slots = {weapon: 'sword', guard: 'shield', focus: 'lantern', coat: 'coat', charm: 'gem'};
const attrIcons = {might: 'sword', vigor: 'heart', intellect: 'lantern', resolve: 'shield', charisma: 'spark'};
const statusLabels = {active: 'In the field', completed: 'Completed', retreated: 'Retreated', routed: 'Routed', unknown: 'Unknown', missed: 'Missed', neutral: 'Neutral'};
const number = new Intl.NumberFormat(undefined, {maximumFractionDigits: 2});
let state, catalog, monitoring, health;
let page = 'today';
let routeSelection = 'combat';
let tabFilter = 'all';
let busy = false;
let noticeTimer;
let lastCommand;
let draft = {text: '', template_id: '', tier: '', id: '', preview: null};
let replayFrames = [];
let replayIndex = 0;

const labels = {
  today: ['Today', 'The hearth'],
  hero: ['Hero', 'Your ember'],
  expedition: ['Expedition', 'Mosswake'],
  hearth: ['Hearth', 'The workshop'],
  chronicle: ['Chronicle', 'The chronicle'],
};

function escape(value = '') {
  return String(value ?? '').replace(/[&<>"']/g, char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char]));
}

function icon(name, css = '') {
  return `<svg class="icon ${css}" aria-hidden="true"><use href="#${name}"/></svg>`;
}

function title(value) {
  return String(value ?? '').replace(/[_-]/g, ' ').replace(/^./, char => char.toUpperCase());
}

function fmt(value) {
  return Number.isFinite(+value) && value !== null && value !== undefined ? number.format(+value) : '—';
}

function when(value, options) {
  if (!value) return '—';
  const date = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(value + 'T12:00:00') : new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  const format = options || {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: state?.settings?.timezone};
  try { return new Intl.DateTimeFormat(undefined, format).format(date); }
  catch { return new Intl.DateTimeFormat().format(date); }
}

function dayLabel(value) {
  return when(value, {weekday: 'long', month: 'long', day: 'numeric'});
}

function meter(progress, max, label, css = '') {
  const safeMax = Math.max(1, +max || 1);
  const safeProgress = Math.min(safeMax, Math.max(0, +progress || 0));
  return `<progress class="meter ${css}" aria-label="${escape(label)}" value="${safeProgress}" max="${safeMax}"></progress>`;
}

function link(target, label) {
  return `<a class="text-link" href="#${target}">${label}${icon('arrow')}</a>`;
}

function button(action, text, {className = 'ghost', id = '', disabled = false, svg = ''} = {}) {
  return `<button type="button" class="button ${className}" data-action="${action}"${id ? ` data-id="${escape(id)}"` : ''}${disabled ? ' disabled' : ''}>${svg ? icon(svg) : ''}${escape(text)}</button>`;
}

function panel(label, content, {id = '', action = '', caption = '', style = ''} = {}) {
  return `<section class="panel ${style}"${id ? ` id="${id}"` : ''}><header class="panel-header"><div><h2>${label}</h2>${caption ? `<p>${caption}</p>` : ''}</div>${action}</header>${content}</section>`;
}

function empty(svg, headline, description, action = '') {
  return `<div class="empty"><span class="empty-icon">${icon(svg)}</span><div><strong>${headline}</strong><p>${description}</p></div>${action}</div>`;
}

function tag(label, theme = '') {
  return `<span class="tag ${theme}">${escape(label)}</span>`;
}

function gearArt(item, slot = item?.slot) {
  const art = /staff/i.test([item?.art, item?.key, item?.name].join(' ')) ? 'staff' : slot;
  if (!item || !Object.hasOwn(slots, slot)) return `<span class="gear-art">${icon(slots[slot] || 'gem')}</span>`;
  return `<span class="gear-art gear-${art}" aria-hidden="true"></span>`;
}

function heroArt() {
  const level = state.hero.level;
  const stage = level >= 30 ? 3 : level >= 20 ? 2 : level >= 10 ? 1 : 0;
  return `<div class="hero-sprite stage-${stage}" role="img" aria-label="Your ember creature"></div>`;
}

const creatureArts = ['acorn-raider', 'moss-beetle', 'lantern-moth', 'reed-frog', 'bramble-warden', 'hollow-stag', 'root-merchant', 'ink-keeper'];

function creatureArt(key) {
  const index = creatureArts.indexOf(String(key || '').replaceAll('_', '-'));
  return index < 0 ? '' : `<span class="creature-sprite creature-${index}" aria-hidden="true"></span>`;
}

function supplies() { return state.supplies; }
function activeExpedition() { return state.expedition?.status === 'active' ? state.expedition : null; }
function items() { return state.inventory || []; }
function commitments() { return state.commitments || []; }
function activities() { return state.activities || []; }
function templates() { return catalog.templates || []; }
function routeChoices() { return catalog.routes || []; }
function equipped() { return state.equipped || {}; }
function archive() {
  const records = state.expeditions || [];
  return [...(state.expedition && !records.some(entry => entry.id === state.expedition.id) ? [state.expedition] : []), ...records.slice().reverse()];
}

function equippedItem(slot) { return items().find(item => item.id === equipped()[slot]); }
function pendingReports() { return activities().filter(entry => entry.status === 'pending' || entry.interpretation_status === 'pending'); }

function pageHead(titleText, note, eyebrow = labels[page][0], action = '') {
  return `<div class="page-head"><div><p class="eyebrow">${eyebrow}</p><h1 tabindex="-1">${titleText}</h1><p class="page-note">${note}</p></div>${action}</div>`;
}

function presentToday() {
  const hero = state.hero;
  const active = activeExpedition();
  const pending = pendingReports();
  const reportTotal = activities().filter(item => item.status === 'confirmed').length;
  return `
    <header class="today-top"><div class="eyebrow">${icon('sun')} ${escape(dayLabel(state.game_day))}</div><a href="#chronicle" class="quiet-link"><span class="led"></span>Local save</a></header>
    <section class="welcome">
      <div class="welcome-copy">
        <p class="eyebrow">${icon('spark')} Mosswake Waystation</p>
        <h1 tabindex="-1">The hearth<br> awaits.</h1>
        <p>Small deeds kindle the ember. Carry it into the wilds of Mosswake.</p>
        ${link('expedition', active ? 'Return to the trail' : 'Explore Mosswake')}
      </div>
      <div class="welcome-frame">${heroArt()}</div>
      <a href="#hero" class="hero-caption"><span class="portrait-seal">${icon('flame')}</span><span><strong>${escape(hero.name)}</strong><small>Level ${fmt(hero.level)} · d${escape(hero.power_die)}</small></span>${icon('arrow')}</a>
    </section>
    <div class="vitals" aria-label="Game progress">
      <div class="vital"><span class="vital-icon gold">${icon('supply')}</span><div><span>Supplies</span><strong>${fmt(supplies())}</strong></div><small>${fmt(state.supply_progress)} / 40 XP<br>to next supply</small></div>
      <div class="vital"><span class="vital-icon moss">${icon('leaf')}</span><div><span>Training XP</span><strong>${fmt(state.training_xp)}</strong></div><small>${reportTotal} confirmed<br>${reportTotal === 1 ? 'report' : 'reports'}</small></div>
      <div class="vital"><span class="vital-icon ember">${icon('flame')}</span><div><span>Strain</span><strong>${fmt(state.strain)} <small>/ 10</small></strong></div><small>${state.strain >= 10 ? 'Travel blocked' : state.strain < 3 ? 'Normal conditions' : 'Elevated danger'}</small></div>
    </div>
    <div class="columns today-columns">
      <div class="stack">
        ${reportPanel()}
        ${pending.length ? pendingPanel(pending) : ''}
        ${recentPanel()}
      </div>
      <div class="stack">
        ${commitmentPanel()}
        ${todayTrail()}
      </div>
    </div>`;
}

function reportPanel() {
  const preview = draft.preview;
  const confirmed = preview?.status === 'confirmed';
  const previewText = confirmed
    ? `<div class="preview-values"><strong>+${fmt(preview.xp)} Training XP</strong><span>+${fmt(preview.xp / 2)} Growth XP</span></div><div class="tags">${Object.entries(preview.allocation || {}).filter(([, value]) => value).map(([attr, value]) => tag(title(attr) + ' +' + fmt(value))).join('')}</div>`
    : `<p>${escape(preview?.reason || 'Choose an activity and an effort tier, then preview again.')}</p>`;
  return panel('Activity report', `
    <form id="report-form">
      ${draft.id ? `<div class="inline-banner">Reviewing an imported report ${button('cancel-report', 'Cancel review', {className: 'small ghost'})}</div>` : ''}
      <label for="report-text" class="sr-only">What did you do?</label>
      <textarea id="report-text" name="text" required rows="3" maxlength="2000" placeholder="Describe one activity you completed.">${escape(draft.text)}</textarea>
      <div class="form-grid">
        <label for="template-options">Activity<select id="template-options" name="template_id"><option value="">Detect from report</option>${templates().map(item => `<option value="${escape(item.id)}"${draft.template_id === item.id ? ' selected' : ''}>${escape(item.name)}</option>`).join('')}</select></label>
        <label for="tier-options">Effort<select id="tier-options" name="tier"><option value="">Use suggested tier</option>${Object.entries(catalog.tiers || {}).map(([name, xp]) => `<option value="${escape(name)}"${draft.tier === name ? ' selected' : ''}>${escape(title(name))} · ${escape(xp)} XP</option>`).join('')}</select></label>
      </div>
      <div class="preview" id="report-preview" ${preview ? '' : 'hidden'} aria-live="polite">${preview ? previewText : ''}</div>
      <div class="actions report-actions"><button type="submit" class="button primary">${icon('quill')} Preview report</button>${confirmed ? button('record-report', 'Confirm award', {className: 'gold-button', svg: 'check'}) : ''}</div>
    </form>`, {id: 'report-panel', caption: 'Record an activity to earn permanent training.'});
}

function pendingPanel(entries) {
  return panel('Reports to review', `<div class="list">${entries.map(entry => `
    <div class="list-row"><div><strong>${escape(entry.text)}</strong><p>${escape(entry.reason || entry.preview?.reason || 'An activity and effort tier may be needed.')}</p></div>${button('review-report', 'Review', {id: entry.id, className: 'small ghost'})}</div>`).join('')}</div>`);
}

function activityRow(entry) {
  const xp = entry.xp ?? entry.training_xp ?? entry.award?.xp ?? entry.preview?.xp;
  const template = templates().find(item => item.id === entry.template_id);
  const status = entry.status || entry.interpretation_status;
  return `<div class="list-row"><span class="list-icon">${icon('leaf')}</span><div class="row-grow"><strong>${escape(entry.text || template?.name || 'Activity report')}</strong><p>${escape([template?.name, title(entry.tier), when(entry.occurred_at || entry.created_at)].filter(Boolean).join(' · '))}</p></div>${status === 'confirmed' || xp > 0 ? tag('+' + fmt(xp) + ' XP', 'gold') : tag(title(status || 'Recorded'))}</div>`;
}

function recentPanel() {
  const recent = activities().slice(-3).reverse();
  return panel('Recent activity', recent.length ? `<div class="list">${recent.map(activityRow).join('')}</div>` : empty('quill', 'Nothing recorded yet', 'Your confirmed activity will appear here.'), {action: link('chronicle', 'Chronicle')});
}

function commitmentPanel() {
  const reconciliations = state.reconciliation || [];
  const all = commitments();
  const ordered = [...all.filter(item => !item.settled && !item.settled_day), ...all.filter(item => item.settled || item.settled_day).reverse()];
  const relevantDays = [...new Set(ordered.filter(item => !item.settled && !item.settled_day).map(item => item.day || item.game_day || item.deadline_day).filter(Boolean))].sort();
  const next = relevantDays[0];
  return panel('Commitments', `
    ${reconciliations.length ? `<div class="inline-banner warning">${icon('clock')}<div><strong>Reconciliation due</strong><p>${reconciliations.map(item => escape(dayLabel(item.day))).join(', ')}. Review outstanding outcomes before travel resumes.</p></div></div>` : ''}
    ${ordered.length ? `<div class="list commitments-list">${ordered.map(commitmentRow).join('')}</div>` : empty('clock', 'No commitments yet', 'Add a promise with a deadline and stake.')}
    <details id="add-commitment" class="disclosure">
      <summary>${icon('plus')} Add commitment</summary>
      <form id="commitment-form">
        <label>What will you complete?<input name="title" type="text" maxlength="180" required placeholder="E.g. Read for 20 minutes"></label>
        <div class="form-grid">
          <label>Deadline<input name="deadline" type="datetime-local" required></label>
          <label>Stake<select name="stake"><option value="1">1 · Minor</option><option value="2">2 · Important</option><option value="3">3 · Major</option></select></label>
        </div>
        <button class="button primary small" type="submit">Save commitment</button>
      </form>
    </details>
    ${all.length ? `<div class="actions settle-actions">${button('settle', next ? 'Settle ' + when(next, {month: 'short', day: 'numeric'}) : 'Settle the day', {id: next || '', className: 'small ghost'})}${next && next === state.game_day ? button('early-settle', 'Close day early', {id: next, className: 'small ghost'}) : ''}</div>` : ''}
    `, {caption: 'Only explicit promises affect Strain.'});
}

function commitmentRow(entry) {
  const status = entry.status || 'unknown';
  const settled = entry.settled || entry.settled_day;
  const day = entry.day || entry.game_day || entry.deadline_day;
  const reconciling = (state.reconciliation || []).some(item => item.commitment_ids?.includes(entry.id));
  const grace = entry.grace_expires_at ? ' · Grace until ' + when(entry.grace_expires_at) : '';
  return `<div class="commitment-row"><div><strong>${escape(entry.title)}</strong><p>${escape(when(entry.deadline) + ' · Stake ' + entry.stake + (status === 'unknown' ? grace : ''))}</p></div>
    <form class="commitment-outcome" data-id="${escape(entry.id)}"><label><span class="sr-only">Outcome for ${escape(entry.title)}</span><select name="status"><option value="">${escape(statusLabels[status] || title(status))}${settled ? ' · Settled' : ''}</option>${['completed', 'missed', 'neutral', 'unknown'].filter(value => value !== status).map(value => `<option value="${value}">${statusLabels[value]}</option>`).join('')}</select></label><button class="button small ghost" type="submit">Save</button></form>
    ${reconciling && day ? `<p class="muted">Ready for reconciliation · ${escape(dayLabel(day))}</p>` : ''}</div>`;
}

function todayTrail() {
  const expedition = activeExpedition();
  const next = state.travel?.next_node;
  return panel('The road ahead', `<div class="trail-summary">
    <span class="empty-icon">${icon('compass')}</span><div><strong>${escape(expedition ? next?.name || 'Mosswake trail' : 'Mosswake')}</strong>
    <p>${escape(state.travel?.reason || (expedition ? 'Your expedition is underway.' : 'A forest trail with a banking camp at its heart.'))}</p></div>
    </div>${link('expedition', expedition ? 'Open expedition' : 'Choose your route')}`, {style: 'trail-panel'});
}

function presentHero() {
  const hero = state.hero;
  const unlocked = state.unlocked_lineages || hero.unlocked_lineages || hero.eligible_lineages;
  return `${pageHead('Your ember', 'Training, equipment, and the shape of your growing flame.', 'Hero')}
    <div class="columns hero-columns"><div class="stack">
      <section class="portrait">
        ${heroArt()}
        <div class="portrait-info"><p class="eyebrow">Level ${fmt(hero.level)} · d${escape(hero.power_die)}</p><h2>${escape(hero.name)}</h2><p>${escape((catalog.lineages || []).find(item => item.id === hero.lineage)?.name || hero.form || 'Ember creature')}</p></div>
      </section>
      ${panel('Field loadout', Object.keys(slots).map(slot => {
        const item = equippedItem(slot);
        return `<div class="loadout-row">${gearArt(item, slot)}<div><p class="eyebrow">${title(slot)}</p><strong>${escape(item?.name || 'Empty slot')}</strong></div>${item && item.id === state.heirloom_id ? tag('Heirloom', 'gold') : item ? tag('Equipped') : ''}</div>`;
      }).join(''), {action: link('hearth', 'Manage gear')})}
    </div><div class="stack">
      ${panel('Growth', `<div class="meter-line"><strong>Level ${fmt(hero.level)}</strong><span>${fmt(hero.growth_progress ?? hero.growth_xp)} / ${fmt(hero.growth_next)} XP</span></div>${meter(hero.growth_progress ?? hero.growth_xp, hero.growth_next, 'Hero growth')}<div class="hero-substats"><div>${icon('heart')}<span>Health</span><strong>${fmt(hero.hp)} / ${fmt(hero.max_hp)}</strong></div><div>${icon('spark')}<span>Power die</span><strong>d${escape(hero.power_die)}</strong></div></div>${state.wound?.remaining ? `<p class="inline-banner warning">Wounded · ${fmt(state.wound.remaining)} victorious encounters to recover.</p>` : ''}`)}
      ${panel('Attributes', Object.entries(hero.attributes || {}).map(([key, value]) => `<div class="attribute"><span class="vital-icon moss">${icon(attrIcons[key] || 'spark')}</span><div><div class="meter-line"><strong>${escape(title(key))}</strong><span>${fmt(value.progress)} / ${fmt(value.next)} XP</span></div>${meter(value.progress, value.next, title(key) + ' XP', 'green')}</div><div class="attribute-rank">Rank ${fmt(value.rank)}<strong>${+value.modifier >= 0 ? '+' : ''}${fmt(value.modifier)}</strong></div></div>`).join(''))}
      ${(catalog.lineages || []).length ? panel('Lineages', `<div class="list">${(catalog.lineages || []).map(item => {
        const eligible = Array.isArray(unlocked) ? unlocked.includes(item.id) : item.eligible !== false;
        return `<div class="list-row"><div><strong>${escape(item.name)}</strong><p>${escape(item.description || (item.attributes || []).map(title).join(' · '))}</p></div>${hero.lineage === item.id ? tag('Selected', 'gold') : button('lineage', eligible ? 'Choose' : 'Locked', {id: item.id, className: 'small ghost', disabled: !eligible || Boolean(activeExpedition())})}</div>`;
      }).join('')}</div>`) : ''}
    </div></div>`;
}

function presentExpedition() {
  const active = activeExpedition();
  const travel = state.travel || {};
  const options = routeChoices();
  const route = options.find(item => item.id === routeSelection) || options[0];
  const shown = active || route || {};
  const latest = active || state.expeditions?.at(-1);
  const canAdvance = !travel.blocked && travel.nodes_remaining !== 0 && supplies() > 0;
  const supplyCost = travel.supplies_to_bank ?? state.supplies_needed_to_bank ?? (active ? undefined : (shown.nodes || []).findIndex(node => node.kind === 'camp') + 1);
  const status = active ? 'In the field' : state.world?.mosswake_restored ? 'Beacon restored' : 'At the waystation';
  return `${pageHead('Mosswake', 'Choose a path through the forest and restore its lantern beacon.', 'Expedition', tag(status, 'gold'))}
    <section class="region-banner"><div><p class="eyebrow">${icon('compass')} Mosswake</p><h2>${escape(active ? options.find(item => item.id === active.route_type)?.name || title(active.route_type) : 'The hollow road')}</h2><p>${escape(active ? 'Your loadout and heirloom are locked until you return.' : 'Battle through the undergrowth, negotiate passage, or read the old forest’s secrets.')}</p></div>${creatureArt('hollow-stag')}</section>
    <div class="columns">
      <div class="stack">
        ${panel(active ? 'Trail map' : 'Plan your route', `
          ${!active ? `<div class="route-picker" role="group" aria-label="Route type">${options.map(item => `<button type="button" class="route-choice" data-action="route" data-id="${escape(item.id)}" aria-pressed="${route?.id === item.id}">${icon(({combat: 'sword', diplomacy: 'spark', lore: 'book'})[item.id] || 'compass')}<strong>${escape(item.name)}</strong></button>`).join('')}</div>${route?.description ? `<p class="muted route-description">${escape(route.description)}</p>` : ''}` : ''}
          <ol class="route-map">${(shown.nodes || []).map((node, index) => nodeCard(node, index, active?.node_index)).join('')}</ol>
          ${active
            ? `<div class="actions">${button('advance', 'Advance one node', {className: 'primary', svg: 'arrow', disabled: !canAdvance})}${button('retreat', 'Retreat')}</div>`
            : `<div class="actions">${button('depart', 'Depart for Mosswake', {className: 'primary', svg: 'compass', id: route?.id, disabled: !route || state.strain >= 10 || (travel.blocked && Boolean(travel.reason)) || supplies() < 1})}</div>`}
          ${travel.reason ? `<p class="route-description muted">${escape(travel.reason)}</p>` : ''}
          `, {caption: active ? 'Encounters resolve automatically and keep a replay.' : 'One supply per node. Bank your rewards at the camp.'})}
        ${latest?.logs?.length ? panel('Encounter log', logList(latest)) : ''}
      </div>
      <div class="stack">
        ${panel('Field status', `
          <dl class="key-values">
            ${dataRow('Supplies', fmt(supplies()))}
            ${dataRow('Supplies to next bank', fmt(supplyCost))}
            ${dataRow('Travel remaining today', travel.nodes_remaining === undefined ? '—' : fmt(travel.nodes_remaining) + (travel.nodes_remaining === 1 ? ' node' : ' nodes'))}
            ${dataRow('Health', fmt(active?.hp ?? state.hero.hp) + ' / ' + fmt(active?.max_hp ?? state.hero.max_hp))}
            ${dataRow('Strain', fmt(state.strain) + ' / 10')}
            ${active ? dataRow('Unbanked Adventure XP', fmt(active.provisional_xp)) + dataRow('Unbanked loot', fmt(active.provisional_loot?.length ?? 0)) : ''}
          </dl>
          ${meter(active?.hp ?? state.hero.hp, active?.max_hp ?? state.hero.max_hp, 'Field health', 'red')}`, {caption: 'Rewards become permanent when banked.'})}
        ${rewardPanel()}
        ${panel('Travel settings', `
          <form id="settings-form">
            <label class="checkbox"><input type="checkbox" name="auto_advance"${state.settings?.auto_advance ? ' checked' : ''}> Enable queued travel</label>
            <label>Strain rule<select name="strain_mode"><option value="first_hit"${state.settings?.strain_mode === 'first_hit' ? ' selected' : ''}>First landed hit</option><option value="per_hit"${state.settings?.strain_mode === 'per_hit' ? ' selected' : ''}>Every hit</option></select></label>
            <div class="actions"><button class="button small ghost" type="submit">Save settings</button>${active && state.settings?.auto_advance ? button('auto-advance', 'Run queued travel', {className: 'small ghost', disabled: !canAdvance}) : ''}</div>
          </form>`)}
      </div>
    </div>`;
}

function nodeCard(node, index, current) {
  const completed = current !== undefined && index < current;
  const upcoming = current !== undefined && index === current;
  return `<li class="route-node${completed ? ' done' : ''}${upcoming ? ' current' : ''}">
    <span class="node-seal" aria-label="Node ${index + 1}">${completed ? icon('check') : index + 1}</span>
    ${creatureArt(node.art)}
    <div><div class="node-title"><strong>${escape(node.name || title(node.kind))}</strong>${upcoming ? tag('Next', 'gold') : ''}</div>
    <p>${escape(node.description || title(node.kind))}</p>
    <div class="tags">${node.attribute && node.dc ? tag(title(node.attribute) + ' DC ' + node.dc) : ''}${node.xp ? tag(node.xp + ' Adventure XP', 'gold') : ''}</div>
    ${node.failure ? `<p class="node-risk">${escape(node.failure)}</p>` : ''}</div>
  </li>`;
}

function rewardPanel() {
  const rewards = state.rewards || [];
  if (!rewards.length) return '';
  return panel('Choose a reward', `<div class="list">${rewards.flatMap(reward => reward.options || []).map(item => `
    <div class="list-row">${gearArt(item)}<div class="row-grow"><strong>${escape(item.name)}</strong><p>${escape(title(item.rarity) + ' · ' + title(item.slot))}</p></div>${button('choose-loot', 'Claim', {id: item.id, className: 'small gold-button'})}</div>`).join('')}</div>`);
}

function gearDescription(item) {
  const description = [item.description || '', item.check_bonus !== undefined ? 'Check ' + (item.check_bonus >= 0 ? '+' : '') + item.check_bonus : '', item.power !== undefined ? 'Power ' + (item.power >= 0 ? '+' : '') + item.power : ''];
  return description.filter(Boolean).join(' · ');
}

function presentHearth() {
  const active = activeExpedition();
  const inventory = items().filter(item => tabFilter === 'all' || item.slot === tabFilter);
  const materials = state.materials || {};
  const recipes = (catalog.items || []).filter(item => item.craftable !== false && !item.starter);
  const recoverable = (catalog.items || []).filter(item => item.starter && !items().some(owned => owned.key === item.key && owned.location !== 'lost'));
  return `${pageHead('The workshop', 'Keep your gear safe, choose an heirloom, and put spare materials to work.', 'Hearth')}
    <div class="columns">
      <div class="stack">
        ${panel('Inventory', `
          <div class="filter-row" role="group" aria-label="Filter equipment">${['all', ...Object.keys(slots)].map(slot => `<button type="button" class="chip" data-action="filter" data-id="${slot}" aria-pressed="${slot === tabFilter}">${title(slot)}</button>`).join('')}</div>
          ${inventory.length ? `<div class="gear-grid">${inventory.map(item => inventoryCard(item, active)).join('')}</div>` : empty('supply', 'No gear in this slot', 'Find new equipment on the trail or craft it at the workshop.')}
          `, {caption: active ? 'Field equipment is locked until you return.' : 'Mark one equipped item as a protected heirloom.'})}
        ${recoverable.length ? panel('Recover starter gear', `<div class="list">${recoverable.map(item => `<div class="list-row">${gearArt(item)}<div class="row-grow"><strong>${escape(item.name)}</strong><p>Free replacement</p></div>${button('recover-starter', 'Recover', {id: item.key, className: 'small ghost', disabled: Boolean(active)})}</div>`).join('')}</div>`) : ''}
      </div>
      <div class="stack">
        ${panel('Crafting bench', `
          <dl class="key-values">${Object.entries(materials).map(([rarity, quantity]) => dataRow(title(rarity) + ' scraps', fmt(quantity))).join('')}</dl>
          ${recipes.length ? `<form id="craft-form"><label>Choose a recipe<select name="key" required><option value="">Select gear</option>${recipes.map(item => `<option value="${escape(item.key)}">${escape(item.name)} · ${escape(title(item.rarity))}</option>`).join('')}</select></label><button class="button primary small" type="submit"${active ? ' disabled' : ''}>Craft item</button></form><p class="muted crafting-note">Recipes cost five scraps of the item’s rarity.</p>` : ''}
        `)}
        ${rewardPanel()}
      </div>
    </div>`;
}

function inventoryCard(item, active) {
  const isEquipped = equipped()[item.slot] === item.id;
  const isHeirloom = state.heirloom_id === item.id;
  const unavailable = ['lost', 'salvaged', 'provisional'].includes(item.location);
  return `<article class="gear-card">
    ${gearArt(item)}
    <div><p class="eyebrow">${escape(title(item.rarity))} · ${escape(title(item.slot))}</p><h3>${escape(item.name)}</h3><p class="gear-description">${escape(gearDescription(item))}</p></div>
    <div class="tags">${isHeirloom ? tag('Heirloom', 'gold') : ''}${isEquipped ? tag('Equipped', 'green-tag') : tag(title(item.location || 'Banked'))}</div>
    ${unavailable ? '' : `<div class="actions">
      ${!isEquipped ? button('equip', 'Equip', {id: item.id, className: 'small ghost', disabled: Boolean(active)}) : ''}
      ${isEquipped && !isHeirloom ? button('heirloom', 'Set heirloom', {id: item.id, className: 'small ghost', disabled: Boolean(active)}) : ''}
      ${!isEquipped && !item.starter ? button('salvage', 'Salvage', {id: item.id, className: 'small ghost', disabled: Boolean(active)}) : ''}
    </div>`}
  </article>`;
}

function dataRow(key, value) {
  return `<div><dt>${escape(key)}</dt><dd>${escape(value)}</dd></div>`;
}

function logList(expedition) {
  return `<div class="list">${expedition.logs.map((log, index) => `<div class="list-row">
    <span class="list-icon">${icon(log.kind === 'camp' ? 'hearth' : 'compass')}</span><div class="row-grow"><strong>${escape(logTitle(log))}</strong><p>${escape(logSummary(log))}</p></div>
    ${button('replay', 'Replay', {id: expedition.id + ':' + index, className: 'small ghost'})}</div>`).join('')}</div>`;
}

function logTitle(log) {
  return log.node_name || log.node?.name || log.name || log.enemy || title(log.kind || log.outcome || 'Encounter');
}

function logSummary(log) {
  if (typeof log.summary === 'string') return log.summary;
  const parts = [log.outcome || log.result || log.status];
  if (log.xp !== undefined) parts.push(fmt(log.xp) + ' Adventure XP');
  if (log.hp_after !== undefined) parts.push(fmt(log.hp_after) + ' HP after encounter');
  return parts.filter(value => typeof value === 'string').map(title).join(' · ');
}

function presentChronicle() {
  const records = archive();
  const transport = monitoring?.transport || health?.monitoring?.transport;
  const history = state.history || [];
  const settlements = state.settlements || [];
  return `${pageHead('The chronicle', 'Review your training, past expeditions, and the local save.', 'Chronicle')}
    <div class="columns"><div class="stack">
      ${panel('Activity ledger', activities().length ? `<div class="list">${activities().slice().reverse().map(activityRow).join('')}</div>` : empty('quill', 'No activity recorded', 'Reports appear here with their training awards.', link('today', 'Record activity')))}
      ${panel('Expeditions', records.length ? records.map(expedition => `<details class="log-disclosure"><summary>${escape(title(expedition.route_type))} · ${escape(statusLabels[expedition.status] || title(expedition.status))}</summary>${expedition.logs?.length ? logList(expedition) : '<p class="muted">No encounters recorded.</p>'}</details>`).join('') : empty('compass', 'No expeditions yet', 'The encounters you resolve can be replayed here.'))}
      ${settlements.length ? panel('Settlements', `<div class="list">${settlements.slice().reverse().map(entry => `<div class="list-row"><div><strong>${escape(dayLabel(entry.day))}</strong><p>${escape(['Completed: ' + fmt(entry.completed?.length ?? entry.completed), 'Missed stakes: ' + fmt(entry.missed_stakes ?? entry.missed), 'Strain: ' + fmt(entry.strain_before) + ' → ' + fmt(entry.strain_after)].join(' · '))}</p></div></div>`).join('')}</div>`) : ''}
      ${history.length ? panel('Save history', `<details class="log-disclosure"><summary>View ${history.length} recorded events</summary><div class="list">${history.slice().reverse().map(historyRow).join('')}</div></details>`) : ''}
    </div><div class="stack">
      ${panel('Save management', `
        <a href="/api/export" download class="button primary">${icon('book')} Export save</a>
        <form id="import-form" class="save-form"><label>Import reports<input type="file" name="file" accept=".json,application/json" required></label><p class="muted">Choose a JSON report file with a reports array.</p><button type="submit" class="button ghost small">Import reports</button></form>
        <form id="restore-form" class="save-form"><label>Restore a save<input type="file" name="file" accept=".json,application/json" required></label><p class="muted">Restoring replaces your current progress with the selected save.</p><button type="submit" class="button ghost small">Restore save</button></form>`)}
      ${panel('Local health', `
        <dl class="key-values">
          ${dataRow('Save status', title(health?.status || 'Connected'))}
          ${dataRow('Report transport', title(transport?.status || 'Local only'))}
          ${dataRow('Last successful import', when(monitoring?.last_successful_import))}
          ${dataRow('Last transport attempt', when(transport?.last_attempt_at))}
          ${transport?.last_error ? dataRow('Last transport error', transport.last_error) : ''}
          ${dataRow('Reports awaiting review', fmt(monitoring?.reports?.pending ?? pendingReports().length))}
          ${dataRow('Oldest pending report', when(monitoring?.oldest_pending_report))}
          ${dataRow('Late reports', fmt(monitoring?.late_report_count))}
          ${dataRow('Last settled day', monitoring?.last_settled_day ? dayLabel(monitoring.last_settled_day) : '—')}
          ${dataRow('Next node', title(monitoring?.next_node?.name || (typeof monitoring?.next_node === 'string' ? monitoring.next_node : '') || state.travel?.next_node?.name || '—'))}
          ${dataRow('Travel delay', monitoring?.delay_reason || state.travel?.reason || '—')}
          ${dataRow('Last backup', when(monitoring?.last_backup))}
          ${dataRow('Last verified restore', when(monitoring?.last_verified_restore))}
        </dl>${button('health', 'Refresh health', {className: 'small ghost'})}`)}
      </div>
    </div>`;
}

function historyRow(entry) {
  return `<div class="list-row"><div class="row-grow"><strong>${escape(entry.label || title(entry.type || entry.kind || 'Save event'))}</strong><p>${escape([entry.text || entry.message, when(entry.at || entry.timestamp || entry.created_at)].filter(Boolean).join(' · '))}</p></div></div>`;
}

function showReplay(id) {
  const split = id.lastIndexOf(':');
  const record = archive().find(expedition => expedition.id === id.slice(0, split))?.logs?.[Number(id.slice(split + 1))];
  if (!record) return;
  document.querySelector('#replay-title').textContent = logTitle(record);
  const rows = record.rounds || record.turns || record.steps || record.events || record.rolls || [];
  replayFrames = (Array.isArray(rows) ? rows : []).map(frame => typeof frame === 'string' ? {text: frame} : frame);
  replayIndex = 0;
  drawReplay(record);
  replayDialog.showModal();
}

function drawReplay(record = replayDialog.record) {
  replayDialog.record = record;
  const body = document.querySelector('#replay-body');
  const frame = replayFrames[replayIndex];
  body.innerHTML = `
    <p class="replay-summary">${escape(logSummary(record))}</p>
    ${replayFrames.length ? `
      <section class="replay-frame"><h3>${escape(frame.text ? 'Step ' + (replayIndex + 1) : 'Round ' + (frame.round ?? replayIndex + 1))}</h3>${frame.text ? `<p>${escape(frame.text)}</p>` : detailsTable(frame)}</section>
      <div class="replay-controls">
        ${button('replay-prev', 'Previous', {className: 'small ghost', disabled: replayIndex === 0})}
        <span>${replayIndex + 1} / ${replayFrames.length}</span>
        ${button('replay-next', 'Next', {className: 'small ghost', disabled: replayIndex === replayFrames.length - 1})}
      </div>` : detailsTable(record)}
    ${replayFrames.length ? `<details class="log-disclosure"><summary>Encounter details</summary>${detailsTable(record, new Set(['rounds', 'turns', 'steps', 'events', 'rolls']))}</details>` : ''}`;
}

function detailsTable(value, excluded = new Set()) {
  if (value === null || value === undefined) return '—';
  if (Array.isArray(value)) return value.length ? '<ul class="replay-list">' + value.map(entry => '<li>' + detailsTable(entry) + '</li>').join('') + '</ul>' : '—';
  if (typeof value !== 'object') return escape(typeof value === 'boolean' ? (value ? 'Yes' : 'No') : value);
  return `<dl class="replay-values">${Object.entries(value).filter(([key]) => !excluded.has(key)).map(([key, entry]) => `<div><dt>${escape(title(key))}</dt><dd>${detailsTable(entry)}</dd></div>`).join('')}</dl>`;
}

function setConnection(ok) {
  connection.innerHTML = '<span></span>' + (ok ? 'Save connected' : 'Save unavailable');
  connection.classList.toggle('offline', !ok);
}

function cleanDraft() {
  draft = {text: '', template_id: '', tier: '', id: '', preview: null};
}

function render(moveFocus = false) {
  if (location.hash !== '#main') page = pages.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'today';
  document.querySelectorAll('[data-page]').forEach(node => {
    if (node.dataset.page === page) node.setAttribute('aria-current', 'page');
    else node.removeAttribute('aria-current');
  });
  if (!state || !catalog) return;
  view.innerHTML = ({today: presentToday, hero: presentHero, expedition: presentExpedition, hearth: presentHearth, chronicle: presentChronicle})[page]();
  document.querySelector('#game-version').textContent = state.rules_version ? 'Rules ' + state.rules_version : '';
  document.title = labels[page][0] + ' · Emberbound';
  if (moveFocus) view.querySelector('h1')?.focus({preventScroll: true});
}

async function api(path, body) {
  const options = body === undefined
    ? {cache: 'no-store'}
    : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  let response;
  try { response = await fetch('/api/' + path, options); }
  catch { throw new Error('Could not reach the local Emberbound server. Check that it is running and try again.'); }
  let data;
  try { data = await response.json(); }
  catch { throw new Error('The local server returned an unreadable response.'); }
  if (!response.ok) {
    const error = new Error(data.error || 'The server could not complete the request.');
    error.status = response.status;
    throw error;
  }
  return data;
}

function update(data) {
  state = data.state || state;
  catalog = data.catalog || catalog;
  monitoring = data.monitoring || state?.monitoring || monitoring;
}

async function loadGame() {
  try {
    update(await api('state'));
    setConnection(true);
    render();
  } catch (error) {
    setConnection(false);
    view.innerHTML = `<div class="initial-state"><span class="loading-spark" aria-hidden="true">✦</span><h1>Save unavailable</h1><p>${escape(error.message)}</p>${button('load', 'Try again', {className: 'primary'})}</div>`;
  }
}

function notify(message, error = false) {
  clearTimeout(noticeTimer);
  notice.textContent = message;
  notice.hidden = false;
  notice.classList.toggle('error', error);
  noticeTimer = setTimeout(() => { notice.hidden = true; }, error ? 9500 : 4500);
}

async function run(work, trigger) {
  if (busy) return;
  busy = true;
  if (trigger) trigger.disabled = true;
  try { await work(); }
  catch (error) { notify(error.message, true); }
  finally {
    busy = false;
    if (trigger?.isConnected) trigger.disabled = false;
  }
}

async function send(type, data = {}) {
  const fingerprint = JSON.stringify({type, ...data});
  if (lastCommand?.fingerprint !== fingerprint) lastCommand = {fingerprint, id: crypto.randomUUID()};
  try {
    const result = await api('command', {command_id: lastCommand.id, type, ...data});
    lastCommand = null;
    update(result);
    return result.result;
  } catch (error) {
    if (error.status) lastCommand = null;
    throw error;
  }
}

function ask(titleText, body, label) {
  document.querySelector('#confirm-title').textContent = titleText;
  document.querySelector('#confirm-text').textContent = body;
  document.querySelector('#confirm-button').textContent = label;
  confirmDialog.returnValue = 'cancel';
  confirmDialog.showModal();
  return new Promise(resolve => confirmDialog.addEventListener('close', () => resolve(confirmDialog.returnValue === 'confirm'), {once: true}));
}

function reportPayload() {
  return {text: draft.text.trim(), ...(draft.template_id ? {template_id: draft.template_id} : {}), ...(draft.tier ? {tier: draft.tier} : {})};
}

function syncDraft() {
  const form = document.querySelector('#report-form');
  if (!form) return;
  const values = new FormData(form);
  draft.text = values.get('text');
  draft.template_id = values.get('template_id');
  draft.tier = values.get('tier');
}

async function handleReport() {
  syncDraft();
  const requested = reportPayload();
  const data = await api('preview', requested);
  syncDraft();
  if (JSON.stringify(requested) !== JSON.stringify(reportPayload())) return;
  draft.preview = data.preview;
  render();
  view.querySelector(draft.preview?.status === 'confirmed' ? '[data-action="record-report"]' : '#template-options')?.focus({preventScroll: true});
}

async function recordReport() {
  if (draft.preview?.status !== 'confirmed') return;
  const payload = {
    ...reportPayload(),
    template_id: draft.preview.template_id,
    tier: draft.preview.tier,
  };
  if (draft.id) payload.id = draft.id;
  const result = await send(draft.id ? 'resolve_activity' : 'record_activity', payload);
  cleanDraft();
  render();
  notify(result?.status === 'pending' ? 'Report saved for review.' : 'Training award recorded.');
}

async function fileObject(file) {
  if (!file || file.size === 0) throw new Error('Choose a JSON file first.');
  try { return JSON.parse(await file.text()); }
  catch { throw new Error('That file is not valid JSON.'); }
}

function commandMessage(result, fallback) {
  return typeof result?.message === 'string' ? result.message : fallback;
}

async function actionFor(action, id) {
  if (action === 'load') return loadGame();
  if (action === 'health') {
    health = await api('health');
    if (health.monitoring) monitoring = health.monitoring;
    render();
    notify('Local health refreshed.');
    return;
  }
  if (action === 'record-report') return recordReport();
  if (action === 'cancel-report') {
    cleanDraft();
    return render();
  }
  if (action === 'review-report') {
    const entry = pendingReports().find(item => item.id === id);
    if (!entry) return;
    draft = {text: entry.text || '', template_id: entry.template_id || '', tier: entry.tier || '', id, preview: null};
    render();
    document.querySelector('#report-text')?.focus();
    return;
  }
  if (action === 'route' || action === 'filter') {
    if (action === 'route') routeSelection = id;
    else tabFilter = id;
    render();
    [...view.querySelectorAll('[data-action="' + action + '"]')].find(node => node.dataset.id === id)?.focus({preventScroll: true});
    return;
  }
  if (action === 'replay') return showReplay(id);
  if (action === 'replay-next' || action === 'replay-prev') {
    replayIndex += action === 'replay-next' ? 1 : -1;
    drawReplay();
    (replayDialog.querySelector('[data-action="' + action + '"]:enabled') || replayDialog.querySelector('.replay-controls button:enabled'))?.focus();
    return;
  }
  if (action === 'retreat' && !await ask('Retreat to the hearth?', 'You’ll forfeit unbanked rewards. Your banked gear and equipped items will stay with you.', 'Retreat')) return;
  if (action === 'salvage' && !await ask('Salvage this item?', 'The item will be dismantled into crafting scraps.', 'Salvage')) return;
  if (action === 'early-settle' && !await ask('Close this day early?', 'Confirmed outcomes will settle together. The day can only close once all outcomes are known.', 'Close day')) return;
  const commands = {
    depart: ['depart', {route_type: id}, 'Expedition prepared.'],
    advance: ['advance', {}, 'Encounter resolved.'],
    'auto-advance': ['auto_advance', {}, 'Queued travel resolved.'],
    retreat: ['retreat', {}, 'Returned to the hearth.'],
    settle: ['settle_day', id ? {day: id} : {}, 'Settlement recorded.'],
    'early-settle': ['settle_day', {day: id, early: true}, 'Settlement recorded.'],
    equip: ['equip', {id}, 'Gear equipped.'],
    salvage: ['salvage', {id}, 'Item salvaged.'],
    heirloom: ['heirloom', {id}, 'Heirloom selected.'],
    lineage: ['lineage', {id}, 'Lineage selected.'],
    'choose-loot': ['choose_loot', {id}, 'Reward banked.'],
    'recover-starter': ['recover_starter', {key: id}, 'Starter gear recovered.'],
  };
  if (!Object.hasOwn(commands, action)) return;
  const [type, payload, success] = commands[action];
  const result = await send(type, payload);
  render();
  notify(commandMessage(result, success));
}

document.addEventListener('click', event => {
  const target = event.target.closest('[data-action]');
  if (!target) return;
  run(() => actionFor(target.dataset.action, target.dataset.id), target);
});

document.addEventListener('input', event => {
  if (!event.target.closest('#report-form')) return;
  syncDraft();
  if (!draft.preview) return;
  draft.preview = null;
  document.querySelector('#report-preview').hidden = true;
  document.querySelector('[data-action="record-report"]')?.remove();
});

document.addEventListener('submit', event => {
  const form = event.target;
  if (form.method === 'dialog') return;
  event.preventDefault();
  run(async () => {
    const fields = new FormData(form);
    let result, message;
    if (form.id === 'report-form') return handleReport();
    if (form.id === 'commitment-form') {
      result = await send('create_commitment', {title: fields.get('title').trim(), deadline: new Date(fields.get('deadline')).toISOString(), stake: Number(fields.get('stake'))});
      message = 'Commitment saved.';
    } else if (form.classList.contains('commitment-outcome')) {
      const status = fields.get('status');
      if (!status) return;
      result = await send('resolve_commitment', {id: form.dataset.id, status});
      message = 'Outcome updated.';
    } else if (form.id === 'craft-form') {
      result = await send('craft', {key: fields.get('key')});
      message = 'Item crafted.';
    } else if (form.id === 'settings-form') {
      result = await send('update_settings', {auto_advance: fields.get('auto_advance') === 'on', strain_mode: fields.get('strain_mode')});
      message = 'Travel settings saved.';
    } else if (form.id === 'import-form') {
      const imported = await fileObject(fields.get('file'));
      const body = Array.isArray(imported) ? {reports: imported} : imported;
      if (!Array.isArray(body?.reports)) throw new Error('Choose a file containing a reports array.');
      const response = await api('import', body);
      update(response);
      result = response.result;
      message = 'Report file processed.';
    } else if (form.id === 'restore-form') {
      const backupText = await fields.get('file').text();
      if (!await ask('Replace your local save?', 'The selected backup will replace your current progress. A successful restore opens the imported game state.', 'Restore save')) return;
      const response = await api('restore', {backup_json: backupText});
      update(response);
      cleanDraft();
      lastCommand = null;
      result = response.result;
      message = 'Save restored and verified.';
    } else return;
    render();
    notify(commandMessage(result, message));
  }, event.submitter);
});

window.addEventListener('hashchange', () => {
  if (location.hash === '#main') return;
  render(true);
  window.scrollTo(0, 0);
});
loadGame();
