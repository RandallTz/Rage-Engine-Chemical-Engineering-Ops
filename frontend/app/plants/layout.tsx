import type { ReactNode } from 'react';
import type { Metadata } from 'next';
import styles from './plants.module.css';
export const metadata: Metadata = { title: 'Plants · Rage', description: 'Choose the substances, design the plant and read its results.' };
export default function PlantsLayout({ children }: { children: ReactNode }) { return <div className={styles.theme}>{children}</div>; }
