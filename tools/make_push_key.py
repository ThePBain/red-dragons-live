#!/usr/bin/env python3
"""Make the push key for goal alerts from the app (Web Push). Run once, by you:

    cd ~/rink-tracker-next && /usr/bin/python3 tools/make_push_key.py | gh secret set VAPID_PRIVATE_KEY -R ThePBain/red-dragons-live

The public half goes into supabase.json (public by design: every phone needs it to turn alerts on).
The private half goes only to the pipe, straight into the GitHub secret; it's never saved or shown.
A new pair turns off every phone's alerts, so this refuses to replace an existing key unless you
add --new (only if the first run's secret didn't get set). Needs the cryptography library
(/usr/bin/python3 on the Mac has it).
"""
import base64
import json
import os
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

CFG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "supabase.json")


def main():
    if sys.stdout.isatty():
        sys.exit("Pipe this into `gh secret set VAPID_PRIVATE_KEY -R ThePBain/red-dragons-live` "
                 "(see the top of this file); it won't print the private key to the screen.")
    cfg = json.load(open(CFG))
    if cfg.get("vapid_public_key") and "--new" not in sys.argv:
        sys.exit("supabase.json already has a push key; a new one turns off every phone's alerts. "
                 "Add --new only if the first run's GitHub secret didn't get set.")
    key = ec.generate_private_key(ec.SECP256R1())
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    cfg["vapid_public_key"] = base64.urlsafe_b64encode(pub).rstrip(b"=").decode()
    with open(CFG, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    sys.stdout.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()).decode())
    print("Public key saved in supabase.json; the private key went to the pipe.", file=sys.stderr)


if __name__ == "__main__":
    main()
