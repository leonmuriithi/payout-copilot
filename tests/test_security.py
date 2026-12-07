import unittest

from app.security import (InvalidToken, create_token, decode_token, hash_password,
                          verify_password, verify_unknown_user)

FAST = 1000  # low iteration count keeps the test suite quick


class PasswordTests(unittest.TestCase):
    def test_round_trip(self):
        stored = hash_password("correct horse", iterations=FAST)
        self.assertTrue(verify_password("correct horse", stored))
        self.assertFalse(verify_password("wrong", stored))

    def test_salted_so_hashes_differ(self):
        self.assertNotEqual(hash_password("same", iterations=FAST), hash_password("same", iterations=FAST))

    def test_malformed_stored_hash_is_rejected_not_raised(self):
        for bad in ["", "garbage", "a$b$c$d", None]:
            self.assertFalse(verify_password("x", bad))

    def test_unknown_user_check_always_fails(self):
        self.assertFalse(verify_unknown_user("anything"))


class TokenTests(unittest.TestCase):
    def test_round_trip(self):
        token = create_token("s3cret", "amina", "finance")
        claims = decode_token("s3cret", token)
        self.assertEqual((claims["sub"], claims["role"]), ("amina", "finance"))

    def test_wrong_secret_is_rejected(self):
        with self.assertRaises(InvalidToken):
            decode_token("other", create_token("s3cret", "amina", "finance"))

    def test_expired_token_is_rejected(self):
        old = create_token("s3cret", "amina", "finance", ttl_minutes=1, now=1_000_000)
        with self.assertRaises(InvalidToken):
            decode_token("s3cret", old)

    def test_tampered_token_is_rejected(self):
        token = create_token("s3cret", "amina", "viewer")
        with self.assertRaises(InvalidToken):
            decode_token("s3cret", token[:-2] + ("AA" if not token.endswith("AA") else "BB"))

    def test_garbage_is_rejected(self):
        with self.assertRaises(InvalidToken):
            decode_token("s3cret", "not.a.jwt")

    def test_alg_none_token_is_rejected(self):
        import base64, json
        b64 = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
        forged = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': 'x', 'role': 'admin', 'exp': 9999999999})}."
        with self.assertRaises(InvalidToken):
            decode_token("s3cret", forged)


if __name__ == "__main__":
    unittest.main()
