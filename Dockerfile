# Native ARM64 build for the two SymPy Verified tasks on Ubuntu 22.04.
FROM scratch
ADD jammy.tar.gz /
ARG DEBIAN_FRONTEND=noninteractive
ENV TZ=Etc/UTC
RUN apt-get -o Acquire::ForceIPv6=true update && \
    apt-get -o Acquire::ForceIPv6=true install -y --no-install-recommends \
    git ca-certificates wget curl jq build-essential libffi-dev libtiff-dev \
    python3 python3-pip python-is-python3 locales locales-all tzdata

ENV PATH=/opt/miniconda3/bin:${PATH}
RUN --mount=type=bind,source=miniconda.sh,target=/tmp/miniconda.sh \
    bash /tmp/miniconda.sh -b -p /opt/miniconda3
RUN conda create -y -n testbed --override-channels -c defaults \
    python=3.9.20 pip=24.2 setuptools=75.1.0 wheel=0.44.0 \
    mpmath=1.3.0 flake8=7.1.1 mccabe=0.7.0 pyflakes=3.2.0 pycodestyle=2.12.1 && \
    /opt/miniconda3/envs/testbed/bin/pip install flake8-comprehensions==3.15.0
RUN echo 'source /opt/miniconda3/etc/profile.d/conda.sh && conda activate testbed' > /root/.bashrc

# Provide the offline cache used by FlashRSI's unmodified container setup.
ENV UV_PYTHON_INSTALL_DIR=/opt/managed UV_OFFLINE=1 UV_NO_INDEX=1 \
    UV_FIND_LINKS=/opt/wheels UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY uv /opt/flashrsi-lite/bin/uv
ADD cpython312.tar.gz /opt/managed/
RUN mv /opt/managed/python /opt/managed/cpython-3.12.13-linux-aarch64-gnu
COPY wheels/ /opt/wheels/

ARG TASK
WORKDIR /testbed
COPY sympy-${TASK}.git/ .git/
RUN git config core.bare false && git checkout --force HEAD && \
    git config --global user.email setup@swebench.com && \
    git config --global user.name SWE-bench && \
    /opt/miniconda3/envs/testbed/bin/python -m pip install -e .
