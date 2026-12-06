"""Opt-in isolated fixed-SPD constrained descent, with no physical evaluator."""
from dataclasses import dataclass, asdict
from pathlib import Path
import hashlib
import json
import numpy as np

MODULE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
CHART_PATH = Path(__file__).with_name('terminal_leaf_chart.py')
CHART_SHA256 = '7899a8329eec425298118168623daf6b1fbc82e8df2e6f1fedd8283cde92442f'
if hashlib.sha256(CHART_PATH.read_bytes()).hexdigest() != CHART_SHA256:
    raise RuntimeError('Reviewed chart source mismatch')
from . import terminal_leaf_chart as chart_module
if Path(chart_module.__file__).resolve() != CHART_PATH.resolve():
    raise RuntimeError('Loaded chart is not the reviewed package source')
Chart, Units = chart_module.TerminalLeafChart, chart_module.Units
_array, _immutable = chart_module._array, chart_module._immutable


class OptimizerError(ValueError):
    pass


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _pack(a):
    a = np.asarray(a, dtype='<f8')
    return {'shape':list(a.shape), 'hex':a.tobytes().hex()}


def _unpack(v, shape):
    if not isinstance(v,dict) or set(v) != {'shape','hex'} or v['shape'] != list(shape):
        raise OptimizerError('Invalid checkpoint array')
    if not isinstance(v['hex'],str) or len(v['hex']) != int(np.prod(shape))*16:
        raise OptimizerError('Invalid checkpoint array size')
    return _immutable(_array(np.frombuffer(bytes.fromhex(v['hex']),dtype='<f8').reshape(shape),shape))


def _scalar(v):
    a=_array(v,())
    return float(a)


@dataclass(frozen=True)
class Config:
    max_evaluations: int = 100
    max_accepted: int = 80
    max_backtracks: int = 60
    force_tolerance: float = 1e-6
    max_atom_step: float = 0.1
    alpha_initial: float = 1.0
    alpha_min: float = 1e-14
    shrink: float = .5
    armijo_c1: float = 1e-4

    def __post_init__(self):
        for name in ('max_evaluations','max_accepted','max_backtracks'):
            x=getattr(self,name)
            if type(x) is not int or not 0 <= x <= 1000000 or (name=='max_backtracks' and x==0):
                raise OptimizerError('Invalid bounded integer control')
        for name in ('force_tolerance','max_atom_step','alpha_initial','alpha_min','shrink','armijo_c1'):
            x=getattr(self,name)
            if isinstance(x,(bool,np.bool_)) or not isinstance(x,(int,float,np.integer,np.floating)) or not np.isfinite(x) or x<=0:
                raise OptimizerError('Invalid finite positive control')
            object.__setattr__(self,name,float(x))
        if not 0<self.shrink<1 or not 0<self.armijo_c1<1 or self.alpha_min>self.alpha_initial:
            raise OptimizerError('Invalid line-search controls')


@dataclass(frozen=True)
class State:
    z: np.ndarray
    x: np.ndarray
    energy: float
    raw_force: np.ndarray
    tangent_force: np.ndarray
    gradient: np.ndarray


class ConstrainedDescent:
    METHOD='isolated-fixed-spd-armijo/1'

    def __init__(self, chart, objective, *, objective_identity, config=None, M=None):
        if not isinstance(chart,Chart) or not callable(objective):
            raise OptimizerError('Reviewed chart and objective callable required')
        if not isinstance(objective_identity,str) or not objective_identity.strip():
            raise OptimizerError('Explicit full-objective identity required')
        self.chart=chart; self.objective=objective; self.objective_identity=objective_identity
        self.config=Config() if config is None else config
        if not isinstance(self.config,Config): raise OptimizerError('Config required')
        b=np.eye(chart.dimension) if M is None else _array(M,(chart.dimension,chart.dimension)).copy()
        # Exact symmetry: do not silently symmetrize user preconditioners.
        if not np.array_equal(b,b.T): raise OptimizerError('M must be exactly symmetric')
        try: np.linalg.cholesky(b)
        except np.linalg.LinAlgError as ex: raise OptimizerError('M must be positive definite') from ex
        self.M=_immutable(b)
        self.source_sha256=MODULE_SHA256
        self.identity=_hash(self._identity_payload())
        self.state=None;self.calls=0;self.accepted=0;self.geometry_rejections=0
        self.failed_evaluations=0;self.energy_rejections=0;self.ledger=[]
        self.status='ready';self.pending=False;self.resume_validation='not_resumed'

    def _identity_payload(self):
        return dict(method=self.METHOD,source=self.source_sha256,chart_source=CHART_SHA256,
                    chart=self.chart.identity,objective=self.objective_identity,
                    config=asdict(self.config),M=_pack(self.M))

    def _check_identity(self):
        self.chart.assert_history_identity(self.chart.identity)
        if hashlib.sha256(Path(__file__).read_bytes()).hexdigest()!=MODULE_SHA256 or hashlib.sha256(CHART_PATH.read_bytes()).hexdigest()!=CHART_SHA256:
            raise OptimizerError('Loaded source no longer matches on-disk source')
        if _hash(self._identity_payload())!=self.identity:
            raise OptimizerError('Changed method/chart/config/preconditioner identity')
        if self.pending: raise OptimizerError('Unresolved objective call; automatic retry forbidden')

    def _state(self,z,x,energy,force):
        e=_scalar(energy);f=_array(force,(self.chart.n_atoms,3))
        g=self.chart.pullback(z,-f);t=self.chart.tangent_force(z,f)
        return State(_immutable(z),_immutable(x),e,_immutable(f),_immutable(t),_immutable(g))

    def _evaluate(self,z,x,kind,alpha=None,slope=None):
        if self.calls>=self.config.max_evaluations: raise OptimizerError('Budget reservation overflow')
        self.calls+=1;self.pending=True
        event=dict(call=self.calls,kind=kind,alpha=alpha,slope=slope,status='pending')
        self.ledger.append(event)
        try:
            # Callback cannot mutate coordinates; arrays returned by it are copied.
            result=self.objective(_immutable(x))
            if not isinstance(result,(tuple,list)) or len(result)!=2:
                raise OptimizerError('Objective must return full energy and raw force')
            state=self._state(z,x,*result)
        except Exception as ex:
            self.pending=False;self.failed_evaluations+=1
            event.update(status='failed',error_type=type(ex).__name__)
            return None
        self.pending=False;event.update(status='evaluated',energy=state.energy.hex())
        return state

    def _finish_status(self):
        if self.state is not None and np.max(np.linalg.norm(self.state.tangent_force,axis=1))<=self.config.force_tolerance:
            self.status='converged'
        elif self.accepted>=self.config.max_accepted and self.state is not None:
            self.status='accepted_limit'
        elif self.calls>=self.config.max_evaluations:
            self.status='evaluation_limit'

    def step(self):
        """Initialize or perform at most one accepted step; no hidden continuation."""
        self._check_identity()
        if self.status!='ready':return self.status
        if self.state is None:
            if self.calls>=self.config.max_evaluations:
                self.status='evaluation_limit';return self.status
            z=np.zeros(self.chart.dimension);x=self.chart.decode(z)
            self.state=self._evaluate(z,x,'initial')
            if self.state is None:self.status='initial_evaluation_failed';return self.status
            self.ledger[-1]['status']='initial';self._finish_status();return self.status
        self._finish_status()
        if self.status!='ready':return self.status
        s=self.state
        with np.errstate(over='ignore',invalid='ignore'):
            direction=-np.linalg.solve(self.M,s.gradient);slope=float(s.gradient@direction)
        if not np.isfinite(direction).all() or not np.isfinite(slope) or slope>=0:
            self.status='no_descent';return self.status
        alpha=float(self.config.alpha_initial)
        for _ in range(self.config.max_backtracks):
            if self.calls>=self.config.max_evaluations:
                self.status='evaluation_limit';return self.status
            if alpha<self.config.alpha_min:
                self.status='line_search_exhausted';return self.status
            with np.errstate(over='ignore',invalid='ignore'):
                z=s.z+alpha*direction
            try:
                x=self.chart.decode(z)
                displacement=np.linalg.norm(x-s.x,axis=1)
                if not np.isfinite(displacement).all() or np.max(displacement)>self.config.max_atom_step:
                    raise OptimizerError('Actual Cartesian step limit')
            except (chart_module.ChartError,OptimizerError):
                self.geometry_rejections+=1;alpha*=self.config.shrink;continue
            if x.tobytes()==s.x.tobytes():
                self.status='unresolvable_step';return self.status
            trial=self._evaluate(z,x,'trial',alpha,slope)
            if trial is not None:
                threshold=s.energy+self.config.armijo_c1*alpha*slope
                # Require an actual decrease too, avoiding rounded-to-equal acceptance.
                if np.isfinite(threshold) and trial.energy<=threshold and trial.energy<s.energy:
                    self.ledger[-1]['status']='accepted';self.state=trial;self.accepted+=1
                    self._finish_status();return self.status
                self.ledger[-1]['status']='energy_rejected';self.energy_rejections+=1
            alpha*=self.config.shrink
        self.status='line_search_exhausted';self._finish_status();return self.status

    def run(self):
        while self.status=='ready':self.step()
        return self.status

    def checkpoint(self):
        self._check_identity()
        s=self.state
        payload=dict(identity=self.identity,pending=False,status=self.status,calls=self.calls,resume_validation=self.resume_validation,
                     accepted=self.accepted,geometry_rejections=self.geometry_rejections,
                     failed_evaluations=self.failed_evaluations,energy_rejections=self.energy_rejections,
                     ledger=json.loads(json.dumps(self.ledger)),state=None if s is None else
                     dict(z=_pack(s.z),x=_pack(s.x),energy=s.energy.hex(),raw_force=_pack(s.raw_force),
                          tangent_force=_pack(s.tangent_force),gradient=_pack(s.gradient)))
        return dict(payload=payload,sha256=_hash(payload))

    @classmethod
    def restore(cls,checkpoint,chart,objective,*,objective_identity,config=None,M=None,resume_policy="verify"):
        if resume_policy not in ("verify","trusted_cache"):
            raise OptimizerError("Explicit supported resume policy required")
        obj=cls(chart,objective,objective_identity=objective_identity,config=config,M=M)
        try:
            if set(checkpoint)!={'payload','sha256'}:raise OptimizerError('Checkpoint schema mismatch')
            p=checkpoint['payload']
            if _hash(p)!=checkpoint['sha256'] or p['identity']!=obj.identity or p['pending'] is not False:
                raise OptimizerError('Checkpoint checksum/identity/pending mismatch')
            expected={'identity','pending','status','calls','resume_validation','accepted','geometry_rejections','failed_evaluations','energy_rejections','ledger','state'}
            if set(p)!=expected:raise OptimizerError('Checkpoint fields mismatch')
            for key in ('calls','accepted','geometry_rejections','failed_evaluations','energy_rejections'):
                if type(p[key]) is not int or p[key]<0:raise OptimizerError('Invalid counter')
            if p['calls']>obj.config.max_evaluations or p['accepted']>obj.config.max_accepted:
                raise OptimizerError('Checkpoint exceeds configured budget')
            ledger=p['ledger']
            if not isinstance(ledger,list) or len(ledger)!=p['calls']:
                raise OptimizerError('Ledger call count mismatch')
            for i,event in enumerate(ledger):
                if not isinstance(event,dict) or type(event.get('call')) is not int or event['call']!=i+1:
                    raise OptimizerError('Invalid exact ledger call index')
                kind=event.get('kind');status=event.get('status')
                combinations={'initial':{'initial','failed'},'trial':{'accepted','energy_rejected','failed'},'restart_verification':{'verified','verification_mismatch','failed'}}
                if kind not in combinations or status not in combinations[kind]:
                    raise OptimizerError('Unresolved or malformed ledger event')
                keys={'call','kind','alpha','slope','status','error_type' if status=='failed' else 'energy'}
                if set(event)!=keys:raise OptimizerError('Invalid ledger fields')
                if (i==0)!=(kind=='initial'):
                    raise OptimizerError('Initial evaluation must be first and unique')
                if kind=='trial':
                    if any(type(event[k]) is not float or not np.isfinite(event[k]) for k in ('alpha','slope')) or not 0<event['alpha']<=obj.config.alpha_initial or event['slope']>=0:
                        raise OptimizerError('Invalid trial alpha/slope')
                elif event['alpha'] is not None or event['slope'] is not None:
                    raise OptimizerError('Unexpected non-trial alpha/slope')
                if status=='failed':
                    if not isinstance(event['error_type'],str) or not event['error_type']:
                        raise OptimizerError('Invalid failure classification')
                elif not isinstance(event['energy'],str) or not np.isfinite(float.fromhex(event['energy'])) or float.fromhex(event['energy']).hex()!=event['energy']:
                    raise OptimizerError('Invalid exact ledger energy')
                if i>0 and ledger[0]['status']!='initial':
                    raise OptimizerError('Calls after failed initialization')
            for counter,status in [('accepted','accepted'),('failed_evaluations','failed'),('energy_rejections','energy_rejected')]:
                if p[counter]!=sum(e['status']==status for e in ledger):raise OptimizerError('Ledger counter mismatch')
            allowed={'ready','converged','accepted_limit','evaluation_limit','initial_evaluation_failed','no_descent','line_search_exhausted','unresolvable_step','verification_failed','verification_budget_exhausted'}
            if p['status'] not in allowed:raise OptimizerError('Invalid status')
            if p['resume_validation'] not in ('not_resumed','caller_trusted_unverified','fresh_objective_exact_match','verification_failed','verification_budget_exhausted'):
                raise OptimizerError('Invalid resume provenance')
            saved=p['state']
            if saved is not None:
                z=_unpack(saved['z'],(chart.dimension,));x=_unpack(saved['x'],(chart.n_atoms,3))
                raw=_unpack(saved['raw_force'],(chart.n_atoms,3));energy=float.fromhex(saved['energy'])
                state=obj._state(z,x,energy,raw)
                if _pack(chart.decode(z))!=saved['x'] or _pack(state.gradient)!=saved['gradient'] or _pack(state.tangent_force)!=saved['tangent_force']:
                    raise OptimizerError('Checkpoint state inconsistent with geometry')
                states=[e for e in ledger if e['status'] in ('initial','accepted')]
                if not states or states[-1]['energy']!=saved['energy']:
                    raise OptimizerError('Checkpoint energy inconsistent with ledger')
                obj.state=state
            elif any(e['status'] in ('initial','accepted') for e in ledger):
                raise OptimizerError('Missing accepted state')
            for key in ('status','calls','accepted','geometry_rejections','failed_evaluations','energy_rejections'):
                setattr(obj,key,p[key])
            obj.ledger=json.loads(json.dumps(ledger))
            previous=obj.status
            converged=obj.state is not None and np.max(np.linalg.norm(obj.state.tangent_force,axis=1))<=obj.config.force_tolerance
            if previous=='converged' and not converged:
                raise OptimizerError('False convergence state')
            if previous=='accepted_limit' and (obj.state is None or obj.accepted<obj.config.max_accepted):
                raise OptimizerError('False accepted-limit state')
            if previous in ('evaluation_limit','verification_budget_exhausted') and obj.calls<obj.config.max_evaluations:
                raise OptimizerError('False evaluation-limit state')
            if previous=='ready' and obj.state is not None and (converged or obj.accepted>=obj.config.max_accepted or obj.calls>=obj.config.max_evaluations):
                raise OptimizerError('Ready state already terminal')
            if previous=='verification_failed' and (not ledger or ledger[-1]['kind']!='restart_verification' or ledger[-1]['status'] not in ('failed','verification_mismatch')):
                raise OptimizerError('Missing failed-verification evidence')
            if previous=='initial_evaluation_failed' and (obj.state is not None or not ledger or ledger[0]['kind']!='initial' or ledger[0]['status']!='failed'):
                raise OptimizerError('Missing initial failure evidence')
            if previous in ('verification_failed','verification_budget_exhausted'):
                obj.resume_validation=p['resume_validation']
                return obj  # Terminal verification blocks never silently reopen.
            obj.resume_validation='caller_trusted_unverified' if resume_policy=='trusted_cache' else 'not_resumed'
            if resume_policy == "verify" and obj.state is not None:
                if obj.calls >= obj.config.max_evaluations:
                    obj.status='verification_budget_exhausted';obj.resume_validation='verification_budget_exhausted'
                    return obj
                old=obj.state
                checked=obj._evaluate(old.z,old.x,'restart_verification')
                if checked is None:
                    obj.status='verification_failed';obj.resume_validation='verification_failed'
                elif checked.energy.hex()!=old.energy.hex() or checked.raw_force.tobytes()!=old.raw_force.tobytes():
                    obj.ledger[-1]['status']='verification_mismatch';obj.status='verification_failed';obj.resume_validation='verification_failed'
                else:
                    obj.ledger[-1]['status']='verified';obj.resume_validation='fresh_objective_exact_match'
                    if previous not in ('verification_failed','verification_budget_exhausted'):
                        obj._finish_status()
            return obj
        except (KeyError,TypeError,ValueError,OverflowError) as ex:
            raise OptimizerError('Refused incompatible or malformed checkpoint') from ex
