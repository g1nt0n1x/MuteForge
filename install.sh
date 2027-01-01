#!/bin/bash
# bash install.sh : downloads everything into this folder. Safe to run again, it continues where it stopped.
cd "$(dirname "$(readlink -f "$0")")"; die(){ echo "STOPPED: $*"; exit 1; }
nvidia-smi -L || die "no NVIDIA graphics card or driver found"
[ -x boot/uv ] || [ "$(df -m --output=avail . | tail -1)" -gt 12000 ] || die "about 12 GB of free space is needed"
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || sudo apt-get install -y ffmpeg || die "please install ffmpeg"

if [ ! -x boot/uv ]; then                  # uv installs Python and the packages
  mkdir -p boot && curl -fsSL https://astral.sh/uv/install.sh -o boot/install-uv.sh && UV_UNMANAGED_INSTALL="$PWD/boot" sh boot/install-uv.sh || die "could not download uv"
fi
export UV_PYTHON_INSTALL_DIR="$PWD/py" UV_HTTP_TIMEOUT=300
[ -x venv/bin/python ] || boot/uv venv --python 3.12 --managed-python venv || die "could not install Python"
echo "diffq; python_version < '3'" > boot/skip.txt    # needs a compiler and is not used
for try in 1 2 3 4 5 no; do
  [ $try = no ] && die "the packages could not be downloaded, please run this again"
  boot/uv pip install --python venv/bin/python --index-strategy unsafe-best-match -r src/requirements.txt --override boot/skip.txt && break; sleep 10
done
mkdir -p models; chmod +x src/zigcc
(cd src && ../venv/bin/python -c "import muteforge; muteforge.Models('large-v3-turbo')") || die "the models could not be started"
touch venv/.ready; echo; echo 'Ready! Now run:  bash clean.sh "/path/to/songs"'
