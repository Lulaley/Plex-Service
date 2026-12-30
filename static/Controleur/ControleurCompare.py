"""
Comparaison d'un encodage avec sa source, avant validation.

Vidéo : SSIM sur des extraits répartis (d'après ssim.sh), et une image de
chaque fichier à l'endroit le plus faible.
Audio : pistes copiées vérifiées à l'identique, pistes converties mesurées (SDR)
avec un extrait à écouter de chaque côté.

Notes perceptuelles, facultatives, activées par config.ini :
    [ENCODE] vmaf_ffmpeg = chemin d'un ffmpeg compilé avec libvmaf (VMAF et HDR-VMAF)
    [ENCODE] cvvdp = chemin de la commande ColorVideoVDP

Les images sont toujours appariées par leur numéro et jamais par leur horodatage :
un écart d'une milliseconde entre les deux fichiers suffit à les décaler d'une image.
"""
import json
import os
import re
import subprocess

from static.Controleur.ControleurConf import ControleurConf
from static.Controleur.ControleurLog import write_log

EXTRACTS = 70
CVVDP_EXTRACTS = 10
CVVDP_SECONDS = 5
# Étiquettes exigées par le modèle HDR-VMAF
HDR_TAGS = 'setparams=range=tv:color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc'
EXTRACT_SECONDS = 10
AUDIO_EXTRACTS = 5
# L'encodeur (E)AC3 de ffmpeg retarde le son de 256 échantillons (5 ms) : sans recalage,
# la comparaison échantillon par échantillon donne un SDR négatif sur un son intact
AC3_DELAY = 256
# Fichiers d'aperçu écrits dans le dossier de travail
SAMPLES = ('source.png', 'encoded.png', 'source.flac', 'encoded.flac')


def _ffmpeg(*args):
    return subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', *args], capture_output=True, text=True)


def _probe(path):
    command = ['ffprobe', '-v', 'error', '-show_entries',
               'stream=codec_type,codec_name,channels,width,height,r_frame_rate,color_transfer'
               ':stream_tags=language:format=duration', '-of', 'json', path]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)


def _image_filter(path):
    """Force BT.709 sur une vidéo HD sans étiquette de couleur.

    Sinon ffmpeg la convertit en image avec BT.601, et les couleurs diffèrent de l'encodé.
    L'image reçoit aussi les étiquettes BT.709 de l'encodé : sans elles, le navigateur
    affiche les deux avec des courbes de luminosité différentes.
    """
    command = ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
               '-show_entries', 'stream=color_space,height', '-of', 'json', path]
    streams = json.loads(subprocess.run(command, capture_output=True, text=True).stdout or '{}').get('streams')
    stream = streams[0] if streams else {}
    if stream.get('color_space', 'unknown') == 'unknown' and stream.get('height', 0) >= 720:
        return ['-vf', 'scale=in_color_matrix=bt709,format=rgb48be,'
                       'setparams=color_primaries=bt709:color_trc=bt709']
    return []


def _starts(duration, count, length):
    """Débuts d'extraits répartis sur toute la durée."""
    count = max(1, min(count, int(duration // length)))
    if count == 1:
        return [0]
    return [int((duration - length) * i / (count - 1)) for i in range(count)]


def _frames(fps):
    """Filtre qui date chaque image d'après son numéro."""
    return f'settb=AVTB,setpts=N/({fps})/TB'


def _seek(start, fps):
    """Point de découpe placé entre deux images, pour prendre la même dans les deux fichiers."""
    num, _, den = fps.partition('/')
    rate = float(num) / float(den or 1)
    return f'{max(int(start * rate) - 0.5, 0) / rate:.4f}'


def video_quality(source, encoded, duration, fps, progress=None):
    """SSIM moyen et minimal, ou None si aucun extrait n'est mesurable."""
    graph = (f'[0:v:0]format=yuv420p10le,{_frames(fps)}[a];'
             f'[1:v:0]format=yuv420p10le,{_frames(fps)}[b];[a][b]ssim')
    starts = _starts(duration, EXTRACTS, EXTRACT_SECONDS)
    scores = []
    for index, start in enumerate(starts, 1):
        if progress:
            progress(f'comparaison vidéo {index}/{len(starts)}')
        result = _ffmpeg('-ss', _seek(start, fps), '-t', str(EXTRACT_SECONDS), '-i', source,
                         '-ss', _seek(start, fps), '-t', str(EXTRACT_SECONDS), '-i', encoded,
                         '-lavfi', graph, '-f', 'null', '-')
        found = re.findall(r'All:([\d.]+)', result.stderr)
        if found:
            scores.append((float(found[-1]), start))
    if not scores:
        return None
    worst, at = min(scores)
    return {'mean': round(sum(s for s, _ in scores) / len(scores), 4), 'min': round(worst, 4),
            'min_at': at, 'extracts': len(scores)}


def _copied_identical(source, encoded, index):
    """Vrai si les paquets de la piste audio sont les mêmes des deux côtés."""
    hashes = [_ffmpeg('-v', 'error', '-i', path, '-map', f'0:a:{index}', '-c', 'copy',
                      '-f', 'hash', '-hash', 'md5', '-').stdout.strip() for path in (source, encoded)]
    return bool(hashes[0]) and hashes[0] == hashes[1]


def _audio_sdr(source, encoded, index, duration, channels, delay=0):
    """Rapport signal / distorsion moyen (dB) d'une piste convertie, ou None."""
    layout = 'stereo' if channels <= 2 else '5.1'
    graph = (f'[0:a:{index}]aresample=48000,aformat=sample_fmts=fltp:channel_layouts={layout}[a];'
             f'[1:a:{index}]aresample=48000,aformat=sample_fmts=fltp:channel_layouts={layout},'
             f'atrim=start_sample={delay},asetpts=PTS-STARTPTS[b];[a][b]asdr')
    values = []
    for start in _starts(duration, AUDIO_EXTRACTS, EXTRACT_SECONDS):
        result = _ffmpeg('-ss', str(start), '-t', str(EXTRACT_SECONDS), '-i', source,
                         '-ss', str(start), '-t', str(EXTRACT_SECONDS), '-i', encoded,
                         '-filter_complex', graph, '-f', 'null', '-')
        values += [float(v) for v in re.findall(r'SDR ch\d+: (-?\d+(?:\.\d+)?) dB', result.stderr)]
    return round(sum(values) / len(values), 1) if values else None


def audio_tracks(source, encoded, source_streams, encoded_streams, duration, work_dir):
    """Compare les pistes audio deux à deux (même ordre dans les deux fichiers)."""
    before = [s for s in source_streams if s['codec_type'] == 'audio']
    after = [s for s in encoded_streams if s['codec_type'] == 'audio']
    tracks, sample_written = [], False
    for index, (old, new) in enumerate(zip(before, after)):
        converted = old['codec_name'] != new['codec_name']
        track = {'language': (old.get('tags') or {}).get('language', '?'),
                 'source': f"{old['codec_name']} {old.get('channels')}ch",
                 'encoded': f"{new['codec_name']} {new.get('channels')}ch",
                 'converted': converted, 'identical': None, 'sdr': None}
        if converted:
            delay = AC3_DELAY if new['codec_name'] in ('ac3', 'eac3') else 0
            track['sdr'] = _audio_sdr(source, encoded, index, duration, new.get('channels') or 2, delay)
            if not sample_written:  # un extrait à écouter pour la première piste convertie
                for path, name in ((source, 'source.flac'), (encoded, 'encoded.flac')):
                    _ffmpeg('-y', '-ss', str(int(duration / 3)), '-t', '20', '-i', path,
                            '-map', f'0:a:{index}', '-c:a', 'flac', os.path.join(work_dir, name))
                sample_written = True
        else:
            track['identical'] = _copied_identical(source, encoded, index)
        tracks.append(track)
    return tracks


def vmaf_score(source, encoded, picture, fps, progress=None):
    """VMAF du film entier (une image sur 10, sur 30 en 4K), ou None si non configuré."""
    binary = ControleurConf().get_config('ENCODE', 'vmaf_ffmpeg', fallback='')
    if not binary:
        return None
    if progress:
        progress('note VMAF')
    hdr = picture.get('color_transfer') == 'smpte2084'
    uhd = picture.get('width', 0) >= 3200 or picture.get('height', 0) >= 2000
    if hdr:
        model = 'hdr_vmaf_v1.1.8_3d0h_2160' if uhd else 'hdr_vmaf_v1.1.8_3d0h'
    else:
        model = 'vmaf_4k_v0.6.1' if uhd else 'vmaf_v0.6.1'
    prepare = f'format=yuv420p10le,{HDR_TAGS + "," if hdr else ""}{_frames(fps)}'
    graph = (f'[0:v:0]{prepare}[d];[1:v:0]{prepare}[r];'
             f'[d][r]libvmaf=model=version={model}:n_threads=8:n_subsample={30 if uhd else 10}')
    result = subprocess.run([binary, '-hide_banner', '-nostdin', '-nostats', '-i', encoded, '-i', source,
                             '-lavfi', graph, '-f', 'null', '-'], capture_output=True, text=True)
    found = re.findall(r'VMAF score: ([\d.]+)', result.stderr)
    if not found:
        write_log(f"VMAF impossible pour {encoded}: {result.stderr[-300:]}", "WARNING")
        return None
    return {'score': round(float(found[-1]), 1), 'name': 'HDR-VMAF' if hdr else 'VMAF'}


def cvvdp_score(source, encoded, work_dir, duration, picture, fps, progress=None):
    """ColorVideoVDP (JOD, sur 10) d'extraits répartis, ou None si non configuré."""
    binary = ControleurConf().get_config('ENCODE', 'cvvdp', fallback='')
    if not binary:
        return None
    if picture.get('color_transfer') == 'smpte2084':
        display = 'standard_hdr_pq'
    else:
        display = 'standard_4k' if picture.get('width', 0) >= 3200 else 'standard_fhd'
    reference, test = (os.path.join(work_dir, name) for name in ('cvvdp_ref.mkv', 'cvvdp_test.mkv'))
    num, _, den = fps.partition('/')
    frames = str(int(CVVDP_SECONDS * float(num) / float(den or 1)))
    starts = _starts(duration, CVVDP_EXTRACTS, CVVDP_SECONDS)
    scores = []
    try:
        for index, start in enumerate(starts, 1):
            if progress:
                progress(f'note ColorVideoVDP {index}/{len(starts)}')
            for path, extract in ((source, reference), (encoded, test)):
                _ffmpeg('-y', '-ss', _seek(start, fps), '-i', path, '-map', '0:v:0', '-vf', _frames(fps),
                        '-r', fps, '-frames:v', frames, '-c:v', 'ffv1', extract)
            # 100 images : les extraits en ont au moins 115, et la fin se lit mal
            result = subprocess.run([binary, '--test', test, '--ref', reference, '--display', display,
                                     '--nframes', '100'], capture_output=True, text=True)
            found = re.findall(r'cvvdp=([\d.]+)', result.stdout + result.stderr)
            if not found:
                write_log(f"ColorVideoVDP impossible pour {encoded}: {result.stderr[-300:]}", "WARNING")
                return None
            scores.append((float(found[-1]), start))
    finally:
        for extract in (reference, test):
            if os.path.exists(extract):
                os.remove(extract)
    if not scores:
        return None
    worst, at = min(scores)
    return {'mean': round(sum(s for s, _ in scores) / len(scores), 2), 'min': round(worst, 2),
            'min_at': at, 'extracts': len(scores)}


def _optional(measure, *args):
    """Une note qui échoue ne doit pas faire perdre le reste de la comparaison."""
    try:
        return measure(*args)
    except Exception as e:
        write_log(f"{measure.__name__} : {e}", "WARNING")
        return None


def compare(source, encoded, work_dir, progress=None):
    """Rapport complet : {'video': ..., 'audio': [...], 'samples': [...]}."""
    before, after = _probe(source), _probe(encoded)
    duration = float(before['format']['duration'])
    picture = next(s for s in before['streams'] if s['codec_type'] == 'video')
    fps = picture['r_frame_rate']
    video = video_quality(source, encoded, duration, fps, progress)
    if video:
        for path, name in ((source, 'source.png'), (encoded, 'encoded.png')):
            _ffmpeg('-y', '-ss', _seek(video['min_at'] + EXTRACT_SECONDS // 2, fps), '-i', path,
                    *_image_filter(path), '-frames:v', '1', os.path.join(work_dir, name))
    if progress:
        progress('comparaison audio')
    audio = audio_tracks(source, encoded, before['streams'], after['streams'], duration, work_dir)
    cvvdp = _optional(cvvdp_score, source, encoded, work_dir, duration, picture, fps, progress)
    vmaf = _optional(vmaf_score, source, encoded, picture, fps, progress)
    return {'video': video, 'audio': audio, 'cvvdp': cvvdp, 'vmaf': vmaf,
            'samples': [n for n in SAMPLES if os.path.isfile(os.path.join(work_dir, n))]}
