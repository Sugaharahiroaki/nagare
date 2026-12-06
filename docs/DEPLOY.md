# VPS への設置手順（デモ環境）

対象：NAGARE のデモ版を Linux の VPS（**Ubuntu 24.04 LTS** を想定）に置く作業者。Rocky Linux に置く場合は、末尾の「付録：Rocky Linux の場合」もあわせて見てください。
`<ドメイン>`・`<サーバー>` などは、実際の値に置き換えてください。ほかのシステムが動いているサーバーに同居させる場合も考えて、**既存の設定は書き換えず、追加だけ**で進めます。

構成：`ブラウザ → Web サーバー（HTTPS・443）→ Gunicorn（127.0.0.1:8010）→ Django`。CSS・画像は WhiteNoise が配信します。データベースは SQLite です。

## 0. 事前に必要なもの

- サーバーに SSH で入れること（sudo が使えるユーザー）
- DNS：`<ドメイン>` の A レコードがサーバーの IP を向いていること（`dig +short <ドメイン>` で確認）
- さくらの VPS の場合：コントロールパネルの「パケットフィルター」で **80 と 443 を許可**（初期状態は 22 のみ）

## 1. 最初に、中を見るだけの確認

何も変更せず、次を確認して結果を控えます。

```bash
cat /etc/os-release | head -3
python3 --version                      # 3.12（Ubuntu 24.04 の標準）
sudo ss -tlnp                          # 使用中のポート（80・443・8010 を誰が使っているか）
systemctl list-units --type=service --state=running | grep -Ei 'nginx|caddy|apache2|docker|gunicorn'
sudo ufw status                        # ファイアウォールの状態
```

判断：

- 8010 が使用中なら、別の空きポートにします（以降の 8010 を読み替え）。
- nginx・Caddy・Apache のどれかが 80／443 を使っていれば、**その Web サーバーに設定を1つ追加**します（手順 5）。
- Docker のリバースプロキシ（Traefik など）が 80／443 を使っている場合は、そこにルートを追加します。新しい Web サーバーは入れません。
- 何も動いていなければ、nginx を入れます：`sudo apt install -y nginx`

## 2. 専用ユーザーとフォルダ

`/opt/nagare` は nagare ユーザーのホームフォルダーになるため、ほかのユーザーは中に入れないことがあります。一般ユーザーのままだと `cd /opt/nagare/app` が `Permission denied` になるので、**手順 2〜4 と 8 は、先に `sudo -i` で root になってから**実行してください（各行の `sudo` は付けたままで動きます）。

```bash
sudo apt update
sudo apt install -y git python3-venv
sudo useradd --system --create-home --home-dir /opt/nagare --shell /usr/sbin/nologin nagare
cd /opt/nagare
sudo -u nagare git clone https://github.com/<アカウント>/nagare.git /opt/nagare/app
sudo -u nagare python3 -m venv /opt/nagare/venv
sudo -u nagare /opt/nagare/venv/bin/pip install -r /opt/nagare/app/requirements.txt
```

アプリ専用のユーザーで動かすので、同じサーバーのほかのシステムとファイルが混ざりません。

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

`check --deploy` で出る `security.W004`（HSTS）の警告は、デモでは意図して無効にしているため、そのままで構いません。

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

`/etc/nginx/sites-available/nagare`：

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
sudo ln -s /etc/nginx/sites-available/nagare /etc/nginx/sites-enabled/nagare
sudo nginx -t && sudo systemctl reload nginx        # -t が通らなければ reload しない
sudo apt install -y certbot python3-certbot-nginx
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

手順 1 の `sudo ufw status` が `Status: active` のときだけ、80 と 443 を開けます。

```bash
sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
```

`inactive` なら何もしなくて構いません。新しく ufw を有効にする場合は、**先に `sudo ufw allow OpenSSH`** を実行してください（しないと SSH が切れて入れなくなります）。

## 6. 確認

```bash
curl -sI https://<ドメイン>/login/ | head -1        # HTTP/2 200
curl -sI https://<ドメイン>/static/css/app.css | head -1   # 200（CSS が配信されている）
```

ブラウザで `https://<ドメイン>/` を開き、ログイン → ホーム画面 → お客様の登録まで確認します。同居しているほかのシステムがあれば、作業前と同じように動いていることも確認します。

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

手順 10 の自動反映を設定していれば、GitHub の `main` に push するだけで反映されます。手で反映する場合は次のとおりです。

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
sudo systemctl disable --now nagare nagare-reseed.timer nagare-auto-update.timer
sudo rm /etc/systemd/system/nagare.service /etc/systemd/system/nagare-reseed.* /etc/systemd/system/nagare-auto-update.*
sudo rm /usr/local/sbin/nagare-auto-update /etc/sudoers.d/nagare-auto-update
sudo rm /etc/nginx/sites-enabled/nagare /etc/nginx/sites-available/nagare && sudo systemctl reload nginx    # nginx の場合
sudo userdel -r nagare
```

## 10. GitHub に push したら自動で反映する

GitHub の `main` が進むと、1 分以内にサーバーが取り込み、`pip install`・`migrate`・`collectstatic`・再起動まで行います。

- 反映後にログイン画面が開けなければ、コードとデータベースを反映前に戻します。サイトは前の状態のまま動き続けます。
- 失敗したコミットは再挑戦しません。直して push し直せば、もう一度反映を試みます。

仕組み：

- `nagare-auto-update.timer` が 1 分ごとに、`/usr/local/sbin/nagare-auto-update` を nagare ユーザーで実行します。
- root 権限が要るのはアプリの再起動だけなので、sudoers ではそれだけを許可しています。
- スクリプトの元はリポジトリの `deploy/` にあります。設置先は root 所有なので、push で書き換わることはありません。スクリプトを変えたときは、下の設置をやり直してください。

設置（`sudo -i` で root になってから）：

```bash
cd /opt/nagare/app && sudo -u nagare git pull
install -m 755 deploy/nagare-auto-update /usr/local/sbin/nagare-auto-update
install -m 644 deploy/nagare-auto-update.service deploy/nagare-auto-update.timer /etc/systemd/system/
install -m 440 deploy/sudoers-nagare-auto-update /etc/sudoers.d/nagare-auto-update
visudo -cf /etc/sudoers.d/nagare-auto-update
systemctl daemon-reload && systemctl enable --now nagare-auto-update.timer
```

反映の結果は GitHub でも確認できます。

- push するたびに、リポジトリの「Actions」タブに「本番への反映」が 1 件ずつ並びます（設定：`.github/workflows/deploy.yml`）。
  - 「自動テスト」：GitHub 上でテストが通ったか。
  - 「本番への反映を確認」：本番の `https://<ドメイン>/version/`（いま動いているコミット番号だけを返すページ）が、push したコミットに 10 分以内に切り替わったか。
- ✗ になると、GitHub から通知メールが届きます。
- サーバーの鍵やパスワードは GitHub に預けていません。

| したいこと | コマンド |
| --- | --- |
| 反映の記録を見る | `sudo journalctl -t nagare-auto-update -n 30 --no-pager` |
| 失敗したコミットをもう一度試す | `sudo rm /opt/nagare/auto-update/failed` |
| 自動反映を止める | `sudo systemctl disable --now nagare-auto-update.timer` |

データベースが SQLite であることを前提にしています（反映前に `db.sqlite3` の控えを取ります）。PostgreSQL に切り替えるときは、スクリプトの控えの部分を直してください。

## 困ったとき

| 症状 | 確認すること |
| --- | --- |
| 502 Bad Gateway | `systemctl status nagare`、`journalctl -u nagare -n 50` |
| リダイレクトが止まらない | Web サーバーが `X-Forwarded-Proto` を渡しているか |
| 400 Bad Request | `.env` の `ALLOWED_HOSTS` がドメインと一致しているか |
| ログインで 403（CSRF） | `.env` の `CSRF_TRUSTED_ORIGINS` が `https://<ドメイン>` か |
| 画面のデザインが崩れる | `collectstatic` を実行したか |
| 外から開けない | ufw、VPS 事業者のパケットフィルター（80・443）、DNS |
| `python3 -m venv` で `ensurepip is not available` | `sudo apt install -y python3-venv` のあと、`/opt/nagare/venv` を消して作り直す |
| `cd: /opt/nagare/app: Permission denied` | `sudo -i` で root になってから実行する |

## 付録：Rocky Linux の場合

上の手順を、次のように読み替えます。

- **手順 1**：`sudo ufw status` の代わりに `sudo firewall-cmd --list-all` と `getenforce`（SELinux の状態）を確認します。
- **手順 2**：
  - Rocky Linux 9 は標準の `python3` が 3.9 で、Django 5.2 が入りません。`sudo dnf install -y git python3.12` で 3.12 を入れ、venv は `python3.12 -m venv /opt/nagare/venv` で作ります。
  - Rocky Linux 10 は `sudo dnf install -y git python3`（3.12）で、あとは上の手順どおりです。
  - `/home` の下ではなく `/opt` に置くのは、SELinux が有効なとき systemd から実行できるようにするためでもあります。
- **手順 5（nginx）**：
  - 設定ファイルは `/etc/nginx/conf.d/nagare.conf` に置きます（`ln -s` は不要）。
  - SELinux が Enforcing なら `sudo setsebool -P httpd_can_network_connect 1` が必須です（しないと 502）。
  - certbot は `sudo dnf install -y epel-release && sudo dnf install -y certbot python3-certbot-nginx`。依存パッケージが見つからなければ `sudo dnf config-manager --set-enabled crb` のあと再実行します。
- **手順 5（ファイアウォール）**：`sudo firewall-cmd --permanent --add-service=http --add-service=https && sudo firewall-cmd --reload`
- **手順 9**：nginx の設定は `sudo rm /etc/nginx/conf.d/nagare.conf` で消します。
