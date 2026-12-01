"""Bounded descriptive telemetry and explicit heuristics, never a person classifier."""
from collections import defaultdict
import math
import statistics as stats


def number(v,low=-1e18,high=1e18):
    return type(v) in (int,float) and low<=v<=high and math.isfinite(v)


def norm(v):return math.sqrt(sum(x*x for x in v))
def cross(a,b):return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]


def analyze(data, *, max_capture_ms=None):
    rows=[]
    def add(id,title,value=None,detail='',attention=False):
        rows.append(dict(id=id,title=title,value=value,status='unknown' if value is None else 'attention' if attention else 'observed',
                         detail=detail,method='Анализ телеметрии Device Lab'))
    start=data.get('capture_start_elapsed_ns');end=data.get('capture_end_elapsed_ns')
    elapsed=data.get('session_elapsed_ms');window=None
    if any(k in data for k in ('capture_start_elapsed_ns','capture_end_elapsed_ns','session_elapsed_ms')):
        window=(number(start,0,9e18) and number(end,0,9e18) and number(elapsed,0,300000)
                and start<=end and abs((end-start)/1e6-elapsed)<=2
                and (max_capture_ms is None or (end-start)/1e6<=max_capture_ms+1000))
    add('capture_window','Окно сбора измерений',window,
        'Границы elapsedRealtime должны согласоваться с длительностью и возрастом серверной сессии. Это проверка согласованности, а не независимое доказательство свежести.',window is False)
    raw=data.get('touches');present=isinstance(raw,list) and len(raw)<=240
    events=[]
    if present:
        for r in raw:
            if not isinstance(r,dict):continue
            if not all(number(r.get(k),0,1e15) for k in ('event_time_ms',)):continue
            if not all(number(r.get(k),-1e6,1e6) for k in ('x','y')):continue
            if any(type(r.get(k)) is not int for k in ('action','source','tool_type','flags','pointer_count')):continue
            if not (0<=r['action']<=12 and 0<=r['source']<2**32 and 0<=r['tool_type']<=10 and 1<=r['pointer_count']<=32 and 0<=r['flags']<2**32):continue
            if not all(number(r.get(k),0,100) for k in ('pressure','size')):continue
            events.append(r)
    valid=present and bool(events) and len(events)==len(raw)
    add('touch_validity','Корректность событий',len(events)==len(raw) if present and raw else None,
        'Проверка типов, конечных чисел и диапазонов. Повреждённые события не участвуют в расчёте.',present and bool(raw) and not valid)
    add('touch_events','События в буфере',len(events) if present else None,'Буфер хранит последние 240 событий, а не всю историю использования.')
    monotonic=all(a['event_time_ms']<=b['event_time_ms'] for a,b in zip(events,events[1:])) if valid and len(events)>=2 else None
    add('touch_monotonic','Порядок времени касаний',monotonic,'Проверяется последовательность в исходном порядке.',monotonic is False)
    clocks=[r['event_elapsed_ns'] for r in events if number(r.get('event_elapsed_ns'),0,9e18)]
    clock_order=all(a<=b for a,b in zip(clocks,clocks[1:])) if valid and len(clocks)==len(events) and len(clocks)>=2 else None
    add('touch_elapsed_monotonic','Порядок приведённых часов касаний',clock_order,
        'Проверяются часы elapsedRealtime, используемые для сопоставления с сенсорами.',clock_order is False)
    clock_consistency=None
    if valid and len(clocks)==len(events):
        # elapsed includes sleep, uptime does not: elapsed cannot lag uptime.
        offsets=[r['event_elapsed_ns']/1e6-r['event_time_ms'] for r in events]
        peak=offsets[0];clock_consistency=True
        for offset in offsets:
            if offset < -50 or offset < peak-50:clock_consistency=False
            peak=max(peak,offset)
    add('touch_clock_consistency','Согласованность часов касаний',clock_consistency,
        'elapsedRealtime включает сон, uptime — нет. Инженерный допуск 50 мс учитывает неодновременное чтение часов и задержки сборщика; большее уменьшение разницы отмечается для проверки. Увеличение после сна допустимо. Это не доказательство подмены.',clock_consistency is False)
    touch_window=all(start-1000000<=t<=end+1000000 for t in clocks) if window is True and valid and len(clocks)==len(events) else False if window is False else None
    add('touch_capture_window','Касания в окне сбора',touch_window,
        'Допуск 1 мс учитывает округление при переводе uptime в elapsedRealtime.',touch_window is False)
    usable=valid and monotonic is not False and clock_order is not False and clock_consistency is not False and touch_window is not False
    add('touch_sources','Источники MotionEvent',', '.join(map(str,sorted({r['source'] for r in events}))) if usable else None,
        'Источник touchscreen и toolType finger встречаются и при ADB-вводе. Это не доказательство участия человека.')
    add('touch_tools','Типы инструмента ввода',', '.join(map(str,sorted({r['tool_type'] for r in events}))) if usable else None)
    obscured=any(r['flags'] & 3 for r in events) if usable else None
    add('touch_obscured','Касания при перекрытии окна',obscured,'Флаги Android WINDOW_IS_OBSCURED/PARTIALLY_OBSCURED. Перекрытие не означает автоматизацию.',obscured is True)
    gestures=[];current=None;sequence_valid=True;started=False;pointers=0
    if usable:
        for r in events:
            if r['action']==0:
                if current is not None:sequence_valid=False
                current=[r];started=True;pointers=1
                if r['pointer_count']!=1:sequence_valid=False
            elif current is None:
                # The bounded buffer can start halfway through a gesture.
                if started:sequence_valid=False
            elif current is not None:
                count=r['pointer_count'];action=r['action']
                if action==5:
                    if count!=pointers+1:sequence_valid=False
                    pointers=count
                elif action==6:
                    if count!=pointers or count<2:sequence_valid=False
                    pointers=count-1
                elif action in (1,2,3):
                    if count!=pointers or (action==1 and count!=1):sequence_valid=False
                current.append(r)
                if r['action']==1:gestures.append(current);current=None
                elif r['action']==3:current=None
                elif r['action'] not in (2,5,6):sequence_valid=False
    add('touch_sequence','Последовательность жестов',sequence_valid if usable else None,
        'Проверяются DOWN → UP/CANCEL, переходы количества указателей и события вне жеста. Начальный обрезанный жест буфера пропускается.',usable and not sequence_valid)
    usable=usable and sequence_valid
    if not usable:gestures=[]
    add('complete_gestures','Завершённые жесты',len(gestures) if usable else None,'Учитываются только полные DOWN → UP в сохранённом буфере.')
    add('gesture_duration','Медианная длительность жеста, мс',round(stats.median(g[-1]['event_time_ms']-g[0]['event_time_ms'] for g in gestures),2) if gestures else None)
    downs=[r['event_time_ms'] for r in events if r['action']==0] if usable else []
    intervals=[b-a for a,b in zip(downs,downs[1:])];mean=stats.mean(intervals) if intervals else 0
    cv=stats.pstdev(intervals)/mean if len(intervals)>=7 and mean>0 else None
    add('tap_interval_cv','Вариативность интервалов жестов',round(cv,4) if cv is not None else None,
        'Эвристика: CV < 0,02 на 8+ началах жестов заслуживает проверки. Ритмичные ручные действия и специальные возможности тоже дают ровные интервалы; автоматического отказа нет.',cv is not None and cv<.02)
    signatures=[tuple((round(r['x']-g[0]['x'],1),round(r['y']-g[0]['y'],1),r['event_time_ms']-g[0]['event_time_ms'],r['action']) for r in g) for g in gestures]
    repeat=round(1-len(set(signatures))/len(signatures),3) if len(signatures)>=5 else None
    add('gesture_repetition','Доля повторяющихся траекторий',repeat,'Эвристика точного повторения формы и времени. Пять жестов — минимум; совпадение не доказывает автоматизацию.',repeat is not None and repeat>=.8)
    add('pressure_std','Разброс pressure',round(stats.pstdev(r['pressure'] for r in events),5) if usable and len(events)>=10 else None,'Некоторые сенсоры сообщают постоянное pressure; это нормально.')

    raw_samples=data.get('sensor_samples');spresent=isinstance(raw_samples,list) and len(raw_samples)<=600
    groups=defaultdict(list);valid_samples=0
    if spresent:
        for r in raw_samples:
            if not isinstance(r,dict) or type(r.get('type')) is not int or r['type'] not in {1,2,4,9,11}:continue
            if not number(r.get('timestamp_ns'),0,9e18):continue
            values=r.get('values')
            if not isinstance(values,list) or not 3<=len(values)<=5 or not all(number(x,-1e6,1e6) for x in values):continue
            groups[r['type']].append(r);valid_samples+=1
    svalid=spresent and bool(raw_samples) and valid_samples==len(raw_samples)
    add('sensor_validity','Корректность сэмплов',svalid if spresent and raw_samples else None,'Проверка типов и конечных значений.',spresent and bool(raw_samples) and not svalid)
    add('sensor_samples','Сэмплы в буфере',valid_samples if spresent else None,'Не более 600 сэмплов. Исходные временные ряды в историю сервера не сохраняются.')
    smonotonic=all(all(a['timestamp_ns']<b['timestamp_ns'] for a,b in zip(g,g[1:])) for g in groups.values()) if svalid else None
    add('sensor_monotonic','Порядок времени сенсоров',smonotonic,'Каждый сенсор оценивается отдельно.',smonotonic is False)
    sensor_window=all(start<=r['timestamp_ns']<=end for g in groups.values() for r in g) if window is True and svalid else False if window is False else None
    add('sensor_capture_window','Сенсоры в окне сбора',sensor_window,
        'Каждый сэмпл должен находиться между началом и концом сбора.',sensor_window is False)
    susable=svalid and smonotonic is True and sensor_window is not False
    for kind,name in [(1,'Акселерометр'),(4,'Гироскоп'),(2,'Магнитометр')]:
        group=groups.get(kind,[]) if susable else []
        span=(group[-1]['timestamp_ns']-group[0]['timestamp_ns'])/1e9 if len(group)>=2 else 0
        add('sensor_rate_'+str(kind),name+' · частота, Гц',round((len(group)-1)/span,2) if len(group)>=10 and span>=1 else None)
        add('sensor_rms_'+str(kind),name+' · RMS амплитуды',round(math.sqrt(stats.mean(sum(x*x for x in r['values'][:3]) for r in group)),4) if len(group)>=10 else None,
            'Акселерометр: м/с² с гравитацией; гироскоп: рад/с; магнитометр: мкТл. Движение и отсутствие движения сами по себе не подтверждают человека.')
    clocks=[r['event_elapsed_ns'] for r in events if number(r.get('event_elapsed_ns'),0,9e18)] if usable else []
    overlap=None
    if susable and len(clocks)>=2 and len(clocks)==len(events) and groups.get(1) and groups.get(4):
        acc_times=[r['timestamp_ns'] for r in groups[1]];gyro_times=[r['timestamp_ns'] for r in groups[4]]
        overlap=round(max(0,min(max(clocks),max(acc_times),max(gyro_times))-max(min(clocks),min(acc_times),min(gyro_times)))/1e9,3)
    add('sensor_overlap','Пересечение касаний и сенсоров, с',overlap,
        'Общее окно касаний, акселерометра и гироскопа в elapsedRealtime. Другой сенсор не восполняет отсутствие данных движения. Это приблизительное сопоставление часов, не доказательство физического ввода.')
    coverage=None
    if susable and usable and len(clocks)>=2 and len(clocks)==len(events) and groups.get(1) and groups.get(4):
        lo,hi=min(clocks),max(clocks);coverage=True
        for kind in (1,4):
            times=[r['timestamp_ns'] for r in groups[kind]]
            if times[0]>lo or times[-1]<hi:coverage=False
            if any(b-a>250000000 for a,b in zip(times,times[1:]) if a<hi and b>lo):coverage=False
    add('sensor_touch_coverage','Покрытие касаний сенсорами',coverage,
        'Оба сенсора должны охватывать касания без разрывов более 250 мс. Разрыв означает недостаточно данных, а не доказанную подмену; порог относится к диагностической записи Device Lab.')
    residual=[]
    acc=groups.get(1,[]) if susable else [];gyro=groups.get(4,[]) if susable else []
    if len(acc)>=20 and len(gyro)>=20:
        for a,b in zip(acc,acc[1:]):
            dt=(b['timestamp_ns']-a['timestamp_ns'])/1e9
            if not .01<=dt<=.25:continue
            av,bv=a['values'][:3],b['values'][:3];an,bn=norm(av),norm(bv)
            if not 8.3<=an<=11.3 or not 8.3<=bn<=11.3:continue
            g=min(gyro,key=lambda g:abs(g['timestamp_ns']-a['timestamp_ns']))
            if abs(g['timestamp_ns']-a['timestamp_ns'])>100000000 or norm(g['values'][:3])<.15:continue
            au=[v/an for v in av];bu=[v/bn for v in bv];expected=cross(g['values'][:3],au)
            residual.append(norm([(bu[i]-au[i])/dt+expected[i] for i in range(3)]))
    add('gyro_gravity_residual','Согласованность вращения и гравитации',round(stats.median(residual),4) if len(residual)>=10 else None,
        'Медианная ошибка d(ĝ)/dt + ω×ĝ, 1/с, при малом линейном ускорении. Нужны вращение и 10+ совпавших интервалов. Калибровка и динамика влияют на результат; порога «бот» нет.')
    return rows
