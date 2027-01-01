/** Declaration transport only. Python verifies units and conservation. */
import type {ModeloComun} from '../../motores/modelo/contrato';
/** Version 3 rate factors: dimensionless functions of one concentration each, so the rate-constant unit is unchanged. */
export type SaturationFactor={kind:'saturation';componentId:string;halfSaturationDataId:string;substrateInhibitionDataId?:string};
export type ProductInhibitionFactor={kind:'product_inhibition';componentId:string;maximumDataId:string};
export type RateFactor=SaturationFactor|ProductInhibitionFactor;
export type KineticReaction={id:string;stoichiometry:Record<string,string>;orders:Record<string,number>;rateConstantDataId:string;arrhenius?:{energyDataId:string;temperatureDataId:string};factors?:RateFactor[]};
type KineticVolumeContent={molarMassDataIds:Record<string,string>;elements:Record<string,Record<string,number>>;reactions:KineticReaction[]};
export type KineticVolume=KineticVolumeContent&{volumeDataId:string};
export type DynamicKineticVolume=KineticVolumeContent&{volumeSource:{kind:'control_volume'}};
export type KineticReactions={format:'rage.kinetic-reactions';version:1;volumes:Record<string,KineticVolume>}|{format:'rage.kinetic-reactions';version:2|3;volumes:Record<string,DynamicKineticVolume>};
const FACTORS:Record<string,[string[],string[]]>={saturation:[['componentId','halfSaturationDataId'],['substrateInhibitionDataId']],product_inhibition:[['componentId','maximumDataId'],[]]};
const FACTOR_DATA=['halfSaturationDataId','substrateInhibitionDataId','maximumDataId'];
function object(value:unknown,required:string[],optional:string[]=[]):Record<string,unknown>{
  if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Expected a kinetic declaration object.');
  const o=value as Record<string,unknown>;
  if(required.some(k=>!Object.hasOwn(o,k))||Object.keys(o).some(k=>!required.includes(k)&&!optional.includes(k)))throw new Error('Unknown or missing kinetic fields.');
  return o;
}
const record=(v:unknown)=>object(v,[],Object.keys(v&&typeof v==='object'&&!Array.isArray(v)?v:{}));
const same=(a:string[],b:string[])=>a.slice().sort().join('|')===b.slice().sort().join('|');
export function readKineticReactions(value:unknown,model:ModeloComun):KineticReactions{
  const root=object(value,['format','version','volumes']);
  if(root.format!=='rage.kinetic-reactions'||![1,2,3].includes(root.version as number))throw new Error('Unsupported kinetic reaction format/version.');
  const volumes=record(root.volumes);
  if(Object.keys(volumes).length&&model.motores.derivedExecution&&![1,5].includes(model.motores.derivedExecution.version))throw new Error('Kinetic declarations require explicit execution or its zero-accumulation specialization.');
  if(Object.keys(volumes).length>160)throw new Error('Too many kinetic volumes.');
  const datum=(id:unknown)=>{if(typeof id!=='string'||!Object.hasOwn(model.datos,id))throw new Error('Unknown kinetic datum.');};
  for(const [owner,item] of Object.entries(volumes)){
    const volume=model.volumenes.find(v=>v.id===owner);
    if(!volume?.balances.materia)throw new Error('Kinetics requires a volume with component balances.');
    const entry=object(item,[root.version===1?'volumeDataId':'volumeSource','molarMassDataIds','elements','reactions']),components=volume.componenteIds.map(String);
    if(root.version===1)datum(entry.volumeDataId);
    else if(object(entry.volumeSource,['kind']).kind!=='control_volume')throw new Error('Version 2 uses the dynamic control-volume quantity V(t).');
    const masses=record(entry.molarMassDataIds);
    if(!same(Object.keys(masses),components))throw new Error('Declare molar masses for every component.');
    Object.values(masses).forEach(datum);const elements=record(entry.elements);
    if(!Object.keys(elements).length||Object.keys(elements).length>120)throw new Error('Declare elemental composition.');
    for(const [name,values] of Object.entries(elements)){
      const row=record(values);
      if(!name.trim()||!same(Object.keys(row),components)||Object.values(row).some(n=>typeof n!=='number'||!Number.isInteger(n)||Math.abs(n)>100000||name!=='charge'&&n<0))throw new Error('Invalid elemental/charge composition.');
    }
    if(!Array.isArray(entry.reactions)||!entry.reactions.length||entry.reactions.length>100)throw new Error('Declare between one and 100 reactions.');
    const ids=new Set<string>(),rows:KineticReaction[]=[];
    for(const item of entry.reactions){
      const r=object(item,['id','stoichiometry','orders','rateConstantDataId'],root.version===3?['arrhenius','factors']:['arrhenius']);
      if(typeof r.id!=='string'||!(/^[A-Za-z][A-Za-z0-9_]{0,39}$/).test(r.id)||ids.has(r.id))throw new Error('Reaction identities must be distinct stable identifiers.');
      ids.add(r.id);datum(r.rateConstantDataId);const nu=record(r.stoichiometry),orders=record(r.orders);
      if(!same(Object.keys(nu),components)||Object.values(nu).some(n=>typeof n!=='string'||!(/^-?\d{1,8}(?:\/\d{1,8})?$/).test(n)||/\/0+$/.test(n)))throw new Error('Invalid rational stoichiometry.');
      if(Object.entries(orders).some(([c,n])=>!components.includes(c)||typeof n!=='number'||!Number.isInteger(n)||n<0||n>6))throw new Error('Invalid concentration orders.');
      if(r.arrhenius!==undefined){const a=object(r.arrhenius,['energyDataId','temperatureDataId']);datum(a.energyDataId);datum(a.temperatureDataId);}
      rows.push(r as unknown as KineticReaction);
      if(r.factors!==undefined){
        if(!Array.isArray(r.factors)||!r.factors.length||r.factors.length>4)throw new Error('Declare between one and four rate factors.');
        const taken=new Set<string>();
        for(const entry of r.factors){
          const kind=(entry&&typeof entry==='object'&&!Array.isArray(entry)?(entry as Record<string,unknown>).kind:undefined);
          if(typeof kind!=='string'||!Object.hasOwn(FACTORS,kind))throw new Error('A rate factor declares one supported kind.');
          const [need,extra]=FACTORS[kind],f=object(entry,['kind',...need],extra);
          if(typeof f.componentId!=='string'||!components.includes(f.componentId))throw new Error('A rate factor names a component of its own volume.');
          if(taken.has(kind+'|'+f.componentId))throw new Error('Declare at most one factor of each kind per component.');
          taken.add(kind+'|'+f.componentId);
          // The saturation factor is deduced from a catalytic site balance of one substrate on one site, and a
          // mass-action order in that same component would multiply its concentration in twice.
          if(kind==='saturation'){
            if(r.factors.filter(other=>(other as Record<string,unknown>)?.kind==='saturation').length>1)throw new Error('Declare at most one saturation factor per reaction; the mechanism of two substrates on one site is not recorded yet.');
            if((r.orders as Record<string,number>)[f.componentId as string])throw new Error('A component with a saturation factor carries no mass-action order; the factor already holds its concentration.');
          }
          for(const field of FACTOR_DATA)if(f[field]!==undefined)datum(f[field]);
        }
      }
    }
    // A reaction whose stoichiometry is a negative multiple of a factored one is its reverse law: the same
    // change read backwards with another extent, and the zero of that pair is not the chemical equilibrium of
    // the declared mechanism. Twice it, or half of it, is the same law, so the test is up to a factor.
    const value_=(text:string)=>{const [n,d]=text.split('/');return [Number(n),d===undefined?1:Number(d)] as const;};
    const reverse=(a:Record<string,string>,b:Record<string,string>)=>{
      let num=0,den=0;
      for(const component of new Set([...Object.keys(a),...Object.keys(b)])){
        const [hn,hd]=value_(a[component]??'0'),[tn,td]=value_(b[component]??'0');
        if(hn===0&&tn===0)continue;
        if(hn===0||tn===0)return false;
        if(den===0){num=tn*hd;den=td*hn;}                       // the ratio there/here as a fraction
        else if(tn*hd*den!==num*td*hn)return false;
      }
      return den!==0&&num/den<0;
    };
    for(const forward of rows)if(forward.factors?.length)for(const other of rows)
      if(other!==forward&&reverse(forward.stoichiometry,other.stoichiometry))
        throw new Error('The reverse stoichiometry of a reaction that declares rate factors is not admitted: the zero of that pair is not the chemical equilibrium of the declared mechanism.');
  }
  return value as KineticReactions;
}
