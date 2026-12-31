import { useModelStatus } from '../models/useModelStatus';
import { applySuggestions, desk } from './desk';

/** 云端只读取建议，不自动创建任务。 */
export function useSuggestions(active: boolean) {
  const enabled = desk.use().analysis === 'cloud';
  useModelStatus(active && enabled, applySuggestions, undefined, true);
}
