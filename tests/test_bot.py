import os
import tempfile
import unittest

from bot.admins import AdminStore
from bot.commands import (
    _gateway_embed,
    _gateway_pages,
    _npm_cert_pages,
    _npm_host_embed,
    _npm_host_pages,
    _vm_embed,
    _vm_pages,
)
from bot.formatting import format_gateways, format_vms, truncate
from bot.npm import _certificate_domains, _domain_matches, _split_domains
from bot.scripts import install_script, parse_packages, setup_script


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
        self.assertEqual(embed.title, "가상 머신 목록")
        self.assertIn("web-01", embed.fields[0].name)
        self.assertIn("abc123", embed.fields[0].value)
        self.assertIn("10.0.0.1:22", embed.fields[0].value)
        self.assertFalse(embed.fields[0].inline)

    def test_vm_pages(self):
        items = [
            {
                "vm_uid": f"uid-{index}",
                "name": f"vm-{index}",
                "ip": f"10.0.0.{index}",
                "enabled": True,
            }
            for index in range(6)
        ]
        pages = _vm_pages(items, per_page=5)
        self.assertEqual(len(pages), 2)
        self.assertEqual(len(pages[0].fields), 5)
        self.assertEqual(len(pages[1].fields), 1)
        self.assertIn("1 / 2", pages[0].description)
        self.assertFalse(pages[0].fields[0].inline)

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
        self.assertEqual(embed.title, "게이트웨이 목록")
        self.assertEqual(embed.fields[0].name, "gw-1")
        self.assertIn("secr...", embed.fields[0].value)
        self.assertFalse(embed.fields[0].inline)
        embed_with_token = _gateway_embed(items, True)
        self.assertIn("secret-token", embed_with_token.fields[0].value)

    def test_gateway_pages(self):
        items = [
            {
                "name": f"gw-{index}",
                "online": index % 2 == 0,
                "sessions": index,
                "enabled": True,
                "token": f"token-{index}",
            }
            for index in range(6)
        ]
        pages = _gateway_pages(items, False, per_page=5)
        self.assertEqual(len(pages), 2)
        self.assertEqual(len(pages[0].fields), 5)
        self.assertEqual(len(pages[1].fields), 1)
        self.assertIn("페이지 **1 / 2**", pages[0].description)

    def test_npm_embeds_and_domains(self):
        host = {
            "id": 42,
            "domain_names": ["app.dsmhs.kr"],
            "forward_scheme": "http",
            "forward_host": "10.0.1.23",
            "forward_port": 8080,
            "certificate_id": 1,
            "enabled": True,
        }
        embed = _npm_host_embed([host])
        self.assertEqual(embed.title, "NPM 프록시 호스트")
        self.assertIn("app.dsmhs.kr", embed.fields[0].value)
        self.assertIn("10.0.1.23:8080", embed.fields[0].value)
        self.assertFalse(embed.fields[0].inline)
        self.assertEqual(len(_npm_host_pages([host, host], per_page=1)), 2)

        certificates = [
            {
                "id": 1,
                "nice_name": "wildcard",
                "domain_names": ["*.dsmhs.kr"],
                "provider": "other",
                "expires_on": "2030-01-01T00:00:00.000Z",
            }
        ]
        cert_pages = _npm_cert_pages(certificates)
        self.assertIn("wildcard", cert_pages[0].fields[0].value)
        self.assertTrue(_domain_matches("*.dsmhs.kr", "app.dsmhs.kr"))
        self.assertFalse(_domain_matches("*.dsmhs.kr", "a.b.dsmhs.kr"))
        self.assertEqual(_split_domains("A.dsmhs.kr, b.dsmhs.kr"), ["a.dsmhs.kr", "b.dsmhs.kr"])
        self.assertEqual(
            _certificate_domains({"domain_names": ["CloudFlare,", "*.dsmhs.kr"]}),
            ["*.dsmhs.kr"],
        )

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
