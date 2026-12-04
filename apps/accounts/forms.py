from django.contrib.auth.forms import AuthenticationForm

from apps.core.forms import StyledFormMixin


class LoginForm(StyledFormMixin, AuthenticationForm):
    error_messages = {
        "invalid_login": "利用者名またはパスワードが正しくありません。もう一度入力してください。",
        "inactive": "この利用者は現在使用できません。",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "利用者名"
        self.fields["password"].label = "パスワード"
