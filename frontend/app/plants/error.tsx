'use client';
import Link from 'next/link';
import styles from './plants.module.css';
export default function PlantError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <section className={styles.notice} role="alert"><h1>The plant could not be shown</h1><p>Your saved plants have not been changed.</p><p><button className={styles.primary} onClick={reset}>Try again</button> <Link href="/plants">All plants</Link></p></section>;
}
