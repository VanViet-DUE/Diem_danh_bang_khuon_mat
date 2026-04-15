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


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _safe_roi(gray_image: np.ndarray, center_x: float, center_y: float, half_width: float, half_height: float) -> Optional[np.ndarray]:
    height, width = gray_image.shape[:2]
    x1 = max(0, int(round(center_x - half_width)))
    y1 = max(0, int(round(center_y - half_height)))
    x2 = min(width, int(round(center_x + half_width)))
    y2 = min(height, int(round(center_y + half_height)))
    if x2 <= x1 or y2 <= y1:
        return None
    roi = gray_image[y1:y2, x1:x2]
    return roi if roi.size else None


def _roi_edge_density(gray_roi: Optional[np.ndarray]) -> float:
    if gray_roi is None or gray_roi.size == 0:
        return 0.0
    edges = cv2.Canny(gray_roi, 60, 160)
    return float(np.count_nonzero(edges)) / float(edges.size or 1)


def _roi_dark_ratio(gray_roi: Optional[np.ndarray]) -> float:
    if gray_roi is None or gray_roi.size == 0:
        return 0.0
    return float(np.count_nonzero(gray_roi < 90)) / float(gray_roi.size or 1)


def _estimate_glasses_score(image: np.ndarray, face) -> float:
    if cv2 is None:
        return 0.0

    keypoints = np.asarray(getattr(face, "kps", None), dtype=np.float32)
    bbox = np.asarray(getattr(face, "bbox", None), dtype=np.float32)
    if keypoints.shape != (5, 2) or bbox.shape[0] != 4:
        return 0.0

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    left_eye, right_eye = keypoints[0], keypoints[1]
    face_width = max(float(bbox[2] - bbox[0]), 1.0)
    face_height = max(float(bbox[3] - bbox[1]), 1.0)
    eye_distance = max(float(np.linalg.norm(right_eye - left_eye)), 1.0)

    eye_half_width = max(eye_distance * 0.22, face_width * 0.08)
    eye_half_height = max(face_height * 0.085, 8.0)
    left_roi = _safe_roi(gray, left_eye[0], left_eye[1], eye_half_width, eye_half_height)
    right_roi = _safe_roi(gray, right_eye[0], right_eye[1], eye_half_width, eye_half_height)

    bridge_center_x = (left_eye[0] + right_eye[0]) / 2.0
    bridge_center_y = (left_eye[1] + right_eye[1]) / 2.0
    bridge_roi = _safe_roi(gray, bridge_center_x, bridge_center_y, eye_distance * 0.18, eye_half_height * 0.9)

    eye_edge_density = (_roi_edge_density(left_roi) + _roi_edge_density(right_roi)) / 2.0
    bridge_edge_density = _roi_edge_density(bridge_roi)
    dark_ratio = (_roi_dark_ratio(left_roi) + _roi_dark_ratio(right_roi)) / 2.0

    edge_score = _clip01((eye_edge_density - 0.085) / 0.10)
    bridge_score = _clip01((bridge_edge_density - 0.05) / 0.10)
    dark_score = _clip01((dark_ratio - 0.16) / 0.18)
    return (edge_score * 0.5) + (bridge_score * 0.3) + (dark_score * 0.2)


def _probe_from_data_url(image_data: str) -> dict[str, object]:
    image = _decode_data_url(image_data)
    faces = _get_app().get(image)
    if not faces:
        raise InsightFaceError("Khong tim thay khuon mat trong anh.")

    face = _largest_face(faces)
    embedding = getattr(face, "normed_embedding", None)
    if embedding is None:
        raise InsightFaceError("Khong tao duoc dac trung khuon mat.")
    return {
        "embedding": np.asarray(embedding, dtype=np.float32),
        "glasses_score": _estimate_glasses_score(image, face),
    }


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
            embeddings.append(_probe_from_data_url(sample)["embedding"])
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


def compare_sample_sets(candidate_images: list, reference_images: list) -> dict[str, float]:
    candidate_embeddings = _sample_embeddings(0, candidate_images or [])
    reference_embeddings = _sample_embeddings(-1, reference_images or [])
    if not candidate_embeddings or not reference_embeddings:
        raise InsightFaceError("Khong du mau khuon mat hop le de doi chieu dang ky.")

    blended_scores = []
    best_scores = []
    for embedding in candidate_embeddings:
        stats = _top_similarity_stats(embedding, reference_embeddings)
        blended_scores.append(stats["blended_similarity"])
        best_scores.append(stats["best_similarity"])

    blended_scores.sort(reverse=True)
    best_scores.sort(reverse=True)
    top_count = min(4, len(blended_scores))
    top_best_threshold = max(0.0, blended_scores[0] - 0.02)
    return {
        "best_similarity": blended_scores[0],
        "average_similarity": sum(blended_scores[:top_count]) / top_count,
        "strong_match_count": sum(1 for score in best_scores if score >= top_best_threshold),
    }


def verify_face_against_samples(current_frame_data_url: str, sample_images: list) -> tuple[bool, float, str]:
    if not sample_images:
        return False, 0.0, "Sinh vien chua co mau khuon mat."

    probe = _probe_from_data_url(current_frame_data_url)
    probe_embedding = probe["embedding"]
    embeddings = _sample_embeddings(0, sample_images)
    if not embeddings:
        return False, 0.0, "Khong co mau khuon mat hop le de doi chieu."

    stats = _top_similarity_stats(probe_embedding, embeddings)
    verify_threshold = float(getattr(settings, "INSIGHTFACE_VERIFY_MIN_SIMILARITY", 0.33))
    strong_threshold = float(getattr(settings, "INSIGHTFACE_STRONG_MATCH_SIMILARITY", 0.42))
    glasses_threshold = float(getattr(settings, "INSIGHTFACE_GLASSES_SCORE_THRESHOLD", 0.58))
    glasses_penalty = float(getattr(settings, "INSIGHTFACE_GLASSES_SIMILARITY_PENALTY", 0.035))
    glasses_strong_bonus = float(getattr(settings, "INSIGHTFACE_GLASSES_STRONG_MATCH_BONUS", 0.015))
    glasses_detected = float(probe["glasses_score"]) >= glasses_threshold
    effective_similarity = stats["blended_similarity"] - (glasses_penalty if glasses_detected else 0.0)
    effective_strong_threshold = strong_threshold + (glasses_strong_bonus if glasses_detected else 0.0)

    if effective_similarity >= verify_threshold or stats["best_similarity"] >= effective_strong_threshold:
        return True, max(0.0, effective_similarity), ""
    return False, max(0.0, effective_similarity), "InsightFace xac thuc that bai."


def identify_face_against_students(current_frame_data_url: str, students: list) -> tuple[Optional[object], float, str]:
    if not students:
        return None, 0.0, "Khong co sinh vien trong phien de so sanh."

    probe = _probe_from_data_url(current_frame_data_url)
    probe_embedding = probe["embedding"]
    threshold = float(getattr(settings, "INSIGHTFACE_MIN_SIMILARITY", 0.34))
    margin = float(getattr(settings, "INSIGHTFACE_SECOND_BEST_MARGIN", 0.015))
    strong_threshold = float(getattr(settings, "INSIGHTFACE_STRONG_MATCH_SIMILARITY", 0.42))
    glasses_threshold = float(getattr(settings, "INSIGHTFACE_GLASSES_SCORE_THRESHOLD", 0.58))
    glasses_penalty = float(getattr(settings, "INSIGHTFACE_GLASSES_SIMILARITY_PENALTY", 0.035))
    glasses_margin_bonus = float(getattr(settings, "INSIGHTFACE_GLASSES_MARGIN_BONUS", 0.02))
    glasses_strong_bonus = float(getattr(settings, "INSIGHTFACE_GLASSES_STRONG_MATCH_BONUS", 0.015))
    glasses_detected = float(probe["glasses_score"]) >= glasses_threshold
    effective_margin = margin + (glasses_margin_bonus if glasses_detected else 0.0)
    effective_strong_threshold = strong_threshold + (glasses_strong_bonus if glasses_detected else 0.0)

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
                "effective_similarity": stats["blended_similarity"] - (glasses_penalty if glasses_detected else 0.0),
            }
        )

    if not ranked_results:
        return None, 0.0, "Khong co mau InsightFace hop le trong phien."

    ranked_results.sort(key=lambda item: (item["effective_similarity"], item["best_similarity"]), reverse=True)
    best = ranked_results[0]
    second = ranked_results[1] if len(ranked_results) > 1 else None

    if best["effective_similarity"] < threshold:
        return None, max(0.0, best["effective_similarity"]), "Khuon mat chua du do tuong dong."
    if (
        second
        and (best["effective_similarity"] - second["effective_similarity"]) < effective_margin
        and best["best_similarity"] < effective_strong_threshold
    ):
        return None, max(0.0, best["effective_similarity"]), "Khuon mat qua giong nguoi khac trong lop. Vui long bo kinh neu co the, nhin thang va lai gan camera hon."

    return best["student"], max(0.0, best["effective_similarity"]), ""
