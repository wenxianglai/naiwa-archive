// Selection always belongs to exactly one query. Never edit a hidden card.
export function organizer({$, api, ask, el, toast, lock, refresh, meta, imageUrl, switchMode, data}) {
  let visible = [], anchor = null, kind = 'tag', vocabulary, working = false
  const picked = new Set()
  const bin = () => $('ostate').value === 'trash'
  const selected = () => visible.filter(row => picked.has(row.id))
  const value = id => $(id).value.trim()
  const tags = id => [...new Set(value(id).split(/[,，\n]/).map(t => t.trim()).filter(Boolean))]
  const post = (path, body) => api(path, 'POST', JSON.stringify(body))
  const feedback = message => { $('feedback').textContent = message }
  function reset(deleted = false) {
    $('ofind').value = ''
    $('ostate').value = deleted ? 'trash' : 'all'
    $('otag').value = $('oseries').value = ''
    clearFields()
  }
  function clearFields() {
    $('plusTags').value = $('minusTags').value = $('batchSeries').value = ''
    $('seriesAction').value = 'keep'
    $('seriesBox').hidden = true
  }
  function controls() {
    const count = picked.size
    $('pickedText').textContent = '已选 ' + count + ' 张'
    $('checkAll').disabled = !visible.length
    $('checkAll').checked = !!count && count === visible.length
    $('checkAll').indeterminate = !!count && count < visible.length
    $('batchFields').hidden = bin()
    $('restoreBtn').hidden = !bin()
    $('editOne').disabled = $('replaceBtn').disabled = count !== 1
    for (const id of ['clearPicked','trashBtn','restoreBtn','applyBatch']) $(id).disabled = !count
    $('exportLibrary').disabled = !visible.length
    $('exportLibrary').textContent = count ? '导出所选标注' : '导出结果标注'
    for (const card of $('cards').querySelectorAll('button')) {
      card.setAttribute('aria-pressed',picked.has(Number(card.dataset.id)))
    }
  }
  function selectAll(checked) {
    picked.clear()
    if (checked) for (const row of visible) picked.add(row.id)
    anchor = null
    controls()
  }
  function toggle(i, range) {
    const id = visible[i].id
    if (range && anchor !== null) {
      for (let j = Math.min(anchor,i); j <= Math.max(anchor,i); j++) picked.add(visible[j].id)
    } else if (picked.has(id)) picked.delete(id)
    else picked.add(id)
    anchor = i
    controls()
  }
  function render() {
    const {library, trash} = data()
    const items = bin() ? trash : library
    const names = key => [...new Set(items.flatMap(row => row[key]).filter(Boolean))].sort()
    function options(id, title, list) {
      const last = $(id).value
      $(id).replaceChildren(new Option(title,''), ...list.map(t => new Option(t,t)))
      if (list.includes(last)) $(id).value = last
    }
    options('otag','全部标签',names('tag'))
    options('oseries','全部系列',names('series'))
    $('summary').textContent = '已入库 ' + library.length + '　·　无标签 ' +
      library.filter(row => !row.tag.length).length + '　·　回收站 ' + trash.length
    const query = value('ofind').toLowerCase()
    visible = items.filter(row => {
      if ($('ostate').value === 'untagged' && row.tag.length) return false
      if ($('ostate').value === 'noseries' && row.series) return false
      if (value('otag') && !row.tag.includes(value('otag'))) return false
      if (value('oseries') && row.series !== value('oseries')) return false
      return ['#'+row.id,row.name || '',...row.tag,row.series || ''].some(s => s.toLowerCase().includes(query))
    })
    $('results').textContent = visible.length + ' 张'
    $('cards').replaceChildren(...visible.map((row,i) => {
      const card = el('button','','tile')
      card.dataset.id = row.id
      const image = new Image()
      image.loading = 'lazy'
      image.alt = ''
      image.src = imageUrl(row,320) + '&v=' + row.digest
      const caption = el('span','#' + row.id)
      caption.append(el('small',row.series || ''))
      card.append(image, caption, el('small',row.tag.join(' · ') || '无标签'),el('i','✓'))
      card.title = ['#' + row.id,row.name,row.series,...row.tag].filter(Boolean).join(' · ')
      card.onclick = e => toggle(i,e.shiftKey)
      return card
    }))
    if (!visible.length) $('cards').append(el('p',bin() ? '回收站中没有匹配的图片' : '没有匹配的图片，请调整筛选条件'))
    $('cards').scrollTop = 0
    feedback('')
    selectAll(false)
  }
  async function reload() {
    await refresh()
    vocabulary = await api('/vocabulary')
    for (const [id,field] of [['orgTags','tag'],['orgSeries','series']]) {
      $(id).replaceChildren(...vocabulary[field].map(t => new Option(t.name,t.name)))
    }
    render()
  }
  async function execute(task) {
    if (working) return
    working = true
    lock(true)
    feedback('')
    try { await task() }
    catch (e) { feedback(e.message) }
    finally { lock(false); working = false }
  }
  function change(action) {
    return execute(async () => {
      const rows = selected().map(row => ({id:row.id, digest:row.digest, previous:meta(row)}))
      if (!rows.length) return
      const body = {action, rows}
      const message = []
      const title = {edit:'应用修改',trash:'移入回收站',restore:'恢复图片'}[action]
      if (action === 'edit') {
        body.add = tags('plusTags')
        body.remove = tags('minusTags')
        if (body.add.some(t => body.remove.includes(t))) throw Error('同一个标签不能同时添加和移除')
        if (body.add.length) message.push('添加标签　' + body.add.join('、'))
        if (body.remove.length) message.push('移除标签　' + body.remove.join('、'))
        if (value('seriesAction') === 'set') {
          body.series = value('batchSeries')
          if (!body.series) throw Error('请填写系列名')
          message.push('统一系列　' + body.series)
        } else if (value('seriesAction') === 'clear') {
          body.series = null
          message.push('清空系列')
        }
        if (!message.length) throw Error('请先填写标签或选择系列操作')
        if ([...body.add,...body.remove,body.series || ''].some(t => [...t].length > 40))
          throw Error('每个标签和系列最多 40 个字符')
      } else {
        message.push(action === 'trash' ? '图片将从网站隐藏，保留原图、标签和点赞，可在回收站恢复。' : '所选图片将重新出现在网站中。')
      }
      if (!await ask(title + ' · ' + rows.length + ' 张',message.join('\n'),title)) return
      const result = await post('/batch',body)
      clearFields()
      await reload()
      toast('已处理 ' + result.count + ' 张图片')
    })
  }
  $('checkAll').onchange = () => selectAll($('checkAll').checked)
  $('clearPicked').onclick = () => selectAll(false)
  $('ofind').oninput = render
  for (const id of ['ostate','otag','oseries']) $(id).onchange = render
  $('orefresh').onclick = () => execute(reload)
  $('seriesAction').onchange = () => { $('seriesBox').hidden = value('seriesAction') !== 'set' }
  $('applyBatch').onclick = () => change('edit')
  $('trashBtn').onclick = () => change('trash')
  $('restoreBtn').onclick = () => change('restore')
  $('editOne').onclick = () => switchMode('old', selected()[0].id)
  $('replaceBtn').onclick = () => $('replacement').click()
  $('replacement').onchange = e => {
    const [file] = e.target.files
    e.target.value = ''
    if (!file) return
    const [row] = selected()
    execute(async () => {
      if (!await ask('替换 #' + row.id + ' 的原图？',file.name + '\n保留原编号、名称、标签、系列与点赞。旧文件会保留在磁盘上。','确认替换')) return
      await api('/library/'+row.id+'/image','PUT',file,{'X-Previous-Digest':row.digest})
      await reload()
      toast('已替换 #' + row.id)
    })
  }
  $('exportLibrary').onclick = () => {
    const list = picked.size ? selected() : visible
    const a = el('a','')
    a.download = 'manifest.json'
    const manifest = Object.fromEntries(list.map(row => [row.filename,meta(row)]))
    a.href = URL.createObjectURL(new Blob([JSON.stringify(manifest,null,2)+'\n'],{type:'application/json'}))
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href),3000)
    toast('已导出 ' + list.length + ' 张的标签与系列')
  }

  const modal = $('manager')
  function button(text, handler) {
    const node = el('button',text,'outline')
    node.onclick = handler
    return node
  }
  async function manage(operation) {
    if (working) return
    working = true
    modal.inert = true
    $('manageError').textContent = ''
    try {
      if (operation) await operation()
      await reload()
      await listManager()
    } catch (e) { $('manageError').textContent = e.message }
    finally { modal.inert = false; working = false }
  }
  async function listManager() {
    const avatar = kind === 'avatar'
    $('managerTitle').textContent = avatar ? '官方头像' : '标签与系列'
    $('manageTabs').hidden = avatar
    $('tabTag').setAttribute('aria-pressed',kind === 'tag')
    $('tabSeries').setAttribute('aria-pressed',kind === 'series')
    $('createName').textContent = avatar ? '选择图片' : '新建'
    $('newName').placeholder = avatar ? '先填写头像名' : '输入新名称'
    $('manageHelp').textContent = avatar ? '自动居中裁切为 256 × 256 PNG。停用会保留原文件。' :
      '数量含回收站。重命名会影响所有关联图片，仅能删除没有关联的名称。'
    const list = avatar ? await api('/avatars') : vocabulary[kind]
    $('names').replaceChildren(...list.map(item => {
      const box = el('div','','nameRow')
      if (avatar) {
        const pic = new Image()
        pic.src = '/avatars/' + item.id + '/image'
        pic.alt = ''
        box.append(pic,el('strong',item.name),button(item.active ? '停用' : '启用',() => manage(() =>
          api('/avatars/'+item.id,'PUT',JSON.stringify({active:!item.active})))))
      } else {
        const field = el('input','')
        field.value = item.name
        field.setAttribute('aria-label',item.name)
        const wrap = el('div','','inputRow')
        wrap.append(field)
        const rename = button('改名',() => manage(async () => {
          const next = field.value.trim()
          if (!next || next === item.name) throw Error('请先填入不同的新名称')
          if (await ask('确认重命名？',item.name+' → '+next+'\n将影响 '+item.count+' 张图片。','重命名'))
            await post('/vocabulary',{kind, action:'rename',name:item.name,new_name:next})
        }))
        const remove = button('删除',() => manage(async () => {
          if (await ask('删除未使用的名称？',item.name,'删除'))
            await post('/vocabulary',{kind,action:'delete',name:item.name})
        }))
        remove.disabled = !!item.count
        box.append(wrap,el('small',item.count+' 张'),rename,remove)
      }
      return box
    }))
    if (!list.length) $('names').append(el('p','还没有记录'))
  }
  function openManager(next) {
    if (picked.size) {
      feedback('管理分类或头像前请先取消选择，避免丢失正在编辑的批次。')
      return
    }
    kind = next
    $('newName').value = ''
    if (!modal.open) modal.showModal()
    manage()
  }
  $('vocabBtn').onclick = $('tabTag').onclick = () => openManager('tag')
  $('tabSeries').onclick = () => openManager('series')
  $('avatarsBtn').onclick = () => openManager('avatar')
  $('closeManager').onclick = () => modal.close()
  $('createName').onclick = () => {
    const name = value('newName')
    if (!name || [...name].length > 40) { $('manageError').textContent = '名称需为 1–40 个字符'; return }
    if (kind === 'avatar') return $('avatarFile').click()
    manage(async () => { await post('/vocabulary',{kind,action:'create',name}); $('newName').value = '' })
  }
  $('avatarFile').onchange = e => {
    const [file] = e.target.files
    e.target.value = ''
    if (file) manage(async () => {
      await api('/avatars?name='+encodeURIComponent(value('newName')),'POST',file)
      $('newName').value = ''
    })
  }
  function keydown(e) {
    if (e.target.matches('input,select,textarea')) return
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'a') { e.preventDefault(); selectAll(true) }
    if (e.key === 'Escape') selectAll(false)
    if (e.key === '/') { e.preventDefault(); $('ofind').focus() }
  }
  return {render: () => execute(reload), reset, keydown}
}
