"""
Compare plusieurs réglages x265 sur de courts extraits d'une source.

    python3 essai_reglages.py SOURCE.mkv DOSSIER_DE_SORTIE

La source n'est que lue. Pour chaque réglage : débit vidéo, SSIM, temps de calcul,
et les extraits encodés restent dans le dossier pour les regarder sur la télé.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

import encode_series_v5 as encoder

POSITIONS = (0.2, 0.5, 0.75)  # début, milieu et fin, hors génériques
CIBLES = {'720p': 1200, '1080p': 1500, '4K': 3300}  # kb/s des réglages en 2 passes

# nom, CRF ou None (2 passes au débit cible), remplacements dans les paramètres x265
REGLAGES = [
    ('A_actuel_crf20', 20, {}),
    ('B_crf22', 22, {}),
    ('C_2passes', None, {}),
    ('D_2passes_psy_doux', None, {'psy-rd': '0.75', 'psy-rdoq': '4.00', 'aq-mode': '1'}),
]


def duree(path):
    command = ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', path]
    return float(json.loads(subprocess.run(command, capture_output=True, check=True, text=True).stdout)
                 ['format']['duration'])


def extraire(source, dossier, secondes):
    """Copie les extraits sans les réencoder : ce sont les références de comparaison."""
    total = duree(source)
    extraits = []
    for numero, position in enumerate(POSITIONS, 1):
        extrait = os.path.join(dossier, f'reference_{numero}.mkv')
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', str(int(total * position)), '-i', source,
                        '-t', str(secondes), '-map', '0:v:0', '-c', 'copy', extrait], check=True)
        extraits.append(extrait)
    return extraits


def commandes(reference, sortie, cible, hdr, crf, remplacements):
    """Commande(s) ffmpeg d'un réglage, à partir de celle du script d'encodage."""
    plafond = encoder.PLAFONDS_H265['4K_HDR' if cible > 3000 else '1080p']
    commande, _ = encoder.build_ffmpeg_command(reference, sortie, plafond if crf else cible * 3, hdr)
    commande[-1] = sortie
    commande[1:1] = ['-v', 'error']
    index_params = commande.index('-x265-params') + 1
    for nom, valeur in remplacements.items():
        commande[index_params] = re.sub(rf'{nom}=[^:]+', f'{nom}={valeur}', commande[index_params])
    index_crf = commande.index('-crf')
    if crf:
        commande[index_crf + 1] = str(crf)
        return [commande]

    commande[index_crf:index_crf + 2] = ['-b:v', f'{cible}k']
    index_params = commande.index('-x265-params') + 1
    stats = sortie + '.stats'
    passes = []
    for numero in (1, 2):
        passe = list(commande)
        passe[index_params] += f':pass={numero}:stats={stats}'
        if numero == 1:
            passe[-1:] = ['-f', 'null', '-']
        passes.append(passe)
    return passes


def ssim(encode, reference):
    filtre = ('[0:v]setpts=PTS-STARTPTS[a];'
              '[1:v]setpts=PTS-STARTPTS,format=yuv420p10le[b];[a][b]ssim')
    sortie = subprocess.run(['ffmpeg', '-v', 'info', '-i', encode, '-i', reference,
                             '-lavfi', filtre, '-f', 'null', '-'], capture_output=True, text=True).stderr
    trouve = re.search(r'All:([\d.]+)', sortie)
    return float(trouve.group(1)) if trouve else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('dossier')
    parser.add_argument('--secondes', type=int, default=60, help="durée de chaque extrait")
    args = parser.parse_args()

    resolution, _ = encoder.get_video_resolution(args.source)
    if resolution not in CIBLES:
        sys.exit(f"Essai prévu pour le 720p, le 1080p et la 4K, pas pour : {resolution}")
    cible = CIBLES[resolution]
    hdr, _, _ = encoder.get_hdr_metadata(args.source)
    os.makedirs(args.dossier, exist_ok=True)
    extraits = extraire(args.source, args.dossier, args.secondes)

    print(f"Source {resolution}, cible des réglages en 2 passes : {cible} kb/s\n", flush=True)
    print(f"{'réglage':22} {'vidéo kb/s':>10} {'SSIM':>8} {'minutes':>8}", flush=True)
    for nom, crf, remplacements in REGLAGES:
        octets = secondes = 0
        notes = []
        depart = time.time()
        for numero, reference in enumerate(extraits, 1):
            sortie = os.path.join(args.dossier, f'{nom}_{numero}.mkv')
            for commande in commandes(reference, sortie, cible, hdr, crf, remplacements):
                subprocess.run(commande, check=True)
            octets += os.path.getsize(sortie)
            secondes += duree(sortie)
        minutes = (time.time() - depart) / 60  # avant le calcul du SSIM
        for numero, reference in enumerate(extraits, 1):
            notes.append(ssim(os.path.join(args.dossier, f'{nom}_{numero}.mkv'), reference))
        note = f"{sum(notes) / len(notes):.4f}" if all(notes) else '?'
        print(f"{nom:22} {octets * 8 / secondes / 1000:>10.0f} {note:>8} {minutes:>8.0f}", flush=True)


if __name__ == '__main__':
    main()
