/** Single owner of the integration-method choice. Each execution path offers only the methods it runs:
 * the common Python compiler RK45 and variable-order BDF (docs/contracts/common-model.md, 7a), the
 * browser solver RK45 and implicit Euler. A saved method that the path does not run stays in the
 * document and is reported; it is never replaced by another method without the user's selection. */
export type IntegrationMethod = 'rk45' | 'bdf' | 'euler_implicito';
export type ExecutionPath = 'common' | 'browser';
export type MethodOption = { value: IntegrationMethod; label: string; unavailable?: true };

const RK45: MethodOption = { value: 'rk45', label: 'Adaptive RK45' };
const BDF: MethodOption = { value: 'bdf', label: 'Adaptive implicit BDF' };
const EULER: MethodOption = { value: 'euler_implicito', label: 'Adaptive implicit Euler' };

export function availableMethods(path: ExecutionPath, spatial = false): MethodOption[] {
  if (path === 'common') return [RK45, BDF];
  return spatial ? [{ ...RK45, label: 'Finite volumes + RK45' }] : [RK45, EULER];
}

/** Selector contents: the available methods, preceded by the saved one when this path does not run it. */
export function methodOptions(saved: IntegrationMethod, path: ExecutionPath, spatial = false): MethodOption[] {
  const available = availableMethods(path, spatial);
  if (available.some(option => option.value === saved)) return available;
  const label = [RK45, BDF, EULER].find(option => option.value === saved)?.label ?? String(saved);
  return [{ value: saved, label: `${label} (saved, not available here)`, unavailable: true }, ...available];
}

/** Why the saved method cannot run on this path, or an empty string. */
export function methodIssue(saved: IntegrationMethod, path: ExecutionPath, spatial = false): string {
  const available = availableMethods(path, spatial);
  if (available.some(option => option.value === saved)) return '';
  const alternatives = available.map(option => option.label).join(' or ');
  if (path === 'common' && saved === 'euler_implicito')
    return `This model was saved with implicit Euler, which the shared Python solver does not implement. The saved choice was not changed. Select ${alternatives} in Numerical settings; variable-order BDF is not implicit Euler.`;
  return `The saved integration method (${saved}) is not available for this formulation. The saved choice was not changed. Select ${alternatives} in Numerical settings.`;
}
