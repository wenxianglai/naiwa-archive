const $ = id => document.getElementById(id)
const paths = {
  reload: "M20 10a8 8 0 1 0 0 5M20 4v6h-6",
  folder: 'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z M3 10h18',
  plus: 'M12 5v14M5 12h14', close: 'M6 6l12 12M18 6 6 18',
  inbox: 'M3 13l4-9h10l4 9v7H3zM3 13h5l2 3h4l2-3h5',
  archive: 'M3 4h18v5H3zM5 9v11h14V9m-9 4h4',
  help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2c-1 1-2 1-2 3m0 3v.2',
  save: 'M4 3h13l4 4v14H3V3zM8 3v6h8V3M7 21v-8h10v8',
  tag: 'M3 3h9l10 10-9 9L3 12zM8 8h.1',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
  zoom: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6M7 10h6m-3-3v6',
  left: 'M15 6l-6 6 6 6', right: 'M9 6l6 6-6 6', download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
  const p = document.createElementNS(svg.namespaceURI, 'path')
  p.setAttribute('d', paths[name])
  for (const [attr, value] of Object.entries({viewBox: '0 0 24 24', stroke: 'currentColor',
    fill: 'none', 'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true'}))
    svg.setAttribute(attr, value)
  svg.append(p)
  return svg
}
document.querySelectorAll('[data-icon]').forEach(el => el.replaceWith(icon(el.dataset.icon)))
const el = (type, text, cls = '') => {
  const node = document.createElement(type)
  node.textContent = text
  node.className = cls
  return node
}
import {organizer} from './organize.js'
let trash = []
let mode = 'new', pending = [], library = [], current = null, visible = [], draft = null
let busy = false, storage = '', timer, draftFailed = false, folderName = ''
const isNew = () => mode === 'new'
const items = () => isNew() ? pending : library
const meta = row => ({name: row.name ?? null, tag: [...row.tag], series: row.series})
const dirty = () => !isNew() && current && JSON.stringify(meta(current)) !== JSON.stringify(draft)
const editable = () => current && (!isNew() || current.state === 'ready')
const selected = () => pending.filter(r => r.state === 'ready' && r.include)
const marked = r => r.tag.length > 0 || !!r.series || !!r.name
const display = r => r.file ? r.file.name : '#' + r.id + (r.name ? ' · ' + r.name : '')
const imageUrl = (r, size = 'original') => r.file ? r.url : '/library/' + r.id + '/image?size=' + size
const codeLength = s => [...s].length
const draftKey = digest => 'naiwa:v1:' + digest

function toast(text) {
  $('toast').textContent = text
  $('toast').hidden = false
  clearTimeout(timer)
  timer = setTimeout(() => { $('toast').hidden = true }, 3000)
}
function warn(text) {
  $('notice').hidden = !text
  $('notice').textContent = text
}
function ask(title, text, ok, cancel = '取消', alternate = false) {
  $('dialogTitle').textContent = title
  $('dialogText').textContent = text
  $('cancel').hidden = !cancel
  $('cancel').textContent = cancel
  $('ok').textContent = ok
  const modal = $('dialog')
  modal.returnValue = ''
  $('ok').onclick = () => modal.close('yes')
  $('cancel').onclick = () => modal.close(alternate ? 'files' : '')
  modal.showModal()
  return new Promise(resolve => { modal.onclose = () => resolve(modal.returnValue === 'yes') })
}
function lock(value) {
  busy = value
  $('organizer').inert = $('workspace').inert = $('empty').inert = $('batch').inert = document.querySelector('header').inert = busy
}
async function api(path, method = 'GET', body, extra = {}) {
  const headers = {'X-Naiwa-Admin': '1', ...extra}
  if (body) headers['Content-Type'] = body instanceof File ? 'application/octet-stream' : 'application/json'
  let response
  try { response = await fetch(path, {method, body, headers}) }
  catch { throw new Error('无法连接本地服务，请检查 VS Code 中的任务和源文件。') }
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '操作失败，请检查输入或本地服务')
  return data
}
async function refresh() {
  const res = await api('/library')
  if (!Array.isArray(res.trash)) throw Error('请先在 VS Code 停止并重启旧版 Local Admin 和 API，再刷新页面。')
  library = res.items
  trash = res.trash
  const byId = new Map([...library,...trash].map(r => [r.id,r]))
  for (const row of pending) {
    const saved = byId.get(row.id)
    if (saved && saved.digest === row.digest) Object.assign(row,meta(saved),{deleted:saved.deleted})
  }
  storage = res.storage
  $('connection').textContent = '本地图库'
  $('connection').title = storage
  $('connection').className = 'online'
  $('nOld').textContent = library.length
}

function setFilters() {
  $('query').dataset.last = ''
  $('filter').dataset.last = 'all'
  $('query').value = ''
  $('query').placeholder = isNew() ? '文件名、标签、系列' : '编号、标签、系列'
  const filters = [['all','全部图片'],['empty','未标注'],['marked','已标注']]
  if (isNew()) filters.push(['ready','待入库'],['duplicate','重复'],['error','有问题'],['imported','已导入'])
  $('filter').replaceChildren(...filters.map(([id, name]) => new Option(name, id)))
}
function matches(row) {
  const key = $('query').value.trim().toLowerCase()
  if (key && ![display(row), row.name || '', ...row.tag, row.series || ''].some(s => s.toLowerCase().includes(key))) return false
  const filter = $('filter').value
  if (filter === 'all') return true
  if (filter === 'empty' || filter === 'marked')
    return (!isNew() || row.state === 'ready') && marked(row) === (filter === 'marked')
  return filter === 'error' ? !!row.error : row.state === filter
}
function caption(row) {
  if (row.error) return '检查失败'
  if (row.state === 'duplicate') return row.id ? '重复 · #' + row.id : '批次内重复'
  if (row.state === 'imported') return '已导入 · #' + row.id
  if (row.file && !row.include) return '已跳过'
  return (row.file && row.name) || row.tag.join(' · ') || row.series || (row.name ? '已命名' : '未标注')
}
function decorate(btn, row) {
  btn.classList.toggle('active', row === current)
  btn.querySelector('small').textContent = caption(row)
  const badge = btn.querySelector('em')
  badge.textContent = row.error ? '!' : row.state === 'duplicate' ? '↗' : marked(row) || row.state === 'imported' ? '✓' : ''
  badge.className = row.error ? 'warn' : ''
}
function drawList() {
  const buttons = visible.map(row => {
    const btn = el('button', '', 'file')
    if (imageUrl(row, 320)) {
      const pic = document.createElement('img')
      pic.loading = 'lazy'
      pic.alt = ''
      pic.src = imageUrl(row, 320)
      btn.append(pic)
    } else btn.append(el('div','','placeholder'))
    const label = el('span','')
    label.append(el('strong',display(row)), el('small',''))
    btn.title = display(row)
    btn.append(label, el('em',''))
    btn.onclick = () => select(row)
    decorate(btn, row)
    return btn
  })
  $('list').replaceChildren(...buttons)
  reveal()
}
function reveal() {
  const btn = $('list').querySelector('.active')
  if (btn) btn.scrollIntoView({block:'nearest', inline:'nearest'})
}
function stats() {
  $('nNew').textContent = pending.filter(r => r.state === 'ready').length
  $('nOld').textContent = library.length
  if (!isNew()) return
  const rows = selected(), count = rows.filter(marked).length
  $('stats').textContent = '已标注 ' + count + ' / ' + rows.length + '　·　重复 ' +
    pending.filter(r => r.state === 'duplicate').length + '　·　异常 ' + pending.filter(r => r.error).length
  $('bar').max = rows.length || 1
  $('bar').value = count
  $('importText').textContent = '批量入库 (' + rows.length + ')'
  $('import').disabled = !rows.length
  $('export').disabled = !pending.some(r => r.include && ['ready','imported'].includes(r.state))
}
function choose(row) {
  current = row
  draft = row ? meta(row) : null
  $('tag').value = ''
  $('imageName').value = draft?.name || ''
  $('series').value = draft?.series || ''
  const index = visible.indexOf(row)
  $('position').textContent = (index + 1) + ' / ' + visible.length
  $('prev').disabled = index <= 0
  $('next').disabled = index < 0 || index + 1 >= visible.length
  $('filename').textContent = row ? display(row) : '没有匹配的图片'
  $('resolution').textContent = row?.width ? row.width + ' × ' + row.height + ' · ' + row.extension.toUpperCase() : ''
  $('picture').hidden = $('zoom').disabled = !row || !imageUrl(row)
  $('blank').textContent = !row ? '试试其他关键词或筛选条件' : ''
  if (!$('picture').hidden) $('picture').src = imageUrl(row)
  else $('picture').removeAttribute('src')
  $('fields').hidden = !row
  $('error').textContent = row?.error || ''
  $('info').textContent = row?.note || ''
  $('includeLabel').hidden = !isNew() || !editable()
  $('include').checked = !!row?.include
  $('original').textContent = row?.deleted ? '前往批量整理，在回收站恢复' : '编辑已入库的原图'
  $('original').hidden = !isNew() || !row?.id
  $('save').hidden = $('revert').hidden = isNew() || !row
  for (const id of ['imageName','tag','add','series','clearSeries']) $(id).disabled = !editable()
  $('fields').scrollTop = 0
  updateEditor()
}
function render(target) {
  document.body.dataset.mode = mode
  $('organizer').hidden = mode !== 'organize'
  $('organize').setAttribute('aria-pressed', mode === 'organize')
  if (mode === 'organize') {
    $('pending').setAttribute('aria-pressed', false)
    $('stored').setAttribute('aria-pressed', false)
    $('workspace').hidden = $('empty').hidden = $('batch').hidden = true
    current = draft = null
    $('tag').value = ''
    return grid.render()
  }
  $('pending').setAttribute('aria-pressed', isNew())
  $('stored').setAttribute('aria-pressed', !isNew())
  $('workspace').hidden = !items().length
  $('batch').hidden = !isNew() || !pending.length
  $('empty').hidden = !!items().length
  $('emptyTitle').textContent = isNew() ? '选择要标注的奶蛙' : '图库还是空的'
  $('emptyText').textContent = isNew() ? '拖放图片到这里，或选择一个本地文件夹' : '选择本地图片并完成入库后，就可以在这里修改名称、标签和系列。'
  $('listTitle').textContent = isNew() ? folderName : '已入库 · ' + library.length
  $('change').title = isNew() ? '更换批次' : '刷新图库'
  $('change').setAttribute('aria-label', $('change').title)
  $('change').replaceChildren(icon(isNew() ? 'folder' : 'reload'))
  visible = items().filter(matches)
  choose(visible.includes(target) ? target : visible[0] || null)
  drawList()
  stats()
}
function popular(field) {
  const counts = new Map()
  for (const r of [...library, ...pending.filter(r => r.state === 'ready')]) {
    for (const label of field === 'tag' ? r.tag : [r.series]) {
      if (label) counts.set(label, (counts.get(label) || 0) + 1)
    }
  }
  if (field === 'tag') for (const t of ['经典','模式','艺术']) if (!counts.has(t)) counts.set(t,0)
  return [...counts.keys()].sort((a,b) => counts.get(b) - counts.get(a))
}
function chip(text, handler, active = false, remove = false) {
  const button = el('button',text,'chip' + (active ? ' selected' : ''))
  button.disabled = !editable()
  button.onclick = handler
  if (remove && editable()) {
    button.append(icon('close'))
    button.setAttribute('aria-label','移除标签 ' + text)
  }
  return button
}
function updateEditor() {
  const unsaved = dirty() || (!isNew() && !!$('tag').value.trim())
  $('status').textContent = !current ? '' : !isNew() ? (unsaved ? '尚未保存' : '已保存') :
    !editable() ? caption(current) : draftFailed ? '草稿保存失败' : '自动保存草稿'
  $('save').disabled = $('revert').disabled = !unsaved
  if (!current) return
  $('tokens').replaceChildren(...draft.tag.map(t => chip(t, () => toggle(t), true, true)))
  const tags = popular('tag'), series = popular('series')
  $('tagNames').replaceChildren(...tags.filter(t => !draft.tag.includes(t)).map(t => new Option(t,t)))
  $('seriesNames').replaceChildren(...series.map(s => new Option(s,s)))
  $('suggestions').replaceChildren(...tags.slice(0,12).map(t => chip(t, () => toggle(t), draft.tag.includes(t))))
  $('seriesChips').replaceChildren(...series.slice(0,6).map(s => chip(s, () => setSeries(s), draft.series === s)))
  $('clearSeries').disabled = !editable() || !$('series').value
}
function changed() {
  if (isNew()) {
    Object.assign(current, meta(draft), {include:$('include').checked})
    try {
      localStorage.setItem(draftKey(current.digest), JSON.stringify({...meta(current), include:current.include}))
      draftFailed = false
    } catch { draftFailed = true; warn('浏览器无法保存草稿，请在离开前导出 manifest。') }
    const active = $('list').querySelector('.active')
    if (active) decorate(active,current)
    stats()
  }
  updateEditor()
}
function toggle(text) {
  draft.tag = draft.tag.includes(text) ? draft.tag.filter(t => t !== text) : [...draft.tag,text]
  changed()
}
function addTag() {
  const value = $('tag').value.trim()
  if (codeLength(value) > 40) { toast('单个标签最多 40 个字符'); $('tag').focus(); return false }
  $('tag').value = ''
  if (value && !draft.tag.includes(value)) { draft.tag.push(value); changed() }
  else if (value) updateEditor()
  return true
}
function setSeries(value) {
  if (codeLength(value.trim()) > 40) {
    $('series').value = draft.series || ''
    toast('系列名最多 40 个字符')
    return
  }
  if ($('series').value !== value) $('series').value = value
  draft.series = value.trim() || null
  changed()
}
function finish() {
  if (!editable()) return true
  if (!addTag()) return false
  return true
}
async function mayLeave() {
  if (!finish()) return false
  if (!dirty()) return true
  return ask('放弃未保存的修改？','这张已入库图片的名称、标签或系列有改动。返回后可以先点「保存修改」。','放弃修改','返回')
}
async function select(row) {
  if (!row || row === current || !(await mayLeave())) return
  $('list').querySelector('.active')?.classList.remove('active')
  choose(row)
  $('list').children[visible.indexOf(row)].classList.add('active')
  reveal()
}
async function switchMode(next, id) {
  if (busy || !(await mayLeave())) return
  lock(true)
  try {
    if (next === 'old') await refresh()
    mode = next
    if (mode === 'organize') grid.reset(!!id)
    setFilters()
    await render(id ? library.find(r => r.id === id) : null)
  } catch (e) { warn(e.message) }
  finally { lock(false) }
}

function parseMetadata(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) ||
      Object.keys(value).some(key => !['name','tag','series'].includes(key))) throw Error('只能填写 name、tag 和 series')
  const labels = value.tag === undefined ? [] : value.tag
  if (!Array.isArray(labels)) throw Error('tag 必须是数组')
  function clean(s) {
    if (typeof s !== 'string' || !s.trim() || codeLength(s.trim()) > 40) throw Error('名称、标签或系列必须为 1–40 个字符')
    return s.trim()
  }
  return {name:value.name == null ? null : clean(value.name), tag:[...new Set(labels.map(clean))], series:value.series == null ? null : clean(value.series)}
}
function restore(row, defaults) {
  try {
    const saved = JSON.parse(localStorage.getItem(draftKey(row.digest)))
    if (saved) return {...parseMetadata({
      name:Object.hasOwn(saved,'name') ? saved.name : defaults?.name, tag:saved.tag, series:saved.series
    }), include:saved.include !== false}
  } catch { warn('部分草稿无法读取，请核对图片信息。') }
  return {...(defaults || {name:null,tag:[],series:null}), include:true}
}
async function loadFiles(files) {
  if (busy || !files.length || !(await mayLeave())) return
  if (pending.length && !await ask('更换当前批次？','已保存的标注会在下次选择相同图片时恢复。未导入的图片不会写入图库。','更换批次')) return
  lock(true)
  try {
    warn('')
    await refresh()
    const top = files.filter(f => !f.name.startsWith('.') && (f.webkitRelativePath || '').split('/').length <= 2)
    const manifest = top.find(f => f.name === 'manifest.json')
    const sorted = top.filter(f => f !== manifest).sort((a,b) => a.name.localeCompare(b.name,'en',{numeric:true}))
    if (!sorted.length) throw Error('没有找到图片，请选择直接包含图片的文件夹。')
    const names = new Set(sorted.map(f => f.name))
    if (sorted.length !== names.size) throw Error('有多个文件同名，请分批选择。')
    const defaults = new Map()
    if (manifest) {
      try {
        const data = JSON.parse(await manifest.text())
        if (!data || typeof data !== 'object' || Array.isArray(data)) throw Error('需要文件名与标注的对应表')
        for (const [name,value] of Object.entries(data)) {
          if (!names.has(name)) throw Error('找不到 ' + name)
          defaults.set(name,parseMetadata(value))
        }
      } catch (e) { throw Error('manifest.json 读取失败：' + e.message) }
    }
    const rows = [], byHash = new Map()
    for (const file of sorted) {
      toast('正在检查图片 ' + (rows.length + 1) + ' / ' + sorted.length)
      const row = {file, name:null, tag:[], series:null, include:false}
      try {
        if (!file.size) throw Error('文件为空')
        const res = await api('/inspect','POST',file)
        row.digest = res.digest
        if (res.existing) {
          Object.assign(row, res.existing, {state:'duplicate',note:'图库中已有相同文件，不会重复入库。'})
        } else {
          Object.assign(row, res)
          const first = byHash.get(row.digest)
          if (first) Object.assign(row, {state:'duplicate',note:'与本批次的 ' + first.file.name + ' 相同，请标注第一张。'})
          else {
            Object.assign(row, restore(row,defaults.get(file.name)), {state:'ready'})
            byHash.set(row.digest,row)
          }
        }
        row.url = URL.createObjectURL(file.slice(0,file.size,row.extension === 'png' ? 'image/png' : 'image/jpeg'))
      } catch (e) { row.state = 'error'; row.error = e.message }
      rows.push(row)
    }
    for (const r of pending) if (r.url) URL.revokeObjectURL(r.url)
    pending = rows
    folderName = files[0].webkitRelativePath?.split('/')[0] || '本次选图'
    mode = 'new'
    setFilters()
    render(pending.find(r => r.state === 'ready' && !marked(r)) || selected()[0])
    toast('检查完成，可导入 ' + selected().length + ' 张')
  } catch (e) { warn(e.message) }
  finally { lock(false) }
}
async function save() {
  if (busy || isNew() || !current || !finish() || !dirty()) return
  lock(true)
  try {
    const result = await api('/library/' + current.id,'PUT',
      JSON.stringify({previous:meta(current), metadata:draft}))
    Object.assign(current,result)
    for (const row of pending) if (row.id === current.id) Object.assign(row,meta(result))
    warn('')
    toast('已保存 #' + result.id + ' 的图片信息')
    render(current)
  } catch (e) { warn(e.message) }
  finally { lock(false) }
}
function exportManifest() {
  if (!finish()) return
  const entries = pending.filter(r => r.include && ['ready','imported'].includes(r.state))
  const data = Object.fromEntries(entries.map(r => [r.file.name,meta(r)]))
  const a = document.createElement('a')
  a.download = 'manifest.json'
  a.href = URL.createObjectURL(new Blob([JSON.stringify(data,null,2) + '\n'],{type:'application/json'}))
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href),3000)
  toast('已导出 ' + entries.length + ' 张的标注')
}
async function submit() {
  if (busy || !finish()) return
  const rows = selected()
  if (!rows.length) return
  const unmarked = rows.filter(r => !marked(r)).length
  const message = '将按文件名顺序导入 ' + rows.length + ' 张图片（包含当前筛选外已勾选的图片）。' +
    (unmarked ? '\n其中 ' + unmarked + ' 张未标注，将使用空标签和空系列。' : '') +
    '\n\n写入位置：' + storage + '\n保留原始文件，已入库的图片会跳过。'
  if (!await ask('确认批量入库',message,'导入 ' + rows.length + ' 张')) return
  lock(true)
  let added = 0, skipped = 0, failed = 0
  try {
    for (const row of rows) {
      const done = added + skipped + failed
      $('stats').textContent = '正在导入 ' + (done + 1) + ' / ' + rows.length
      $('bar').value = done
      try {
        const result = await api('/import','POST',row.file,{
          'X-Digest': row.digest, 'X-Metadata':encodeURIComponent(JSON.stringify(meta(row)))
        })
        row.state = result.status
        row.id = result.id
        row.error = ''
        if (result.status === 'imported') added++
        else skipped++
        row.note = '图库编号 #' + row.id + '。如需调整，请编辑已入库的图片。'
        try { localStorage.removeItem(draftKey(row.digest)) } catch {}
      } catch (e) { row.error = e.message; failed++ }
    }
    await refresh()
    setFilters()
    render(rows.find(r => r.error) || rows[0])
    await ask('导入完成','新增 ' + added + ' 张，重复 ' + skipped + ' 张，失败 ' + failed + ' 张。' +
      (failed ? '\n失败的图片仍在列表中，可检查后重试。' : '\n在「已入库」中可以继续修改名称、标签和系列。'),'知道了',null)
  } catch (e) { render(); warn(e.message) }
  finally { lock(false) }
}
function showImage() {
  if ($('zoom').disabled) return
  $('large').src = imageUrl(current)
  $('viewer').showModal()
}
$('picture').onerror = () => {
  if (!$('picture').getAttribute('src')) return
  $('picture').hidden = true
  $('blank').textContent = '无法显示原图，请检查文件'
}
$('zoom').onclick = $('picture').onclick = showImage
$('close').onclick = () => $('viewer').close()
$('help').onclick = () => ask('操作说明',
  '选择文件夹后，图片只发送到本机。支持读取同层 manifest.json，同一浏览器保存的草稿优先。\n\nEnter 添加标签，点标签可移除。系列可新建、选择或清空。离开输入框后用 ← / → 切换图片。\n\n待导入：标注自动保存在本浏览器。重新选择同一批文件可恢复。入库范围以勾选为准，不受筛选影响。\n\n已入库：按 ⌘ / Ctrl + S 保存修改。不修改图片、编号或点赞数。\n\n批量整理：Shift 连选，⌘ / Ctrl + A 全选筛选结果，Esc 取消。回收站位于筛选菜单中。\n\n图库位置：' + storage,'知道了',null)
$('pending').onclick = () => { if (!isNew()) switchMode('new') }
$('stored').onclick = () => { if (mode !== 'old') switchMode('old') }
$('original').onclick = () => switchMode(current.deleted ? 'organize' : 'old', current.id)
$('organize').onclick = () => { if (mode !== 'organize') switchMode('organize') }
$('change').onclick = async () => {
  if (!isNew()) return switchMode('old',current?.id)
  if (await ask('选择新批次','可以选择文件夹，也可以单独选择多张图片。按 Esc 关闭。','选择文件夹','选择图片', true)) $('folder').click()
  else if ($('dialog').returnValue === 'files') $('files').click()
}
$('filesBtn').onclick = () => $('files').click()
$('folderBtn').onclick = () => $('folder').click()
for (const id of ['folder','files']) $(id).onchange = e => {
  const files = Array.from(e.target.files)
  e.target.value = ''
  loadFiles(files)
}
window.ondragover = e => { e.preventDefault(); $('drop').classList.add('hover') }
window.ondragleave = () => $('drop').classList.remove('hover')
window.ondrop = e => {
  e.preventDefault()
  $('drop').classList.remove('hover')
  if (document.querySelector('dialog[open]')) return
  if ([...e.dataTransfer.items].some(i => i.webkitGetAsEntry?.()?.isDirectory)) {
    toast('请使用「选择文件夹」打开整个目录'); return
  }
  loadFiles([...e.dataTransfer.files])
}
$('add').onclick = () => { addTag(); $('tag').focus() }
$('tag').oninput = () => { if (!isNew()) updateEditor() }
$('tag').onkeydown = e => {
  if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); addTag() }
}
$('imageName').oninput = () => {
  const value = $('imageName').value.trim()
  if (codeLength(value) > 40) {
    $('imageName').value = draft.name || ''
    toast('图片名称最多 40 个字符')
    return
  }
  draft.name = value || null
  changed()
}
$('series').oninput = () => setSeries($('series').value)
$('clearSeries').onclick = () => setSeries('')
$('include').onchange = changed
$('save').onclick = save
$('revert').onclick = () => choose(current)
$('export').onclick = exportManifest
$('import').onclick = submit
$('prev').onclick = () => select(visible[visible.indexOf(current)-1])
$('next').onclick = () => select(visible[visible.indexOf(current)+1])
$('query').oninput = $('filter').onchange = () => {
  if (!finish() || dirty()) {
    $('query').value = $('query').dataset.last || ''
    $('filter').value = $('filter').dataset.last || 'all'
    toast('请先保存或撤销当前修改')
    return
  }
  $('query').dataset.last = $('query').value
  $('filter').dataset.last = $('filter').value
  render(current)
}
window.addEventListener('keydown', e => {
  if (busy || e.isComposing || document.querySelector('dialog[open]')) return
  if (mode === 'organize') return grid.keydown(e)
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    if (isNew()) { if (finish() && editable() && !draftFailed) toast('草稿自动保存到本浏览器') }
    else save()
    return
  }
  if (e.target.matches('input,select,textarea')) {
    if (e.key === 'Escape') e.target.blur()
    return
  }
  if (e.key === 'ArrowLeft') $('prev').click()
  if (e.key === 'ArrowRight') $('next').click()
})
window.onbeforeunload = e => {
  if (busy || dirty() || $('tag').value.trim() || draftFailed) {
    e.preventDefault()
    e.returnValue = true
  }
}
async function start() {
  lock(true)
  try { await refresh() }
  catch (e) { warn(e.message); $('connection').textContent = '未连接' }
  finally { setFilters(); render(); lock(false) }
}
const grid = organizer({$, api, ask, el, toast, lock, refresh, meta, imageUrl, switchMode,
  data: () => ({library, trash})})
start()
