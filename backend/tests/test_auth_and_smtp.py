"""
Unit tests for duplicate email registration prevention and SMTP mailer robustness.
"""

import unittest
from unittest.mock import patch, MagicMock
from fastapi import HTTPException
import asyncio
import json
import sys
import os
import uuid
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from mailer import get_smtp_config
from routes.auth import (
    register,
    RegisterRequest,
    resend_verification,
    ResendVerificationRequest,
    google_auth,
    GoogleAuthRequest,
    forgot_password,
    ForgotPasswordRequest,
    reset_password,
    ResetPasswordRequest,
    login,
    LoginRequest,
)
from db import execute_query, fetch_one, init_db


class TestAuthAndSMTP(unittest.TestCase):
    def setUp(self):
        init_db()
        self.test_email = "test_duplicate_user@example.com"
        self.oauth_email = "test_oauth_user@example.com"
        self._cleanup_emails([self.test_email, self.oauth_email])

    def tearDown(self):
        self._cleanup_emails([self.test_email, self.oauth_email])

    def _cleanup_emails(self, emails):
        for email in emails:
            user = fetch_one("SELECT id FROM users WHERE email = ?", (email,))
            if user:
                execute_query("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
            execute_query("DELETE FROM reset_codes WHERE email = ?", (email,))
            execute_query("DELETE FROM users WHERE email = ?", (email,))

    def test_app_password_space_stripping(self):
        """Ensure Google App Passwords formatted with spaces like 'abcd efgh ijkl mnop' are sanitized."""
        with patch("mailer.ENV_PATH", "/non/existent/path"):
            with patch.dict(os.environ, {"APP_PASSWORD": "abcd efgh ijkl mnop", "MAIL": "test@example.com"}):
                cfg = get_smtp_config()
                self.assertEqual(cfg["password"], "abcdefghijklmnop")

    async def _register_user(self, name="Test User", email=None, password="Password123!"):
        email = email or self.test_email
        req = RegisterRequest(name=name, email=email, password=password)
        with patch("routes.auth.send_verification_email", return_value=True):
            return await register(req)

    def test_duplicate_verified_registration_fails(self):
        """A user cannot register an email that is already registered and verified."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        # 1. First registration
        res1 = loop.run_until_complete(self._register_user())
        self.assertTrue(res1["require_verification"])

        # Mark user as verified
        execute_query("UPDATE users SET email_verified = 1 WHERE email = ?", (self.test_email,))

        # 2. Duplicate registration attempt must raise HTTPException 400
        req_dup = RegisterRequest(name="Imposter User", email=self.test_email, password="NewPassword456!")
        with self.assertRaises(HTTPException) as cm:
            loop.run_until_complete(register(req_dup))
        
        self.assertEqual(cm.exception.status_code, 400)
        self.assertIn("already exists", cm.exception.detail)
        loop.close()

    def test_smtp_failure_rolls_back_user_and_raises_500(self):
        """If SMTP fails to send verification code, newly created user is rolled back and 500 is returned."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        req = RegisterRequest(name="Unsent User", email=self.test_email, password="Password123!")
        with patch("routes.auth.send_verification_email", return_value=False):
            with self.assertRaises(HTTPException) as cm:
                loop.run_until_complete(register(req))
            self.assertEqual(cm.exception.status_code, 500)

        # Confirm user was NOT left in the database
        user = fetch_one("SELECT id FROM users WHERE email = ?", (self.test_email,))
        self.assertIsNone(user, "User should have been rolled back upon SMTP failure")
        loop.close()

    def test_resend_verification_validations(self):
        """Test resend verification endpoint validation."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        # 1. Non-existent email -> 404
        with self.assertRaises(HTTPException) as cm404:
            loop.run_until_complete(resend_verification(ResendVerificationRequest(email="nonexistent@example.com")))
        self.assertEqual(cm404.exception.status_code, 404)

        # 2. Create verified user -> 400
        loop.run_until_complete(self._register_user())
        execute_query("UPDATE users SET email_verified = 1 WHERE email = ?", (self.test_email,))
        with self.assertRaises(HTTPException) as cm400:
            loop.run_until_complete(resend_verification(ResendVerificationRequest(email=self.test_email)))
        self.assertEqual(cm400.exception.status_code, 400)

        loop.close()

    def _mock_google_urlopen(self, payload: dict):
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(payload).encode("utf-8")
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_resp
        mock_ctx.__exit__.return_value = False
        return mock_ctx

    def test_oauth_user_can_reset_password_and_login_with_email_password(self):
        """An OAuth user can set a password via forgot/reset password and log in with both password and Google."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            payload = {
                "email": self.oauth_email,
                "name": "OAuth User",
                "picture": "https://example.com/p.png",
            }
            with patch("urllib.request.urlopen", return_value=self._mock_google_urlopen(payload)):
                auth_res = loop.run_until_complete(google_auth(GoogleAuthRequest(credential="fake-token")))

            self.assertEqual(auth_res.user.email, self.oauth_email)
            self.assertTrue(auth_res.token)

            user_row = fetch_one("SELECT email_verified FROM users WHERE email = ?", (self.oauth_email,))
            self.assertIsNotNone(user_row)
            self.assertEqual(user_row["email_verified"], 1)

            # Registering with the same OAuth email must be blocked
            with self.assertRaises(HTTPException) as cm_reg:
                loop.run_until_complete(
                    register(RegisterRequest(name="Imposter", email=self.oauth_email, password="Password123!"))
                )
            self.assertEqual(cm_reg.exception.status_code, 400)
            self.assertIn("already exists", cm_reg.exception.detail)

            # Request forgot password reset code
            with patch("routes.auth.send_forgot_password_email", return_value=True):
                loop.run_until_complete(forgot_password(ForgotPasswordRequest(email=self.oauth_email)))

            code_row = fetch_one(
                "SELECT code FROM reset_codes WHERE email = ? AND purpose = 'forgot_password'",
                (self.oauth_email,),
            )
            self.assertIsNotNone(code_row)

            # Set password via reset_password
            with patch("routes.auth.send_password_changed_notice", return_value=True):
                loop.run_until_complete(
                    reset_password(
                        ResetPasswordRequest(
                            email=self.oauth_email,
                            code=code_row["code"],
                            new_password="NewPassword123!",
                        )
                    )
                )

            # Log in with email and the newly set password
            login_res = loop.run_until_complete(
                login(LoginRequest(email=self.oauth_email, password="NewPassword123!"))
            )
            self.assertEqual(login_res.user.email, self.oauth_email)
            self.assertTrue(login_res.token)

            # Log in via Google OAuth again, then verify password login still works
            with patch("urllib.request.urlopen", return_value=self._mock_google_urlopen(payload)):
                oauth_again = loop.run_until_complete(google_auth(GoogleAuthRequest(credential="fake-token")))
            self.assertEqual(oauth_again.user.email, self.oauth_email)

            login_again = loop.run_until_complete(
                login(LoginRequest(email=self.oauth_email, password="NewPassword123!"))
            )
            self.assertEqual(login_again.user.email, self.oauth_email)
            self.assertTrue(login_again.token)
        finally:
            loop.close()

    def test_reset_password_rejects_expired_code(self):
        """Expired reset codes must be rejected with HTTP 400."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            payload = {
                "email": self.oauth_email,
                "name": "OAuth User",
                "picture": "https://example.com/p.png",
            }
            with patch("urllib.request.urlopen", return_value=self._mock_google_urlopen(payload)):
                loop.run_until_complete(google_auth(GoogleAuthRequest(credential="fake-token")))

            expired_at = (datetime.utcnow() - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
            execute_query(
                "INSERT INTO reset_codes (id, email, code, purpose, expires_at) VALUES (?, ?, ?, 'forgot_password', ?)",
                (str(uuid.uuid4()), self.oauth_email, "123456", expired_at),
            )

            with self.assertRaises(HTTPException) as cm_exp:
                loop.run_until_complete(
                    reset_password(
                        ResetPasswordRequest(
                            email=self.oauth_email,
                            code="123456",
                            new_password="NewPassword123!",
                        )
                    )
                )
            self.assertEqual(cm_exp.exception.status_code, 400)
        finally:
            loop.close()


if __name__ == "__main__":
    unittest.main()
