import { photoInbox } from './inbox.js'
import { icon } from './icons.js'
const $ = (s) => document.querySelector(s),
  main = $('main'),
  dialog = $('dialog')
const tabs = ['today', 'wardrobe', 'looks', 'care', 'insights', 'shopping']
const colours = {
  black: '#18181a',
  charcoal: '#4b4b50',
  grey: '#96989a',
  'off-white': '#ebe4d5',
  ivory: '#eee0be',
  white: '#fff',
  navy: '#263851',
  'deep blue': '#244670',
  olive: '#697048',
  brown: '#744636',
  beige: '#cbb693',
  camel: '#be8854',
  oxblood: '#792a34',
  silver: '#bec5d0',
  blue: '#5784c5',
  green: '#46765d',
  purple: '#74458a',
  pink: '#d78d9b',
  yellow: '#d6b347',
  orange: '#da7639',
  red: '#ae3845',
  cream: '#f4e8d1',
  burgundy: '#721b34',
  tan: '#bb8156',
}
let snap,
  reg,
  items,
  tab,
  filters = {},
  timer,
  busy = false
const esc = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )
const title = (s) => s.charAt(0).toUpperCase() + s.slice(1).replaceAll('_', ' ')
const label = (k) => esc(snap.registers[k] || k)
const money = (n, c = snap.currency) =>
  n == null
    ? '—'
    : new Intl.NumberFormat('en-GB', {
        style: 'currency',
        currency: c,
        minimumFractionDigits: Number.isInteger(n) ? 0 : 2,
      }).format(n)
const src = (s) => `<span class="src">src: ${esc(s)}</span>`
const chip = (s, c = '') => `<span class="chip ${c}">${esc(s)}</span>`
const dot = (c) =>
  c
    ? `<span title="${esc(c)}" class="dot" style="background:${colours[c.toLowerCase()] || 'var(--neutral)'}"></span>`
    : ''
const btn = (action, text, ic = '', cls = '', id = '') =>
  `<button type="button" class="${cls}" data-action="${action}" data-id="${esc(id)}" aria-label="${esc(text)}" title="${esc(text)}">${ic ? icon(ic) : ''}${cls === 'icon' ? '' : esc(text)}</button>`
const empty = (s, extra = '') => `<div class="empty">${esc(s)}${extra}</div>`
const heading = (s, right = '') =>
  `<div class="row between pagehead"><h1>${esc(s)}</h1><div class="row tight">${right}</div></div>`
const panel = (s, html, source, right = '', ic = '') =>
  `<section class="panel"><div class="row between"><h2>${ic ? icon(ic, 19) : ''} ${esc(s)}</h2>${right}</div>${html}${src(source)}</section>`
const link = (href, s) =>
  `<a class="muted row tight" href="#${href}"><small>${esc(s)}</small>${icon('arrow', 15)}</a>`
const grade = (s) =>
  ({
    today: 'warn',
    overdue: 'err',
    approved: 'ok',
    pending: 'warn',
    bought: 'ok',
    upcoming: 'ok',
    done: 'ok',
    failed: 'err',
  })[s] || ''
const categories = () => snap.categories
function well(i, tag = '') {
  return `<div class="well">${i.photo ? `<img src="/thumbs/${i.photo}" alt="${esc(i.name)}">` : `<span class="glyph">${esc(i.category.slice(0, 2).toUpperCase())}</span>`}${tag ? `<span class="micro">${esc(tag)}</span>` : ''}</div>`
}
function piece(i, proposal = false) {
  const rest = i.rest_days == null ? 'unworn' : i.rest_days ? `${i.rest_days}d rest` : 'worn today'
  const meta = proposal
    ? [i.brand, rest]
    : [i.brand, i.state === 'in-wardrobe' ? `${i.wears} wears` : i.state]
  return `<button class="piece" data-action="detail" data-id="${i.slug}">${well(i, proposal ? i.category : '')}<span class="caption">${dot(i.colours[0])}<span class="ellipsis">${esc(i.name)}</span></span><span class="sub ellipsis">${meta.filter(Boolean).map(esc).join(' · ')}</span></button>`
}
function weather() {
  const w = snap.weather
  function day(d, n) {
    const shape = d.code <= 1 ? 'sun' : d.condition === 'Snow' ? 'snow' : d.code >= 51 ? 'rain' : 'cloud'
    return `<div class="row actual">${icon(shape, n ? 32 : 44)}${n ? '' : `<span class="reading">${Math.round(d.tmax)}°</span>`}
 <div class="range"><strong>${esc(d.condition)}</strong><small>${Math.round(d.tmin)}° – ${Math.round(d.tmax)}°C  &nbsp;·&nbsp;  ${d.rain}% rain</small></div></div>`
  }
  return `<section class="panel weather"><div class="row between"><div><span class="row label tight">${icon('pin', 15)}${esc(w.city)} · Today</span>
 ${w.error ? `<p class="block">${esc(w.error)}</p>` : day(w.days[0], 0)}</div>${w.error ? '' : `<div class="tomorrow"><span class="label">Tomorrow</span>${day(w.days[1], 1)}</div>`}</div>${src('Open-Meteo · daily forecast')}</section>`
}
function cadence() {
  const values = snap.stats.cadence,
    max = Math.max(1, ...values.map((v) => v.wears))
  const bars = values
    .map((v, n) => {
      const h = (v.wears * 92) / max,
        x = 28 + n * 33
      return `<g><title>${v.day} · ${v.wears} wears</title><rect x="${x}" y="${105 - h}" width="18" height="${h}" fill="${n === 13 ? 'var(--ember)' : 'var(--neutral)'}" rx="2"/><text x="${x + 9}" y="124" text-anchor="middle">${v.day.slice(-2)}</text></g>`
    })
    .join('')
  return panel(
    'Wear cadence',
    `<svg class="chart" viewBox="0 0 490 132" role="img" aria-label="Daily item wears, last fourteen days: ${values.map((v) => v.wears).join(', ')}"><path stroke="var(--edge)" d="M20 13H489M20 59H489M20 105H489"/><text x="0" y="17">${max}</text><text x="0" y="108">0</text>${bars}</svg>`,
    'wear_log · pieces per day',
    '<span class="micro">14 days</span>',
    'insights',
  )
}
function today() {
  const p = snap.proposals.find((v) => v.register === reg),
    count = p.items.length
  const due = ['overdue', 'today'].flatMap((k) => snap.care[k]).slice(0, 3)
  const switcher = Object.entries(snap.registers)
    .map(
      ([k, v]) =>
        `<button data-action="switch" data-id="${esc(k)}" aria-pressed="${k === reg}">${esc(v)}</button>`,
    )
    .join('')
  const exact = snap.outfits.find(
    (l) =>
      l.register === reg &&
      l.items.join() === p.items.join() &&
      snap.renders.some((j) => j.outfit_id === l.id && j.status === 'done'),
  )
  return (
    weather() +
    `<div class="row between proposal-head"><h1>Today’s proposal</h1><div class="segment" role="group" aria-label="Register">${switcher}</div></div>
 <section class="panel proposal">
 ${count ? `<div class="grid" style="--cols:${Math.max(count, 3)}">${p.items.map((s) => piece(items[s], true)).join('')}</div>` : empty('No available pieces in this register.', `<div>${btn('photos', 'Add photos', 'camera', 'primary')}</div>`)}
 <div class="row between proposal-base">
 <div class="grow"><div class="row tight reason">${icon('reason', 18)}<span>${esc(p.reason)} ${p.gaps.length ? '<a href="#shopping" class="ember">View gaps →</a>' : ''}</span></div>
 ${src('rules engine · items · wear_log · Open-Meteo')}</div>
 ${count ? `<div class="row actions">${exact ? btn('image', 'View render', 'looks', 'icon', exact.id) : ''}${btn('save', 'Save look', 'bookmark')}${btn('wear', 'Log worn', 'check', 'primary')}</div>` : ''}</div></section>
 <div class="cards below">${panel('Care queue', due.map((v) => careLine(v, true)).join('') || empty('No care due.'), 'care_events', link('care', 'View all'), 'care')}${cadence()}</div>`
  )
}
function opts(values, selected = '', placeholder = '') {
  const entries = Array.isArray(values) ? values.map((v) => [v, title(v)]) : Object.entries(values)
  return (
    (placeholder ? `<option value="">${esc(placeholder)}</option>` : '') +
    entries
      .map(
        ([k, v]) => `<option value="${esc(k)}" ${k === selected ? 'selected' : ''}>${esc(v)}</option>`,
      )
      .join('')
  )
}
function wardrobe() {
  const choices = {
    category: categories(),
    register: snap.registers,
    colour: [...new Set(snap.items.flatMap((i) => i.colours))].sort(),
    fibre: [...new Set(snap.items.map((i) => i.fibre).filter(Boolean))].sort(),
  }
  return (
    heading(
      'Wardrobe',
      btn('import', 'Import', 'upload') +
        btn('new', 'Add piece', 'plus') +
        btn('photos', 'Add photos', 'camera', 'primary'),
    ) +
    (snap.inbox?.photos.length
      ? `<a class="row between inbox-link panel" href="#inbox"><span class="row">${icon('camera', 20)} Photo inbox ${chip(snap.inbox.photos.length + ' draft' + (snap.inbox.photos.length === 1 ? '' : 's'), 'ember')}</span><span class="row tight">Review ${icon('arrow')}</span></a>`
      : '') +
    `<div class="filters">
 <input type="search" value="${esc(filters.q)}" placeholder="Search wardrobe…" aria-label="Search wardrobe" name="q">${Object.entries(
   choices,
 )
   .map(
     ([key, values]) =>
       `<select name="${key}" aria-label="Filter ${key}">${opts(values, filters[key], { category: 'All categories', register: 'All registers', colour: 'All colours', fibre: 'All fibres' }[key])}</select>`,
   )
   .join('')}</div><div id="results">${wardrobeGrid()}</div>`
  )
}
function wardrobeGrid() {
  const found = snap.items.filter((i) =>
    Object.entries(filters).every(
      ([key, val]) =>
        !val ||
        (key === 'q'
          ? [i.name, i.brand, i.slug, i.model, i.notes]
              .join(' ')
              .toLowerCase()
              .includes(val.toLowerCase())
          : key === 'colour'
            ? i.colours.includes(val)
            : i[key] === val),
    ),
  )
  return `<div class="row between"><span class="micro">${found.length} pieces</span>${Object.values(filters).some(Boolean) ? btn('clear', 'Clear filters', 'close', 'text') : ''}</div>
 <div class="grid wardrobe block">${found.map((i) => piece(i)).join('')}</div>${found.length ? '' : empty(snap.items.length ? 'No matching pieces.' : 'Add your first piece or import a wardrobe.')}${src('items · wear_log')}</div>`
}
const renderURL = (j) => `/renders/outfit-${j.outfit_id}.png?v=${encodeURIComponent(j.updated_at)}`
function looks() {
  const list = snap.outfits
    .map((l) => {
      const j = snap.renders.find((v) => v.outfit_id === l.id),
        active = ['queued', 'rendering'].includes(j?.status)
      const cover =
        j?.status === 'done'
          ? `<a class="well" href="${renderURL(j)}" target="_blank" rel="noopener"><img alt="${esc(l.name)}" src="${renderURL(j)}"></a>`
          : active
            ? `<div class="well"><span class="micro">${j.status}…</span></div>`
            : `<div class="well grid">${l.items
                .slice(0, 4)
                .map((s) => well(items[s]))
                .join('')}</div>`
      return `<article class="look panel">${cover}<div class="row between"><h2>${esc(l.name)}</h2>${chip(snap.registers[l.register] || l.register, 'ember')}</div>
 <p class="sub">${l.items.map((s) => esc(items[s].name)).join(' · ')}</p>${j?.error ? `<p class="problem">${esc(j.error)}</p>` : ''}
 <div class="row flow">${btn('wearLook', 'Log worn', 'check', '', l.id)}${active ? chip(j.status + '…', 'ember') : btn('render', j?.status === 'done' ? 'Re-render' : 'Render', 'camera', 'primary', l.id)}</div>${src('outfits · outfit_items · render_jobs')}</article>`
    })
    .join('')
  return (
    heading('Looks', list ? btn('render', 'Render all', 'camera', '', 'all') : '') +
    (list
      ? `<div class="grid looks">${list}</div>`
      : empty('Save a proposal from Today to start your lookbook.', link('today', 'Today')) +
        src('outfits'))
  )
}
const groups = {
  overdue: 'Overdue',
  today: 'Due today',
  upcoming: 'Upcoming',
  undated: 'No date set',
  completed: 'Completed',
  cancelled: 'Cancelled',
}
function careLine(v, compact = false) {
  const state = v.cancelled_at
    ? 'cancelled'
    : v.done_date
      ? 'completed'
      : v.days == null
        ? 'undated'
        : v.days < 0
          ? 'overdue'
          : v.days > 0
            ? 'upcoming'
            : 'today'
  const when = {
    overdue: `${-v.days}d overdue`,
    today: 'Due today',
    upcoming: `In ${v.days}d`,
    completed: v.done_date,
    cancelled: 'Cancelled',
    undated: 'No date set',
  }[state]
  return `<div class="row line">${well(items[v.item])}<div class="grow">${btn('detail', v.name, '', 'plain', v.item)}<div class="sub">${title(v.kind)}${compact ? '' : ` · ${esc(v.detail || '')} ${esc(v.due_date)}`}</div></div>
 ${chip(when, grade(state))}${compact || v.cancelled_at || v.done_date ? '' : `<div class="row tight">${btn('careEdit', 'Edit event', 'edit', 'icon', v.id)}${btn('cancel', 'Cancel event', 'close', 'icon', v.id)}${btn('done', 'Done', 'check', '', v.id)}</div>`}</div>`
}
function care() {
  const fields = Object.keys(groups).map((k) => {
    const section = panel(
      `${groups[k]} · ${snap.care[k].length}`,
      snap.care[k].map((v) => careLine(v)).join('') || empty('Nothing scheduled.'),
      'care_events · care rules',
    )
    return ['completed', 'cancelled'].includes(k)
      ? `<details class="block"><summary>${groups[k]} · ${snap.care[k].length}</summary>${section}</details>`
      : `<div class="block">${section}</div>`
  })
  return heading('Care', btn('careEdit', 'Schedule care', 'plus', 'primary')) + fields.join('')
}
function shopping() {
  const lines = snap.shopping.map((v) => {
    const archive = ['bought', 'dropped'].includes(v.status)
    const price = v.age == null ? 'price undated' : `price checked ${v.age}d ago`
    return {
      archive,
      html: `<div id="purchase-${v.id}" class="line row flow"><div class="grow">
 <strong>${esc(v.item)}</strong> ${v.url ? `<a href="${esc(v.url)}" rel="noreferrer noopener" target="_blank" title="Open retailer externally" aria-label="Open retailer externally">${icon('out', 15)}</a>` : ''}
 <p class="sub">${[v.brand, snap.registers[v.register], v.category, v.note].filter(Boolean).map(esc).join(' · ')}</p></div>
 <div><div class="price">${money(v.price)}</div><small>${price}</small></div>${chip(v.status, grade(v.status))}
 <div class="row tight">${btn('shopEdit', 'Edit entry', 'edit', 'icon', v.id)}${btn('transition', archive ? 'Reopen' : v.status === 'approved' ? 'Bought' : 'Approve', '', '', v.id)}
 ${archive ? '' : btn('drop', 'Drop', 'close', 'icon', v.id)}</div></div>`,
    }
  })
  const entries = (arch) =>
    lines
      .filter((l) => l.archive === arch)
      .map((l) => l.html)
      .join('') || empty('No entries.')
  const gaps = snap.gaps
    .map(
      (g, n) =>
        `<div class="line row flow"><div class="grow">${label(g.register)} · ${esc(g.detail)}</div>${g.shopping.map((id) => btn('shopEdit', snap.shopping.find((s) => s.id === id).item, 'arrow', 'text', id)).join('') || btn('gap', 'Add to list', 'plus', '', n)}</div>`,
    )
    .join('')
  return (
    heading('Shopping', btn('shopEdit', 'Add entry', 'plus', 'primary')) +
    panel(
      'Wardrobe gaps',
      gaps || empty('All proposal slots covered.'),
      'gaps · shopping · rules engine',
    ) +
    `<div class="block">${panel('Wishlist', entries(false), 'shopping')}</div><details class="block"><summary>Bought & dropped</summary>${panel('Archive', entries(true), 'shopping')}</details>`
  )
}
function insights() {
  const st = snap.stats
  const tile = (s, v) =>
    `<div class="panel"><div class="micro">${s}</div><div class="big">${v}</div>${src('items · wear_log')}</div>`
  function dist(s, values, key, c) {
    return panel(
      s,
      '<div class="block">' +
        Object.entries(values)
          .map(
            ([k, n]) =>
              `<div class="row between sub"><span>${key === 'palette' ? dot(k) : ''} ${key === 'register' ? label(k) : esc(title(k))}</span><span class="mono">${n}</span></div><div class="bar"><div style="width:${(n / st.count) * 100}%;background:${c}"></div></div>`,
          )
          .join('') +
        '</div>',
      'items · ' + key,
    )
  }
  function rank(s, list, key) {
    return panel(
      s,
      list
        .map((slug) => {
          const i = items[slug]
          return `<div class="line row">${well(i)}<div class="grow">${btn('detail', i.name, '', 'plain', slug)}</div><span class="price">${key === 'cpw' ? money(i.cpw, i.currency) : key === 'recent' ? i.recent_wears + ' wears' : btn('edit', 'Complete', 'edit', 'text', slug)}</span></div>`
        })
        .join('') || empty(key === 'needs' ? 'No missing records.' : 'No wear data yet.'),
      'items · wear_log',
    )
  }
  return (
    heading('Insights') +
    `<div class="tiles">${tile('Pieces', st.count)}${tile(
      'Wardrobe value',
      Object.entries(st.value)
        .map(([k, v]) => money(v, k))
        .join(' + ') || '—',
    )}${tile(
      'Wears · 14 days',
      st.cadence.reduce((sum, v) => sum + v.wears, 0),
    )}</div>
 <div class="cards">${cadence()}${dist('State', st.counts.state, 'state', 'var(--violet)')}${dist('Categories', st.counts.category, 'category', 'var(--blue)')}${dist('Registers', st.counts.register, 'register', 'var(--ember)')}${dist('Primary palette', st.palette, 'palette', 'var(--neutral)')}<div>${rank('Needs data', st.needs_data, 'needs')}</div>${rank('Cost per wear', st.cost_per_wear, 'cpw')}${rank('Most worn · 30 days', st.most_worn, 'recent')}</div>`
  )
}

function modal(name, body, source) {
  dialog.innerHTML = `<div class="row between"><h2 id="dialogtitle">${esc(name)}</h2>${btn('close', 'Close', 'close', 'icon')}</div><div class="rule"></div>${body}<div role="alert" class="problem block"></div>${src(source)}`
  if (!dialog.open) dialog.showModal()
  dialog.scrollTop = 0
  dialog.querySelector('input:not([type=file]),select')?.focus()
}
function field(key, value = '', values = null, required = false, type = 'text', caption = title(key)) {
  const attr = `name="${key}" ${required ? 'required' : ''}`
  const input = values
    ? `<select ${attr}>${opts(values, value, required && value ? '' : 'Choose…')}</select>`
    : type === 'textarea'
      ? `<textarea ${attr}>${esc(value)}</textarea>`
      : `<input ${attr} type="${type}" value="${esc(value)}" ${type === 'number' ? 'min="0" step="0.01"' : ''}>`
  return `<label>${caption}${required ? ' *' : ''}${input}</label>`
}
const submit = (text) => `<button class="primary" type="submit">${esc(text)}</button>`
function form(name, html, save, source, onSubmit) {
  modal(name, `<form>${html}${submit(save)}</form>`, source)
  dialog.querySelector('form').onsubmit = (e) => {
    e.preventDefault()
    run(e.submitter, () => onSubmit(Object.fromEntries(new FormData(e.target))))
  }
}
function detail(i) {
  const values = {
    brand: i.brand,
    model: i.model,
    register: snap.registers[i.register],
    category: i.category,
    subcategory: i.subcategory,
    colours: i.colours.join(', '),
    fibre: i.fibre,
    care: i.care_class,
    fit: i.fit,
    size: i.size,
    condition: i.condition,
    location: i.location,
    state: i.state,
    price: money(i.price, i.currency),
    purchased: i.purchased,
    wears: i.wears,
    'last worn': i.last_wear,
    'cost per wear': money(i.cpw, i.currency),
  }
  modal(
    i.name,
    `<div class="detail"><a href="${i.photo ? '/photos/' + i.photo : '#'}" ${i.photo ? 'target="_blank" rel="noopener"' : ''}>${well(i)}</a><dl>${Object.entries(
      values,
    )
      .filter(([, v]) => v != null && v !== '')
      .map(([k, v]) => `<dt>${esc(title(k))}</dt><dd>${esc(v)}</dd>`)
      .join(
        '',
      )}</dl></div><p class="block">${esc(i.notes)}</p><div class="rule"></div><div class="row flow between">${btn('edit', 'Edit piece', 'edit', '', i.slug)}${i.state !== 'in-wardrobe' || i.location !== 'home' ? btn('home', 'Return home', '', '', i.slug) : ''}${btn('wearOne', 'Worn today', 'check', 'primary', i.slug)}</div>`,
    'items · wear_log',
  )
}
function editItem(i = {}) {
  const fields = [
    'slug',
    'brand',
    'model',
    'subcategory',
    'colours',
    'fibre',
    'care_class',
    'size',
    'fit',
    'condition',
    'location',
    'state',
    'price',
    'currency',
    'purchased',
    'notes',
  ]
  const more = fields
    .map((k) => {
      const spec = snap.fields[k],
        value =
          k === 'colours'
            ? i.colours?.join(', ')
            : (i[k] ?? (k === 'currency' ? snap.currency : spec.default))
      return field(
        k,
        value,
        spec.enum || spec.anyOf?.[0].enum,
        !!spec.enum,
        k === 'price' ? 'number' : k === 'purchased' ? 'date' : k === 'notes' ? 'textarea' : 'text',
        k === 'colours' ? 'Colours, comma separated' : title(k),
      )
    })
    .join('')
  form(
    i.slug ? 'Edit piece' : 'Add piece',
    `<div class="fields">${field('name', i.name, null, true)}${field('category', i.category, categories(), true)}</div>
 <label class="drop">${icon('camera', 22)}<span>${i.photo ? 'Replace photo' : 'Drop a photo or choose a file *'}</span><input name="file" accept="image/jpeg,image/png,image/webp${snap.inbox?.heic?',.heic,.heif':''}" type="file" ${i.slug ? '' : 'required'}><img alt="" ${i.photo ? `src="/thumbs/${i.photo}"` : 'hidden'}></label>
 ${field('register', i.register || reg, snap.registers, true)}
 <details ${i.slug ? 'open' : ''}><summary>Garment details & care</summary><div class="fields">${more}</div></details>
 ${i.slug ? btn('delete', 'Delete piece', '', 'text', i.slug) : ''}`,
    i.slug ? 'Save changes' : 'Add to wardrobe',
    'items · local photos',
    async (data) => {
      const file = data.file
      delete data.file
      for (const [k, v] of Object.entries(data)) {
        if (!v) {
          if (!i.slug || k === 'slug' || k === 'currency') delete data[k]
          else data[k] = k === 'colours' ? [] : null
        }
      }
      if (file.size) {
        const body = new FormData()
        body.append('file', file)
        data.photo = (await api('/photos', 'POST', body)).photo
      }
      filters = {}
      await write(
        '/items' + (i.slug ? '/' + i.slug : ''),
        data,
        'Wardrobe updated',
        i.slug ? 'PATCH' : 'POST',
      )
    },
  )
  $('.drop input').onchange = (e) => {
    const img = $('.drop img')
    if (e.target.files.length) {
      if (img.src.startsWith('blob:')) URL.revokeObjectURL(img.src)
      img.src = URL.createObjectURL(e.target.files[0])
      img.hidden = false
      $('.drop span').textContent = e.target.files[0].name
    }
  }
}
function eventForm(id) {
  const v =
    Object.values(snap.care)
      .flat()
      .find((v) => v.id === +id) || {}
  const garments = Object.fromEntries(
    snap.items.filter((i) => i.state !== 'retired').map((i) => [i.slug, i.name]),
  )
  form(
    id ? 'Edit care' : 'Schedule care',
    field('item', v.item, garments, true) +
      field('kind', v.kind, ['clean', 'condition', 'store', 'air', 'inspect'], true) +
      field('due_date', v.due_date, null, false, 'date') +
      field('detail', v.detail, null, false, 'textarea'),
    'Save event',
    'care_events',
    (d) =>
      write(
        '/care' + (id ? '/' + id : ''),
        { ...d, due_date: d.due_date || null },
        'Care scheduled',
        id ? 'PATCH' : 'POST',
      ),
  )
}
function shopForm(v = {}) {
  form(
    v.id ? 'Edit entry' : 'Add to wishlist',
    `<div class="fields">${field('item', v.item, null, true)}${field('brand', v.brand)}${field('register', v.register, snap.registers)}${field('category', v.category, categories())}${field('price', v.price, null, false, 'number', `Price (${esc(snap.currency)})`)}${field('price_asof', v.price_asof, null, false, 'date', 'Price checked')}${field('status', v.status || 'pending', ['pending', 'approved', 'bought', 'dropped'], true)}</div>${field('url', v.url, null, false, 'url', 'Retailer URL')}${field('note', v.note, null, false, 'textarea')}`,
    'Save entry',
    'shopping',
    (d) => {
      for (const k of Object.keys(d)) if (!d[k]) d[k] = null
      if (d.price != null && +d.price !== v.price && (!d.price_asof || d.price_asof === v.price_asof))
        d.price_asof = snap.today
      return write(
        '/shopping' + (v.id ? '/' + v.id : ''),
        d,
        'Wishlist updated',
        v.id ? 'PATCH' : 'POST',
      )
    },
  )
}
function importForm() {
  modal(
    'Import wardrobe',
    `<p>Match existing pieces by slug. Blank cells keep their current values.</p>
 <div class="block"><a class="ember" href="/static/template.csv" download>Download CSV template ↓</a></div>
 <label class="block">Choose CSV or JSON<input type="file" accept=".csv,.json" id="upload"></label><div id="preview" class="block"></div>`,
    'import validation · items',
  )
  $('#upload').onchange = async (e) => {
    const file = e.target.files[0]
    $('#preview').innerHTML = ''
    if (!file) return
    await run(e.target, async () => {
      const data = {
        text: await file.text(),
        format: file.name.toLowerCase().endsWith('.json') ? 'json' : 'csv',
      }
      const result = await api('/import', 'POST', data)
      if (!$('#preview')) return
      $('#preview').innerHTML =
        `<p>${result.rows.length} rows · ${result.valid ? 'ready to import' : 'correct the highlighted errors before importing'}</p>
 <div class="scroll"><table><thead><tr><th>Row</th><th>Action / error</th><th>Slug</th><th>Name</th><th>Category</th><th>Register</th><th>Parsed values</th></tr></thead><tbody>
 ${result.rows.map((r) => `<tr class="${r.error ? 'err' : ''}"><td>${r.row}</td><td>${esc(r.error || r.action)}</td>${['slug', 'name', 'category', 'register'].map((k) => `<td>${esc(r.data?.[k])}</td>`).join('')}<td>${esc(JSON.stringify(r.data))}</td></tr>`).join('')}</tbody></table></div>
 ${result.valid ? '<button id="commit" class="primary block">Import pieces</button>' : ''}`
      if (result.valid)
        $('#commit').onclick = (e) =>
          run(e.currentTarget, async () => {
            const applied = await api('/import', 'POST', { ...data, commit: true })
            if (!applied.committed) throw Error('Validation changed. Select the file again.')
            filters = {}
            await updated('Wardrobe imported')
          })
    })
  }
}
async function api(path, method = 'GET', data) {
  const form = data instanceof FormData
  const r = await fetch('/api' + path, {
    method,
    headers: form || !data ? {} : { 'Content-Type': 'application/json' },
    body: form ? data : JSON.stringify(data),
  })
  const result = await r.json()
  if (!r.ok)
    throw Error(
      Array.isArray(result.detail)
        ? result.detail.map((v) => v.msg).join(', ')
        : result.detail || 'Could not complete request',
    )
  return result
}
function toast(message) {
  clearTimeout(timer)
  $('#toast').textContent = message
  timer = setTimeout(() => ($('#toast').textContent = ''), 4000)
}
async function run(control, fn) {
  if (busy) return
  busy = true
  if (control) control.disabled = true
  if (dialog.open) $('dialog .problem').textContent = ''
  try {
    await fn()
  } catch (err) {
    if (dialog.open) $('dialog .problem').textContent = err.message
    else toast(err.message)
  } finally {
    busy = false
    if (control) control.disabled = false
  }
}
async function updated(message) {
  dialog.close()
  await load()
  toast(message)
}
async function write(path, data, message, method = 'POST') {
  await api(path, method, data)
  await updated(message)
}
function actions(action, id) {
  const p = snap.proposals.find((v) => v.register === reg)
  const shop = snap.shopping.find((v) => v.id === +id)
  const payload = { items: p.items, register: reg }
  const wear = (selection) =>
    write(
      '/wear-outfit',
      { ...selection, weather: snap.weather.days.length ? JSON.stringify(snap.weather.days[0]) : null },
      'Wear recorded',
    )
  switch (action) {
    case 'close':
      return dialog.close()
    case 'switch':
      reg = id
      paint()
      document.querySelector('.segment [aria-pressed=true]').focus({ preventScroll: true })
      break
    case 'clear':
      filters = {}
      paint()
      break
    case 'photos':
      location.hash = 'inbox'
      break
    case 'new':
      return editItem()
    case 'edit':
      return editItem(items[id])
    case 'detail':
      return detail(items[id])
    case 'home':
      return write('/items/' + id, { state: 'in-wardrobe', location: 'home' }, 'Returned home', 'PATCH')
    case 'delete':
      return form(
        'Delete piece?',
        `<p>Delete ${esc(items[id].name)} permanently? Pieces with history can be retired instead.</p>`,
        'Delete permanently',
        'items',
        () => write('/items/' + id, undefined, 'Piece deleted', 'DELETE'),
      )
    case 'import':
      return importForm()
    case 'wear':
      return wear(payload)
    case 'wearOne':
      return wear({ items: [id], register: items[id].register })
    case 'wearLook': {
      const l = snap.outfits.find((v) => v.id === +id)
      return wear({ items: l.items, register: l.register })
    }
    case 'save':
      return form(
        'Save look',
        field('name', `${snap.registers[reg]} · ${snap.today}`, null, true, 'text', 'Look name'),
        'Save look',
        'outfits · outfit_items',
        (d) => write('/save-outfit', { ...payload, ...d }, 'Look saved'),
      )
    case 'image': {
      const j = snap.renders.find((v) => v.outfit_id === +id)
      return modal(
        'Lookbook',
        `<a href="${renderURL(j)}" target="_blank" rel="noopener"><img class="full" alt="Saved outfit render" src="${renderURL(j)}"></a>`,
        'outfits · render_jobs · ComfyUI',
      )
    }
    case 'render':
      return write('/render', { outfit_id: id === 'all' ? id : +id }, 'Render queued')
    case 'careEdit':
      return eventForm(id)
    case 'done':
      return write('/care/' + id, { done_date: snap.today }, 'Care completed', 'PATCH')
    case 'cancel':
      return write('/care/' + id, undefined, 'Care cancelled', 'DELETE')
    case 'shopEdit':
      return shopForm(shop)
    case 'gap':
      return shopForm({ ...snap.gaps[id], item: title(snap.gaps[id].detail) })
    case 'transition':
      return write(
        '/shopping/' + id,
        { status: { pending: 'approved', approved: 'bought' }[shop.status] || 'pending' },
        'Status updated',
        'PATCH',
      )
    case 'drop':
      return write('/shopping/' + id, undefined, 'Moved to archive', 'DELETE')
  }
}
const photos = photoInbox({
  api,
  snapshot: () => snap,
  esc,
  opts,
  src,
  dot,
  toast,
  modal,
  accepted: async (count) => {
    filters = {}
    const latest = await api('/snapshot')
    await load(latest)
    if (!latest.inbox.photos.length && tab === 'inbox') location.hash = 'wardrobe'
    toast(`${count} piece${count === 1 ? '' : 's'} added to your wardrobe`)
  },
})
const views = { today, wardrobe, looks, care, shopping, insights, inbox: photos.view }
function stamp() {
  const d = new Date(snap.updated_at)
  $('#date').textContent = new Date(snap.today + 'T12:00:00').toLocaleDateString('en-GB', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  })
  if (snap.collection) $('#date').textContent += ' · ' + snap.collection
  $('#stamp').textContent = 'updated ' + d.toLocaleTimeString('en-GB', { timeZone: snap.timezone })
  const age = Math.max(0, Math.floor((Date.now() - d) / 60000))
  $('footer').innerHTML =
    `<span class="row tight">${icon('lock', 14)} Local SQLite · egress ${snap.weather.error?.includes('disabled') ? 'disabled' : 'limited to Open-Meteo'}</span><span class="mono">src: snapshot.json · ${age < 1 ? 'just now' : age + 'm ago'}</span>`
}
function paint() {
  tab = Object.hasOwn(views, location.hash.slice(1)) ? location.hash.slice(1) : 'today'
  const parent = tab === 'inbox' ? 'wardrobe' : tab
  document.title = ['Habitus', snap.collection, tab === 'inbox' ? 'Photo inbox' : title(tab)]
    .filter(Boolean)
    .join(' · ')
  $('nav').innerHTML = tabs
    .map(
      (k) =>
        `<a href="#${k}" ${parent === k ? 'aria-current="page"' : ''}>${icon(k, 18)}${title(k)}${k === 'care' && snap.care.overdue.length + snap.care.today.length ? `<span class="count">${snap.care.overdue.length + snap.care.today.length}</span>` : ''}</a>`,
    )
    .join('')
  const active = $('nav [aria-current]')
  if (
    active.offsetLeft + active.offsetWidth > $('nav').scrollLeft + $('nav').clientWidth ||
    active.offsetLeft < $('nav').scrollLeft
  )
    active.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  main.innerHTML = views[tab]()
  if (tab === 'inbox') photos.render()
  stamp()
}
async function load(data = null) {
  snap = data || (await api('/snapshot'))
  items = Object.fromEntries(snap.items.map((i) => [i.slug, i]))
  if (!reg || !Object.hasOwn(snap.registers, reg)) reg = Object.keys(snap.registers)[0]
  paint()
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-action]')
  if (b) run(b, () => actions(b.dataset.action, b.dataset.id))
})
main.addEventListener('input', (e) => {
  if (e.target.closest('.filters')) {
    filters[e.target.name] = e.target.value
    $('#results').innerHTML = wardrobeGrid()
  }
})
dialog.addEventListener('close', () => {
  const img = dialog.querySelector('.drop img')
  if (img?.src.startsWith('blob:')) URL.revokeObjectURL(img.src)
})
window.onhashchange = () => {
  dialog.close()
  if (snap) paint()
  window.scrollTo(0, 0)
}
$('#refresh').innerHTML = icon('refresh')
$('#refresh').onclick = (e) =>
  run(e.currentTarget, async () => {
    await load(await api('/refresh', 'POST'))
    toast('Snapshot refreshed')
  })
async function poll() {
  const rendering = snap?.renders.some((j) => ['queued', 'rendering'].includes(j.status))
  if (!busy && !dialog.open && !document.hidden && !document.activeElement.closest('.filters')) {
    try {
      if (tab === 'inbox') {
        photos.sync(await api('/inbox'))
        stamp()
      } else {
        const current = await api('/snapshot')
        if (
          !busy &&
          !dialog.open &&
          tab !== 'inbox' &&
          (current.updated_at !== snap?.updated_at || current.inbox?.revision !== snap?.inbox?.revision)
        )
          await load(current)
        else if (snap) stamp()
      }
    } catch {
      $('#stamp').textContent = 'offline'
    }
  }
  setTimeout(
    poll,
    tab === 'inbox' ? (photos.working() ? 1200 : 3500) : rendering || tab === 'looks' ? 1800 : 5000,
  )
}
load()
  .catch((err) => (main.innerHTML = empty(err.message)))
  .finally(() => setTimeout(poll, 2000))
