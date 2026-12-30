/** English text for the Engine's catalog, whose published names and sources are Spanish. Presentation only: identity is
 *  always the CAS number, the package id or the data key, and none of them changes here. */
const own = (names: Record<string, string>, key: string) => (Object.hasOwn(names, key) ? names[key] : null);
const SUBSTANCES: Record<string, string> = {
  '7732-18-5': 'Water', '64-17-5': 'Ethanol', '71-43-2': 'Benzene', '108-88-3': 'Toluene', '71-36-3': '1-Butanol', '141-78-6': 'Ethyl acetate',
  '67-56-1': 'Methanol', '67-64-1': 'Acetone', '64-19-7': 'Acetic acid', '124-38-9': 'Carbon dioxide',
};
/** A substance without an English name yet is shown by its CAS number, never by the Spanish name. */
export const substanceName = (cas: string) => own(SUBSTANCES, cas) ?? `CAS ${cas}`;
const PACKAGES: Record<string, string> = {
  'agua-iapws95': 'Water, IAPWS-95', 'agua-iapws95-hielo-ih': 'Water with ice, IAPWS-95 and R10-06', 'mezcla-ideal': 'Ideal mixture (Raoult)', 'nrtl-chemsep': 'NRTL, ChemSep parameters',
  'nrtl-lle-agua-butanol': 'NRTL for water and 1-butanol, two liquids', 'unifac-original-public': 'UNIFAC, original', 'unifac-dortmund-public': 'UNIFAC, Dortmund', 'unifac-original-lle-public': 'UNIFAC, two liquids',
};
export const packageName = (id: string) => own(PACKAGES, id) ?? id;
const DATA: Record<string, string> = {
  registro: 'its record', masa_molar: 'molar mass', presion_vapor: 'vapour pressure', cp_gas_ideal: 'ideal-gas heat capacity', volumen_liquido: 'liquid molar volume',
  parametros_nrtl_lle: 'NRTL parameters for two liquids', formulacion_iapws95: 'IAPWS-95 formulation',
};
export const dataName = (key: string) => own(DATA, key) ?? (key.startsWith('asignacion_grupos_') ? `UNIFAC groups (${key.slice(18)})` : 'another datum');
/** Bibliographic sources: only the connecting words are Spanish. */
export const sourceText = (published: string) => published.replace(/\b(\d+)a ed\./g, (_, n: string) => `${n}${/1[123]$/.test(n) ? 'th' : { 1: 'st', 2: 'nd', 3: 'rd' }[Number(n) % 10] ?? 'th'} ed.`)
  .replace(/\bap[eé]ndice\b/gi, 'appendix').replace(/ a (?=\d+(?:\.\d+)? K\b)/g, ' at ');
