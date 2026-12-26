set -eu
export UV_CACHE_DIR="$PWD/cache" UV_PYTHON_INSTALL_DIR="$PWD/python" UV_NO_CONFIG=1 UV_NO_PROGRESS=1
wget -q --timeout=40 --tries=2 https://github.com/astral-sh/uv/releases/download/0.11.4/uv-x86_64-unknown-linux-gnu.tar.gz -O uv.tar.gz
tar xzf uv.tar.gz --strip-components=1 uv-x86_64-unknown-linux-gnu/uv
./uv venv --python 3.12 .venv
./uv pip install --python .venv/bin/python 'harbor==0.23.0'
.venv/bin/python -c 'import importlib.metadata as m; print("Harbor",m.version("harbor"))'
