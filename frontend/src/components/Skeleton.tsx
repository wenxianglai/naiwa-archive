/** 列表用原有的状态提示，独立加载的区域只读一次。 */
export function LoadingStatus({ children = '正在加载…' }: { children?: string }) {
  return <span className="sk-status" role="status">{children}</span>;
}

export function Bone({ width, height, radius }: {
  width?: number | string;
  height?: number;
  radius?: number;
}) {
  return <span aria-hidden="true" className="sk" style={{ width, height, borderRadius: radius }} />;
}
