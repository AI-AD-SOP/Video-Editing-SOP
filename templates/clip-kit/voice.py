"""Words + voice of the newest clip against the founder's voice sample: transcript, word gaps, median pitch per 3 s,
spectral tilt. Pitch is a proxy: it catches a wrong register, not a subtly different voice. Usage: voice.py <wav> [<wav> ...]"""
import subprocess, sys
import numpy as np
SR = 16000
def pcm(f):
    return np.frombuffer(subprocess.run(["ffmpeg","-v","error","-i",f,"-ac","1","-ar",str(SR),"-f","s16le","-"],capture_output=True,check=True).stdout,np.int16).astype(np.float32)/32768
def f0(x):
    n,out,lo,hi=int(.04*SR),[],SR//350,SR//70
    fl=.3*np.sqrt(np.mean(x**2)+1e-12)
    for i in range(0,len(x)-n,n//2):
        w=x[i:i+n]*np.hanning(n)
        if np.sqrt(np.mean(w**2))<fl: continue
        ac=np.correlate(w,w,"full")[n-1:]
        if ac[0]<=0: continue
        ac=ac/ac[0]; k=lo+int(np.argmax(ac[lo:hi]))
        if ac[k]>.5: out.append(SR/k)
    return np.array(out)
def bands(x):
    s=np.abs(np.fft.rfft(x))**2; fr=np.fft.rfftfreq(len(x),1/SR); t=s[(fr>80)&(fr<7500)].sum()
    return [round(10*np.log10(s[(fr>=a)&(fr<b)].sum()/t),1) for a,b in((80,300),(300,1000),(1000,3000),(3000,7500))]
from faster_whisper import WhisperModel
m=WhisperModel("models/faster-whisper-small.en",device="cpu",compute_type="int8")
for f in sys.argv[1:]:
    x=pcm(f); p=f0(x)
    print(f"\n{f} {len(x)/SR:.2f}s pitch median {np.median(p):.0f} Hz p10-p90 {np.percentile(p,10):.0f}-{np.percentile(p,90):.0f} bands {bands(x)}")
    print(" per 3 s:",[int(np.median(q)) if len(q:=f0(x[i:i+3*SR])) else None for i in range(0,len(x)-SR,3*SR)])
    W=[w for s in m.transcribe(x,word_timestamps=True,language="en",vad_filter=False)[0] for w in s.words]
    print(" ".join(f"{w.word.strip()}[{w.start:.1f}{'?' if w.probability<.5 else ''}]" for w in W))
    print(" gaps >0.6 s:",[(round(a.end,2),round(b.start,2)) for a,b in zip(W,W[1:]) if b.start-a.end>.6])
