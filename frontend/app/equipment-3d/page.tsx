import EquipmentDesk from './EquipmentDesk';
/** `?copies=4` repeats the five pieces of "All together" in rows; the browser check uses it to measure twenty pieces. */
export default async function Page({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const copies = Number((await searchParams).copies);
  return <EquipmentDesk copies={Number.isInteger(copies) && copies > 0 ? Math.min(copies, 10) : 1} />;
}
