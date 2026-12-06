"""Independent reviewer tests, deliberately separate from implementation files."""
from pathlib import Path
import numpy as np
import pytest
from betelgeuze_engine_v2.physics.terminal_leaf_chart import TerminalLeafChart as Chart, ChartError, Units
U=Units('nm','kJ/mol')

def make(**kwargs):
    return Chart([[0,0,0],[1,0,0]],[(0,1,1.)],units=U,**kwargs)

@pytest.mark.parametrize('entry',['reference','decode','jacobian','pullback','force','objective'])
def test_reject_complex_arrays(entry):
    c=make(); z=np.zeros(5)
    with pytest.raises(ChartError):
        if entry=='reference': Chart(np.array([[0,0,0],[1,2j,0]]),[(0,1,1.)],units=U)
        elif entry=='decode': c.decode(np.full(5,1j))
        elif entry=='jacobian': c.jacobian(np.full(5,1j))
        elif entry=='pullback': c.pullback(z,np.full((2,3),1j))
        elif entry=='force': c.tangent_force(z,np.full((2,3),1j))
        else: c.bind_initial_objective(c.reference.astype(complex)+1j)

@pytest.mark.parametrize('bad',[complex(1,1),np.complex128(1+1j)])
def test_complex_length_clean_rejection(bad):
    with pytest.raises(ChartError): Chart([[0,0,0],[1,0,0]],[(0,1,bad)],units=U)

@pytest.mark.parametrize('mode',['none','rms'])
@pytest.mark.parametrize('seed',[5,72,109])
def test_oblique_star_near_boundary(mode,seed):
    rng=np.random.default_rng(seed)
    n=rng.normal(size=(4,3));n/=np.linalg.norm(n,axis=1)[:,None]
    d=np.array([.1,.5,1.,2.])
    r=np.vstack(([.2,-.3,.1],n*d[:,None]+[.2,-.3,.1]))
    c=Chart(r,[(0,k+1,float(d[k])) for k in range(4)],units=U,whitening=mode)
    q=np.zeros(c.dimension); q[:3]=[.03,.02,-.01]
    for k in range(4): q[3+2*k:5+2*k]=[d[k]*np.sqrt(1/.07**2-1),0]
    z=np.linalg.solve(c.W,q); x,j,diag=c.evaluate_geometry(z)
    assert diag['min_cosine']==pytest.approx(.07)
    b=c.constraint_jacobian(z); p=c.tangent_projection(z)
    qq,_=np.linalg.qr(j,mode='reduced')
    np.testing.assert_allclose(b@j,0,atol=1e-13)
    np.testing.assert_allclose(p,qq@qq.T,atol=2e-13)
    h=1e-6
    fd=np.column_stack([(c.decode(z+h*e)-c.decode(z-h*e)).ravel()/(2*h) for e in np.eye(c.dimension)])
    np.testing.assert_allclose(j,fd,atol=1e-9,rtol=1e-6)

@pytest.mark.parametrize('mode',['none','rms'])
def test_no_constraint_many_atoms_and_aliasing(mode):
    r=np.arange(15.).reshape(5,3); c=Chart(r,[],units=U,whitening=mode)
    z=np.ones(15)*.03; x,j,_=c.evaluate_geometry(z)
    expected=r+(np.sqrt(5) if mode=='rms' else 1)*.03
    np.testing.assert_allclose(x,expected)
    x[:]=77; j[:]=77; r[:]=99
    np.testing.assert_allclose(c.decode(z),expected)
    np.testing.assert_array_equal(c.tangent_projection(z),np.eye(15))

@pytest.mark.parametrize('method',['pullback','tangent_force'])
@pytest.mark.parametrize('bad',[np.zeros(6),np.zeros((2,3,1)),np.full((2,3),np.nan),np.full((2,3),np.inf)])
def test_shape_nonfinite_force_rejection(method,bad):
    with pytest.raises(ChartError): getattr(make(),method)(np.zeros(5),bad)

@pytest.mark.parametrize('cs',[[(1,0,1),(0,2,1)],[(0,1,1),(2,1,1)],[(0,1,1),(1,0,1)],[(0,1,1),(1,2,1),(2,0,1)]])
def test_forbidden_topology(cs):
    with pytest.raises(ChartError): Chart([[0,0,0],[1,0,0],[0,1,0],[2,2,2]],cs,units=U)

@pytest.mark.parametrize('seed',[14,85,233])
def test_original_research_geometry_parity(seed):
    import importlib.util
    spec=importlib.util.spec_from_file_location('research_chart',Path(__file__).resolve().parents[1] / 'fixtures' / 'terminal_leaf_research_chart.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    rng=np.random.default_rng(seed)
    base=rng.normal(size=(48,3)); pairs=[(k%28,28+k) for k in range(20)]
    lengths=np.linspace(.09,.16,20)
    for (p,l),d in zip(pairs,lengths):
        n=rng.normal(size=3); n/=np.linalg.norm(n);base[l]=base[p]+d*n
    old=module.Chart(base,pairs,lengths)
    new=Chart(base,[(p,l,float(d)) for (p,l),d in zip(pairs,lengths)],units=U,whitening='rms')
    z=rng.normal(size=124)*.001
    xo,jo,dots=old.decode(z); xn,jn,_=new.evaluate_geometry(z)
    np.testing.assert_allclose(xn,xo,atol=2e-14,rtol=0)
    np.testing.assert_allclose(jn,jo,atol=3e-14,rtol=0)
    np.testing.assert_allclose(new.W,old.W,atol=2e-14,rtol=0)
