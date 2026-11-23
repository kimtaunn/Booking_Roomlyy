from django import forms

from rooms.models import Room


class RoomForm(forms.Form):
    name = forms.CharField(
        label="Tên phòng",
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    capacity = forms.IntegerField(
        label="Sức chứa",
        min_value=1,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "1", "placeholder": "Ví dụ: 30"}
        ),
    )
    room_type = forms.ChoiceField(
        label="Loại phòng",
        choices=Room.RoomType.choices,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    equipment = forms.CharField(
        label="Thiết bị (mỗi dòng một thiết bị)",
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Máy chiếu\nBảng trắng",
            }
        ),
    )
    is_active = forms.BooleanField(
        label="Cho phép đặt phòng",
        required=False,
        initial=True,
    )

    def __init__(self, *args, **kwargs):
        initial = kwargs.get("initial")
        if initial and isinstance(initial.get("equipment"), list):
            kwargs["initial"] = {
                **initial,
                "equipment": "\n".join(initial["equipment"]),
            }
        super().__init__(*args, **kwargs)

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_equipment(self):
        lines = self.cleaned_data["equipment"].splitlines()
        equipment = [item.strip() for item in lines if item.strip()]
        if any(len(item) > 80 for item in equipment):
            raise forms.ValidationError("Tên mỗi thiết bị tối đa 80 ký tự.")
        if len(equipment) > 30:
            raise forms.ValidationError("Mỗi phòng có thể khai báo tối đa 30 thiết bị.")
        return list(dict.fromkeys(equipment))
