from farm.devices.runner import Job, _app_version
from farm import compatibility_environment as env
from farm.control import facts

def test_report_reuses_one_measured_app_version_without_adb(monkeypatch):
    job=Job('one','scenario','Scenario','phone','Phone',{})
    monkeypatch.setattr(env,'for_job',lambda _: {'apps':[{'package':'com.example.app','before':{'version_name':'1.2','version_code':'42'},'after':{'version_name':'1.2','version_code':'42'}}]})
    monkeypatch.setattr(facts,'app_version',lambda *a: (_ for _ in ()).throw(AssertionError('unexpected ADB')))
    assert _app_version(job)=={'package':'com.example.app','name':'1.2','code':42}

def test_changed_or_multiple_app_versions_are_not_guessed(monkeypatch):
    job=Job('one','scenario','Scenario','phone','Phone',{})
    app={'package':'com.example.app','before':{'version_name':'1.2','version_code':'42'},'after':{'version_name':'2','version_code':'43'}}
    monkeypatch.setattr(env,'for_job',lambda _: {'apps':[app]})
    assert _app_version(job) is None
    app['after']=app['before'];monkeypatch.setattr(env,'for_job',lambda _: {'apps':[app,app]})
    assert _app_version(job) is None
