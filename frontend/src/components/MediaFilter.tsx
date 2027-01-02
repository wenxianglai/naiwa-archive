import { useSearchParams } from 'react-router-dom';

const formats = [[undefined, '全部'], ['static', '静态图'], ['gif', 'GIF']] as const;

export function mediaTypeOf(params: URLSearchParams) {
  const value = params.get('media_type');
  return value === 'gif' || value === 'static' ? value : undefined;
}

/** 格式和搜索词一起留在网址里，返回详情的上一页时仍用原来的列表。 */
export function MediaFilter() {
  const [params, setParams] = useSearchParams();
  const chosen = mediaTypeOf(params);

  return (
    <div className="media-filter label-lg" role="group" aria-label="图片格式">
      {formats.map(([value, label]) => (
        <button
          key={label}
          type="button"
          aria-pressed={chosen === value}
          onClick={() => {
            if (chosen === value) return;
            const next = new URLSearchParams(params);
            if (value) next.set('media_type', value);
            else next.delete('media_type');
            next.delete('all'); // 排行页重新从前三名和前 20 张开始
            setParams(next, { replace: true });
          }}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
