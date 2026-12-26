// 图库里的图片和名字，几个页面共用。每次打开页面都重新读一遍。
import { createStore } from '../../data/store';
import { codeOf, nameOf } from '../format';
import type { Names, Picture } from './api';
import { api, imageOf } from './api';

/** 所有图片，下架的排在后面 */
export const pictures = createStore<readonly Picture[]>([]);
/** 所有标签和合集 */
export const names = createStore<Names>({ tag: [], series: [] });

export async function readLibrary(): Promise<void> {
  const [newPictures, newNames] = await Promise.all([api.pictures(), api.names()]);
  pictures.set(newPictures);
  names.set(newNames);
}

export const readNames = async () => names.set(await api.names());

export const pictureWith = (id: number) => pictures.get().find((picture) => picture.id === id);
export const thumbOf = (id: number) => imageOf(id, 320, pictureWith(id)?.digest);
/** 这张图片的名称，图库还没读到它时用编号 */
export const nameWith = (id: number) => {
  const picture = pictureWith(id);
  return picture ? nameOf(picture) : codeOf(id);
};
