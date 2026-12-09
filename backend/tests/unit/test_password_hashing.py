"""Password hashing: Argon2id with a per-hash salt, an optional pepper, and upgrades
from legacy bcrypt hashes at sign-in."""
import bcrypt
import pytest

from app.helper.Config import settings
from app.helper.Security import Security

PEPPER = "p" * 40


@pytest.fixture
def no_pepper(monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_PEPPER", "")


@pytest.fixture
def pepper(monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_PEPPER", PEPPER)


def test_argon2id_with_strong_parameters_and_a_fresh_salt(no_pepper):
    a, b = Security.hash_password("Correct-Horse-1"), Security.hash_password("Correct-Horse-1")
    assert a.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert a != b                                   # a new random salt each time
    assert Security.verify_password("Correct-Horse-1", a)
    assert not Security.verify_password("correct-horse-1", a)
    assert not Security.password_needs_rehash(a)


def test_peppered_hash_needs_the_pepper(monkeypatch, pepper):
    hashed = Security.hash_password("Correct-Horse-1")
    assert hashed.startswith("p1$$argon2id$")
    assert Security.verify_password("Correct-Horse-1", hashed)
    assert not Security.verify_password("Correct-Horse-2", hashed)
    monkeypatch.setattr(settings, "PASSWORD_PEPPER", "q" * 40)      # a different pepper
    assert not Security.verify_password("Correct-Horse-1", hashed)
    monkeypatch.setattr(settings, "PASSWORD_PEPPER", "")            # the pepper went missing
    assert not Security.verify_password("Correct-Horse-1", hashed)


def test_legacy_bcrypt_still_verifies_and_asks_for_an_upgrade(no_pepper):
    legacy = bcrypt.hashpw(b"Correct-Horse-1", bcrypt.gensalt(rounds=4)).decode()
    assert Security.verify_password("Correct-Horse-1", legacy)
    assert not Security.verify_password("nope", legacy)
    assert Security.password_needs_rehash(legacy)


def test_adding_a_pepper_upgrades_unpeppered_hashes(monkeypatch, no_pepper):
    plain = Security.hash_password("Correct-Horse-1")
    monkeypatch.setattr(settings, "PASSWORD_PEPPER", PEPPER)
    assert Security.verify_password("Correct-Horse-1", plain)       # still signs in
    assert Security.password_needs_rehash(plain)


@pytest.mark.parametrize("junk", ["", "plaintext", "$argon2id$broken", "p1$garbage", "$2b$12$short"])
def test_malformed_hashes_never_verify(no_pepper, junk):
    assert not Security.verify_password("anything", junk)


def test_otp_hashes_are_salted_and_slow(no_pepper):
    h = Security.hash_otp("123456")
    assert h.startswith("$argon2id$") and Security.verify_otp("123456", h)
    assert not Security.verify_otp("123457", h)
