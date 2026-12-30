import { useSyncExternalStore } from 'react';

const QUERY = '(min-width: 1001px)';
const listen = (changed: () => void) => { const query = matchMedia(QUERY); query.addEventListener('change', changed); return () => query.removeEventListener('change', changed); };
/** Whether there is room for a panel beside the drawing. The same width as in plants.module.css. */
export const useWide = () => useSyncExternalStore(listen, () => matchMedia(QUERY).matches, () => true);
