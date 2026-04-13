from django.contrib import admin

from .models import BanGhiDiemDanh, GiaoVien, LopHoc, LopHocPhan, PhienDiemDanh, SinhVien, ThanhVienLopHocPhan, XinPhepNghiHoc


@admin.register(GiaoVien)
class GiaoVienAdmin(admin.ModelAdmin):
    list_display = ("ma_giao_vien", "ten_giao_vien", "user", "dang_hoat_dong")
    list_filter = ("dang_hoat_dong",)
    search_fields = ("ma_giao_vien", "ten_giao_vien", "email", "user__username")


@admin.register(LopHoc)
class LopHocAdmin(admin.ModelAdmin):
    list_display = ("ma_lop", "ten_lop")
    search_fields = ("ma_lop", "ten_lop")


@admin.register(LopHocPhan)
class LopHocPhanAdmin(admin.ModelAdmin):
    list_display = ("ma_hoc_phan", "ten_mon_hoc", "lop_hoc", "giao_vien", "lop_truong", "thu_trong_tuan", "gio_bat_dau")
    list_filter = ("lop_hoc",)
    search_fields = ("ma_hoc_phan", "ten_mon_hoc", "giao_vien__ma_giao_vien", "lop_truong__ma_sinh_vien")


@admin.register(SinhVien)
class SinhVienAdmin(admin.ModelAdmin):
    list_display = ("ma_sinh_vien", "ho_ten", "user", "lop_hoc", "dang_hoat_dong")
    list_filter = ("lop_hoc", "dang_hoat_dong")
    search_fields = ("ma_sinh_vien", "ho_ten", "email", "user__username")


@admin.register(ThanhVienLopHocPhan)
class ThanhVienLopHocPhanAdmin(admin.ModelAdmin):
    list_display = ("lop_hoc_phan", "sinh_vien", "them_boi", "ngay_them")
    list_filter = ("lop_hoc_phan",)
    search_fields = ("lop_hoc_phan__ma_hoc_phan", "sinh_vien__ma_sinh_vien", "sinh_vien__ho_ten")


@admin.register(PhienDiemDanh)
class PhienDiemDanhAdmin(admin.ModelAdmin):
    list_display = ("ten_phien", "lop_hoc_phan", "ngay_diem_danh", "nguoi_tao", "tu_dong_tao", "dang_mo", "nguong_nhan_dien")
    list_filter = ("dang_mo", "lop_hoc_phan")


@admin.register(BanGhiDiemDanh)
class BanGhiDiemDanhAdmin(admin.ModelAdmin):
    list_display = ("sinh_vien", "phien", "thoi_gian", "do_tin_cay")
    list_filter = ("phien",)


@admin.register(XinPhepNghiHoc)
class XinPhepNghiHocAdmin(admin.ModelAdmin):
    list_display = ("sinh_vien", "lop_hoc_phan", "ngay_nghi", "trang_thai")
    list_filter = ("trang_thai", "lop_hoc_phan")
