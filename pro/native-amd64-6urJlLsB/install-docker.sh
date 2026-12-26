set -eu
test "$(id -un)" = vipuser
test "$(dpkg --print-architecture)" = amd64
. /etc/os-release
test "$VERSION_CODENAME" = jammy
wget -q --timeout=25 -O docker.asc https://download.docker.com/linux/ubuntu/gpg
fp=$(gpg --batch --no-options --homedir "$PWD" --show-keys --with-colons docker.asc | awk -F: '$1=="fpr"{print $10; exit}')
test "$fp" = 9DC858229FC7DD38854AE2D88D81803C0EBFCD88
sudo -v
sudo install -d -m 0755 /etc/apt/keyrings
sudo install -m 0644 docker.asc /etc/apt/keyrings/docker.asc
echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu jammy stable" > docker-swe.list
sudo install -m 0644 docker-swe.list /etc/apt/sources.list.d/docker-swe.list
sudo apt-get -o Dir::Etc::sourcelist=/etc/apt/sources.list.d/docker-swe.list -o Dir::Etc::sourceparts=- update
sudo env DEBIAN_FRONTEND=noninteractive apt-get install --no-remove -y --no-install-recommends docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl start docker
sudo usermod -aG docker vipuser
sudo docker version --format '{{.Server.Version}} {{.Server.Arch}}'
docker compose version
docker buildx version
echo DOCKER_READY
