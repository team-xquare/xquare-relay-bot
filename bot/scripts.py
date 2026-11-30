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

UBUNTU_PACKAGES = {
    "curl": ["apt-get install -y curl ca-certificates"],
    "git": ["apt-get install -y git"],
    "htop": ["apt-get install -y htop"],
    "vim": ["apt-get install -y vim"],
    "nginx": ["apt-get install -y nginx", "systemctl enable --now nginx"],
    "python": ["apt-get install -y python3 python3-pip"],
    "node": ["apt-get install -y nodejs npm"],
    "docker": ["apt-get install -y docker.io", "systemctl enable --now docker"],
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
    "docker": ["$PM install -y docker || $PM install -y docker-ce", "systemctl enable --now docker"],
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
    else:
        lines = [
            "set -e",
            "export DEBIAN_FRONTEND=noninteractive",
            "apt-get update -y",
        ]
        mapping = UBUNTU_PACKAGES
    for package in packages:
        lines.extend(mapping[package])
    return "\n".join(lines)
