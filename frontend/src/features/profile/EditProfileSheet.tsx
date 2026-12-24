import type { ChangeEvent, KeyboardEvent as ReactKeyboardEvent } from 'react';
import { Icon } from '../../components/Icon';
import { findPicture } from '../../data/pictures';
import type { VisitorAccount } from '../../data/visitor';

export type EditScreen = 'list' | 'avatar' | 'name' | 'handle' | 'bio';

const EDIT_TITLES: Record<EditScreen, string> = {
  list: '编辑资料',
  avatar: '头像',
  name: '昵称',
  handle: '用户名',
  bio: '简介',
};

const AVATAR_CHOICES = [42, 28, 45, 46, 47]
  .map((id) => findPicture(id))
  .filter((picture): picture is NonNullable<typeof picture> => Boolean(picture));

/** 输入框下面的提示。只有昵称、用户名和简介有 */
export function noteFor(
  field: EditScreen | undefined,
  draft: string,
): { text: string; isError?: boolean } | null {
  if (field === 'name') {
    return draft.trim() ? { text: `${draft.length}/16` } : { text: '请填写昵称', isError: true };
  }
  if (field === 'handle') {
    return /^[A-Za-z0-9_]*$/.test(draft)
      ? { text: '' }
      : { text: '只能用字母、数字和下划线', isError: true };
  }
  if (field === 'bio') return { text: `${draft.length}/60` };
  return null;
}

interface EditProfileSheetProps {
  editing: EditScreen;
  visitor: VisitorAccount;
  handle: string;
  draft: string;
  uploadError: string;
  onOpenScreen: (screen: EditScreen) => void;
  onGoBack: () => void;
  onClose: () => void;
  onDraftChange: (value: string) => void;
  onUploadError: (message: string) => void;
  onSave: () => void;
}

export function EditProfileSheet({
  editing,
  visitor,
  handle,
  draft,
  uploadError,
  onOpenScreen,
  onGoBack,
  onClose,
  onDraftChange,
  onUploadError,
  onSave,
}: EditProfileSheetProps) {
  const note = noteFor(editing, draft);

  function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ''; // 清空后，再选同一个文件也会触发 change
    if (!file) return;

    const image = new Image();
    image.onload = () => {
      const { naturalWidth: width, naturalHeight: height } = image;
      // 取中间的正方形，缩小到 192px，浏览器里才存得下
      const side = Math.min(width, height);
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = 192;
      canvas.getContext('2d')?.drawImage(image, (width - side) / 2, (height - side) / 2, side, side, 0, 0, 192, 192);
      onDraftChange(canvas.toDataURL('image/jpeg', 0.82));
      URL.revokeObjectURL(image.src);
    };
    image.onerror = () => {
      URL.revokeObjectURL(image.src);
      onUploadError('这张图片打不开，换一张试试。');
    };
    image.src = URL.createObjectURL(file);
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.nativeEvent.isComposing) return; // 正在用输入法选字
    if (event.key === 'Escape') onGoBack();

    if (event.key === 'Enter' && event.target instanceof HTMLInputElement && event.target.type === 'text') {
      event.preventDefault();
      onSave();
    }

    // 让焦点留在面板里：在最后一个控件上按 Tab 回到第一个，按 Shift + Tab 则相反
    if (event.key === 'Tab') {
      const controls = [
        ...event.currentTarget.querySelectorAll<HTMLElement>('button:not([disabled]), input, textarea'),
      ];
      const first = controls[0];
      const last = controls[controls.length - 1];
      const [edge, next] = event.shiftKey ? [first, last] : [last, first];
      if (event.target === edge && next) {
        event.preventDefault();
        next.focus();
      }
    }
  }

  const rows = [
    { field: 'name' as const, label: '昵称', value: visitor.name },
    { field: 'handle' as const, label: '用户名', value: handle },
    { field: 'bio' as const, label: '简介', value: visitor.bio || '写一句话介绍自己吧' },
  ];

  return (
    <div className="edit">
      <button className="scrim" type="button" aria-label="关闭编辑资料" tabIndex={-1} onClick={onClose} />

      <div className="sheet" role="dialog" aria-modal="true" aria-label="编辑资料" onKeyDown={handleKeyDown}>
        <div className="sheet-top">
          {editing !== 'list' && (
            <button className="sheet-button sheet-back" type="button" aria-label="返回" onClick={onGoBack}>
              <Icon name="chevron-left" />
            </button>
          )}
          <h2>{EDIT_TITLES[editing]}</h2>
          {/* key 不同，React 才不会把“保存”改成“关闭”。否则连点两下“保存”，第二下会关掉整个面板 */}
          {editing === 'list' ? (
            <button key="close" className="sheet-button sheet-close" type="button" aria-label="关闭" onClick={onClose}>
              <Icon name="close" />
            </button>
          ) : (
            <button key="save" className="save" type="button" disabled={!!note?.isError} onClick={onSave}>
              保存
            </button>
          )}
        </div>

        <div className="sheet-body">
          {editing === 'list' && (
            <>
              <button
                className="row row-avatar"
                type="button"
                data-field="avatar"
                onClick={() => onOpenScreen('avatar')}
              >
                <span className="row-line">
                  <span className="row-label">头像</span>
                  <img className="portrait" src={visitor.avatar} alt="" />
                  <Icon name="chevron-right" />
                </span>
              </button>
              {rows.map((row) => (
                <button
                  key={row.field}
                  className="row"
                  type="button"
                  data-field={row.field}
                  onClick={() => onOpenScreen(row.field)}
                >
                  <span className="row-line">
                    <span className="row-label">{row.label}</span>
                    <span className="row-value">{row.value}</span>
                    <Icon name="chevron-right" />
                  </span>
                </button>
              ))}
            </>
          )}

          {editing === 'avatar' && (
            <div className="avatar-form">
              <img className="portrait" src={draft} alt="" />
              <div className="choices" role="group" aria-label="选择头像">
                {AVATAR_CHOICES.map((choice) => (
                  <button
                    key={choice.id}
                    type="button"
                    aria-label={choice.title}
                    aria-pressed={choice.src === draft}
                    onClick={() => onDraftChange(choice.src)}
                  >
                    <img src={choice.src} alt="" />
                  </button>
                ))}
              </div>
              <label className="upload label-lg">
                <Icon name="plus" />
                上传图片
                <input type="file" accept="image/*" aria-label="上传头像图片" onChange={handleUpload} />
              </label>
              <span className="note" aria-live="polite" data-error={!!uploadError}>
                {uploadError}
              </span>
            </div>
          )}

          {note && (
            <div className="text-form">
              {editing === 'name' && (
                <label className="field">
                  <input
                    type="text"
                    maxLength={16}
                    autoComplete="off"
                    aria-label="昵称"
                    aria-describedby="edit-note"
                    placeholder="给自己起个名字"
                    value={draft}
                    onChange={(event) => onDraftChange(event.target.value)}
                  />
                </label>
              )}
              {editing === 'handle' && (
                <label className="field">
                  <span className="field-prefix" aria-hidden="true">
                    @
                  </span>
                  <input
                    type="text"
                    maxLength={20}
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    aria-label="用户名"
                    aria-describedby="edit-note"
                    placeholder="username"
                    value={draft}
                    onChange={(event) => onDraftChange(event.target.value)}
                  />
                </label>
              )}
              {editing === 'bio' && (
                <label className="field field-tall">
                  <textarea
                    rows={4}
                    maxLength={60}
                    aria-label="简介"
                    aria-describedby="edit-note"
                    placeholder="写一句话介绍自己吧"
                    value={draft}
                    onChange={(event) => onDraftChange(event.target.value)}
                  />
                </label>
              )}
              <span className="note" id="edit-note" data-error={!!note.isError} aria-live="polite">
                {note.text}
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
