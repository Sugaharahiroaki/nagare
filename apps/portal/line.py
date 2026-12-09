"""LINE との通信（IDトークンの検証・webhook の署名確認・リプライメッセージ）。

ここ以外から LINE の API を直接呼ばないこと。テストではこのモジュールの関数を差し替える。
"""
import base64
import hashlib
import hmac
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

VERIFY_URL = "https://api.line.me/oauth2/v2.1/verify"
REPLY_URL = "https://api.line.me/v2/bot/message/reply"
TIMEOUT_SECONDS = 8
# 1回のリプライで送れる吹き出しの数と、1つの吹き出しの文字数（LINE の上限は 5,000 字）
MAX_BUBBLES = 5
MAX_BUBBLE_CHARS = 4000
# IDトークン（JWT）の形。形が違うものは LINE に問い合わせずに断る
ID_TOKEN_SHAPE = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")


class LineError(Exception):
    """LINE とのやり取りに失敗した。"""

    def __init__(self, message, *, expired=False):
        super().__init__(message)
        self.expired = expired


def _post(url, *, body, headers):
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise LineError(f"LINE が {exc.code} を返しました：{detail}", expired="expired" in detail.lower()) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LineError(f"LINE に接続できませんでした：{exc}") from exc
    try:
        return json.loads(raw or b"{}")
    except ValueError as exc:
        raise LineError("LINE からの応答を読み取れませんでした。") from exc


def verify_id_token(id_token):
    """LIFF で取得した IDトークンを LINE に確かめてもらい、LINE のユーザーID（sub）を返す。

    画面から送られてきたユーザーIDは信用せず、必ずこの結果を使う。
    """
    channel_id = settings.LINE_LOGIN_CHANNEL_ID
    if not channel_id:
        raise LineError("LINE_LOGIN_CHANNEL_ID が設定されていません。")
    if not isinstance(id_token, str) or len(id_token) > 4096 or not ID_TOKEN_SHAPE.match(id_token):
        raise LineError("IDトークンがないか、形が正しくありません。")
    payload = _post(
        VERIFY_URL,
        body=urllib.parse.urlencode({"id_token": id_token, "client_id": channel_id}).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    user_id = payload.get("sub")
    if payload.get("aud") != channel_id or not user_id or not isinstance(user_id, str):
        raise LineError("IDトークンの内容を確認できませんでした。")
    return user_id


def valid_signature(body, signature):
    """webhook の本文が、本当に LINE から届いたものかを確かめる（X-Line-Signature）。"""
    secret = settings.LINE_CHANNEL_SECRET
    if not secret or not signature:
        return False
    expected = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest())
    return hmac.compare_digest(expected, signature.encode("utf-8", "ignore"))


def reply(reply_token, texts):
    """webhook で受け取ったメッセージに返信する（リプライは通数に数えられない）。"""
    token = settings.LINE_CHANNEL_ACCESS_TOKEN
    if not token:
        raise LineError("LINE_CHANNEL_ACCESS_TOKEN が設定されていません。")
    messages = [{"type": "text", "text": text} for text in texts[:MAX_BUBBLES]]
    _post(
        REPLY_URL,
        body=json.dumps({"replyToken": reply_token, "messages": messages}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
