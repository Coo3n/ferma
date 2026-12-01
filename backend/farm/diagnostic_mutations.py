"""Six fixed local mutations of synthetic telemetry; never edits a device or signs evidence."""
from copy import deepcopy

CASES = (
    ('clock_and_gap', 'Сжатие часов + разрыв сенсоров'),
    ('missing_clock', 'Удаление часов при исправных сенсорах'),
    ('magnetometer_fill', 'Магнитометр вместо пропущенных сэмплов'),
    ('rebase', 'Перенос старой записи в новое окно'),
    ('template_jitter', 'Повтор жеста с изменённым временем'),
    ('motion_conflict', 'Синтетическое расхождение датчиков'),
)


def _mutate(data, kind):
    if kind=='clock_and_gap':
        for row in data['touches']:row['event_elapsed_ns']=1100000000+(row['event_time_ms']-1100)*100000
        data['sensor_samples']=[r for r in data['sensor_samples'] if not 1200000000<r['timestamp_ns']<2200000000]
    elif kind=='missing_clock':data['touches'][1].pop('event_elapsed_ns')
    elif kind=='magnetometer_fill':
        data['sensor_samples']=[r for r in data['sensor_samples'] if not 1200000000<r['timestamp_ns']<2200000000]
        data['sensor_samples'] += [dict(type=2,timestamp_ns=1000000000+i*100000000,values=[0,20,30]) for i in range(30)]
    elif kind=='rebase':
        shift=86400000000000
        for key in ('capture_start_elapsed_ns','capture_end_elapsed_ns'):data[key]+=shift
        for row in data['touches']:
            row['event_elapsed_ns']+=shift;row['event_time_ms']+=shift/1000000
        for row in data['sensor_samples']:row['timestamp_ns']+=shift
    elif kind=='template_jitter':
        template=deepcopy(data['touches'][:5]);data['touches']=[]
        for i in range(10):
            start=1100+i*250+(i%3)*15
            for j,source in enumerate(template):
                row=deepcopy(source);t=start+j*(20+i)
                row.update(event_time_ms=t,event_elapsed_ns=t*1000000)
                data['touches'].append(row)
    elif kind=='motion_conflict':
        for row in data['sensor_samples']:
            if row['type']==4:row['values']=[10,0,0]
    return data


def _accepted(rows):
    by_id={r['id']:r for r in rows}
    flags=('capture_window','touch_validity','touch_monotonic','touch_elapsed_monotonic',
           'touch_clock_consistency','touch_capture_window','touch_sequence','sensor_validity',
           'sensor_monotonic','sensor_capture_window','sensor_touch_coverage')
    required=set(flags)|{'complete_gestures','touch_events','gyro_gravity_residual'}
    if not required.issubset(by_id):raise ValueError('missing analysis contract')
    return (not any(r['status']=='attention' for r in rows)
        and all(by_id[k]['value'] is True for k in flags)
        and (by_id['complete_gestures']['value'] or 0)>=2
        and (by_id['touch_events']['value'] or 0)>=10
        and by_id['gyro_gravity_residual']['value'] is not None)


def evaluate_mutations(base, analyzer):
    results=[]
    try:baseline_ok=_accepted(analyzer(deepcopy(base),max_capture_ms=5000))
    except Exception:baseline_ok=False
    for kind,title in CASES:
        row=dict(id='mutation_'+kind,group='mutations',title=title,scope='telemetry_only',
            expected='Подмена вызывает предупреждение или недостаточность данных',action='')
        try:
            if not baseline_ok:raise ValueError('baseline invalid')
            rows=analyzer(_mutate(deepcopy(base),kind),max_capture_ms=5000)
            accepted=_accepted(rows)
            row.update(status='missed' if accepted else 'detected',actual=(
                'Локальные проверки телеметрии приняли изменённую запись без предупреждений.' if accepted else
                'Изменённая запись не удовлетворяет локальным проверкам телеметрии.'))
            if accepted:
                row['action']={
                    'rebase':'Нужна независимая проверка свежести. Перенос часов сам по себе не сохраняет подпись отчёта.',
                    'template_jitter':'Точное сравнение траекторий не распознаёт этот изменённый шаблон. Нужна оценка устойчивости поведенческих признаков.',
                    'motion_conflict':'Расхождение измеряется, но не оценивается порогом. Нужна калибровка на реальных устройствах.'}[kind]
        except Exception:
            row.update(status='error',actual='Сценарий не выполнен: базовый пример или анализатор не прошёл контроль.')
        results.append(row)
    return results
