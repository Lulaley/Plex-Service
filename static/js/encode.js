document.addEventListener('DOMContentLoaded', function () {
    const scanButton = document.getElementById('scan-button');
    const filter = document.getElementById('status-filter');
    const scanStatus = document.getElementById('scan-status');
    const summary = document.getElementById('encode-summary');
    const list = document.getElementById('encode-list');
    const csrfToken = document.getElementById('csrf-token').value;

    const LABELS = {
        pret: 'Prêt',
        partage: 'Partagé',
        sortie_presente: 'Sortie déjà présente',
        dv_bloque: 'Dolby Vision non géré',
        inconnu: 'Inconnu'
    };

    const ENCODABLE = ['pret'];
    const jobsList = document.getElementById('jobs');
    const workerStatus = document.getElementById('worker-status');
    let jobsTimer = null;
    let report = null;
    let timer = null;

    const formatSize = bytes => (bytes / 1e9).toFixed(1) + ' Go';

    function formatDuration(seconds) {
        const minutes = Math.round(seconds / 60);
        return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')}`;
    }

    const formatDate = timestamp => new Date(timestamp * 1000).toLocaleString('fr-FR',
        { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });

    function element(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function post(url, body) {
        return fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
            body: JSON.stringify(body || {})
        }).then(response => response.json()).then(data => {
            if (!data.success) throw new Error(data.message || data.error || 'Erreur');
            return data;
        });
    }

    function button(label, className, onClick) {
        const node = element('button', className, label);
        node.type = 'button';
        node.addEventListener('click', onClick);
        return node;
    }

    function encodeControls(files, label) {
        const controls = element('div', 'encode-controls');
        const convert = element('input', '');
        convert.type = 'checkbox';
        convert.checked = files.some(f => f.lossless);
        const option = element('label', 'encode-detail');
        option.append(convert, ' Convertir l\'audio sans perte en EAC3');
        const crf = element('select', 'encode-filter');
        [['', 'CRF automatique'], [20, 'CRF 20 (plus gros)'], [21, 'CRF 21'], [22, 'CRF 22'],
            [23, 'CRF 23'], [24, 'CRF 24 (plus petit)'], [26, 'CRF 26 (très petit)']].forEach(([value, text]) => crf.add(new Option(text, value)));
        crf.setAttribute('aria-label', 'Réglage de qualité');
        const start = button(label, 'encode-button', () => {
            start.disabled = true;
            post('/encode/jobs', { paths: files.map(f => `${f.folder}/${f.name}`), convert_audio: convert.checked,
                crf: crf.value ? Number(crf.value) : null })
                .then(() => { start.textContent = 'Ajouté à la file'; loadJobs(); })
                .catch(error => { start.disabled = false; alert(error.message); });
        });
        controls.append(start, crf, option);
        return controls;
    }

    const describe = info => `${formatSize(info.size)} · ${info.video} · `
        + `${info.video_kbps ? (info.video_kbps / 1000).toFixed(1) + ' Mbit/s' : '?'} · `
        + `${Math.round(info.duration / 60)} min · audio : ${info.audio.join(', ')} · ${info.subtitles} sous-titre(s)`;

    // Repères indicatifs : ils ne remplacent pas un coup d'œil sur les images
    const ssimLabel = value => value >= 0.98 ? 'très proche' : value >= 0.95 ? 'à vérifier à l\'œil' : 'écart marqué';

    function sample(tag, job, name, caption) {
        const figure = element('figure', 'encode-sample');
        const media = element(tag, '');
        media.src = `/encode/jobs/${job.id}/sample/${name}`;
        if (tag === 'audio') { media.controls = true; media.preload = 'none'; }
        else { media.alt = caption; media.loading = 'lazy'; }
        figure.append(media, element('figcaption', 'encode-detail', caption));
        return figure;
    }

    function qualityBlock(job) {
        const { video, audio, samples, cvvdp, vmaf } = job.info.quality;
        const nodes = [];
        if (vmaf) nodes.push(element('p', 'encode-advice', `${vmaf.name} : ${vmaf.score} / 100`));
        if (cvvdp) {
            nodes.push(element('p', 'encode-advice', `ColorVideoVDP : ${cvvdp.mean} / 10, plus bas ${cvvdp.min} à `
                + `${new Date(cvvdp.min_at * 1000).toISOString().slice(11, 19)}, ${cvvdp.extracts} extraits `
                + '(10 = aucune différence visible)'));
        }
        nodes.push(element('p', 'encode-advice', video
            ? `Image : SSIM moyen ${video.mean} (${ssimLabel(video.mean)}), plus bas ${video.min} à `
                + `${new Date(video.min_at * 1000).toISOString().slice(11, 19)}, ${video.extracts} extraits`
            : 'Image : comparaison impossible'));
        audio.forEach(track => nodes.push(element('p', 'encode-detail', `Audio ${track.language} : `
            + (track.converted
                ? `${track.source} → ${track.encoded}, converti` + (track.sdr === null ? '' : `, SDR ${track.sdr} dB`)
                : `${track.source}, ${track.identical ? 'copie identique ✔' : '⚠️ différente de la source'}`))));
        const views = element('div', 'encode-samples');
        // Une colonne par fichier : l'image, puis le son juste en dessous
        [[['img', 'source.png', 'Original'], ['audio', 'source.flac', 'Son original']],
            [['img', 'encoded.png', 'Encodé'], ['audio', 'encoded.flac', 'Son converti']]].forEach(side => {
            const found = side.filter(([, name]) => samples.includes(name));
            if (!found.length) return;
            const column = element('div', 'encode-side');
            column.append(...found.map(([tag, name, caption]) => sample(tag, job, name, caption)));
            views.append(column);
        });
        if (views.children.length) {
            const details = element('details', '');
            details.append(element('summary', 'encode-detail', 'Voir et écouter les extraits'), views);
            nodes.push(details);
        }
        return nodes;
    }

    function formatRemaining(seconds) {
        const hours = Math.floor(seconds / 3600);
        const minutes = Math.ceil((seconds % 3600) / 60);
        return hours ? `${hours} h ${String(minutes).padStart(2, '0')}` : `${minutes} min`;
    }

    // Barre de l'étape en cours : encodage, puis comparaison
    function progressBar(progress) {
        const bar = element('progress', 'encode-progress');
        bar.max = 100;
        let text = 'Préparation…';
        if (progress && progress.phase) {
            const step = progress.phase.match(/(\d+)\/(\d+)/);
            if (step) bar.value = step[1] / step[2] * 100;
            text = progress.phase.charAt(0).toUpperCase() + progress.phase.slice(1);
        } else if (progress) {
            bar.value = progress.percent;
            text = `Encodage ${progress.percent} % · vitesse ${progress.speed}`
                + (progress.remaining === null ? '' : ` · reste environ ${formatRemaining(progress.remaining)}`);
        }
        bar.setAttribute('aria-label', text);
        return [bar, element('p', 'encode-detail', text)];
    }

    function jobCard(job) {
        const STATES = { queued: 'En attente', running: 'En cours', done: 'À valider', placed: 'À côté de l\'original',
            replaced: 'Remplacé', rejected: 'Rejeté', cancelled: 'Annulé', error: 'Échec' };
        const card = element('div', 'encode-item card');
        card.dataset.job = job.id;
        const header = element('div', 'encode-item-header');
        header.append(element('strong', 'encode-name', job.output || job.name),
            element('span', 'encode-badge ' + job.status, STATES[job.status]));
        card.append(header, element('p', 'encode-detail', `Source : ${job.name}`));
        if (job.status === 'running') card.append(...progressBar(job.progress));
        if (job.error) card.append(element('p', 'encode-advice', job.error));
        const waiting = job.status === 'done' || job.status === 'placed';
        if (job.info && job.info.finished) {
            card.append(element('p', 'encode-detail',
                `Terminé le ${formatDate(job.info.finished)} · durée ${formatDuration(job.info.elapsed)}`));
        }
        if (waiting && job.info) {
            card.append(element('p', 'encode-detail', `Original : ${describe(job.info.source)}`),
                element('p', 'encode-detail', `Encodé : ${describe(job.info.output)}`));
            if (job.info.crf) {
                card.append(element('p', 'encode-detail', `Réglage choisi : CRF ${job.info.crf} `
                    + (job.info.sample_kbps
                        ? `(extraits au CRF par défaut : ${(job.info.sample_kbps / 1000).toFixed(1)} Mbit/s)`
                        : '(à la main)')));
            }
            if (job.info.output.size >= job.info.source.size) {
                card.append(element('p', 'encode-advice', '⚠️ La sortie n\'est pas plus petite : rejette-la'));
            }
        }
        if (job.crf && (job.status === 'queued' || job.status === 'running')) {
            card.append(element('p', 'encode-detail', `CRF ${job.crf} choisi à la main`));
        }
        if (waiting && job.info && job.info.quality) card.append(...qualityBlock(job));
        const act = (label, action, question) => button(label, 'encode-button secondary', () => {
            if (question && !confirm(question)) return;
            post(`/encode/jobs/${job.id}/${action}`).then(() => { loadJobs(); load(); })
                .catch(error => alert(error.message));
        });
        const actions = element('div', 'encode-controls');
        if (job.status === 'queued' || job.status === 'running') {
            actions.append(act('Annuler', 'cancel', job.status === 'running' ? 'Arrêter cet encodage ?' : null));
        }
        if (job.status === 'done') actions.append(act('Tester dans Plex', 'place'));
        if (waiting) {
            actions.append(act('Remplacer l\'original', 'replace', `Supprimer définitivement ${job.name} ?`),
                act('Rejeter', 'reject', 'Supprimer la version encodée ?'));
        }
        if (job.status === 'error' || job.status === 'cancelled') actions.append(act('Retirer', 'reject'));
        card.append(actions);
        return card;
    }

    function loadJobs() {
        clearTimeout(jobsTimer);
        fetch('/encode/jobs')
            .then(response => response.json())
            .then(data => {
                if (!data.success) throw new Error(data.message);
                const visible = data.jobs.filter(j => !['rejected', 'replaced'].includes(j.status));
                workerStatus.textContent = data.worker ? (visible.length ? '' : 'File vide')
                    : '⚠️ Le service d\'encodage (plex-encode) ne répond pas';
                const openedJobs = new Set([...jobsList.querySelectorAll('[data-job] details[open]')]
                    .map(d => d.closest('[data-job]').dataset.job));
                jobsList.replaceChildren(...visible.map(jobCard));
                jobsList.querySelectorAll('[data-job]').forEach(card => {
                    const details = card.querySelector('details');
                    if (details && openedJobs.has(card.dataset.job)) details.open = true;
                });
                if (visible.some(j => j.status === 'queued' || j.status === 'running')) {
                    jobsTimer = setTimeout(loadJobs, 5000);
                }
            })
            .catch(error => { workerStatus.textContent = error.message; });
    }

    function fileCard(file) {
        const card = element('div', 'encode-item card');
        const header = element('div', 'encode-item-header');
        header.append(element('strong', 'encode-name', file.name),
            element('span', 'encode-badge ' + file.status, LABELS[file.status]));
        const bitrate = file.video_mbps ? ` · vidéo ${file.video_mbps} Mbit/s` : '';
        const gain = file.status === 'pret' && file.gain ? ` · gain estimé ${formatSize(file.gain)}` : '';
        card.append(header,
            element('p', 'encode-detail', `${formatSize(file.size)} · ${file.codec} · ${file.resolution}${file.hdr ? ' ' + file.hdr : ''}${bitrate}${gain}`),
            element('p', 'encode-detail', file.folder),
            element('p', 'encode-detail', `Sortie : ${file.output}`));
        if (ENCODABLE.includes(file.status)) {
            const advice = `Conseil : ${file.codec === 'x265' ? 'compresser' : 'encoder en x265'}`
                    + (file.lossless ? ' et convertir l\'audio sans perte' : ', garder l\'audio');
            card.append(element('p', 'encode-advice', advice));
            if (file.below_threshold) {
                card.append(element('p', 'encode-advice',
                    'Sous le seuil, proposé pour compléter la saison : gain faible, la sortie peut grossir'));
            }
            if (file.hdr.includes('DV') && !report.dovi_tool) {
                card.append(element('p', 'encode-advice', 'dovi_tool absent : le Dolby Vision serait perdu'));
            }
            if (file.hdr.includes('HDR10+')) {
                card.append(element('p', 'encode-advice', 'HDR10+ conservé avec hdr10plus_tool : vérifie-le sur la sortie'));
            }
            card.append(encodeControls([file], 'Encoder'));
        }
        return card;
    }

    // Une saison repliable à la place de chaque épisode
    function seasonCard(episodes) {
        const season = episodes[0].season;
        const count = new Set(episodes.map(f => f.season.episode)).size;
        const complete = count === season.total;
        const size = episodes.reduce((sum, f) => sum + f.size, 0);
        const statuses = new Set(episodes.map(f => f.status));

        const card = element('details', 'encode-item encode-season card');
        const header = element('summary', 'encode-item-header');
        const titles = element('div', '');
        titles.append(element('strong', 'encode-name', `${season.title} · Saison ${season.number}`),
            element('p', 'encode-detail', `${count} épisode(s) sur ${season.total} · ${formatSize(size)}`));
        const status = statuses.size === 1 ? episodes[0].status : 'mixte';
        const label = statuses.size === 1 ? LABELS[status] : 'Statuts variés';
        header.append(titles, element('span', 'encode-badge ' + status,
            (complete ? 'Saison complète · ' : 'Saison partielle · ') + label));
        const sorted = [...episodes].sort((a, b) => a.season.episode - b.season.episode);
        const encodable = sorted.filter(f => ENCODABLE.includes(f.status));
        card.append(header);
        if (encodable.length) card.append(encodeControls(encodable, `Encoder la saison (${encodable.length})`));
        card.append(...sorted.map(fileCard));
        card.dataset.key = season.key;
        return card;
    }

    function buildCards(files) {
        const groups = new Map();
        files.forEach(file => {
            const key = file.season ? file.season.key : `${file.folder}/${file.name}`;
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(file);
        });
        const total = group => group.reduce((sum, f) => sum + f.size, 0);
        return [...groups.values()]
            .sort((a, b) => total(b) - total(a))
            .map(group => group.length > 1 ? seasonCard(group) : fileCard(group[0]));
    }

    function render() {
        // Garder ouvertes les saisons dépliées pendant le rafraîchissement
        const opened = new Set([...list.querySelectorAll('details[open]')].map(d => d.dataset.key));
        if (report.scanning) {
            scanStatus.textContent = `Analyse en cours : ${report.done} / ${report.total}`;
        } else if (report.error) {
            scanStatus.textContent = `Échec de l'analyse : ${report.error}`;
        } else {
            scanStatus.textContent = report.finished_at
                ? `Dernière analyse : ${report.finished_at}`
                : 'Aucune analyse complète';
        }
        if (!report.qbittorrent) {
            scanStatus.textContent += ' · qBittorrent injoignable : statut partagé inconnu';
        }
        scanButton.disabled = report.scanning;

        const files = report.files.filter(f => !filter.value || f.status === filter.value);
        const total = files.reduce((sum, f) => sum + f.size, 0);
        const gain = files.filter(f => f.status === 'pret').reduce((sum, f) => sum + (f.gain || 0), 0);
        summary.textContent = `${files.length} fichier(s), ${formatSize(total)}`
            + (gain ? `, gain estimé ${formatSize(gain)}` : '');
        const cards = buildCards(files);
        cards.forEach(card => { if (opened.has(card.dataset.key)) card.open = true; });
        list.replaceChildren(...(files.length
            ? cards
            : [element('p', 'empty-state', 'Aucun fichier pour ce filtre')]));
    }

    function load() {
        clearTimeout(timer);
        fetch('/encode/report')
            .then(response => response.json())
            .then(data => {
                if (!data.success) throw new Error(data.message);
                report = data;
                render();
                if (data.scanning) timer = setTimeout(load, 5000);
            })
            .catch(error => {
                scanStatus.textContent = 'Erreur de chargement';
                console.error('Erreur:', error);
            });
    }

    scanButton.addEventListener('click', function () {
        scanButton.disabled = true;
        fetch('/encode/scan', { method: 'POST', headers: { 'X-CSRFToken': csrfToken } })
            .then(() => setTimeout(load, 500))
            .catch(error => console.error('Erreur:', error));
    });

    filter.addEventListener('change', () => report && render());

    load();
    loadJobs();
});
