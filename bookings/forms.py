from django import forms


class BookingRequestForm(forms.Form):
    start_time = forms.DateTimeField(
        label="Bắt đầu",
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(
            attrs={"class": "form-control", "type": "datetime-local"},
            format="%Y-%m-%dT%H:%M",
        ),
    )
    end_time = forms.DateTimeField(
        label="Kết thúc",
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(
            attrs={"class": "form-control", "type": "datetime-local"},
            format="%Y-%m-%dT%H:%M",
        ),
    )
    attendee_count = forms.IntegerField(
        label="Số người sử dụng",
        min_value=1,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "1", "placeholder": "Ví dụ: 12"}
        ),
    )
    purpose = forms.CharField(
        label="Mục đích sử dụng",
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Mô tả ngắn gọn mục đích đặt phòng",
            }
        ),
    )

    def clean(self):
        cleaned_data = super().clean()
        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")

        if start_time and end_time and end_time <= start_time:
            self.add_error("end_time", "Thời gian kết thúc phải sau thời gian bắt đầu.")

        return cleaned_data
