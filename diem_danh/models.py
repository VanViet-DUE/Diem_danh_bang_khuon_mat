from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


def gio_mac_dinh():
    return timezone.localtime().time().replace(second=0, microsecond=0)


class TrangThaiXinPhep:
    CHO_DUYET = "CHO_DUYET"
    DONG_Y = "DONG_Y"
    TU_CHOI = "TU_CHOI"

    CHOICES = [
        (CHO_DUYET, "Chờ duyệt"),
        (DONG_Y, "Đồng ý"),
        (TU_CHOI, "Từ chối"),
    ]


class LopHoc(models.Model):
    ma_lop = models.CharField(max_length=20, unique=True)
    ten_lop = models.CharField(max_length=120)
    mo_ta = models.TextField(blank=True)

    class Meta:
        ordering = ["ma_lop"]
        verbose_name = "Lớp học"
        verbose_name_plural = "Lớp học"

    def __str__(self):
        return f"{self.ma_lop} - {self.ten_lop}"


class GiaoVien(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="giao_vien",
    )
    ma_giao_vien = models.CharField(max_length=20, unique=True)
    ten_giao_vien = models.CharField(max_length=150)
    email = models.EmailField(blank=True)
    dang_hoat_dong = models.BooleanField(default=True)
    ngay_tao = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ma_giao_vien"]
        verbose_name = "Giáo viên"
        verbose_name_plural = "Giáo viên"

    def __str__(self):
        return f"{self.ma_giao_vien} - {self.ten_giao_vien}"


class SinhVien(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="sinh_vien",
        null=True,
        blank=True,
    )
    ma_sinh_vien = models.CharField(max_length=20, unique=True)
    ho_ten = models.CharField(max_length=150)
    email = models.EmailField(blank=True)
    lop_hoc = models.ForeignKey(
        LopHoc,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sinh_vien",
    )
    anh_chan_dung = models.FileField(upload_to="students/", blank=True)
    mau_khuon_mat = models.JSONField(default=list, blank=True)
    dac_trung_khuon_mat = models.JSONField(default=list, blank=True)
    dang_hoat_dong = models.BooleanField(default=True)
    ngay_tao = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ma_sinh_vien"]
        verbose_name = "Sinh viên"
        verbose_name_plural = "Sinh viên"

    def __str__(self):
        return f"{self.ma_sinh_vien} - {self.ho_ten}"


class LopHocPhan(models.Model):
    ma_hoc_phan = models.CharField(max_length=30, unique=True)
    ten_mon_hoc = models.CharField(max_length=150)
    lop_hoc = models.ForeignKey(LopHoc, on_delete=models.CASCADE, related_name="lop_hoc_phan")
    giao_vien = models.ForeignKey(
        GiaoVien,
        on_delete=models.CASCADE,
        related_name="lop_hoc_phan_giang_day",
    )
    lop_truong = models.ForeignKey(
        SinhVien,
        on_delete=models.SET_NULL,
        related_name="lop_hoc_phan_phu_trach",
        null=True,
        blank=True,
    )
    hoc_ky = models.CharField(max_length=30, blank=True)
    nam_hoc = models.CharField(max_length=20, blank=True)
    thu_trong_tuan = models.PositiveSmallIntegerField(
        default=2,
        choices=[
            (0, "Thứ Hai"),
            (1, "Thứ Ba"),
            (2, "Thứ Tư"),
            (3, "Thứ Năm"),
            (4, "Thứ Sáu"),
            (5, "Thứ Bảy"),
            (6, "Chủ Nhật"),
        ],
        validators=[MinValueValidator(0), MaxValueValidator(6)],
        help_text="0 = Thứ Hai, 6 = Chủ Nhật",
    )
    gio_bat_dau = models.TimeField(default=gio_mac_dinh)
    thoi_luong_phut = models.PositiveIntegerField(default=90)
    mo_ta = models.TextField(blank=True)
    ngay_tao = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-ngay_tao"]
        verbose_name = "Lớp học phần"
        verbose_name_plural = "Lớp học phần"

    def __str__(self):
        return f"{self.ma_hoc_phan} - {self.ten_mon_hoc}"


class ThanhVienLopHocPhan(models.Model):
    lop_hoc_phan = models.ForeignKey(LopHocPhan, on_delete=models.CASCADE, related_name="thanh_vien")
    sinh_vien = models.ForeignKey(SinhVien, on_delete=models.CASCADE, related_name="tham_gia_lop_hoc_phan")
    ngay_them = models.DateTimeField(auto_now_add=True)
    them_boi = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="thanh_vien_duoc_them",
    )

    class Meta:
        ordering = ["sinh_vien__ma_sinh_vien"]
        unique_together = ("lop_hoc_phan", "sinh_vien")
        verbose_name = "Thành viên lớp học phần"
        verbose_name_plural = "Thành viên lớp học phần"

    def __str__(self):
        return f"{self.lop_hoc_phan.ma_hoc_phan} - {self.sinh_vien.ma_sinh_vien}"


class PhienDiemDanh(models.Model):
    ten_phien = models.CharField(max_length=150)
    lop_hoc_phan = models.ForeignKey(
        LopHocPhan,
        on_delete=models.CASCADE,
        related_name="phien_diem_danh",
        null=True,
        blank=True,
    )
    bat_dau_luc = models.DateTimeField(default=timezone.now)
    ket_thuc_luc = models.DateTimeField(null=True, blank=True)
    ngay_diem_danh = models.DateField(default=timezone.localdate)
    dang_mo = models.BooleanField(default=True)
    tu_dong_tao = models.BooleanField(default=False)
    nguong_nhan_dien = models.FloatField(
        default=0.45,
        validators=[MinValueValidator(0.1), MaxValueValidator(1.0)],
    )
    nguoi_tao = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="phien_diem_danh_da_tao",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-ngay_diem_danh", "-bat_dau_luc"]
        unique_together = ("lop_hoc_phan", "ngay_diem_danh")
        verbose_name = "Phiên điểm danh"
        verbose_name_plural = "Phiên điểm danh"

    def __str__(self):
        lop_hoc_phan = self.lop_hoc_phan.ma_hoc_phan if self.lop_hoc_phan else "Chưa gắn lớp"
        return f"{self.ten_phien} - {lop_hoc_phan}"


class BanGhiDiemDanh(models.Model):
    phien = models.ForeignKey(PhienDiemDanh, on_delete=models.CASCADE, related_name="ban_ghi")
    sinh_vien = models.ForeignKey(SinhVien, on_delete=models.CASCADE, related_name="lich_su_diem_danh")
    thoi_gian = models.DateTimeField(default=timezone.now)
    do_tin_cay = models.FloatField(
        default=0.0,
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
    )
    ghi_chu = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-thoi_gian"]
        unique_together = ("phien", "sinh_vien")
        verbose_name = "Bản ghi điểm danh"
        verbose_name_plural = "Bản ghi điểm danh"

    def __str__(self):
        return f"{self.sinh_vien.ho_ten} - {self.phien.ten_phien}"


class XinPhepNghiHoc(models.Model):
    lop_hoc_phan = models.ForeignKey(LopHocPhan, on_delete=models.CASCADE, related_name="don_xin_phep")
    sinh_vien = models.ForeignKey(SinhVien, on_delete=models.CASCADE, related_name="don_xin_phep")
    ngay_nghi = models.DateField()
    ly_do = models.TextField()
    trang_thai = models.CharField(max_length=20, choices=TrangThaiXinPhep.CHOICES, default=TrangThaiXinPhep.CHO_DUYET)
    ghi_chu_giao_vien = models.CharField(max_length=255, blank=True)
    ngay_tao = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-ngay_nghi", "-ngay_tao"]
        unique_together = ("lop_hoc_phan", "sinh_vien", "ngay_nghi")
        verbose_name = "Xin phép nghỉ học"
        verbose_name_plural = "Xin phép nghỉ học"

    def __str__(self):
        return f"{self.sinh_vien.ho_ten} - {self.lop_hoc_phan.ma_hoc_phan} - {self.ngay_nghi}"
