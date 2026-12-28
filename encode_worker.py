"""
Service d'encodage (systemd plex-encode) : exécute la file d'attente, un fichier à la fois.

Chaque encodage tourne dans son propre groupe de processus, ce qui permet de
l'annuler (ffmpeg compris) sans arrêter le service.
"""
import os
import signal
import subprocess
import sys
import time

from static.Controleur import ControleurEncodeJobs as jobs
from static.Controleur.ControleurLog import write_log

POLL_SECONDS = 3


def run_one(job_id):
    job = jobs.get_job(job_id)
    os.makedirs(job['work_dir'], exist_ok=True)
    with open(os.path.join(job['work_dir'], 'encode.log'), 'w', encoding='utf-8') as log:
        process = subprocess.Popen([sys.executable, '-u', os.path.abspath(__file__), '--job', str(job_id)],
                                   stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   start_new_session=True)
        cancelled = False
        while process.poll() is None:
            jobs.heartbeat()
            if not cancelled and jobs.get_job(job_id)['cancel']:
                cancelled = True
                os.killpg(process.pid, signal.SIGTERM)
            time.sleep(POLL_SECONDS)
    jobs.finish(job_id, cancelled)


def main():
    jobs.recover()
    write_log("Service d'encodage démarré")
    while True:
        try:
            jobs.heartbeat()
            job_id = jobs.next_job()
            if job_id:
                run_one(job_id)
                continue
        except Exception as e:
            write_log(f"Service d'encodage : {e}", "ERROR")
        time.sleep(POLL_SECONDS)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--job':
        jobs.run_job(int(sys.argv[2]))
    else:
        main()
