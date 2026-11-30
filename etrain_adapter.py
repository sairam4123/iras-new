import asyncio
import json

from etrainlib import (
    CACHE_FOLDER,
    ETrainAllTrainsConfig,
    async_default_captcha_resolver,
)
from etrainlib._async import ETrainAPIAsync

# etrain.info data for geo_parser.py, on top of etrainlib (which does the requesting
# and parsing). Answers are cached here so re-running geo_parser doesn't refetch.

GEO_CACHE = CACHE_FOLDER / "geo"
GEO_CACHE.mkdir(exist_ok=True)

REQUEST_GAP_SEC = 0.5  # be gentle with etrain.info
TRAINS_PER_STATION = 10


class ETrainAdapter:
    def __init__(self, captcha_resolver=async_default_captcha_resolver):
        self.captcha_resolver = captcha_resolver
        self.etrain: ETrainAPIAsync | None = None
        self.requests = 0  # how many actually went to etrain.info, not the cache

    async def __aenter__(self):
        self.etrain = ETrainAPIAsync(captcha_resolver=self.captcha_resolver)
        await self.etrain.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.etrain.__aexit__(exc_type, exc_val, exc_tb)

    async def cached(self, name: str, fetch):
        path = GEO_CACHE / f"{name}.json"
        if path.exists():
            return json.loads(path.read_text())
        await asyncio.sleep(REQUEST_GAP_SEC)
        data = await fetch()
        self.requests += 1
        path.write_text(json.dumps(data))
        return data

    async def trains_at(self, stn_code: str, stn_name: str = "") -> list[dict]:
        # etrain.info goes by the code, the name only ends up in the page url
        config = ETrainAllTrainsConfig(limit=TRAINS_PER_STATION, weekday=-1)
        trains = await self.cached(
            f"trains_{stn_code}",
            lambda: self.etrain.get_all_trains(stn_code, stn_name, config),
        )
        return [{"no": t["train_no"], "name": t["train_name"]} for t in trains]

    async def route(self, train_no: str, train_name: str) -> list[str]:
        # station codes in the order the train stops at them
        stops = await self.cached(
            f"route_{train_no}",
            lambda: self.etrain.get_train_schedule(
                train_no, train_name.replace(" ", "-")
            ),
        )
        return [stop["code"].strip().upper() for stop in stops]
