from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core import demo


class Command(BaseCommand):
    help = "デモデータをすべて消して初期状態に戻します（デモ環境専用・--yes が必須）。"

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="データを消すことを確認済みである場合に指定する（必須）")
        parser.add_argument("--seed", action="store_true", help="消したあと、続けてデモデータを作り直す")

    def handle(self, *args, **options):
        if not settings.DEMO_ENVIRONMENT:
            raise CommandError(
                "この環境はデモ環境ではないため、reset_demo は実行できません。"
                "（デモ環境でのみ、環境変数 DEMO_ENVIRONMENT=True を設定してください）")
        if not options["yes"]:
            raise CommandError(
                "顧客・注文・請求などのデータをすべて消去します。"
                "実行する場合は --yes を付けてください： python manage.py reset_demo --yes")
        with transaction.atomic():
            demo.wipe()
        self.stdout.write(self.style.SUCCESS("デモデータを消去しました（利用者アカウントは残しています）。"))
        if options["seed"]:
            demo.ensure_demo_user(stdout=self.stdout)
            demo.seed(stdout=self.stdout)
            self.stdout.write(self.style.SUCCESS("デモデータを作り直しました。"))
