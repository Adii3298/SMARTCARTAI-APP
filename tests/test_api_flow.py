import os
import tempfile
import unittest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.seed_data import seed_database


class SmartCartApiFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._db_fd, cls._db_path = tempfile.mkstemp(suffix=".db")
        cls._engine = create_engine(
            f"sqlite:///{cls._db_path}",
            connect_args={"check_same_thread": False},
        )
        cls._TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=cls._engine)
        Base.metadata.create_all(bind=cls._engine)

        db = cls._TestingSessionLocal()
        try:
            seed_database(db)
        finally:
            db.close()

        def override_get_db():
            db = cls._TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.clear()
        cls._engine.dispose()
        os.close(cls._db_fd)
        if os.path.exists(cls._db_path):
            os.remove(cls._db_path)

    def test_health_and_stores(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "healthy")

        stores_res = self.client.get("/api/stores")
        self.assertEqual(stores_res.status_code, 200)
        stores = stores_res.json()["stores"]
        self.assertGreaterEqual(len(stores), 2)

    def test_register_login_and_password_reset_flow(self):
        # Register new customer
        reg_res = self.client.post(
            "/api/auth/register",
            json={
                "role": "customer",
                "name": "Test Shopper",
                "mobile": "9111122222",
                "password": "secret123",
            },
        )
        self.assertEqual(reg_res.status_code, 200)
        uid = reg_res.json()["credentials"]["user_id"]
        self.assertTrue(uid.startswith("CUST"))
        self.assertNotIn(" ", uid)

        # Request password reset OTP
        forgot_res = self.client.post(
            "/api/auth/forgot_password",
            json={"login_id": uid, "portal": "customer"},
        )
        self.assertEqual(forgot_res.status_code, 200)
        otp = forgot_res.json()["otp"]

        # Verify reset OTP and update password
        reset_res = self.client.post(
            "/api/auth/reset_password",
            json={"login_id": uid, "otp": otp, "new_password": "newpass999"},
        )
        self.assertEqual(reset_res.status_code, 200)

        # Login with new password + CAPTCHA
        cap_res = self.client.get("/api/auth/captcha")
        self.assertEqual(cap_res.status_code, 200)
        login_res = self.client.post(
            "/api/auth/login",
            json={
                "login_id": uid,
                "password": "newpass999",
                "captcha_id": cap_res.json()["captcha_id"],
                "captcha_text": "PASS",
                "portal": "customer",
            },
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(login_res.json()["user"]["user_id"], uid)

    def test_ocr_and_full_order_lifecycle(self):
        # 1. OCR text extraction
        ocr_res = self.client.post(
            "/api/customer/ocr/upload",
            data={"custom_text": "Aashirvaad Atta 5 kg\nTata Salt 1 kg"},
        )
        self.assertEqual(ocr_res.status_code, 200)
        items = ocr_res.json()["data"]["items"]
        self.assertGreaterEqual(len(items), 2)

        # 2. Compare stores
        cmp_res = self.client.post(
            "/api/customer/stores/compare_all",
            json={"items": [{"name": it["name"], "quantity": it["quantity"], "unit": it["unit"]} for it in items]},
        )
        self.assertEqual(cmp_res.status_code, 200)
        self.assertGreaterEqual(cmp_res.json()["stores_count"], 2)

        # 3. Create order as seeded customer (id=2) for store 1
        cust = self.client.post("/api/auth/quick_switch?role=customer").json()["user"]
        delv = self.client.post("/api/auth/quick_switch?role=delivery").json()["user"]

        create_res = self.client.post(
            f"/api/customer/orders/create?customer_id={cust['id']}",
            json={
                "store_id": 1,
                "delivery_address": "12th Main, Indiranagar",
                "payment_mode": "UPI",
                "items": items,
            },
        )
        self.assertEqual(create_res.status_code, 200)
        order_id = create_res.json()["order"]["id"]

        # 4. Stream UPI QR PNG
        qr_res = self.client.get(f"/api/payment/qr_image?order_id={order_id}")
        self.assertEqual(qr_res.status_code, 200)
        self.assertEqual(qr_res.headers.get("content-type"), "image/png")

        # 5. Merchant quick confirm
        pack_res = self.client.post(f"/api/merchant/orders/{order_id}/quick_confirm")
        self.assertEqual(pack_res.status_code, 200)
        self.assertEqual(pack_res.json()["order_status"], "PACKING_CONFIRMED")

        # 6. Customer accepts order
        accept_res = self.client.post(
            f"/api/customer/orders/accept?customer_id={cust['id']}",
            json={"order_id": order_id, "payment_mode": "UPI", "transaction_ref": "UTR12345"},
        )
        self.assertEqual(accept_res.status_code, 200)
        delivery_code = accept_res.json()["delivery_code"]

        # 7. Delivery partner accepts gig
        delv_accept = self.client.post(
            f"/api/delivery/orders/accept?delivery_id={delv['id']}",
            json={"order_id": order_id},
        )
        self.assertEqual(delv_accept.status_code, 200)

        # Cannot cancel once OUT_FOR_DELIVERY
        cancel_fail = self.client.post(
            f"/api/orders/{order_id}/cancel?customer_id={cust['id']}",
            json={"reason": "Too late"},
        )
        self.assertEqual(cancel_fail.status_code, 400)

        # 8. Delivery verify and complete
        verify_res = self.client.post(
            f"/api/delivery/orders/verify_and_complete?delivery_id={delv['id']}",
            json={"order_id": order_id, "delivery_code": delivery_code},
        )
        self.assertEqual(verify_res.status_code, 200)
        self.assertEqual(verify_res.json()["order_status"], "DELIVERED")

    def test_order_cancellation_when_pending(self):
        cust = self.client.post("/api/auth/quick_switch?role=customer").json()["user"]
        create_res = self.client.post(
            f"/api/customer/orders/create?customer_id={cust['id']}",
            json={
                "store_id": 1,
                "delivery_address": "Indiranagar",
                "payment_mode": "COD",
                "items": [{"name": "Tata Salt", "quantity": 1, "unit": "kg"}],
            },
        )
        self.assertEqual(create_res.status_code, 200)
        order_id = create_res.json()["order"]["id"]

        cancel_res = self.client.post(
            f"/api/orders/{order_id}/cancel?customer_id={cust['id']}",
            json={"reason": "Ordered by mistake"},
        )
        self.assertEqual(cancel_res.status_code, 200)
        self.assertEqual(cancel_res.json()["order_status"], "CANCELLED")


if __name__ == "__main__":
    unittest.main()
