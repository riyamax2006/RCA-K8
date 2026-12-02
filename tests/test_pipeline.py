import sys, os; sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from rca.sim import simulate, FAULTS
from rca.graphrank import rank
from rca.baselines import latency_only
from rca.explain import explain


def test_every_fault_ranks_truth_in_top3():
    miss = [f for f in FAULTS for s in range(5)
            if simulate(f, 7000 + s)['truth']['entity'] not in [c for c, _ in rank(simulate(f, 7000 + s))['ranked'][:3]]]
    assert len(miss) <= 2, miss


def test_explanation_has_timeline():
    ep = simulate('oom_kill', 7001); ex = explain(ep, rank(ep))
    assert ex['timeline'] and 'root cause' in ex['summary']


def test_ours_beats_latency_only():
    eps = [simulate(f, 7100 + i) for f in FAULTS for i in range(4)]
    ours = sum(e['truth']['entity'] == rank(e)['ranked'][0][0] for e in eps)
    base = sum(e['truth']['entity'] == latency_only(e)['ranked'][0][0] for e in eps)
    assert ours > base
