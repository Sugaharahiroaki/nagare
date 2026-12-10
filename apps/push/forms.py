from django import forms

from apps.core.forms import StyledFormMixin

from .models import PushSettings


class PushSettingsForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = PushSettings
        fields = ["on_order_received", "on_order_completed"]
