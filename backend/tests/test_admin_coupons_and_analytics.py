"""
Unit tests for admin coupon expiry dates and enriched admin analytics.
"""

import asyncio
import os
import sys
import unittest
import uuid
from datetime import datetime, timedelta
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from db import execute_query, fetch_one, init_db
from routes.admin import (
    GenerateCouponRequest,
    generate_coupons,
    get_analytics_overview,
    list_all_coupons,
)
from routes.auth import (
    RedeemCouponRequest,
    UserResponse,
    hash_password,
    redeem_coupon,
)


class TestAdminCouponsAndAnalytics(unittest.TestCase):
    def setUp(self):
        init_db()
        self.admin_id = f"admin-{uuid.uuid4().hex[:8]}"
        self.user_id = f"user-{uuid.uuid4().hex[:8]}"
        self.admin_email = f"{self.admin_id}@example.com"
        self.user_email = f"{self.user_id}@example.com"
        self.created_codes = []
        self.history_id = f"hist-{uuid.uuid4().hex[:8]}"

        pwd_hash, salt = hash_password("TestPass123!")
        now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        execute_query(
            """INSERT INTO users (id, name, email, password_hash, salt, plan, role, email_verified, usage_count, created_at)
               VALUES (?, 'Admin Tester', ?, ?, ?, 'pro', 'admin', 1, 0, ?)""",
            (self.admin_id, self.admin_email, pwd_hash, salt, now_str),
        )
        execute_query(
            """INSERT INTO users (id, name, email, password_hash, salt, plan, role, email_verified, usage_count, created_at)
               VALUES (?, 'Normal Tester', ?, ?, ?, 'free', 'user', 1, 1, ?)""",
            (self.user_id, self.user_email, pwd_hash, salt, now_str),
        )
        execute_query(
            """INSERT INTO history (id, user_id, original_text, rewritten_text, mode, level, word_count, created_at)
               VALUES (?, ?, 'Original sample text here.', 'Rewritten sample text here.', 'fluency', 2, 120, ?)""",
            (self.history_id, self.user_id, now_str),
        )

        self.admin_user = UserResponse(
            id=self.admin_id,
            name="Admin Tester",
            email=self.admin_email,
            plan="pro",
            role="admin",
            usage_count=0,
            created_at=now_str,
        )
        self.normal_user = UserResponse(
            id=self.user_id,
            name="Normal Tester",
            email=self.user_email,
            plan="free",
            role="user",
            usage_count=1,
            created_at=now_str,
        )

    def tearDown(self):
        for code in self.created_codes:
            execute_query("DELETE FROM coupons WHERE code = ?", (code,))
        execute_query("DELETE FROM history WHERE id = ?", (self.history_id,))
        execute_query("DELETE FROM users WHERE id IN (?, ?)", (self.admin_id, self.user_id))

    def test_generate_coupons_with_expiry_and_reject_past_date(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            # 1. Past expiry date must be rejected
            past_date = (datetime.utcnow() - timedelta(days=2)).strftime("%Y-%m-%d")
            with self.assertRaises(HTTPException) as cm_past:
                loop.run_until_complete(
                    generate_coupons(
                        GenerateCouponRequest(
                            plan="pro",
                            prefix="TESTPAST",
                            quantity=1,
                            max_uses=1,
                            expires_at=past_date,
                        ),
                        admin=self.admin_user,
                    )
                )
            self.assertEqual(cm_past.exception.status_code, 400)

            # 2. Future expires_at date succeeds
            future_date = (datetime.utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
            res_future = loop.run_until_complete(
                generate_coupons(
                    GenerateCouponRequest(
                        plan="pro",
                        prefix="TESTFUT",
                        quantity=1,
                        max_uses=1,
                        expires_at=future_date,
                    ),
                    admin=self.admin_user,
                )
            )
            self.created_codes.extend(res_future["codes"])
            self.assertEqual(len(res_future["codes"]), 1)
            self.assertTrue(res_future["expires_at"].startswith(future_date))

            # 3. expires_in_days succeeds
            res_days = loop.run_until_complete(
                generate_coupons(
                    GenerateCouponRequest(
                        plan="plus",
                        prefix="TESTDAYS",
                        quantity=1,
                        max_uses=2,
                        expires_in_days=30,
                    ),
                    admin=self.admin_user,
                )
            )
            self.created_codes.extend(res_days["codes"])
            self.assertIsNotNone(res_days["expires_at"])

            # 4. No expiry succeeds (expires_at is None)
            res_none = loop.run_until_complete(
                generate_coupons(
                    GenerateCouponRequest(
                        plan="enterprise",
                        prefix="TESTNONE",
                        quantity=1,
                        max_uses=1,
                    ),
                    admin=self.admin_user,
                )
            )
            self.created_codes.extend(res_none["codes"])
            self.assertIsNone(res_none["expires_at"])
        finally:
            loop.close()

    def test_expired_coupon_cannot_be_redeemed_and_list_status(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            # Generate valid unexpired coupon
            res_valid = loop.run_until_complete(
                generate_coupons(
                    GenerateCouponRequest(
                        plan="plus",
                        prefix="TESTVAL",
                        quantity=1,
                        max_uses=2,
                        expires_in_days=7,
                    ),
                    admin=self.admin_user,
                )
            )
            valid_code = res_valid["codes"][0]
            self.created_codes.append(valid_code)

            # Insert an expired coupon directly
            expired_code = f"TESTEXP-{uuid.uuid4().hex[:6].upper()}"
            self.created_codes.append(expired_code)
            past_dt = (datetime.utcnow() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
            now_dt = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
            execute_query(
                "INSERT INTO coupons (code, plan, max_uses, used_count, expires_at, created_at) VALUES (?, 'pro', 1, 0, ?, ?)",
                (expired_code, past_dt, now_dt),
            )

            listed = loop.run_until_complete(list_all_coupons(admin=self.admin_user))
            by_code = {c["code"]: c for c in listed["coupons"]}
            self.assertEqual(by_code[valid_code]["status"], "active")
            self.assertFalse(by_code[valid_code]["is_expired"])
            self.assertEqual(by_code[expired_code]["status"], "expired")
            self.assertTrue(by_code[expired_code]["is_expired"])

            # Expired coupon must fail redemption
            with self.assertRaises(HTTPException) as cm_exp:
                loop.run_until_complete(
                    redeem_coupon(RedeemCouponRequest(code=expired_code), current_user=self.normal_user)
                )
            self.assertEqual(cm_exp.exception.status_code, 400)
            self.assertIn("expired", cm_exp.exception.detail.lower())

            # Unexpired coupon succeeds redemption
            redeemed_user = loop.run_until_complete(
                redeem_coupon(RedeemCouponRequest(code=valid_code), current_user=self.normal_user)
            )
            self.assertEqual(redeemed_user.plan, "plus")
        finally:
            loop.close()

    def test_enriched_admin_analytics_payload(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            res = loop.run_until_complete(get_analytics_overview(days=14, admin=self.admin_user))
            self.assertEqual(res["timeframe_days"], 14)
            self.assertEqual(len(res["daily_trends"]), 14)
            self.assertIn("conversion_rate", res["stats"])
            self.assertIn("estimated_mrr_usd", res["stats"])
            self.assertIn("active_coupons", res["stats"])
            self.assertIn("expired_coupons", res["stats"])
            self.assertIsInstance(res["mode_breakdown"], list)
            self.assertTrue(any(m["mode"] == "Fluency" for m in res["mode_breakdown"]))
            self.assertEqual(len(res["level_breakdown"]), 3)
            self.assertTrue(any(u["id"] == self.user_id for u in res["top_users"]))
        finally:
            loop.close()


if __name__ == "__main__":
    unittest.main()
