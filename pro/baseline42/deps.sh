set -eu
export PIP_CACHE_DIR=$PWD/pip-cache PIP_DISABLE_PIP_VERSION_CHECK=1
for site in https://mirrors.aliyun.com/pypi/simple https://mirrors.nju.edu.cn/pypi/web/simple https://pypi.org/simple; do
 python3 -m pip download -i "$site" --timeout 25 --retries 1 --only-binary=:all: -d wheels 'uv==0.11.4' 'claude-agent-sdk==0.2.153' 'PyYAML==6.0.3' && break
done
python3 -m pip install --no-index --find-links wheels --target pkg 'uv==0.11.4' 'claude-agent-sdk==0.2.153' 'PyYAML==6.0.3'
pkg/bin/uv --version
