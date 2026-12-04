from django.core.management.base import BaseCommand

from apps.core import demo


class Command(BaseCommand):
    help = "商談用のデモデータ（架空の顧客・注文・請求など）を作成します。"

    def add_arguments(self, parser):
        parser.add_argument("--skip-user", action="store_true", help="デモ用アカウントを作成しない")

    def handle(self, *args, **options):
        if not options["skip_user"]:
            demo.ensure_demo_user(stdout=self.stdout)
        demo.seed(stdout=self.stdout)
        self.stdout.write(self.style.SUCCESS("完了しました。python manage.py runserver で起動できます。"))
