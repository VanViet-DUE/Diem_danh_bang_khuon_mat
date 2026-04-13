import json
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .aws_face import AWSFaceError, aws_face_enabled, verify_face_against_samples
from .forms import (
    DoiMatKhauForm,
    LoginForm,
    LopHocForm,
    LopHocPhanForm,
    PhienDiemDanhForm,
    SinhVienForm,
    TaoGiaoVienForm,
    ThemThanhVienLopHocPhanForm,
    XinPhepNghiHocForm,
)
from .insightface_face import (
    InsightFaceError,
    identify_face_against_students,
    insightface_enabled,
    verify_face_against_samples as insightface_verify_face_against_samples,
)
from .models import BanGhiDiemDanh, GiaoVien, LopHoc, LopHocPhan, PhienDiemDanh, SinhVien, ThanhVienLopHocPhan, TrangThaiXinPhep, XinPhepNghiHoc
from .services import chuan_hoa_danh_sach_descriptor, dong_bo_phien_tu_dong, thong_ke_khoang_cach

User = get_user_model()


def is_admin(user):
    return bool(user.is_authenticated and user.is_superuser)


def is_teacher(user):
    return bool(user.is_authenticated and hasattr(user, "giao_vien"))


def is_student(user):
    return bool(user.is_authenticated and hasattr(user, "sinh_vien"))


def is_monitor_for_any_section(user):
    return bool(is_student(user) and LopHocPhan.objects.filter(lop_truong=user.sinh_vien).exists())


def is_any_monitor(user):
    return is_monitor_for_any_section(user)


def get_role_label(user):
    if is_admin(user):
        return "Quản trị viên"
    if is_teacher(user):
        return "Giáo viên bộ môn"
    if is_student(user):
        return "Sinh viên"
    return "Người dùng"


def get_display_name(user):
    if is_teacher(user):
        return user.giao_vien.ten_giao_vien
    if is_student(user):
        return user.sinh_vien.ho_ten
    return user.get_full_name() or user.username


def admin_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if is_admin(request.user):
            return view_func(request, *args, **kwargs)
        return HttpResponseForbidden("Bạn không có quyền truy cập chức năng này.")

    return wrapped


def teacher_or_admin_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if is_admin(request.user) or is_teacher(request.user):
            return view_func(request, *args, **kwargs)
        return HttpResponseForbidden("Bạn không có quyền truy cập chức năng này.")

    return wrapped


def build_identity_context(user):
    return {
        "display_name": get_display_name(user),
        "role_label": get_role_label(user),
        "is_admin": is_admin(user),
        "is_teacher": is_teacher(user),
        "is_student": is_student(user),
        "is_monitor_any": is_any_monitor(user),
    }


def luu_ho_so_sinh_vien_tu_form(form):
    username = form.cleaned_data["ma_sinh_vien"]
    student_created = form.instance.pk is None
    user = getattr(form.instance, "user", None)
    if user is None:
        user = User.objects.create_user(
            username=username,
            password="12345",
            email=form.cleaned_data["email"],
            first_name=form.cleaned_data["ho_ten"],
        )
    else:
        user.username = username
        user.email = form.cleaned_data["email"]
        user.first_name = form.cleaned_data["ho_ten"]
        user.save(update_fields=["username", "email", "first_name"])

    student = form.save(commit=False)
    student.user = user
    student.save()
    return student, student_created


def get_managed_sections(user):
    queryset = LopHocPhan.objects.select_related("lop_hoc", "giao_vien", "giao_vien__user", "lop_truong", "lop_truong__user")
    if is_admin(user):
        return queryset.all()
    if is_teacher(user):
        return queryset.filter(giao_vien=user.giao_vien)
    if is_student(user):
        return queryset.filter(lop_truong=user.sinh_vien)
    return queryset.none()


def get_student_sections(user):
    if not is_student(user):
        return LopHocPhan.objects.none()
    return (
        LopHocPhan.objects.select_related("lop_hoc", "giao_vien", "giao_vien__user", "lop_truong", "lop_truong__user")
        .filter(thanh_vien__sinh_vien=user.sinh_vien)
        .distinct()
    )


def can_manage_section(user, lop_hoc_phan):
    if is_admin(user):
        return True
    if is_teacher(user) and lop_hoc_phan.giao_vien_id == user.giao_vien.id:
        return True
    return bool(
        is_student(user) and lop_hoc_phan.lop_truong_id == user.sinh_vien.id
    )


def can_view_report(user, lop_hoc_phan):
    return is_admin(user) or (is_teacher(user) and lop_hoc_phan.giao_vien_id == user.giao_vien.id)


def tao_context_hoc_tap_ca_nhan(user, selected_section_id=None):
    if not is_student(user):
        return {
            "student": None,
            "student_sections": LopHocPhan.objects.none(),
            "student_selected_section": None,
            "student_report_rows": [],
            "student_stats": {"tong_hoc_phan": 0, "tong_vang": 0, "tong_co_mat": 0},
            "student_leave_requests": XinPhepNghiHoc.objects.none(),
            "student_leave_form": XinPhepNghiHocForm(available_sections=LopHocPhan.objects.none()),
        }

    student = user.sinh_vien
    sections = get_student_sections(user)
    dong_bo_phien_tu_dong(sections)
    selected_section = get_object_or_404(sections, pk=selected_section_id) if selected_section_id else sections.first()

    report_rows = []
    stats = {"tong_hoc_phan": sections.count(), "tong_vang": 0, "tong_co_mat": 0}
    leave_requests = XinPhepNghiHoc.objects.filter(sinh_vien=student).select_related("lop_hoc_phan").order_by("-ngay_tao")[:10]

    if selected_section:
        sessions = PhienDiemDanh.objects.filter(lop_hoc_phan=selected_section).order_by("-ngay_diem_danh")
        attendance_records = {record.phien_id: record for record in BanGhiDiemDanh.objects.filter(phien__in=sessions, sinh_vien=student)}
        approved_leaves = {
            leave.ngay_nghi: leave
            for leave in XinPhepNghiHoc.objects.filter(
                lop_hoc_phan=selected_section,
                sinh_vien=student,
                trang_thai=TrangThaiXinPhep.DONG_Y,
            )
        }
        for session in sessions:
            record = attendance_records.get(session.id)
            leave = approved_leaves.get(session.ngay_diem_danh)
            status = "Đã điểm danh" if record else "Có phép" if leave else "Vắng"
            report_rows.append({"session": session, "record": record, "leave": leave, "status": status})
        stats["tong_vang"] = sum(1 for row in report_rows if row["status"] == "Vắng")
        stats["tong_co_mat"] = sum(1 for row in report_rows if row["status"] == "Đã điểm danh")

    return {
        "student": student,
        "student_sections": sections,
        "student_selected_section": selected_section,
        "student_report_rows": report_rows,
        "student_stats": stats,
        "student_leave_requests": leave_requests,
        "student_leave_form": XinPhepNghiHocForm(available_sections=sections),
    }


def phien_trong_gio_diem_danh(phien):
    now = timezone.localtime()
    if now < timezone.localtime(phien.bat_dau_luc):
        return False
    if phien.ket_thuc_luc and now > timezone.localtime(phien.ket_thuc_luc):
        return False
    return True


def phien_da_ket_thuc(phien):
    if not phien.ket_thuc_luc:
        return False
    return timezone.localtime() > timezone.localtime(phien.ket_thuc_luc)


def nguong_nhan_dien_hieu_dung(phien):
    # Ưu tiên tránh nhận nhầm hơn là nhận quá dễ.
    return min(0.5, phien.nguong_nhan_dien)


def thong_tin_trang_thai_phien(phien):
    bat_dau = timezone.localtime(phien.bat_dau_luc)
    ket_thuc = timezone.localtime(phien.ket_thuc_luc) if phien.ket_thuc_luc else None
    now = timezone.localtime()
    if now < bat_dau:
        return {
            "co_the_diem_danh": False,
            "trang_thai": "Chưa tới giờ",
            "thong_bao": f"Phiên này chỉ được bật camera từ {bat_dau.strftime('%H:%M %d/%m/%Y')}.",
        }
    if ket_thuc and now > ket_thuc:
        return {
            "co_the_diem_danh": False,
            "trang_thai": "Đã kết thúc",
            "thong_bao": f"Phiên này đã kết thúc lúc {ket_thuc.strftime('%H:%M %d/%m/%Y')}.",
        }
    return {
        "co_the_diem_danh": True,
        "trang_thai": "Đang mở",
        "thong_bao": "Có thể bật camera để điểm danh.",
    }


def trang_chu(request):
    if request.user.is_authenticated:
        return redirect("diem_danh:dashboard")
    return render(request, "diem_danh/trang_chu.html")


def dang_nhap(request):
    if request.user.is_authenticated:
        return redirect("diem_danh:dashboard")
    form = LoginForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.get_user())
        return redirect("diem_danh:dashboard")
    return render(request, "diem_danh/dang_nhap.html", {"form": form})


@login_required
def dang_xuat(request):
    logout(request)
    return redirect("diem_danh:trang_chu")


@admin_required
def them_giao_vien(request):
    form = TaoGiaoVienForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        ma_giao_vien = form.cleaned_data["ma_giao_vien"]
        ten_giao_vien = form.cleaned_data["ten_giao_vien"]
        user = User.objects.create_user(
            username=ma_giao_vien,
            password="12345",
            email=form.cleaned_data["email"],
            first_name=ten_giao_vien,
        )
        GiaoVien.objects.create(
            user=user,
            ma_giao_vien=ma_giao_vien,
            ten_giao_vien=ten_giao_vien,
            email=form.cleaned_data["email"],
        )
        messages.success(request, f"Đã tạo giáo viên {ma_giao_vien} với mật khẩu mặc định 12345.")
        return redirect("diem_danh:dashboard")
    return render(
        request,
        "diem_danh/form_generic.html",
        {
            "form": form,
            "title": "Thêm giáo viên",
            "subtitle": "Tài khoản mặc định là mã giáo viên, mật khẩu mặc định là 12345.",
        },
    )


@login_required
def ho_so_ca_nhan(request):
    form = DoiMatKhauForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, "Đã đổi mật khẩu thành công.")
        return redirect("diem_danh:ho_so_ca_nhan")
    context = build_identity_context(request.user)
    return render(request, "diem_danh/ho_so_ca_nhan.html", {**context, "form": form})


@login_required
def dashboard(request):
    if is_student(request.user) and not is_teacher(request.user) and not is_admin(request.user) and not is_any_monitor(request.user):
        return dashboard_sinh_vien(request)
    return dashboard_quan_tri(request)


@login_required
def dashboard_quan_tri(request):
    managed_sections = get_managed_sections(request.user)
    if not (is_admin(request.user) or is_teacher(request.user) or is_any_monitor(request.user)):
        return HttpResponseForbidden("Bạn không có quyền truy cập chức năng này.")

    dong_bo_phien_tu_dong(managed_sections)
    selected_section_id = request.GET.get("lop_hoc_phan")
    selected_section = get_object_or_404(managed_sections, pk=selected_section_id) if selected_section_id else managed_sections.first()

    if request.method == "POST" and is_student(request.user) and request.POST.get("form_type") == "student_leave":
        leave_form = XinPhepNghiHocForm(request.POST, available_sections=get_student_sections(request.user))
        if leave_form.is_valid():
            leave = leave_form.save(commit=False)
            leave.sinh_vien = request.user.sinh_vien
            leave.save()
            messages.success(request, "Đã gửi đơn xin phép nghỉ học.")
            return redirect("diem_danh:dashboard")
        messages.error(request, "Không thể gửi đơn xin phép. Vui lòng kiểm tra lại thông tin.")
        return redirect("diem_danh:dashboard")

    member_list = ThanhVienLopHocPhan.objects.none()
    member_attendance_sessions = []
    member_attendance_rows = []
    session_list = PhienDiemDanh.objects.none()
    leave_requests = XinPhepNghiHoc.objects.none()
    approved_leave_requests = XinPhepNghiHoc.objects.none()
    attendance_summary = None
    can_view_selected_section_report = False

    if selected_section:
        can_view_selected_section_report = can_view_report(request.user, selected_section)
        member_list = (
            ThanhVienLopHocPhan.objects.select_related("sinh_vien", "sinh_vien__user")
            .filter(lop_hoc_phan=selected_section)
            .order_by("sinh_vien__ma_sinh_vien")
        )
        session_list = (
            PhienDiemDanh.objects.select_related("nguoi_tao")
            .filter(lop_hoc_phan=selected_section)
            .order_by("-ngay_diem_danh", "-bat_dau_luc")[:20]
        )
        now_local = timezone.localtime()
        for phien in session_list:
            bat_dau_local = timezone.localtime(phien.bat_dau_luc)
            phien.chua_dien_ra = now_local < bat_dau_local
            phien.co_the_chinh_sua = phien.chua_dien_ra and can_manage_section(request.user, phien.lop_hoc_phan)
            phien.co_the_xoa = phien.chua_dien_ra and (is_admin(request.user) or is_teacher(request.user))
            phien.co_the_xem_chi_tiet = can_view_selected_section_report

        member_attendance_sessions = list(
            PhienDiemDanh.objects.filter(lop_hoc_phan=selected_section)
            .order_by("-ngay_diem_danh", "-bat_dau_luc")[:8]
        )
        member_attendance_sessions.reverse()
        session_ids = [phien.id for phien in member_attendance_sessions]
        session_dates = {phien.id: phien.ngay_diem_danh for phien in member_attendance_sessions}

        record_map = {}
        for record in BanGhiDiemDanh.objects.filter(phien_id__in=session_ids).only("phien_id", "sinh_vien_id"):
            record_map[(record.sinh_vien_id, record.phien_id)] = True

        leave_map = {}
        for leave in XinPhepNghiHoc.objects.filter(
            lop_hoc_phan=selected_section,
            trang_thai=TrangThaiXinPhep.DONG_Y,
            ngay_nghi__in=session_dates.values(),
        ).only("sinh_vien_id", "ngay_nghi"):
            leave_map[(leave.sinh_vien_id, leave.ngay_nghi)] = True

        for member in member_list:
            statuses = []
            for phien in member_attendance_sessions:
                if record_map.get((member.sinh_vien_id, phien.id)):
                    state = "Đã điểm danh"
                elif leave_map.get((member.sinh_vien_id, session_dates[phien.id])):
                    state = "Có phép"
                elif phien_da_ket_thuc(phien):
                    state = "Vắng"
                else:
                    state = "-"
                statuses.append(state)
            member_attendance_rows.append(
                {
                    "student": member.sinh_vien,
                    "statuses": statuses,
                }
            )

        if is_admin(request.user) or is_teacher(request.user):
            leave_requests = (
                XinPhepNghiHoc.objects.select_related("sinh_vien")
                .filter(lop_hoc_phan=selected_section)
                .filter(trang_thai=TrangThaiXinPhep.CHO_DUYET)
                .order_by("-ngay_tao")[:10]
            )
            approved_leave_requests = (
                XinPhepNghiHoc.objects.select_related("sinh_vien")
                .filter(lop_hoc_phan=selected_section)
                .exclude(trang_thai=TrangThaiXinPhep.CHO_DUYET)
                .order_by("-ngay_tao")[:20]
            )
        attendance_summary = {
            "tong_sinh_vien": ThanhVienLopHocPhan.objects.filter(lop_hoc_phan=selected_section).count(),
            "tong_phien": PhienDiemDanh.objects.filter(lop_hoc_phan=selected_section).count(),
            "tong_luot_diem_danh": BanGhiDiemDanh.objects.filter(phien__lop_hoc_phan=selected_section).count(),
        }

    context = build_identity_context(request.user)
    student_context = tao_context_hoc_tap_ca_nhan(request.user, request.GET.get("sv_lop_hoc_phan"))
    if request.method != "POST":
        student_context["student_leave_form"] = XinPhepNghiHocForm(
            request.POST or None,
            available_sections=student_context["student_sections"],
        )
    return render(
        request,
        "diem_danh/dashboard.html",
        {
            **context,
            **student_context,
            "managed_sections": managed_sections,
            "selected_section": selected_section,
            "member_list": member_list,
            "member_attendance_sessions": member_attendance_sessions,
            "member_attendance_rows": member_attendance_rows,
            "session_list": session_list,
            "can_view_selected_section_report": can_view_selected_section_report,
            "leave_requests": leave_requests,
            "approved_leave_requests": approved_leave_requests,
            "attendance_summary": attendance_summary,
            "member_form": ThemThanhVienLopHocPhanForm(
                initial={"lop_hoc_phan_id": selected_section.id if selected_section else ""}
            ),
        },
    )


@login_required
def dashboard_sinh_vien(request):
    if not is_student(request.user):
        context = build_identity_context(request.user)
        return render(
            request,
            "diem_danh/dashboard_sinh_vien.html",
            {**context, "error": "Tài khoản này chưa được gắn hồ sơ sinh viên."},
        )

    student_context = tao_context_hoc_tap_ca_nhan(request.user, request.GET.get("lop_hoc_phan"))
    student = student_context["student"]
    sections = student_context["student_sections"]
    selected_section = student_context["student_selected_section"]
    report_rows = student_context["student_report_rows"]
    stats = student_context["student_stats"]
    leave_requests = student_context["student_leave_requests"]
    leave_form = XinPhepNghiHocForm(request.POST or None, available_sections=sections)
    if request.method == "POST" and leave_form.is_valid():
        leave = leave_form.save(commit=False)
        leave.sinh_vien = student
        leave.save()
        messages.success(request, "Đã gửi đơn xin phép nghỉ học.")
        return redirect("diem_danh:dashboard")

    context = build_identity_context(request.user)
    return render(
        request,
        "diem_danh/dashboard_sinh_vien.html",
        {
            **context,
            "student": student,
            "sections": sections,
            "selected_section": selected_section,
            "report_rows": report_rows,
            "stats": stats,
            "leave_form": leave_form,
            "leave_requests": leave_requests,
        },
    )


@admin_required
def them_lop_hoc(request):
    form = LopHocForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Đã tạo lớp học thành công.")
        return redirect("diem_danh:dashboard")
    return render(request, "diem_danh/form_lop_hoc.html", {"form": form})


@teacher_or_admin_required
def them_lop_hoc_phan(request):
    form = LopHocPhanForm(request.POST or None, current_user=request.user)
    if request.method == "POST" and form.is_valid():
        lop_hoc_phan = form.save()
        dong_bo_phien_tu_dong([lop_hoc_phan])
        messages.success(request, "Đã tạo lớp học phần và sinh các phiên sắp tới theo lịch học.")
        return redirect("diem_danh:dashboard")
    return render(
        request,
        "diem_danh/form_generic.html",
        {
            "form": form,
            "title": "Tạo lớp học phần",
            "subtitle": "Nhập lịch học cố định hằng tuần để hệ thống tự tạo phiên.",
        },
    )


@teacher_or_admin_required
def sua_lop_hoc_phan(request, lop_hoc_phan_id):
    managed_sections = get_managed_sections(request.user)
    lop_hoc_phan = get_object_or_404(managed_sections, pk=lop_hoc_phan_id)
    form = LopHocPhanForm(request.POST or None, instance=lop_hoc_phan, current_user=request.user)
    if request.method == "POST" and form.is_valid():
        lop_hoc_phan = form.save()
        dong_bo_phien_tu_dong([lop_hoc_phan])
        messages.success(request, "Đã cập nhật lớp học phần.")
        return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={lop_hoc_phan.id}")
    return render(
        request,
        "diem_danh/form_generic.html",
        {
            "form": form,
            "title": "Sửa lớp học phần",
            "subtitle": "Giáo viên bộ môn có thể cập nhật thông tin và lịch học của lớp học phần mình phụ trách.",
        },
    )


@login_required
def them_sinh_vien(request):
    if not is_admin(request.user):
        return HttpResponseForbidden("Bạn không có quyền truy cập chức năng này.")

    form = SinhVienForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        student, created = luu_ho_so_sinh_vien_tu_form(form)
        messages.success(
            request,
            "Đã tạo hồ sơ sinh viên." if created else "Đã cập nhật hồ sơ sinh viên.",
        )
        return redirect("diem_danh:chi_tiet_sinh_vien", sinh_vien_id=student.id)
    return render(
        request,
        "diem_danh/form_sinh_vien.html",
        {
            "form": form,
            "page_title": "Thêm sinh viên",
            "page_eyebrow": "Đăng ký khuôn mặt",
            "submit_label": "Lưu sinh viên",
            "initial_face_samples": [],
            "initial_face_descriptors": [],
        },
    )


@admin_required
def quan_ly_sinh_vien(request):
    query = (request.GET.get("q") or "").strip()
    students = SinhVien.objects.select_related("lop_hoc", "user").order_by("ma_sinh_vien")
    if query:
        students = students.filter(
            Q(ma_sinh_vien__icontains=query)
            | Q(ho_ten__icontains=query)
            | Q(email__icontains=query)
            | Q(lop_hoc__ma_lop__icontains=query)
            | Q(lop_hoc__ten_lop__icontains=query)
        )
    return render(
        request,
        "diem_danh/quan_ly_sinh_vien.html",
        {
            "student_list": students,
            "search_query": query,
        },
    )


@admin_required
def chi_tiet_sinh_vien(request, sinh_vien_id):
    sinh_vien = get_object_or_404(
        SinhVien.objects.select_related("lop_hoc", "user"),
        pk=sinh_vien_id,
    )
    memberships = (
        ThanhVienLopHocPhan.objects.select_related("lop_hoc_phan", "lop_hoc_phan__lop_hoc")
        .filter(sinh_vien=sinh_vien)
        .order_by("-ngay_them")
    )
    recent_attendance = (
        BanGhiDiemDanh.objects.select_related("phien", "phien__lop_hoc_phan")
        .filter(sinh_vien=sinh_vien)
        .order_by("-thoi_gian")[:10]
    )
    stats = {
        "tong_mau_khuon_mat": len(sinh_vien.mau_khuon_mat or []),
        "tong_hoc_phan": memberships.count(),
        "tong_luot_diem_danh": BanGhiDiemDanh.objects.filter(sinh_vien=sinh_vien).count(),
    }
    return render(
        request,
        "diem_danh/chi_tiet_sinh_vien.html",
        {
            "sinh_vien": sinh_vien,
            "memberships": memberships,
            "recent_attendance": recent_attendance,
            "stats": stats,
        },
    )


@admin_required
def cap_nhat_sinh_vien(request, sinh_vien_id):
    sinh_vien = get_object_or_404(SinhVien.objects.select_related("user"), pk=sinh_vien_id)
    form = SinhVienForm(request.POST or None, instance=sinh_vien)
    if request.method == "POST" and form.is_valid():
        student, _ = luu_ho_so_sinh_vien_tu_form(form)
        messages.success(request, "Đã cập nhật hồ sơ và 10 mẫu khuôn mặt sinh viên.")
        return redirect("diem_danh:chi_tiet_sinh_vien", sinh_vien_id=student.id)
    return render(
        request,
        "diem_danh/form_sinh_vien.html",
        {
            "form": form,
            "page_title": "Cập nhật sinh viên",
            "page_eyebrow": "Chỉnh sửa hồ sơ",
            "submit_label": "Cập nhật sinh viên",
            "initial_face_samples": sinh_vien.mau_khuon_mat or [],
            "initial_face_descriptors": sinh_vien.dac_trung_khuon_mat or [],
            "sinh_vien": sinh_vien,
        },
    )


@login_required
def them_thanh_vien_lop_hoc_phan(request):
    if request.method != "POST":
        return HttpResponseForbidden("Yêu cầu không hợp lệ.")
    form = ThemThanhVienLopHocPhanForm(request.POST)
    if not form.is_valid():
        messages.error(request, next(iter(form.errors.values()))[0])
        return redirect("diem_danh:dashboard")

    lop_hoc_phan = get_object_or_404(LopHocPhan.objects.select_related("lop_hoc"), pk=form.cleaned_data["lop_hoc_phan_id"])
    if not can_manage_section(request.user, lop_hoc_phan):
        return HttpResponseForbidden("Bạn không có quyền thêm thành viên vào lớp học phần này.")

    sinh_vien_qs = SinhVien.objects.filter(id__in=form.cleaned_data["sinh_vien_ids"], dang_hoat_dong=True)
    if not sinh_vien_qs.exists():
        messages.error(request, "Không tìm thấy sinh viên hợp lệ để thêm vào lớp học phần.")
        return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={lop_hoc_phan.id}")

    da_them = 0
    bo_qua = 0
    for sinh_vien in sinh_vien_qs:
        _, created = ThanhVienLopHocPhan.objects.get_or_create(
            lop_hoc_phan=lop_hoc_phan,
            sinh_vien=sinh_vien,
            defaults={"them_boi": request.user},
        )
        if created:
            da_them += 1
        else:
            bo_qua += 1

    if da_them:
        messages.success(request, f"Đã thêm {da_them} sinh viên vào lớp học phần.")
    if bo_qua:
        messages.warning(request, f"Có {bo_qua} sinh viên đã tồn tại trong lớp học phần nên được bỏ qua.")
    return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={lop_hoc_phan.id}")


@login_required
def tao_phien_diem_danh(request):
    if not (is_admin(request.user) or is_teacher(request.user)):
        return HttpResponseForbidden("Ban khong co quyen truy cap chuc nang nay.")

    available_sections = get_managed_sections(request.user)
    form = PhienDiemDanhForm(request.POST or None, available_sections=available_sections)
    if request.method == "POST" and form.is_valid():
        phien = form.save(commit=False)
        if not can_manage_section(request.user, phien.lop_hoc_phan):
            return HttpResponseForbidden("Ban khong duoc tao phien cho lop hoc phan nay.")
        phien.nguoi_tao = request.user
        phien.tu_dong_tao = False
        phien.save()
        messages.success(request, "Da tao hoac cap nhat phien diem danh.")
        return redirect(f"{redirect('diem_danh:trang_camera').url}?phien={phien.id}")
    return render(
        request,
        "diem_danh/form_generic.html",
        {
            "form": form,
            "title": "Sua hoac tao phien diem danh",
            "subtitle": "Dung khi can tao bo sung hoac doi lich phien sap toi.",
        },
    )


@login_required
def sua_phien_diem_danh(request, phien_id):
    if not (is_admin(request.user) or is_teacher(request.user) or is_any_monitor(request.user)):
        return HttpResponseForbidden("Ban khong co quyen truy cap chuc nang nay.")

    phien = get_object_or_404(PhienDiemDanh.objects.select_related("lop_hoc_phan"), pk=phien_id)
    if not can_manage_section(request.user, phien.lop_hoc_phan):
        return HttpResponseForbidden("Ban khong duoc sua phien nay.")
    if phien_da_ket_thuc(phien):
        messages.error(request, "Phien diem danh da ket thuc nen khong the chinh sua.")
        return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={phien.lop_hoc_phan_id}")

    available_sections = get_managed_sections(request.user)
    form = PhienDiemDanhForm(request.POST or None, instance=phien, available_sections=available_sections)
    if request.method == "POST" and form.is_valid():
        phien = form.save(commit=False)
        phien.nguoi_tao = request.user
        phien.tu_dong_tao = False
        phien.save()
        messages.success(request, "Da cap nhat phien diem danh.")
        return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={phien.lop_hoc_phan_id}")
    return render(
        request,
        "diem_danh/form_generic.html",
        {
            "form": form,
            "title": "Sua phien diem danh",
            "subtitle": "Cap nhat thoi gian buoi hoc sap toi khi co thay doi.",
        },
    )


@require_POST
@teacher_or_admin_required
def xoa_phien_diem_danh(request, phien_id):
    phien = get_object_or_404(PhienDiemDanh.objects.select_related("lop_hoc_phan"), pk=phien_id)
    if not can_manage_section(request.user, phien.lop_hoc_phan):
        return HttpResponseForbidden("Ban khong duoc xoa phien nay.")
    if BanGhiDiemDanh.objects.filter(phien=phien).exists():
        messages.error(request, "Khong the xoa phien da co ban ghi diem danh.")
        return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={phien.lop_hoc_phan_id}")

    lop_hoc_phan_id = phien.lop_hoc_phan_id
    phien.delete()
    messages.success(request, "Da xoa phien diem danh.")
    return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={lop_hoc_phan_id}")


@login_required
def trang_camera(request):
    if not (is_admin(request.user) or is_teacher(request.user) or is_any_monitor(request.user)):
        return HttpResponseForbidden("Bạn không có quyền truy cập chức năng này.")

    managed_sections = get_managed_sections(request.user)
    dong_bo_phien_tu_dong(managed_sections)
    now = timezone.localtime()
    phien_dang_mo = list(
        PhienDiemDanh.objects.select_related("lop_hoc_phan", "lop_hoc_phan__lop_hoc")
        .filter(
            dang_mo=True,
            lop_hoc_phan__in=managed_sections,
            bat_dau_luc__lte=now,
        )
        .filter(Q(ket_thuc_luc__isnull=True) | Q(ket_thuc_luc__gte=now))
        .order_by("bat_dau_luc")
    )
    phien_dang_mo_ids = {phien.id for phien in phien_dang_mo}
    phien_sap_mo_gan_nhat_theo_hoc_phan = {}
    for phien in (
        PhienDiemDanh.objects.select_related("lop_hoc_phan", "lop_hoc_phan__lop_hoc")
        .filter(
            dang_mo=True,
            lop_hoc_phan__in=managed_sections,
            bat_dau_luc__gt=now,
        )
        .order_by("bat_dau_luc")
    ):
        if phien.lop_hoc_phan_id not in phien_sap_mo_gan_nhat_theo_hoc_phan:
            phien_sap_mo_gan_nhat_theo_hoc_phan[phien.lop_hoc_phan_id] = phien
    phien_dang_mo.extend(
        phien
        for phien in phien_sap_mo_gan_nhat_theo_hoc_phan.values()
        if phien.id not in phien_dang_mo_ids
    )
    phien_dang_mo.sort(key=lambda phien: phien.bat_dau_luc)
    for phien in phien_dang_mo:
        thong_tin = thong_tin_trang_thai_phien(phien)
        phien.co_the_diem_danh = thong_tin["co_the_diem_danh"]
        phien.trang_thai_hien_tai = thong_tin["trang_thai"]
        phien.thong_bao_hien_tai = thong_tin["thong_bao"]
    return render(request, "diem_danh/trang_camera.html", {"phien_dang_mo": phien_dang_mo})


@require_POST
@teacher_or_admin_required
def duyet_xin_phep_nghi(request, leave_request_id):
    leave_request = get_object_or_404(
        XinPhepNghiHoc.objects.select_related("lop_hoc_phan"),
        pk=leave_request_id,
    )
    if not can_view_report(request.user, leave_request.lop_hoc_phan):
        return HttpResponseForbidden("Bạn không có quyền duyệt đơn nghỉ học này.")

    action = (request.POST.get("action") or "").strip()
    ghi_chu = (request.POST.get("ghi_chu_giao_vien") or "").strip()
    if action not in {TrangThaiXinPhep.DONG_Y, TrangThaiXinPhep.TU_CHOI}:
        messages.error(request, "Thao tác duyệt đơn không hợp lệ.")
        return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={leave_request.lop_hoc_phan_id}")

    leave_request.trang_thai = action
    leave_request.ghi_chu_giao_vien = ghi_chu
    leave_request.save(update_fields=["trang_thai", "ghi_chu_giao_vien"])
    messages.success(
        request,
        "Đã duyệt đơn xin nghỉ học." if action == TrangThaiXinPhep.DONG_Y else "Đã từ chối đơn xin nghỉ học.",
    )
    return redirect(f"{redirect('diem_danh:dashboard').url}?lop_hoc_phan={leave_request.lop_hoc_phan_id}")


@teacher_or_admin_required
def bao_cao_lop_hoc_phan(request, lop_hoc_phan_id):
    managed_sections = get_managed_sections(request.user)
    lop_hoc_phan = get_object_or_404(managed_sections, pk=lop_hoc_phan_id)
    if not can_view_report(request.user, lop_hoc_phan):
        return HttpResponseForbidden("Bạn không thể xem báo cáo lớp học phần này.")

    dong_bo_phien_tu_dong([lop_hoc_phan])
    sessions = PhienDiemDanh.objects.filter(lop_hoc_phan=lop_hoc_phan).select_related("nguoi_tao").order_by("-ngay_diem_danh", "-bat_dau_luc")
    selected_session_id = request.GET.get("phien")
    selected_session = get_object_or_404(sessions, pk=selected_session_id) if selected_session_id else sessions.first()
    members = ThanhVienLopHocPhan.objects.select_related("sinh_vien").filter(lop_hoc_phan=lop_hoc_phan).order_by("sinh_vien__ma_sinh_vien")
    record_map = {record.sinh_vien_id: record for record in BanGhiDiemDanh.objects.filter(phien=selected_session)} if selected_session else {}
    leave_map = {
        leave.sinh_vien_id: leave
        for leave in XinPhepNghiHoc.objects.filter(
            lop_hoc_phan=lop_hoc_phan,
            ngay_nghi=selected_session.ngay_diem_danh,
            trang_thai=TrangThaiXinPhep.DONG_Y,
        )
    } if selected_session else {}

    report_rows = []
    for member in members:
        record = record_map.get(member.sinh_vien_id)
        leave = leave_map.get(member.sinh_vien_id)
        report_rows.append(
            {
                "student": member.sinh_vien,
                "attended": bool(record),
                "time": record.thoi_gian if record else None,
                "confidence": record.do_tin_cay if record else None,
                "leave": leave,
                "status": "Đã điểm danh" if record else "Có phép" if leave else "Vắng",
            }
        )
    statistics = {
        "tong_sinh_vien": members.count(),
        "co_mat": sum(1 for row in report_rows if row["status"] == "Đã điểm danh"),
        "co_phep": sum(1 for row in report_rows if row["status"] == "Có phép"),
        "vang": sum(1 for row in report_rows if row["status"] == "Vắng"),
    }
    return render(
        request,
        "diem_danh/bao_cao_lop_hoc_phan.html",
        {
            "lop_hoc_phan": lop_hoc_phan,
            "sessions": sessions,
            "selected_session": selected_session,
            "report_rows": report_rows,
            "statistics": statistics,
            "co_the_diem_danh_thu_cong": bool(selected_session and selected_session.dang_mo),
        },
    )


@require_POST
@teacher_or_admin_required
def diem_danh_thu_cong(request, phien_id, sinh_vien_id):
    phien = get_object_or_404(PhienDiemDanh.objects.select_related("lop_hoc_phan"), pk=phien_id)
    if not can_view_report(request.user, phien.lop_hoc_phan):
        return HttpResponseForbidden("Bạn không có quyền điểm danh thủ công phiên này.")
    if not phien.dang_mo:
        messages.error(request, "Phiên đã đóng, không thể điểm danh thủ công.")
        return redirect(f"{redirect('diem_danh:bao_cao_lop_hoc_phan', phien.lop_hoc_phan_id).url}?phien={phien.id}")

    sinh_vien = get_object_or_404(SinhVien, pk=sinh_vien_id, dang_hoat_dong=True)
    if not ThanhVienLopHocPhan.objects.filter(lop_hoc_phan=phien.lop_hoc_phan, sinh_vien=sinh_vien).exists():
        messages.error(request, "Sinh viên không thuộc lớp học phần này.")
        return redirect(f"{redirect('diem_danh:bao_cao_lop_hoc_phan', phien.lop_hoc_phan_id).url}?phien={phien.id}")

    ban_ghi, created = BanGhiDiemDanh.objects.get_or_create(
        phien=phien,
        sinh_vien=sinh_vien,
        defaults={
            "do_tin_cay": 1.0,
            "ghi_chu": f"Điểm danh thủ công bởi {get_display_name(request.user)} lúc {timezone.localtime().strftime('%H:%M:%S')}",
        },
    )
    if created:
        messages.success(request, f"Đã điểm danh thủ công cho {sinh_vien.ho_ten}.")
    else:
        messages.info(request, f"{sinh_vien.ho_ten} đã được điểm danh trước đó.")
    return redirect(f"{redirect('diem_danh:bao_cao_lop_hoc_phan', phien.lop_hoc_phan_id).url}?phien={phien.id}")


@require_GET
@login_required
def api_tra_cuu_sinh_vien(request):
    ma_sinh_vien = (request.GET.get("ma_sinh_vien") or "").strip()
    if not (is_admin(request.user) or is_teacher(request.user)):
        return JsonResponse({"error": "Bạn không có quyền tra cứu sinh viên."}, status=403)
    if not ma_sinh_vien:
        return JsonResponse({"error": "Thiếu mã sinh viên."}, status=400)

    try:
        sinh_vien = SinhVien.objects.select_related("user").get(ma_sinh_vien=ma_sinh_vien, dang_hoat_dong=True)
    except SinhVien.DoesNotExist:
        return JsonResponse({"exists": False, "message": "Sinh viên không tồn tại."}, status=404)

    if not sinh_vien.user_id:
        return JsonResponse(
            {
                "exists": True,
                "has_account": False,
                "student_name": sinh_vien.ho_ten,
                "message": "Sinh viên tồn tại nhưng chưa có tài khoản đăng nhập.",
            }
        )

    return JsonResponse(
        {
            "exists": True,
            "has_account": True,
            "student_name": sinh_vien.ho_ten,
            "student_code": sinh_vien.ma_sinh_vien,
            "username": sinh_vien.user.username,
            "message": f"Tìm thấy sinh viên: {sinh_vien.ho_ten}",
        }
    )


@require_GET
@login_required
def api_tim_kiem_sinh_vien_lop_hoc_phan(request):
    lop_hoc_phan_id = request.GET.get("lop_hoc_phan_id")
    query = (request.GET.get("q") or "").strip()
    if not lop_hoc_phan_id:
        return JsonResponse({"error": "Thiếu lớp học phần."}, status=400)

    lop_hoc_phan = get_object_or_404(LopHocPhan.objects.select_related("lop_hoc"), pk=lop_hoc_phan_id)
    if not can_manage_section(request.user, lop_hoc_phan):
        return JsonResponse({"error": "Bạn không có quyền tìm kiếm sinh viên cho lớp học phần này."}, status=403)

    sinh_vien_qs = SinhVien.objects.select_related("lop_hoc", "user").filter(dang_hoat_dong=True)
    if query:
        sinh_vien_qs = sinh_vien_qs.filter(ma_sinh_vien__icontains=query)
    if lop_hoc_phan.lop_hoc_id:
        sinh_vien_qs = sinh_vien_qs.filter(lop_hoc_id=lop_hoc_phan.lop_hoc_id)

    existing_ids = set(
        ThanhVienLopHocPhan.objects.filter(lop_hoc_phan=lop_hoc_phan).values_list("sinh_vien_id", flat=True)
    )

    results = []
    for sinh_vien in sinh_vien_qs.order_by("ma_sinh_vien")[:25]:
        results.append(
            {
                "id": sinh_vien.id,
                "ma_sinh_vien": sinh_vien.ma_sinh_vien,
                "ho_ten": sinh_vien.ho_ten,
                "lop_hoc": sinh_vien.lop_hoc.ten_lop if sinh_vien.lop_hoc_id else "",
                "da_co_trong_lop": sinh_vien.id in existing_ids,
            }
        )
    return JsonResponse({"results": results})


@require_GET
@login_required
def api_khuon_mat(request):
    phien_id = request.GET.get("phien_id")
    if not phien_id:
        return JsonResponse({"error": "Thiếu phien_id."}, status=400)
    phien = get_object_or_404(PhienDiemDanh.objects.select_related("lop_hoc_phan"), pk=phien_id)
    if not can_manage_section(request.user, phien.lop_hoc_phan):
        return JsonResponse({"error": "Bạn không có quyền truy cập phiên này."}, status=403)
    if not phien_trong_gio_diem_danh(phien):
        return JsonResponse({"error": thong_tin_trang_thai_phien(phien)["thong_bao"]}, status=400)

    sinh_vien_list = []
    members = ThanhVienLopHocPhan.objects.select_related("sinh_vien").filter(
        lop_hoc_phan=phien.lop_hoc_phan,
        sinh_vien__dang_hoat_dong=True,
    )
    for member in members:
        descriptors = chuan_hoa_danh_sach_descriptor(member.sinh_vien.dac_trung_khuon_mat)
        payload = {
            "id": member.sinh_vien.id,
            "ma_sinh_vien": member.sinh_vien.ma_sinh_vien,
            "ho_ten": member.sinh_vien.ho_ten,
        }
        if descriptors:
            payload["dac_trung_khuon_mat"] = descriptors
        sinh_vien_list.append(payload)
    return JsonResponse(
        {
            "phien": {
                "id": phien.id,
                "ten_phien": phien.ten_phien,
                "lop_hoc_phan": phien.lop_hoc_phan.ten_mon_hoc,
                "nguong_nhan_dien": nguong_nhan_dien_hieu_dung(phien),
            },
            "provider": "insightface" if insightface_enabled() else "local",
            "sinh_vien": sinh_vien_list,
        }
    )


@require_POST
@login_required
def api_nhan_dien_khuon_mat(request):
    if not insightface_enabled():
        return JsonResponse({"error": "Provider hiện tại không hỗ trợ API nhận diện InsightFace."}, status=400)
    if not (is_admin(request.user) or is_teacher(request.user) or is_any_monitor(request.user)):
        return JsonResponse({"error": "Bạn không có quyền nhận diện phiên này."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"error": "Dữ liệu gửi lên không hợp lệ."}, status=400)

    frame_image = payload.get("frame_image")
    if not frame_image:
        return JsonResponse({"error": "Thiếu ảnh khuôn mặt để nhận diện."}, status=400)

    phien = get_object_or_404(PhienDiemDanh.objects.select_related("lop_hoc_phan"), pk=payload.get("phien_id"), dang_mo=True)
    if not can_manage_section(request.user, phien.lop_hoc_phan):
        return JsonResponse({"error": "Bạn không có quyền nhận diện phiên này."}, status=403)
    if not phien_trong_gio_diem_danh(phien):
        return JsonResponse({"error": thong_tin_trang_thai_phien(phien)["thong_bao"]}, status=400)

    session_students = [
        member.sinh_vien
        for member in ThanhVienLopHocPhan.objects.select_related("sinh_vien").filter(
            lop_hoc_phan=phien.lop_hoc_phan,
            sinh_vien__dang_hoat_dong=True,
        )
    ]
    try:
        sinh_vien, similarity, insight_message = identify_face_against_students(frame_image, session_students)
    except InsightFaceError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    if sinh_vien is None:
        return JsonResponse({"error": insight_message or "InsightFace không xác định được sinh viên."}, status=400)

    return JsonResponse(
        {
            "success": True,
            "student_id": sinh_vien.id,
            "student_name": sinh_vien.ho_ten,
            "student_code": sinh_vien.ma_sinh_vien,
            "similarity": round(similarity, 4),
        }
    )


@require_POST
@login_required
def api_diem_danh(request):
    if not (is_admin(request.user) or is_teacher(request.user) or is_any_monitor(request.user)):
        return JsonResponse({"error": "Sinh viên không được phép điểm danh."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"error": "Dữ liệu gửi lên không hợp lệ."}, status=400)

    phien = get_object_or_404(PhienDiemDanh.objects.select_related("lop_hoc_phan"), pk=payload.get("phien_id"), dang_mo=True)
    if not can_manage_section(request.user, phien.lop_hoc_phan):
        return JsonResponse({"error": "Bạn không có quyền điểm danh phiên này."}, status=403)
    if not phien_trong_gio_diem_danh(phien):
        return JsonResponse({"error": thong_tin_trang_thai_phien(phien)["thong_bao"]}, status=400)

    vector_client = payload.get("descriptor")

    if insightface_enabled():
        frame_image = payload.get("frame_image")
        if not frame_image:
            return JsonResponse({"error": "Thiếu ảnh khuôn mặt để nhận diện."}, status=400)

        requested_student_id = payload.get("sinh_vien_id")
        if requested_student_id:
            sinh_vien = get_object_or_404(SinhVien, pk=requested_student_id, dang_hoat_dong=True)
            if not ThanhVienLopHocPhan.objects.filter(lop_hoc_phan=phien.lop_hoc_phan, sinh_vien=sinh_vien).exists():
                return JsonResponse({"error": "Sinh viên không thuộc lớp học phần này."}, status=400)
            try:
                insight_ok, similarity, insight_message = insightface_verify_face_against_samples(
                    frame_image,
                    sinh_vien.mau_khuon_mat or [],
                )
            except InsightFaceError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            if not insight_ok:
                descriptors = chuan_hoa_danh_sach_descriptor(sinh_vien.dac_trung_khuon_mat)
                if not isinstance(vector_client, list) or len(vector_client) != 128:
                    return JsonResponse({"error": insight_message or "InsightFace xác thực thất bại."}, status=400)
                distance_stats = thong_ke_khoang_cach(descriptors, vector_client, top_k=3)
                fallback_distance = distance_stats["average_distance"]
                fallback_min_distance = distance_stats["min_distance"]
                fallback_threshold = nguong_nhan_dien_hieu_dung(phien)
                if fallback_distance > fallback_threshold or fallback_min_distance > (fallback_threshold - 0.03):
                    return JsonResponse({"error": insight_message or "InsightFace xác thực thất bại."}, status=400)
                similarity = max(0.0, min(1.0, 1 - fallback_distance))
                insight_message = "fallback_local"
        else:
            session_students = [
                member.sinh_vien
                for member in ThanhVienLopHocPhan.objects.select_related("sinh_vien").filter(
                    lop_hoc_phan=phien.lop_hoc_phan,
                    sinh_vien__dang_hoat_dong=True,
                )
            ]
            try:
                sinh_vien, similarity, insight_message = identify_face_against_students(frame_image, session_students)
            except InsightFaceError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            if sinh_vien is None:
                return JsonResponse({"error": insight_message or "InsightFace không xác định được đúng sinh viên."}, status=400)

        distance = 1 - similarity
    else:
        sinh_vien = get_object_or_404(SinhVien, pk=payload.get("sinh_vien_id"), dang_hoat_dong=True)
        if not ThanhVienLopHocPhan.objects.filter(lop_hoc_phan=phien.lop_hoc_phan, sinh_vien=sinh_vien).exists():
            return JsonResponse({"error": "Sinh viên không thuộc lớp học phần này."}, status=400)

        vector_client = payload.get("descriptor")
        if not isinstance(vector_client, list) or len(vector_client) != 128:
            return JsonResponse({"error": "Descriptor không hợp lệ."}, status=400)

    if aws_face_enabled() and not insightface_enabled():
        frame_image = payload.get("frame_image")
        if not frame_image:
            return JsonResponse({"error": "Thieu anh xac thuc AWS."}, status=400)
        try:
            aws_ok, similarity, aws_message = verify_face_against_samples(
                current_frame_data_url=frame_image,
                sample_images=sinh_vien.mau_khuon_mat or [],
            )
        except AWSFaceError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        if not aws_ok:
            return JsonResponse(
                {
                    "error": aws_message or "AWS xac thuc that bai.",
                    "aws_similarity": round(similarity, 2),
                },
                status=400,
            )

    if not insightface_enabled():
        descriptors = chuan_hoa_danh_sach_descriptor(sinh_vien.dac_trung_khuon_mat)
        distance_stats = thong_ke_khoang_cach(descriptors, vector_client, top_k=3)
        distance = distance_stats["average_distance"]
        min_distance = distance_stats["min_distance"]
        nguong_hieu_dung = nguong_nhan_dien_hieu_dung(phien)
        if distance > nguong_hieu_dung or min_distance > (nguong_hieu_dung - 0.03):
            return JsonResponse({"error": "Khuôn mặt chưa đủ độ tin cậy."}, status=400)
        ghi_chu_metric = f"(avg={distance:.4f}, min={min_distance:.4f})"
    else:
        metric_label = "insightface_similarity"
        if insight_message == "fallback_local":
            metric_label = "fallback_local_similarity"
        ghi_chu_metric = f"({metric_label}={1 - distance:.4f})"

    ban_ghi, da_tao = BanGhiDiemDanh.objects.get_or_create(
        phien=phien,
        sinh_vien=sinh_vien,
        defaults={
            "do_tin_cay": max(0.0, min(1.0, 1 - distance)),
            "ghi_chu": (
                "Nhận diện bằng webcam lúc "
                f"{timezone.localtime().strftime('%H:%M:%S')} "
                f"{ghi_chu_metric}"
            ),
        },
    )
    return JsonResponse(
        {
            "success": True,
            "created": da_tao,
            "student_id": sinh_vien.id,
            "student_name": sinh_vien.ho_ten,
            "student_code": sinh_vien.ma_sinh_vien,
            "confidence": round(ban_ghi.do_tin_cay, 4),
            "message": "Điểm danh thành công." if da_tao else "Sinh viên đã được điểm danh trước đó.",
        }
    )



