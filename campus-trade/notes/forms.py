from django import forms

from .models import BODY_MAX_LENGTH


class OrderNoteForm(forms.Form):
    """发表留言的表单：只有内容一个字段，订单与作者由视图根据路径和登录用户确定。"""

    body = forms.CharField(
        label="留言",
        max_length=BODY_MAX_LENGTH,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 3, "maxlength": BODY_MAX_LENGTH, "placeholder": "例如：今天下午在图书馆门口面交"}),
    )

    def clean_body(self):
        body = self.cleaned_data["body"].replace("\r\n", "\n")
        # 只允许换行与制表符，其余控制字符一律拒绝，避免把不可见字符带入记录。
        if any(ord(char) < 32 and char not in "\n\t" for char in body):
            raise forms.ValidationError("留言中不能包含控制字符。")
        return body
