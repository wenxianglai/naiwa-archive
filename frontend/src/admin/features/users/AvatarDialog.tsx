// 添加官方头像的弹窗。
import { useEffect, useRef, useState } from 'react';
import { Icon } from '../../../components/Icon';
import { CloseButton, Dialog } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import { api } from '../../data/api';
import type { FileSelection } from '../../data/files';
import { chooseFiles, isPicture } from '../../data/files';
import { useDrop } from '../../hooks';
import { LONGEST_NAME } from '../../labels';
import { say } from '../../messages';

interface AvatarDialogProps {
  /** 重新读头像 */
  readonly reload: () => Promise<void>;
  readonly onClosed: () => void;
}

function problemWith(file: File | null, name: string): string {
  if (!file && !name) return '请选一张图片，填上名字';
  if (!file) return '请选一张图片';
  if (!name) return '请填上名字';
  return '';
}

/** 去掉扩展名，再剪短 */
const nameOf = (file: File) => [...file.name.replace(/\.[^.]+$/, '')].slice(0, LONGEST_NAME).join('');

export function AvatarDialog({ reload, onClosed }: AvatarDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState('');
  const [name, setName] = useState('');
  const [isNamed, setIsNamed] = useState(false); // 自己写过名字以后，再选图片也不改它
  const [problem, setProblem] = useState('');

  useEffect(() => () => URL.revokeObjectURL(preview), [preview]);

  async function takeFile({ files: [chosen] }: FileSelection) {
    if (!chosen) return;
    if (!(await isPicture(chosen))) throw new Error('头像要用 JPG 或 PNG 图片');
    setFile(chosen);
    setPreview(URL.createObjectURL(chosen));
    setProblem('');
    if (!isNamed) setName(nameOf(chosen));
  }
  useDrop(takeFile, dialogRef);

  async function add() {
    const written = name.trim();
    const found = problemWith(file, written);
    setProblem(found);
    if (found) return;
    const { id } = await api.addAvatar(written, file!);
    dialogRef.current?.close();
    await reload();
    say(`头像“${written}”已添加`, () => api.setAvatarActive(id, false).then(reload));
  }

  return (
    <Dialog className="dialog" aria-labelledby="avatar-title" ref={dialogRef} onClosed={onClosed}>
      <div className="dialog-head">
        <h2 id="avatar-title">添加头像</h2>
        <CloseButton />
      </div>
      <div className="dialog-body avatar-form">
        <PressButton className="avatar-pick" onPress={async () => takeFile(await chooseFiles({ many: false }))}>
          <span className="avatar avatar-large">{preview ? <img src={preview} alt="" /> : <Icon name="plus" />}</span>
          <span>{file ? '换一张' : '选图片'}</span>
        </PressButton>
        <div>
          <label className="label" htmlFor="avatar-name">
            名字
          </label>
          <input
            className="input"
            id="avatar-name"
            type="text"
            maxLength={LONGEST_NAME}
            autoComplete="off"
            value={name}
            onChange={(event) => {
              setName(event.target.value);
              setIsNamed(true);
              setProblem('');
            }}
          />
        </div>
        {problem && (
          <p className="problem notice-enter" key={problem} role="alert">
            {problem}
          </p>
        )}
        <PressButton className="button" onPress={add}>
          添加
        </PressButton>
      </div>
    </Dialog>
  );
}
