# AI Face Attendance

Du an Django diem danh sinh vien bang nhan dien khuon mat theo mo hinh giao vien bo mon - lop truong - lop hoc phan.

## Chuc nang

- Giao vien bo mon tao `LopHocPhan`, gan lop truong phu trach.
- Lop truong them sinh vien vao tung lop hoc phan va quet 5 mau khuon mat bang webcam.
- Moi dau tiet hoc, lop truong co the tao phien diem danh theo ngay hoc.
- Neu lop truong vang, giao vien bo mon cua hoc phan do van co the tao phien.
- He thong nhan dien khuon mat realtime va luu ban ghi diem danh vao CSDL.
- Giao vien xem duoc bao cao: ai vang, ai da diem danh, diem danh luc may gio.

## Cong nghe

- Backend: Django
- CSDL mac dinh: SQLite
- AI nhan dien: `face-api.js` tren trinh duyet
- Xac thuc nang cao tuy chon: AWS Rekognition (`boto3`)
- Webcam: `getUserMedia`

## Cach chay

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe -m pip install boto3
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

Mo:

- `http://127.0.0.1:8000/`
- `http://127.0.0.1:8000/dashboard/`
- `http://127.0.0.1:8000/admin/`

## Quy trinh khoi tao

1. Dang nhap `/admin/`.
2. Tao tai khoan cho giao vien va lop truong trong Django admin.
3. Vao `UserProfile` de doi vai tro tai khoan:
   - `GIAO_VIEN`
   - `LOP_TRUONG`
4. Tao `LopHoc`.
5. Tao `LopHocPhan`, gan giao vien va lop truong.
6. Dang nhap bang tai khoan lop truong hoac giao vien de them sinh vien vao hoc phan.
7. Tao phien diem danh va mo camera.

## Luu y

- Webcam chi chay tot tren `localhost`, `127.0.0.1` hoac HTTPS.
- Trang quet khuon mat va trang camera can internet de tai model `face-api.js` tu CDN.
- Moi sinh vien duoc luu 10 mau khuon mat de tang do on dinh khi nhan dien.
- De bat xac thuc AWS Rekognition khi diem danh, dat bien moi truong:
  - `FACE_VERIFY_PROVIDER=aws`
  - `AWS_REGION=ap-southeast-1` (hoac region ban dang dung)
  - `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (va `AWS_SESSION_TOKEN` neu co)
  - `AWS_FACE_SIMILARITY_THRESHOLD=93` (co the chinh 88-95 theo thuc te)
