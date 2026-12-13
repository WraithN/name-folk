"""Shared Tencent Cloud TTS plumbing for the name-audio build scripts.

Both scripts/tts-preview.py (the ten-name listening test) and
scripts/tts_build.py (the committed site/assets/audio library) sign requests
the same way, so the TC3-HMAC-SHA256 routine lives here once.

Credentials come from the environment or the git-ignored .dev.vars file:
    TENCENT_SECRET_ID=AKID...
    TENCENT_SECRET_KEY=...
Nothing in this module prints or persists the key.
"""

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
import uuid

HOST = "tts.tencentcloudapi.com"
SERVICE = "tts"
ACTION = "TextToVoice"
VERSION = "2019-08-23"

# 101001 = 智瑜, the standard Mandarin female voice validated in the preview.
DEFAULT_VOICE = "101001"


def load_dotenv():
    """Load .dev.vars from the repo root without overriding real env vars."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, ".dev.vars")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def _sign(secret_id, secret_key, payload):
    ts = int(time.time())
    date = time.strftime("%Y-%m-%d", time.gmtime(ts))
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    content_type = "application/json; charset=utf-8"

    canonical = "\n".join([
        "POST", "/", "",
        "content-type:" + content_type,
        "host:" + HOST,
        "",
        "content-type;host",
        hashlib.sha256(body.encode("utf-8")).hexdigest(),
    ])
    scope = f"{date}/{SERVICE}/tc3_request"
    to_sign = "\n".join([
        "TC3-HMAC-SHA256", str(ts), scope,
        hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    ])

    def h(key, msg):
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    k_date = h(("TC3" + secret_key).encode("utf-8"), date)
    k_service = h(k_date, SERVICE)
    k_signing = h(k_service, "tc3_request")
    signature = hmac.new(k_signing, to_sign.encode("utf-8"),
                         hashlib.sha256).hexdigest()

    headers = {
        "Authorization": (f"TC3-HMAC-SHA256 Credential={secret_id}/{scope}, "
                          f"SignedHeaders=content-type;host, Signature={signature}"),
        "Content-Type": content_type,
        "Host": HOST,
        "X-TC-Action": ACTION,
        "X-TC-Version": VERSION,
        "X-TC-Timestamp": str(ts),
    }
    return body, headers


def synth(text, voice=DEFAULT_VOICE, codec="mp3", primary_language=1):
    """Synthesise one short string. Returns decoded audio bytes.

    Reads credentials from the environment; call load_dotenv() first if they
    live in .dev.vars. Raises RuntimeError with the Tencent error code on any
    failure so a batch run can report the entry and continue.
    """
    sid = os.environ.get("TENCENT_SECRET_ID", "").strip()
    skey = os.environ.get("TENCENT_SECRET_KEY", "").strip()
    if not sid or not skey:
        raise RuntimeError(
            "missing TENCENT_SECRET_ID / TENCENT_SECRET_KEY "
            "(set them in the environment or .dev.vars)")

    payload = {
        "Text": text,
        "SessionId": str(uuid.uuid4()),
        "VoiceType": int(voice),
        "Volume": 0,
        "Speed": 0,
        "ProjectId": 0,
        "ModelType": 1,
        "PrimaryLanguage": primary_language,
        # The endpoint defaults to PCM WAV. The explicit codec keeps the
        # committed library around 4 KB per name instead of 35 KB.
        "Codec": codec,
        "SampleRate": 16000,
    }
    body, headers = _sign(sid, skey, payload)
    req = urllib.request.Request("https://" + HOST, data=body.encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read()[:300]!r}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"network: {e}")

    response = data.get("Response", {})
    if "Error" in response:
        err = response["Error"]
        raise RuntimeError(f"{err.get('Code')}: {err.get('Message')}")
    audio = response.get("Audio")
    if not audio:
        raise RuntimeError("empty Audio in response")
    return base64.b64decode(audio)
