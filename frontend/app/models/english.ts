/** Presentation-only compatibility for labels stored by earlier Spanish documents.
 * Protocol keys, equations, identifiers and user-authored names are never rewritten.
 */
const labels: Record<string, string> = {
  'Sin reacción ni fuentes de materia.': 'This equilibrium calculation has no reaction or matter source. In the matter balance, remove Generation and Consumption. If both are already removed, restore one of them and remove it again.',
  'El primer régimen no ejecuta intercambio restante ni fuentes materiales sin energía asociada.': 'This calculation needs a closed remaining boundary and no matter source. In the matter balance, declare no flow through the remaining boundary and remove Generation and Consumption.',
  'Volumen': 'Volume', 'Volumen fijo': 'Fixed volume', 'Frontera móvil': 'Moving boundary',
  'Presión exterior dada': 'Specified external pressure', 'La frontera no se mueve': 'The boundary does not move',
  'El volumen puede cambiar': 'The volume can change', 'Frontera móvil · presión uniforme': 'Moving boundary · uniform pressure',
  'Entalpía total': 'Total enthalpy', 'Balance en H': 'Enthalpy balance', 'Balance de materia': 'Matter balance',
  'Balance de energía': 'Energy balance', 'Cierre energético': 'Energy closure', 'Relación de volumen': 'Volume relation',
  'Volumen ocupado': 'Occupied volume', 'Volumen del dominio · fijo': 'Domain volume · fixed',
  'Volumen del dominio · móvil': 'Domain volume · moving', 'Geometría declarada': 'Declared geometry',
  'Relación energética sin declarar': 'Energy relation not declared', 'Relación de volumen sin declarar': 'Volume relation not declared',
  'Volumen ocupado por el fluido': 'Volume occupied by the fluid',
  'No se obtiene de la relación manual u(T)': 'Not obtained from the manual u(T) relation',
  'Trabajo de frontera': 'Boundary work', 'Presión impuesta': 'Imposed pressure',
  'Volumen ocupado · densidad constante': 'Occupied volume · constant density',
  'Compatibilidad · dominio fijo y densidad constante': 'Compatibility · fixed domain and constant density',
  'Volumen molar del líquido': 'Liquid molar volume', 'Cp del gas ideal': 'Ideal-gas Cp', 'Presión de vapor': 'Vapor pressure',
  'Dato sin declarar.': 'Datum not declared.', 'Declara la fuente de la sustitución.': 'Declare the override source.',
  'Declara un volumen positivo con su unidad.': 'Declare a positive volume with its unit.',
  'Declara Tmin < Tmax, en K.': 'Declare Tmin < Tmax in K.', 'Completa todos los coeficientes.': 'Complete all coefficients.',
  'Revisa la forma, Tc [K], Pc [Pa] y Tmax ≤ Tc.': 'Review the form, Tc [K], Pc [Pa] and Tmax ≤ Tc.',
  'Declarar frontera fija compartida': 'Declare a shared fixed boundary',
  'Cerrar transporte material por la superficie restante': 'Close material transport through the remaining surface',
  'Restaurar transporte material por el resto': 'Restore material transport through the remaining boundary',
  'Actualizar volumen y corrientes compartidos': 'Update the shared volume and streams',
  'local': 'Local', 'integral': 'Integral', 'total': 'Total',
  'materia': 'Matter', 'energia': 'Energy', 'momento': 'Momentum', 'termodinamica': 'Thermodynamics',
  'masica': 'Mass-based', 'molar': 'Molar', 'liquido': 'Liquid', 'vapor': 'Vapor', 'solido': 'Solid', 'fluido': 'Fluid',
  'cierre PH del paquete: energía de todas las fases': 'Package PH closure: energy of every phase',
  'cierre PH del paquete: volumen de todas las fases': 'Package PH closure: volume of every phase',
  'cierre UV del paquete: energía de todas las fases': 'Package UV closure: energy of every phase',
  'cierre UV del paquete: volumen de todas las fases': 'Package UV closure: volume of every phase',
  'reparto de equilibrio entre todas las fases candidatas, con prueba de estabilidad; una fase ausente tiene cantidad cero': 'Equilibrium partition over all candidate phases, with stability search; an absent phase has zero amount',
  'trabajo de frontera P dV/dt (comprobación)': 'Boundary work P dV/dt (verification)',
  'continuidad de presión declarada': 'Declared pressure continuity',
  'composición del donante según el signo del caudal': 'Donor composition follows the flow direction',
  'entalpía del donante según el signo del caudal': 'Donor enthalpy follows the flow direction',
  'caudal en base molar': 'Molar flow rate',
  'conservación por componente': 'Conservation of each component',
  'primera ley': 'First law',
  'conservación global del componente': 'Global component conservation',
  'conservación global de energía': 'Global energy conservation',
  'Conservación local': 'Local conservation', 'Dominio': 'Domain', 'Fronteras': 'Boundaries',
  'Masa inicial': 'Initial mass', 'Densidad inicial': 'Initial density', 'Volumen inicial': 'Initial volume',
  'Inicio del dominio': 'Domain start', 'Final del dominio': 'Domain end', 'Volumen del dominio': 'Domain volume',
  'Concentración media del componente': 'Mean component concentration', 'Flujo por la frontera restante': 'Flow through the remaining boundary',
  'Generación': 'Generation', 'Consumo': 'Consumption', 'Generación local': 'Local generation', 'Consumo local': 'Local consumption',
  'Flujo difusivo': 'Diffusive flux', 'Difusividad': 'Diffusivity', 'Dato inicial': 'Initial condition', 'Dato': 'Datum',
  'Geometría': 'Geometry', 'Parámetro': 'Parameter', 'Dato de frontera': 'Boundary datum',
  'Materia': 'Matter', 'Energía': 'Energy', 'Momento': 'Momentum', 'Termodinámica': 'Thermodynamics',
  'Balance fundamental': 'Fundamental balance', 'Diferencial': 'Differential', 'Integral': 'Integral', 'Total': 'Total',
  'masa': 'mass', 'densidad': 'density', 'volumen': 'volume', 'tiempo': 'time',
  'Energía interna': 'Internal energy', 'Temperatura': 'Temperature', 'Presión': 'Pressure',
  'Calor': 'Heat', 'Trabajo': 'Work', 'Componentes': 'Components', 'Corrientes': 'Streams',
  'Por balance': 'From balance', 'Por relación': 'From relation', 'Por cierre': 'From closure', 'Pendiente': 'Missing',
  'Sin modelo': 'No model', 'Composición': 'Composition', 'Conservación': 'Conservation',
  'La ecuación no tiene acumulación temporal. La resolución algebraica queda pendiente.': 'The equation has no time accumulation. Algebraic solution is not yet supported.',
  'Añade al menos un componente a la hoja.': 'Add at least one component in Model.',
  'La forma integral necesita una reducción total o una discretización espacial declarada.': 'The integral form requires a total reduction or a declared spatial discretization.',
  'La primera discretización 1D admite coordenadas cartesianas.': 'The current 1D discretization supports Cartesian coordinates.',
  'Deja una dirección espacial activa y declara invariancia en las otras dos.': 'Keep one active spatial direction and declare invariance in the other two.',
  'Declara una frontera fija para esta malla 1D.': 'Declare a fixed boundary for this 1D mesh.',
  'Concentración': 'Concentration', 'Volumen de control': 'Control volume',
  // Solve and Results: data names, blocking conditions and value errors of the numerical path.
  'Energía · relación de estado': 'Energy · state relation',
  'Energía · transferencias': 'Energy · transfers',
  'Derivada du/dT declarada': 'Specific heat · declared du/dT',
  'Energía interna específica de referencia': 'Reference specific internal energy',
  'Temperatura de referencia': 'Reference temperature',
  'Energía inicial': 'Initial internal energy',
  'Temperatura inicial': 'Initial temperature',
  'Límite térmico inferior': 'Lower temperature limit',
  'Límite térmico superior': 'Upper temperature limit',
  'Densidad de mezcla constante': 'Constant mixture density',
  'Presión uniforme': 'Uniform pressure',
  'Calor hacia el volumen (+ entra, − sale)': 'Heat into the region (+ in, − out)',
  'Calor hacia el volumen': 'Heat into the region',
  'Trabajo de esfuerzos viscosos hacia el volumen': 'Viscous work on the region',
  'Trabajo viscoso hacia el volumen': 'Viscous work on the region',
  'Trabajo de esfuerzos': 'Work of stresses',
  'Trabajo de fuerzas de volumen': 'Work of body forces',
  'Aporte volumétrico integrado': 'Integrated volumetric source',
  'Energía total almacenada': 'Total stored energy',
  'Energía almacenada': 'Stored energy',
  'Energía interna almacenada': 'Stored internal energy',
  'Trabajo de presión de la frontera': 'Boundary pressure work',
  'Acumulación energética': 'Energy accumulation',
  'Cierre energético · lineal': 'Energy closure · linear',
  'Dominio ocupado por el fluido': 'Domain occupied by the fluid',
  'Masa constante declarada': 'Declared constant mass',
  'Volumen de control · geometría': 'Control volume · geometry',
  'Volumen no disponible.': 'This region is not available.',
  'Resultado del motor': 'Engine result',
  'cierre del presupuesto (cambio de cantidad menos frontera y fuentes)': 'budget closure (change in amount minus boundary and sources)',
  'El primer ensamblaje de energía admite un volumen. La energía de varios volúmenes queda pendiente.': 'This path solves energy for one region. Energy across several regions is not supported here yet.',
  'La relación energética ejecutable requiere un componente; la energía de mezclas queda pendiente.': 'The declared u(T) relation solves one component. For a mixture, select a property package in Thermodynamics.',
  'Conserva la masa como estado y expresa materia en forma total para acoplar U.': 'To couple the energy balance, choose the Total form of the matter balance in Model and keep mass as its state.',
  'Las fuentes materiales requieren declarar la energía asociada; quedan fuera de este primer hito.': 'Generation and consumption need an associated energy, which this path does not support yet. Remove them in Model.',
  'Completa la transformación de energía a forma total (Gauss, Reynolds y puertos).': 'Bring the energy balance to its Total form in Model (Integrate · Gauss, Reynolds, Total · ports).',
  'Actualiza el volumen y las corrientes en el desglose de energía.': 'Update the region and its streams in the energy derivation in Model.',
  'El primer solver energético es temporal; no ejecuta la reducción estacionaria.': 'This path solves energy over time and does not run the steady reduction. Keep energy accumulation in Model.',
  'Declara la energía cinética despreciable o aporta su modelo; este primer solver conserva U.': 'Declare kinetic energy negligible in Model; this solver conserves internal energy U.',
  'Descompón los esfuerzos en presión y esfuerzo viscoso antes de ensamblar energía.': 'Separate pressure and viscosity in the energy balance in Model.',
  'Declara estado térmico uniforme para reducir U a m u(T).': 'Declare uniform temperature and specific energy in Model, so that U = m u(T).',
  'Declara en Termodinámica el régimen monofásico sin cambio de fase para esta relación u(T).': 'Declare a single phase and no phase change in Thermodynamics; this u(T) relation needs both.',
  'Declara en Termodinámica una relación u(T); no se puede obtener T únicamente con el balance.': 'Declare a u(T) relation in Thermodynamics; the balance alone does not give T.',
  'El intercambio material por la superficie restante sigue pendiente.': 'Flow through the remaining boundary is not specified. Declare no flow through it in Model, or enter it as a stream.',
  'Para corrientes abiertas, declara densidad constante (Termodinámica) y presión uniforme.': 'With open streams, declare constant density in Thermodynamics and uniform pressure in Energy.',
  'La frontera móvil necesita una relación de trabajo de presión; declara presión uniforme.': 'A moving boundary needs a pressure-work relation; declare uniform pressure in Energy.',
  'Declara la presión impuesta o un cierre que permita calcularla; la uniformidad espacial no determina P(t).': 'Declare a prescribed pressure or a closure that gives it; uniform pressure alone does not determine P(t).',
  'La reducción de presión impuesta requiere equilibrio mecánico con presión espacialmente uniforme.': 'A prescribed pressure requires a spatially uniform pressure.',
  'Declara densidad constante en Termodinámica para obtener dV/dt de dm/dt en esta primera relación.': 'Declare constant density in Thermodynamics to obtain dV/dt from dm/dt.',
  'Activa materia para resolver cantidades variables con corrientes. Energía sola admite masa constante en un volumen cerrado.': 'Activate the matter balance to solve variable amounts with streams. Energy alone needs a closed region with constant mass.',
  'La transferencia energética selectiva requiere otra relación y no se ejecuta como convección.': 'Selective energy transfer needs another relation and is not solved as convection.',
  'La antigua exclusión de todos los esfuerzos necesita reformularse explícitamente en el nuevo desglose.': 'This model excludes all stresses with an older assumption. Declare it again in Energy.',
  'Completa los datos de materia y energía.': 'Complete the matter and energy data.',
  'Completa los datos pendientes.': 'Complete the missing data.',
  'Este ensamblaje energético requiere una sola masa, en kg.': 'This energy solution needs a single mass, in kg.',
  'Dato no finito.': 'Enter a finite number.',
  'Debe ser positivo.': 'Enter a positive value.',
  'Tolerancia energética fuera de rango (J).': 'The energy tolerance is out of range (J).',
  'Debe superar el límite inferior.': 'Must be greater than the lower limit.',
  'Estado inicial fuera del dominio térmico.': 'The initial temperature is outside the declared temperature limits.',
  'Debe ser positiva para definir T desde U/m.': 'Must be positive, so that U/m gives a temperature.',
  'La temperatura derivada de U(0) está fuera del dominio térmico.': 'The temperature obtained from U(0) is outside the declared temperature limits.',
  'Una masa inicial positiva es necesaria para definir T desde U/m.': 'Enter a positive initial mass, so that U/m gives a temperature.',
  'Masa agotada: U/m no define temperatura.': 'The region ran out of mass, so U/m no longer gives a temperature.',
  'La masa y densidad declaradas contradicen el volumen geométrico fijo.': 'The declared mass and density contradict the fixed volume.',
  'Presión absoluta negativa.': 'The absolute pressure is negative.',
  'El volumen declarado contradice V=m/rho de la relación de estado.': 'The declared volume contradicts V = m/ρ.',
  'Frontera fija y densidad constante exigen dm/dt=0 cuando el fluido ocupa el dominio completo; los caudales declarados se contradicen.': 'A fixed boundary and constant density require dm/dt = 0 when the fluid fills the region; the declared flows contradict it.',
  'Evaluación energética no finita.': 'The energy evaluation is not finite.',
  'El solver admite hasta ocho componentes.': 'This solver accepts up to eight components.',
  'En 1D declara las condiciones de los extremos en Resolver. Los puertos macroscópicos necesitan geometría adicional.': 'In 1D, declare the conditions at both ends in Solve. Streams need additional geometry.',
  'Retira la condición global de frontera sin flujo para declarar cada extremo en Resolver.': 'Remove "No flow through the remaining boundary" in Model to declare each end in Solve.',
  'Usa la conservación local sin sustituciones macroscópicas para discretizar el campo.': 'Use the local conservation law without region-level substitutions to discretize the field.',
  'La reducción a un volumen común de varias especies necesita un cierre adicional. Conserva las masas como estados.': 'Reducing several components to one common volume needs another closure. Keep the masses as states.',
  'Las restricciones locales del campo necesitan compatibilidad adicional con los flujos totales. Resuelve la forma local o retira esas restricciones para este cálculo macroscópico.': 'The local field restrictions may conflict with the total flows. Solve the local form or remove those restrictions.',
  'Para ejecutar también las relaciones macroscópicas, expresa la ecuación en forma total.': 'Choose the Total equation form in Model to solve the region-level relations.',
  'El tiempo debe ser finito y mayor que cero.': 'Enter a final time greater than zero.',
  'Condición de frontera no admitida.': 'This boundary condition is not supported.',
  'Selecciona densidad o volumen.': 'Select density or volume.',
  'Método no admitido.': 'This method is not supported.',
  'El método implícito está disponible solo para la ecuación temporal sin malla.': 'The implicit method is available only for time equations without a mesh.',
  'Usa de 4 a 160 celdas.': 'Use 4 to 160 cells.',
  'Usa de 2 a 201 muestras.': 'Use 2 to 201 samples.',
  'Tolerancias fuera del rango admitido.': 'The tolerances are out of range.',
  'El valor normalizado no es finito.': 'The value in SI units is not finite.',
  'La masa inicial no puede ser negativa.': 'The initial mass cannot be negative.',
  'Para empezar desde volumen cero, retira las fuentes de dominio y declara los flujos de frontera.': 'To start from zero volume, remove the sources and declare the boundary flows.',
  'La densidad debe ser positiva.': 'The density must be positive.',
  'Las tasas brutas no pueden ser negativas.': 'Gross rates cannot be negative.',
  'La definición de densidad media exige un volumen positivo. Para iniciar vacío, conserva la masa como variable.': 'A mean density needs a positive volume. To start empty, keep mass as the variable.',
  'El volumen debe ser positivo.': 'The volume must be positive.',
  'El final del dominio debe ser mayor que el inicio.': 'The domain end must be greater than its start.',
  'La densidad inicial no puede ser negativa.': 'The initial density cannot be negative.',
  'La malla no puede distinguir sus celdas a esa escala y posición.': 'The mesh cannot resolve its cells at this scale and position.',
  'La densidad total no es uniforme en espacio: contradice la relación laplaciana elegida.': 'The total density is not spatially uniform, which contradicts the chosen Laplacian relation.',
  'Una condición de frontera tiene densidad negativa.': 'A boundary condition has a negative density.',
  'La relación de Fick necesita densidad total positiva.': 'Fick\'s law needs a positive total density.',
  'La difusividad no puede ser negativa.': 'The diffusivity cannot be negative.',
  'La velocidad o el flujo declarado contradice la frontera impermeable.': 'The declared velocity or flux contradicts the impermeable boundary.',
  'Los flujos difusivos no suman cero. Declara coeficientes compatibles con la velocidad media en masa.': 'The diffusive fluxes do not add up to zero. Declare coefficients compatible with the mass-average velocity.',
  'Generación y consumo son tasas brutas no negativas.': 'Generation and consumption are gross rates and cannot be negative.',
  'Fuentes o velocidad incompatibles con la densidad total uniforme.': 'The sources or the velocity contradict a uniform total density.',
  'Los datos de ambos extremos no son periódicos.': 'The data at both ends are not periodic.',
  'Falta un valor o expresión.': 'Enter a value or an expression.',
  'La expresión es demasiado larga.': 'The expression is too long.',
  'Expresión incompleta.': 'The expression is incomplete.',
  'Falta cerrar el paréntesis.': 'A closing parenthesis is missing.',
  'Número no finito.': 'Enter a finite number.',
  'Falta cerrar la función.': 'The function is not closed.',
  'Cantidad de argumentos no admitida.': 'Wrong number of arguments.',
  'Operación o paréntesis inesperado.': 'Unexpected operator or parenthesis.',
  'La expresión produjo un valor no finito.': 'The expression gives a value that is not finite.',
  'Temperatura absoluta: usa conversión con desplazamiento.': 'Use an absolute temperature unit.',
  'No se pudo abrir el almacenamiento de resultados.': 'The result storage of this browser could not be opened.',
  'No se pudo guardar el resultado.': 'The result could not be saved.',
  'El guardado del resultado fue interrumpido.': 'Saving the result was interrupted.',
  'No se pudo leer el resultado.': 'The result could not be read.',
  'El archivo de hojas guardadas no tiene un formato válido.': 'The saved models in this browser are not in a valid format.',
  'Cálculo cancelado.': 'The calculation was cancelled.',
  'Polares / cilíndricas': 'Polar / cylindrical',
  'Recuperar hipótesis local de estacionario': 'Restore the local steady-state assumption',
  'Recuperar hipótesis sin conducción local': 'Restore the assumption of no local conduction',
  'Recuperar hipótesis sin trabajo de fuerzas de volumen': 'Restore the assumption of no body-force work',
  'Conservar restricción heredada del trabajo total de esfuerzos': 'Keep the inherited restriction on total stress work',
  'Actualizar el volumen y sus corrientes': 'Update the region and its streams',
};
const phrases: [RegExp, string][] = [
  [/^Temperatura exterior · corriente (\S+)/, 'External temperature · stream $1'], [/^Corriente (\S+) · energía$/, 'Stream $1 · energy'],
  [/^Caudal · corriente (\S+)$/, 'Flow rate · stream $1'], [/^Entalpía(?: del donante)? · corriente (\S+)$/, 'Donor enthalpy · stream $1'],
  [/^Energía (?:hacia el volumen|transportada) · corriente (\S+)$/, 'Energy into the region · stream $1'], [/^Trabajo de flujo · corriente (\S+)$/, 'Flow work · stream $1'],
  [/^Donante · corriente (\S+)$/, 'Donor · stream $1'], [/^El balance de energía: /, 'Energy balance: '],
  [/^Dato pendiente: (.+)\.$/, 'Missing value: $1.'], [/^(.+): dato no finito\.$/, '$1: enter a finite number.'],
  [/^Corriente (\S+): temperatura exterior fuera del dominio térmico\.$/, 'Stream $1: the external temperature is outside the declared temperature limits.'],
  [/^Corriente (\S+): presión incompatible con la hipótesis de presión uniforme\.$/, 'Stream $1: its pressure contradicts the uniform-pressure assumption.'],
  [/^S(\S+): temperatura duplicada en corriente y datos de energía\.$/, 'Stream $1: its temperature is declared twice, in the stream and in the energy data.'],
  [/^(.+): la tasa bruta declarada no puede ser negativa\.$/, '$1: the declared gross rate cannot be negative.'],
  [/^(.+): declara masa molar positiva, unidad y fuente para usar caudales molares\.$/, '$1: declare its molar mass, unit and source to use molar flow rates.'],
  [/^Símbolo no permitido en «(.*)»\.$/, 'This symbol is not allowed: "$1".'], [/^(\S+) necesita paréntesis\.$/, '$1 needs parentheses.'],
  [/^Unidad incompatible: (.+)\.$/, 'Incompatible unit: $1.'], [/^unidad sin interpretar: /, 'unknown unit: '],
  [/^Término energético no implementado: (.+)\.$/, 'Energy term not supported: $1.'],
  [/^El Engine no publicó la serie (.+)\.$/, 'The Engine did not publish the series $1.'], [/^Engine común · /, 'Common Engine · '],
  [/^Servicio del Engine no disponible \((.*)\)\.$/, 'The Engine is not responding ($1). Check that the server is running, then try again.'],
  [/^El Engine no puede describir este modelo: /, 'The Engine cannot describe this model: '],
  [/^Cantidad por área · /, 'Amount per area · '], [/^Mínimo · /, 'Minimum · '], [/^Máximo · /, 'Maximum · '],
  [/ · no disponible para esta operación$/, ' · unavailable for this operation'],
  [/ · guardado; no publicado$/, ' · saved; not published'], [/ · catálogo sin cargar$/, ' · catalog not loaded'],
  [/^Masa · /, 'Mass · '], [/^Corriente /, 'Stream '], [/^Volumen geométrico fijo$/, 'Fixed geometric volume'],
  [/^Velocidad en /, 'Velocity along '], [/^Entrada /, 'Inlet '], [/^Salida /, 'Outlet '],
  [/^Extremo izquierdo/, 'Left boundary'], [/^Extremo derecho/, 'Right boundary'],
  [/^Expresar en forma /, 'Express in '], [/^Coordenadas: /, 'Coordinates: '],
  [/^Añadir componente: /, 'Add component: '], [/^Renombrar componente /, 'Rename component '], [/^Retirar componente: /, 'Remove component: '],
  [/^Eliminar /, 'Remove '], [/^Restaurar /, 'Restore '], [/^Declarar /, 'Declare '], [/^Aplicar: /, 'Apply: '], [/^Retirar: /, 'Remove: '],
  [/convección/g, 'convection'], [/difusión/g, 'diffusion'], [/generación/g, 'generation'], [/consumo/g, 'consumption'],
  [/sin variación/gi, 'no variation'], [/variación/g, 'variation'], [/uniforme en el espacio/g, 'spatially uniform'], [/variable en el espacio/g, 'spatially variable'],
  [/^Fijar el dominio$/, 'Fix the domain'], [/^Permitir dominio móvil$/, 'Allow a moving domain'],
  [/^Anular acumulación local$/, 'Remove local accumulation'], [/^Anular acumulación total$/, 'Remove total accumulation'],
  [/^Frontera fija$/, 'Fixed boundary'], [/^Resto de la frontera sin flujo$/, 'No flow through the remaining boundary'],
  [/^Balance de /, 'Balance for '], [/^Evolución de la masa$/, 'Mass over time'], [/^Evolución de la densidad$/, 'Density over time'],
  [/^Evolución del volumen$/, 'Volume over time'], [/^Temperatura del volumen$/, 'Volume temperature'],
];
export function englishLabel(value: string): string {
  if (labels[value]) return labels[value];
  return phrases.reduce((text, [pattern, translation]) => text.replace(pattern, translation), value);
}

const roles: Record<string, string> = {
  generacion: 'generation', consumo: 'consumption', resto: 'flow through the remaining boundary',
  calor: 'heat', trabajo_viscoso: 'viscous work', fuerzas: 'work of body forces', fuente: 'energy source',
};
const term = (key: string) => {
  const [role, component] = key.split('.');
  return `${roles[role] ?? role}${component ? ` of component ${component}` : ''}`;
};
const owner = (text: string) => text
  .replace(/^termodinamica\.paquetes\[\d+\]\.modelo\.id: Text required$/, 'Select a thermodynamic package under Physical system in Model.')
  .replace(/^(?:termodinamica|volumenes|corrientes|intercambios|datos|matematico|motores|estudio|template|flowsheet)[\w.[\]-]*: (?=[A-Z])/, '')
  .replace(/^(?:motor de balances|Balance engine): /, '')
  .replace(/^volumen dominio: /, 'This region: ').replace(/^volumen (\S+): /, 'Region $1: ')
  .replace(/^corriente (\S+): /, 'Stream $1: ');
const requirements: [RegExp, string | ((...match: string[]) => string)][] = [
  [/^(?:signal timed out|The operation (?:was aborted due to timeout|timed out\.?))$/, 'The Engine did not answer in time. It may be busy with another calculation. Try again.'],
  [/^(?:Failed to fetch|NetworkError.*|Load failed)$/, 'The Engine is not reachable. Check that the server is running, then try again.'],
  [/^An equilibrium closure requires a rigid boundary \(UV\) or prescribed pressure \(PH\)$/, 'Choose the mechanical boundary under Physical system in Model: a rigid vessel, or a moving boundary with specified pressure.'],
  [/^Use total component inventories and total energy\.$/, 'In Model, choose the Total form of the matter balance and of the energy balance.'],
  [/^The unclosed boundary remainder requires a flux law\.$/, 'In the matter balance, declare no flow through the remaining boundary.'],
  [/^Material sources require an executable constitutive law\.$/, 'In the matter balance, remove generation and consumption, or declare a reaction law.'],
  [/^This equilibrium compiler executes matter and energy balances without momentum\.$/, 'Under Physical system in Model, activate the Matter and Energy balances and leave Momentum inactive.'],
  [/^The first law requires the supported uniform pressure-work formulation\.$/, 'In the energy balance, separate pressure and viscosity, neglect kinetic energy and viscous work, remove body-force work and volumetric sources, and declare uniform temperature.'],
  [/el motor de balances genera la forma total con la masa de cada componente como estado;.*$/, 'the equations are not in a form the common solver runs yet. In Model, choose the Total equation form, or keep one spatial direction for a 1D field.'],
  [/reglas de estado: pendientes del motor de balances$/, 'these state rules are not supported by the common solver yet.'],
  [/sus supuestos conservan el término (?:de energía )?(\S+) y no tiene dato$/, (_, key) => `the assumptions keep the ${term(key)}, and it has no value yet. Enter it in Solve, or remove the term with an assumption in Model.`],
  [/su estado sale del equilibrio;.*$/, 'its state comes from phase equilibrium and is solved through the equilibrium path.'],
  [/declara u\(T\) sin balance de energía activo$/, 'u(T) is declared but the energy balance is inactive. Activate Energy in Model.'],
  [/el balance de momento todavía no se genera$/, 'the momentum balance cannot be solved on this path yet. Its equations remain available in Model.'],
  [/caudal volumétrico: pendiente del motor de balances$/, 'volumetric flow rates are not supported here yet. Specify a mass or molar flow rate.'],
  [/el modo (\S+) necesita el estado del donante.*$/, 'this flow specification needs the thermodynamic state of the source region.'],
  [/caudal molar del componente (\S+) sin masa molar declarada$/, 'the molar flow of component $1 needs its molar mass. Declare it in the component data.'],
  [/sin balance de materia la cantidad es constante, y la corriente (\S+) la cambia; activa materia$/, 'stream $1 changes the amount of matter, but the matter balance is inactive. Activate Matter in Model.'],
  [/sus supuestos eliminan el transporte por la frontera y la corriente (\S+) la atraviesa$/, 'the assumptions remove transport through the boundary, but stream $1 crosses it. Remove one of the two.'],
  [/una fuente uniforme por volumen necesita el volumen del dominio como dato$/, 'a uniform source per unit volume needs the region volume as a datum.'],
  [/sin acumulación el balance es algebraico \(estacionario\): pendiente de los solvers$/, 'without accumulation the balance is algebraic, and this path does not solve it yet. Keep accumulation in Model.'],
  [/faltan las cantidades iniciales$/, 'the initial component masses are missing. Enter them in Solve.'],
  [/falta la cantidad inicial del componente (\S+)$/, 'the initial mass of component $1 is missing. Enter it in Solve.'],
  [/balance de energía activo sin su formulación$/, 'the energy balance is active but has no formulation. Open Energy in Model.'],
  [/el estado no se evalúa; declara u\(T\).*$/, 'no relation gives the temperature. In Thermodynamics, declare u(T) or select a property package.'],
  [/la energía debe estar en forma total \(Gauss, Reynolds y puertos\)/, 'use the Total form of the energy balance'],
  [/sin acumulación el balance es algebraico \(estacionario\)/, 'keep energy accumulation'],
  [/la energía cinética no se ha declarado despreciable y u\(T\) no la contiene/, 'declare kinetic energy negligible, because u(T) does not contain it'],
  [/U = m u\(T\) exige estado térmico uniforme/, 'declare a uniform thermal state'],
  [/u\(T\) lineal exige régimen monofásico sin cambio de fase/, 'declare a single phase without phase change'],
  [/los esfuerzos deben separarse en presión y esfuerzo viscoso/, 'separate stress into pressure and viscous stress'],
  [/u\(T\) sin sus parámetros.*$/, 'u(T) needs its parameters: c, u_ref, T_ref, T_min and T_max. Enter them in Solve.'],
  [/los parámetros de u\(T\) deben ser constantes$/, 'the u(T) parameters must be constants.'],
  [/u\(T\) necesita c > 0 y T_max > T_min$/, 'u(T) needs c > 0 and T_max > T_min.'],
  [/con corrientes, la energía de flujo necesita presión impuesta y densidad \(p\/rho\)$/, 'with streams, flow energy needs a prescribed pressure and a density (p/ρ).'],
  [/su otro extremo \((\S+)\) no tiene balance de energía$/, 'region $1 at its other end has no energy balance.'],
  [/la frontera móvil necesita presión impuesta y densidad para su trabajo p dV\/dt$/, 'a moving boundary needs a prescribed pressure and a density for its work p dV/dt.'],
  [/falta la energía o la temperatura inicial$/, 'the initial energy or temperature is missing. Enter it in Solve.'],
  [/^(datos\.\S+|\S+): dato pendiente$/, 'A value is missing ($1). Enter it in Solve.'],
  [/^(\S+): dato inexistente$/, 'A required value does not exist yet ($1). Enter it in Solve.'],
  [/^el modelo no tiene volúmenes$/, 'The model has no physical region yet.'],
];
/** Presentation of a server requirement: one English sentence that says what to do.
 * Unknown messages pass through unchanged; the original stays under Technical details. */
const VALUES: Record<string, string> = {tf: 'final time', T0: 'initial temperature', U0: 'initial internal energy', cu: 'specific heat du/dT', Q: 'heat into the region'};
/** Region that owns a diagnostic path, so the same datum missing in two regions reads as two requirements. */
const REGION_ID = /^(?:datos\.)?(?:volumen\.([^.]+)\.|([^._]+)__)/;
function regionOf(path: string, names: Record<string, string>): string {
  const index = /^volumenes\[(\d+)\]/.exec(path)?.[1], owner = REGION_ID.exec(path), id = owner?.[1] ?? owner?.[2];
  if (index !== undefined) return names[`region:${index}`] ?? `region ${Number(index) + 1}`;
  if (id === undefined) return '';
  // An unknown `owner__` prefix may be something else than a region; it stays in the name of the datum.
  return names[`region:${id}`] ?? (owner?.[1] || /^v\d+$/.test(id) ? `region ${id.replace(/^v(?=\d+$)/, '')}` : '');
}
/** One diagnostic as a sentence. A missing datum is named, because the server message alone does not say which one.
 * `names` holds component names by id and region names by `region:<index>` and `region:<id>`. */
export function diagnosticText(diagnostic: {path: string; message: string}, names: Record<string, string> = {}): string {
  const named = (text: string) => text.replace(/\bcomponent (\d+)\b/g, (all, id) => names[id] ?? all);
  if (!/^A numerical datum is pending\.?$|^An initial datum is pending/.test(diagnostic.message)) return named(requirementText(diagnostic.message));
  const region = regionOf(diagnostic.path, names);
  const id = (region ? diagnostic.path.replace(REGION_ID, '') : diagnostic.path).replace(/^datos\./, '').replace(/^estudio\./, '').replace(/^energia_/, '');
  const initial = /(?:inicial|cantidades|\bn0\.).*?(\d+)$/.exec(diagnostic.path);
  const name = VALUES[id] ?? (initial ? `initial amount of component ${initial[1]}` : /^(volumenes|corrientes|intercambios|modelo|estudio|datos)\b/.test(id) ? '' : datumLabel(id));
  if (region) return named(`Missing value in ${region}: ${name || 'some required values'}. Enter ${name ? 'it' : 'them'} in Solve.`);
  return named(name ? `Missing value: ${name}. Enter it in Solve.` : 'Some required values are missing. Enter them in Solve.');
}
/** Headline of a rejected request. Several located problems are listed under it, never joined in one line. */
export function problemText(error: Error & {diagnostics?: {path: string; message: string}[]}, names: Record<string, string> = {}): string {
  const texts = new Set((error.diagnostics ?? []).map(item => diagnosticText(item, names)));
  return texts.size > 1 ? 'The model is not ready to run. Complete the points below.' : [...texts][0] ?? requirementText(error.message);
}
const ROLES:Record<string,string>={inicial:'initial value',frontera:'boundary value',geometria:'geometry',estudio:'study setting',parametro:'parameter'};
export const datumRole=(role:string)=>ROLES[role]??role;
/** Readable label for a stored datum id (`cell.maximumTemperature`, `solve.gain_TC1`). The id stays the key. */
export function datumLabel(id:string){
  if(/^(?:solve\.|estudio\.)?tf$/.test(id))return 'Final time';
  const parts=id.replace(/^solve\./,'').split(/[._]/).filter(Boolean)
    .map(part=>/^[A-Z]{1,3}\d*$|^.{1,2}$/.test(part)?part:part.replace(/([a-z])([A-Z])/g,'$1 $2').replace(/([a-z])(\d+)$/,'$1 $2').replace(/ [A-Z](?=[a-z])/g,t=>t.toLowerCase()));
  const text=parts.join(' · ');return text.length>2?text[0].toUpperCase()+text.slice(1):text;
}
export function requirementText(message: string): string {
  const located = owner(message);
  const [, subject = '', body] = /^((?:This region|Region \S+|Stream \S+): )?([\s\S]*)$/.exec(located)!;
  return subject + requirements.reduce((text, [pattern, replacement]) =>
    typeof replacement === 'string' ? text.replace(pattern, replacement) : text.replace(pattern, replacement), englishLabel(body));
}
