function validateUser(username) {
    var csrfToken = document.querySelector('input[name="csrf_token"]').value;
    fetch('/users', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken
        },
        body: JSON.stringify({ username: username, action: 'validate' })
    })
    .then(response => response.json())
    .then(data => {
        if (data.message) {
            alert(data.message);
            location.reload();  // Rafraîchir la page après validation
        } else if (data.error) {
            alert(data.error);
        }
    })
    .catch(error => console.error('Erreur:', error));
}

function deleteUser(username) {
    var csrfToken = document.querySelector('input[name="csrf_token"]').value;
    fetch('/users', {
        method: 'DELETE',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken
        },
        body: JSON.stringify({ username: username })
    })
    .then(response => response.json())
    .then(data => {
        if (data.message) {
            alert(data.message);
            location.reload();  // Rafraîchir la page après suppression
        } else if (data.error) {
            alert(data.error);
        }
    })
    .catch(error => console.error('Erreur:', error));
}

function makeAdmin(username) {
    var csrfToken = document.querySelector('input[name="csrf_token"]').value;
    fetch('/users', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken
        },
        body: JSON.stringify({ username: username, action: 'make_admin' })
    })
    .then(response => response.json())
    .then(data => {
        if (data.message) {
            alert(data.message);
            location.reload();  // Rafraîchir la page après mise à jour
        } else if (data.error) {
            alert(data.error);
        }
    })
    .catch(error => console.error('Erreur:', error));
}

// Délégation : un seul écouteur pour tous les boutons d'action (remplace les onclick inline)
const USER_ACTIONS = {
    validate: validateUser,
    delete: deleteUser,
    admin: makeAdmin
};

document.addEventListener('click', function(event) {
    const button = event.target.closest('button[data-action][data-uid]');
    if (!button) return;
    const action = USER_ACTIONS[button.dataset.action];
    if (action) action(button.dataset.uid);
});