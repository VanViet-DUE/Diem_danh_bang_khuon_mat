from datetime import datetime, timedelta
from math import sqrt

from django.utils import timezone

from .models import LopHocPhan, PhienDiemDanh


def khoang_cach_euclid(vector_a, vector_b):
    if len(vector_a) != len(vector_b):
        raise ValueError("Hai vector khong cung kich thuoc.")

    return sqrt(sum((a - b) ** 2 for a, b in zip(vector_a, vector_b)))


def khoang_cach_nho_nhat(ds_vector, vector_mau):
    if not ds_vector:
        raise ValueError("Khong co mau khuon mat de so sanh.")

    return min(khoang_cach_euclid(vector, vector_mau) for vector in ds_vector)


def thong_ke_khoang_cach(ds_vector, vector_mau, top_k=3):
    if not ds_vector:
        raise ValueError("Khong co mau khuon mat de so sanh.")

    distances = sorted(khoang_cach_euclid(vector, vector_mau) for vector in ds_vector)
    top_distances = distances[:max(1, min(top_k, len(distances)))]
    average_distance = sum(top_distances) / len(top_distances)
    return {
        "min_distance": distances[0],
        "top_distances": top_distances,
        "average_distance": average_distance,
    }


def chuan_hoa_danh_sach_descriptor(raw_descriptors):
    if not isinstance(raw_descriptors, list) or not raw_descriptors:
        return []

    if all(isinstance(value, (int, float)) for value in raw_descriptors) and len(raw_descriptors) == 128:
        return [raw_descriptors]

    normalized = []
    for descriptor in raw_descriptors:
        if isinstance(descriptor, list) and len(descriptor) == 128:
            normalized.append(descriptor)
    return normalized


def tao_phien_tu_dong_cho_hoc_phan(lop_hoc_phan, so_ngay_toi=28):
    hom_nay = timezone.localdate()
    for offset in range(so_ngay_toi + 1):
        ngay = hom_nay + timedelta(days=offset)
        if ngay.weekday() != lop_hoc_phan.thu_trong_tuan:
            continue

        bat_dau = timezone.make_aware(
            datetime.combine(ngay, lop_hoc_phan.gio_bat_dau),
            timezone.get_current_timezone(),
        )
        ket_thuc = bat_dau + timedelta(minutes=lop_hoc_phan.thoi_luong_phut)
        PhienDiemDanh.objects.get_or_create(
            lop_hoc_phan=lop_hoc_phan,
            ngay_diem_danh=ngay,
            defaults={
                "ten_phien": f"{lop_hoc_phan.ten_mon_hoc} - {ngay.strftime('%d/%m/%Y')}",
                "bat_dau_luc": bat_dau,
                "ket_thuc_luc": ket_thuc,
                "tu_dong_tao": True,
                "nguoi_tao": lop_hoc_phan.giao_vien.user,
                "dang_mo": True,
            },
        )


def dong_bo_phien_tu_dong(ds_lop_hoc_phan):
    for lop_hoc_phan in ds_lop_hoc_phan:
        tao_phien_tu_dong_cho_hoc_phan(lop_hoc_phan)
