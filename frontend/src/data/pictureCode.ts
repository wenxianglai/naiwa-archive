export const codeOf = (id: number): string => 'NW-' + String(id).padStart(6, '0');

/** 网址里打开的是哪一张图片，例如 NW-000029 是 29。不是图片就返回 null */
export function pictureIdFrom(code: string): number | null {
  const id = Number(/^NW-(\d{6,15})$/.exec(code)?.[1]);
  return id > 0 && codeOf(id) === code ? id : null;
}
