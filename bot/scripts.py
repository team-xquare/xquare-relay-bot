from __future__ import annotations


SETUP_URL = "https://raw.githubusercontent.com/team-xquare/xquare-ct-relay-v2/main/scripts/enable-ssh-password-auth.sh"

AVAILABLE_PACKAGES = ("docker", "compose", "nginx", "git", "curl", "htop", "vim", "python", "node")

ALIASES = {
    "docker-compose": "compose",
    "dockercompose": "compose",
    "python3": "python",
    "pip": "python",
    "nodejs": "node",
    "npm": "node",
}

UBUNTU_DOCKER_REPO = [
    "apt-get install -y ca-certificates curl gnupg",
    "install -m 0755 -d /etc/apt/keyrings",
    ". /etc/os-release",
    'if [ "$ID" = "debian" ]; then DOCKER_OS=debian; else DOCKER_OS=ubuntu; fi',
    'CODENAME="${VERSION_CODENAME:-$UBUNTU_CODENAME}"',
    'curl -fsSL "https://download.docker.com/linux/${DOCKER_OS}/gpg" -o /etc/apt/keyrings/docker.asc',
    "chmod a+r /etc/apt/keyrings/docker.asc",
    'echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/${DOCKER_OS} ${CODENAME} stable" > /etc/apt/sources.list.d/docker.list',
    "apt-get update -y",
]

REDHAT_DOCKER_REPO = [
    'if command -v dnf >/dev/null 2>&1; then $PM -y install dnf-plugins-core; $PM config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo; else $PM -y install yum-utils; yum-config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo; fi',
]

UBUNTU_PACKAGES = {
    "curl": ["apt-get install -y curl ca-certificates"],
    "git": ["apt-get install -y git"],
    "htop": ["apt-get install -y htop"],
    "vim": ["apt-get install -y vim"],
    "nginx": ["apt-get install -y nginx", "systemctl enable --now nginx"],
    "python": ["apt-get install -y python3 python3-pip"],
    "node": ["apt-get install -y nodejs npm"],
    "docker": [
        "apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin",
        "systemctl enable --now docker",
    ],
    "compose": [
        "apt-get install -y docker-compose-plugin || apt-get install -y docker-compose",
    ],
}

REDHAT_PACKAGES = {
    "curl": ["$PM install -y curl ca-certificates"],
    "git": ["$PM install -y git"],
    "htop": ["$PM install -y htop"],
    "vim": ["$PM install -y vim-enhanced || $PM install -y vim"],
    "nginx": ["$PM install -y nginx", "systemctl enable --now nginx"],
    "python": ["$PM install -y python3 python3-pip"],
    "node": ["$PM install -y nodejs npm"],
    "docker": [
        "$PM install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin || $PM install -y docker",
        "systemctl enable --now docker",
    ],
    "compose": [
        "$PM install -y docker-compose-plugin || $PM install -y docker-compose || pip3 install docker-compose"
    ],
}


def parse_packages(raw: str) -> tuple[list[str], list[str]]:
    selected: list[str] = []
    unknown: list[str] = []
    for item in raw.split(","):
        name = item.strip().lower()
        if not name:
            continue
        name = ALIASES.get(name, name)
        if name == "all":
            for package in AVAILABLE_PACKAGES:
                if package not in selected:
                    selected.append(package)
            continue
        if name not in AVAILABLE_PACKAGES:
            unknown.append(item.strip())
            continue
        if name not in selected:
            selected.append(name)
    return selected, unknown


def family_from_os_release(text: str) -> str:
    value = text.lower()
    if any(name in value for name in ("ubuntu", "debian", "linuxmint", "pop!_os")):
        return "ubuntu"
    if any(name in value for name in ("rhel", "centos", "fedora", "rocky", "alma", "amzn", "oracle")):
        return "redhat"
    raise ValueError("OS 자동 감지에 실패했습니다. os 옵션을 직접 지정해 주세요.")


def setup_script(family: str) -> str:
    if family == "redhat":
        return "\n".join(
            [
                "set -e",
                "if command -v dnf >/dev/null 2>&1; then PM=dnf; else PM=yum; fi",
                "$PM install -y curl",
                f'bash -c "$(curl -fsSL {SETUP_URL})"',
            ]
        )
    return "\n".join(
        [
            "set -e",
            "export DEBIAN_FRONTEND=noninteractive",
            "apt-get update -y",
            "apt-get install -y curl",
            f'bash -c "$(curl -fsSL {SETUP_URL})"',
        ]
    )


def install_script(family: str, packages: list[str]) -> str:
    if family == "redhat":
        lines = [
            "set -e",
            "if command -v dnf >/dev/null 2>&1; then PM=dnf; else PM=yum; fi",
        ]
        mapping = REDHAT_PACKAGES
        if any(package in ("docker", "compose") for package in packages):
            lines.extend(REDHAT_DOCKER_REPO)
    else:
        lines = [
            "set -e",
            "export DEBIAN_FRONTEND=noninteractive",
            "apt-get update -y",
        ]
        mapping = UBUNTU_PACKAGES
        if any(package in ("docker", "compose") for package in packages):
            lines.extend(UBUNTU_DOCKER_REPO)
    for package in packages:
        lines.extend(mapping[package])
    return "\n".join(lines)
