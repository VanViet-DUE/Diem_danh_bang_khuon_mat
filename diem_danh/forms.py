import json

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm

from .insightface_face import InsightFaceError, compare_sample_sets, insightface_enabled
from .models import GiaoVien, LopHoc, LopHocPhan, PhienDiemDanh, SinhVien, XinPhepNghiHoc
from .services import chuan_hoa_danh_sach_descriptor, khoang_cach_nho_nhat

User = get_user_model()
NGUONG_TRUNG_KHUON_MAT = 0.30
NGUONG_TRUNG_KHUON_MAT_TRUNG_BINH = 0.325
SO_MAU_TRUNG_TOI_THIEU = 3
SO_MAU_DANG_KY = 10

THU_CHOICES = [
    (0, "Thứ Hai"),
    (1, "Thứ Ba"),
    (2, "Thứ Tư"),
    (3, "Thứ Năm"),
    (4, "Thứ Sáu"),
    (5, "Thứ Bảy"),
    (6, "Chủ Nhật"),
]


class StyledFormMixin:
    def _apply_styles(self):
        for field in self.fields.values():
            css_class = "form-input"
            if isinstance(field.widget, forms.CheckboxInput):
                css_class = "form-check"
            field.widget.attrs["class"] = css_class


class LoginForm(StyledFormMixin, AuthenticationForm):
    username = forms.CharField(label="Tài khoản")
    password = forms.CharField(label="Mật khẩu", widget=forms.PasswordInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_styles()


class DoiMatKhauForm(StyledFormMixin, PasswordChangeForm):
    old_password = forms.CharField(label="Mật khẩu hiện tại", widget=forms.PasswordInput)
    new_password1 = forms.CharField(label="Mật khẩu mới", widget=forms.PasswordInput)
    new_password2 = forms.CharField(label="Nhập lại mật khẩu mới", widget=forms.PasswordInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_styles()


class TaoGiaoVienForm(StyledFormMixin, forms.Form):
    ma_giao_vien = forms.CharField(label="Mã giáo viên", max_length=20)
    ten_giao_vien = forms.CharField(label="Tên giáo viên", max_length=150)
    email = forms.EmailField(label="Email", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_styles()

    def clean_ma_giao_vien(self):
        ma_giao_vien = self.cleaned_data["ma_giao_vien"].strip()
        if User.objects.filter(username=ma_giao_vien).exists() or GiaoVien.objects.filter(ma_giao_vien=ma_giao_vien).exists():
            raise forms.ValidationError("Mã giáo viên đã tồn tại.")
        return ma_giao_vien


class LopHocForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = LopHoc
        fields = ["ma_lop", "ten_lop", "mo_ta"]
        labels = {
            "ma_lop": "Mã lớp",
            "ten_lop": "Tên lớp",
            "mo_ta": "Mô tả",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_styles()


class LopHocPhanForm(StyledFormMixin, forms.ModelForm):
    thu_trong_tuan = forms.ChoiceField(choices=THU_CHOICES, label="Thứ học hằng tuần")
    ma_sinh_vien_lop_truong = forms.CharField(
        label="Mã sinh viên lớp trưởng",
        max_length=20,
        help_text="Nhập mã sinh viên để gán lớp trưởng cho lớp học phần.",
    )

    class Meta:
        model = LopHocPhan
        fields = [
            "ma_hoc_phan",
            "ten_mon_hoc",
            "lop_hoc",
            "giao_vien",
            "hoc_ky",
            "nam_hoc",
            "thu_trong_tuan",
            "gio_bat_dau",
            "thoi_luong_phut",
            "mo_ta",
        ]
        labels = {
            "ma_hoc_phan": "Mã học phần",
            "ten_mon_hoc": "Tên môn học",
            "lop_hoc": "Lớp",
            "giao_vien": "Giáo viên bộ môn",
            "hoc_ky": "Học kỳ",
            "nam_hoc": "Năm học",
            "gio_bat_dau": "Giờ bắt đầu",
            "thoi_luong_phut": "Thời lượng (phút)",
            "mo_ta": "Mô tả",
        }
        widgets = {
            "gio_bat_dau": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, current_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_user = current_user
        self._apply_styles()
        self.fields["giao_vien"].queryset = GiaoVien.objects.select_related("user").filter(dang_hoat_dong=True)
        if current_user and not current_user.is_superuser and hasattr(current_user, "giao_vien"):
            self.fields["giao_vien"].queryset = GiaoVien.objects.filter(pk=current_user.giao_vien.pk)
            self.fields["giao_vien"].initial = current_user.giao_vien
            self.fields["giao_vien"].disabled = True
        if self.instance and self.instance.pk and self.instance.lop_truong_id:
            self.fields["ma_sinh_vien_lop_truong"].initial = self.instance.lop_truong.ma_sinh_vien

    def clean_ma_sinh_vien_lop_truong(self):
        ma_sinh_vien = self.cleaned_data["ma_sinh_vien_lop_truong"].strip()
        try:
            sinh_vien = SinhVien.objects.select_related("user").get(ma_sinh_vien=ma_sinh_vien, dang_hoat_dong=True)
        except SinhVien.DoesNotExist as exc:
            raise forms.ValidationError("Không tìm thấy sinh viên với mã này.") from exc

        if not sinh_vien.user_id:
            raise forms.ValidationError("Sinh viên này chưa có tài khoản đăng nhập.")
        return sinh_vien

    def clean(self):
        cleaned_data = super().clean()
        giao_vien = cleaned_data.get("giao_vien")
        lop_truong = cleaned_data.get("ma_sinh_vien_lop_truong")
        lop_hoc = cleaned_data.get("lop_hoc")

        if lop_truong and lop_hoc and lop_truong.lop_hoc_id and lop_truong.lop_hoc_id != lop_hoc.id:
            self.add_error("ma_sinh_vien_lop_truong", "Sinh viên lớp trưởng phải thuộc đúng lớp hành chính đã chọn.")

        if self.current_user and hasattr(self.current_user, "giao_vien") and not self.current_user.is_superuser:
            cleaned_data["giao_vien"] = self.current_user.giao_vien
        elif giao_vien is None:
            self.add_error("giao_vien", "Vui lòng chọn giáo viên bộ môn.")
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.current_user and hasattr(self.current_user, "giao_vien") and not self.current_user.is_superuser:
            instance.giao_vien = self.current_user.giao_vien
        instance.lop_truong = self.cleaned_data["ma_sinh_vien_lop_truong"]
        if commit:
            instance.save()
        return instance


class SinhVienForm(StyledFormMixin, forms.ModelForm):
    mau_khuon_mat = forms.CharField(widget=forms.HiddenInput())
    dac_trung_khuon_mat = forms.CharField(widget=forms.HiddenInput())

    class Meta:
        model = SinhVien
        fields = [
            "ma_sinh_vien",
            "ho_ten",
            "email",
            "lop_hoc",
            "dang_hoat_dong",
            "mau_khuon_mat",
            "dac_trung_khuon_mat",
        ]
        labels = {
            "ma_sinh_vien": "Mã sinh viên",
            "ho_ten": "Họ tên",
            "email": "Email",
            "lop_hoc": "Lớp",
            "dang_hoat_dong": "Đang hoạt động",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_styles()

    def clean_mau_khuon_mat(self):
        raw_value = self.cleaned_data["mau_khuon_mat"]
        try:
            photos = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError("Dữ liệu ảnh khuôn mặt không hợp lệ.") from exc
        if not isinstance(photos, list):
            raise forms.ValidationError("Dữ liệu ảnh khuôn mặt không hợp lệ.")
        if len(photos) != SO_MAU_DANG_KY:
            raise forms.ValidationError(f"Cần chụp đúng {SO_MAU_DANG_KY} ảnh khuôn mặt.")
        return photos

    def clean_ma_sinh_vien(self):
        ma_sinh_vien = self.cleaned_data["ma_sinh_vien"].strip()
        user = getattr(self.instance, "user", None)
        if User.objects.filter(username=ma_sinh_vien).exclude(pk=getattr(user, "pk", None)).exists():
            raise forms.ValidationError("Mã sinh viên đã tồn tại trong hệ thống tài khoản.")
        return ma_sinh_vien

    def clean_dac_trung_khuon_mat(self):
        raw_value = self.cleaned_data["dac_trung_khuon_mat"]
        try:
            descriptors = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError("Dữ liệu khuôn mặt không hợp lệ.") from exc
        if not isinstance(descriptors, list):
            raise forms.ValidationError("Dữ liệu khuôn mặt không hợp lệ.")
        if len(descriptors) != SO_MAU_DANG_KY:
            raise forms.ValidationError(f"Cần lưu đúng {SO_MAU_DANG_KY} đặc trưng khuôn mặt.")
        for descriptor in descriptors:
            if not isinstance(descriptor, list) or len(descriptor) != 128:
                raise forms.ValidationError("Một trong các mẫu khuôn mặt không hợp lệ.")
        return descriptors

    def clean(self):
        cleaned_data = super().clean()
        descriptors = cleaned_data.get("dac_trung_khuon_mat")
        sample_images = cleaned_data.get("mau_khuon_mat")
        if not descriptors:
            return cleaned_data
        use_insightface_duplicate_check = insightface_enabled() and bool(sample_images)

        students = (
            SinhVien.objects.exclude(pk=self.instance.pk)
            .filter(dang_hoat_dong=True)
            .only("id", "ma_sinh_vien", "ho_ten", "dac_trung_khuon_mat", "mau_khuon_mat")
        )

        for student in students:
            if use_insightface_duplicate_check and student.mau_khuon_mat:
                try:
                    stats = compare_sample_sets(sample_images, student.mau_khuon_mat or [])
                except InsightFaceError:
                    stats = None
                if stats:
                    duplicate_similarity = 0.48
                    duplicate_average = 0.44
                    duplicate_match_count = 4
                    from django.conf import settings
                    duplicate_similarity = float(getattr(settings, "INSIGHTFACE_REGISTRATION_DUPLICATE_SIMILARITY", duplicate_similarity))
                    duplicate_average = float(getattr(settings, "INSIGHTFACE_REGISTRATION_DUPLICATE_AVERAGE", duplicate_average))
                    duplicate_match_count = int(getattr(settings, "INSIGHTFACE_REGISTRATION_DUPLICATE_MATCH_COUNT", duplicate_match_count))
                    if (
                        stats["best_similarity"] >= duplicate_similarity
                        and stats["average_similarity"] >= duplicate_average
                        and stats["strong_match_count"] >= duplicate_match_count
                    ):
                        raise forms.ValidationError(
                            "Khuôn mặt này đã tồn tại trong hệ thống: "
                            f"{student.ho_ten} ({student.ma_sinh_vien})."
                        )
                continue

            existing_descriptors = chuan_hoa_danh_sach_descriptor(student.dac_trung_khuon_mat)
            if not existing_descriptors:
                continue

            closest_distances = [khoang_cach_nho_nhat(existing_descriptors, descriptor) for descriptor in descriptors]
            strong_match_count = sum(1 for distance in closest_distances if distance <= NGUONG_TRUNG_KHUON_MAT)
            average_top_matches = sum(sorted(closest_distances)[:SO_MAU_TRUNG_TOI_THIEU]) / min(
                SO_MAU_TRUNG_TOI_THIEU,
                len(closest_distances),
            )

            if strong_match_count >= SO_MAU_TRUNG_TOI_THIEU and average_top_matches <= NGUONG_TRUNG_KHUON_MAT_TRUNG_BINH:
                raise forms.ValidationError(
                    "Khuôn mặt này đã tồn tại trong hệ thống: "
                    f"{student.ho_ten} ({student.ma_sinh_vien})."
                )
        return cleaned_data


class PhienDiemDanhForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = PhienDiemDanh
        fields = ["ten_phien", "lop_hoc_phan", "ngay_diem_danh", "bat_dau_luc", "ket_thuc_luc", "nguong_nhan_dien", "dang_mo"]
        labels = {
            "ten_phien": "Tên phiên",
            "lop_hoc_phan": "Lớp học phần",
            "ngay_diem_danh": "Ngày điểm danh",
            "bat_dau_luc": "Bắt đầu điểm danh",
            "ket_thuc_luc": "Kết thúc điểm danh",
            "nguong_nhan_dien": "Ngưỡng nhận diện",
            "dang_mo": "Đang mở",
        }
        widgets = {
            "ngay_diem_danh": forms.DateInput(attrs={"type": "date"}),
            "bat_dau_luc": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "ket_thuc_luc": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
        }

    def __init__(self, *args, available_sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_styles()
        self.fields["bat_dau_luc"].input_formats = ["%Y-%m-%dT%H:%M"]
        self.fields["ket_thuc_luc"].required = True
        self.fields["ket_thuc_luc"].input_formats = ["%Y-%m-%dT%H:%M"]
        if available_sections is not None:
            self.fields["lop_hoc_phan"].queryset = available_sections

    def clean(self):
        cleaned_data = super().clean()
        bat_dau_luc = cleaned_data.get("bat_dau_luc")
        ket_thuc_luc = cleaned_data.get("ket_thuc_luc")
        if bat_dau_luc and ket_thuc_luc and ket_thuc_luc <= bat_dau_luc:
            self.add_error("ket_thuc_luc", "Thời gian kết thúc phải sau thời gian bắt đầu.")
        return cleaned_data


class XinPhepNghiHocForm(StyledFormMixin, forms.ModelForm):
    lop_hoc_phan = forms.ModelChoiceField(queryset=LopHocPhan.objects.none(), label="Lớp học phần")

    class Meta:
        model = XinPhepNghiHoc
        fields = ["lop_hoc_phan", "ngay_nghi", "ly_do"]
        labels = {
            "ngay_nghi": "Ngày nghỉ",
            "ly_do": "Lý do",
        }
        widgets = {
            "ngay_nghi": forms.DateInput(attrs={"type": "date"}),
            "ly_do": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, available_sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_styles()
        if available_sections is not None:
            self.fields["lop_hoc_phan"].queryset = available_sections


class ThemThanhVienLopHocPhanForm(forms.Form):
    lop_hoc_phan_id = forms.IntegerField(widget=forms.HiddenInput())
    sinh_vien_ids = forms.CharField(widget=forms.HiddenInput())

    def clean_sinh_vien_ids(self):
        raw_value = self.cleaned_data["sinh_vien_ids"].strip()
        if not raw_value:
            raise forms.ValidationError("Vui lòng chọn ít nhất một sinh viên.")
        try:
            student_ids = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError("Dữ liệu sinh viên không hợp lệ.") from exc
        if not isinstance(student_ids, list):
            raise forms.ValidationError("Dữ liệu sinh viên không hợp lệ.")
        normalized_ids = []
        for student_id in student_ids:
            try:
                normalized_ids.append(int(student_id))
            except (TypeError, ValueError) as exc:
                raise forms.ValidationError("Dữ liệu sinh viên không hợp lệ.") from exc
        if not normalized_ids:
            raise forms.ValidationError("Vui lòng chọn ít nhất một sinh viên.")
        return list(dict.fromkeys(normalized_ids))
