document.addEventListener('DOMContentLoaded', function () {
    const scanButton = document.getElementById('scan-button');
    const filter = document.getElementById('status-filter');
    const scanStatus = document.getElementById('scan-status');
    const summary = document.getElementById('encode-summary');
    const list = document.getElementById('encode-list');
    const csrfToken = document.getElementById('csrf-token').value;

    const LABELS = {
        pret: 'Prêt',
        a_verifier: 'À vérifier',
        partage: 'Partagé',
        deja_encode: 'Déjà encodé',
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
        const bitrate = file.bitrate ? ` · ${file.bitrate} Mbit/s` : '';
        card.append(header,
            element('p', 'encode-detail', `${formatSize(file.size)} · ${file.resolution}${bitrate}`),
            element('p', 'encode-detail', file.folder),
            element('p', 'encode-detail', `Sortie : ${file.output}`));
        return card;
    }

    function render() {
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
        summary.textContent = `${files.length} fichier(s), ${formatSize(total)}`;
        list.replaceChildren(...(files.length
            ? files.map(fileCard)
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
