// 有几张图片等审核，写在顶栏的“审核”旁边。
import { createStore } from '../../data/store';
import { api } from './api';

export const waiting = createStore(0);

export const readWaiting = async () => waiting.set((await api.status()).waiting);
