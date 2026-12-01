from farm import diagnostic_resilience as dr
from farm.diagnostic_mutations import evaluate_mutations
from farm.interaction_analysis import analyze


def test_mutations_are_bounded_isolated_and_show_real_gaps():
    import copy
    data=dr.sample();original=copy.deepcopy(data)
    results=evaluate_mutations(data,analyze)
    assert data==original
    assert len(results)==6
    statuses={r['id']:r['status'] for r in results}
    assert statuses['mutation_rebase']=='missed'
    assert statuses['mutation_template_jitter']=='missed'
    assert statuses['mutation_motion_conflict']=='missed'
    assert statuses['mutation_clock_and_gap']=='detected'
    assert statuses['mutation_missing_clock']=='detected'
    assert statuses['mutation_magnetometer_fill']=='detected'
    assert all(r['scope']=='telemetry_only' for r in results)


def test_broken_analyzer_is_not_success():
    def broken(*a,**k):raise RuntimeError('private')
    rows=evaluate_mutations(dr.sample(),broken)
    assert all(c['status']=='error' for c in rows)
    assert 'private' not in str(rows)
