"""The checked-in demo password file must load on Mosquitto 2.0 as well as 2.1."""

import base64
import hashlib
import hmac

from embodiq.broker import EXAMPLE

DEMO_PASSWORDS = {"robot-sim": "robot-sim-demo", "embodiq-host": "embodiq-host-demo"}


def test_demo_passwd_uses_a_format_mosquitto_2_0_accepts():
    # Mosquitto 2.0 (Ubuntu apt, CI) only reads `$7$` (sha512-pbkdf2) or `$6$`
    # entries with a 12-byte salt and 64-byte hash; anything else is dropped at
    # start ("Unable to decode password salt") and every login is refused.
    # 2.1's mosquitto_passwd writes 64-byte salts, so do not regenerate with it.
    entries = dict(line.split(":", 1) for line in (EXAMPLE / "passwd").read_text().split())
    assert entries.keys() == DEMO_PASSWORDS.keys()
    for user, encoded in entries.items():
        _, kind, iterations, salt, digest = encoded.split("$")
        salt, digest = base64.b64decode(salt), base64.b64decode(digest)
        assert kind == "7"
        assert len(salt) == 12, user
        assert len(digest) == 64, user
        expected = hashlib.pbkdf2_hmac("sha512", DEMO_PASSWORDS[user].encode(), salt, int(iterations))
        assert hmac.compare_digest(digest, expected), user
