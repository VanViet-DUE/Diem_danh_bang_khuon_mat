from .models import LopHocPhan


def current_profile(request):
    if not request.user.is_authenticated:
        return {
            "display_name": "",
            "role_label": "",
            "is_admin": False,
            "is_teacher": False,
            "is_student": False,
            "is_monitor_any": False,
        }

    user = request.user
    is_admin = user.is_superuser
    is_teacher = hasattr(user, "giao_vien")
    is_student = hasattr(user, "sinh_vien")
    is_monitor_any = bool(is_student and LopHocPhan.objects.filter(lop_truong=user.sinh_vien).exists())

    if is_teacher:
        display_name = user.giao_vien.ten_giao_vien
        role_label = "Giáo viên bộ môn"
    elif is_student:
        display_name = user.sinh_vien.ho_ten
        role_label = "Sinh viên"
    elif is_admin:
        display_name = user.get_full_name() or user.username
        role_label = "Quản trị viên"
    else:
        display_name = user.get_full_name() or user.username
        role_label = "Người dùng"

    return {
        "display_name": display_name,
        "role_label": role_label,
        "is_admin": is_admin,
        "is_teacher": is_teacher,
        "is_student": is_student,
        "is_monitor_any": is_monitor_any,
    }
