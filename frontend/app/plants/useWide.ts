import { useSyncExternalStore } from 'react';

const watch = (text: string) => {
  const listen = (changed: () => void) => { const query = matchMedia(text); query.addEventListener('change', changed); return () => query.removeEventListener('change', changed); };
  return () => useSyncExternalStore(listen, () => matchMedia(text).matches, () => true);
};
/** Whether there is room for a panel beside the drawing. The same width as in plants.module.css. */
export const useWide = watch('(min-width: 1001px)');
/** Whether tables on the drawing can be read. */
export const useRoomy = watch('(min-width: 861px)');
/** Whether the drawing can leave free the whole height of its title. */
export const useTall = watch('(min-height: 760px)');
