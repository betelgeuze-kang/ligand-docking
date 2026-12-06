import numpy as np
import pytest
from betelgeuze_engine_v2.physics.terminal_leaf_chart import TerminalLeafChart as Chart, ChartError, Units

U = Units('nm', 'kJ/mol')
R = np.array([[0.,0.,0.], [1.,0.,0.], [0.,2.,0.], [2.,3.,4.], [2.,3.,5.]])
CS = [(0, 1, 1.), (0, 2, 2.), (3, 4, 1.)]


def make(whitening='none', **kw):
    return Chart(R, CS, units=U, whitening=whitening, **kw)


@pytest.mark.parametrize('whitening', ['none', 'rms'])
@pytest.mark.parametrize('seed', [0, 17, 233])
def test_all_jacobian_and_pullback_coordinates(whitening, seed):
    c = make(whitening)
    rng = np.random.default_rng(seed)
    z = rng.normal(size=c.dimension) * .04
    j = c.jacobian(z)
    h = 2e-6
    fd = np.column_stack([(c.decode(z+h*e)-c.decode(z-h*e)).ravel()/(2*h)
                          for e in np.eye(c.dimension)])
    np.testing.assert_allclose(j, fd, atol=4e-10, rtol=1e-8)
    g = rng.normal(size=R.shape)
    fdg = np.array([np.sum(g*(c.decode(z+h*e)-c.decode(z-h*e)))/(2*h)
                    for e in np.eye(c.dimension)])
    np.testing.assert_allclose(c.pullback(z, g), fdg, atol=7e-10, rtol=1e-8)
    x = c.decode(z)
    for p,l,d in CS:
        assert abs(np.linalg.norm(x[l]-x[p])-d) < 1e-14
    assert c.evaluate_geometry(z)[2]['rank'] == c.dimension


@pytest.mark.parametrize('whitening', ['none', 'rms'])
@pytest.mark.parametrize('seed', [1, 40, 99])
def test_projection_independent_linear_algebra(whitening, seed):
    c = make(whitening); rng = np.random.default_rng(seed)
    z = rng.normal(size=c.dimension)*.07
    p = c.tangent_projection(z); j = c.jacobian(z); b = c.constraint_jacobian(z)
    q, _ = np.linalg.qr(j, mode='reduced')
    # Independent tangent-space QR versus normal-space Gram solve.
    np.testing.assert_allclose(p, q@q.T, atol=2e-14)
    np.testing.assert_allclose(p, p.T, atol=2e-14)
    np.testing.assert_allclose(p@p, p, atol=2e-14)
    np.testing.assert_allclose(b@p, 0, atol=2e-14)
    np.testing.assert_allclose(b@j, 0, atol=2e-14)
    f = rng.normal(size=R.shape)
    independent = f.ravel()-b.T@np.linalg.lstsq(b.T, f.ravel(), rcond=None)[0]
    np.testing.assert_allclose(c.tangent_force(z,f).ravel(), independent, atol=2e-14)


@pytest.mark.parametrize('whitening', ['none', 'rms'])
def test_analytical_quadratic_nonzero_normal_stationarity(whitening):
    # E = .5*(|xp-a|² + |xl-b|²), bond length d. a=0,b=3e_x,d=1.
    # Exact constrained minimizer xp=e_x, xl=2e_x, with raw gradients ±e_x.
    c = Chart([[1,0,0],[2,0,0]], [(0,1,1.)], units=U, whitening=whitening)
    z = np.zeros(c.dimension); target = np.array([[0,0,0],[3,0,0]])
    x = c.decode(z); g = x-target
    assert .5*np.sum(g*g) == 1.
    assert np.linalg.norm(g) > 1
    np.testing.assert_allclose(c.pullback(z,g), 0, atol=1e-14)
    np.testing.assert_allclose(c.tangent_force(z,-g), 0, atol=1e-14)
    # All perturbed feasible points obey the known global lower bound.
    rng = np.random.default_rng(12)
    for _ in range(50):
        zz = rng.normal(size=c.dimension)*.15
        xx = c.decode(zz)
        assert .5*np.sum((xx-target)**2) >= 1.-1e-13
        gg = c.pullback(zz,xx-target)
        h=1e-6
        fd = [(.5*np.sum((c.decode(zz+h*e)-target)**2)-.5*np.sum((c.decode(zz-h*e)-target)**2))/(2*h) for e in np.eye(c.dimension)]
        np.testing.assert_allclose(gg,fd,atol=1e-9)


@pytest.mark.parametrize('whitening', ['none','rms'])
def test_arbitrary_order_and_constraint_order(whitening):
    c = make(whitening)
    perm = np.array([4,2,3,1,0]); inverse = np.argsort(perm)
    cs = [(int(inverse[p]),int(inverse[l]),d) for p,l,d in CS]
    cp = Chart(R[perm],list(reversed(cs)),units=U,whitening=whitening)
    np.testing.assert_allclose(cp.decode(np.zeros(cp.dimension))[inverse], c.decode(np.zeros(c.dimension)))
    z = np.zeros(c.dimension)
    f = np.arange(15.).reshape(5,3)
    np.testing.assert_allclose(cp.tangent_force(z,f[perm])[inverse],c.tangent_force(z,f),atol=1e-14)
    assert make(whitening).identity == Chart(R,list(reversed(CS)),units=U,whitening=whitening).identity


@pytest.mark.parametrize('whitening', ['none','rms'])
def test_unit_consistency(whitening):
    nm = make(whitening)
    aa = Chart(R*10,[(p,l,d*10) for p,l,d in CS],units=Units('angstrom','kcal/mol'),whitening=whitening)
    z = np.linspace(-.03,.05,nm.dimension)
    np.testing.assert_allclose(aa.decode(10*z),10*nm.decode(z),atol=1e-13)
    np.testing.assert_allclose(aa.jacobian(10*z),nm.jacobian(z),atol=1e-14)
    target = R + .3
    enm = .5*np.sum((nm.decode(z)-target)**2)
    # Spring constant conversion: kJ/mol/nm² -> kcal/mol/angstrom².
    eaa = .5*np.sum((aa.decode(10*z)-10*target)**2)/418.4
    assert eaa == pytest.approx(enm/4.184)
    fnm = target-nm.decode(z); faa = (10*target-aa.decode(10*z))/418.4
    np.testing.assert_allclose(faa,fnm/41.84,atol=1e-16)
    np.testing.assert_allclose(aa.pullback(10*z,-faa),nm.pullback(z,-fnm)/41.84,atol=1e-15)
    np.testing.assert_allclose(aa.tangent_force(10*z,faa),nm.tangent_force(z,fnm)/41.84,atol=1e-15)
    assert aa.identity != nm.identity


@pytest.mark.parametrize('cs', [[(0,0,1)], [(0,5,1)], [(0,-1,1)], [(True,1,1)], [(0.,1,1)], [(0,1,0)], [(0,1,-1)], [(0,1,np.nan)], [(0,1,np.inf)], [(0,1,True)], [(0,1)], [(0,1,1),(3,1,1)], [(0,1,1),(1,2,1)], [(0,1,1),(1,0,1)], [(0,1,1)]*5])
def test_malformed_constraints(cs):
    with pytest.raises(ChartError): Chart(R,cs,units=U)


@pytest.mark.parametrize('r', [[], [[0,0]], [[np.nan,0,0]], [[np.inf,0,0]], np.zeros((257,3))])
def test_malformed_references(r):
    with pytest.raises(ChartError): Chart(r,[],units=U)


@pytest.mark.parametrize('kw', [dict(units=None),dict(whitening='adaptive'),dict(min_cosine=0),dict(min_cosine=1),dict(rank_rtol=0),dict(rank_rtol=np.nan),dict(reference_rtol=.1)])
def test_malformed_policy(kw):
    args=dict(units=U);args.update(kw)
    with pytest.raises(ChartError): Chart(R,CS,**args)


def test_domain_rank_and_float64_failure():
    c=make();z=np.zeros(c.dimension);z[-1]=1000
    with pytest.raises(ChartError,match='hemisphere'): c.decode(z)
    with pytest.raises(ChartError,match='rank'): make(rank_rtol=.9)
    z[:]=np.nan
    with pytest.raises(ChartError): c.decode(z)
    with pytest.raises(ChartError): c.decode([0])
    z[:]=0;z[:6]=1e100
    with pytest.raises(ChartError,match='preserve'): c.decode(z)
    with pytest.raises(ChartError): Chart(np.zeros((2,3)),[(0,1,1)],units=U)
    with pytest.raises(ChartError): Chart(R,[(0,1,2)],units=U)


def test_rms_metric():
    c=make('rms');j=c.jacobian(np.zeros(c.dimension))
    np.testing.assert_allclose(j.T@j/c.n_atoms,np.eye(c.dimension),atol=1e-14)


def test_reference_objective_gate_and_immutability():
    r=R.copy();r[1,0]+=2e-8
    c=Chart(r,CS,units=U)
    assert c.requires_fresh_objective
    assert np.max(abs(c.reference_difference)) > 1e-8
    with pytest.raises(ChartError,match='Fresh objective'): c.bind_initial_objective(r)
    assert c.bind_initial_objective(c.decode(np.zeros(c.dimension))) == c.identity
    r[:]=0
    assert c.reference[1,0]>1
    with pytest.raises(ValueError): c.reference[0,0]=1
    with pytest.raises(ValueError): c.W.setflags(write=True)
    with pytest.raises(AttributeError): c.min_cosine=.01
    c.assert_history_identity(c.identity)


def test_identity_scope_and_tamper():
    c=make();r=R.copy();r+=.1
    variants=[make('rms'),make(min_cosine=.1),make(rank_rtol=1e-10),make(reference_rtol=1e-6),Chart(r,CS,units=U),Chart(R,CS,units=Units('angstrom','kcal/mol')),Chart(R,[(0,1,1+1e-8),*CS[1:]],units=U),Chart(R,CS[:2],units=U)]
    for v in variants:
        with pytest.raises(ChartError): v.assert_history_identity(c.identity)
    object.__setattr__(c,'W',np.eye(c.dimension)*2)
    with pytest.raises(ChartError,match='tampering'): c.decode(np.zeros(c.dimension))


def test_no_constraints_single_atom():
    c=Chart([[0,0,0]],[],units=U,whitening='rms')
    np.testing.assert_array_equal(c.decode([1,2,3]),[[1,2,3]])
    np.testing.assert_array_equal(c.tangent_projection([1,2,3]),np.eye(3))
    assert not c.requires_fresh_objective
    assert c.bind_initial_objective([[0,0,0]]) == c.identity


@pytest.mark.parametrize('nleaves', [1, 7, 25])
@pytest.mark.parametrize('whitening', ['none', 'rms'])
def test_generic_counts_no_molecule_constants(nleaves, whitening):
    rng=np.random.default_rng(83)
    n=rng.normal(size=(nleaves,3));n/=np.linalg.norm(n,axis=1)[:,None]
    r=np.vstack(([0,0,0],n))
    c=Chart(r,[(0,k+1,1.) for k in range(nleaves)],units=U,whitening=whitening)
    assert c.dimension == 3+2*nleaves
    z=rng.normal(size=c.dimension)*.01
    j=c.jacobian(z);p=c.tangent_projection(z)
    q,_=np.linalg.qr(j,mode='reduced')
    np.testing.assert_allclose(p,q@q.T,atol=2e-14)
    h=1e-6
    fd=np.column_stack([(c.decode(z+h*e)-c.decode(z-h*e)).ravel()/(2*h) for e in np.eye(c.dimension)])
    np.testing.assert_allclose(j,fd,atol=3e-9,rtol=1e-7)


def test_domain_near_boundary_and_output_overflow():
    c=Chart([[0,0,0],[1,0,0]],[(0,1,1.)],units=U)
    z=np.zeros(c.dimension);z[-1]=np.sqrt(1/.051**2-1)
    assert c.evaluate_geometry(z)[2]['min_cosine'] == pytest.approx(.051)
    z[-1]=np.sqrt(1/.049**2-1)
    with pytest.raises(ChartError,match='hemisphere'): c.decode(z)
    with pytest.raises(ChartError): c.pullback(np.zeros(c.dimension),np.full((2,3),np.finfo(float).max))
    with pytest.raises(ChartError): c.tangent_force(np.zeros(c.dimension),[[np.inf]*3]*2)
    with pytest.raises(ChartError): c.decode(['bad']*c.dimension)
    with pytest.raises(ChartError): Units('nm','kcal/mol')


@pytest.mark.parametrize('target',['reference','coordinate','gradient','force','length'])
def test_reject_complex_coercion(target):
    c=make();z=np.zeros(c.dimension)
    with pytest.raises(ChartError):
        if target=='reference': Chart(R.astype(complex)+1j,CS,units=U)
        elif target=='coordinate': c.decode(z.astype(complex)+1j)
        elif target=='gradient': c.pullback(z,R.astype(complex)+1j)
        elif target=='force': c.tangent_force(z,R.astype(complex)+1j)
        else: Chart(R,[(0,1,np.complex128(1+1j))],units=U)


@pytest.mark.parametrize('kind',['object_complex','object_real','bool','string'])
@pytest.mark.parametrize('target',['reference','coordinate','gradient','force'])
def test_reject_non_real_numeric_containers(kind,target):
    c=make();z=np.zeros(c.dimension)
    a=np.zeros(c.dimension if target=='coordinate' else R.shape)
    if kind=='object_complex': a=a.astype(object);a.flat[0]=1j
    elif kind=='object_real': a=a.astype(object)
    elif kind=='bool': a=a.astype(bool)
    else: a=a.astype(str)
    with pytest.raises(ChartError):
        if target=='reference': Chart(a,CS,units=U)
        elif target=='coordinate': c.decode(a)
        elif target=='gradient': c.pullback(z,a)
        else: c.tangent_force(z,a)


def test_reject_mixed_bool_list():
    c=make();z=[0.]*c.dimension;z[0]=True
    with pytest.raises(ChartError): c.decode(z)
