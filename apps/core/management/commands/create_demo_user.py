import getpass

from django.core.management.base import BaseCommand

from apps.core import demo


class Command(BaseCommand):
    help = "デモ用の管理者アカウントを作成します（すでにある場合はパスワードを更新します）。"

    def add_arguments(self, parser):
        parser.add_argument("--password", help="設定するパスワード（省略時は .env の DEMO_USER_PASSWORD）")
        parser.add_argument("--ask", action="store_true", help="パスワードをその場で入力する")

    def handle(self, *args, **options):
        password = options["password"]
        if options["ask"]:
            password = getpass.getpass("新しいパスワード: ")
        demo.ensure_demo_user(password=password, stdout=self.stdout)
        self.stdout.write(self.style.SUCCESS("完了しました。"))
