// Délai après la dernière frappe avant d'interroger TMDB
const SEARCH_DEBOUNCE_MS = 300;
let searchTimer = null;
let searchController = null;

document.getElementById('search-input').addEventListener('input', function() {
    const query = this.value.trim();

    // Annuler la recherche planifiée et la requête en cours
    clearTimeout(searchTimer);
    if (searchController) {
        searchController.abort();
        searchController = null;
    }

    if (query.length < 3) {
        document.getElementById('results').innerHTML = '';
        return;
    }

    searchTimer = setTimeout(() => runSearch(query), SEARCH_DEBOUNCE_MS);
});

function runSearch(query) {
    searchController = new AbortController();

    fetch(`/search_tmdb?query=${encodeURIComponent(query)}`, { signal: searchController.signal })
        .then(response => response.json())
        .then(data => {
            const resultsDiv = document.getElementById('results');
            resultsDiv.innerHTML = '';

            if (data.movies.length > 0) {
                resultsDiv.appendChild(createResultSection('Films', data.movies.map(movie =>
                    createResultItem(movie.title, movie.release_date, movie.overview, movie.poster_path, 'movie')
                )));
            }

            if (data.tv_shows.length > 0) {
                resultsDiv.appendChild(createResultSection('Séries', data.tv_shows.map(tvShow =>
                    createResultItem(tvShow.name, tvShow.first_air_date, tvShow.overview, tvShow.poster_path, 'series')
                )));
            }
        })
        .catch(error => {
            // Une requête annulée par une frappe plus récente n'est pas une erreur
            if (error.name !== 'AbortError') {
                console.error('Erreur:', error);
            }
        });
}

function createResultSection(titre, items) {
    const section = document.createElement('div');
    const h2 = document.createElement('h2');
    h2.textContent = titre;
    section.appendChild(h2);
    items.forEach(item => section.appendChild(item));
    return section;
}

// Construit une carte de résultat via le DOM : les données TMDB ne sont jamais interprétées comme HTML
function createResultItem(title, date, overview, posterPath, type) {
    const item = document.createElement('div');
    item.classList.add('result-item');

    if (posterPath) {
        const img = document.createElement('img');
        img.src = `https://image.tmdb.org/t/p/w500${posterPath}`;
        img.alt = title || '';
        img.loading = 'lazy';
        item.appendChild(img);
    }

    const content = document.createElement('div');

    const titreP = document.createElement('p');
    const strong = document.createElement('strong');
    strong.textContent = title || '';
    titreP.appendChild(strong);
    if (date) {
        titreP.appendChild(document.createTextNode(` (${date})`));
    }

    const resumeP = document.createElement('p');
    resumeP.textContent = overview || '';

    const button = document.createElement('button');
    button.className = 'request-button';
    button.textContent = 'Demander';
    button.addEventListener('click', () => createWish(title, type));

    content.append(titreP, resumeP, button);
    item.appendChild(content);
    return item;
}

function createWish(title, type) {
    var csrfToken = document.querySelector('input[name="csrf_token"]').value;
    fetch('/create_wish', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken
        },
        body: JSON.stringify({ title: title, type: type })
    })
    .then(response => response.json())
    .then(data => {
        if (data.success) {
            alert('Demande créée avec succès');
        } else {
            alert('Erreur lors de la création de la demande');
        }
    })
    .catch(error => console.error('Erreur:', error));
}