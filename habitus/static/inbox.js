import { icon } from './icons.js'

// Keep input focus, selection and unsent corrections intact while suggestions arrive.
export function photoInbox({ api, snapshot, esc, opts, src, dot, toast, accepted, modal }) {
  const $ = (s) => document.querySelector(s)
  const active = () => Boolean($('#photo-inbox'))
  const inbox = () => snapshot().inbox
  const selected = new Set()
  const pending = new Map()
  let queue = Promise.resolve(),
    saveTimer,
    uploading = 0,
    total = 0,
    duplicates = 0,
    added = 0
  let failures = [],
    editing = false,
    error = '',
    settling = false
  const working = (d) => ['queued', 'analysing'].includes(d.status)
  const ready = (d) => d.category && !working(d)
  const eligible = () => inbox().photos.filter((d) => !selected.size || selected.has(d.id))
  const ids = (rows) => rows.map((d) => d.id)
  const saving = () => editing || pending.size
  function view() {
    const accept =
      'image/jpeg,image/png,image/webp' + (inbox().heic ? ',image/heic,image/heif,.heic,.heif' : '')
    return `<section id="photo-inbox">
      <a class="row tight back-link" href="#wardrobe">${icon('arrow', 15)} Wardrobe</a>
      <div class="row between pagehead"><h1>Photo inbox</h1>
        <span class="row tight sub" id="draft-state" role="status"></span>
      </div>
      <div id="drop-photos" class="panel">
        <div class="examples" aria-hidden="true">${['coat', 'ivory', 'shoes'].map((n) => `<img alt="" src="/static/demo/${n}.webp">`).join('')}</div>
        <div class="grow">
          <h2>Start with photos</h2>
          <p>Drop, paste or choose several at once. One piece per photo.</p>
          <small>${inbox().vision ? 'Suggestions run on this device.' : 'Colour and filename suggestions run locally.'} Review now or come back later.</small>
        </div>
        <div class="row flow capture-buttons">
          <button data-capture="camera" class="phone-camera">${icon('camera')}Take photo</button>
          <button data-capture="choose" class="primary">${icon('upload')}Choose photos</button>
          <input id="pick-photos" type="file" accept="${accept}" multiple hidden>
          <input id="take-photo" type="file" accept="image/*" capture="environment" hidden>
        </div>
      </div>
      <div id="batch-status" aria-live="polite"></div>
      <div id="draft-error" role="alert"></div>
      <div id="draft-list" hidden>
        <div class="row flow batch-tools">
          <label class="row tight batch-check"><input type="checkbox" id="check-all"><span id="draft-count"></span></label>
          <span class="sub" id="outstanding"></span><div class="spacer"></div>
          <div class="row tight batch-apply">
            <select id="batch-category" aria-label="Apply category"><option value="">Category for all</option>${opts(snapshot().categories)}</select>
            <select id="batch-register" aria-label="Apply register"><option value="">Register for all</option>${opts(snapshot().registers)}</select>
          </div>
          <div class="row tight batch-primary">
            <button type="button" class="text" id="discard-drafts" data-capture="discard" hidden>Discard</button>
            <button type="button" class="primary" data-capture="accept" id="accept-drafts"></button>
          </div>
        </div>
        <div class="draft-cards" id="draft-cards"></div>
      </div>
      <p id="draft-tip" class="sub">${icon('lock', 14)} Only pieces you add will appear in your wardrobe, outfits and insights.</p>
      ${src('photo_drafts · local photos · ' + (inbox().vision ? 'local vision model' : 'colour sampling and filenames'))}
    </section>`
  }
  function card(d) {
    const name = esc(d.filename)
    const busy = working(d)
    return `<article class="panel draft" data-draft="${d.id}">
      <div class="well">
        <a href="/drafts/photos/${d.photo}" target="_blank" rel="noopener" title="Open full photo"><img alt="${name}" loading="lazy" src="/drafts/thumbs/${d.photo}"></a>
        <input type="checkbox" class="photo-check" aria-label="Select ${name}" ${selected.has(d.id) ? 'checked' : ''}>
        <span class="chip ${busy ? 'ember' : d.category ? 'ok' : 'warn'}">${busy ? (d.status === 'analysing' ? 'Analysing…' : 'Queued') : d.category ? 'Ready' : 'Choose category'}</span>
      </div>
      <div class="draft-fields">
        <span class="sub ellipsis" title="${name}">${name}</span>
        <label>Name<input maxlength="180" name="name" value="${esc(d.name)}" placeholder="${busy ? 'Analysing…' : 'From colour and category'}"></label>
        <div class="pair">
          <label>Category<select name="category">${opts(snapshot().categories, d.category, 'Choose…')}</select></label>
          <label>Colour<span class="colour-input">${dot(d.colours[0])}<input name="colours" value="${esc(d.colours.join(', '))}" maxlength="180"></span></label>
        </div>
        <label>Register<select name="register">${opts(snapshot().registers, d.register)}</select></label>
        <details><summary>Brand &amp; fibre</summary>
          <div class="pair"><label>Brand<input name="brand" value="${esc(d.brand)}" maxlength="180"></label>
          <label>Fibre<input name="fibre" value="${esc(d.fibre)}" maxlength="180"></label></div>
        </details>
        ${d.status === 'failed' ? `<div class="sub">Local analysis unavailable. Edit here or <button class="text" data-capture="retry">retry</button>.</div>` : ''}
      </div>
    </article>`
  }
  function progress() {
    if (!active()) return
    const summary = []
    if (uploading) summary.push(`Saving photo ${total - uploading + 1} of ${total}…`)
    else if (added) summary.push(`${added} saved to inbox`)
    if (duplicates) summary.push(`${duplicates} already in your inbox or wardrobe`)
    if (failures.length) summary.push(`${failures.length} could not be added`)
    $('#batch-status').innerHTML = summary.length
      ? `<div class="line row between"><small>${summary.map(esc).join(' · ')}</small>${uploading ? '' : '<button class="icon" aria-label="Dismiss upload report" data-capture="dismiss">' + icon('close', 14) + '</button>'}</div>${failures.map((s) => `<p class="problem">${esc(s)}</p>`).join('')}`
      : ''
  }
  function render() {
    if (!active()) return
    const drafts = inbox().photos,
      grid = $('#draft-cards'),
      all = $('#check-all')
    const count = drafts.length
    const known = new Set(ids(drafts))
    for (const id of selected) if (!known.has(id)) selected.delete(id)
    for (const el of [...grid.children]) if (!known.has(+el.dataset.draft)) el.remove()
    for (const d of drafts) {
      let el = grid.querySelector(`[data-draft="${d.id}"]`)
      const version = JSON.stringify(d)
      if (
        !el ||
        (el.version !== version &&
          !el.contains(document.activeElement) &&
          !pending.has(d.id) &&
          !editing)
      ) {
        const open = el?.querySelector('details').open
        const tmp = document.createElement('template')
        tmp.innerHTML = card(d)
        const replacement = tmp.content.firstElementChild
        replacement.version = version
        if (open) replacement.querySelector('details').open = true
        if (el) el.replaceWith(replacement)
        else grid.append(replacement)
        el = replacement
      }
      el.querySelector('.photo-check').checked = selected.has(d.id)
      el.classList.toggle('chosen', selected.has(d.id))
    }
    $('#draft-list').hidden = !count
    $('#photo-inbox').classList.toggle('has-drafts', !!count)
    const waiting = drafts.filter(working).length,
      missing = drafts.filter((d) => !working(d) && !d.category).length
    const add = eligible().filter(ready).length
    $('#draft-state').innerHTML =
      icon('lock', 14) +
      (error && pending.size
        ? 'Edits not saved'
        : saving()
          ? 'Saving edits…'
          : count
            ? 'Drafts saved locally'
            : 'Local only')
    all.checked = count > 0 && selected.size === count
    all.indeterminate = !!selected.size && !all.checked
    $('#draft-count').textContent = selected.size
      ? `${selected.size} selected`
      : `${count} draft${count === 1 ? '' : 's'}`
    $('#outstanding').textContent = [
      waiting ? `${waiting} in progress` : '',
      missing ? `${missing} need a category` : '',
    ]
      .filter(Boolean)
      .join(' · ')
    for (const key of ['category', 'register']) {
      $('#batch-' + key).options[0].textContent =
        `${key === 'category' ? 'Category' : 'Register'} for ${selected.size ? 'selection' : 'all'}`
    }
    $('#discard-drafts').hidden = !selected.size
    const accept = $('#accept-drafts')
    accept.textContent = `${selected.size ? 'Add selected' : 'Add ready'} (${add})`
    accept.disabled = !add || settling || !!uploading || (selected.size > 0 && add !== selected.size)
    $('#draft-error').innerHTML = error
      ? `<p class="problem">${esc(error)} ${pending.size ? '<button data-capture="save">Retry save</button>' : ''}</p>`
      : ''
    progress()
  }
  function sync(data) {
    if (!snapshot().inbox || Date.parse(data.revision) >= Date.parse(inbox().revision))
      snapshot().inbox = data
    render()
  }
  async function refresh() {
    const data = await api('/inbox')
    sync(data)
  }
  function serial(fn) {
    queue = queue.then(async () => {
      try {
        error = ''
        await fn()
      } catch (e) {
        error = e.message || 'Could not save this change.'
      } finally {
        render()
      }
    })
    return queue
  }
  async function flush() {
    clearTimeout(saveTimer)
    for (const [id, fields] of [...pending]) {
      pending.delete(id)
      editing = true
      try {
        sync(await api('/inbox', 'PATCH', { ids: [id], fields }))
      } catch (e) {
        pending.set(id, { ...fields, ...pending.get(id) })
        throw e
      } finally {
        editing = false
      }
    }
  }
  async function upload(files) {
    if (!files.length || settling) return
    if (!uploading) {
      failures = []
      duplicates = added = total = 0
    }
    selected.clear()
    total += files.length
    uploading += files.length
    if (!active()) location.hash = 'inbox'
    progress()
    for (const f of files) {
      try {
        if (f.size > 12 * 1024 * 1024) throw Error('Choose a photo up to 12 MiB')
        const data = new FormData()
        data.append('file', f)
        const result = await api('/inbox', 'POST', data)
        if (result.duplicate) duplicates++
        else added++
      } catch (e) {
        failures.push(`${f.name} — ${e.message}`)
      }
      uploading--
      progress()
      if (!uploading || uploading % 4 === 0) {
        try {
          await refresh()
        } catch (e) {
          error = e.message
          render()
        }
      }
    }
    if (!active()) toast(`${added} photos saved in the inbox`)
  }
  function act(action, el) {
    if (action === 'choose' || action === 'camera')
      return $(action === 'choose' ? '#pick-photos' : '#take-photo').click()
    if (action === 'dismiss') {
      failures = []
      duplicates = added = 0
      progress()
      return
    }
    if (action === 'save') return serial(flush)
    if (action === 'retry') {
      const id = +el.closest('article').dataset.draft
      return serial(async () => sync(await api('/inbox/retry', 'POST', { ids: [id] })))
    }
    if (action === 'discard') {
      modal(
        'Discard selected drafts?',
        `<p>This removes ${selected.size} selected photo draft${selected.size === 1 ? '' : 's'} from the inbox. Wardrobe pieces are unaffected.</p><div class="row block"><button data-action="close">Keep drafts</button><button class="primary" data-capture="confirm-discard">Discard selected</button></div>`,
        'photo_drafts',
      )
      return
    }
    if (settling) return
    settling = true
    if (action === 'confirm-discard') $('dialog').close()
    serial(async () => {
      try {
        await flush()
        if (action === 'accept') {
          const batch = eligible().filter(ready)
          if (!batch.length || (selected.size && selected.size !== batch.length))
            throw Error('Choose categories for the selected photos first.')
          const result = await api('/inbox/accept', 'POST', { ids: ids(batch) })
          selected.clear()
          added = 0
          await accepted(result.slugs.length)
        } else if (action === 'confirm-discard') {
          sync(await api('/inbox', 'DELETE', { ids: [...selected] }))
          added = 0
        }
      } finally {
        settling = false
      }
    })
  }
  document.addEventListener('click', (e) => {
    const button = e.target.closest('[data-capture]')
    if (button) act(button.dataset.capture, button)
  })
  document.addEventListener('change', (e) => {
    if (!active()) return
    const el = e.target
    if (el.type === 'file' && el.closest('#photo-inbox')) {
      const files = Array.from(el.files)
      el.value = ''
      upload(files)
    } else if (el.id === 'check-all') {
      selected.clear()
      if (el.checked) for (const d of inbox().photos) selected.add(d.id)
      render()
    } else if (el.matches('.photo-check')) {
      const id = +el.closest('article').dataset.draft
      if (el.checked) selected.add(id)
      else selected.delete(id)
      render()
    } else if (el.matches('#batch-category,#batch-register') && el.value) {
      const fields = { [el.id.slice(6)]: el.value },
        batch = ids(eligible())
      el.value = ''
      serial(async () => {
        await flush()
        sync(await api('/inbox', 'PATCH', { ids: batch, fields }))
      })
    } else if (el.closest('.draft-fields')) serial(flush)
  })
  document.addEventListener('input', (e) => {
    const el = e.target,
      article = el.closest('[data-draft]')
    if (!article || !el.name) return
    const id = +article.dataset.draft
    const fields = pending.get(id) || {}
    fields[el.name] =
      el.name === 'colours'
        ? el.value
            .split(/[,|;]/)
            .map((v) => v.trim())
            .filter(Boolean)
        : el.value.trim() || null
    pending.set(id, fields)
    clearTimeout(saveTimer)
    saveTimer = setTimeout(() => serial(flush), 400)
    $('#draft-state').textContent = 'Saving edits…'
  })
  document.addEventListener('focusout', (e) => {
    if (e.target.closest('.draft-fields')) setTimeout(render, 0)
  })
  const canDrop = () => ['#wardrobe', '#inbox'].includes(location.hash) && !$('dialog').open
  for (const type of ['dragover', 'drop', 'dragleave']) {
    document.addEventListener(type, (e) => {
      if (!canDrop() || !e.dataTransfer.types.includes('Files')) return
      e.preventDefault()
      document.body.classList.toggle('drag-files', type === 'dragover')
      if (type === 'drop') upload([...e.dataTransfer.files])
    })
  }
  document.addEventListener('paste', (e) => {
    if (canDrop() && e.clipboardData.files.length) {
      e.preventDefault()
      upload([...e.clipboardData.files])
    }
  })
  window.addEventListener('beforeunload', (e) => {
    if (saving() || uploading) {
      e.preventDefault()
      e.returnValue = true
    }
  })
  return { view, render, sync, working: () => inbox()?.photos.some(working) || uploading }
}
