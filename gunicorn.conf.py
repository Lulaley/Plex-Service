# Configuration Gunicorn chargée automatiquement depuis le dossier de travail
# (WorkingDirectory du service plex-service). Les options passées dans ExecStart
# (-w, -b, --timeout, logs) restent prioritaires sur ce fichier.

# Workers à threads : un flux de suivi de téléchargement (/stream_download, SSE)
# occupe un thread et non plus un worker entier. Avec 4 workers x 8 threads,
# le site reste disponible même avec plusieurs pages de téléchargement ouvertes.
worker_class = "gthread"
threads = 8
