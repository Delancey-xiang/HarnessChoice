# ARM64 build of the Ansible human_to_bytes task. Context: swe-step0/tmp/build.
FROM python:3.11-slim
WORKDIR /app
RUN apt-get -o Acquire::ForceIPv6=true update && \
    apt-get -o Acquire::ForceIPv6=true install -y --no-install-recommends \
    git build-essential libffi-dev libssl-dev openssh-client sshpass rsync \
    python3 python-is-python3 ca-certificates

COPY ansible.git/ .git/
RUN git config core.bare false && git checkout --detach df29852f3a48160e1a60635692c202531dd8b14a
COPY uv /opt/flashrsi-lite/bin/uv
ENV PYTEST_ADDOPTS="--tb=short -v --continue-on-collection-errors --reruns=3" \
    UV_HTTP_TIMEOUT=60
# Resolved using uv pip compile --exclude-newer 2024-06-19 for the task's PyPI snapshot.
RUN --mount=type=bind,source=ansible-wheels,target=/wheels \
    --mount=type=bind,source=requirements-arm64.txt,target=/requirements-arm64.txt \
    python -m pip install --no-index --find-links=/wheels -r /requirements-arm64.txt && \
    python -m pip install --no-index --no-deps --no-build-isolation -e .

# FlashRSI's own setup installs the harness separately from the task.
ENV UV_PYTHON_INSTALL_DIR=/opt/managed UV_OFFLINE=1 UV_NO_INDEX=1 \
    UV_FIND_LINKS=/opt/wheels UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
ADD cpython312.tar.gz /opt/managed/
RUN mv /opt/managed/python /opt/managed/cpython-3.12.13-linux-aarch64-gnu
COPY wheels/ /opt/wheels/
