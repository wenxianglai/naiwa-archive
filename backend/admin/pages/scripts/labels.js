// 选合集和标签的控件。审核页、图片页的编辑弹窗和批量修改都用它。

export const LONGEST_NAME = 40; // 服务器只收 40 个字以内的名字
const MOST_USED = 12;

/** 上面写着 label 的一组控件 */
export function createGroup(label, listClass) {
  const element = document.createElement('div');
  element.setAttribute('role', 'group');
  element.setAttribute('aria-label', label);
  element.innerHTML = `<span class="label"></span><div class="${listClass}"></div>`;
  element.firstElementChild.textContent = label;
  return { element, list: element.lastElementChild };
}

/** 一个可以选中的名字。选中的时候，把 aria-pressed 设成 true */
export function createPick(name, onClick) {
  const pick = document.createElement('button');
  pick.className = 'pick';
  pick.type = 'button';
  pick.textContent = name;
  pick.setAttribute('aria-pressed', false);
  pick.addEventListener('click', onClick);
  return pick;
}

/** 按的是不是“写完了”的回车。用输入法时，第一次回车是选字。Safari 在这时不给 isComposing，只给 229 */
export const isEnter = (event) => event.key === 'Enter' && !event.isComposing && event.keyCode !== 229;

/** 一段文字里的标签，用逗号或顿号分开 */
export const splitTags = (text) => [...new Set(text.split(/[,，、]+/).map((name) => name.trim()).filter(Boolean))];

/** 写新名字的小输入框。按回车时把写好的交给 onEnter，再清空 */
function createNameInput(placeholder, onEnter) {
  const input = document.createElement('input');
  input.className = 'small-input';
  input.type = 'text';
  input.maxLength = LONGEST_NAME;
  input.placeholder = placeholder;
  input.setAttribute('aria-label', `${placeholder}，按回车添加`);
  input.addEventListener('keydown', (event) => {
    if (!isEnter(event)) return;
    event.preventDefault();
    const text = input.value.trim();
    if (text) onEnter(text);
    input.value = '';
  });
  return input;
}

/**
 * 选一个合集，或者写一个新的。names 是 api.names() 返回的所有名字，chosen 是现在的合集，没有就是 null。
 * extra 是排在最前面、不是合集的选项，例如 [['不改', undefined]]。再按一次选好的，就变回第一个 extra，没有 extra 就不放进合集。
 * 返回 { element, read() }，写了一半、还没按回车的名字也算。
 */
export function createSeriesPicker(names, chosen, extra = []) {
  const { element, list } = createGroup('合集', 'picks');
  const nothing = extra.length > 0 ? extra[0][1] : null;
  const picks = new Map(); // 选项的值 → 按钮

  function choose(value) {
    chosen = value;
    input.value = '';
    for (const [other, pick] of picks) pick.setAttribute('aria-pressed', other === chosen);
  }
  function addPick(label, value) {
    if (picks.has(value)) return;
    const pick = createPick(label, () => choose(value === chosen ? nothing : value));
    picks.set(value, pick);
    input.before(pick);
  }
  const input = createNameInput('新合集', (name) => {
    addPick(name, name);
    choose(name);
  });

  list.append(input);
  for (const [label, value] of extra) addPick(label, value);
  for (const { name } of names.series) addPick(name, name);
  if (chosen) addPick(chosen, chosen); // 还没有图片在用的新合集，不在 names 里
  choose(chosen);
  return { element, read: () => input.value.trim() || chosen };
}

/**
 * 选几个标签，或者写新的，一次可以写几个，用逗号分开。下面是最常用的标签，按一下加上，再按一下去掉。
 * 返回 { element, read() }，写了一半、还没按回车的标签也算。
 */
export function createTagPicker(names, chosen, label = '标签') {
  const { element, list } = createGroup(label, 'tag-list');
  const input = createNameInput('加一个标签', () => change(withWritten()));
  input.removeAttribute('maxlength'); // 可以贴一长串标签，每一个的长度在 withWritten 里管
  const known = document.createElement('datalist');
  known.id = 'known-tags';
  known.append(...names.tag.map(({ name }) => new Option(name)));
  input.setAttribute('list', known.id);
  list.append(input, known);

  const mostUsed = names.tag.filter(({ count }) => count > 0).sort((a, b) => b.count - a.count).slice(0, MOST_USED);
  const ideas = mostUsed.map(({ name }) => createPick(name, () => (chosen.includes(name) ? remove(name) : change([...chosen, name]))));
  const row = document.createElement('div');
  row.className = 'picks picks-small';
  row.append(...ideas);
  if (ideas.length > 0) element.append(row);

  /** 选好的，加上输入框里还没按回车的 */
  function withWritten() {
    const written = splitTags(input.value).map((name) => [...name].slice(0, LONGEST_NAME).join(''));
    return [...new Set([...chosen, ...written])];
  }
  const remove = (name) => change(chosen.filter((other) => other !== name));
  function change(next) {
    chosen = next;
    draw();
  }

  function draw() {
    for (const old of list.querySelectorAll('.tag')) old.remove();
    for (const name of chosen) {
      const tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = name;
      const button = document.createElement('button');
      button.type = 'button';
      button.setAttribute('aria-label', `去掉标签 ${name}`);
      button.innerHTML = '<svg class="icon" aria-hidden="true"><use href="images/icons.svg#close"></use></svg>';
      button.addEventListener('click', () => {
        remove(name);
        input.focus();
      });
      tag.append(button);
      input.before(tag);
    }
    for (const idea of ideas) idea.setAttribute('aria-pressed', chosen.includes(idea.textContent));
  }
  draw();
  return { element, read: withWritten };
}

/**
 * 改一张图片的合集和标签。labels 是图片现在的 { tag, series }，每改一下就把新的交给 onChange。返回：
 * - element：要放进页面的元素。它是 <fieldset>，不能改的时候把 disabled 设成 true
 * - read()：选好的 { tag, series }。写了一半、还没按回车的名字也算
 */
export function createLabelEditor(names, labels, onChange = () => {}) {
  const series = createSeriesPicker(names, labels.series);
  const tags = createTagPicker(names, labels.tag);
  const element = document.createElement('fieldset');
  element.className = 'label-editor';
  element.append(series.element, tags.element);
  const read = () => ({ tag: tags.read(), series: series.read() });
  // 事件先到上面的控件，再到这里，所以这时已经改好了
  for (const kind of ['click', 'keydown', 'input']) element.addEventListener(kind, () => onChange(read()));
  return { element, read };
}

/** 把 box 里的编辑控件换成另一张图片的，返回新的。刚才正在写，就接着在新的输入框里写标签 */
export function showLabelEditor(box, names, labels, onChange) {
  const isWriting = box.contains(document.activeElement);
  const editor = createLabelEditor(names, labels, onChange);
  box.replaceChildren(editor.element);
  if (isWriting) editor.element.querySelector('.tag-list input').focus();
  return editor;
}
