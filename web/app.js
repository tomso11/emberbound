'use strict';

const view = document.querySelector('#view');
const notice = document.querySelector('#notice');
const connection = document.querySelector('#connection');
const confirmDialog = document.querySelector('#confirm-dialog');
const replayDialog = document.querySelector('#replay-dialog');
const postponeDialog = document.querySelector('#postpone-dialog');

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
const pendingCommands = new Map();
let providers = [];
let draft = {text: '', provider: 'local', model: '', rows: null, saving: null};
let review = null;
let rulingEdit = null;
let rulingFilter = {disagreements: false, category: 'all'};
let exampleEdit = null;
let showExamples = false;
let commitmentDraft = {description: '', title: '', deadline: '', stake: '1', notes: [], open: false};
let postponing = null;
let saveRevision;
let displayedRevision;
let hosted = false;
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

function icon(name) {
  const sprite = ['compass', 'hearth', 'book', 'satchel'].includes(name) ? '/assets/insignia.svg' : '';
  return `<svg class="icon" aria-hidden="true"><use href="${sprite}#${name}"/></svg>`;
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

function panel(label, content, {id = '', action = '', caption = '', style = '', mark = ''} = {}) {
  const emblem = mark ? `<svg class="insignia" aria-hidden="true"><use href="/assets/insignia.svg#${mark}"/></svg>` : '';
  return `<section class="panel ${style}"${id ? ` id="${id}"` : ''}><header class="panel-header"><div><h2>${emblem}${label}</h2>${caption ? `<p>${caption}</p>` : ''}</div>${action}</header>${content}</section>`;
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
  const other = activities().filter(item => item.template_id === 'other');
  const pending = pendingReports().filter(item => item.template_id !== 'other');
  const reportTotal = activities().filter(item => item.status === 'confirmed').length;
  return `
    <section class="welcome">
      <div class="welcome-copy">
        <p class="eyebrow">${icon('pin')} Mosswake Waystation</p>
        <h1 tabindex="-1">The hearth<br> awaits.</h1>
        <p>Small deeds kindle the ember. Carry it into the wilds of Mosswake.</p>
        <a href="#expedition" class="button primary">${active ? 'Return to the trail' : 'Explore Mosswake'} ${icon('arrow')}</a>
      </div>
      <div class="welcome-frame">
        ${heroArt()}
        <a href="#hero" class="hero-caption"><strong>${escape(hero.name)}</strong><small>Level ${fmt(hero.level)} · d${escape(hero.power_die)}</small>${icon('arrow')}</a>
      </div>
    </section>
    <section class="vitals" aria-label="Game progress">
      <div class="vital"><span class="resource pack" aria-hidden="true"></span><div><h2>Supplies <strong>${fmt(supplies())}</strong></h2><small>${fmt(state.supply_progress)} / 40 XP to next supply</small></div></div>
      <div class="vital"><span class="resource acorn" aria-hidden="true"></span><div><h2>Training XP <strong>${fmt(state.training_xp)}</strong></h2><small>${reportTotal} confirmed ${reportTotal === 1 ? 'report' : 'reports'}</small></div></div>
      <div class="vital"><span class="resource fire" aria-hidden="true"></span><div><h2>Strain <strong>${fmt(state.strain)} <small>/ 10</small></strong></h2><small>${state.strain >= 10 ? 'Travel blocked' : state.strain < 3 ? 'Normal conditions' : 'Elevated danger'}</small></div></div>
    </section>
    <div class="columns today-columns">
      <div class="stack">
        ${reportPanel()}
        ${pending.length ? pendingPanel(pending) : ''}
        ${otherPanel(other)}
        ${recentPanel()}
      </div>
      <div class="stack">
        ${commitmentPanel()}
        ${todayTrail()}
      </div>
    </div>`;
}

function categoryOptions(value, includeOther = true) {
  return templates().filter(item => includeOther || item.id !== 'other').map(item =>
    `<option value="${escape(item.id)}"${value === item.id ? ' selected' : ''}>${escape(item.name)}</option>`).join('');
}

function tierOptions(value, includeUnknown = true) {
  return (includeUnknown ? '<option value="">Needs review</option>' : '') + Object.entries(catalog.tiers || {}).map(([name, xp]) =>
    `<option value="${name}"${value === name ? ' selected' : ''}>${escape(title(name))} · ${escape(xp)} XP</option>`).join('');
}

function statusOptions(value) {
  return ['completed', 'partial', 'missed', 'unknown'].map(status =>
    `<option value="${status}"${(value || 'completed') === status ? ' selected' : ''}>${escape(title(status))}</option>`).join('');
}

function activityFields(entry, {includeStatus = false} = {}) {
  return `<label>Activity<input name="text" type="text" maxlength="2000" value="${escape(entry.text)}" required></label>
    <div class="form-grid">
      <label>Category<select name="template_id">${categoryOptions(entry.template_id || 'other')}</select></label>
      <label>Effort<select name="tier">${tierOptions(entry.tier)}</select></label>
      ${includeStatus ? `<label>Status<select name="status">${statusOptions(entry.status || entry.report_status)}</select></label>` : ''}
    </div>
    <label class="checkline"><input name="save_example" type="checkbox"${entry.save_example ? ' checked' : ''}> Save these labels as a classification example</label>`;
}

function reportPanel() {
  const provider = providers.find(item => item.id === draft.provider);
  return panel('Daily activities', `
    <form id="report-form">
      <fieldset ${draft.saving || draft.rows ? 'disabled' : ''}>
        <label for="report-text">One activity per line</label>
        <textarea id="report-text" name="text" required rows="5" maxlength="81920" placeholder="Read a chapter&#10;Went for a walk">${escape(draft.text)}</textarea>
        <div class="form-grid">
          <label>Classifier<select name="provider">${providers.map(item => `<option value="${escape(item.id)}"${draft.provider === item.id ? ' selected' : ''}>${escape(item.name)}${item.configured ? '' : ' · setup needed'}</option>`).join('')}</select></label>
          ${provider?.id && provider.id !== 'local' ? `<label>Model<input name="model" type="text" value="${escape(draft.model)}" maxlength="150" placeholder="${escape(provider.model || 'Model ID')}"${provider.model ? '' : ' required'}></label>` : ''}
        </div>
        <p class="muted">${provider?.id && provider.id !== 'local' ? `Destination ${escape(provider.destination)}. ${provider.configured ? 'API key configured.' : 'Server setup needed.'} Preview sends these activities and your saved examples.` : 'Local preview stays on this server.'}</p>
        <button type="submit" class="button primary"${provider?.configured === false ? ' disabled' : ''}>${icon('quill')} Preview activities</button>
      </fieldset>
    </form>
    ${draft.rows ? `<form id="batch-form">
      <fieldset ${draft.saving ? 'disabled' : ''}>
        ${draft.rows.map((entry, index) => `<fieldset class="activity-review" data-row="${index}"><legend>Activity ${index + 1}</legend>${activityFields(entry)}${entry.reason ? `<p class="muted">${escape(entry.reason)}</p>` : ''}</fieldset>`).join('')}
      </fieldset>
      <div class="actions"><button class="button gold-button" type="submit">${draft.saving ? 'Retry save' : 'Save reviewed activities'}</button>${draft.saving ? '' : button('edit-activity-lines', 'Edit original lines')}</div>
      ${draft.saving ? '<p class="muted">The save response was interrupted. Retry this batch to check the result safely.</p>' : ''}
    </form>` : ''}
    ${review ? `<form id="activity-review-form"><fieldset class="activity-review"><legend>Reassign saved activity</legend>${activityFields(review, {includeStatus: true})}</fieldset><div class="actions"><button class="button primary" type="submit">Save review</button>${button('cancel-report', 'Cancel review')}</div></form>` : ''}
    ${examplesPanel()}`, {id: 'report-panel', mark: 'quill'});
}

function examplesPanel() {
  const examples = state.activity_examples || [];
  return `<details id="classification-examples" class="disclosure"${showExamples || exampleEdit ? ' open' : ''}>
    <summary>Classification examples (${examples.length})</summary>
    ${examples.length ? `<div class="list">${examples.map(entry => `<div class="list-row"><div class="row-grow"><strong>${escape(entry.text)}</strong><p>${escape(templates().find(item => item.id === entry.template_id)?.name || entry.template_id)} · ${escape(title(entry.tier))}</p></div><div class="actions">${button('edit-example', 'Edit', {id: entry.id, className: 'small ghost'})}${button('remove-example', 'Remove', {id: entry.id, className: 'small ghost'})}</div></div>`).join('')}</div>` : '<p class="muted">Add a few examples of how you label activities and effort.</p>'}
    ${exampleEdit ? `<form id="activity-example-form">
      <label>Example activity<input type="text" name="text" maxlength="2000" value="${escape(exampleEdit.text)}" required></label>
      <div class="form-grid"><label>Category<select name="template_id">${categoryOptions(exampleEdit.template_id)}</select></label><label>Effort<select name="tier">${tierOptions(exampleEdit.tier)}</select></label></div>
      <div class="actions"><button class="button primary small" type="submit">Save example</button>${button('cancel-example', 'Cancel', {className: 'small ghost'})}</div>
    </form>` : button('add-example', 'Add example', {className: 'small ghost'})}
  </details>`;
}

function otherPanel(entries) {
  return panel('Other activity review', `
    ${entries.length ? `<div class="list">${entries.map(entry => `<div class="list-row"><div class="row-grow"><strong>${escape(entry.text)}</strong><p>${escape(when(entry.occurred_at))} · ${escape(entry.tier ? title(entry.tier) : 'Effort needs review')} · 0 XP</p></div>${button('review-report', 'Reassign', {id: entry.id, className: 'small ghost'})}</div>`).join('')}</div>` : '<p class="muted">Activities saved as Other appear here.</p>'}
    <details id="add-category" class="disclosure">
      <summary>Add activity category</summary>
      <form id="category-form">
        <label>Category name<input name="name" type="text" maxlength="60" required></label>
        <div class="form-grid"><label>Trains<select name="attribute">${Object.keys(attrIcons).map(attr => `<option value="${attr}">${title(attr)}</option>`).join('')}</select></label><label>Default effort<select name="default_tier">${tierOptions('standard', false)}</select></label></div>
        <button type="submit" class="button primary small">Add category</button>
      </form>
    </details>`, {mark: 'leaf'});
}

function pendingPanel(entries) {
  return panel('Reports to review', `<div class="list">${entries.map(entry => `
    <div class="list-row"><div><strong>${escape(entry.text)}</strong><p>${escape(entry.reason || entry.preview?.reason || 'An activity and effort tier may be needed.')}</p></div>${button('review-report', 'Review', {id: entry.id, className: 'small ghost'})}</div>`).join('')}</div>`);
}

function activityRow(entry) {
  const xp = entry.xp ?? entry.training_xp ?? entry.award?.xp ?? entry.preview?.xp;
  const template = templates().find(item => item.id === entry.template_id);
  const status = entry.status || entry.interpretation_status;
  const report = entry.report_status && entry.report_status !== 'completed' ? entry.report_status : status;
  return `<div class="list-row"><span class="list-icon">${icon('leaf')}</span><div class="row-grow"><strong>${escape(entry.text || template?.name || 'Activity report')}</strong><p>${escape([template?.name, title(entry.tier), when(entry.occurred_at || entry.created_at)].filter(Boolean).join(' · '))}</p></div>${status === 'confirmed' || xp > 0 ? tag('+' + fmt(xp) + ' XP', 'gold') : tag(title(report || 'Recorded'))}</div>`;
}

function recentPanel() {
  const recent = activities().slice(-3).reverse();
  return panel('Recent activity', recent.length ? `<div class="list">${recent.map(activityRow).join('')}</div>` : empty('quill', 'Nothing recorded yet', 'Your confirmed activity will appear here.'), {mark: 'book', action: link('chronicle', 'Chronicle')});
}

function exactDeadline(value) {
  return when(value, {weekday: 'short', year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short', timeZone: state.settings.timezone});
}

function localDateLabel(value) {
  return value ? when(value + 'Z', {weekday: 'long', year: 'numeric', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'UTC'}) : 'Choose a date and time.';
}

function dueCommitments() {
  const due = commitments().filter(entry => entry.due).sort((a, b) => Date.parse(a.deadline) - Date.parse(b.deadline));
  if (!due.length) return '';
  return panel('Did you complete this?', `<div class="list">${due.map(entry => `
    <div class="list-row due-row"><div class="row-grow"><strong>${escape(entry.title)}</strong><p>${escape(exactDeadline(entry.deadline))} · Game day ${escape(dayLabel(entry.day))}</p></div>
    <div class="actions">
      ${button('commitment-completed', 'Completed', {id: entry.id, className: 'small primary'})}
      ${button('commitment-missed', 'Not completed', {id: entry.id, className: 'small ghost'})}
      ${entry.can_postpone ? button('postpone', 'Postpone', {id: entry.id, className: 'small ghost'}) : ''}
    </div></div>`).join('')}</div>`, {style: 'due-panel', mark: 'scroll'});
}

function renderDue() {
  const region = document.querySelector('#commitment-due');
  const content = dueCommitments();
  if (region.renderedContent === content) return;
  region.innerHTML = content;
  region.renderedContent = content;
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
    <details id="add-commitment" class="disclosure"${commitmentDraft.open ? ' open' : ''}>
      <summary>${icon('plus')} Add commitment</summary>
      <form id="commitment-description">
        <label>Describe your commitment<input name="description" type="text" maxlength="1000" required value="${escape(commitmentDraft.description)}" placeholder="Finish the proposal next Friday at 5 pm"></label>
        <button class="button ghost small" type="submit">Interpret description</button>
      </form>
      <form id="commitment-form">
        ${commitmentDraft.notes.length ? `<ul class="commitment-notes">${commitmentDraft.notes.map(note => `<li>${escape(note)}</li>`).join('')}</ul>` : ''}
        <label>What will you complete?<input name="title" type="text" maxlength="300" required value="${escape(commitmentDraft.title)}"></label>
        <div class="form-grid">
          <label>Deadline (${escape(state.settings.timezone)})<input name="deadline" type="datetime-local" step="1" required value="${escape(commitmentDraft.deadline)}"></label>
          <label>Stake<select name="stake" required><option value="">Choose stake</option>${['Minor', 'Important', 'Major'].map((label, index) => `<option value="${index + 1}"${Number(commitmentDraft.stake) === index + 1 ? ' selected' : ''}>${index + 1} · ${label}</option>`).join('')}</select></label>
        </div>
        <p class="muted" id="commitment-date-review">${escape(localDateLabel(commitmentDraft.deadline))} Game day changes at 4 a.m.</p>
        <button class="button primary small" type="submit">Save commitment</button>
      </form>
    </details>
    ${all.length ? `<div class="actions settle-actions">${button('settle', next ? 'Settle ' + when(next, {month: 'short', day: 'numeric'}) : 'Settle the day', {id: next || '', className: 'small ghost'})}${next && next === state.game_day ? button('early-settle', 'Close day early', {id: next, className: 'small ghost'}) : ''}</div>` : ''}
    `, {mark: 'scroll', caption: 'Only explicit promises affect Strain.'});
}

function commitmentRow(entry) {
  const status = entry.status || 'unknown';
  const settled = entry.settled || entry.settled_day;
  const day = entry.day || entry.game_day || entry.deadline_day;
  const reconciling = (state.reconciliation || []).some(item => item.commitment_ids?.includes(entry.id));
  const grace = entry.grace_expires_at && entry.due ? ' · Grace until ' + when(entry.grace_expires_at) : '';
  return `<div class="commitment-row"><div><strong>${escape(entry.title)}</strong><p>${escape(exactDeadline(entry.deadline) + ' · Stake ' + entry.stake + (status === 'unknown' ? grace : ''))}</p></div>
    <form class="commitment-outcome" data-id="${escape(entry.id)}"><label><span class="sr-only">Outcome for ${escape(entry.title)}</span><select name="status"><option value="">${escape(statusLabels[status] || title(status))}${settled ? ' · Settled' : ''}</option>${['completed', 'missed', 'neutral', 'unknown'].filter(value => value !== status).map(value => `<option value="${value}">${statusLabels[value]}</option>`).join('')}</select></label><button class="button small ghost" type="submit">Save</button></form>
    ${entry.can_postpone ? button('postpone', 'Postpone', {id: entry.id, className: 'small ghost'}) : ''}
    ${entry.reschedule_history?.length ? `<details class="deadline-history"><summary>Deadline history</summary><ul><li>Original deadline ${escape(exactDeadline(entry.original_deadline))}</li>${entry.reschedule_history.map(change => `<li>Moved to ${escape(exactDeadline(change.to_deadline))} on ${escape(exactDeadline(change.at))}</li>`).join('')}</ul></details>` : ''}
    ${reconciling && day ? `<p class="muted">Ready for reconciliation · ${escape(dayLabel(day))}</p>` : ''}</div>`;
}

function todayTrail() {
  const expedition = activeExpedition();
  const next = state.travel?.next_node;
  return panel('The road ahead', `<div class="trail-summary">
    <span class="empty-icon">${icon('compass')}</span><div><strong>${escape(expedition ? next?.name || 'Mosswake trail' : 'Mosswake')}</strong>
    <p>${escape(state.travel?.reason || (expedition ? 'Your expedition is underway.' : 'A forest trail with a banking camp at its heart.'))}</p></div>
    </div>${link('expedition', expedition ? 'Open expedition' : 'Choose your route')}`, {mark: 'trail', style: 'trail-panel'});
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
      }).join(''), {mark: 'satchel', action: link('hearth', 'Manage gear')})}
    </div><div class="stack">
      ${panel('Growth', `<div class="meter-line"><strong>Level ${fmt(hero.level)}</strong><span>${fmt(hero.growth_progress ?? hero.growth_xp)} / ${fmt(hero.growth_next)} XP</span></div>${meter(hero.growth_progress ?? hero.growth_xp, hero.growth_next, 'Hero growth')}<div class="hero-substats"><div>${icon('heart')}<span>Health</span><strong>${fmt(hero.hp)} / ${fmt(hero.max_hp)}</strong></div><div>${icon('spark')}<span>Power die</span><strong>d${escape(hero.power_die)}</strong></div></div>${state.wound?.remaining ? `<p class="inline-banner warning">Wounded · ${fmt(state.wound.remaining)} victorious encounters to recover.</p>` : ''}`, {mark: 'hero'})}
      ${panel('Attributes', Object.entries(hero.attributes || {}).map(([key, value]) => `<div class="attribute"><span class="vital-icon moss">${icon(attrIcons[key] || 'spark')}</span><div><div class="meter-line"><strong>${escape(title(key))}</strong><span>${fmt(value.progress)} / ${fmt(value.next)} XP</span></div>${meter(value.progress, value.next, title(key) + ' XP', 'green')}</div><div class="attribute-rank">Rank ${fmt(value.rank)}<strong>${+value.modifier >= 0 ? '+' : ''}${fmt(value.modifier)}</strong></div></div>`).join(''), {mark: 'stars'})}
      ${(catalog.lineages || []).length ? panel('Lineages', `<div class="list">${(catalog.lineages || []).map(item => {
        const eligible = Array.isArray(unlocked) ? unlocked.includes(item.id) : item.eligible !== false;
        return `<div class="list-row"><div><strong>${escape(item.name)}</strong><p>${escape(item.description || (item.attributes || []).map(title).join(' · '))}</p></div>${hero.lineage === item.id ? tag('Selected', 'gold') : button('lineage', eligible ? 'Choose' : 'Locked', {id: item.id, className: 'small ghost', disabled: !eligible || Boolean(activeExpedition())})}</div>`;
      }).join('')}</div>`, {mark: 'scroll'}) : ''}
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
          `, {mark: 'trail', caption: active ? 'Encounters resolve automatically and keep a replay.' : 'One supply per node. Bank your rewards at the camp.'})}
        ${latest?.logs?.length ? panel('Encounter log', logList(latest), {mark: 'book'}) : ''}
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
          ${meter(active?.hp ?? state.hero.hp, active?.max_hp ?? state.hero.max_hp, 'Field health', 'red')}`, {mark: 'light', caption: 'Rewards become permanent when banked.'})}
        ${rewardPanel()}
        ${panel('Travel settings', `
          <form id="settings-form">
            <label class="checkbox"><input type="checkbox" name="auto_advance"${state.settings?.auto_advance ? ' checked' : ''}> Enable queued travel</label>
            <label>Strain rule<select name="strain_mode"><option value="first_hit"${state.settings?.strain_mode === 'first_hit' ? ' selected' : ''}>First landed hit</option><option value="per_hit"${state.settings?.strain_mode === 'per_hit' ? ' selected' : ''}>Every hit</option></select></label>
            <div class="actions"><button class="button small ghost" type="submit">Save settings</button>${active && state.settings?.auto_advance ? button('auto-advance', 'Run queued travel', {className: 'small ghost', disabled: !canAdvance}) : ''}</div>
          </form>`, {mark: 'compass'})}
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
          ${inventory.length ? `<div class="gear-grid">${inventory.map(item => inventoryCard(item, active)).join('')}</div>` : empty('satchel', 'No gear in this slot', 'Find new equipment on the trail or craft it at the workshop.')}
          `, {mark: 'satchel', caption: active ? 'Field equipment is locked until you return.' : 'Mark one equipped item as a protected heirloom.'})}
        ${recoverable.length ? panel('Recover starter gear', `<div class="list">${recoverable.map(item => `<div class="list-row">${gearArt(item)}<div class="row-grow"><strong>${escape(item.name)}</strong><p>Free replacement</p></div>${button('recover-starter', 'Recover', {id: item.key, className: 'small ghost', disabled: Boolean(active)})}</div>`).join('')}</div>`) : ''}
      </div>
      <div class="stack">
        ${panel('Crafting bench', `
          <dl class="key-values">${Object.entries(materials).map(([rarity, quantity]) => dataRow(title(rarity) + ' scraps', fmt(quantity))).join('')}</dl>
          ${recipes.length ? `<form id="craft-form"><label>Choose a recipe<select name="key" required><option value="">Select gear</option>${recipes.map(item => `<option value="${escape(item.key)}">${escape(item.name)} · ${escape(title(item.rarity))}</option>`).join('')}</select></label><button class="button primary small" type="submit"${active ? ' disabled' : ''}>Craft item</button></form><p class="muted crafting-note">Recipes cost five scraps of the item’s rarity.</p>` : ''}
        `, {mark: 'hearth'})}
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

function latestRuling(activityId) {
  const rows = (state.ruling_log || []).filter(entry => entry.activity_id === activityId);
  return rows.length ? rows[rows.length - 1] : null;
}

function rulingLabel(row, field) {
  if (!row) return '—';
  if (field === 'template_id') return templates().find(item => item.id === row.template_id)?.name || row.template_id || 'Unassigned';
  if (field === 'tier') return row.tier ? title(row.tier) : 'Needs review';
  if (field === 'status') return title(row.status || 'completed');
  return row[field] ?? '—';
}

function rulingLogPanel() {
  const log = state.ruling_log || [];
  const categories = [{id: 'all', name: 'All categories'}, ...templates()];
  const visible = log.filter(entry => {
    if (rulingFilter.disagreements && !entry.disagreement) return false;
    if (rulingFilter.category !== 'all' && entry.ruling?.template_id !== rulingFilter.category
        && entry.proposal?.template_id !== rulingFilter.category) return false;
    return true;
  }).slice().reverse();
  const filters = `<div class="filter-row" role="group" aria-label="Ruling log filters">
      ${button('ruling-filter', rulingFilter.disagreements ? 'Showing disagreements' : 'Disagreements only', {id: 'disagreements', className: 'chip'})}
      <label class="filter-category">Category<select name="ruling-category">${categories.map(item =>
        `<option value="${escape(item.id)}"${rulingFilter.category === item.id ? ' selected' : ''}>${escape(item.name)}</option>`).join('')}</select></label>
    </div>
    <div class="actions">
      <a href="/api/ruling-log" download class="button small ghost">${icon('book')} Export JSON</a>
      <a href="/api/ruling-log.csv" download class="button small ghost">${icon('book')} Export CSV</a>
    </div>`;
  const rows = visible.length ? `<div class="list">${visible.map(entry => {
    const proposal = entry.proposal || {};
    const ruling = entry.ruling || {};
    return `<div class="list-row ruling-row${entry.disagreement ? ' disagreement' : ''}">
      <div class="row-grow">
        <strong>${escape(entry.original_text || ruling.text || 'Activity')}</strong>
        <p>${escape([title(entry.kind), title(entry.actor), when(entry.at)].filter(Boolean).join(' · '))}</p>
        <div class="ruling-compare">
          <div><span class="eyebrow">Proposed</span><p>${escape([proposal.source === 'unknown' ? 'Unknown proposal' : title(proposal.source), proposal.provider, proposal.model, rulingLabel(proposal, 'template_id'), rulingLabel(proposal, 'tier'), proposal.confidence != null ? `Confidence ${proposal.confidence}` : '', proposal.rationale].filter(Boolean).join(' · '))}</p></div>
          <div><span class="eyebrow">Ruled</span><p>${escape([rulingLabel(ruling, 'template_id'), rulingLabel(ruling, 'tier'), rulingLabel(ruling, 'status'), `${fmt(ruling.xp || 0)} XP`].join(' · '))}</p></div>
        </div>
      </div>
      <div class="actions">${entry.disagreement ? tag('Disagreement', 'warning') : tag(title(entry.kind), entry.kind === 'revision' ? 'gold' : '')}${button('edit-ruling', 'Change ruling', {id: entry.activity_id, className: 'small ghost'})}</div>
    </div>`;
  }).join('')}</div>` : empty('quill', log.length ? 'No matching rulings' : 'No rulings recorded', log.length ? 'Clear the filters to see every proposed and ruled label.' : 'Saved activities will keep the classifier proposal beside the labels you confirm.');
  const editor = rulingEdit ? `<form id="ruling-edit-form"><fieldset class="activity-review"><legend>Change ruling</legend>${activityFields(rulingEdit, {includeStatus: true})}</fieldset><div class="actions"><button class="button primary" type="submit">Save ruling</button>${button('cancel-ruling', 'Cancel', {className: 'ghost'})}</div></form>` : '';
  return panel('Ruling log', `${filters}${rows}${editor}`, {mark: 'book'});
}

function presentChronicle() {
  const records = archive();
  const transport = monitoring?.transport || health?.monitoring?.transport;
  const history = state.history || [];
  const settlements = state.settlements || [];
  return `${pageHead('The chronicle', 'Review your training, past expeditions, and the save.', 'Chronicle')}
    <div class="columns"><div class="stack">
      ${panel('Activity ledger', activities().length ? `<div class="list">${activities().slice().reverse().map(entry => `${activityRow(entry)}<div class="actions ledger-actions">${button('edit-ruling', 'Change ruling', {id: entry.id, className: 'small ghost'})}</div>`).join('')}</div>` : empty('quill', 'No activity recorded', 'Reports appear here with their training awards.', link('today', 'Record activity')), {mark: 'book'})}
      ${rulingLogPanel()}
      ${panel('Expeditions', records.length ? records.map(expedition => `<details class="log-disclosure"><summary>${escape(title(expedition.route_type))} · ${escape(statusLabels[expedition.status] || title(expedition.status))}</summary>${expedition.logs?.length ? logList(expedition) : '<p class="muted">No encounters recorded.</p>'}</details>`).join('') : empty('compass', 'No expeditions yet', 'The encounters you resolve can be replayed here.'), {mark: 'trail'})}
      ${settlements.length ? panel('Settlements', `<div class="list">${settlements.slice().reverse().map(entry => `<div class="list-row"><div><strong>${escape(dayLabel(entry.day))}</strong><p>${escape(['Completed: ' + fmt(entry.completed?.length ?? entry.completed), 'Missed stakes: ' + fmt(entry.missed_stakes ?? entry.missed), 'Strain: ' + fmt(entry.strain_before) + ' → ' + fmt(entry.strain_after)].join(' · '))}</p></div></div>`).join('')}</div>`) : ''}
      ${history.length ? panel('Save history', `<details class="log-disclosure"><summary>View ${history.length} recorded events</summary><div class="list">${history.slice().reverse().map(historyRow).join('')}</div></details>`) : ''}
    </div><div class="stack">
      ${panel('Save management', `
        <a href="/api/export" download class="button primary">${icon('book')} Export save</a>
        <form id="import-form" class="save-form"><label>Import reports<input type="file" name="file" accept=".json,application/json" required></label><p class="muted">Choose a JSON report file with a reports array.</p><button type="submit" class="button ghost small">Import reports</button></form>
        <form id="restore-form" class="save-form"><label>Restore a save<input type="file" name="file" accept=".json,application/json" required></label><p class="muted">Restoring replaces your current progress with the selected save.</p><button type="submit" class="button ghost small">Restore save</button></form>`, {mark: 'scroll'})}
      ${panel('Save health', `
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
        </dl>${button('health', 'Refresh health', {className: 'small ghost'})}`, {mark: 'crystal'})}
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
  connection.innerHTML = '<span></span>' + (ok ? (hosted ? 'Online save' : 'Local save') : 'Save unavailable');
  connection.classList.toggle('offline', !ok);
}

function cleanDraft() {
  draft = {...draft, text: '', rows: null, saving: null};
}

function render(moveFocus = false) {
  if (location.hash !== '#main') page = pages.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'today';
  document.querySelectorAll('[data-page]').forEach(node => {
    if (node.dataset.page === page) node.setAttribute('aria-current', 'page');
    else node.removeAttribute('aria-current');
  });
  if (!state || !catalog) return;
  displayedRevision = saveRevision;
  const date = document.querySelector('#game-day');
  date.dateTime = state.game_day;
  date.textContent = dayLabel(state.game_day);
  renderDue();
  view.innerHTML = ({today: presentToday, hero: presentHero, expedition: presentExpedition, hearth: presentHearth, chronicle: presentChronicle})[page]();
  document.querySelector('#game-version').textContent = state.rules_version ? 'Rules ' + state.rules_version : '';
  document.title = 'Emberbound';
  if (moveFocus) view.querySelector('h1')?.focus({preventScroll: true});
}

async function api(path, body) {
  const options = body === undefined
    ? {cache: 'no-store'}
    : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  let response;
  try { response = await fetch('/api/' + path, options); }
  catch { throw new Error('Could not reach Emberbound. Check your connection and try again.'); }
  let data;
  try { data = await response.json(); }
  catch { throw new Error(response.redirected ? 'Reload Emberbound to renew your sign-in.' : 'Emberbound returned an unreadable response.'); }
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
  providers = data.providers || providers;
  saveRevision = data.revision ?? saveRevision;
  hosted = data.hosted ?? hosted;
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
  try {
    showExamples = document.querySelector('#classification-examples')?.open ?? showExamples;
    commitmentDraft.open = document.querySelector('#add-commitment')?.open ?? commitmentDraft.open;
    await work();
  }
  catch (error) {
    if (error.status === 409 && hosted) {
      try {
        update(await api('state'));
        render();
      } catch {
        // Preserve the original conflict message if the refresh also fails.
      }
    }
    notify(error.message, true);
  }
  finally {
    busy = false;
    if (trigger?.isConnected) trigger.disabled = false;
  }
}

async function send(type, data = {}) {
  const fingerprint = JSON.stringify({type, ...data});
  const attempt = pendingCommands.get(fingerprint) || {id: crypto.randomUUID(), revision: displayedRevision};
  pendingCommands.set(fingerprint, attempt);
  try {
    const result = await api('command', {command_id: attempt.id, type, actor: 'player_ui', ...data,
      ...(attempt.revision === undefined ? {} : {expected_revision: attempt.revision})});
    pendingCommands.delete(fingerprint);
    update(result);
    return result.result;
  } catch (error) {
    if (error.status >= 400 && error.status < 500) pendingCommands.delete(fingerprint);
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

async function handleReport() {
  const {text, provider, model} = draft;
  const selected = providers.find(item => item.id === provider);
  const external = provider !== 'local';
  if (external && !await ask('Send activities for classification?', `Emberbound will send these activity lines and your locally saved examples to ${selected?.name} at ${selected?.destination}, using ${model || selected?.model}.`, 'Send and preview')) return;
  const data = await api('classify', {text, provider, ...(model.trim() ? {model: model.trim()} : {}), confirm_destination: external});
  if (text !== draft.text || provider !== draft.provider || model !== draft.model) return;
  draft.rows = data.rows.map(row => ({...row, proposal: row.proposal || null}));
  render();
  view.querySelector('#batch-form input')?.focus();
}

function reviewedActivity(entry) {
  return {text: entry.text.trim(), template_id: entry.template_id, tier: entry.tier || null,
    status: entry.report_status || (['completed', 'partial', 'missed', 'unknown'].includes(entry.status) ? entry.status : 'completed'),
    save_example: Boolean(entry.save_example),
    proposal: entry.proposal || null};
}

async function recordBatch() {
  const rows = draft.saving?.rows || draft.rows.map(reviewedActivity);
  const attempt = draft.saving || {rows, id: crypto.randomUUID(), revision: displayedRevision};
  try {
    const response = await api('command', {type: 'record_activities', command_id: attempt.id, actor: 'player_ui', rows: attempt.rows,
      ...(attempt.revision === undefined ? {} : {expected_revision: attempt.revision})});
    update(response);
  } catch (error) {
    if (!error.status || error.status >= 500) draft.saving = attempt;
    else draft.saving = null;
    if (draft.saving) render();
    throw error;
  }
  cleanDraft();
  render();
  notify(`${rows.length} ${rows.length === 1 ? 'activity' : 'activities'} saved.`);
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
    notify('Save health refreshed.');
    return;
  }
  if (action === 'edit-activity-lines') {
    draft.rows = null;
    render();
    view.querySelector('#report-text')?.focus();
    return;
  }
  if (action === 'cancel-report') {
    review = null;
    return render();
  }
  if (action === 'review-report') {
    const entry = activities().find(item => item.id === id);
    if (!entry) return;
    review = {...reviewedActivity(entry), id, template_id: entry.template_id || 'other',
      status: entry.report_status || 'completed'};
    render();
    document.querySelector('#activity-review-form input')?.focus();
    return;
  }
  if (action === 'edit-ruling') {
    const entry = activities().find(item => item.id === id);
    if (!entry) return;
    rulingEdit = {...reviewedActivity(entry), id, template_id: entry.template_id || 'other',
      status: entry.report_status || 'completed', proposal: latestRuling(id)?.proposal || null};
    if (page !== 'chronicle') location.hash = '#chronicle';
    render();
    document.querySelector('#ruling-edit-form input')?.focus();
    return;
  }
  if (action === 'cancel-ruling') {
    rulingEdit = null;
    return render();
  }
  if (action === 'ruling-filter' && id === 'disagreements') {
    rulingFilter.disagreements = !rulingFilter.disagreements;
    render();
    [...view.querySelectorAll('[data-action="ruling-filter"]')].find(node => node.dataset.id === id)?.focus({preventScroll: true});
    return;
  }
  if (action === 'add-example' || action === 'edit-example' || action === 'cancel-example') {
    showExamples = true;
    exampleEdit = action === 'add-example' ? {text: '', tier: 'standard', template_id: templates().find(item => item.id !== 'other')?.id}
      : action === 'edit-example' ? {...(state.activity_examples || []).find(item => item.id === id)} : null;
    render();
    document.querySelector('#activity-example-form input')?.focus();
    return;
  }
  if (action === 'remove-example') {
    if (!await ask('Remove this example?', 'This example will be removed from future classification prompts.', 'Remove example')) return;
    await send('delete_activity_example', {id});
    if (exampleEdit?.id === id) exampleEdit = null;
    render();
    notify('Example removed.');
    return;
  }
  if (action === 'postpone') {
    const entry = commitments().find(item => item.id === id && item.can_postpone);
    if (!entry) return;
    postponing = {id, expected_deadline: entry.deadline};
    document.querySelector('#postpone-current').textContent = `${entry.title} · Due ${exactDeadline(entry.deadline)}`;
    document.querySelector('#postpone-timezone').textContent = `(${state.settings.timezone})`;
    document.querySelector('#postpone-form').reset();
    document.querySelector('#postpone-review').textContent = '';
    postponeDialog.showModal();
    document.querySelector('#postpone-form input').focus();
    return;
  }
  if (action === 'cancel-postpone') return postponeDialog.close();
  if (action === 'commitment-completed' || action === 'commitment-missed') {
    const status = action === 'commitment-completed' ? 'completed' : 'missed';
    if (status === 'missed' && !await ask('Mark this commitment not completed?', 'A confirmed miss adds Strain when the game day settles.', 'Mark not completed')) return;
    await send('resolve_commitment', {id, status});
    render();
    notify('Outcome recorded.');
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
  const {target} = event;
  if (target.closest('#report-form') && target.name !== 'provider') draft[target.name] = target.value;
  else if (target.closest('#batch-form [data-row]')) {
    const row = draft.rows[Number(target.closest('[data-row]').dataset.row)];
    row[target.name] = target.type === 'checkbox' ? target.checked : target.value;
  } else if (target.closest('#activity-review-form')) {
    review[target.name] = target.type === 'checkbox' ? target.checked : target.value;
  } else if (target.closest('#ruling-edit-form')) {
    rulingEdit[target.name] = target.type === 'checkbox' ? target.checked : target.value;
  } else if (target.closest('#activity-example-form')) {
    exampleEdit[target.name] = target.value;
  } else if (target.closest('#commitment-description') || target.closest('#commitment-form')) {
    commitmentDraft[target.name] = target.value;
    if (target.name === 'deadline') document.querySelector('#commitment-date-review').textContent = `${localDateLabel(target.value)} Game day changes at 4 a.m.`;
  } else if (target.closest('#postpone-form')) {
    document.querySelector('#postpone-review').textContent = localDateLabel(target.value);
  }
});

document.addEventListener('change', event => {
  if (event.target.matches('#report-form select[name="provider"]')) {
    draft.provider = event.target.value;
    draft.model = '';
    render();
    document.querySelector('#report-form select[name="provider"]')?.focus();
    return;
  }
  if (event.target.matches('select[name="ruling-category"]')) {
    rulingFilter.category = event.target.value;
    render();
    view.querySelector('select[name="ruling-category"]')?.focus();
  }
});

document.addEventListener('submit', event => {
  const form = event.target;
  if (form.method === 'dialog') return;
  event.preventDefault();
  run(async () => {
    const fields = new FormData(form);
    let result, message;
    if (form.id === 'report-form') return handleReport();
    if (form.id === 'batch-form') return recordBatch();
    if (form.id === 'activity-review-form') {
      result = await send('resolve_activity', {id: review.id, ...reviewedActivity(review)});
      review = null;
      message = 'Activity review saved.';
    } else if (form.id === 'ruling-edit-form') {
      result = await send('resolve_activity', {id: rulingEdit.id, ...reviewedActivity(rulingEdit)});
      rulingEdit = null;
      message = 'Ruling saved and training recalculated.';
    } else if (form.id === 'activity-example-form') {
      result = await send('save_activity_example', {id: exampleEdit.id, text: fields.get('text').trim(),
        template_id: fields.get('template_id'), tier: fields.get('tier') || null});
      exampleEdit = null;
      message = 'Classification example saved.';
    } else if (form.id === 'category-form') {
      result = await send('create_activity_category', Object.fromEntries(fields));
      message = 'Activity category added.';
    } else if (form.id === 'commitment-description') {
      const description = fields.get('description');
      const {preview} = await api('commitment-preview', {text: description});
      if (description !== commitmentDraft.description) return;
      commitmentDraft = {description, title: preview.title || '', deadline: preview.deadline || '', stake: preview.stake ?? '', notes: preview.needs_review || [], open: true};
      render();
      document.querySelector('#commitment-form input')?.focus();
      return;
    } else if (form.id === 'commitment-form') {
      result = await send('create_commitment', {title: fields.get('title').trim(), deadline: fields.get('deadline'), stake: Number(fields.get('stake'))});
      commitmentDraft = {description: '', title: '', deadline: '', stake: '1', notes: [], open: false};
      message = 'Commitment saved.';
    } else if (form.id === 'postpone-form' && postponing) {
      result = await send('postpone_commitment', {...postponing, deadline: fields.get('deadline')});
      postponeDialog.close();
      message = 'New deadline saved.';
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
      const response = await api('import', {...body, ...(hosted ? {expected_revision: displayedRevision} : {})});
      update(response);
      result = response.result;
      message = 'Report file processed.';
    } else if (form.id === 'restore-form') {
      const backupText = await fields.get('file').text();
      if (!await ask('Replace your save?', 'The selected backup will replace your current progress. A successful restore opens the imported game state.', 'Restore save')) return;
      const response = await api('restore', {backup_json: backupText, ...(hosted ? {expected_revision: displayedRevision} : {})});
      update(response);
      cleanDraft();
      review = null;
      rulingEdit = null;
      exampleEdit = null;
      pendingCommands.clear();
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
postponeDialog.addEventListener('close', () => { postponing = null; });

let refreshingDue = false;
async function refreshDue() {
  if (!state || busy || refreshingDue || document.hidden) return;
  refreshingDue = true;
  const previousState = state;
  try {
    const data = await api('state');
    if (busy || state !== previousState) return;
    update(data);
    const date = document.querySelector('#game-day');
    date.dateTime = state.game_day;
    date.textContent = dayLabel(state.game_day);
    renderDue();
  } catch {
    // The next visible poll retries without disturbing any drafts.
  } finally { refreshingDue = false; }
}

document.addEventListener('visibilitychange', refreshDue);
window.setInterval(refreshDue, 30_000);
loadGame();
