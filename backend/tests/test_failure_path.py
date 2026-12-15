"""Saved-run path comparison on synthetic retained data. No phone or model."""
from copy import deepcopy
import json

from farm.failure_comparison import compare
from test_failure_comparison import make_pair, write_report
from test_job_failure_comparison_js import HARNESS, run_js


def example_pair(root):
    failed, clean = make_pair(root)
    for job in (clean, failed):
        job.started_at += 1797292800
        job.finished_at += 1797292800
        app = job.compatibility_environment['apps'][0]
        app['before']['observed_at'] = job.started_at
        app['after']['observed_at'] = job.finished_at
        job.scenario_name = 'Проверка черновика'
        job.device_name = 'Демо · Студия'
        job.error = 'Элемент не найден' if job is failed else ''
        recipe = job._scenario.execution_recipe
        recipe['steps'] += [deepcopy(recipe['steps'][1]) for _ in range(3)]
        recipe['line_map'] = {str(10+i): i for i in range(5)}
        job.step_total = 5
        job.timeline = []
        for i, label in enumerate(('Открыть редактор', 'Выбрать ролик', 'Добавить подпись',
                                    'Проверить обложку', 'Сохранить черновик')):
            error = job is failed and i == 4
            fallback = job is failed and i == 2
            job.timeline.append(dict(i=i, label=label, secs=2.0, status='failed' if error else 'ok',
                                     layer=None if error or i == 0 else 'ocr' if fallback else 'selector',
                                     degraded=fallback))
        if job is failed:
            job.review_flags = ['fallback']
        write_report(root, job)
        job.artifacts = ['report.json']
    return failed, clean


def test_first_observed_change_precedes_failure(tmp_path):
    failed, clean = example_pair(tmp_path)
    data = compare(failed, [clean], tmp_path)
    assert data['state'] == 'matched'
    path = data['comparison']['path']
    assert path == dict(first=2, states=['status', 'same', 'changed', 'same', 'failed'],
                        baseline='selector', current='ocr', paired_shots=False)
    assert data['comparison']['step']['index'] == 4


def test_skips_sensitive_and_missing_evidence(tmp_path):
    failed, clean = example_pair(tmp_path)
    clean.timeline[2].update(private_screen=True, detail='PRIVATE DETAILS', label='PRIVATE NAME')
    failed.timeline[1].pop('layer')
    failed.timeline[3]['secs'] = 300
    write_report(tmp_path, clean)
    write_report(tmp_path, failed)
    data = compare(failed, [clean], tmp_path)
    path = data['comparison']['path']
    assert path['states'] == ['status', 'status', 'private', 'same', 'failed']
    assert path['first'] == 4 and path['current'] is None
    assert 'PRIVATE' not in json.dumps(data)


def test_paired_shots_require_both_files_and_both_reports(tmp_path):
    failed, clean = example_pair(tmp_path)
    name = 'step_03.jpg'
    for job in (failed, clean):
        job.timeline[2]['shot'] = name
        write_report(tmp_path, job)
    (tmp_path / clean.id / name).write_bytes(b'example')
    assert not compare(failed,[clean],tmp_path)['comparison']['path']['paired_shots']
    p = tmp_path / failed.id / name
    p.symlink_to(tmp_path / clean.id / name)
    assert not compare(failed,[clean],tmp_path)['comparison']['path']['paired_shots']
    p.unlink()
    p.write_bytes(b'example')
    assert compare(failed,[clean],tmp_path)['comparison']['path']['paired_shots']
    clean.timeline[2]['layer'] = None
    assert compare(failed,[clean],tmp_path)['comparison'] is None


def test_real_dto_and_invalid_paths_in_browser(tmp_path):
    failed, clean = example_pair(tmp_path)
    data = compare(failed, [clean], tmp_path)
    run_js(HARNESS + r"""
(async () => {
    const data=JSON.parse(process.argv[2]);
    await show(job(data.job_id));
    requests[0].resolve(data);
    await settle();
    const html=panel.innerHTML;
    assert(html.includes('Поиск изменился на шаге 3 · сбой на шаге 5'));
    assert(html.includes('В этом запуске по распознанному тексту'));
    assert(html.includes('В успешном запуске по селектору'));
    assert(html.includes('Пропущено при сравнении поиска — 1'));
    assert(html.includes('нет пары доступных снимков'));
    assert(html.includes('Шаг 5 · Сохранить черновик'));
    assert(!html.includes('step_03.jpg'));
    const path=data.comparison.path;
    path.paired_shots=true;
    const pair=ctx.jobComparisonHtml(data.job_id);
    assert(pair.includes('/api/jobs/aaaaaa/artifacts/step_03.jpg'));
    assert(pair.includes('/api/jobs/bbbbbb/artifacts/step_03.jpg'));
    path.current='<script>';
    assert(!ctx.jobComparisonValid(data,data.job_id));
    path.current='ocr';
    path.first=1;
    assert(!ctx.jobComparisonValid(data,data.job_id));
    path.first=2;
    path.states[2]='private';
    assert(!ctx.jobComparisonValid(data,data.job_id));
})().catch(error=>{console.error(error);process.exitCode=1;});
""", data)


def test_limited_history_does_not_change_trust_or_manufacture_cause(tmp_path):
    failed, clean = example_pair(tmp_path)
    clean.compatibility_environment = None
    (tmp_path / failed.id / 'failure_hierarchy.xml').unlink()
    result = compare(failed, [clean], tmp_path)
    assert result['comparison']['confidence'] == 'reference'
    assert result['comparison']['detail_state'] == 'limited'
    assert result['comparison']['path']['first'] == 2
    assert result['scope']['reports_read'] == 2
