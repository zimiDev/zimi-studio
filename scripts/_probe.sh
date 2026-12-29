set -u; cd "$(mktemp -d)"; ffmpeg -version | head -1
ffmpeg -v error -f lavfi -i testsrc2=s=400x700:r=30:d=3 -vf "crop=270:480:x='60+14*sin(n*0.9)+6*sin(n*2.1)':y='100+12*cos(n*1.1)'" -y s.mp4
D=vidstabdetect=shakiness=9:accuracy=12
u() { sort "$1" | uniq -c | awk '{print $1}' | sort -rn | tr '\n' ' '; rm -f "$1"; }
det() { l=$1; shift; for i in $(seq 25); do env OMP_NUM_THREADS=1 ffmpeg -v error -nostdin "$@" -i s.mp4 -an -vf "${P:-}$D:result=t.trf" -f null - ; md5sum <t.trf >>o; done; echo "detect  $l: $(u o)"; }
det plain; det filter_threads1 -filter_threads 1; det dec1 -threads 1; P=format=yuv420p, det format; P=copy, det copy
P=
env OMP_NUM_THREADS=1 ffmpeg -v error -nostdin -i s.mp4 -an -vf "$D:result=t.trf" -f null -
tfm() { l=$1; pre=$2; shift 2; for i in $(seq 25); do env $pre ffmpeg -v error -nostdin "$@" -i s.mp4 -an -vf "vidstabtransform=input=t.trf:smoothing=33:optzoom=1:interpol=bicubic" -f md5 - >>o; done; echo "transform $l: $(u o)"; }
tfm plain A=1; tfm omp1 OMP_NUM_THREADS=1; tfm ft1 A=1 -filter_threads 1
