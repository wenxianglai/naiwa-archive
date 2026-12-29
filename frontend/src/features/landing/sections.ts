// 首页的四节，从上到下。id 写在每一节的元素上，顶栏和箭头的链接靠它找到这一节
export const SECTIONS = [
  { id: 'hero', name: '首页' },
  { id: 'albums', name: '分类' },
  { id: 'tour', name: '导览' },
  { id: 'lineup', name: '合影' },
] as const;

export type SectionId = (typeof SECTIONS)[number]['id'];
