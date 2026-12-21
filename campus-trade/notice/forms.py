from django import forms

from .models import Notice


class NoticeForm(forms.ModelForm):
    """发布公告的表单。

    故意不包含 campus、author 与 status：校区与发布人由视图根据登录用户的
    Membership 写入，状态默认为已发布，请求体中的这些字段不会生效（SEC: T-12 SR-04）。
    """

    SCOPE_CHOICES = (("campus", "仅本校区可见"), ("platform", "全平台可见"))
    scope = forms.ChoiceField(label="可见范围", choices=SCOPE_CHOICES, initial="campus")

    class Meta:
        model = Notice
        fields = ["title", "body"]
        widgets = {
            "title": forms.TextInput(attrs={"maxlength": 120, "placeholder": "例如：寒假期间交易安排"}),
            "body": forms.Textarea(attrs={"rows": 6, "maxlength": 4000}),
        }
