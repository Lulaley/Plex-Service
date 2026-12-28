"""
Service d'encodage (systemd plex-encode) : exécute la file d'attente.

x265 n'occupe qu'une dizaine de cœurs par fichier en 1080p : plusieurs encodages tournent
en parallèle, 2 par défaut, réglable par [ENCODE] parallel dans config.ini. Un fichier 4K
tourne toujours seul.

Chaque encodage tourne dans son propre groupe de processus, ce qui permet de
l'annuler (ffmpeg compris) sans arrêter le service.
"""
import os
import signal
import subprocess
import sys
import time

from blazeone_upload_v4 import read_config
from static.Controleur import ControleurEncodeJobs as jobs
from static.Controleur.ControleurLog import write_log

POLL_SECONDS = 3
DEFAULT_PARALLEL = 2
MAX_PARALLEL = 8


def parallel_jobs():
    """Nombre d'encodages simultanés, relu à chaque tour : pas besoin de redémarrer."""
    try:
        value = int(read_config('ENCODE', 'parallel') or DEFAULT_PARALLEL)
    except ValueError:
        value = DEFAULT_PARALLEL
    return max(1, min(value, MAX_PARALLEL))


class Encoding:
    """Un travail en cours dans son propre processus."""

    def __init__(self, job_id):
        job = jobs.get_job(job_id)
        os.makedirs(job['work_dir'], exist_ok=True)
        self.job_id = job_id
        self.heavy = jobs.is_4k(job_id)
        self.cancelled = False
        self.log = open(os.path.join(job['work_dir'], 'encode.log'), 'w', encoding='utf-8')
        self.process = subprocess.Popen(
            [sys.executable, '-u', os.path.abspath(__file__), '--job', str(job_id)],
            stdout=self.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)

    def check(self):
        """Traite l'annulation. Retourne False quand le processus est terminé."""
        if self.process.poll() is None:
            if not self.cancelled and jobs.get_job(self.job_id)['cancel']:
                self.cancelled = True
                os.killpg(self.process.pid, signal.SIGTERM)
            return True
        self.log.close()
        jobs.finish(self.job_id, self.cancelled)
        return False


def tick(running):
    """Un tour de boucle : suit les encodages en cours et remplit les places libres."""
    jobs.heartbeat()
    running[:] = [encoding for encoding in running if encoding.check()]
    while len(running) < parallel_jobs():
        waiting = jobs.peek_job()
        # La 4K tourne seule : on attend qu'une place exclusive se libère, sans changer l'ordre
        if not waiting or (running and (jobs.is_4k(waiting) or any(e.heavy for e in running))):
            break
        job_id = jobs.next_job()
        if not job_id:
            break
        try:
            running.append(Encoding(job_id))
        except Exception as e:
            write_log(f"Lancement de l'encodage {job_id} impossible : {e}", "ERROR")
            jobs.finish(job_id, False)


def main():
    jobs.recover()
    write_log(f"Service d'encodage démarré, {parallel_jobs()} en parallèle")
    running = []
    while True:
        try:
            tick(running)
        except Exception as e:
            write_log(f"Service d'encodage : {e}", "ERROR")
        time.sleep(POLL_SECONDS)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--job':
        jobs.run_job(int(sys.argv[2]))
    else:
        main()
