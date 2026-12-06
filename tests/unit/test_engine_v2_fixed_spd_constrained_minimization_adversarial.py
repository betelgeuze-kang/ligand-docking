import copy
import numpy as np
import pytest
from betelgeuze_engine_v2.physics.fixed_spd_constrained_minimization import Chart,Units,Config,ConstrainedDescent as Solver,OptimizerError,_hash
U=Units('nm','kJ/mol')
def chart(whitening='none'):
    return Chart([[0,0,0],[.8,.6,0]],[(0,1,1.)],units=U,whitening=whitening)
def nonlinear(x):
    delta=x-np.array([[0,0,0],[3,0,0]])
    return float(.5*np.sum(delta**2)+.025*np.sum(delta**4)),-delta-.1*delta**3

@pytest.mark.parametrize('whitening',['none','rms'])
@pytest.mark.parametrize('scale',[1.,3.])
def test_nonlinear_fd_and_projected_convergence(whitening,scale):
    c=chart(whitening);z=np.linspace(-.02,.03,c.dimension);x=c.decode(z);e,f=nonlinear(x)
    h=1e-6
    fd=np.array([(nonlinear(c.decode(z+h*v))[0]-nonlinear(c.decode(z-h*v))[0])/(2*h) for v in np.eye(c.dimension)])
    np.testing.assert_allclose(c.pullback(z,-f),fd,atol=2e-9,rtol=1e-7)
    s=Solver(c,nonlinear,objective_identity='quartic-full-v1',M=np.eye(c.dimension)*scale,config=Config(max_evaluations=1500,max_accepted=1000,force_tolerance=1e-6,max_atom_step=.2))
    assert s.run()=='converged'
    assert np.max(np.linalg.norm(s.state.tangent_force,axis=1))<=1e-6
    assert np.max(np.linalg.norm(s.state.raw_force,axis=1))>1.
    np.testing.assert_allclose(s.state.x,[[1,0,0],[2,0,0]],atol=3e-6)
    assert s.state.energy==pytest.approx(1.05,abs=1e-10)
    assert s.calls==len(s.ledger)

@pytest.mark.parametrize('failure',['mismatch','exception','budget'])
def test_verification_terminal_checkpoint_roundtrip(failure):
    zero=lambda x:(0.,np.zeros_like(x))
    cfg=Config(max_evaluations=1 if failure=='budget' else 2)
    c=chart();s=Solver(c,zero,objective_identity='zero',config=cfg);s.run()
    def replacement(x):
        if failure=='exception': raise RuntimeError('synthetic')
        return 1.,np.zeros_like(x)
    r=Solver.restore(s.checkpoint(),c,replacement,objective_identity='zero',config=cfg)
    assert r.status==('verification_budget_exhausted' if failure=='budget' else 'verification_failed')
    restored=Solver.restore(r.checkpoint(),c,zero,objective_identity='zero',config=cfg,resume_policy='trusted_cache')
    assert restored.status==r.status
    assert restored.run()==r.status

@pytest.mark.parametrize('field',['energy','force'])
@pytest.mark.parametrize('bad',[True,1+1j,'1',np.nan,np.inf])
def test_invalid_callback_counts_without_state(field,bad):
    def objective(x):return (bad,np.zeros_like(x)) if field=='energy' else (1.,np.full(x.shape,bad))
    s=Solver(chart(),objective,objective_identity='bad')
    assert s.run()=='initial_evaluation_failed'; assert s.calls==1;assert s.failed_evaluations==1;assert s.state is None

@pytest.mark.parametrize('field',['calls','accepted','geometry_rejections','failed_evaluations','energy_rejections'])
def test_bool_checkpoint_counters_rejected(field):
    s=Solver(chart(),nonlinear,objective_identity='quartic');s.step();cp=s.checkpoint();cp['payload'][field]=True;cp['sha256']=_hash(cp['payload'])
    with pytest.raises(OptimizerError):Solver.restore(cp,s.chart,nonlinear,objective_identity='quartic',resume_policy='trusted_cache')

@pytest.mark.parametrize('field',['z','x','raw_force','gradient','tangent_force'])
def test_nonfinite_checkpoint_arrays_rejected(field):
    s=Solver(chart(),nonlinear,objective_identity='quartic');s.step();cp=s.checkpoint();a=cp['payload']['state'][field]
    a['hex']=np.full(tuple(a['shape']),np.nan,dtype='<f8').tobytes().hex();cp['sha256']=_hash(cp['payload'])
    with pytest.raises(OptimizerError):Solver.restore(cp,s.chart,nonlinear,objective_identity='quartic',resume_policy='trusted_cache')

@pytest.mark.parametrize('mode',['mutate','setflags'])
def test_objective_input_mutation_fails_counted(mode):
    def objective(x):
        if mode=='mutate':x[0,0]=9
        else:x.setflags(write=True)
        return nonlinear(x)
    s=Solver(chart(),objective,objective_identity='mutation');s.run()
    assert s.status=='initial_evaluation_failed';assert s.calls==1;assert s.failed_evaluations==1

def test_nontrivial_spd_direction_convention():
    c=chart();m=np.eye(c.dimension)*3;m[0,1]=m[1,0]=.3
    cfg=Config(alpha_initial=.01,max_atom_step=10,max_accepted=1)
    s=Solver(c,nonlinear,objective_identity='quartic',M=m,config=cfg);s.step();z=s.state.z.copy();g=s.state.gradient.copy();s.step()
    assert s.accepted==1;assert s.calls==2
    np.testing.assert_allclose(s.state.z,z-.01*np.linalg.solve(m,g),atol=1e-15)

@pytest.mark.parametrize('key,value',[('call',True),('call',1.),('kind','made_up'),('alpha',True),('slope','garbage')])
def test_malformed_ledger_rejected(key,value):
    s=Solver(chart(),nonlinear,objective_identity='quartic');s.step();cp=s.checkpoint()
    cp['payload']['ledger'][0][key]=value;cp['sha256']=_hash(cp['payload'])
    with pytest.raises(OptimizerError):Solver.restore(cp,s.chart,nonlinear,objective_identity='quartic',resume_policy='trusted_cache')

@pytest.mark.parametrize('comparison',['energy','force'])
def test_restart_exact_match_not_approximate(comparison):
    c=chart();s=Solver(c,nonlinear,objective_identity='quartic');s.step()
    def changed(x):
        e,f=nonlinear(x)
        if comparison=='energy':e=np.nextafter(e,np.inf)
        else:f=f.copy();f[0,0]=np.nextafter(f[0,0],np.inf)
        return e,f
    r=Solver.restore(s.checkpoint(),c,changed,objective_identity='quartic')
    assert r.status=='verification_failed';assert r.calls==s.calls+1
    assert r.ledger[-1]['status']=='verification_mismatch'

def test_cache_trust_labeled_unverified_without_calls():
    c=chart();s=Solver(c,nonlinear,objective_identity='quartic');s.step()
    def prohibited(x):raise AssertionError('trusted-cache restore must not invoke objective')
    r=Solver.restore(s.checkpoint(),c,prohibited,objective_identity='quartic',resume_policy='trusted_cache')
    assert r.resume_validation=='caller_trusted_unverified';assert r.calls==s.calls
