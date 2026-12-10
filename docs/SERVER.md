# 本番サーバーの構成

NAGARE の本番（https://nagare.tomoni-lab.com）を動かしているサーバーの作りと、日々の手入れの方法です。

## 構成

| もの | 内容 |
|---|---|
| サーバー | さくらの VPS（4 コア・メモリ 4GB）、Ubuntu 26.04、IP `153.127.22.180` |
| アプリ | `/opt/nagare/app`（GitHub の main と同じ内容）。`nagare` ユーザーで動く |
| Python | `/opt/nagare/venv`（Python 3.14） |
| 起動 | `nagare.service`（Gunicorn、`127.0.0.1:8010`、ワーカー 3） |
| 入口 | nginx（`/etc/nginx/sites-available/nagare`）。HTTPS の証明書は certbot が自動更新 |
| データベース | PostgreSQL 18、データベース名 `nagare`。`nagare` ユーザーがパスワードなしでつなぐ（peer 認証） |
| 設定 | `/opt/nagare/app/.env`（Git には入れない） |
| ファイアウォール | ufw で SSH・80・443 だけ開ける。さくらのパケットフィルターでも同じ 3 つを開ける |

`deploy/` にあるファイルが、サーバーに置いてあるものの原本です。サーバー側のファイルは push では書き換わらないので、変えたときは手で置き直します。

| `deploy/` のファイル | サーバーでの置き場所 |
|---|---|
| `nagare.service` | `/etc/systemd/system/` |
| `nagare-auto-update`、`nagare-backup` | `/usr/local/sbin/`（root 所有、実行可） |
| `nagare-auto-update.service`・`.timer`、`nagare-backup.service`・`.timer` | `/etc/systemd/system/` |
| `sudoers-nagare-auto-update` | `/etc/sudoers.d/nagare-auto-update`（権限 440） |
| `nginx-nagare.conf` | `/etc/nginx/sites-available/nagare` |

## 自動反映

GitHub の main に push すると、1 分以内に本番へ反映されます（`nagare-auto-update.timer`）。
反映の前にデータベースの控えを取り、反映後にログイン画面が開けなければ、コードとデータベースを反映前に戻します。

```
sudo journalctl -u nagare-auto-update -n 30 --no-pager   # 反映の記録
curl -s https://nagare.tomoni-lab.com/version/            # いま動いているコミット
```

## バックアップ

毎日 3:30 に、データベースとアップロードされたファイルを `/opt/nagare/backups` に保存します（`nagare-backup.timer`）。14 日分を残します。

```
sudo systemctl start nagare-backup.service               # いますぐ取る
sudo ls -l /opt/nagare/backups                           # 控えの一覧
sudo journalctl -u nagare-backup -n 10 --no-pager        # 記録
```

控えは同じサーバーの中にあります。サーバーそのものが壊れたときに備えるなら、ときどき手元の PC にも写しておきます。

```
ssh ubuntu@153.127.22.180 "sudo cat /opt/nagare/backups/db-YYYYMMDD-HHMMSS.dump" > nagare-db.dump
```

### 控えから戻す

データベースの中身が、控えを取った時点にすべて戻ります。それより後の入力は消えます。

```
sudo systemctl stop nagare.service
sudo -u nagare psql -d nagare -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'
sudo -u nagare pg_restore --no-owner -d nagare /opt/nagare/backups/db-YYYYMMDD-HHMMSS.dump
sudo systemctl start nagare.service
```

## よく使う操作

```
sudo systemctl status nagare.service                     # 動いているか
sudo systemctl restart nagare.service                    # 再起動（.env を変えたあとなど）
sudo journalctl -u nagare.service -n 50 --no-pager       # アプリの記録
sudo -u nagare sh -c "cd /opt/nagare/app && /opt/nagare/venv/bin/python manage.py changepassword kuraya"   # パスワード変更
```

## テストをサーバーで走らせるとき

`.env` は本番の設定なので、そのままでは HTTPS への転送でほとんどのテストが落ちます。転送を切って走らせます。
デモ表示を前提にした 3 件（`test_print_preview_is_marked_as_demo`、`test_seed_and_reset`、`test_all_pages_render`）は、本番の設定では失敗するのが正常です。

```
sudo -u postgres psql -c "ALTER ROLE nagare CREATEDB"
sudo -u nagare sh -c "cd /opt/nagare/app && SECURE_SSL_REDIRECT=False /opt/nagare/venv/bin/python manage.py test tests"
sudo -u postgres psql -c "ALTER ROLE nagare NOCREATEDB"
```
