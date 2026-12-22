function showDetails(element) {
    // D'abord, masquer tous les autres détails et retirer la classe
    document.querySelectorAll('.wish-card.details-open').forEach(card => {
        card.classList.remove('details-open');
        const detail = card.querySelector('.wish-details');
        if (detail) {
            detail.classList.remove('show');
        }
    });
    
    const details = element.querySelector('.wish-details');
    const id = element.getAttribute('data-id');
    
    // Si les détails sont déjà chargés, juste les afficher
    if (details.innerHTML.trim() !== '') {
        details.classList.add('show');
        element.classList.add('details-open');
        return;
    }
    
    // Sinon, charger les détails
    fetch(`/wish_details/${id}`)
        .then(response => response.json())
        .then(data => {
            // Construction via le DOM : les valeurs ne sont jamais interprétées comme HTML
            details.replaceChildren(...[
                ['Date de sortie:', data.release_date],
                ['Utilisateur:', data.wishOwner],
                ['Date de la demande:', data.requestDate]
            ].map(([libelle, valeur]) => {
                const p = document.createElement('p');
                const strong = document.createElement('strong');
                strong.textContent = libelle;
                p.append(strong, ` ${valeur ?? ''}`);
                return p;
            }));
            details.classList.add('show');
            element.classList.add('details-open');
        })
        .catch(error => console.error('Erreur:', error));
}

// Branchement des cartes (remplace les onmouseenter / onmouseleave / onclick inline)
document.querySelectorAll('.wish-card').forEach(card => {
    card.addEventListener('mouseenter', () => showDetails(card));
    card.addEventListener('mouseleave', () => hideDetails(card));
    if (card.classList.contains('pending')) {
        card.addEventListener('click', () => validateWish(card));
    }
});

function hideDetails(element) {
    const details = element.querySelector('.wish-details');
    details.classList.remove('show');
    element.classList.remove('details-open');
}

function validateWish(element) {
    const status = element.getAttribute('data-status');
    if (status === 'validated') {
        alert('Cette demande est déjà validée.');
        return;
    }

    const id = element.getAttribute('data-id');
    // Récupérer le token CSRF depuis le DOM
    var csrfToken = document.querySelector('input[name="csrf_token"]').value;
    fetch(`/validate_wish/${id}`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken
        }
    })
    .then(response => response.json())
    .then(data => {
        if (data.success) {
            alert('Demande validée avec succès');
            location.reload();
        } else {
            alert('Erreur lors de la validation de la demande: ' + data.message);
        }
    })
    .catch(error => console.error('Erreur:', error));
}