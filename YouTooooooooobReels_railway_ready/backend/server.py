
from flask import Flask, request, jsonify, send_file, send_from_directory, abort
import os, subprocess, uuid, shlex, math, tempfile
from pathlib import Path

app = Flask(__name__, static_folder='../frontend', static_url_path='/')

WORK = 'work'
os.makedirs(WORK, exist_ok=True)

PASSWORD = os.environ.get('PRIVATE_PASSWORD', '12345')
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY')  # optional for transcription

def run(cmd):
    print("> RUN:", cmd)
    res = subprocess.run(cmd, shell=True)
    if res.returncode != 0:
        raise RuntimeError(f'Command failed: {cmd} (rc={res.returncode})')

def get_direct_url(youtube_url):
    # use yt-dlp -g to get direct media URL (video+audio or muxed)
    out = subprocess.check_output(['yt-dlp', '-g', youtube_url]).decode().strip().splitlines()
    # prefer the first URL (usually muxed or video stream)
    if not out:
        raise RuntimeError('yt-dlp failed to extract media URL')
    return out[0]

@app.route('/api/process', methods=['POST'])
def process():
    data = request.json or {}
    if data.get('password') != PASSWORD:
        return jsonify({'error': 'wrong password'}), 401
    url = data.get('youtube')
    if not url:
        return jsonify({'error': 'no url provided'}), 400
    try:
        seconds = int(data.get('seconds', 10))
        clips = int(data.get('clips', 3))
    except:
        return jsonify({'error': 'invalid seconds/clips'}), 400
    burn_subs = bool(data.get('burn_subs', False))
    transcribe = bool(data.get('transcribe', False))

    job = str(uuid.uuid4())
    outdir = os.path.join(WORK, job)
    os.makedirs(outdir, exist_ok=True)

    # get direct media URL (no full download)
    try:
        media_url = get_direct_url(url)
    except Exception as e:
        return jsonify({'error': 'yt-dlp failed: ' + str(e)}), 500

    # get duration via ffprobe (from URL)
    try:
        probe = subprocess.check_output([
            'ffprobe','-v','error','-show_entries','format=duration',
            '-of','default=noprint_wrappers=1:nokey=1', media_url
        ])
        duration = float(probe.decode().strip())
    except Exception:
        # fallback: assume long video, but we still compute based on clips
        duration = clips * seconds * 1.0

    step = max(1, duration / clips)

    clip_urls = []
    for i in range(clips):
        start = int(i * step)
        length = seconds
        out_clip = os.path.join(outdir, f'clip{i}.mp4')
        # stream-trim from media_url and transcode/crop to 9:16 (1080x1920)
        # ffmpeg reads from URL, seeks with -ss before -i for faster start (may be less accurate)
        # We'll use -ss before -i for performance and then scale/crop
        vf = "scale=1080:-2, crop=1080:1920"
        cmd = (
            f"ffmpeg -y -ss {start} -t {length} -i {shlex.quote(media_url)} "
            f"-vf \"{vf}\" -c:v libx264 -preset veryfast -crf 23 -c:a aac -movflags +faststart {shlex.quote(out_clip)}"
        )
        try:
            run(cmd)
        except Exception as e:
            return jsonify({'error': f'ffmpeg failed for clip {i}: {e}'}), 500

        # optional transcription using OpenAI Whisper via API (if key set and user requested)
        if transcribe and OPENAI_API_KEY:
            try:
                import openai, io
                openai.api_key = OPENAI_API_KEY
                with open(out_clip, 'rb') as f:
                    # send file to transcription endpoint
                    res = openai.Audio.transcriptions.create(file=f, model='whisper-1')
                    text = res.get('text','')
                # write simple srt (one line)
                srt_path = os.path.join(outdir, f'clip{i}.srt')
                with open(srt_path, 'w', encoding='utf-8') as srtf:
                    srtf.write("1\n00:00:00,000 --> 00:00:10,000\n" + text + "\n")
                if burn_subs:
                    burnt = os.path.join(outdir, f'clip{i}_sub.mp4')
                    run(f"ffmpeg -y -i {shlex.quote(out_clip)} -vf \"subtitles={shlex.quote(srt_path)}:force_style='FontName=Arial,Fontsize=36'\" -c:v libx264 -c:a aac {shlex.quote(burnt)}")
                    os.replace(burnt, out_clip)
            except Exception as e:
                print('transcription warning:', e)

        clip_urls.append(f'/api/download/{job}/clip{i}.mp4')

    return jsonify({'clips': clip_urls, 'job': job})

@app.route('/api/download/<job>/clip<int:i>.mp4')
def download_clip(job, i):
    folder = os.path.join(WORK, job)
    path = os.path.join(folder, f'clip{i}.mp4')
    if not os.path.exists(path):
        return jsonify({'error': 'not found'}), 404
    return send_file(path, as_attachment=True)

@app.route('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)
