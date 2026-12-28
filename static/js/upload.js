document.addEventListener('DOMContentLoaded', function () {
    const byId = id => document.getElementById(id);
    const csrfToken = byId('csrf-token').value;
    const status = byId('upload-status');
    const previewButton = byId('preview-button');
    const createButton = byId('create-button');
    let selected = null;
    let timer = null;

    function element(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function request(url, body) {
        const options = body === undefined ? {} : {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
            body: JSON.stringify(body)
        };
        return fetch(url, options)
            .then(response => response.json())
            .then(data => {
                if (!data.success) throw new Error(data.message || data.error || 'Erreur');
                return data;
            });
    }

    function formData() {
        return {
            path: selected,
            work_type: byId('work-type').value,
            source: byId('source').value,
            hardcoded_subs: byId('hardcoded-subs').value,
            tmdb_id: byId('tmdb-id').value,
            origin: byId('origin').value,
            release: byId('release').value
        };
    }

    function select(path) {
        selected = path;
        byId('selected-path').textContent = path;
        byId('release').value = '';
        byId('origin').value = '';
        byId('preview').replaceChildren();
        previewButton.disabled = false;
        createButton.disabled = true;
    }

    function open(path) {
        request('/upload/browse' + (path ? '?path=' + encodeURIComponent(path) : ''))
            .then(data => {
                byId('current-path').textContent = data.path || 'Dossiers médias';
                const rows = [];
                if (data.path) {
                    const back = element('button', 'browser-entry', '⬆ Retour');
                    back.addEventListener('click', () => open(data.parent));
                    rows.push(back);
                }
                data.entries.forEach(entry => {
                    const row = element('div', 'browser-row');
                    const name = element('button', 'browser-entry', (entry.folder ? '📁 ' : '🎬 ') + entry.name);
                    name.addEventListener('click', () => entry.folder ? open(entry.path) : select(entry.path));
                    row.append(name);
                    if (entry.folder && data.path) {
                        const choose = element('button', 'browser-choose', 'Choisir ce dossier');
                        choose.addEventListener('click', () => select(entry.path));
                        row.append(choose);
                    }
                    rows.push(row);
                });
                byId('browser').replaceChildren(...rows);
            })
            .catch(error => { status.textContent = error.message; });
    }

    function presentationBoxes(data) {
        const boxes = element('div', '');
        boxes.append(presentationBox(data.html, 'HTML'), presentationBox(data.bbcode, 'BBCode'));
        return boxes;
    }

    function presentationBox(text, format) {
        const box = element('div', 'bbcode');
        const area = element('textarea', '');
        area.value = text;
        area.rows = 10;
        area.setAttribute('aria-label', `Présentation ${format}`);
        const copy = element('button', 'upload-button secondary', `Copier le ${format}`);
        copy.addEventListener('click', () => {
            navigator.clipboard.writeText(area.value).then(() => { copy.textContent = 'Copié'; });
        });
        box.append(area, copy);
        return box;
    }

    function showPreview(data) {
        const list = element('ul', 'preview-files');
        data.files.forEach(file => list.append(element('li', '', `${file.source} → ${file.target}`)));
        byId('release').value = data.release;
        const warnings = element('ul', 'preview-warnings');
        data.warnings.forEach(text => warnings.append(element('li', '', '⚠️ ' + text)));
        byId('preview').replaceChildren(
            warnings,
            element('p', '', `Fiche TMDB : ${data.title} · ${(data.size / 1e9).toFixed(1)} Go`),
            element('p', 'upload-muted', `${data.files.length} fichier(s) dans la release`),
            list, presentationBoxes(data));
    }

    previewButton.addEventListener('click', function () {
        status.textContent = 'Analyse en cours…';
        previewButton.disabled = true;
        request('/upload/preview', formData())
            .then(data => {
                showPreview(data);
                status.textContent = '';
                createButton.disabled = false;
            })
            .catch(error => { status.textContent = error.message; })
            .finally(() => { previewButton.disabled = false; });
    });

    // Tout changement du formulaire oblige à refaire l'aperçu avant de créer
    document.querySelector('.upload-form').addEventListener('input', () => { createButton.disabled = true; });

    createButton.addEventListener('click', function () {
        createButton.disabled = true;
        status.textContent = 'Création lancée…';
        request('/upload/create', formData())
            .then(() => loadReleases())
            .catch(error => { status.textContent = error.message; });
    });

    function releaseCard(release) {
        const card = element('div', 'release');
        const labels = { ready: 'Prête', running: 'En cours…', error: 'Échec' };
        card.append(element('strong', '', release.name),
            element('p', 'upload-muted', `${labels[release.status] || release.status}`
                + (release.error ? ` : ${release.error}` : '')));
        if (release.status !== 'ready') return card;

        const actions = element('div', 'upload-actions');
        [['torrent', 'Télécharger le .torrent'], ['nfo', 'Télécharger le NFO']].forEach(([kind, label]) => {
            const link = element('a', 'upload-button', label);
            link.href = `/upload/file/${encodeURIComponent(release.name)}/${kind}`;
            actions.append(link);
        });
        const seed = element('button', 'upload-button secondary', 'Démarrer le seed');
        seed.addEventListener('click', () => {
            if (!confirm('La release est-elle déjà envoyée sur le tracker ?')) return;
            seed.disabled = true;
            request('/upload/seed', { name: release.name })
                .then(data => { seed.textContent = data.message; })
                .catch(error => { seed.disabled = false; alert(error.message); });
        });
        actions.append(seed);

        const details = element('details', '');
        details.append(element('summary', '', 'Présentation'),
            presentationBoxes({ html: release.html || '', bbcode: release.bbcode || '' }));
        card.append(actions, element('p', 'upload-muted', `Données : ${release.folder}`), details);
        return card;
    }

    function loadReleases() {
        clearTimeout(timer);
        request('/upload/releases')
            .then(data => {
                const running = data.releases.some(r => r.status === 'running');
                byId('releases').replaceChildren(...(data.releases.length
                    ? data.releases.map(releaseCard)
                    : [element('p', 'empty-state', 'Aucune release préparée')]));
                if (running) {
                    timer = setTimeout(loadReleases, 5000);
                } else if (status.textContent === 'Création lancée…') {
                    status.textContent = 'Terminé, voir ci-dessous';
                }
            })
            .catch(error => { status.textContent = error.message; });
    }

    // Encodages du site : un clic préremplit le formulaire
    function loadEncoded() {
        request('/upload/encoded')
            .then(data => {
                const rows = data.entries.map(entry => {
                    const row = element('div', 'encoded-row');
                    const count = entry.total > 1 || entry.encoded > 1
                        ? `${entry.encoded} épisode(s) encodé(s) sur ${entry.total}` : 'Film';
                    const text = element('div', '');
                    text.append(element('strong', '', entry.label), element('p', 'upload-muted', count));
                    const prepare = element('button', 'upload-button secondary', 'Préparer');
                    prepare.addEventListener('click', () => {
                        select(entry.path);
                        byId('work-type').value = '1';
                        byId('origin').value = entry.origin;
                        previewButton.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    });
                    row.append(text, prepare);
                    return row;
                });
                byId('encoded').replaceChildren(...(rows.length ? rows
                    : [element('p', 'empty-state', 'Aucun encodage testé ou validé pour le moment')]));
            })
            .catch(error => { byId('encoded').textContent = error.message; });
    }

    loadEncoded();
    open();
    loadReleases();
});
