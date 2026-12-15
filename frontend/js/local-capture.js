'use strict';

/* The default source is the already decoded device image. No extra phone
   command, upload, or silent switch to display capture when it is missing. */
const LocalCapture = (() => {
    const LIMIT = 180, MAX_BYTES = 80 * 1024 * 1024;
    let active = null;
    const valid = s => s.serial === S.active && S.view === 'device' && pultOn();
    const available = s => valid(s) && !S.streamOffline && s.image === $('screen')
        && s.image?.dataset.mirrorSerial === s.serial && s.image.naturalWidth > 0
        && s.image.naturalHeight > 0 && !s.image.classList.contains('dead')
        && s.image.style.visibility !== 'hidden' && s.image.style.display !== 'none';

    function download(s, blob, extension) {
        const a = document.createElement('a');
        const prefix = s.prefix || (s.external ? 'window' : 'mirror');
        const date = new Date(s.created).toISOString().replace(/[:.]/g, '-');
        a.download = prefix + '-' + date + '.' + extension;
        a.href = URL.createObjectURL(blob);
        try {
            document.body.appendChild(a);
            a.click();
        } finally {
            a.remove();
            setTimeout(() => URL.revokeObjectURL(a.href), 30000);
        }
    }

    function paint(canvas, image) {
        const w = image.naturalWidth || image.videoWidth;
        const h = image.naturalHeight || image.videoHeight;
        if (!w || !h) throw Error();
        // Keep the original video size across rotation, without stretching.
        const ctx = canvas.getContext('2d', {alpha:false});
        const scale = Math.min(canvas.width / w, canvas.height / h);
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(image, (canvas.width - w*scale)/2, (canvas.height - h*scale)/2, w*scale, h*scale);
    }

    function frame(image) {
        const canvas = document.createElement('canvas');
        canvas.width = image.naturalWidth || image.videoWidth;
        canvas.height = image.naturalHeight || image.videoHeight;
        paint(canvas, image);
        return canvas;
    }

    async function photo(s, image) {
        const canvas = frame(image);
        if (s.external) release(s); // release immediately after selecting the frame
        await savePng(canvas, s);
    }

    async function savePng(canvas, s) {
        const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        if (!blob?.size) throw Error();
        if ((s.serial && !valid(s)) || s.cancelled) return;
        download(s, blob, 'png');
        if (s.serial) toast(t('capture.photo_done', {width:canvas.width, height:canvas.height}), 'ok');
    }

    function release(s) {
        clearInterval(s.draw);
        clearInterval(s.clock);
        clearTimeout(s.limit);
        clearTimeout(s.wait);
        s.stream?.getTracks().forEach(track => track.stop());
        s.stream = null;
        if (s.player) s.player.srcObject = null;
    }

    function finish(s) {
        release(s);
        if (active !== s) return;
        active = null;
        s.notice?.remove();
        pultCaptureStatus(null);
        if (!s.bytes) return toast(t('capture.video_failed'), 'bad');
        const mime = s.parts[0].type || s.recorder.mimeType;
        const blob = new Blob(s.parts, {type:mime});
        try {
            download(s, blob, mime.startsWith('video/mp4') ? 'mp4' : 'webm');
        } catch {
            return toast(t('capture.video_failed'), 'bad');
        }
        // A chosen desktop window is never treated as a phone recording.
        const recent = !s.external && valid(s)
            ? {serial:s.serial, file:blob, duration:((s.ended || Date.now()) - s.started) / 1000}
            : null;
        pultCaptureSaved(recent, s.interrupted, blob.size);
    }

    function stop(interrupted = false) {
        const s = active;
        if (!s || s.stopping) return;
        s.stopping = true;
        s.interrupted = interrupted;
        s.ended = Date.now();
        if (!s.recorder) {
            s.cancelled = true;
            release(s);
            active = null;
            pultCaptureStatus(null);
            return;
        }
        pultCaptureStatus(s);
        if (s.recorder.state !== 'inactive') s.recorder.stop();
        release(s);
    }

    function record(s) {
        const opts = {videoBitsPerSecond:2400000};
        const mime = ['video/webm;codecs=vp8', 'video/mp4', 'video/webm']
            .find(type => MediaRecorder.isTypeSupported?.(type));
        if (mime) opts.mimeType = mime;
        const recorder = s.recorder = new MediaRecorder(s.stream, opts);
        s.parts = [];
        s.bytes = 0;
        recorder.ondataavailable = ({data}) => {
            if (active !== s || !data?.size) return;
            s.parts.push(data);
            s.bytes += data.size;
            if (s.bytes >= MAX_BYTES) stop();
        };
        recorder.onerror = () => { if (active === s) stop(true); };
        recorder.onstop = () => finish(s);
        s.stream.getVideoTracks()[0].onended = () => { if (active === s) stop(); };
        recorder.start(1000);
        s.started = Date.now();
        s.clock = setInterval(() => {
            if (!valid(s)) return stop(true);
            pultCaptureStatus(s);
        }, 1000);
        s.limit = setTimeout(() => stop(), LIMIT * 1000);
        if (!s.external) s.draw = setInterval(() => {
            if (!available(s) || !S.streaming || document.hidden) return stop(true);
            try { paint(s.canvas, s.image); } catch { stop(true); }
        }, 1000/15);
        pultCaptureStatus(s);
        toast(s.external ? t('capture.window_start') : t('capture.video_start'));
        s.notice = $('toast')?.lastElementChild;
    }

    async function externalPhoto(s) {
        const player = s.player = document.createElement('video');
        player.muted = player.playsInline = true;
        player.srcObject = s.stream;
        await Promise.race([player.play(), new Promise((_, reject) => {
            s.wait = setTimeout(reject, 8000);
        })]);
        if (s.cancelled || !valid(s)) return;
        await photo(s, player);
    }

    async function start(video, external = false) {
        const s = {serial:S.active, image:$('screen'), external, created:Date.now()};
        if (!s.serial || !valid(s)) return;
        if (active && (video || external)) return toast(t('capture.record_busy'));
        if (!external && !available(s)) return toast(t('capture.not_ready'), 'bad',
            {label:t('capture.external'), onClick:() => { if (valid(s)) pultCaptureOptions(); }});
        if (!external && video && !S.streaming) return toast(t('capture.paused'));
        if (video && typeof MediaRecorder !== 'function') return toast(t('capture.unsupported'), 'bad');
        if (video || external) active = s;
        try {
            if (external) {
                if (!navigator.mediaDevices?.getDisplayMedia) return toast(t('capture.external_disabled'), 'bad');
                pultCaptureStatus(s);
                s.stream = await navigator.mediaDevices.getDisplayMedia({
                    video:true, audio:false, monitorTypeSurfaces:'exclude', selfBrowserSurface:'exclude',
                    surfaceSwitching:'exclude'
                });
                if (active !== s || !valid(s)) return;
                const track = s.stream.getVideoTracks()[0];
                if (!['browser','window'].includes(track?.getSettings?.().displaySurface))
                    return toast(t('capture.monitor_denied'), 'bad');
                if (!video) return await externalPhoto(s);
            } else {
                if (!video) return await photo(s, s.image);
                s.canvas = frame(s.image);
                if (!s.canvas.captureStream) return toast(t('capture.unsupported'), 'bad');
                s.stream = s.canvas.captureStream(15);
            }
            record(s);
        } catch (e) {
            if (s.cancelled) return;
            if (external && ['AbortError','NotAllowedError'].includes(e?.name)) return toast(t('capture.denied'));
            toast(video ? t('capture.video_failed') : t('capture.photo_failed'), 'bad');
        } finally {
            if (s.started === undefined) {
                release(s);
                if (active === s) {
                    active = null;
                    pultCaptureStatus(null);
                }
            }
        }
    }

    window.addEventListener('farm-stream-reset', () => {
        if (active && (!active.external || !valid(active))) stop(true);
    });
    // stop() still owes us the last dataavailable event. Only onstop
    // releases the session once the browser can be handed the complete file.
    window.addEventListener('beforeunload', event => {
        if (active?.started === undefined) return;
        event.preventDefault();
        event.returnValue = '';
    });
    window.addEventListener('pagehide', () => stop(true));
    window.addEventListener('hashchange', () => { if (active && !valid(active)) stop(true); });
    document.addEventListener('visibilitychange', () => {
        if (document.hidden && active && !active.external) stop(true);
    });
    return {start, stop, frame, savePng, get active() { return active; }};
})();
