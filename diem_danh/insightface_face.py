import base64
import hashlib
import threading
from typing import Iterable, Optional

import numpy as np
from django.conf import settings

try:
    import cv2
    from insightface.app import FaceAnalysis
except Exception:  # pragma: no cover - optional dependency
    cv2 = None
    FaceAnalysis = None


class InsightFaceError(Exception):
    pass


_APP = None
_APP_LOCK = threading.Lock()
_SAMPLE_CACHE = {}


def insightface_enabled() -> bool:
    return str(getattr(settings, "FACE_VERIFY_PROVIDER", "local")).lower() == "insightface"


def _decode_data_url(image_data: str) -> np.ndarray:
    if cv2 is None:
        raise InsightFaceError("Thieu thu vien OpenCV de xu ly anh InsightFace.")
    if not isinstance(image_data, str) or "," not in image_data:
        raise InsightFaceError("Anh khuon mat khong hop le.")

    try:
        _, encoded = image_data.split(",", 1)
        raw = base64.b64decode(encoded)
    except Exception as exc:  # pragma: no cover - decode safety
        raise InsightFaceError("Khong giai ma duoc anh khuon mat.") from exc

    array = np.frombuffer(raw, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise InsightFaceError("Khong doc duoc anh khuon mat.")
    return image


def _get_app():
    global _APP
    if FaceAnalysis is None:
        raise InsightFaceError("Thieu thu vien insightface.")

    if _APP is not None:
        return _APP

    with _APP_LOCK:
        if _APP is None:
            providers = ["CPUExecutionProvider"]
            _APP = FaceAnalysis(name=getattr(settings, "INSIGHTFACE_MODEL_NAME", "buffalo_l"), providers=providers)
            _APP.prepare(ctx_id=-1, det_size=(640, 640))
    return _APP


def _largest_face(faces):
    if not faces:
        return None
    return max(
        faces,
        key=lambda face: (face.bbox[2] - face.bbox[0]) * (face.bbox[3] - face.bbox[1]),
    )


def _embedding_from_data_url(image_data: str) -> np.ndarray:
    image = _decode_data_url(image_data)
    faces = _get_app().get(image)
    if not faces:
        raise InsightFaceError("Khong tim thay khuon mat trong anh.")

    face = _largest_face(faces)
    embedding = getattr(face, "normed_embedding", None)
    if embedding is None:
        raise InsightFaceError("Khong tao duoc dac trung khuon mat.")
    return np.asarray(embedding, dtype=np.float32)


def _cache_key(student_id: int, sample_images: Iterable[str]) -> tuple[int, str]:
    digest = hashlib.sha1()
    for sample in sample_images:
        if isinstance(sample, str):
            digest.update(sample.encode("utf-8"))
    return student_id, digest.hexdigest()


def _sample_embeddings(student_id: int, sample_images: list) -> list[np.ndarray]:
    key = _cache_key(student_id, sample_images)
    cached = _SAMPLE_CACHE.get(key)
    if cached is not None:
        return cached

    embeddings = []
    for sample in sample_images:
        if not isinstance(sample, str) or "," not in sample:
            continue
        try:
            embeddings.append(_embedding_from_data_url(sample))
        except InsightFaceError:
            continue

    _SAMPLE_CACHE[key] = embeddings
    return embeddings


def _cosine_similarity(vector_a: np.ndarray, vector_b: np.ndarray) -> float:
    denom = float(np.linalg.norm(vector_a) * np.linalg.norm(vector_b)) or 1.0
    return float(np.dot(vector_a, vector_b) / denom)


def _top_similarity_stats(probe_embedding: np.ndarray, embeddings: list[np.ndarray]) -> dict[str, float]:
    similarities = sorted((_cosine_similarity(probe_embedding, emb) for emb in embeddings), reverse=True)
    top = similarities[: min(3, len(similarities))]
    average_similarity = sum(top) / len(top)
    best_similarity = similarities[0]
    blended_similarity = (average_similarity * 0.45) + (best_similarity * 0.55)
    return {
        "average_similarity": average_similarity,
        "best_similarity": best_similarity,
        "blended_similarity": blended_similarity,
    }


def verify_face_against_samples(current_frame_data_url: str, sample_images: list) -> tuple[bool, float, str]:
    if not sample_images:
        return False, 0.0, "Sinh vien chua co mau khuon mat."

    probe_embedding = _embedding_from_data_url(current_frame_data_url)
    embeddings = _sample_embeddings(0, sample_images)
    if not embeddings:
        return False, 0.0, "Khong co mau khuon mat hop le de doi chieu."

    stats = _top_similarity_stats(probe_embedding, embeddings)
    verify_threshold = float(getattr(settings, "INSIGHTFACE_VERIFY_MIN_SIMILARITY", 0.33))
    strong_threshold = float(getattr(settings, "INSIGHTFACE_STRONG_MATCH_SIMILARITY", 0.42))

    if stats["blended_similarity"] >= verify_threshold or stats["best_similarity"] >= strong_threshold:
        return True, stats["blended_similarity"], ""
    return False, stats["blended_similarity"], "InsightFace xac thuc that bai."


def identify_face_against_students(current_frame_data_url: str, students: list) -> tuple[Optional[object], float, str]:
    if not students:
        return None, 0.0, "Khong co sinh vien trong phien de so sanh."

    probe_embedding = _embedding_from_data_url(current_frame_data_url)
    threshold = float(getattr(settings, "INSIGHTFACE_MIN_SIMILARITY", 0.34))
    margin = float(getattr(settings, "INSIGHTFACE_SECOND_BEST_MARGIN", 0.015))
    strong_threshold = float(getattr(settings, "INSIGHTFACE_STRONG_MATCH_SIMILARITY", 0.42))

    ranked_results = []
    for student in students:
        embeddings = _sample_embeddings(student.id, student.mau_khuon_mat or [])
        if not embeddings:
            continue

        stats = _top_similarity_stats(probe_embedding, embeddings)
        ranked_results.append(
            {
                "student": student,
                "avg_similarity": stats["average_similarity"],
                "best_similarity": stats["best_similarity"],
                "blended_similarity": stats["blended_similarity"],
            }
        )

    if not ranked_results:
        return None, 0.0, "Khong co mau InsightFace hop le trong phien."

    ranked_results.sort(key=lambda item: (item["blended_similarity"], item["best_similarity"]), reverse=True)
    best = ranked_results[0]
    second = ranked_results[1] if len(ranked_results) > 1 else None

    if best["blended_similarity"] < threshold:
        return None, best["blended_similarity"], "Khuon mat chua du do tuong dong."
    if second and (best["blended_similarity"] - second["blended_similarity"]) < margin and best["best_similarity"] < strong_threshold:
        return None, best["blended_similarity"], "Khuon mat qua giong nguoi khac trong lop. Vui long nhin thang va lai gan camera hon."

    return best["student"], best["blended_similarity"], ""
