import type { ReactNode } from 'react';
import type { Metadata } from 'next';
import { Archivo } from 'next/font/google';
import styles from './plants.module.css';
const archivo = Archivo({ subsets: ['latin'], axes: ['wdth'], variable: '--font-archivo' });
export const metadata: Metadata = { title: 'Plants · Rage', description: 'Choose the substances, design the plant and read its results.' };
export default function PlantsLayout({ children }: { children: ReactNode }) { return <div className={`${styles.theme} ${archivo.variable}`}>{children}</div>; }
