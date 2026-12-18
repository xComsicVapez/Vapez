#!/usr/bin/env python3
"""Serves a Hubble camera's RTSP stream on a fixed local port so MediaMTX can record it.

Hubble cameras have no local RTSP server. They only stream through an encrypted
Orbweb tunnel that needs the camera's credentials from the Hubble cloud. This
signs in to the cloud, opens that tunnel with the code from the community Home
Assistant integration (jingle-jew/hubble-connected-home-assistant, installed as
the hubble_lib package next to this file), and relays it to --port. The stream is
then at rtsp://user:pass@127.0.0.1:<port>/blinkhd.
"""

import argparse
import asyncio
import json
import logging
import sys

import aiohttp

from hubble_lib.cloud import HubbleCloudClient
from hubble_lib.const import DIRECT_RTSP_PORT
from hubble_lib.orbweb.pool import OrbwebLanMappingPool

LOG = logging.getLogger("hubble_bridge")
KEY = "hubble"


def load_config(path):
    with open(path, encoding="utf-8") as file:
        config = json.load(file)
    if not config.get("login") or not config.get("password"):
        raise SystemExit(f"{path} needs \"login\" and \"password\"")
    return config


def pick_camera(cameras, wanted):
    usable = [camera for camera in cameras if camera.has_orbweb_credentials]
    if wanted:
        usable = [
            camera
            for camera in usable
            if wanted in (camera.name, camera.registration_id, camera.mac_address)
        ]
    if not usable:
        names = ", ".join(f"{c.name} ({c.registration_id[2:6]})" for c in cameras) or "none"
        raise SystemExit(f"No Hubble camera with video access found. Cameras on the account: {names}")
    return usable[0]


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.close()


async def run(args):
    config = load_config(args.config)
    async with aiohttp.ClientSession() as session:
        cloud = HubbleCloudClient(session)
        token = await cloud.async_authenticate(config["login"], config["password"])
        cameras, _ = await cloud.async_get_account_cameras(token, ())
        camera = pick_camera(cameras, config.get("camera"))
        LOG.info("Using camera %s (model %s)", camera.name, camera.model_code)

        pool = OrbwebLanMappingPool(
            session,
            {KEY: camera.orbweb_sid},
            auth_passwords={KEY: camera.orbweb_password},
            source_route_hosts={KEY: None},
            camera_aliases={KEY: camera.name},
        )
        lock = asyncio.Lock()

        async def handle(client_reader, client_writer):
            try:
                async with lock:
                    mapping = await pool.async_get_stable_mapping(KEY, DIRECT_RTSP_PORT)
                upstream_reader, upstream_writer = await asyncio.open_connection(mapping.host, mapping.port)
            except Exception as err:  # noqa: BLE001 - the client just retries
                LOG.warning("Could not reach the camera: %s: %s", type(err).__name__, err)
                client_writer.close()
                return
            await asyncio.gather(
                pipe(client_reader, upstream_writer),
                pipe(upstream_reader, client_writer),
            )

        server = await asyncio.start_server(handle, args.bind, args.port)
        LOG.info("Serving rtsp://user:pass@%s:%d/blinkhd", args.bind, args.port)
        try:
            async with server:
                await server.serve_forever()
        finally:
            await pool.async_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="/etc/hubble-bridge.json",
                        help='JSON file with "login", "password" and optionally "camera" (name or registration ID)')
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8655)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
