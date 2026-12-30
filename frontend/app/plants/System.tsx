import type { ReactNode } from 'react';
import styles from './plants.module.css';

/** What the program says about the state of something, in its own type and with a sign: right, to do, wrong, or neither. */
export type State = 'ok' | 'todo' | 'wrong' | 'idle';
export default function System({ state = 'idle', children, block, ...rest }: { state?: State; children: ReactNode; block?: boolean; role?: 'status' | 'alert' }) {
  const Tag = block ? 'p' : 'span';
  return <Tag className={styles.system} data-state={state} {...rest}>{children}</Tag>;
}
