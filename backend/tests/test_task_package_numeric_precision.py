import pytest
from farm.task_packages import normalized
from test_task_packages import service, payload

@pytest.mark.parametrize('kind,value', [('int','1.0000000000000001'), ('integer','2.9999999999999999'), ('int','9007199254740993'), ('number','9007199254740993')])
def test_csv_rejects_numeric_values_that_would_be_silently_changed(tmp_path, monkeypatch, kind, value):
    svc, runner, sc, module=service(tmp_path,monkeypatch)
    sc.params['count']={'type':kind}
    p=svc.preview(payload('phone;text;count\nA;hello;'+value))
    assert p['valid'] is False
    assert p['rows'][0]['errors'][0]['column']=='param:count'
    with pytest.raises(module.PackageError):
        svc.accept({'preview_id':p['preview_id'],'preview_revision':p['preview_revision'],'trial_row_id':'1','command_id':'accept'})
    assert not runner.jobs

@pytest.mark.parametrize('raw,kind,expected', [('1.0','int',1),('1e3','integer',1000),('2.5','number',2.5),('9007199254740991','int',9007199254740991),('9007199254740993','string','9007199254740993')])
def test_exact_supported_numeric_and_string_inputs_remain_usable(raw,kind,expected):
    assert normalized('count',raw,{'type':kind})==expected
