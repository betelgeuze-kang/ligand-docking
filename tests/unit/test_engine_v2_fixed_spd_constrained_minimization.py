import copy
from dataclasses import replace
import numpy as np
import pytest
from betelgeuze_engine_v2.physics.fixed_spd_constrained_minimization import Chart,Units,Config,ConstrainedDescent as Solver,OptimizerError,_hash

U=Units('nm','kJ/mol')

def chart(r=None,whitening='none'):
    return Chart([[0,0,0],[1,0,0]] if r is None else r,[(0,1,1.)],units=U,whitening=whitening)

class Quadratic:
    def __init__(self,target,k=1.):self.target=np.array(target,dtype=float);self.k=k;self.calls=0
    def __call__(self,x):
        self.calls+=1;delta=x-self.target
        return .5*self.k*np.sum(delta**2),-self.k*delta


def make(**kw):
    c=chart();o=Quadratic([[1,0,0],[2,0,0]])
    return Solver(c,o,objective_identity='quadratic-v1',**kw)

@pytest.mark.parametrize('whitening',['none','rms'])
def test_normal_force_stationarity(whitening):
    c=chart([[1,0,0],[2,0,0]],whitening)
    o=Quadratic([[0,0,0],[3,0,0]])
    s=Solver(c,o,objective_identity='normal',config=Config(force_tolerance=1e-12))
    assert s.run()=='converged';assert s.calls==1;assert s.accepted==0
    assert np.linalg.norm(s.state.raw_force)>1
    np.testing.assert_allclose(s.state.tangent_force,0,atol=1e-14)
    np.testing.assert_allclose(s.state.gradient,0,atol=1e-14)
    assert s.state.energy==1.

@pytest.mark.parametrize('whitening',['none','rms'])
def test_constrained_quadratic_converges(whitening):
    c=chart(whitening=whitening);o=Quadratic([[.2,.5,0],[1.2,.5,0]])
    s=Solver(c,o,objective_identity='q',config=Config(max_evaluations=400,max_accepted=300,max_atom_step=.2,force_tolerance=1e-7))
    assert s.run()=='converged'
    assert s.state.energy<1e-12
    assert o.calls==s.calls
    assert s.accepted==sum(e['status']=='accepted' for e in s.ledger)
    assert abs(np.linalg.norm(s.state.x[1]-s.state.x[0])-1)<1e-14


def test_actual_energy_armijo_rejection():
    s=make(config=Config(max_atom_step=10))
    s.step();s.step()
    # Shared parent translation has Hessian 2: alpha=1 overshoots to equal E.
    assert s.energy_rejections==1;assert s.calls==3
    assert s.accepted==1;assert s.status=='converged'
    assert s.ledger[1]['status']=='energy_rejected'
    assert s.ledger[2]['alpha']==.5

@pytest.mark.parametrize('failure',['exception','nan','complex','shape'])
def test_failed_evaluation_backtracks_and_counts(failure):
    base=Quadratic([[1,0,0],[2,0,0]])
    def objective(x):
        if np.max(x)>2.5:
            if failure=='exception':raise RuntimeError('synthetic failure')
            if failure=='nan':return np.nan,np.zeros_like(x)
            if failure=='complex':return 1+1j,np.zeros_like(x)
            return 1.,np.zeros(2)
        return base(x)
    s=Solver(chart(),objective,objective_identity='fails',config=Config(max_atom_step=10))
    assert s.run()=='converged';assert s.failed_evaluations==1;assert s.calls==3
    assert s.ledger[1]['status']=='failed'

@pytest.mark.parametrize('budget',[0,1,2])
def test_budget_exhaustion(budget):
    s=make(config=Config(max_evaluations=budget,max_atom_step=10))
    assert s.run()=='evaluation_limit';assert s.calls==budget
    assert s.objective.calls==budget
    assert s.accepted==0


def test_geometry_before_expensive_call():
    s=make(config=Config(max_atom_step=.1,max_accepted=1))
    s.step();x=s.state.x.copy();s.step()
    assert s.geometry_rejections>=4
    assert s.calls==2
    assert np.max(np.linalg.norm(s.state.x-x,axis=1))<=.1
    assert s.status=='accepted_limit'


def test_chart_domain_before_expensive_call():
    c=chart();o=Quadratic([[0,100,0],[1,-100,0]])
    s=Solver(c,o,objective_identity='domain',config=Config(max_atom_step=1000,max_backtracks=1))
    s.step();assert s.step()=='line_search_exhausted'
    assert s.geometry_rejections==1;assert s.calls==1


def test_inputs_and_outputs_immutable():
    c=chart();m=np.eye(c.dimension);target=np.array([[1.,0,0],[2,0,0]])
    f=np.ones((2,3))
    def objective(x):
        assert not x.flags.writeable
        with pytest.raises(ValueError):x[0,0]=1
        return 1.,f
    s=Solver(c,objective,objective_identity='immutable',M=m)
    m[:]=5;s.step();f[:]=8
    np.testing.assert_array_equal(s.M,np.eye(c.dimension))
    np.testing.assert_array_equal(s.state.raw_force,1)
    for a in (s.M,s.state.x,s.state.z,s.state.raw_force,s.state.gradient):
        with pytest.raises(ValueError):a.setflags(write=True)

@pytest.mark.parametrize('m',[np.zeros((5,5)),-np.eye(5),np.full((5,5),np.nan),np.ones((3,3)),np.eye(5).astype(complex),np.eye(5).astype(str)])
def test_invalid_spd_inputs(m):
    with pytest.raises(ValueError):make(M=m)


def test_asymmetric_spd_not_silently_symmetrized():
    m=np.eye(5);m[0,1]=1e-16
    with pytest.raises(OptimizerError):make(M=m)

@pytest.mark.parametrize('kw',[dict(max_evaluations=True),dict(max_accepted=-1),dict(max_backtracks=0),dict(shrink=1),dict(armijo_c1=0),dict(max_atom_step=np.inf),dict(force_tolerance='1'),dict(alpha_min=2),dict(force_tolerance=True)])
def test_invalid_config(kw):
    with pytest.raises(OptimizerError):Config(**kw)


def test_hessian_convention_solve():
    m=np.eye(5)*2
    s=make(M=m,config=Config(max_atom_step=10))
    s.step();s.step()
    assert s.calls==2;assert s.energy_rejections==0;assert s.status=='converged'
    assert s.ledger[-1]['alpha']==1


def test_checkpoint_trusted_cache_exact_replay():
    cfg=Config(max_atom_step=.07,max_evaluations=200,max_accepted=150)
    direct=make(config=cfg);direct.run()
    part=make(config=cfg);part.step();part.step();part.step()
    cp=part.checkpoint();o=Quadratic([[1,0,0],[2,0,0]])
    resumed=Solver.restore(cp,part.chart,o,objective_identity='quadratic-v1',config=cfg,resume_policy='trusted_cache')
    assert o.calls==0
    resumed.run()
    a=resumed.checkpoint()['payload'];b=direct.checkpoint()['payload']
    assert a.pop('resume_validation')=='caller_trusted_unverified'
    assert b.pop('resume_validation')=='not_resumed'
    assert a==b


def test_resume_default_fresh_verification_counted():
    s=make();s.step();cp=s.checkpoint();o=Quadratic([[1,0,0],[2,0,0]])
    r=Solver.restore(cp,s.chart,o,objective_identity='quadratic-v1')
    assert o.calls==1;assert r.calls==2;assert r.ledger[-1]['status']=='verified';assert r.resume_validation=='fresh_objective_exact_match'
    assert r.state.energy==s.state.energy


def test_resume_verification_budget_blocks():
    cfg=Config(max_evaluations=1);s=make(config=cfg);s.step();o=Quadratic([[1,0,0],[2,0,0]])
    r=Solver.restore(s.checkpoint(),s.chart,o,objective_identity='quadratic-v1',config=cfg)
    assert r.status=='verification_budget_exhausted';assert o.calls==0
    assert r.run()=='verification_budget_exhausted'


def test_resume_mismatching_evaluation_blocks():
    s=make();s.step();o=Quadratic([[2,0,0],[3,0,0]])
    r=Solver.restore(s.checkpoint(),s.chart,o,objective_identity='quadratic-v1')
    assert r.status=='verification_failed';assert r.calls==2
    assert r.ledger[-1]['status']=='verification_mismatch'

@pytest.mark.parametrize('change',['objective','M','config','chart','checksum','state','pending','counter'])
def test_checkpoint_mismatch_rejected(change):
    s=make();s.step();cp=s.checkpoint()
    kw=dict(objective_identity='quadratic-v1',resume_policy='trusted_cache');c=s.chart
    if change=='objective':kw['objective_identity']='other'
    elif change=='M':kw['M']=np.eye(5)*2
    elif change=='config':kw['config']=Config(force_tolerance=1e-4)
    elif change=='chart':c=chart([[.1,0,0],[1.1,0,0]])
    elif change=='checksum':cp['sha256']='wrong'
    elif change=='pending':cp['payload']['pending']=True;cp['sha256']=_hash(cp['payload'])
    elif change=='counter':cp['payload']['calls']=0;cp['sha256']=_hash(cp['payload'])
    else:
        cp['payload']['state']['x']['hex']='00'*48
        cp['sha256']=_hash(cp['payload'])
    with pytest.raises(OptimizerError):Solver.restore(cp,c,s.objective,**kw)


def test_pending_interruption_refuses_retry_checkpoint():
    class Stop(BaseException):pass
    def objective(x):raise Stop()
    s=Solver(chart(),objective,objective_identity='interrupted')
    with pytest.raises(Stop):s.step()
    assert s.calls==1;assert s.pending
    with pytest.raises(OptimizerError):s.step()
    with pytest.raises(OptimizerError):s.checkpoint()


def test_changed_preconditioner_refused():
    s=make();s.M=np.eye(5)*2
    with pytest.raises(OptimizerError):s.step()


def test_unit_consistent_trajectory():
    cfg=Config(max_atom_step=.1,max_accepted=6)
    nm=make(config=cfg,M=np.eye(5)*3)
    ca=Chart([[0,0,0],[10,0,0]],[(0,1,10.)],units=Units('angstrom','kcal/mol'))
    oa=Quadratic([[10,0,0],[20,0,0]],k=1/418.4)
    aa=Solver(ca,oa,objective_identity='converted',M=np.eye(5)*3/418.4,
              config=replace(cfg,max_atom_step=1.,force_tolerance=cfg.force_tolerance/41.84))
    nm.run();aa.run()
    assert nm.status==aa.status;assert nm.calls==aa.calls;assert nm.accepted==aa.accepted
    np.testing.assert_allclose(aa.state.x,10*nm.state.x,atol=1e-13)
    assert aa.state.energy==pytest.approx(nm.state.energy/4.184)
    np.testing.assert_allclose(aa.state.tangent_force,nm.state.tangent_force/41.84,atol=1e-14)


@pytest.mark.parametrize('mode',['exception','nan'])
def test_initial_failure_counted_terminal(mode):
    def f(x):
        if mode=='exception':raise RuntimeError('initial failed')
        return np.nan,np.zeros_like(x)
    s=Solver(chart(),f,objective_identity='bad')
    assert s.run()=='initial_evaluation_failed';assert s.calls==1;assert s.failed_evaluations==1
    assert s.state is None
    cp=s.checkpoint()
    r=Solver.restore(cp,s.chart,f,objective_identity='bad',resume_policy='trusted_cache')
    assert r.run()=='initial_evaluation_failed';assert r.calls==1


def test_resume_verification_exception_counted_terminal():
    s=make();s.step()
    def f(x):raise RuntimeError('verification failure')
    r=Solver.restore(s.checkpoint(),s.chart,f,objective_identity='quadratic-v1')
    assert r.status=='verification_failed';assert r.calls==2;assert r.failed_evaluations==1
    assert r.resume_validation=='verification_failed'


def test_rejected_call_last_backtrack_budget_priority():
    cfg=Config(max_evaluations=2,max_backtracks=1,max_atom_step=10)
    s=make(config=cfg);assert s.run()=='evaluation_limit';assert s.energy_rejections==1
    r=Solver.restore(s.checkpoint(),s.chart,s.objective,objective_identity='quadratic-v1',config=cfg,resume_policy='trusted_cache')
    assert r.status=='evaluation_limit'


def test_min_alpha_exhaustion_without_extra_call():
    cfg=Config(max_atom_step=1e-20,alpha_min=.75)
    s=make(config=cfg);assert s.run()=='line_search_exhausted'
    assert s.calls==1;assert s.geometry_rejections==1


def test_preconditioner_bad_shapes_objects_and_bool():
    for m in [np.eye(5,dtype=bool),np.eye(5,dtype=object)]:
        with pytest.raises(ValueError):make(M=m)


def test_config_numpy_float_normalization():
    s=make(config=Config(max_atom_step=np.float32(.1)))
    assert type(s.config.max_atom_step) is float
    s.step()
    assert s.calls==1


def test_checkpoint_return_detached():
    s=make();s.step();cp=s.checkpoint();cp['payload']['ledger'][0]['status']='failed'
    assert s.ledger[0]['status']=='initial'
    assert s.checkpoint()['payload']['ledger'][0]['status']=='initial'


def test_explicit_objective_identity_required():
    for identity in [None,'','   ',42]:
        with pytest.raises(OptimizerError):Solver(chart(),Quadratic([[0,0,0],[1,0,0]]),objective_identity=identity)


def test_checkpoint_pending_forgery_refused_even_with_checksum():
    s=make();s.step();cp=s.checkpoint();cp['payload']['ledger'][0]['status']='pending'
    cp['sha256']=_hash(cp['payload'])
    with pytest.raises(OptimizerError):Solver.restore(cp,s.chart,s.objective,objective_identity='quadratic-v1',resume_policy='trusted_cache')


@pytest.mark.parametrize('failure',['mismatch','exception','budget'])
def test_blocked_verification_checkpoint_stays_blocked(failure):
    c=chart();zero=lambda x:(0.,np.zeros_like(x))
    cfg=Config(max_evaluations=1 if failure=='budget' else 2)
    s=Solver(c,zero,objective_identity='zero',config=cfg);assert s.run()=='converged'
    def changed(x):
        if failure=='exception':raise RuntimeError('verification')
        return 1.,np.zeros_like(x)
    r=Solver.restore(s.checkpoint(),c,changed,objective_identity='zero',config=cfg)
    assert r.status.startswith('verification_')
    r2=Solver.restore(r.checkpoint(),c,zero,objective_identity='zero',config=cfg,resume_policy='trusted_cache')
    assert r2.status==r.status;assert r2.run()==r.status


def test_blocked_checkpoint_default_restore_does_not_retry():
    c=chart();zero=lambda x:(0.,np.zeros_like(x))
    s=Solver(c,zero,objective_identity='zero');s.run()
    r=Solver.restore(s.checkpoint(),c,lambda x:(1.,np.zeros_like(x)),objective_identity='zero')
    called=[]
    def forbidden(x):called.append(x);raise RuntimeError('must not retry')
    r2=Solver.restore(r.checkpoint(),c,forbidden,objective_identity='zero')
    assert r2.status=='verification_failed';assert not called
    assert r2.checkpoint()==r.checkpoint()


@pytest.mark.parametrize('key,value',[('call',True),('kind','made_up'),('alpha',True),('slope','garbage'),('status','accepted'),('energy','nan'),('extra',1)])
def test_malformed_ledger_provenance_rejected(key,value):
    s=make();s.step();cp=s.checkpoint();cp['payload']['ledger'][0][key]=value
    cp['sha256']=_hash(cp['payload'])
    with pytest.raises(OptimizerError):Solver.restore(cp,s.chart,s.objective,objective_identity='quadratic-v1',resume_policy='trusted_cache')


@pytest.mark.parametrize('key,value',[('alpha',True),('alpha',0.),('slope',True),('slope',1.),('kind','restart_verification')])
def test_malformed_trial_provenance_rejected(key,value):
    s=make(config=Config(max_atom_step=10));s.run();cp=s.checkpoint()
    cp['payload']['ledger'][1][key]=value;cp['sha256']=_hash(cp['payload'])
    with pytest.raises(OptimizerError):Solver.restore(cp,s.chart,s.objective,objective_identity='quadratic-v1',config=s.config,resume_policy='trusted_cache')
