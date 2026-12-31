import { createDocumentStore, type StoredDocument } from '../../modules/document-store';
import { createHolder } from '../../modules/unsaved-changes';
import { readPlant, type Plant } from './document/contract';
import { emptyPlant } from './document/edit';

export const plantStore = createDocumentStore<Plant>({ storage: () => window.localStorage, prefix: 'rage.plant.v1.', noun: 'plant', read: readPlant, id: (p) => p.id, name: (p) => p.name });
/** Plants closed (for example with the Back button) while the browser could not save their last changes. */
export const unsavedPlants = createHolder<{ saved: StoredDocument<Plant>; draft: Plant }>();
export const newPlantId = () => `plant-${crypto.randomUUID()}`;
export const newPlant = (name: string) => emptyPlant(newPlantId(), name);
/** An imported plant never replaces a saved one: a repeated identity gets a new one. */
export function importPlant(text: string): Plant {
  const plant = plantStore.importText(text);
  return plantStore.raw(plant.id) === null ? plant : { ...plant, id: newPlantId() };
}
export const plantFileName = (plant: Plant) => `${plant.name.normalize('NFKD').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').toLowerCase() || 'plant'}.plant.json`;
