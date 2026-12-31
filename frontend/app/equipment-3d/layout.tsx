import type { ReactNode } from 'react';
import type { Metadata } from 'next';
import { Archivo } from 'next/font/google';
import styles from './equipment.module.css';
const archivo = Archivo({ subsets: ['latin'], axes: ['wdth'], variable: '--font-archivo' });
export const metadata: Metadata = { title: 'Equipment in 3D · Rage', description: 'Process equipment drawn from its dimensions, as a technical drawing.' };
export default function EquipmentLayout({ children }: { children: ReactNode }) { return <div className={`${styles.theme} ${archivo.variable}`}>{children}</div>; }
