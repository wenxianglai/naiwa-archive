// 一起改很多张图片的合集和标签。
import { useRef, useState } from 'react';
import { CloseButton, Dialog } from '../../components/Dialog';
import { Group, Pick, SeriesPicker, TagPicker } from '../../components/LabelEditor';
import { PressButton } from '../../components/PressButton';
import type { LabelChange, Picture } from '../../data/api';
import { api } from '../../data/api';
import { names, pictureWith, readLibrary } from '../../data/library';
import { count } from '../../format';
import type { SeriesChoice, TagChoice } from '../../labels';
import { seriesIn, tagsIn } from '../../labels';
import { say } from '../../messages';

interface BatchDialogProps {
  readonly selected: readonly Picture[];
  /** 改好了。它重新读图库，读完才回来 */
  readonly onSaved: () => Promise<void>;
  readonly onClosed: () => void;
}

/** 这些图片用到的标签和有几张在用，多的在前面 */
function countTags(pictures: readonly Picture[]): readonly (readonly [string, number])[] {
  const uses = new Map<string, number>();
  for (const name of pictures.flatMap(({ tag }) => tag)) uses.set(name, (uses.get(name) ?? 0) + 1);
  return [...uses].sort((a, b) => b[1] - a[1]);
}

function problemWith({ add, remove, series }: LabelChange): string {
  const both = add.find((name) => remove.includes(name));
  if (both) return `“${both}”不能又加上又去掉`;
  if (add.length === 0 && remove.length === 0 && series === undefined) return '还没有选要改什么';
  return '';
}

export function BatchDialog({ selected, onSaved, onClosed }: BatchDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [pictures] = useState(() => selected.filter(({ deleted }) => !deleted)); // 改好以后就不选着了，提示里还要用
  const [skipped] = useState(selected.length - pictures.length);
  const allNames = names.use();
  const [series, setSeries] = useState<SeriesChoice>({ chosen: undefined, text: '' });
  const [added, setAdded] = useState<TagChoice>({ chosen: [], text: '' });
  const [removed, setRemoved] = useState<readonly string[]>([]);
  const [problem, setProblem] = useState('');
  const tags = countTags(pictures);

  async function save() {
    const change = { add: tagsIn(added), remove: removed, series: seriesIn(series) };
    const found = problemWith(change);
    setProblem(found);
    if (found) return;
    await api.changeLabels(pictures, change);
    dialogRef.current?.close();
    await onSaved();
    const changed = pictures.map(({ id }) => pictureWith(id)!);
    say(`${count(pictures.length)} 张图片已改`, async () => {
      await api.giveLabels(changed, pictures); // 每张图片原来的都不一样
      await readLibrary();
      say(`${count(pictures.length)} 张图片已还原`);
    });
  }

  return (
    <Dialog className="dialog" aria-labelledby="batch-title" ref={dialogRef} onClosed={onClosed}>
      <div className="dialog-head">
        <h2 id="batch-title">改 {count(pictures.length)} 张图片</h2>
        <CloseButton />
      </div>
      <div className="dialog-body batch-body">
        {skipped > 0 && <p className="muted">已下架的 {count(skipped)} 张不会改</p>}
        <div className="label-editor" onClick={() => setProblem('')} onInput={() => setProblem('')}>
          <SeriesPicker
            names={allNames}
            choice={series}
            extra={[
              ['不改', undefined],
              ['没有合集', null],
            ]}
            onChange={setSeries}
          />
          <TagPicker names={allNames} choice={added} label="加上标签" onChange={setAdded} />
          {tags.length > 0 && (
            <Group label="去掉标签">
              <div className="picks">
                {tags.map(([name, number]) => {
                  const isChosen = removed.includes(name);
                  return (
                    <Pick
                      key={name}
                      isChosen={isChosen}
                      onClick={() => setRemoved(isChosen ? removed.filter((other) => other !== name) : [...removed, name])}
                    >
                      {name}
                      <small>{count(number)}</small>
                    </Pick>
                  );
                })}
              </div>
            </Group>
          )}
        </div>
        <div className="dialog-foot">
          <p className="problem" role="alert">
            {problem && <span className="notice-text" key={problem}>{problem}</span>}
          </p>
          <PressButton className="button" onPress={save}>
            保存
          </PressButton>
        </div>
      </div>
    </Dialog>
  );
}
