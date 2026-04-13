from django.urls import path

from . import views

app_name = "diem_danh"

urlpatterns = [
    path("", views.trang_chu, name="trang_chu"),
    path("dang-nhap/", views.dang_nhap, name="dang_nhap"),
    path("dang-xuat/", views.dang_xuat, name="dang_xuat"),
    path("ho-so/", views.ho_so_ca_nhan, name="ho_so_ca_nhan"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("giao-vien/them/", views.them_giao_vien, name="them_giao_vien"),
    path("lop-hoc/them/", views.them_lop_hoc, name="them_lop_hoc"),
    path("lop-hoc-phan/them/", views.them_lop_hoc_phan, name="them_lop_hoc_phan"),
    path("lop-hoc-phan/<int:lop_hoc_phan_id>/sua/", views.sua_lop_hoc_phan, name="sua_lop_hoc_phan"),
    path("lop-hoc-phan/them-thanh-vien/", views.them_thanh_vien_lop_hoc_phan, name="them_thanh_vien_lop_hoc_phan"),
    path("xin-phep/<int:leave_request_id>/duyet/", views.duyet_xin_phep_nghi, name="duyet_xin_phep_nghi"),
    path("sinh-vien/them/", views.them_sinh_vien, name="them_sinh_vien"),
    path("sinh-vien/", views.quan_ly_sinh_vien, name="quan_ly_sinh_vien"),
    path("sinh-vien/<int:sinh_vien_id>/", views.chi_tiet_sinh_vien, name="chi_tiet_sinh_vien"),
    path("sinh-vien/<int:sinh_vien_id>/sua/", views.cap_nhat_sinh_vien, name="cap_nhat_sinh_vien"),
    path("phien/them/", views.tao_phien_diem_danh, name="tao_phien_diem_danh"),
    path("phien/<int:phien_id>/sua/", views.sua_phien_diem_danh, name="sua_phien_diem_danh"),
    path("phien/<int:phien_id>/xoa/", views.xoa_phien_diem_danh, name="xoa_phien_diem_danh"),
    path("diem-danh/", views.trang_camera, name="trang_camera"),
    path("bao-cao/<int:lop_hoc_phan_id>/", views.bao_cao_lop_hoc_phan, name="bao_cao_lop_hoc_phan"),
    path("bao-cao/phien/<int:phien_id>/thu-cong/<int:sinh_vien_id>/", views.diem_danh_thu_cong, name="diem_danh_thu_cong"),
    path("api/tra-cuu-sinh-vien/", views.api_tra_cuu_sinh_vien, name="api_tra_cuu_sinh_vien"),
    path("api/tim-kiem-sinh-vien-lop-hoc-phan/", views.api_tim_kiem_sinh_vien_lop_hoc_phan, name="api_tim_kiem_sinh_vien_lop_hoc_phan"),
    path("api/khuon-mat/", views.api_khuon_mat, name="api_khuon_mat"),
    path("api/nhan-dien-khuon-mat/", views.api_nhan_dien_khuon_mat, name="api_nhan_dien_khuon_mat"),
    path("api/diem-danh/", views.api_diem_danh, name="api_diem_danh"),
]
