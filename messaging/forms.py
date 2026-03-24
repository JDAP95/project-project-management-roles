from django import forms
from django.contrib.auth import get_user_model
from .models import Chat
from assignments.models import Assignment

User = get_user_model()

class PrivateChatForm(forms.ModelForm):
    participants = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        widget=forms.CheckboxSelectMultiple
    )

    class Meta:
        model = Chat
        fields = ["participants", "name"]

    def __init__(self, *args, **kwargs):
        project = kwargs.pop("project", None)
        super().__init__(*args, **kwargs)

        if project:
            self.fields["participants"].queryset = User.objects.filter(
                assignments__project=project
            ).distinct()