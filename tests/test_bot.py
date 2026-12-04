import os
import tempfile
import unittest
from unittest.mock import patch

from bot.admins import AdminStore
from bot.config import Config
from bot.commands import _ct_embed, _gateway_embed, _vm_embed
from bot.formatting import format_gateways, format_vms, truncate
from bot.proxmox import ProxmoxClient
from bot.scripts import family_from_os_release, install_script, parse_packages, setup_script


class ConfigTests(unittest.TestCase):
    def test_proxmox_client_init_without_running_loop(self):
        with patch.dict(
            os.environ,
            {
                "DISCORD_TOKEN": "token",
                "RELAY_API_KEY": "key",
                "DB_PATH": os.path.join(tempfile.gettempdir(), "admins-test.db"),
            },
            clear=True,
        ):
            config = Config.from_env()
        client = ProxmoxClient(config)
        self.assertFalse(client.enabled)
        self.assertIsNone(client.session)


class AdminStoreTests(unittest.TestCase):
    def test_default_admin_and_crud(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AdminStore(os.path.join(directory, "nested", "admins.db"))
            store.init(1337070890323673182)
            self.assertTrue(store.is_admin(1337070890323673182))
            self.assertFalse(store.is_admin(123))

            self.assertTrue(store.add(123, 1337070890323673182))
            self.assertFalse(store.add(123, 1337070890323673182))
            self.assertTrue(store.is_admin(123))
            self.assertEqual(store.list(), [123, 1337070890323673182])

            self.assertTrue(store.remove(123))
            self.assertFalse(store.remove(123))
            self.assertFalse(store.is_admin(123))


class FormattingTests(unittest.TestCase):
    def test_format_vms_and_gateways(self):
        vms = [
            {
                "vm_uid": "abc123",
                "name": "web-01",
                "ip": "10.0.0.1",
                "ssh_port": 22,
                "username": "root",
                "enabled": True,
                "description": "prod",
            }
        ]
        gateways = [
            {
                "name": "gw-1",
                "online": True,
                "sessions": 2,
                "enabled": True,
                "token": "secret-token",
                "description": "seoul",
            }
        ]
        self.assertIn("abc123", format_vms(vms))
        self.assertIn("prod", format_vms(vms))
        self.assertIn("secr...", format_gateways(gateways))
        self.assertIn("secret-token", format_gateways(gateways, show_token=True))
        self.assertEqual(format_vms([]), "등록된 VM이 없습니다.")
        self.assertEqual(format_gateways([]), "등록된 게이트웨이가 없습니다.")

    def test_truncate(self):
        self.assertEqual(truncate("short", 10), "short")
        self.assertLessEqual(len(truncate("x" * 100, 30)), 30)


class ScriptTests(unittest.TestCase):
    def test_parse_packages(self):
        selected, unknown = parse_packages("docker,git,docker-compose,nope,python3")
        self.assertEqual(selected, ["docker", "git", "compose", "python"])
        self.assertEqual(unknown, ["nope"])

        all_packages, unknown = parse_packages("all")
        self.assertIn("docker", all_packages)
        self.assertIn("node", all_packages)
        self.assertEqual(unknown, [])

    def test_vm_embed(self):
        items = [
            {
                "vm_uid": "abc123",
                "name": "web-01",
                "ip": "10.0.0.1",
                "ssh_port": 22,
                "username": "root",
                "enabled": True,
                "description": "prod",
            }
        ]
        embed = _vm_embed(items)
        self.assertEqual(embed.title, "가상 머신")
        self.assertIn("web-01", embed.fields[0].name)
        self.assertIn("abc123", embed.fields[0].value)
        self.assertIn("10.0.0.1:22", embed.fields[0].value)

    def test_ct_embed(self):
        items = [
            {
                "vmid": 101,
                "name": "ct-web",
                "status": "running",
                "ip": "10.0.0.5",
                "maxmem": 1024 * 1024 * 1024,
                "maxdisk": 8 * 1024 * 1024 * 1024,
            }
        ]
        embed = _ct_embed(items)
        self.assertEqual(embed.title, "Proxmox CT")
        self.assertIn("ct-web", embed.fields[0].name)
        self.assertIn("10.0.0.5", embed.fields[0].value)

    def test_gateway_embed(self):
        items = [
            {
                "name": "gw-1",
                "online": True,
                "sessions": 2,
                "enabled": True,
                "token": "secret-token",
                "description": "seoul",
            }
        ]
        embed = _gateway_embed(items, False)
        self.assertEqual(embed.title, "게이트웨이 상태")
        self.assertIn("gw-1", embed.fields[0].name)
        self.assertIn("secr...", embed.fields[0].value)
        embed_with_token = _gateway_embed(items, True)
        self.assertIn("secret-token", embed_with_token.fields[0].value)

    def test_family_detection(self):
        self.assertEqual(family_from_os_release('ID=ubuntu\nVERSION_CODENAME=noble'), "ubuntu")
        self.assertEqual(family_from_os_release('ID="rocky"\nID_LIKE="rhel fedora"'), "redhat")
        with self.assertRaises(ValueError):
            family_from_os_release("ID=unknown")

    def test_scripts_by_family(self):
        ubuntu_setup = setup_script("ubuntu")
        redhat_setup = setup_script("redhat")
        self.assertIn("apt-get", ubuntu_setup)
        self.assertNotIn("apt-get", redhat_setup)
        self.assertIn("$PM install -y curl", redhat_setup)

        ubuntu_install = install_script("ubuntu", ["docker", "git"])
        redhat_install = install_script("redhat", ["docker", "git"])
        self.assertIn("https://download.docker.com/linux/${DOCKER_OS}/gpg", ubuntu_install)
        self.assertIn("signed-by=/etc/apt/keyrings/docker.asc", ubuntu_install)
        self.assertIn("apt-get install -y docker-ce", ubuntu_install)
        self.assertIn("https://download.docker.com/linux/centos/docker-ce.repo", redhat_install)
        self.assertIn("$PM install -y docker-ce", redhat_install)
        self.assertIn("systemctl enable --now docker", redhat_install)


if __name__ == "__main__":
    unittest.main()
