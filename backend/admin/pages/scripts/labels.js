// 改一张图片的合集和标签。图片页的编辑弹窗和审核页都用它。

const LONGEST_NAME = 40; // 服务器只收 40 个字以内的名字

const MARKUP = `
  <div role="group" aria-label="合集">
    <span class="label">合集</span>
    <div class="picks">
      <input class="small-input" type="text" maxlength="${LONGEST_NAME}" placeholder="新合集" aria-label="新合集，按回车添加">
    </div>
  </div>
  <div role="group" aria-label="标签">
    <span class="label">标签</span>
    <div class="tag-list">
      <input class="small-input" type="text" maxlength="${LONGEST_NAME}" placeholder="加一个标签" aria-label="加一个标签，按回车添加" list="known-tags">
      <datalist id="known-tags"></datalist>
    </div>
  </div>
`;

/**
 * names 是 api.names() 返回的所有名字，labels 是图片现在的 { tag, series }。返回：
 * - element：要放进页面的元素。它是 <fieldset>，不能改的时候把 disabled 设成 true
 * - read()：选好的 { tag, series }。写了一半、还没按回车的名字也算
 */
export function createLabelEditor(names, labels) {
  const element = document.createElement('fieldset');
  element.className = 'label-editor';
  element.innerHTML = MARKUP;
  const [seriesInput, tagInput] = element.querySelectorAll('input');
  element.querySelector('datalist').append(...names.tag.map(({ name }) => new Option(name)));

  let { series, tag: tags } = labels;
  const allSeries = new Set(names.series.map(({ name }) => name));

  function showSeries() {
    for (const old of element.querySelectorAll('.pick')) old.remove();
    for (const name of allSeries) {
      const pick = document.createElement('button');
      pick.className = 'pick';
      pick.type = 'button';
      pick.textContent = name;
      pick.setAttribute('aria-pressed', name === series);
      pick.addEventListener('click', () => {
        series = name === series ? null : name; // 再按一次，就不放进合集
        seriesInput.value = '';
        for (const other of element.querySelectorAll('.pick')) {
          other.setAttribute('aria-pressed', other.textContent === series);
        }
      });
      seriesInput.before(pick);
    }
  }

  function showTags() {
    for (const old of element.querySelectorAll('.tag')) old.remove();
    for (const name of tags) {
      const tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = name;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.setAttribute('aria-label', `去掉标签 ${name}`);
      remove.innerHTML = '<svg class="icon" aria-hidden="true"><use href="images/icons.svg#close"></use></svg>';
      remove.addEventListener('click', () => {
        tags = tags.filter((other) => other !== name);
        showTags();
        tagInput.focus();
      });
      tag.append(remove);
      tagInput.before(tag);
    }
  }

  function takeSeries() {
    const name = seriesInput.value.trim();
    seriesInput.value = '';
    if (!name) return;
    allSeries.add(name);
    series = name;
    showSeries();
  }

  function takeTag() {
    const name = tagInput.value.trim();
    tagInput.value = '';
    if (!name || tags.includes(name)) return;
    tags = [...tags, name];
    showTags();
  }

  const onEnter = (input, take) =>
    input.addEventListener('keydown', (event) => {
      // 用输入法时，第一次回车是选字，不是写完了。Safari 在这时不给 isComposing，只给 229
      if (event.key !== 'Enter' || event.isComposing || event.keyCode === 229) return;
      event.preventDefault();
      take();
    });
  onEnter(seriesInput, takeSeries);
  onEnter(tagInput, takeTag);

  showSeries();
  showTags();
  return {
    element,
    read() {
      takeSeries();
      takeTag();
      return { tag: tags, series };
    },
  };
}
