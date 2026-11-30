import os
import tempfile
import unittest

from bot.admins import AdminStore
from bot.formatting import format_gateways, format_vms, truncate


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


if __name__ == "__main__":
    unittest.main()
