"""Recorded thermodynamic assumptions and explicit equilibrium-package selection."""
import copy
from core.modelo.operation_journal import JournalError, keys, read_operations, replay, evidence, edit
FORMAT="rage.thermodynamic-derivation"

def fundamental():
    return {"monofasico":False,"sinCambioFase":False,"densidadConstante":False,"modelo":"sin_declarar","closure":None}

# Additive assumptions (30 October 2026): present in a state only once recorded,
# so earlier journals and documents replay byte-identically.
OPTIONAL={"soloLiquido":False,"referenciaFormacion":None}

def closure(value):
    keys(value,["packageId","model","policy"])
    keys(value["model"],["id","version"])
    if any(not isinstance(item,str) or not item.strip() for item in [value["packageId"],*value["model"].values()]):
        raise JournalError("A configured package identity and version are required.")
    policy=value["policy"]
    keys(policy,["cantidad","cambioInterno","evaluacion"],["tiposPermitidos"])
    if policy["cantidad"] not in ("sin_restriccion","monofasico") or policy["cambioInterno"] not in ("permitido","prohibido") or policy["evaluacion"]!="equilibrio_estable":
        raise JournalError("Unsupported phase policy.")
    if "tiposPermitidos" in policy and (not isinstance(policy["tiposPermitidos"],list) or not policy["tiposPermitidos"] or any(not isinstance(item,str) or item not in ("vapor","liquido","solido") for item in policy["tiposPermitidos"]) or len(set(policy["tiposPermitidos"]))!=len(policy["tiposPermitidos"])):
        raise JournalError("Invalid permitted phase types.")

def changes(value):
    keys(value,[],{**fundamental(),**OPTIONAL})
    if not value:raise JournalError("Thermodynamic operation changes are required.")
    for key,item in value.items():
        if key=="closure":
            if item is not None:closure(item)
        elif key=="modelo":
            if item not in ("sin_declarar","u_lineal"):raise JournalError("Unknown declared caloric relation.")
        elif key=="referenciaFormacion":
            if item not in (None,"gas","liquido"):raise JournalError("Unknown formation reference.")
        elif type(item) is not bool:raise JournalError("Thermodynamic assumptions must be booleans.")

def normalize(value):
    changes(value)
    state={**fundamental(),**copy.deepcopy(value)}
    bound=state["closure"]
    if bound is not None:
        if state["modelo"]!="sin_declarar" or state["densidadConstante"]:raise JournalError("A package closure conflicts with a manual caloric/density closure.")
        if state["monofasico"]!=(bound["policy"]["cantidad"]=="monofasico") or state["sinCambioFase"]!=(bound["policy"]["cambioInterno"]=="prohibido"):raise JournalError("The recorded phase policy differs from the thermodynamic assumptions.")
        if state.get("soloLiquido") and (bound["policy"]["cantidad"]!="monofasico" or bound["policy"].get("tiposPermitidos")!=["liquido"]):raise JournalError("A liquid-only phase set requires the single-phase policy restricted to liquid.")
    if state.get("soloLiquido") and state["modelo"]!="sin_declarar":raise JournalError("A liquid-only phase set belongs to an equilibrium package, not to a manual caloric law.")
    return state

def read_journal(value):
    read_operations(value,FORMAT,changes)
    for entry in value['volumes'].values():replay(entry,fundamental,normalize)
    return value

def expected_closure(model,volume):
    target=volume['termodinamica']
    if target['tipo']!='equilibrio':return None
    package=next((item for item in model['termodinamica']['paquetes'] if item['id']==target['paqueteId']),None)
    if package is None:raise JournalError("The selected thermodynamic package does not exist.")
    return {'packageId':package['id'],'model':copy.deepcopy(package['modelo']),'policy':copy.deepcopy(target['politica'])}

def validate_model_journal(model):
    journal=model.get('motores',{}).get('thermodynamicDerivation')
    if journal is None:return []
    read_journal(journal);volumes={item['id']:item for item in model['volumenes']};result=[]
    for owner,entry in journal['volumes'].items():
        volume=volumes.get(owner)
        if volume is None:raise JournalError(f"Unknown thermodynamic journal owner: {owner}.")
        actual=replay(entry,fundamental,normalize)[-1]
        flags=volume['supuestos']['energia'] or {}
        expected={key:flags.get(key,value) for key,value in fundamental().items() if key!='closure'}
        expected.update({key:flags[key] for key in OPTIONAL if key in flags})
        expected['closure']=expected_closure(model,volume)
        if actual!=expected:raise JournalError(f"Volume {owner}: thermodynamic operations do not produce the compiled closure and assumptions.")
        if expected['closure'] is None and actual['modelo']=='u_lineal' and volume['termodinamica'].get('supuesto')!='u_lineal':raise JournalError("The recorded caloric law differs from the declared state closure.")
        from core.modelo.relaciones import relaciones
        ids=[item['id'] for item in relaciones(model) if item['propietarioId']==f'volumen:{owner}' and item['familia'] in ('estado','equilibrio')]
        result.append(evidence(owner,entry,ids))
    return result

CHOICES={
 'one_phase':('Assume a single phase',{'monofasico':True}),
 'no_phase_change':('Keep the initial phase set',{'sinCambioFase':True}),
 'constant_density':('Declare constant mixture density',{'densidadConstante':True}),
 'linear_caloric':('Declare a linear specific internal-energy law',{'modelo':'u_lineal'}),
 'liquid_only':('Declare a liquid-only phase set: the vapour phase is not modelled',{'soloLiquido':True}),
 'liquid_formation_reference':('Anchor energies to the tabulated liquid formation data',{'referenciaFormacion':'liquido'}),
 'gas_formation_reference':('Anchor energies to the ideal-gas formation data',{'referenciaFormacion':'gas'}),
}

def edit_journal(journal,owner,action,configured=None):
    read_journal(journal)
    if not isinstance(owner,str) or not owner.strip():raise JournalError('A thermodynamic journal owner is required.')
    choices=copy.deepcopy(CHOICES)
    if configured is not None:
        closure(configured)
        choices['select_closure']=('Select the configured equilibrium package and declared phase policy',{'closure':copy.deepcopy(configured),'monofasico':configured['policy']['cantidad']=='monofasico','sinCambioFase':configured['policy']['cambioInterno']=='prohibido','densidadConstante':False,'modelo':'sin_declarar'})
    # Policy edits remain paired with their exact closure rather than stale flags.
    entry=journal.get('volumes',{}).get(owner) if isinstance(journal,dict) else None
    if entry:
        read_journal(journal);state=replay(entry,fundamental,normalize)[-1]
        if state['closure'] is not None:
            for kind,key,field,value in [('one_phase','monofasico','cantidad','monofasico'),('no_phase_change','sinCambioFase','cambioInterno','prohibido')]:
                updated=copy.deepcopy(state['closure']);updated['policy'][field]=value
                choices[kind]=(CHOICES[kind][0],{key:True,'closure':updated})
    return edit(journal,owner,action,FORMAT,changes,normalize,fundamental,choices)

RELATIONS={
 'monofasico':r'N_{\mathrm{present}}=1',
 'sinCambioFase':r'\mathcal P(t)=\mathcal P(0)',
 'densidadConstante':r'\rho=\rho_*>0,\quad V=m/\rho_*,\quad dV/dt=(dm/dt)/\rho_*',
 'modelo':r'u(T)=u_{\mathrm{ref}}+c_u(T-T_{\mathrm{ref}}),\quad c_u>0,\quad T_{\min}\leq T\leq T_{\max}',
 'soloLiquido':r'\mathcal P\subseteq\{\mathrm{liquid}\},\quad \text{no vapour phase is evaluated}',
 'referenciaFormacion':r'\bar h_i(T_0,P_0)=\Delta_f h_i^{\circ},\quad \bar s_i(T_0,P_0)=s_i^{\circ}\ \text{(declared formation reference)}',
}

def describe_volume(journal,owner,fixed):
    read_journal(journal)
    if type(fixed) is not bool or not isinstance(owner,str) or owner not in journal['volumes']:raise JournalError("A journal owner and mechanical boundary context are required.")
    entry=journal['volumes'][owner];states=replay(entry,fundamental,normalize)
    steps=[{'id':'fundamental','title':'Fundamental thermodynamic relation · simple compressible system','latex':r'dU=T\,dS-P\,dV+\sum_i\mu_i\,dn_i'},
           {'id':'legendre','title':'Legendre transformation · enthalpy and Gibbs energy','latex':r'H=U+PV,\quad G=U+PV-TS,\quad dG=-S\,dT+V\,dP+\sum_i\mu_i\,dn_i'},
           {'id':'extensive-phase','title':'Homogeneous simple-compressible phase · Euler relation and Gibbs–Duhem identity','latex':r'G^k=\sum_i n_i^k\mu_i^k,\quad \sum_i n_i^k\,d\mu_i^k=-S^k\,dT+V^k\,dP'}]
    for operation,previous,state in zip(entry['operations'],states,states[1:]):
        for key,relation in RELATIONS.items():
            if state.get(key)!=previous.get(key):
                steps.append({'id':operation['id']+'.'+key,'title':operation['title'],'latex':relation if state.get(key) not in (False,'sin_declarar',None) else r'\text{Previous restriction removed}'})
        if state['closure']!=previous['closure']:
            selected=state['closure']
            if selected is None:continue
            steps.extend([
                {'id':operation['id']+'.composition','title':'Phase amounts and normalized mole fractions','latex':r'n_k=\sum_i n_i^k,\quad x_i^k=n_i^k/n_k\ (n_k>0),\quad \sum_i x_i^k=1,\quad \beta_k=n_k/\sum_l n_l'},
                {'id':operation['id']+'.partition','title':'Component partition and property closure','latex':r'n_i=\sum_k n_k x_i^k,\quad U=\sum_k n_k u_k,\quad H=\sum_k n_k h_k,\quad V=\sum_k n_k v_k'},
                {'id':operation['id']+'.equilibrium','title':'Equilibrium of present phases · candidate-phase stability','latex':r'T^k=T,\quad P^k=P,\quad\mu_i^k=\mu_i^l,\quad\beta_k\geq0,\quad tm_k\geq0,\quad\beta_k tm_k=0'},
                {'id':operation['id']+'.package','title':operation['title']+' · '+selected['model']['id']+' @ '+selected['model']['version'],'latex':r'\mu_i=\left(\frac{\partial G}{\partial n_i}\right)_{T,P,n_{j\ne i}},\quad S=-\left(\frac{\partial G}{\partial T}\right)_{P,\mathbf n},\quad H=G+TS'},
            ])
            from .descripcion import _modelo_estado
            family=_modelo_estado(selected['model']['id'])
            liquid=family.get('modeloLiquido') or ''
            if liquid.startswith('unifac'):
                steps.append({'id':operation['id']+'.unifac','title':'UNIFAC constitutive choice · group contribution','latex':r'\ln\gamma_i=\ln\gamma_i^C+\ln\gamma_i^R,\quad\ln\gamma_i^R=\sum_k\nu_k^{(i)}(\ln\Gamma_k-\ln\Gamma_k^{(i)})'})
            from .capa import CUBICO, EOS_PAQUETES
            if selected['model']['id'] in EOS_PAQUETES:
                peng_robinson=selected['model']['id']==CUBICO
                steps.extend([
                    {'id':operation['id']+'.residual-helmholtz','title':'Residual Helmholtz energy · one function for vapour and liquid','latex':r'F=\frac{A^r(T,V,\mathbf n)}{RT},\quad P=-RT\left(\frac{\partial F}{\partial V}\right)_{T,\mathbf n}+\frac{nRT}{V},\quad Z=\frac{PV}{nRT}'},
                    {'id':operation['id']+'.cubic','title':'Peng–Robinson equation · van der Waals one-fluid mixing' if peng_robinson else 'Soave–Redlich–Kwong equation · UNIFAC-PSRK excess Gibbs mixing rule','latex':
                        r'P=\frac{nRT}{V-B}-\frac{D}{V^2+2BV-B^2},\quad B=\sum_i n_ib_i,\quad D=\sum_i\sum_j n_in_j(1-k_{ij})\sqrt{a_ia_j}' if peng_robinson else
                        r'P=\frac{nRT}{V-B}-\frac{nRT\,\alpha B}{V(V+B)},\quad B=\sum_i n_ib_i,\quad \alpha=\sum_i x_i\alpha_i+\frac{1}{A_1}\left(\frac{g^E}{RT}+\sum_i x_i\ln\frac{b}{b_i}\right)'},
                    {'id':operation['id']+'.pure-attraction','title':'Attraction and co-volume of each component · '+('Robinson–Peng temperature function' if peng_robinson else 'Mathias–Copeman temperature function'),'latex':
                        r'a_i(T)=\Omega_a\frac{R^2T_{c,i}^2}{P_{c,i}}\left[1+m_i\left(1-\sqrt{T/T_{c,i}}\right)\right]^2,\quad b_i=\Omega_b\frac{RT_{c,i}}{P_{c,i}},\quad m_i=\begin{cases}0.37464+1.54226\omega_i-0.26992\omega_i^2&\omega_i\le 0.491\\0.379642+1.48503\omega_i-0.164423\omega_i^2+0.016666\omega_i^3&\omega_i>0.491\end{cases}' if peng_robinson else
                        r'a_i(T)=\Omega_a\frac{R^2T_{c,i}^2}{P_{c,i}}s_i^2,\quad b_i=\Omega_b\frac{RT_{c,i}}{P_{c,i}},\quad \alpha_i=\frac{a_i}{b_iRT},\quad t_i=1-\sqrt{T/T_{c,i}},\quad s_i=\begin{cases}1+c_{1,i}t_i+c_{2,i}t_i^2+c_{3,i}t_i^3&T<T_{c,i}\\1+c_{1,i}t_i&T\ge T_{c,i}\end{cases}'},
                    {'id':operation['id']+('.binary-interaction' if peng_robinson else '.excess-gibbs'),'title':'Binary interaction parameters · all zero in this package' if peng_robinson else 'Zero-pressure excess Gibbs energy · UNIFAC with the PSRK group parameters','latex':
                        r'k_{ij}=0\quad\text{for every pair }(i,j)' if peng_robinson else
                        r'\frac{g^E}{RT}=\sum_i x_i\ln\gamma_i,\quad\ln\gamma_i=\ln\frac{\phi_i}{x_i}+5q_i\ln\frac{\theta_i}{\phi_i}+l_i-\frac{\phi_i}{x_i}\sum_jx_jl_j+\sum_k\nu_k^{(i)}\left(\ln\Gamma_k-\ln\Gamma_k^{(i)}\right),\quad l_i=5(r_i-q_i)-(r_i-1),\quad\phi_i=\frac{x_ir_i}{\sum_jx_jr_j},\quad\theta_i=\frac{x_iq_i}{\sum_jx_jq_j},\quad\ln\Gamma_k=Q_k\left[1-\ln\sum_m\Theta_m\Psi_{mk}-\sum_m\frac{\Theta_m\Psi_{km}}{\sum_n\Theta_n\Psi_{nm}}\right],\quad\Psi_{mn}=\exp\left(-\frac{A_{mn}+B_{mn}T+C_{mn}T^2}{T}\right),\quad A_1=-\ln\frac{2.1}{1.1}'},
                    {'id':operation['id']+'.fugacity','title':'Fugacity of each component from the same function','latex':r'\ln\varphi_i=\left(\frac{\partial F}{\partial n_i}\right)_{T,V,n_{j\ne i}}-\ln Z,\quad f_i^k=x_i^k\varphi_i^kP,\quad f_i^V=f_i^L'},
                    {'id':operation['id']+'.caloric','title':'Caloric properties from the same function','latex':r'H=\sum_i n_ih_i^{\mathrm{ig}}(T)-RT^2\left(\frac{\partial F}{\partial T}\right)_{V,\mathbf n}+PV-nRT,\quad U=H-PV'},
                ])
            if family['familia'] in ('ideal','actividad'):
                steps.extend([
                    {'id':operation['id']+'.activity-potential','title':'Liquid excess Gibbs energy and activity coefficients','latex':r'g^E=RT\sum_i x_i\ln\gamma_i,\quad RT\ln\gamma_i=\left(\frac{\partial (n g^E)}{\partial n_i}\right)_{T,P,n_{j\ne i}}'},
                    {'id':operation['id']+'.caloric','title':'Caloric and volume properties from the same excess potential','latex':r's^E=-\left(\frac{\partial g^E}{\partial T}\right)_{P,\mathbf x},\quad h^E=g^E+Ts^E,\quad v^E=\left(\frac{\partial g^E}{\partial P}\right)_{T,\mathbf x}=0,\quad u=h-Pv'},
                    {'id':operation['id']+'.fugacity','title':'Published mixture model · ideal vapor and liquid Poynting correction','latex':r'y_iP=x_i\gamma_i P_i^{\mathrm{sat}}\exp\!\left[\frac{v_i^L(P-P_i^{\mathrm{sat}})}{RT}\right]'},
                ])
            if family['familia']=='dissolved_gas':
                steps.extend([
                    {'id':operation['id']+'.solvent','title':'Solvent · Raoult reference with the Poynting correction, ideal vapour','latex':r'y_sP=x_sP_s^{\mathrm{sat}}\exp\!\left[\frac{v_s^L(P-P_s^{\mathrm{sat}})}{RT}\right]'},
                    {'id':operation['id']+'.henry','title':'Permanent gases dissolved in the solvent · Henry reference at infinite dilution','latex':r'\mu_i^L=g_i^{\mathrm{ig}}(T,P_0)+RT\ln\frac{k_{H,i}(T)}{P_0}+v_i^{\infty}\left(P-P_s^{\mathrm{sat}}\right)+RT\ln x_i,\quad y_iP=x_i\,k_{H,i}(T)\exp\!\left[\frac{v_i^{\infty}(P-P_s^{\mathrm{sat}})}{RT}\right]'},
                    {'id':operation['id']+'.henry-constant','title':'Henry constant · IAPWS G7-04 correlation on the saturation boundary of water','latex':r'\ln\frac{k_{H,i}}{P_s^{\mathrm{sat}}}=\frac{A_i}{T_R}+\frac{B_i\tau^{0.355}}{T_R}+C_iT_R^{-0.41}e^{\tau},\quad T_R=T/T_c,\quad \tau=1-T_R'},
                    {'id':operation['id']+'.dilute','title':'Domain of the linear Henry law','latex':r'\sum_{i\ne s}x_i\le 10^{-3}'},
                    {'id':operation['id']+'.caloric','title':'Caloric properties from the same potential · heat of solution included','latex':r'\bar h_i^L-h_i^{\mathrm{ig}}=-RT^2\frac{d\ln k_{H,i}}{dT}+v_i^{\infty}\left(P-P_s^{\mathrm{sat}}+T\frac{dP_s^{\mathrm{sat}}}{dT}\right),\quad u=h-Pv'},
                ])
            if family['familia']=='iapws95':
                steps.append({'id':operation['id']+'.helmholtz','title':'IAPWS-95 Helmholtz potential','latex':r'P=\rho^2(\partial a/\partial\rho)_T,\quad s=-(\partial a/\partial T)_\rho,\quad u=a+Ts'})
    state=states[-1]
    if state['closure'] is not None:
        final=r'(\mathbf n,U,V)\longmapsto(T,P,\{n_k,\mathbf x^k\})' if fixed else r'(\mathbf n,H,P)\longmapsto(T,V,\{n_k,\mathbf x^k\})'
    elif state['modelo']=='u_lineal':final=r'U=m\,u(T),\quad T=T_{\mathrm{ref}}+\frac{U/m-u_{\mathrm{ref}}}{c_u},\quad m>0'
    else:final=r'\text{No evaluated state closure selected}'
    steps.append({'id':'current-closure','title':'Current thermodynamic closure','latex':final})
    return {'format':'rage.thermodynamic-development','version':1,'volumeId':owner,'origin':entry['origin'],'formulation':state,'steps':steps,'notes':[
        'Package selection is an explicit constitutive choice. Its empirical parameters cannot be derived from conservation laws.',
        'The package identity/version and phase policy are replayed against the actual common model. Parameter data and domains retain their existing provenance.',
        'The first law integrates conserved quantities; the thermodynamic closure determines temperature, pressure and phase distribution at each evaluation.',
        'A phase restriction is a validity condition, not permission to remove a thermodynamically stable phase silently.',
        'The journal verifies recorded choices, not experimental accuracy, universal stability or applicability outside the package domain.'
    ]}
