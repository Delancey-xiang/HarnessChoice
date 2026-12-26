set -eu
export PIP_CACHE_DIR=$PWD/pip-cache PIP_DISABLE_PIP_VERSION_CHECK=1
python3 -m pip download -i https://mirrors.nju.edu.cn/pypi/web/simple --timeout 90 --retries 2 --only-binary=:all: -d cache42 'uv==0.11.4' 'claude-agent-sdk==0.2.153' 'PyYAML==6.0.3'
python3 -m pip install --no-index --find-links cache42 --target pkg 'uv==0.11.4' 'claude-agent-sdk==0.2.153' 'PyYAML==6.0.3'
pkg/bin/uv --version
