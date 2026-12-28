document.addEventListener('DOMContentLoaded', function () {
    const scanButton = document.getElementById('scan-button');
    const filter = document.getElementById('status-filter');
    const scanStatus = document.getElementById('scan-status');
    const summary = document.getElementById('encode-summary');
    const list = document.getElementById('encode-list');
    const csrfToken = document.getElementById('csrf-token').value;

    const LABELS = {
        pret: 'Prêt',
        a_verifier: 'Source déjà compressée',
        partage: 'Partagé',
        deja_encode: 'Déjà encodé',
        gain_faible: 'Gain faible',
        sortie_presente: 'Version x265 présente',
        inconnu: 'Inconnu'
    };

    let report = null;
    let timer = null;

    const formatSize = bytes => (bytes / 1e9).toFixed(1) + ' Go';

    function element(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function fileCard(file) {
        const card = element('div', 'encode-item card');
        const header = element('div', 'encode-item-header');
        header.append(element('strong', 'encode-name', file.name),
            element('span', 'encode-badge ' + file.status, LABELS[file.status]));
        const bitrate = file.video_mbps ? ` · vidéo ${file.video_mbps} Mbit/s` : '';
        const gain = file.status === 'pret' && file.gain ? ` · gain estimé ${formatSize(file.gain)}` : '';
        card.append(header,
            element('p', 'encode-detail', `${formatSize(file.size)} · ${file.resolution}${bitrate}${gain}`),
            element('p', 'encode-detail', file.folder),
            element('p', 'encode-detail', `Sortie : ${file.output}`));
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
        card.append(header, ...sorted.map(fileCard));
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
});
