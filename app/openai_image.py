import base64
import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


VOLCENGINE_ENDPOINT = os.getenv("JIMENG_ENDPOINT", "https://visual.volcengineapi.com")
VOLCENGINE_REGION = os.getenv("VOLCENGINE_REGION", "cn-north-1")
VOLCENGINE_SERVICE = os.getenv("VOLCENGINE_SERVICE", "cv")
VOLCENGINE_VERSION = os.getenv("VOLCENGINE_API_VERSION", "2022-08-31")
JIMENG_REQ_KEY = os.getenv("JIMENG_REQ_KEY", "jimeng_t2i_v40")
POLL_INTERVAL_SECONDS = float(os.getenv("JIMENG_POLL_INTERVAL_SECONDS", "2"))
POLL_MAX_ATTEMPTS = int(os.getenv("JIMENG_POLL_MAX_ATTEMPTS", "60"))
logger = logging.getLogger(__name__)


class ImageEditError(Exception):
    pass


def _env_first(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return None


def _sha256_hex(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sign(key: bytes, value: str) -> bytes:
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).digest()


def _sign_v4_headers(
    method: str,
    endpoint: str,
    query_params: dict[str, str],
    body: bytes,
    access_key: str,
    secret_key: str,
) -> dict[str, str]:
    parsed = urllib.parse.urlparse(endpoint)
    host = parsed.netloc
    canonical_uri = parsed.path or "/"
    canonical_query = urllib.parse.urlencode(sorted(query_params.items()))
    payload_hash = _sha256_hex(body)
    request_time = dt.datetime.now(dt.timezone.utc)
    amz_date = request_time.strftime("%Y%m%dT%H%M%SZ")
    datestamp = request_time.strftime("%Y%m%d")

    canonical_headers = (
        f"content-type:application/json\n"
        f"host:{host}\n"
        f"x-content-sha256:{payload_hash}\n"
        f"x-date:{amz_date}\n"
    )
    signed_headers = "content-type;host;x-content-sha256;x-date"

    canonical_request = "\n".join(
        [
            method,
            canonical_uri,
            canonical_query,
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )
    credential_scope = f"{datestamp}/{VOLCENGINE_REGION}/{VOLCENGINE_SERVICE}/request"
    string_to_sign = "\n".join(
        [
            "HMAC-SHA256",
            amz_date,
            credential_scope,
            _sha256_hex(canonical_request.encode("utf-8")),
        ]
    )

    k_date = _sign(secret_key.encode("utf-8"), datestamp)
    k_region = _sign(k_date, VOLCENGINE_REGION)
    k_service = _sign(k_region, VOLCENGINE_SERVICE)
    k_signing = _sign(k_service, "request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    authorization = (
        "HMAC-SHA256 "
        f"Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, "
        f"Signature={signature}"
    )

    return {
        "Authorization": authorization,
        "Content-Type": "application/json",
        "Host": host,
        "X-Content-Sha256": payload_hash,
        "X-Date": amz_date,
    }


def _request_json(action: str, payload: dict[str, object], access_key: str, secret_key: str) -> dict[str, object]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    query_params = {
        "Action": action,
        "Version": VOLCENGINE_VERSION,
    }
    headers = _sign_v4_headers(
        method="POST",
        endpoint=VOLCENGINE_ENDPOINT,
        query_params=query_params,
        body=body,
        access_key=access_key,
        secret_key=secret_key,
    )
    url = f"{VOLCENGINE_ENDPOINT}?{urllib.parse.urlencode(query_params)}"
    request = urllib.request.Request(url, data=body, method="POST", headers=headers)

    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise ImageEditError(f"Jimeng API error: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ImageEditError(f"Network error while calling Jimeng API: {exc}") from exc


def _extract_data(payload: dict[str, object]) -> dict[str, object]:
    data = payload.get("data")
    if isinstance(data, dict):
        return data
    return {}


def _extract_task_id(payload: dict[str, object]) -> str | None:
    data = _extract_data(payload)
    for key in ("task_id", "id"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _extract_image_urls(payload: dict[str, object]) -> list[str]:
    candidates: list[object] = []
    data = _extract_data(payload)
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    candidates.extend(
        [
            data.get("image_urls"),
            data.get("images"),
            data.get("result_image_urls"),
            result.get("image_urls") if result else None,
            result.get("images") if result else None,
            payload.get("image_urls"),
        ]
    )

    urls: list[str] = []
    for candidate in candidates:
        if isinstance(candidate, list):
            for item in candidate:
                if isinstance(item, str):
                    urls.append(item)
                elif isinstance(item, dict):
                    url = item.get("url")
                    if isinstance(url, str):
                        urls.append(url)
    return urls


def _extract_image_base64_list(payload: dict[str, object]) -> list[str]:
    data = _extract_data(payload)
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    candidates: list[object] = [
        data.get("binary_data_base64"),
        data.get("image_base64"),
        data.get("generated_images"),
        result.get("binary_data_base64") if result else None,
        result.get("image_base64") if result else None,
        payload.get("binary_data_base64"),
    ]

    items: list[str] = []
    for candidate in candidates:
        if isinstance(candidate, list):
            for item in candidate:
                if isinstance(item, str) and item:
                    items.append(item)
                elif isinstance(item, dict):
                    value = item.get("binary_data_base64") or item.get("image_base64") or item.get("data")
                    if isinstance(value, str) and value:
                        items.append(value)
        elif isinstance(candidate, str) and candidate:
            items.append(candidate)
    return items


def _extract_error_message(payload: dict[str, object]) -> str | None:
    for key in ("message", "msg"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value

    data = _extract_data(payload)
    for key in ("message", "msg", "status_msg"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _download_image(url: str, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{uuid.uuid4().hex}.png"
    request = urllib.request.Request(url, method="GET")

    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            output_path.write_bytes(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise ImageEditError(f"Failed to download generated image: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ImageEditError(f"Network error while downloading generated image: {exc}") from exc

    return output_path


def _write_base64_image(image_base64: str, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{uuid.uuid4().hex}.png"
    output_path.write_bytes(base64.b64decode(image_base64))
    return output_path


def edit_image(image_path: Path, prompt: str, output_dir: Path) -> Path:
    access_key = _env_first("VOLCENGINE_ACCESS_KEY", "JIMENG_API_KEY", "ARK_ACCESS_KEY")
    secret_key = _env_first("VOLCENGINE_SECRET_KEY", "JIMENG_API_SECRET", "JIMENG_SECRET_KEY", "ARK_SECRET_KEY")
    if not access_key or not secret_key:
        raise ImageEditError(
            "VOLCENGINE_ACCESS_KEY and VOLCENGINE_SECRET_KEY are not set."
        )

    image_base64 = base64.b64encode(image_path.read_bytes()).decode("utf-8")
    submit_payload = {
        "req_key": JIMENG_REQ_KEY,
        "prompt": prompt,
        "binary_data_base64": [image_base64],
        "return_url": True,
    }
    submit_result = _request_json("CVSync2AsyncSubmitTask", submit_payload, access_key, secret_key)

    task_id = _extract_task_id(submit_result)
    if not task_id:
        error_message = _extract_error_message(submit_result) or json.dumps(submit_result, ensure_ascii=False)
        raise ImageEditError(f"Jimeng submit task failed: {error_message}")

    for _ in range(POLL_MAX_ATTEMPTS):
        time.sleep(POLL_INTERVAL_SECONDS)
        poll_payload = {
            "req_key": JIMENG_REQ_KEY,
            "task_id": task_id,
        }
        poll_result = _request_json("CVSync2AsyncGetResult", poll_payload, access_key, secret_key)
        logger.info("Jimeng poll result: %s", json.dumps(poll_result, ensure_ascii=False))
        data = _extract_data(poll_result)
        status = str(data.get("status") or "").lower()

        image_urls = _extract_image_urls(poll_result)
        if image_urls:
            return _download_image(image_urls[0], output_dir)

        image_base64_list = _extract_image_base64_list(poll_result)
        if image_base64_list:
            return _write_base64_image(image_base64_list[0], output_dir)

        if status in {"failed", "error"}:
            error_message = _extract_error_message(poll_result) or json.dumps(poll_result, ensure_ascii=False)
            raise ImageEditError(f"Jimeng task failed: {error_message}")

        if status in {"done", "success", "succeeded"}:
            error_message = json.dumps(poll_result, ensure_ascii=False)
            raise ImageEditError(f"Jimeng task completed but returned no usable image data: {error_message}")

    raise ImageEditError("Jimeng task timed out while waiting for the generated image.")
