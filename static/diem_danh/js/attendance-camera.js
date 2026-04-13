const videoElement = document.getElementById("camera");
const canvasElement = document.getElementById("overlay");
const resultBox = document.getElementById("attendance-result");
const sessionSelect = document.getElementById("session-select");
const sessionTimeStatus = document.getElementById("session-time-status");
const startCameraButton = document.getElementById("start-camera-btn");
const stopCameraButton = document.getElementById("stop-camera-btn");
const modelSource = "https://cdn.jsdelivr.net/npm/@vladmandic/face-api/model/";

const MATCH_CONFIRM_FRAMES = 2;
const MATCH_STRICT_MARGIN = 0.03;
const TURN_HOLD_FRAMES = 1;
const ENABLE_LIVENESS = true;
const LIVENESS_STEP_TIMEOUT_MS = 8000;
const SMILE_HOLD_FRAMES = 1;
const TURN_SIDE_YAW_THRESHOLD = 0.04;
const TURN_BACK_YAW_THRESHOLD = 0.09;
const LIVENESS_FACE_LOST_GRACE_FRAMES = 3;
const ELLIPSE_CENTER_Y_RATIO = 0.48;
const ELLIPSE_RADIUS_X_RATIO = 0.23;
const ELLIPSE_RADIUS_Y_RATIO = 0.33;
const SMILE_RATIO_GAIN = 1.14;

let matcher = null;
let studentMap = new Map();
let activeSession = null;
let isRecording = false;
let isIdentifying = false;
let currentStream = null;
let detectInterval = null;
let modelsLoaded = false;
let recognitionProvider = "local";

let candidateLabel = null;
let candidateCount = 0;
let candidateDescriptor = null;
let verificationLabel = null;
let verificationDescriptor = null;

let livenessSteps = [];
let livenessIndex = 0;
let turnHold = 0;
let livenessStepStartedAt = 0;
let livenessBaseYaw = null;
let livenessBaseSmile = null;
let livenessFaceLostFrames = 0;
let successHistory = [];
let attendedStudentIds = new Set();
let alreadyNotifiedIds = new Set();

function updateResult(message, state = "idle") {
    resultBox.className = `result-card ${state}`;
    resultBox.innerHTML = "";

    const messageNode = document.createElement("div");
    messageNode.textContent = message;
    resultBox.appendChild(messageNode);

    if (!successHistory.length) {
        return;
    }

    const titleNode = document.createElement("div");
    titleNode.style.marginTop = "10px";
    titleNode.style.fontWeight = "700";
    titleNode.textContent = "Danh sach da diem danh:";
    resultBox.appendChild(titleNode);

    const listNode = document.createElement("ul");
    listNode.style.margin = "8px 0 0 18px";
    listNode.style.padding = "0";
    listNode.style.display = "grid";
    listNode.style.gap = "4px";
    successHistory.forEach((item) => {
        const li = document.createElement("li");
        li.textContent = `${item.time} - ${item.name}${item.code ? ` (${item.code})` : ""}`;
        listNode.appendChild(li);
    });
    resultBox.appendChild(listNode);
}

function addSuccessHistory(name, code = "") {
    const timeLabel = new Date().toLocaleTimeString("vi-VN", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
    });
    const existed = successHistory.some((item) => item.code && code && item.code === code);
    if (!existed) {
        successHistory.unshift({ name, code, time: timeLabel });
    }
}

function clearSuccessHistory() {
    successHistory = [];
}

function clearAttendanceCache() {
    attendedStudentIds = new Set();
    alreadyNotifiedIds = new Set();
}

function captureFrameDataUrl() {
    if (!videoElement.videoWidth || !videoElement.videoHeight) {
        return "";
    }
    const maxWidth = 640;
    const ratio = maxWidth / videoElement.videoWidth;
    const targetWidth = Math.max(1, Math.round(videoElement.videoWidth * Math.min(1, ratio)));
    const targetHeight = Math.max(1, Math.round(videoElement.videoHeight * Math.min(1, ratio)));

    const tempCanvas = document.createElement("canvas");
    tempCanvas.width = targetWidth;
    tempCanvas.height = targetHeight;
    const tempContext = tempCanvas.getContext("2d");
    tempContext.drawImage(videoElement, 0, 0, targetWidth, targetHeight);
    return tempCanvas.toDataURL("image/jpeg", 0.85);
}

function getGuideEllipse(width, height) {
    return {
        cx: width / 2,
        cy: height * ELLIPSE_CENTER_Y_RATIO,
        rx: width * ELLIPSE_RADIUS_X_RATIO,
        ry: height * ELLIPSE_RADIUS_Y_RATIO,
    };
}

function drawGuideEllipse(context, width, height, isValid = false) {
    const { cx, cy, rx, ry } = getGuideEllipse(width, height);
    context.save();
    context.fillStyle = "rgba(2, 8, 16, 0.46)";
    context.fillRect(0, 0, width, height);
    context.globalCompositeOperation = "destination-out";
    context.beginPath();
    context.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
    context.fill();
    context.globalCompositeOperation = "source-over";
    context.strokeStyle = isValid ? "rgba(57, 217, 138, 0.92)" : "rgba(77, 208, 225, 0.92)";
    context.lineWidth = 4;
    context.setLineDash([10, 8]);
    context.beginPath();
    context.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
    context.stroke();
    context.restore();
}

function faceInsideGuide(box, width, height) {
    const { cx, cy, rx, ry } = getGuideEllipse(width, height);
    const faceCx = box.x + (box.width / 2);
    const faceCy = box.y + (box.height / 2);
    const normalizedDistance = (((faceCx - cx) ** 2) / (rx ** 2)) + (((faceCy - cy) ** 2) / (ry ** 2));
    const faceFitsHorizontally = box.width <= (rx * 2.1);
    const faceFitsVertically = box.height <= (ry * 2.1);
    return normalizedDistance <= 0.42 && faceFitsHorizontally && faceFitsVertically;
}

function getCookie(name) {
    const matches = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
    return matches ? decodeURIComponent(matches[1]) : "";
}

function getSelectedSessionMeta() {
    const option = sessionSelect?.selectedOptions?.[0];
    if (!option || !option.value) {
        return null;
    }
    return {
        id: option.value,
        canStart: option.dataset.canStart === "true",
        status: option.dataset.status || "",
        message: option.dataset.message || "",
    };
}

function renderSessionStatus() {
    if (!sessionTimeStatus) {
        return;
    }
    const sessionMeta = getSelectedSessionMeta();
    if (!sessionMeta) {
        sessionTimeStatus.textContent = "Chon mot phien de kiem tra thoi gian diem danh.";
        sessionTimeStatus.className = "lookup-result";
        startCameraButton.disabled = false;
        return;
    }

    sessionTimeStatus.textContent = sessionMeta.message;
    sessionTimeStatus.className = `lookup-result ${sessionMeta.canStart ? "success" : "warning"}`;
    startCameraButton.disabled = !sessionMeta.canStart;
}

async function loadModels() {
    await Promise.all([
        faceapi.nets.tinyFaceDetector.loadFromUri(modelSource),
        faceapi.nets.faceLandmark68Net.loadFromUri(modelSource),
        faceapi.nets.faceRecognitionNet.loadFromUri(modelSource),
    ]);
    modelsLoaded = true;
}

async function startCamera() {
    if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("Trinh duyet khong ho tro getUserMedia.");
    }

    currentStream = await navigator.mediaDevices.getUserMedia({
        video: {
            facingMode: "user",
            width: { ideal: 1280 },
            height: { ideal: 720 },
        },
        audio: false,
    });
    videoElement.srcObject = currentStream;
    await videoElement.play();
}

function resetMatchState() {
    candidateLabel = null;
    candidateCount = 0;
    candidateDescriptor = null;
}

function resetVerificationState() {
    verificationLabel = null;
    verificationDescriptor = null;
    resetLivenessState();
}

function livenessLabel(step) {
    if (step === "turn_left") {
        return "Vui long xoay mat sang trai";
    }
    if (step === "turn_right") {
        return "Vui long xoay mat sang phai";
    }
    if (step === "smile") {
        return "Vui long cuoi de xac thuc nguoi that";
    }
    if (step === "turn_back") {
        return "Vui long xoay mat lai nhin thang vao camera";
    }
    return "Vui long giu mat trong khung hinh";
}

function distanceBetweenPoints(pointA, pointB) {
    return Math.hypot(pointA.x - pointB.x, pointA.y - pointB.y);
}

function smileRatio(landmarks) {
    const mouth = landmarks.getMouth?.();
    if (!mouth || mouth.length < 20) {
        return 0;
    }
    const leftCorner = mouth[0];
    const rightCorner = mouth[6];
    const topLip = mouth[13];
    const bottomLip = mouth[19];
    const width = distanceBetweenPoints(leftCorner, rightCorner);
    const height = distanceBetweenPoints(topLip, bottomLip) || 1;
    return width / height;
}

function resetLivenessState() {
    livenessSteps = ["turn_left", "turn_right", "smile", "turn_back"];
    livenessIndex = 0;
    turnHold = 0;
    livenessStepStartedAt = Date.now();
    livenessBaseYaw = null;
    livenessBaseSmile = null;
    livenessFaceLostFrames = 0;
}

function stopCamera() {
    if (detectInterval) {
        clearInterval(detectInterval);
        detectInterval = null;
    }

    if (currentStream) {
        currentStream.getTracks().forEach((track) => track.stop());
        currentStream = null;
    }

    videoElement.srcObject = null;
    const context = canvasElement.getContext("2d");
    context.clearRect(0, 0, canvasElement.width, canvasElement.height);
    resetMatchState();
    resetVerificationState();
    clearSuccessHistory();
    clearAttendanceCache();
    updateResult("Camera da tat.", "idle");
}

function stepTurnDone(landmarks, step) {
    const jaw = landmarks.getJawOutline();
    const nose = landmarks.getNose();
    if (!jaw || jaw.length < 17 || !nose || nose.length < 4) {
        turnHold = 0;
        return false;
    }

    const leftX = jaw[0].x;
    const rightX = jaw[16].x;
    const faceWidth = Math.max(1, rightX - leftX);
    const faceCenterX = (leftX + rightX) / 2;
    const noseX = nose[3].x;
    const yaw = (noseX - faceCenterX) / faceWidth;
    if (livenessBaseYaw === null) {
        livenessBaseYaw = yaw;
    }
    const yawDelta = yaw - livenessBaseYaw;

    if (step === "turn_left") {
        if (yawDelta < -TURN_SIDE_YAW_THRESHOLD) {
            turnHold += 1;
        } else {
            turnHold = 0;
        }
        return turnHold >= TURN_HOLD_FRAMES;
    }

    if (step === "turn_right") {
        if (yawDelta > TURN_SIDE_YAW_THRESHOLD) {
            turnHold += 1;
        } else {
            turnHold = 0;
        }
        return turnHold >= TURN_HOLD_FRAMES;
    }

    if (step === "turn_back") {
        if (Math.abs(yawDelta) < TURN_BACK_YAW_THRESHOLD) {
            turnHold += 1;
        } else {
            turnHold = 0;
        }
        return turnHold >= TURN_HOLD_FRAMES;
    }

    const matched = Math.abs(yawDelta) > TURN_SIDE_YAW_THRESHOLD;
    if (matched) {
        turnHold += 1;
    } else {
        turnHold = 0;
    }
    return turnHold >= TURN_HOLD_FRAMES;
}

function stepSmileDone(landmarks) {
    const ratio = smileRatio(landmarks);
    if (!ratio) {
        turnHold = 0;
        return false;
    }
    if (livenessBaseSmile === null || ratio < livenessBaseSmile) {
        livenessBaseSmile = ratio;
    }
    if (ratio > livenessBaseSmile * SMILE_RATIO_GAIN) {
        turnHold += 1;
    } else {
        turnHold = 0;
    }
    return turnHold >= SMILE_HOLD_FRAMES;
}

function updateLiveness(detection) {
    if (!detection?.landmarks) {
        livenessFaceLostFrames += 1;
        return livenessFaceLostFrames <= LIVENESS_FACE_LOST_GRACE_FRAMES;
    }
    livenessFaceLostFrames = 0;

    if (livenessIndex >= livenessSteps.length) {
        return true;
    }

    if (Date.now() - livenessStepStartedAt > LIVENESS_STEP_TIMEOUT_MS) {
        resetLivenessState();
        return false;
    }

    const step = livenessSteps[livenessIndex];
    const done = step === "smile"
        ? stepSmileDone(detection.landmarks)
        : stepTurnDone(detection.landmarks, step);

    if (done) {
        livenessIndex += 1;
        turnHold = 0;
        livenessStepStartedAt = Date.now();
        if (livenessIndex < livenessSteps.length) {
            livenessBaseYaw = null;
            livenessBaseSmile = null;
        }
    }

    return livenessIndex >= livenessSteps.length;
}

async function loadSessionFaces(sessionId) {
    matcher = null;
    studentMap = new Map();
    activeSession = null;
    recognitionProvider = "local";
    resetMatchState();
    resetVerificationState();
    clearSuccessHistory();
    clearAttendanceCache();

    if (!sessionId) {
        updateResult("Hay chon phien diem danh.", "idle");
        return;
    }

    const response = await fetch(`${window.attendanceConfig.apiFacesUrl}?phien_id=${sessionId}`);
    const data = await response.json();
    if (!response.ok) {
        updateResult(data.error || "Khong tai duoc danh sach khuon mat.", "error");
        return;
    }

    data.sinh_vien.forEach((student) => {
        studentMap.set(String(student.id), student);
    });
    recognitionProvider = data.provider || "local";
    const labeledDescriptors = data.sinh_vien
        .filter((student) => Array.isArray(student.dac_trung_khuon_mat) && student.dac_trung_khuon_mat.length)
        .map((student) => new faceapi.LabeledFaceDescriptors(
            String(student.id),
            student.dac_trung_khuon_mat.map((descriptor) => new Float32Array(descriptor)),
        ));
    if (labeledDescriptors.length) {
        matcher = new faceapi.FaceMatcher(labeledDescriptors, data.phien.nguong_nhan_dien);
    }
    activeSession = data.phien;
    updateResult(
        `Da nap ${data.sinh_vien.length} sinh vien. Provider: ${recognitionProvider}.`,
        "success",
    );
}

async function saveAttendance(studentId, descriptor) {
    if (isRecording) {
        return;
    }

    isRecording = true;
    try {
        const payload = recognitionProvider === "insightface"
            ? {
                phien_id: activeSession.id,
                sinh_vien_id: studentId,
                frame_image: captureFrameDataUrl(),
                descriptor: descriptor ? Array.from(descriptor) : null,
            }
            : {
                phien_id: activeSession.id,
                sinh_vien_id: studentId,
                descriptor: Array.from(descriptor),
                frame_image: captureFrameDataUrl(),
            };
        const response = await fetch(window.attendanceConfig.apiAttendanceUrl, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCookie("csrftoken"),
            },
            body: JSON.stringify(payload),
        });
        const data = await response.json();
        if (response.ok && data.success) {
            if (data.created) {
                addSuccessHistory(data.student_name || "Sinh vien", data.student_code || "");
                attendedStudentIds.add(String(data.student_id || studentId));
            } else {
                attendedStudentIds.add(String(data.student_id || studentId));
                alreadyNotifiedIds.add(String(data.student_id || studentId));
            }
        }
        updateResult(`${data.student_name || ""} - ${data.message || data.error}`, response.ok ? "success" : "error");
        resetMatchState();
        resetVerificationState();
    } finally {
        setTimeout(() => {
            isRecording = false;
        }, 1800);
    }
}

function updateMatchStreak(bestMatch, descriptor) {
    if (candidateLabel === bestMatch.label) {
        candidateCount += 1;
        candidateDescriptor = descriptor;
    } else {
        candidateLabel = bestMatch.label;
        candidateCount = 1;
        candidateDescriptor = descriptor;
    }

    const studentName = studentMap.get(bestMatch.label)?.ho_ten || "Nguoi dung";
    updateResult(
        `Dang xac nhan ${studentName}: ${candidateCount}/${MATCH_CONFIRM_FRAMES}.`,
        "idle",
    );

    return candidateCount >= MATCH_CONFIRM_FRAMES;
}

async function identifyCandidateWithInsightFace() {
    const response = await fetch(window.attendanceConfig.apiIdentifyUrl, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCookie("csrftoken"),
        },
        body: JSON.stringify({
            phien_id: activeSession.id,
            frame_image: captureFrameDataUrl(),
        }),
    });
    const data = await response.json();
    if (!response.ok) {
        throw new Error(data.error || "Khong nhan dien duoc sinh vien.");
    }
    return data;
}

function startAngleVerification(bestMatch, descriptor) {
    verificationLabel = bestMatch.label;
    verificationDescriptor = descriptor;
    resetLivenessState();
}

function findLocalMatch(descriptor) {
    if (!matcher || !descriptor) {
        return null;
    }
    const bestMatch = matcher.findBestMatch(descriptor);
    const strictThreshold = Math.min(0.75, activeSession.nguong_nhan_dien + MATCH_STRICT_MARGIN);
    if (bestMatch.label === "unknown" || bestMatch.distance > strictThreshold) {
        return null;
    }
    return bestMatch;
}

function verificationMessage(label) {
    const studentName = studentMap.get(label)?.ho_ten || "Nguoi dung";
    return `Da nhan dien ${studentName}. ${livenessLabel(livenessSteps[livenessIndex])}.`;
}

async function detectLoop() {
    if (detectInterval) {
        clearInterval(detectInterval);
    }

    detectInterval = setInterval(async () => {
        if (!activeSession || !videoElement.videoWidth) {
            return;
        }
        if (recognitionProvider === "local" && !matcher) {
            return;
        }

        const displaySize = { width: videoElement.videoWidth, height: videoElement.videoHeight };
        faceapi.matchDimensions(canvasElement, displaySize);

        const detections = await faceapi
            .detectAllFaces(videoElement, new faceapi.TinyFaceDetectorOptions())
            .withFaceLandmarks()
            .withFaceDescriptors();

        const resizedDetections = faceapi.resizeResults(detections, displaySize);
        const context = canvasElement.getContext("2d");
        context.clearRect(0, 0, canvasElement.width, canvasElement.height);
        drawGuideEllipse(
            context,
            canvasElement.width,
            canvasElement.height,
            resizedDetections.length === 1 && faceInsideGuide(resizedDetections[0].detection.box, canvasElement.width, canvasElement.height),
        );

        resizedDetections.forEach((detection) => {
            let label = "Dang kiem tra";
            if (recognitionProvider === "local" && matcher) {
                const bestMatch = matcher.findBestMatch(detection.descriptor);
                label = bestMatch.label === "unknown"
                    ? "Khong xac dinh"
                    : `${studentMap.get(bestMatch.label)?.ho_ten || "Da nhan dien"} (${bestMatch.distance.toFixed(3)})`;
            } else if (verificationLabel) {
                label = studentMap.get(String(verificationLabel))?.ho_ten || "Dang xac thuc";
            }
            new faceapi.draw.DrawBox(detection.detection.box, { label }).draw(canvasElement);
        });

        if (resizedDetections.length !== 1) {
            resetMatchState();
            if (verificationLabel && ENABLE_LIVENESS && resizedDetections.length === 0) {
                const stillTracking = updateLiveness(null);
                if (stillTracking) {
                    updateResult(verificationMessage(verificationLabel), "idle");
                } else {
                    resetVerificationState();
                    updateResult("Da mat khuon mat trong luc xac thuc goc nhin. Vui long nhin lai vao camera.", "error");
                }
                return;
            }
            if (verificationLabel) {
                resetVerificationState();
            }
            updateResult("Can dung 1 nguoi trong khung hinh de diem danh.", "error");
            return;
        }

        const detection = resizedDetections[0];
        if (!faceInsideGuide(detection.detection.box, canvasElement.width, canvasElement.height)) {
            resetMatchState();
            if (!verificationLabel) {
                updateResult("Dua khuon mat vao dung khung elip de nhan dien.", "idle");
            } else {
                updateResult("Giu khuon mat trong khung elip trong luc xac thuc.", "idle");
            }
            return;
        }
        if (recognitionProvider === "insightface") {
            if (verificationLabel) {
                const livenessPassed = updateLiveness(detection);
                if (!livenessPassed) {
                    updateResult(verificationMessage(String(verificationLabel)), "idle");
                    return;
                }

                updateResult("Da xac thuc du goc mat va chuyen dong. Dang luu diem danh...", "success");
                await saveAttendance(verificationLabel, null);
                return;
            }

            candidateCount += 1;
            updateResult(`Dang nhan dien sinh vien: ${candidateCount}/${MATCH_CONFIRM_FRAMES}.`, "idle");
            if (candidateCount < MATCH_CONFIRM_FRAMES || isIdentifying) {
                return;
            }

            isIdentifying = true;
            try {
                const identified = await identifyCandidateWithInsightFace();
                const identifiedId = String(identified.student_id);
                if (attendedStudentIds.has(identifiedId)) {
                    updateResult(`${identified.student_name} - Sinh vien da diem danh truoc do.`, "idle");
                    alreadyNotifiedIds.add(identifiedId);
                    resetMatchState();
                    return;
                }

                verificationLabel = identifiedId;
                verificationDescriptor = null;
                resetLivenessState();
                resetMatchState();
                updateResult(
                    `Da nhan dien ${identified.student_name}. ${livenessLabel(livenessSteps[livenessIndex])}.`,
                    "success",
                );
            } catch (error) {
                const localBestMatch = findLocalMatch(detection.descriptor);
                if (localBestMatch) {
                    startAngleVerification(localBestMatch, detection.descriptor);
                    resetMatchState();
                    updateResult(
                        `InsightFace chua ro. Tam dung matcher cuc bo cho ${studentMap.get(localBestMatch.label)?.ho_ten || "sinh vien"}. ${livenessLabel(livenessSteps[livenessIndex])}.`,
                        "success",
                    );
                } else {
                    resetMatchState();
                    updateResult(error.message || "Khong nhan dien duoc sinh vien.", "error");
                }
            } finally {
                isIdentifying = false;
            }
            return;
        }

        const bestMatch = matcher.findBestMatch(detection.descriptor);
        const strictThreshold = Math.min(0.75, activeSession.nguong_nhan_dien + MATCH_STRICT_MARGIN);

        if (bestMatch.label === "unknown" || bestMatch.distance > strictThreshold) {
            resetMatchState();
            updateResult("Khuon mat chua du tin cay. Vui long nhin thang vao camera.", "error");
            return;
        }

        const matchedId = String(bestMatch.label);
        if (attendedStudentIds.has(matchedId)) {
            if (!alreadyNotifiedIds.has(matchedId)) {
                const studentName = studentMap.get(matchedId)?.ho_ten || "Sinh vien";
                updateResult(`${studentName} - Sinh vien da diem danh truoc do.`, "idle");
                alreadyNotifiedIds.add(matchedId);
            }
            return;
        }

        if (verificationLabel) {
            if (matchedId !== verificationLabel) {
                resetMatchState();
                resetVerificationState();
                updateResult("Nguoi dang xoay mat khong con trung voi nguoi vua nhan dien. Vui long thu lai.", "error");
                return;
            }

            const livenessPassed = updateLiveness(detection);
            if (!livenessPassed) {
                updateResult(verificationMessage(verificationLabel), "idle");
                return;
            }

            updateResult("Da xac thuc du goc mat va chuyen dong. Dang luu diem danh...", "success");
            await saveAttendance(verificationLabel, verificationDescriptor || detection.descriptor);
            return;
        }

        const isReady = updateMatchStreak(bestMatch, detection.descriptor);
        if (isReady) {
            startAngleVerification(bestMatch, candidateDescriptor || detection.descriptor);
            resetMatchState();
            updateResult(verificationMessage(bestMatch.label), "success");
        }
    }, 900);
}

sessionSelect?.addEventListener("change", async (event) => {
    renderSessionStatus();
    const sessionMeta = getSelectedSessionMeta();
    if (!sessionMeta?.canStart) {
        updateResult(sessionMeta?.message || "Phien nay chua the bat camera.", "error");
        return;
    }
    if (currentStream) {
        await loadSessionFaces(event.target.value);
    }
});

async function bootCameraFlow() {
    try {
        if (!window.isSecureContext && !["localhost", "127.0.0.1"].includes(window.location.hostname)) {
            throw new Error("Trinh duyet chi cho phep camera tren HTTPS hoac localhost.");
        }

        const sessionMeta = getSelectedSessionMeta();
        if (!sessionMeta) {
            throw new Error("Hay chon phien diem danh truoc khi bat camera.");
        }
        if (!sessionMeta.canStart) {
            throw new Error(sessionMeta.message || "Chua toi gio diem danh.");
        }

        if (!modelsLoaded) {
            updateResult("Dang tai mo hinh nhan dien...", "idle");
            await loadModels();
        }

        updateResult("Dang mo camera...", "idle");
        await startCamera();
        await loadSessionFaces(sessionMeta.id);
        await detectLoop();
    } catch (error) {
        updateResult(error.message || "Khong the khoi dong camera hoac mo hinh nhan dien.", "error");
    }
}

startCameraButton?.addEventListener("click", async () => {
    await bootCameraFlow();
});

stopCameraButton?.addEventListener("click", () => {
    stopCamera();
    renderSessionStatus();
});

renderSessionStatus();
updateResult("Bam 'Bat camera' de cap quyen webcam va khoi dong nhan dien.", "idle");
