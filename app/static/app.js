'use strict';
/* the end of the film — клиент. Все данные приходят из /api, состояние входа хранится в HttpOnly-cookie. */

const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const TYPE_LABEL = {movie: 'Фильм', tv: 'Сериал'};

const dlg = $('#dlg');
const calm = matchMedia('(prefers-reduced-motion:reduce)');

let me = null, filter = 'all', query = '', view = 'home';
let current = null, season = 1, pendingSeason = null, endings = [];
let adding = false, pinned = false, scrollTarget = null;
let routeSeq = 0, gridSeq = 0, timer, searchT, toastT, dropAt = null;

/* ---------- API ---------- */
async function api(path, {method = 'GET', body} = {}) {
  let r;
  try {
    r = await fetch('/api' + path, {
      method,
      headers: body ? {'Content-Type': 'application/json'} : {},
      body: body ? JSON.stringify(body) : undefined,
      credentials: 'same-origin',
    });
  } catch {
    throw new Error('Нет соединения с сервером');
  }
  if (r.status === 204) return null;
  let data = null;
  try { data = await r.json(); } catch {}
  if (!r.ok) {
    const err = new Error(typeof data?.detail === 'string' ? data.detail : 'Что-то пошло не так');
    err.status = r.status;
    throw err;
  }
  return data;
}

function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toastT);
  toastT = setTimeout(() => t.classList.remove('show'), 3200);
}
function fail(e) {
  if (e.status === 401) { me = null; header(); toast('Войдите, чтобы продолжить'); authDialog('login'); }
  else toast(e.message || 'Ошибка');
}
const safe = fn => async (...a) => { try { return await fn(...a); } catch (e) { fail(e); } };
function formError(el, msg) { el.textContent = msg; el.hidden = !msg; }

/* ---------- маршрутизация (#/, #/t/ID, #/admin) ---------- */
function go(hash) {
  if ((location.hash || '#/') === hash) return route();
  location.hash = hash;
}
async function route({keepScroll = false} = {}) {
  const seq = ++routeSeq, h = location.hash || '#/';
  const m = h.match(/^#\/t\/(\d+)$/);
  try {
    if (m) await showTitle(+m[1], seq);
    else if (h === '#/admin') await renderAdmin(seq);
    else await renderHome(seq);
  } catch (e) {
    if (seq !== routeSeq) return;
    toast(e.message || 'Ошибка');
    if (h !== '#/') { history.replaceState(null, '', '#/'); await renderHome(seq); }
  }
  if (seq !== routeSeq || keepScroll) return;
  if (scrollTarget === 'catalog' && $('#catalog')) { scrollTarget = null; toCatalog(); }
  else { scrollTarget = null; scrollTo({top: 0, behavior: 'instant'}); }
}
addEventListener('hashchange', () => route());

/* ---------- общие куски разметки ---------- */
function art(t, cls, label) {
  const poster = t.poster ? ` style="--poster:url('${esc(t.poster)}')"` : '';
  return `<div class="art a${t.id % 3 + 1} ${t.poster ? 'has-poster' : ''} ${cls}"${poster}>${label || ''}</div>`;
}

/* ---------- главная ---------- */
async function renderHome() {
  view = 'home'; current = null;
  $('#app').innerHTML = `<div class="enter"><section class="hero"><div class="wrap">
    <div class="eyebrow">Your story. Their ending.</div>
    <h1><span>Не хочешь досматривать?</span><em>Узнай финал.</em></h1>
    <p>Концовки фильмов и сериалов в одном месте. Никаких лишних часов просмотра — только самое главное.</p>
    <form class="search glass" id="sf"><input id="search" type="search" aria-label="Поиск" placeholder="Название фильма или сериала..." value="${esc(query)}"><button class="btn primary">Найти →</button></form>
    <div class="hint">Поиск по фильмам, сериалам и сезонам</div></div></section>
  <div class="line"></div>
  <div class="wrap" id="catalog">
    <div class="head"><div><div class="eyebrow">Pick your ending</div><h2>${query.trim() ? 'Результаты поиска' : 'Популярные финалы'}</h2></div>
    <div class="row">${[['all', 'Все'], ['movie', 'Фильмы'], ['tv', 'Сериалы']].map(([k, n]) => `<button class="btn ${k === filter ? 'on' : ''}" data-f="${k}">${n}</button>`).join('')}</div></div>
    <div class="grid" id="grid" aria-live="polite"></div>
    <div class="cta glass"><div class="eyebrow">Be part of the story</div><h2>Знаешь, чем всё закончилось?</h2>
      <p class="muted">Поделись концовкой с другими пользователями.</p><button class="btn primary" id="cta">Добавить концовку +</button></div></div></div>`;
  $('#search').oninput = e => { query = e.target.value; clearTimeout(searchT); searchT = setTimeout(loadGrid, 300); };
  $('#sf').onsubmit = e => { e.preventDefault(); clearTimeout(searchT); loadGrid(); toCatalog(); };
  $$('[data-f]').forEach(b => b.onclick = () => {
    filter = b.dataset.f;
    $$('[data-f]').forEach(x => x.classList.toggle('on', x === b));
    loadGrid();
  });
  $('#cta').onclick = () => needUser(addForm);
  await loadGrid();
}
const toCatalog = () => { const c = $('#catalog'); if (c) c.scrollIntoView({behavior: 'smooth'}); };

async function loadGrid() {
  const seq = ++gridSeq, grid = $('#grid');
  if (!grid) return;
  grid.setAttribute('aria-busy', 'true');
  const params = new URLSearchParams({type: filter});
  if (query.trim()) params.set('q', query.trim());
  let list;
  try { list = await api('/titles?' + params); }
  catch (e) {
    if (seq === gridSeq && $('#grid')) $('#grid').innerHTML = `<p class="muted">${esc(e.message)}</p>`;
    return;
  }
  if (seq !== gridSeq || view !== 'home' || !$('#grid')) return;
  grid.removeAttribute('aria-busy');
  grid.innerHTML = list.map(t => `<article class="card glass">
    ${art(t, 'cover', `<small>${t.year || '—'} · ${t.type === 'movie' ? 'MOVIE' : 'SERIES'}</small>${t.poster ? '' : esc(t.original)}`)}
    <div class="body">${t.genre ? `<span class="tag">${esc(t.genre)}</span>` : ''}<h3>${esc(t.title)}</h3>
    <p class="muted">${esc(t.overview).slice(0, 140)}${t.overview.length > 140 ? '…' : ''}</p>
    <a class="btn show" href="#/t/${t.id}">◉ Показать спойлер${t.endings ? ` · ${t.endings}` : ''}</a></div></article>`).join('')
    || '<p class="muted">Ничего не найдено.</p>';
}

/* ---------- страница фильма ---------- */
async function showTitle(id, seq) {
  const same = current && current.id === id;
  const t = await api('/titles/' + id);
  let s = pendingSeason ?? (same ? season : 1);
  pendingSeason = null;
  if (t.type === 'tv') s = Math.min(Math.max(s, 1), t.seasons || 1);
  const list = await api(`/titles/${id}/endings` + (t.type === 'tv' ? `?season=${s}` : ''));
  if (seq !== routeSeq) return;
  current = t; season = s; endings = list; view = 'title';
  drawTitle([], [], true);
}
const openIds = () => $$('article.box').filter(x => x.querySelector('.spoiler.open')).map(x => +x.dataset.e);
const talkIds = () => $$('article.box').filter(x => x.querySelector('details[open]')).map(x => +x.dataset.e);
const redraw = () => drawTitle(openIds(), talkIds(), false);

function endingHTML(e, opened, talks) {
  const ok = e.status === 'approved';
  const badge = e.status === 'pending' ? '<span class="badge">На модерации</span>'
    : e.status === 'rejected' ? '<span class="badge bad">Отклонена</span>' : '';
  const tools = (ok && !e.mine ? '<button class="link" data-rep>⚑ Пожаловаться</button>' : '')
    + (e.can_delete ? '<button class="link" data-del>Удалить</button>' : '');
  return `<article class="box glass" data-e="${e.id}">
    <div class="muted author"><i></i>Автор: ${esc(e.author)} ${badge}<span class="spacer"></span>${tools}</div>
    <div class="spoiler ${opened.includes(e.id) ? 'open' : ''}"><p>${esc(e.text)}</p><button type="button" class="btn">Показать спойлер</button></div>
    ${ok ? `<div class="row"><span class="muted">Достоверно?</span>
      <button class="btn ${e.my === 1 ? 'on' : ''}" data-v="1">👍 ${e.up}</button>
      <button class="btn ${e.my === -1 ? 'on' : ''}" data-v="-1">👎 ${e.down}</button></div>
    <details ${talks.includes(e.id) ? 'open' : ''}><summary>Комментарии (${e.comments.length})</summary>
      ${e.comments.map(c => `<div class="comment"><b>${esc(c.author)}</b>: ${esc(c.text)}<span class="ctools">${c.author !== me?.username ? `<button class="link" data-repc="${c.id}" aria-label="Пожаловаться">⚑</button>` : ''}${c.can_delete ? `<button class="link" data-delc="${c.id}" aria-label="Удалить">✕</button>` : ''}</span></div>`).join('')}
      <form><input required aria-label="Комментарий" placeholder="Комментарий" maxlength="300"><button class="btn primary">→</button></form>
    </details>` : ''}
  </article>`;
}

function drawTitle(opened = [], talks = [], animate = true) {
  const t = current;
  $('#app').innerHTML = `<div class="wrap film ${animate ? 'enter' : ''}"><a class="btn" href="#/">← Назад</a>
  <div class="page"><div class="side glass">${art(t, 'poster', t.poster ? '' : esc(t.title))}</div><section>
    <div class="eyebrow">${TYPE_LABEL[t.type]} · ${t.year || '—'}</div><h2>${esc(t.title)}</h2><p class="muted">${esc(t.overview)}</p>
    ${t.type === 'tv' ? `<div class="row seasons">${Array.from({length: t.seasons}, (_, i) => `<button class="btn ${season === i + 1 ? 'on' : ''}" data-s="${i + 1}">Сезон ${i + 1}</button>`).join('')}</div>` : ''}
    ${endings.map(e => endingHTML(e, opened, talks)).join('') || '<div class="box glass muted empty">Концовки пока нет. Добавьте первую!</div>'}
  </section></div></div>`;

  $$('[data-s]').forEach(b => b.onclick = safe(async () => {
    const n = +b.dataset.s;
    endings = await api(`/titles/${t.id}/endings?season=${n}`);
    season = n; drawTitle([], [], false);
  }));

  $$('article.box').forEach(a => {
    const e = endings.find(x => x.id === +a.dataset.e);
    a.querySelector('.spoiler .btn').onclick = () => a.querySelector('.spoiler').classList.add('open');
    a.querySelectorAll('[data-v]').forEach(b => b.onclick = () => needUser(safe(async () => {
      const v = +b.dataset.v;
      const r = await api(`/endings/${e.id}/vote`, {method: 'PUT', body: {value: e.my === v ? 0 : v}});
      Object.assign(e, r); redraw();
    })));
    const f = a.querySelector('details form');
    if (f) f.onsubmit = ev => {
      ev.preventDefault();
      const text = f.querySelector('input').value.trim();
      if (!text) return;
      needUser(safe(async () => {
        const c = await api(`/endings/${e.id}/comments`, {method: 'POST', body: {text}});
        e.comments.push(c); redraw();
      }));
    };
    a.querySelectorAll('[data-rep]').forEach(b => b.onclick = () => needUser(() => reportDialog({ending_id: e.id})));
    a.querySelectorAll('[data-repc]').forEach(b => b.onclick = () => needUser(() => reportDialog({comment_id: +b.dataset.repc})));
    a.querySelectorAll('[data-del]').forEach(b => b.onclick = safe(async () => {
      if (!confirm('Удалить концовку?')) return;
      await api('/endings/' + e.id, {method: 'DELETE'});
      endings = endings.filter(x => x !== e); redraw();
    }));
    a.querySelectorAll('[data-delc]').forEach(b => b.onclick = safe(async () => {
      if (!confirm('Удалить комментарий?')) return;
      const id = +b.dataset.delc;
      await api('/comments/' + id, {method: 'DELETE'});
      e.comments = e.comments.filter(c => c.id !== id); redraw();
    }));
  });
}

/* ---------- модерация ---------- */
async function renderAdmin(seq) {
  if (!me || !me.is_admin) { history.replaceState(null, '', '#/'); return renderHome(seq); }
  const [pend, reps] = await Promise.all([api('/admin/endings?status=pending'), api('/admin/reports')]);
  if (seq !== routeSeq) return;
  view = 'admin'; current = null;
  const banBtn = id => id ? `<button class="btn" data-ban="${id}">Заблокировать автора</button>` : '';
  $('#app').innerHTML = `<div class="wrap film enter admin"><div class="eyebrow">Модерация</div><h2>Панель модератора</h2>
    <div class="row" style="margin-top:18px"><button class="btn" id="sync">Обновить каталог из TMDB</button></div>
    <h3 class="sub">Новые концовки (${pend.length})</h3>
    ${pend.map(p => `<article class="box glass"><div class="muted"><a href="#/t/${p.title_id}">${esc(p.title)}</a>${p.season ? ` · сезон ${p.season}` : ''} · автор: ${esc(p.author)}</div>
      <p class="adm-text">${esc(p.text)}</p>
      <div class="row"><button class="btn primary" data-st="approved" data-id="${p.id}">Одобрить</button><button class="btn" data-st="rejected" data-id="${p.id}">Отклонить</button>${banBtn(p.author_id)}</div></article>`).join('') || '<div class="box glass muted empty">Очередь пуста.</div>'}
    <h3 class="sub">Жалобы (${reps.length})</h3>
    ${reps.map((r, i) => `<article class="box glass"><div class="muted">Жалоба от ${esc(r.reporter)}: «${esc(r.reason)}»</div>
      <p class="adm-text"><b>${r.target.kind === 'ending' ? 'Концовка' : 'Комментарий'}</b> (${esc(r.target.author)}): ${esc(r.target.text)}</p>
      <div class="row"><button class="btn" data-rdel="${i}">Удалить</button><button class="btn" data-rok="${r.id}">Отклонить жалобу</button>${banBtn(r.target.author_id)}</div></article>`).join('') || '<div class="box glass muted empty">Жалоб нет.</div>'}</div>`;
  const refresh = () => route({keepScroll: true});
  $('#sync').onclick = safe(async () => { const r = await api('/admin/sync', {method: 'POST'}); toast('Импортировано: ' + r.imported); });
  $$('[data-st]').forEach(b => b.onclick = safe(async () => {
    await api(`/admin/endings/${b.dataset.id}/status`, {method: 'POST', body: {status: b.dataset.st}}); refresh();
  }));
  $$('[data-ban]').forEach(b => b.onclick = safe(async () => {
    if (!confirm('Заблокировать пользователя? Он потеряет доступ к аккаунту.')) return;
    await api(`/admin/users/${b.dataset.ban}/ban`, {method: 'POST', body: {banned: true}}); toast('Пользователь заблокирован'); refresh();
  }));
  $$('[data-rok]').forEach(b => b.onclick = safe(async () => { await api(`/admin/reports/${b.dataset.rok}/resolve`, {method: 'POST'}); refresh(); }));
  $$('[data-rdel]').forEach(b => b.onclick = safe(async () => {
    const r = reps[+b.dataset.rdel];
    if (!confirm('Удалить этот материал?')) return;
    await api(`/${r.target.kind === 'ending' ? 'endings' : 'comments'}/${r.target.id}`, {method: 'DELETE'}); refresh();
  }));
}

/* ---------- диалоги ---------- */
/* окно вытекает из пункта меню */
function openDlg() {
  if (dlg.open) return;
  dlg.showModal();
  if (!adding || calm.matches) return;
  dlg.style.animation = 'none';
  const b = $('#addBtn').getBoundingClientRect(), d = dlg.getBoundingClientRect();
  const x = b.left + b.width / 2 - (d.left + d.width / 2), y = b.top + b.height / 2 - (d.top + d.height / 2);
  dlg.animate([
    {transform: `translate(${x}px,${y}px) scale(${b.width / d.width},${b.height / d.height})`, borderRadius: '50%', opacity: .4},
    {transform: `translate(${x * .3}px,${y * .3}px) scale(.7,.82)`, borderRadius: '80px', opacity: 1, offset: .45},
    {transform: 'translate(0,0) scale(1.025,.985)', borderRadius: '32px', offset: .78},
    {transform: 'none', borderRadius: '32px'}
  ], {duration: 650, easing: 'cubic-bezier(.3,.7,.3,1)'});
}

function needUser(then) {
  if (me) return then();
  authDialog('login', then);
}

function authDialog(mode, then) {
  const reg = mode === 'register';
  dlg.innerHTML = `<form id="lf"><h2>${reg ? 'Регистрация' : 'Вход'}</h2>
    <input class="field" id="name" required minlength="3" maxlength="20" autocomplete="username" placeholder="Имя пользователя">
    <input class="field" id="pass" type="password" required minlength="${reg ? 8 : 1}" maxlength="128" autocomplete="${reg ? 'new-password' : 'current-password'}" placeholder="Пароль${reg ? ' (от 8 символов)' : ''}">
    ${reg ? '<p class="muted">Имя: 3–20 символов — буквы, цифры, «_», «.» и «-».</p>' : ''}
    <p class="muted err" id="lerr" role="alert" hidden></p>
    <button class="btn primary">${reg ? 'Создать аккаунт' : 'Войти'}</button>
    <button type="button" class="btn" id="sw">${reg ? 'Уже есть аккаунт? Войти' : 'Нет аккаунта? Регистрация'}</button>
    <button type="button" class="btn" id="x">Отмена</button></form>`;
  openDlg();
  $('#x').onclick = () => dlg.close();
  $('#sw').onclick = () => authDialog(reg ? 'login' : 'register', then);
  $('#lf').onsubmit = async e => {
    e.preventDefault();
    const btn = e.submitter; if (btn) btn.disabled = true;
    try {
      me = await api('/auth/' + mode, {method: 'POST', body: {username: $('#name').value.trim(), password: $('#pass').value}});
    } catch (err) {
      formError($('#lerr'), err.message); if (btn) btn.disabled = false; return;
    }
    header(); dlg.close();
    if (then) await then();
    route({keepScroll: true});
  };
}

function reportDialog(target) {
  dlg.innerHTML = `<form id="rf"><h2>Жалоба</h2>
    <textarea class="field" id="why" rows="3" required minlength="3" maxlength="300" placeholder="Что не так? (спам, оскорбления, неверная концовка…)"></textarea>
    <p class="muted err" id="rerr" role="alert" hidden></p>
    <button class="btn primary">Отправить</button><button type="button" class="btn" id="x">Отмена</button></form>`;
  openDlg();
  $('#x').onclick = () => dlg.close();
  $('#rf').onsubmit = async e => {
    e.preventDefault();
    try { await api('/reports', {method: 'POST', body: {...target, reason: $('#why').value.trim()}}); }
    catch (err) { formError($('#rerr'), err.message); return; }
    dlg.close(); toast('Спасибо, жалоба отправлена');
  };
}

function addForm() {
  const preset = view === 'title' ? current : null;
  dlg.innerHTML = `<form id="af"><h2>Новая концовка</h2>
    ${preset ? `<p class="muted">${esc(preset.title)}</p>` : `<input class="field" id="tq" type="search" placeholder="Найдите фильм или сериал..." autocomplete="off"><select class="field" id="film" size="4" required aria-label="Фильм или сериал"></select>`}
    <select class="field" id="sn" hidden aria-label="Сезон"></select>
    <textarea class="field" id="text" rows="5" required minlength="10" maxlength="4000" placeholder="Чем всё закончилось?"></textarea>
    <p class="muted">Новые концовки могут проверяться модератором перед публикацией.</p>
    <p class="muted err" id="aerr" role="alert" hidden></p>
    <button class="btn primary">Опубликовать</button><button type="button" class="btn" id="x">Отмена</button></form>`;
  const fillSeasons = t => {
    const sn = $('#sn');
    if (t && t.type === 'tv') {
      sn.hidden = false;
      sn.innerHTML = Array.from({length: t.seasons || 1}, (_, i) => `<option value="${i + 1}" ${i + 1 === season ? 'selected' : ''}>Сезон ${i + 1}</option>`).join('');
    } else { sn.hidden = true; sn.innerHTML = ''; }
  };
  let options = [], tSearch;
  if (preset) fillSeasons(preset);
  else {
    const load = async q => {
      try {
        options = await api('/titles' + (q ? '?' + new URLSearchParams({q}) : ''));
        const sel = $('#film'); if (!sel) return;
        sel.innerHTML = options.map(t => `<option value="${t.id}">${esc(t.title)} (${t.year || '—'}, ${TYPE_LABEL[t.type]})</option>`).join('');
        if (options.length) sel.selectedIndex = 0;
        fillSeasons(options[0]);
      } catch (e) { toast(e.message); }
    };
    $('#film').onchange = () => fillSeasons(options.find(x => x.id === +$('#film').value));
    $('#tq').oninput = ev => { clearTimeout(tSearch); tSearch = setTimeout(() => load(ev.target.value.trim()), 300); };
    load('');
  }
  openDlg(); markNav();
  $('#x').onclick = () => dlg.close();
  $('#af').onsubmit = async e => {
    e.preventDefault();
    const title_id = preset ? preset.id : +$('#film').value;
    const sn = +$('#sn').value || 0;
    try {
      const r = await api('/endings', {method: 'POST', body: {title_id, season: sn, text: $('#text').value.trim()}});
      dlg.close();
      pendingSeason = r.season || null;
      toast(r.status === 'pending' ? 'Концовка отправлена на модерацию' : 'Концовка опубликована');
      go('#/t/' + title_id);
    } catch (err) {
      if (err.status === 401) { dlg.close(); fail(err); } else formError($('#aerr'), err.message);
    }
  };
}

/* ---------- шапка и навигация ---------- */
function header() {
  $('#loginBtn').textContent = me ? me.username + ' · выйти' : 'Войти';
  $('#adminBtn').hidden = !(me && me.is_admin);
  markNav();
}
$('#loginBtn').onclick = safe(async () => {
  if (!me) { authDialog('login'); return; }
  await api('/auth/logout', {method: 'POST'});
  me = null; header(); toast('Вы вышли');
  if (view === 'admin') go('#/'); else route({keepScroll: true});
});
const goHome = () => { query = ''; filter = 'all'; go('#/'); };
$('#home').onclick = $('#navHome').onclick = goHome;
$('#adminBtn').onclick = () => go('#/admin');
/* сначала капля перетекает на пункт, затем из него раскрывается окно */
$('#addBtn').onclick = () => {
  clearTimeout(timer); adding = true; markNav();
  timer = setTimeout(() => needUser(addForm), calm.matches ? 0 : 480);
};
/* после нажатия «Каталог» капля остаётся на нём, пока пользователь сам не начнёт листать */
$('#navCat').onclick = () => {
  pinned = true;
  if (view !== 'home') { scrollTarget = 'catalog'; go('#/'); }
  else { markNav(); toCatalog(); }
};
['wheel', 'touchmove', 'keydown'].forEach(t => addEventListener(t, () => { pinned = false; }, {passive: true}));
addEventListener('pointerdown', e => { if (!e.target.closest('#navCat')) pinned = false; }, {passive: true});

function markNav() {
  const c = $('#catalog');
  const bottom = scrollY > 0 && innerHeight + scrollY >= document.documentElement.scrollHeight - 2;
  const cta = $('.cta');
  const atAdd = !pinned && cta && (cta.getBoundingClientRect().top < innerHeight * .55 || bottom);
  let active;
  if (view === 'admin') active = 'adminBtn';
  else if (adding || (dlg.open && $('#af')) || atAdd) active = 'addBtn';
  else if (view === 'title' || !c || pinned || c.getBoundingClientRect().top < innerHeight * .4 || bottom) active = 'navCat';
  else active = 'navHome';
  ['navHome', 'navCat', 'addBtn', 'adminBtn'].forEach(id => $('#' + id).classList.toggle('on', id === active));
  const b = $('#' + active);
  if (b.offsetWidth) flowDrop($('#drop'), b.offsetLeft, b.offsetWidth);
}
function flowDrop(d, x, w) {
  const from = dropAt;
  if (from && from.x === x && from.w === w) return;
  dropAt = {x, w};
  d.style.width = w + 'px'; d.style.transform = `translateX(${x}px)`;
  if (!from || calm.matches) return;
  const left = Math.min(from.x, x), span = Math.max(from.x + from.w, x + w) - left;
  d.getAnimations().forEach(a => a.cancel());
  d.animate([
    {transform: `translateX(${from.x}px) scaleY(1)`, width: from.w + 'px'},
    {transform: `translateX(${left}px) scaleY(.7)`, width: span + 'px', offset: .4},
    {transform: `translateX(${x + w * .06}px) scaleY(1.12)`, width: w * .88 + 'px', offset: .72},
    {transform: `translateX(${x}px) scaleY(1)`, width: w + 'px'}
  ], {duration: 620, easing: 'ease-in-out'});
}
addEventListener('scroll', markNav, {passive: true});
addEventListener('resize', markNav);
document.fonts && document.fonts.ready.then(markNav);
dlg.addEventListener('close', () => { if (!dlg.open) { adding = false; dlg.style.animation = ''; } markNav(); });
new MutationObserver(markNav).observe($('#app'), {childList: true});
addEventListener('pointermove', e => {
  const g = e.target.closest && e.target.closest('.glass'); if (!g) return;
  const r = g.getBoundingClientRect();
  g.style.setProperty('--x', e.clientX - r.left + 'px'); g.style.setProperty('--y', e.clientY - r.top + 'px');
}, {passive: true});

/* Настоящее преломление по краям (Chromium). В остальных браузерах остаётся матовое стекло. */
if (navigator.userAgentData && navigator.userAgentData.brands.some(b => b.brand === 'Chromium')) {
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('width', '0'); svg.setAttribute('height', '0'); svg.style.position = 'absolute';
  document.body.appendChild(svg);
  $$('header .glass').forEach((el, i) => new ResizeObserver(() => {
    const w = el.offsetWidth, h = el.offsetHeight; if (!w || !h) return;
    const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
    const ctx = cv.getContext('2d'), img = ctx.createImageData(w, h), rad = Math.min(w, h) / 2, edge = 18;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const dx = x < rad ? x - rad : x > w - rad ? x - (w - rad) : 0, dy = y - h / 2, len = Math.hypot(dx, dy) || 1;
      const k = Math.max(0, Math.min(1, (len - (rad - edge)) / edge)) ** 2, p = (y * w + x) * 4;
      img.data[p] = 128 - dx / len * k * 127; img.data[p + 1] = 128 - dy / len * k * 127; img.data[p + 2] = 128; img.data[p + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
    let f = svg.querySelector('#lq' + i);
    if (!f) { f = document.createElementNS(NS, 'filter'); f.id = 'lq' + i; f.setAttribute('color-interpolation-filters', 'sRGB'); svg.appendChild(f); }
    f.innerHTML = `<feImage href="${cv.toDataURL()}" x="0" y="0" width="${w}" height="${h}" result="m"/><feDisplacementMap in="SourceGraphic" in2="m" scale="28" xChannelSelector="R" yChannelSelector="G"/>`;
    el.style.backdropFilter = `url(#lq${i}) blur(5px) saturate(180%)`;
  }).observe(el));
}

/* ---------- старт ---------- */
(async () => {
  try { me = await api('/auth/me'); } catch {}
  header();
  await route();
  markNav();
})();
