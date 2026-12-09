"""One shared-row complex regression front for G/D/carrier columns.

D means DVR-principle hinge candidate, never original-paper DVR equivalence.
"""
from dataclasses import dataclass,field
import numpy as np
from carrier import Band,FilterBank,analyze,fir,response
from data_contract import IQRecord
from dpd_common import validate_iq
from dvr_basis import DVRConfig,HingeDesign,contract,group_contract,transform,PROVENANCE
from model_a import ModelConfig,frozen_array,_raw_basis,solve_joint


@dataclass(frozen=True)
class FrontConfig:
    gmp: ModelConfig=field(default_factory=lambda:ModelConfig(gmp_memory=2,gmp_powers=(0,2),cross_lags=(),
        hidden_nodes=(),feature_taps=1,output_taps=1))
    dvr: DVRConfig=field(default_factory=DVRConfig)
    bank: FilterBank=field(default_factory=lambda:FilterBank(sample_rate_hz=1e6,
        bands=(Band('negative',-180e3),Band('positive',180e3))))
    ridge: float=1e-6

    def __post_init__(self):
        if not isinstance(self.gmp,ModelConfig) or self.gmp.hidden_nodes or not isinstance(self.dvr,DVRConfig) or not isinstance(self.bank,FilterBank):
            raise ValueError('Explicit GMP-only/DVR candidate/filter bank configs required')
        if not np.isfinite(self.ridge) or self.ridge<0:raise ValueError('Invalid front ridge')


def _gmp_matrix(iq,rows,config):
    validate_iq(iq)
    try:return _raw_basis(iq,rows,config,np.ones(config.feature_taps),(),())
    except FloatingPointError as exc:raise ValueError('Nonfinite reused GMP basis') from exc


def carrier_design(target,config):
    channels=analyze(target,config.bank);columns=[];labels=[];all_rows=[]
    for c,band in zip(channels,config.bank.bands):
        g=config.gmp.memory_guard;D=config.bank.radius
        local=np.arange(g,len(c.record.iq))
        if len(local)<config.bank.taps:raise ValueError('Insufficient model + analysis + synthesis context')
        matrix,terms=_gmp_matrix(c.record.iq,local,config.gmp)
        rows=c.sample_indices[local[D:len(local)-D]]
        oscillator=np.exp(2j*np.pi*band.center_hz/config.bank.sample_rate_hz*(rows-config.bank.phase_origin_sample))
        for j,term in enumerate(terms):
            columns.append(np.convolve(matrix[:,j],fir(config.bank),mode='valid')*oscillator)
            labels.append(('carrier_gmp_synthesized',band.band_id,*term))
        all_rows.append(rows)
    if any(not np.array_equal(all_rows[0],r) for r in all_rows[1:]):raise ValueError('Carrier row alignment mismatch')
    return HingeDesign(frozen_array(np.column_stack(columns)),frozen_array(all_rows[0]),tuple(labels),
        target.record_id,contract(target),group_contract(target),dict(provenance='full-rate FIR-synthesized complex regression columns',
            filter_response=response(config.bank),analysis_delay=config.bank.radius,synthesis_delay=config.bank.radius,
            gmp_memory=config.gmp.memory_guard,raw_support=[target.valid_start,target.valid_stop],padding=False))


def design_blocks(target,config,dvr):
    if not isinstance(target,IQRecord) or target.role!='target':raise ValueError('Target record required')
    validate_iq(target.iq)
    rows=np.arange(target.valid_start+config.gmp.memory_guard,target.valid_stop)
    if not len(rows):raise ValueError('Insufficient GMP context')
    matrix,labels=_gmp_matrix(target.iq,rows,config.gmp)
    g=HingeDesign(frozen_array(matrix),frozen_array(rows),labels,target.record_id,contract(target),group_contract(target),
        dict(memory_guard=config.gmp.memory_guard))
    return dict(g=g,d=transform(target,dvr),c=carrier_design(target,config))


def combine(blocks,*,teacher=None,sample_mask=None):
    blocks=tuple(blocks)
    if not blocks:raise ValueError('Nonempty complex block tuple required')
    first=blocks[0]
    for b in blocks:
        if b.target_id!=first.target_id or b.input_contract!=first.input_contract or b.group_contract!=first.group_contract:
            raise ValueError('Block target ID/context mismatch')
        if len(b.sample_indices)!=len(b.matrix) or not len(b.sample_indices) or not np.all(np.diff(b.sample_indices)>0):
            raise ValueError('Block original indices invalid')
    rows=first.sample_indices
    for b in blocks[1:]:rows=np.intersect1d(rows,b.sample_indices)
    if teacher is not None:
        if (not isinstance(teacher,IQRecord) or teacher.role!='drive' or teacher.record_id==first.target_id
                or group_contract(teacher)!=first.group_contract):
            raise ValueError('Corresponding drive teacher context required')
        validate_iq(teacher.iq)
        rows=rows[(rows>=teacher.valid_start)&(rows<teacher.valid_stop)]
    if sample_mask is not None:
        mask=np.asarray(sample_mask)
        if mask.ndim!=1 or not np.issubdtype(mask.dtype,np.integer) or not len(mask) or not np.all(np.diff(mask)>0) or not np.all(np.isin(mask,rows)):
            raise ValueError('Requested subset is not inside the real common/teacher mask')
        rows=mask
    if not len(rows):raise ValueError('Empty block/teacher common valid intersection')
    matrices=[b.matrix[np.searchsorted(b.sample_indices,rows)] for b in blocks]
    return HingeDesign(frozen_array(np.column_stack(matrices)),frozen_array(rows),tuple(label for b in blocks for label in b.labels),
        first.target_id,first.input_contract,first.group_contract,
        dict(block_rows=[len(b.sample_indices) for b in blocks],retained_rows=rows.tolist(),teacher_intersection=teacher is not None))


KINDS=('g','d','i','g_then_d','d_then_g','vi')


def shared_design(target,config,dvr,kind,teacher=None):
    if kind not in KINDS:raise ValueError('Unsupported front kind')
    blocks=design_blocks(target,config,dvr)
    # All comparisons share the REAL carrier + G + D support, even G/D-only.
    common=combine((blocks['g'],blocks['d'],blocks['c']),teacher=teacher).sample_indices
    selected={'g':('g',),'d':('d',),'i':('g','d'),'g_then_d':('g','d'),'d_then_g':('d','g'),'vi':('g','d','c')}[kind]
    return combine(tuple(blocks[k] for k in selected),teacher=teacher,sample_mask=common),blocks


@dataclass(frozen=True)
class FrontState:
    kind: str
    config: FrontConfig
    dvr: object
    coefficients: np.ndarray
    column_rms: np.ndarray
    labels: tuple
    input_contract: tuple
    output_units: str
    output_reference_plane: str
    training_ids: tuple
    audit: dict


def solve_front(pairs,config,dvr,*,kind):
    pairs=tuple(sorted(pairs,key=lambda p:p.target.record_id))
    if not pairs:raise ValueError('Nonempty train-front pairs required')
    designs=[shared_design(p.target,config,dvr,kind,p.reference_drive)[0] for p in pairs]
    if any(d.labels!=designs[0].labels for d in designs):raise ValueError('Inconsistent basis label order')
    a=np.vstack([d.matrix for d in designs]);teacher=np.concatenate([p.reference_drive.iq[d.sample_indices] for p,d in zip(pairs,designs)])
    stages=[]
    if kind in ('g_then_d','d_then_g'):
        first_name='g' if kind=='g_then_d' else 'd'
        size=len(design_blocks(pairs[0].target,config,dvr)[first_name].labels)
        c1,s1,_,diag1=solve_joint(a[:,:size],teacher,ridge=config.ridge)
        # Exactly one residual stage; NEVER jointly refit the first stage.
        second=a[:,size:]
        raw_scales=np.sqrt(np.mean(abs(second)**2,axis=0));safe=np.where(raw_scales>0,raw_scales,1)
        keep=[];shared=[]
        for j in range(second.shape[1]):
            z=second[:,j]/safe[j]
            for k in diag1['active_columns']:
                first=a[:,k]/s1[k]
                ratio=np.vdot(first,z)/len(a)
                if np.linalg.norm(z-ratio*first)/np.sqrt(len(a))<=1e-12:
                    shared.append(j);break
            else:keep.append(j)
        c2=np.zeros(second.shape[1],complex)
        if keep:
            fitted,s2,_,diag2=solve_joint(second[:,keep],teacher-a[:,:size]@c1,ridge=config.ridge)
            c2[keep]=fitted;safe[keep]=s2
        else:diag2=dict(empty_owned_second_block=True)
        diag2['cross_block_proportional_excluded']=shared
        coeff=np.r_[c1,c2];scales=np.r_[s1,safe];stages=[diag1,diag2]
    else:
        coeff,scales,_,diag=solve_joint(a,teacher,ridge=config.ridge);stages=[diag]
    audit=dict(provenance=PROVENANCE,kind=kind,single_pass=kind in ('g_then_d','d_then_g'),stages=stages,
        fit_partition='train_front',training_rows={p.target.record_id:d.sample_indices.tolist() for p,d in zip(pairs,designs)},
        labels=[list(v) for v in designs[0].labels],linear_ownership='first retained column; G before D before carrier for joint',
        penalty='lambda*||scaled_coeff||^2 = lambda*||diag(train_column_rms)*raw_coeff||^2; all retained columns penalized')
    return FrontState(kind,config,dvr,frozen_array(coeff),frozen_array(scales),designs[0].labels,contract(pairs[0].target),
        pairs[0].reference_drive.units,pairs[0].reference_drive.reference_plane,
        tuple(r.record_id for p in pairs for r in (p.target,p.reference_drive)),audit)


@dataclass(frozen=True)
class FrontPrediction:
    iq: np.ndarray
    sample_indices: np.ndarray
    target_id: str
    audit: dict


def predict_front(target,state):
    if contract(target)!=state.input_contract:raise ValueError('Frozen front input contract mismatch')
    design,_=shared_design(target,state.config,state.dvr,state.kind)
    if design.labels!=state.labels:raise ValueError('Frozen front column order mismatch')
    try:
        with np.errstate(over='raise',invalid='raise',divide='raise'):iq=validate_iq(design.matrix@state.coefficients)
    except FloatingPointError as exc:raise ValueError('Nonfinite front inference') from exc
    return FrontPrediction(frozen_array(iq),design.sample_indices,target.record_id,design.audit)
