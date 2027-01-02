"""Exercise TLS selection before any plugin request is sent. No real server or user data."""
import ssl
import unittest
from unittest.mock import MagicMock, patch

import certifi
from core import plugin_access as access


def cert_error(code):
    error = ssl.SSLCertVerificationError("test certificate")
    error.verify_code = code
    return error


def connection(status=200):
    client = MagicMock()
    client.getresponse.return_value.__enter__.return_value.status = status
    return client


class PluginTlsTests(unittest.TestCase):
    def setUp(self):
        self.first = connection()
        self.second = connection()
        self.primary = self.enterContext(patch.object(access, "https", return_value=self.first))
        self.alternate = self.enterContext(patch.object(
            access.http.client, "HTTPSConnection", return_value=self.second))

    def test_system_connection_remains_first(self):
        with access.request("catalog", revision=3):
            pass
        self.first.connect.assert_called_once_with()
        self.first.close.assert_called_once_with()
        self.assertEqual(self.first.request.call_args.args[3]["If-None-Match"], 'W/"moect-v1-3"')
        self.alternate.assert_not_called()

    def test_expired_path_uses_only_the_independent_bundle_before_sending(self):
        self.first.connect.side_effect = cert_error(10)
        with patch.object(ssl, "create_default_context", wraps=ssl.create_default_context) as context:
            with access.request("activate", {"test": 1}):
                pass
        self.first.request.assert_not_called()
        self.first.close.assert_called_once_with()
        self.alternate.assert_called_once()
        self.assertEqual(self.alternate.call_args.args, (access.HOST,))
        context.assert_called_once_with(cafile=certifi.where())
        tls = self.alternate.call_args.kwargs["context"]
        self.assertTrue(tls.check_hostname)
        self.assertEqual(tls.verify_mode, ssl.CERT_REQUIRED)
        self.assertGreater(tls.cert_store_stats()["x509_ca"], 0)
        self.second.connect.assert_called_once_with()
        self.second.request.assert_called_once()
        self.assertEqual(self.second.request.call_args.args[:3],
                         ("POST", access.PREFIX + "activate", b'{"test": 1}'))
        self.second.close.assert_called_once_with()

    def test_fallback_preserves_range_and_timeout(self):
        self.first.connect.side_effect = cert_error(10)
        self.second.getresponse.return_value.__enter__.return_value.status = 206
        with access.request("download", {"test": 1}, start=42):
            pass
        self.assertEqual(self.alternate.call_args.kwargs["timeout"], 15)
        self.assertEqual(self.second.request.call_args.args[3]["Range"], "bytes=42-")

    def test_no_fallback_for_hostname_untrusted_or_revoked_certificates(self):
        for code in (62, 18, 20, 23):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, access.CERTIFICATE_ERROR):
                self.first.connect.side_effect = cert_error(code)
                with access.request("activate", {"test": 1}):
                    self.fail("unexpected response")
        self.first.request.assert_not_called()
        self.alternate.assert_not_called()

    def test_both_reject_expiry_without_sending_anything(self):
        self.first.connect.side_effect = cert_error(10)
        self.second.connect.side_effect = cert_error(10)
        with self.assertRaisesRegex(ValueError, access.CERTIFICATE_ERROR):
            with access.request("verify", {"test": 1}):
                self.fail("unexpected response")
        self.first.request.assert_not_called()
        self.second.request.assert_not_called()
        self.second.close.assert_called_once_with()

    def test_missing_bundle_fails_closed(self):
        self.first.connect.side_effect = cert_error(10)
        with patch.object(certifi, "where", side_effect=FileNotFoundError), self.assertRaisesRegex(
                ValueError, access.CERTIFICATE_ERROR):
            with access.request("verify", {"test": 1}):
                self.fail("unexpected response")
        self.first.request.assert_not_called()
        self.alternate.assert_not_called()

    def test_never_replay_post_after_transmission(self):
        self.first.getresponse.side_effect = TimeoutError()
        with self.assertRaisesRegex(ValueError, access.UNREACHABLE):
            with access.request("release", {"test": 1}):
                self.fail("unexpected response")
        self.first.request.assert_called_once()
        self.alternate.assert_not_called()
