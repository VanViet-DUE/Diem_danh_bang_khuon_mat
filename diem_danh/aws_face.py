import base64
from typing import Optional, Tuple

from django.conf import settings

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
except Exception:  # pragma: no cover - optional dependency
    boto3 = None
    BotoCoreError = Exception
    ClientError = Exception


class AWSFaceError(Exception):
    pass


def aws_face_enabled() -> bool:
    return str(getattr(settings, "FACE_VERIFY_PROVIDER", "local")).lower() == "aws"


def _decode_data_url(image_data: str) -> bytes:
    if not isinstance(image_data, str) or "," not in image_data:
        raise AWSFaceError("Anh xac thuc khong hop le.")
    try:
        _, encoded = image_data.split(",", 1)
        return base64.b64decode(encoded)
    except Exception as exc:  # pragma: no cover - decode safety
        raise AWSFaceError("Khong giai ma duoc anh xac thuc.") from exc


def _rekognition_client():
    if boto3 is None:
        raise AWSFaceError("Thieu thu vien boto3 de ket noi AWS Rekognition.")

    region = getattr(settings, "AWS_REGION", "") or getattr(settings, "AWS_DEFAULT_REGION", "")
    if not region:
        raise AWSFaceError("Chua cau hinh AWS region.")

    aws_access_key_id = getattr(settings, "AWS_ACCESS_KEY_ID", "") or None
    aws_secret_access_key = getattr(settings, "AWS_SECRET_ACCESS_KEY", "") or None
    aws_session_token = getattr(settings, "AWS_SESSION_TOKEN", "") or None

    return boto3.client(
        "rekognition",
        region_name=region,
        aws_access_key_id=aws_access_key_id,
        aws_secret_access_key=aws_secret_access_key,
        aws_session_token=aws_session_token,
    )


def verify_face_against_samples(
    current_frame_data_url: str,
    sample_images: list,
    similarity_threshold: Optional[float] = None,
) -> Tuple[bool, float, str]:
    if not sample_images:
        return False, 0.0, "Sinh vien chua co mau khuon mat."

    threshold = float(
        similarity_threshold
        if similarity_threshold is not None
        else getattr(settings, "AWS_FACE_SIMILARITY_THRESHOLD", 93.0)
    )
    max_target_faces = int(getattr(settings, "AWS_FACE_MAX_TARGET_FACES", 1))

    target_bytes = _decode_data_url(current_frame_data_url)
    client = _rekognition_client()

    best_similarity = 0.0
    compared = 0
    for sample in sample_images:
        if not isinstance(sample, str) or "," not in sample:
            continue
        source_bytes = _decode_data_url(sample)
        try:
            response = client.compare_faces(
                SourceImage={"Bytes": source_bytes},
                TargetImage={"Bytes": target_bytes},
                SimilarityThreshold=threshold,
                QualityFilter="AUTO",
                MaxFaces=max_target_faces,
            )
        except (BotoCoreError, ClientError) as exc:
            raise AWSFaceError(f"Loi AWS Rekognition: {exc}") from exc

        compared += 1
        face_matches = response.get("FaceMatches", []) or []
        if face_matches:
            similarity = float(face_matches[0].get("Similarity", 0.0))
            if similarity > best_similarity:
                best_similarity = similarity

    if compared == 0:
        return False, 0.0, "Khong co mau anh hop le de doi chieu."
    if best_similarity >= threshold:
        return True, best_similarity, ""
    return False, best_similarity, "AWS xac thuc that bai."
