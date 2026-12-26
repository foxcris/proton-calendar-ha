"""Known-Answer-Tests für srp.py gegen die offiziellen ProtonMail/go-srp v0.0.7 Vektoren.

Vektoren: ProtonSrpTest.kt (proton-calendar-local-sync) — Username "jakubqa",
Passwort "abc123", Client-Secret 256 × 0x42.
"""

import base64

from proton_calendar_sync import srp

SALT = "yKlc5/CvObfoiw=="
MODULUS = (
    "W2z5HBi8RvsfYzZTS7qBaUxxPhsfHJFZpu3Kd6s1JafNrCCH9rfvPLrfuqocxWPgWDH2R8neK7PkNvjxto9TStuY5z7jAzWRvFWN9cQhAKkdWgy0JY6ywVn22+HFpF4cYesHrqFIKUPDMSSIlWjBVmEJZ/MusD44ZT29xcPrOqeZvwtCffKtGAIjLYPZIEbZKnDM1Dm3q2K/xS5h+xdhjnndhsrkwm9U9oyA2wxzSXFL+pdfj2fOdRwuR5nW0J2NFrq3kJjkRmpO/Genq1UW+TEknIWAb6VzJJJA244K/H8cnSx2+nSNZO3bbo6Ys228ruV9A8m6DhxmS+bihN3ttQ=="
)
SERVER_EPHEMERAL = (
    "l13IQSVFBEV0ZZREuRQ4ZgP6OpGiIfIjbSDYQG3Yp39FkT2B/k3n1ZhwqrAdy+qvPPFq/le0b7UDtayoX4aOTJihoRvifas8Hr3icd9nAHqd0TUBbkZkT6Iy6UpzmirCXQtEhvGQIdOLuwvy+vZWh24G2ahBM75dAqwkP961EJMh67/I5PA5hJdQZjdPT5luCyVa7BS1d9ZdmuR0/VCjUOdJbYjgtIH7BQoZs+KacjhUN8gybu+fsycvTK3eC+9mCN2Y6GdsuCMuR3pFB0RF9eKae7cA6RbJfF1bjm0nNfWLXzgKguKBOeF3GEAsnCgK68q82/pq9etiUDizUlUBcA=="
)
EXPECTED_HASHED_PASSWORD = "UHwyXL718YTYWiTYh8/LPLSBa7DgezL5QJXZEgzEeeomD0Mf62Zu6qNkQj0z/sDxf3fIGTn0U8gk4jWCBLMnmY5jPwvTX63SyvmWpF6LiMhWvz6bUZh+5z/hGQiI/YdRE4DW+2PXAmnGQJZ1MgTouDnLLavGuvSrC0qzzI37QNUDyAtFWwrXwbNqhpWUa1PQDJ+gHpQjnCXa7dVlpj5TQbDvPEZ9JrA7c37TopINerrBmU/jhcPUFp8EHwsScuRxxDBXIkYBP1gIVTtJSTPLXWKJlrdqNzHuJXxOrpeOiDjuIDFhWK2v/gXbyfwp53ph80VPd3eRPQWpCkO3iqKWUg=="
EXPECTED_CLIENT_EPHEMERAL = "K3tYJ+02aLujt2tkq1dNZ/5TJadBqnji71lGfBGnPHWWvi7jBKwFYyGSyvAuZ+TjI5lFaWHLsxkV3lBPlAijKayz8WA4vWwXZOLx0Y3xup0Hz6Jv7sJVNotgOSLNxAalpoSEfPEyIZoWZ8JwX8PjNZ5kP1gLmIibc3BZ7rq2wWEM+iGpbq5ugoZJf+arN+gdwi05B636nJVLHWRwtn6bnavVTLarOKbDqBs7EFF6OYGB2BBNNh+2DQmu7vxVs+lVqRd/b83+wp7E6fuiNUvDfKEcH6dIRQzER8kreM2mjqryIG2p0J9i45S5AUbIbIEobGcBbtf4qJNefsbdU+HxJA=="
EXPECTED_CLIENT_PROOF = "cgjjefW4R9TkxuGsWSkyAmHdSrFbu68/Zgn6WfHKhZBK6E8JewdLpwTL7jO4CnzhvDyz+j9IZlwkboKkCPdARo/18H3CbUNmD0tdCxYuu9gCR2Bxy29SM/yqNDem9pTnNCQr1mPJOaIFIrSJrw3d0vk9+GNWGlnAU9Kn7nwB4Z2d8D6o4oEKF5Lhxb1xLWgfrGSa81hFK+uEUAmJdVeQ/WxcS4LqGmMez+GK0vHhBoeKEBGFIJTYtx0IJ28tnVuBvPw5A7WCMmMW0WMx5NrB+Kmvna0GU8IgIXukaSnovCOKFuvGSJ3jVwhBkAVO0n5Lxr/FgbGDHYwF6leX8rRsdg=="
EXPECTED_SERVER_PROOF = "C2eZIapNutVVWqLUsMxDij/ToCSdnG0JJCiyX9DU6rDXDgUJPU1YlktgESy4UIe1gmUl3Uztrf1C4C3G9dK4iDqK4PZ84q2OabcqMlpJ2UjrrIijDOvpGe/ClvLdhlobLFvbLv/EpGkPK4SivqdVYTngJUNSjFgxnmc1NmsxYF8UR17QylrYqV0ne2rbSZvi3Z0x0lwAM0Iw+OsaWVDEWbbYp/OTKtQLbUEOSbyduNLO0C24m/leBQ6pMV91V6b6DuOGZAp5MfSK7BycIghpthDc5dgfpqyX66yKIufS3kVpg/mOsmU2gbPvdtPoO+By0suY7BBX12pqr5O+mlYJwA=="


# REQ-001
def test_hash_password_v3_matches_go_srp():
    salt = base64.b64decode(SALT)
    modulus = base64.b64decode(MODULUS)
    x = srp.hash_password_v3(b"abc123", salt, modulus)
    assert base64.b64encode(x).decode() == EXPECTED_HASHED_PASSWORD


# REQ-001
def test_srp_proofs_match_go_srp():
    client_secret = int.from_bytes(b"\x42" * 256, "big")
    proofs = srp.generate_proofs(
        username="jakubqa",
        password=b"abc123",
        salt_b64=SALT,
        modulus_b64=MODULUS,
        server_ephemeral_b64=SERVER_EPHEMERAL,
        client_secret=client_secret,
    )
    assert base64.b64encode(proofs.client_ephemeral).decode() == EXPECTED_CLIENT_EPHEMERAL
    assert base64.b64encode(proofs.client_proof).decode() == EXPECTED_CLIENT_PROOF
    assert base64.b64encode(proofs.expected_server_proof).decode() == EXPECTED_SERVER_PROOF


# REQ-001
def test_expand_hash_deterministic_256_bytes():
    h1 = srp.expand_hash(b"\x01\x02\x03")
    h2 = srp.expand_hash(b"\x01\x02\x03")
    assert len(h1) == 256
    assert h1 == h2


# REQ-001
def test_normalize_password_over_72_bytes():
    import hashlib

    long_pw = b"x" * 100
    assert srp.normalize_password(long_pw) == hashlib.sha512(long_pw).digest()
    short_pw = b"abc123"
    assert srp.normalize_password(short_pw) == short_pw
