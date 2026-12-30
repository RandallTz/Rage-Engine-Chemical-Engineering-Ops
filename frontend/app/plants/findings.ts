/** One list of what stops a plant: what the document lacks (`document/checks.ts`) and what the Engine answers about it. */
import { isPending, type Finding } from './document/checks';
import type { Plant } from './document/contract';
import { findBlock } from './document/edit';
import type { EngineFinding } from './engine/usePlantEngine';

/** What the document already says about the same element, for each code of the Engine. The rest is new. */
const SAID: Record<string, RegExp> = {
  temperature: /^Give its .*temperature/, pressure: /^Give its .*pressure/, amount: /^Give its .*amount/, composition: /^Give its composition/,
  not_connected: /^Connect it|^No stage delivers/, open_port: /^Not connected/, assumed: /^It is assumed/,
};
/** These are limits of what the Engine covers, not mistakes of the person. */
const LIMITS = ['state', 'substance_without_data'];
const general = (own: Finding[], subject: string) => own.some((f) => f.select === null && f.subject === subject);

/** The sum that the document checks by itself, only while the Engine has not answered. */
const LOCAL_SUM = /^Its composition adds|^The sum of its/;
const stops = (f: Finding) => isPending(f) || f.severity === 'unavailable';

/** `answered`: the answer of the Engine belongs to this plant. Then its judgement of a composition replaces the local one. */
export function allFindings(plant: Plant, document: Finding[], engine: readonly EngineFinding[], answered = true): Finding[] {
  const own = answered ? document.filter((f) => !LOCAL_SUM.test(f.message)) : document;
  const said = (f: EngineFinding, target: string | null) => {
    if (f.severity === 'note' || (!answered && f.code === 'composition')) return true;
    if (target === null) return f.code === 'no_equipment' ? own.some((x) => x.subject === 'Stages' || /^Open it and add/.test(x.message)) : ['substances', 'property_package', 'raw_material'].includes(f.code) && general(own, f.subject);
    if (f.code === 'open_stream') return own.some((x) => / goes to no | comes from no |^Nothing (enters|leaves)|^Open it and add/.test(x.message));
    if (f.code === 'state' && f.severity === 'missing') return own.some((x) => x.select === target && /^Say whether/.test(x.message));
    return own.some((x) => x.select === target && (SAID[f.code]?.test(x.message) || (/is not a unit for|cannot be read/.test(f.message) && /is not a unit for/.test(x.message))));
  };
  const read = (hide: boolean) => engine.flatMap((f, i): Finding[] => {
    const target = f.block ?? f.material ?? f.stream, stream = plant.streams.find((s) => s.id === f.stream);
    // An answer about the plant before the last edit can name an element that no longer exists.
    if (f.severity === 'note' || (hide && said(f, target)) || (f.block && !findBlock(plant, f.block)) || (f.material && !plant.materials.some((m) => m.id === f.material)) || (f.stream && !stream)) return [];
    const phase = f.material ? (f.field === 'connections' ? 'plant' : 'materials') : f.code === 'substances' || (f.code === 'property_package' && !target) ? 'substances' : f.code === 'raw_material' ? 'materials' : 'plant';
    return [{ id: `engine:${i}`, severity: f.severity === 'wrong' && LIMITS.includes(f.code) ? 'unavailable' : f.severity as Finding['severity'], phase, level: f.block ? findBlock(plant, f.block)!.parent : stream?.parent ?? null, select: target, subject: f.subject, message: f.message, ...(f.field && { field: f.field }) }];
  });
  const all = [...own, ...read(true)];
  // A refusal always has a visible reason, also when the document was thought to say it already.
  return answered && !all.some(stops) ? [...own, ...read(false)] : all;
}
