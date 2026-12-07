"""Bounded local media tools. Only the runtime passes paths to FFmpeg."""
import os
import subprocess


def ffmpeg(path, *options):
    cmd = [os.getenv("FFMPEG", "ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error",
           "-xerror", "-protocol_whitelist", "file,pipe", "-format_whitelist",
           "mov,mp4,m4a,3gp,3g2,mj2,image2,png_pipe,jpeg_pipe,webp_pipe",
           "-i", str(path), "-map", "0:v:0", *options]
    proc = subprocess.run(cmd, capture_output=True, timeout=90)
    if proc.returncode or not proc.stdout:
        raise ValueError("Media could not be decoded at the requested timestamp")
    return proc.stdout


def duration(path):
    # Require a decodable video stream and use its decoded clock, not container claims.
    progress = ffmpeg(path, "-progress", "pipe:1", "-an", "-f", "null", "-")
    times = [int(l.split(b"=")[1]) for l in progress.splitlines()
             if l.startswith(b"out_time_us=") and l.split(b"=")[1].isdigit()]
    if not times or max(times) <= 0:
        raise ValueError("No video duration")
    return max(times) / 1_000_000


def check_references(refs, assets, paths):
    """Validate H3 reference media before reserving a paid request."""
    total = 0
    for rid in refs:
        if assets[rid]["type"] == "image":
            frames(paths[rid], rid, [0])
            continue
        length = duration(paths[rid])
        total += length
        if not 2 <= length <= 15 or total > 15:
            raise ValueError("H3 requires 2–15 s per reference video and at most 15 s total")


def frames(path, label, times):
    result = []
    for t in times:
        data = ffmpeg(path, "-ss", str(t), "-frames:v", "1", "-vf",
                      "scale='min(640,iw)':-2", "-f", "image2pipe", "-vcodec", "mjpeg", "-")
        result.append((f"{label}@{t:.3f}", data))
    return result
