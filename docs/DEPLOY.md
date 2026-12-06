# VPS への設置手順（デモ環境）

対象：NAGARE のデモ版を Linux の VPS（Rocky Linux 9／10 を想定）に置く作業者。
`<ドメイン>`・`<サーバー>` などは、実際の値に置き換えてください。ほかのシステムが動いているサーバーに同居させる前提で、**既存の設定は書き換えず、追加だけ**で進めます。

構成：`ブラウザ → Web サーバー（HTTPS・443）→ Gunicorn（127.0.0.1:8010）→ Django`。CSS・画像は WhiteNoise が配信します。データベースは SQLite です。

## 0. 事前に必要なもの

- サーバーに SSH で入れること（sudo が使えるユーザー）
- DNS：`<ドメイン>` の A レコードがサーバーの IP を向いていること（`dig +short <ドメイン>` で確認）
- さくらの VPS の場合：コントロールパネルの「パケットフィルター」で **80 と 443 を許可**（初期状態は 22 のみ）

## 1. 最初に、中を見るだけの確認

何も変更せず、次を確認して結果を控えます。

```bash
cat /etc/os-release | head -3
python3 --version                      # 3.12 以上が必要
sudo ss -tlnp                          # 使用中のポート（80・443・8010 を誰が使っているか）
systemctl list-units --type=service --state=running | grep -Ei 'nginx|caddy|httpd|docker|gunicorn'
sudo firewall-cmd --list-all           # firewalld の状態
getenforce                             # SELinux の状態
```

判断：

- 8010 が使用中なら、別の空きポートにします（以降の 8010 を読み替え）。
- nginx・Caddy・Apache のどれかが 80／443 を使っていれば、**その Web サーバーに設定を1つ追加**します（手順 5）。
- Docker のリバースプロキシ（Traefik など）が 80／443 を使っている場合は、そこにルートを追加します。新しい Web サーバーは入れません。
- 何も動いていなければ、Caddy か nginx を新しく入れます。

## 2. 専用ユーザーとフォルダ

```bash
sudo dnf install -y git python3 python3-pip
sudo useradd --system --create-home --home-dir /opt/nagare --shell /sbin/nologin nagare
sudo -u nagare git clone https://github.com/<アカウント>/nagare.git /opt/nagare/app
sudo -u nagare python3 -m venv /opt/nagare/venv
sudo -u nagare /opt/nagare/venv/bin/pip install -r /opt/nagare/app/requirements.txt
```

`/home` の下ではなく `/opt` に置くのは、SELinux が有効なとき systemd から実行できるようにするためです。

## 3. 環境変数（`/opt/nagare/app/.env`）

```bash
cd /opt/nagare/app
sudo -u nagare cp .env.example .env
sudo -u nagare /opt/nagare/venv/bin/python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
sudo -u nagare vi .env
sudo chmod 600 .env
```

書き換える項目：

| 変数 | 値 |
| --- | --- |
| `SECRET_KEY` | 上で生成した値（引用符で囲む） |
| `DEBUG` | `False` |
| `ALLOWED_HOSTS` | `<ドメイン>` |
| `CSRF_TRUSTED_ORIGINS` | `https://<ドメイン>` |
| `DEMO_MODE` / `DEMO_ENVIRONMENT` | `True` / `True` |
| `DEMO_USER_NAME` / `DEMO_USER_PASSWORD` | デモ用ログイン（値は運用者が決める。リポジトリには書かない） |

会社名などの表示情報は `.env.example` の値のままで動きます。

## 4. データベース・静的ファイル・起動設定

```bash
cd /opt/nagare/app
sudo -u nagare /opt/nagare/venv/bin/python manage.py migrate
sudo -u nagare /opt/nagare/venv/bin/python manage.py collectstatic --noinput
sudo -u nagare /opt/nagare/venv/bin/python manage.py seed_demo
sudo -u nagare /opt/nagare/venv/bin/python manage.py check --deploy
```

`/etc/systemd/system/nagare.service`：

```ini
[Unit]
Description=NAGARE demo (Gunicorn)
After=network.target

[Service]
User=nagare
Group=nagare
WorkingDirectory=/opt/nagare/app
ExecStart=/opt/nagare/venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8010 --workers 2 --timeout 60
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now nagare
curl -sI -H "Host: <ドメイン>" -H "X-Forwarded-Proto: https" http://127.0.0.1:8010/login/ | head -1   # 200 を確認
```

## 5. Web サーバーと HTTPS

Django は `X-Forwarded-Proto: https` を見て HTTPS と判断します。このヘッダーを必ず渡してください（渡さないとリダイレクトが止まらなくなります）。

### nginx の場合（設定ファイルを1つ追加）

`/etc/nginx/conf.d/nagare.conf`：

```nginx
server {
    listen 80;
    server_name <ドメイン>;
    location / {
        proxy_pass http://127.0.0.1:8010;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

```bash
sudo setsebool -P httpd_can_network_connect 1      # SELinux が Enforcing のとき必須
sudo nginx -t && sudo systemctl reload nginx        # -t が通らなければ reload しない
sudo dnf install -y epel-release && sudo dnf install -y certbot python3-certbot-nginx
sudo certbot --nginx -d <ドメイン>                  # HTTPS 化と自動更新
```

### Caddy の場合（Caddyfile に追記）

```caddy
<ドメイン> {
    reverse_proxy 127.0.0.1:8010
}
```

Caddy は証明書の取得・更新と `X-Forwarded-Proto` の付与を自動で行います。`sudo systemctl reload caddy`。

### ファイアウォール

```bash
sudo firewall-cmd --permanent --add-service=http --add-service=https && sudo firewall-cmd --reload
```

## 6. 確認

```bash
curl -sI https://<ドメイン>/login/ | head -1        # HTTP/2 200
curl -sI https://<ドメイン>/static/css/app.css | head -1   # 200（CSS が配信されている）
```

ブラウザで `https://<ドメイン>/` を開き、ログイン → ホーム画面 → お客様の登録まで確認します。同居しているほかのシステムが、作業前と同じように動いていることも確認します。

## 7. デモデータの毎朝の作り直し（任意）

デモデータは作成日が基準なので、日をまたぐと確認事項の件数などがずれます。毎朝 5 時に作り直す場合：

`/etc/systemd/system/nagare-reseed.service`：

```ini
[Unit]
Description=NAGARE demo data reseed

[Service]
Type=oneshot
User=nagare
WorkingDirectory=/opt/nagare/app
ExecStart=/opt/nagare/venv/bin/python manage.py reset_demo --yes --seed
```

`/etc/systemd/system/nagare-reseed.timer`：

```ini
[Unit]
Description=Reseed NAGARE demo data every morning

[Timer]
OnCalendar=*-*-* 05:00:00 Asia/Tokyo
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now nagare-reseed.timer
```

デモで登録したデータも毎朝消えます。残したい場合は設定しないでください。

## 8. 更新するとき

```bash
cd /opt/nagare/app
sudo -u nagare git pull
sudo -u nagare /opt/nagare/venv/bin/pip install -r requirements.txt
sudo -u nagare /opt/nagare/venv/bin/python manage.py migrate
sudo -u nagare /opt/nagare/venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart nagare
```

## 9. 取り外すとき

```bash
sudo systemctl disable --now nagare nagare-reseed.timer
sudo rm /etc/systemd/system/nagare.service /etc/systemd/system/nagare-reseed.*
sudo rm /etc/nginx/conf.d/nagare.conf && sudo systemctl reload nginx    # nginx の場合
sudo userdel -r nagare
```

## 困ったとき

| 症状 | 確認すること |
| --- | --- |
| 502 Bad Gateway | `systemctl status nagare`、`journalctl -u nagare -n 50`。SELinux なら `httpd_can_network_connect` |
| リダイレクトが止まらない | Web サーバーが `X-Forwarded-Proto` を渡しているか |
| 400 Bad Request | `.env` の `ALLOWED_HOSTS` がドメインと一致しているか |
| ログインで 403（CSRF） | `.env` の `CSRF_TRUSTED_ORIGINS` が `https://<ドメイン>` か |
| 画面のデザインが崩れる | `collectstatic` を実行したか |
| 外から開けない | firewalld、VPS 事業者のパケットフィルター（80・443）、DNS |
