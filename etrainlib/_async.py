import datetime
from http.cookies import Morsel
import re
from typing import Awaitable, Callable, Mapping, cast
import aiohttp
from aiohttp import ClientResponse as Response
import bs4
from .constants import (
    API_VERSION,
    BASE_API,
    BASE_URL,
    CACHE_FOLDER,
    CAPTCHA_FOLDER,
    COMMON_HEADERS,
    AUTH_CACHE,
    ETrainAPIError,
    ETrainAllTrainsConfig,
    ETrainArrivalDepartureConfig,
    build_formdata,
    build_url,
    decode_hash,
)
from .parser import ETrainParser

__all__ = ["ETrainAPIAsync"]


class ETrainAPIAsync:
    def __init__(
        self,
        captcha_resolver: Callable[[str, list[str], str, str], Awaitable[str]],
        phpcookie=None,
        debug: bool = False,
    ):
        self.req_id = 0
        self.req_count = {}
        if AUTH_CACHE.exists():
            self._phpcookie = phpcookie or AUTH_CACHE.read_text()
        else:
            self._phpcookie = phpcookie
        self.session = aiohttp.ClientSession()
        self.session.headers.update(COMMON_HEADERS)
        self.session.cookie_jar.update_cookies(
            cast(Mapping[str, Morsel[str]], {"PHPSESSID": (self._phpcookie)})
        )
        self.captcha_handler = captcha_resolver
        self.parser = ETrainParser()
        self.debug = debug

    def _get_request_info(self, query):
        return {"reqID": self.req_id, "reqCount": 1}

    def _increment_request_info(self, query):
        self.req_id += 1

    async def _request(self, path: str = "", query: dict = {}, form_data: dict = {}):
        query = query or {}
        form_data = form_data or {}
        if self.debug:
            print("DEBUG: Requesting", path)
        async with self.session.post(
            url=build_url(
                BASE_API, path="ajax.php", query_dict=query | {"v": API_VERSION}
            ),
            data=build_formdata(form_data | self._get_request_info(query)),
            headers={"Referer": build_url(BASE_URL, path=path)},
        ) as res:
            res: Response
            if self.debug:
                print("DEBUG: Response", res.status, res.url)
            self._increment_request_info(query)
            try:
                json: dict = await res.json(content_type="text/html")
            except (ValueError, Exception) as e:
                raise e
            else:
                if "captcha" in json.get("sscript", {}):
                    curr_cookie = res.cookies.get("PHPSESSID")  # get new token
                    if not curr_cookie:
                        raise ETrainAPIError("failed to get new session token")
                    if not await self._update_cookie(curr_cookie):
                        raise ETrainAPIError("failed to update cookie")
                    if not await self.authenticate(json):
                        raise ETrainAPIError("failed to authenticate")
                    return await self._request(path, query, form_data)

                if "error" in json:
                    raise ETrainAPIError(json["error"])

            return json

    async def _update_cookie(self, _curr_cookie: Morsel[str]):
        if _curr_cookie != self._phpcookie:
            self._phpcookie = _curr_cookie.coded_value
            self.session.cookie_jar.update_cookies(
                cast(Mapping[str, Morsel[str]], {"PHPSESSID": self._phpcookie})
            )
            if self.debug:
                print("DEBUG: Setting new session token and authenticating...")
            return True
        return False

    async def authenticate(self, json_resp):
        code = json_resp.get("sscript")

        captcha_soup = bs4.BeautifulSoup(code, "html.parser")
        image = captcha_soup.find("img", attrs={"class": "captchaimage"})
        error = captcha_soup.find("span", attrs={"id": "captchaformerrormsg"})
        if error:
            error = error.get_text()
        captcha_btns = captcha_soup.find_all("a", attrs={"class": "capblock"})
        keys = [captcha.get_text() for captcha in captcha_btns]

        match = re.search(r"sD\s*=\s*'([^']+)'", code)
        # after a few wrong keys etrain.info wants the text in the image typed
        # instead, there are no keys and the form already has the captcha-text
        text_input = captcha_soup.find("input", attrs={"name": "captcha-text"})
        text_value = text_input.get("value") if text_input else None
        if not match and not text_value:
            print(
                "ERROR: Invalid captcha data found, writing to invalid-captcha.html for debugging"
            )
            (CACHE_FOLDER / "invalid-captcha.html").write_text(code)
            raise ETrainAPIError("invalid captchadata found", match)
        encoded_hash = match.group(1) if match else str(text_value)

        if not image:
            print(
                "ERROR: Invalid captcha image found, writing to invalid-captcha.html for debugging"
            )
            (CACHE_FOLDER / "invalid-captcha.html").write_text(code)
            raise ETrainAPIError("invalid captcha image found", image)
        async with self.session.get(BASE_URL + image.attrs["src"]) as res:
            res: Response
            if res.status != 200:
                raise ETrainAPIError("failed to fetch captcha image")
            captcha_file = f"{encoded_hash.replace('.', '_')}.png"
            (CAPTCHA_FOLDER / captcha_file).write_bytes(await res.read())

        key = await self.captcha_handler(
            encoded_hash, keys, str(error), str(CAPTCHA_FOLDER / captcha_file)
        )
        if match:
            try:
                index = keys.index(key)
            except (ValueError, IndexError):
                raise ETrainAPIError("invalid captcha key")
            decoded_hash = decode_hash(encoded_hash, index)
        else:
            decoded_hash = encoded_hash  # typed text, the form's value goes back as is

        new_json_resp = await self._request(
            "",
            {"q": "captcha"},
            form_data={"ctext": "", "captcha-code": key, "captcha-text": decoded_hash},
        )

        return new_json_resp["data"] == "1"

    async def get_live_station(
        self,
        stn_code: str,
        stn_name: str,
        config: ETrainArrivalDepartureConfig = ETrainArrivalDepartureConfig(),
    ):
        json_resp = await self._request(
            f"/station/{stn_name.replace(' ', '-')}-{stn_code.upper()}/live",
            query={"q": "larrdep"},
            form_data={"stn": stn_code.upper()},
        )
        return self.parser._parse_larrdep_data(json_resp, config)

    async def get_train_schedule(self, train_no: str, train_name: str):
        page = f"/train/{train_name}-{train_no}/schedule"
        json_resp = await self._request(
            page, query={"q": "page"}, form_data={"page": page}
        )  # Request page
        return self.parser._parse_train_schedule_info(json_resp)

    async def get_coach_positions(self, train_no: str, train_name: str):
        page = f"/train/{train_name}-{train_no}/schedule"
        json_resp = await self._request(
            page, query={"q": "page"}, form_data={"page": page}
        )  # Request page
        return self.parser._parse_coach_position(json_resp)

    async def get_all_trains(
        self,
        stn_code: str,
        stn_name: str,
        config: ETrainAllTrainsConfig = ETrainAllTrainsConfig(),
    ):
        json_resp = await self._request(
            f"/station/{stn_name.replace(' ', '-')}-{stn_code.upper()}/all",
            query={"q": "page"},
            form_data={
                "page": f"/station/{stn_name.replace(' ', '-')}-{stn_code.upper()}/all"
            },
        )
        return self.parser._parse_all_trains_data(json_resp, config)

    async def get_running_status(
        self, train_no: str, train_name: str, date: datetime.date, src_stn_code: str
    ):
        page = f"/train/{train_name}-{train_no}/live"
        json_resp = await self._request(
            page,
            query={"q": "runningstatus"},
            form_data={
                "train": train_no,
                "final": 1,
                "atstn": src_stn_code,
                "date": date.strftime("%d-%m-%Y"),
            },
        )
        return self.parser._parse_running_status_data(json_resp)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._phpcookie:
            AUTH_CACHE.write_text(self._phpcookie)
        await self.session.close()
