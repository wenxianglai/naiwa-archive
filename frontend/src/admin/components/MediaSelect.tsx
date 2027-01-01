import type { MediaType } from '../../../naiwa';

export function MediaSelect({ value, change }: { value?: MediaType; change: (format?: MediaType) => void }) {
  return (
    <select aria-label="图片格式" value={value ?? ''} onChange={({ target }) => {
      const format = target.value;
      change(format === 'gif' || format === 'static' ? format : undefined);
    }}>
      <option value="">全部格式</option>
      <option value="static">静态图</option>
      <option value="gif">GIF</option>
    </select>
  );
}
