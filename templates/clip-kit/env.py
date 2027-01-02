"""Loudness every 40 ms, to cut in silences. Usage: env.py <file> <start> <end>"""
import subprocess, sys, numpy as np
f, a, b = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
x = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-ss", str(a), "-t", str(b - a), "-i", f, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True).stdout, np.int16) / 32768
print(" ".join(f"{a+i/16000:.2f}:{20*np.log10(np.sqrt((x[i:i+640]**2).mean())+1e-5):.0f}" for i in range(0, len(x) - 640, 640)))
