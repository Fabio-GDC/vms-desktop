"""Emissão de tokens na máquina que administra o LiveKit."""
import argparse
import os
from datetime import timedelta

from livekit import api


def issue_token(identity, name, room, role, key, secret, ttl_seconds=7200):
    grants = api.VideoGrants(
        room_join=True,
        room=room,
        can_publish=role == "client",
        can_subscribe=role == "panel",
        can_publish_data=False,
        can_publish_sources=["screen_share"] if role == "client" else [],
    )
    return (
        api.AccessToken(key, secret)
        .with_identity(identity)
        .with_name(name)
        .with_ttl(timedelta(seconds=ttl_seconds))
        .with_grants(grants)
        .to_jwt()
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["client", "panel"])
    parser.add_argument("identity")
    parser.add_argument("--name")
    parser.add_argument("--room", default="vms")
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    key, secret = "devkey", "secret"
    if not args.dev:
        key = os.getenv("LIVEKIT_API_KEY")
        secret = os.getenv("LIVEKIT_API_SECRET")
        if not key or not secret:
            parser.error("Defina LIVEKIT_API_KEY e LIVEKIT_API_SECRET na central.")
    print(issue_token(args.identity, args.name or args.identity, args.room, args.role, key, secret))


if __name__ == "__main__":
    main()
