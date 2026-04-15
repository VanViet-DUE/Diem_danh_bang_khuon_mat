const registerVideo = document.getElementById("register-camera");
const registerOverlay = document.getElementById("register-overlay");
const descriptorInput = document.getElementById("id_dac_trung_khuon_mat");
const sampleInput = document.getElementById("id_mau_khuon_mat");
const faceStatus = document.getElementById("face-status");
const modelStatus = document.getElementById("model-status");
const startRegisterCameraButton = document.getElementById("start-register-camera-btn");
const captureFaceButton = document.getElementById("capture-face-btn");
const resetFaceButton = document.getElementById("reset-face-btn");
const studentForm = document.getElementById("student-form");
const sampleGrid = document.getElementById("sample-grid");
const modelBaseUrl = "https://cdn.jsdelivr.net/npm/@vladmandic/face-api/model/";

const REQUIRED_SAMPLES = 10;
const MIN_DESCRIPTOR_DISTANCE = 0.12;
const MIN_FACE_AREA_RATIO = 0.035;
const MAX_CENTER_OFFSET_RATIO = 0.5;
const MIN_BRIGHTNESS = 40;
const MAX_BRIGHTNESS = 235;
const MIN_SHARPNESS = 2.2;
const FACE_SAMPLE_PADDING_RATIO = 0.22;
const FACE_SAMPLE_TARGET_SIZE = 320;
const ELLIPSE_CENTER_Y_RATIO = 0.48;
const ELLIPSE_RADIUS_X_RATIO = 0.23;
const ELLIPSE_RADIUS_Y_RATIO = 0.33;

let registerStream = null;
let registerInterval = null;
let registerModelsLoaded = false;
let latestDetection = null;
let capturedDescriptors = [];
let capturedSamples = [];

function parseBootstrapJson(scriptId) {
    const script = document.getElementById(scriptId);
    if (!script?.textContent) {
        return [];
    }
    try {
        const value = JSON.parse(script.textContent);
        return Array.isArray(value) ? value : [];
    } catch (error) {
        return [];
    }
}

function updateStatus(message) {
    faceStatus.textContent = message;
}

function renderSampleGrid() {
    sampleGrid.innerHTML = "";
    for (let index = 0; index < REQUIRED_SAMPLES; index += 1) {
        const item = document.createElement(capturedSamples[index] ? "img" : "div");
        if (capturedSamples[index]) {
            item.src = capturedSamples[index];
            item.alt = `Mau khuon mat ${index + 1}`;
            item.className = "sample-thumb";
        } else {
            item.className = "sample-slot";
            item.textContent = `Mau ${index + 1}`;
        }
        sampleGrid.appendChild(item);
    }
}

function syncHiddenFields() {
    descriptorInput.value = JSON.stringify(capturedDescriptors);
    sampleInput.value = JSON.stringify(capturedSamples);
}

function clearRegisterCanvas() {
    const context = registerOverlay.getContext("2d");
    context.clearRect(0, 0, registerOverlay.width, registerOverlay.height);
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

function normalizeDescriptor(vector) {
    const norm = Math.sqrt(vector.reduce((sum, value) => sum + (value * value), 0)) || 1;
    return vector.map((value) => value / norm);
}

function descriptorDistance(vecA, vecB) {
    const len = Math.min(vecA.length, vecB.length);
    let sum = 0;
    for (let i = 0; i < len; i += 1) {
        const d = vecA[i] - vecB[i];
        sum += d * d;
    }
    return Math.sqrt(sum);
}

function snapshotCurrentFrameCanvas() {
    const canvas = document.createElement("canvas");
    canvas.width = registerVideo.videoWidth;
    canvas.height = registerVideo.videoHeight;
    const context = canvas.getContext("2d");
    context.drawImage(registerVideo, 0, 0, canvas.width, canvas.height);
    return canvas;
}

function createFaceSampleCanvas(sourceCanvas, detection) {
    const box = detection.detection.box;
    const paddingX = box.width * FACE_SAMPLE_PADDING_RATIO;
    const paddingY = box.height * FACE_SAMPLE_PADDING_RATIO;
    const cropX = Math.max(0, Math.floor(box.x - paddingX));
    const cropY = Math.max(0, Math.floor(box.y - paddingY));
    const cropW = Math.max(1, Math.min(sourceCanvas.width - cropX, Math.floor(box.width + (paddingX * 2))));
    const cropH = Math.max(1, Math.min(sourceCanvas.height - cropY, Math.floor(box.height + (paddingY * 2))));

    const sampleCanvas = document.createElement("canvas");
    sampleCanvas.width = FACE_SAMPLE_TARGET_SIZE;
    sampleCanvas.height = FACE_SAMPLE_TARGET_SIZE;

    const context = sampleCanvas.getContext("2d");
    context.imageSmoothingEnabled = true;
    context.imageSmoothingQuality = "high";
    context.drawImage(
        sourceCanvas,
        cropX,
        cropY,
        cropW,
        cropH,
        0,
        0,
        FACE_SAMPLE_TARGET_SIZE,
        FACE_SAMPLE_TARGET_SIZE
    );
    return sampleCanvas;
}

function evaluateImageQuality(canvas, detection) {
    const box = detection.detection.box;
    const frameArea = Math.max(1, canvas.width * canvas.height);
    const faceArea = Math.max(1, box.width * box.height);
    const faceAreaRatio = faceArea / frameArea;

    const faceCenterX = box.x + (box.width / 2);
    const faceCenterY = box.y + (box.height / 2);
    const frameCenterX = canvas.width / 2;
    const frameCenterY = canvas.height / 2;
    const centerOffset = Math.sqrt(
        ((faceCenterX - frameCenterX) ** 2) + ((faceCenterY - frameCenterY) ** 2)
    ) / Math.max(1, Math.min(canvas.width, canvas.height));

    const context = canvas.getContext("2d");
    const cropX = Math.max(0, Math.floor(box.x));
    const cropY = Math.max(0, Math.floor(box.y));
    const cropW = Math.max(1, Math.min(canvas.width - cropX, Math.floor(box.width)));
    const cropH = Math.max(1, Math.min(canvas.height - cropY, Math.floor(box.height)));
    const imageData = context.getImageData(cropX, cropY, cropW, cropH).data;

    let sumLuma = 0;
    let edgeSum = 0;
    let pxCount = 0;
    const gray = new Array(cropW * cropH);

    for (let i = 0, j = 0; i < imageData.length; i += 4, j += 1) {
        const r = imageData[i];
        const g = imageData[i + 1];
        const b = imageData[i + 2];
        const luma = (0.299 * r) + (0.587 * g) + (0.114 * b);
        gray[j] = luma;
        sumLuma += luma;
        pxCount += 1;
    }

    for (let y = 0; y < cropH - 1; y += 1) {
        for (let x = 0; x < cropW - 1; x += 1) {
            const idx = (y * cropW) + x;
            const gx = Math.abs(gray[idx] - gray[idx + 1]);
            const gy = Math.abs(gray[idx] - gray[idx + cropW]);
            edgeSum += gx + gy;
        }
    }

    const brightness = sumLuma / Math.max(1, pxCount);
    const sharpness = edgeSum / Math.max(1, (cropW - 1) * (cropH - 1));
    const normalizedSharpness = sharpness * Math.max(0.65, faceAreaRatio * 8);

    if (!faceInsideGuide(box, canvas.width, canvas.height)) {
        return { ok: false, message: "Dat khuon mat nam gon trong khung elip." };
    }

    if (faceAreaRatio < MIN_FACE_AREA_RATIO) {
        return { ok: false, message: "Mat qua nho, lai gan camera hon." };
    }
    if (centerOffset > MAX_CENTER_OFFSET_RATIO) {
        return { ok: false, message: "Dat mat vao giua khung hinh." };
    }
    if (brightness < MIN_BRIGHTNESS) {
        return { ok: false, message: "Anh qua toi." };
    }
    if (brightness > MAX_BRIGHTNESS) {
        return { ok: false, message: "Anh qua sang." };
    }
    if (normalizedSharpness < MIN_SHARPNESS) {
        return { ok: false, message: "Anh bi mo, giu may on dinh hon." };
    }
    return { ok: true, message: "" };
}

async function loadFaceModels() {
    await Promise.all([
        faceapi.nets.tinyFaceDetector.loadFromUri(modelBaseUrl),
        faceapi.nets.faceLandmark68Net.loadFromUri(modelBaseUrl),
        faceapi.nets.faceRecognitionNet.loadFromUri(modelBaseUrl),
    ]);
    registerModelsLoaded = true;
    modelStatus.textContent = "Model da san sang. Bam Bat camera de chup 10 mau.";
}

async function startRegisterCamera() {
    if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("Trinh duyet khong ho tro webcam.");
    }
    if (!window.isSecureContext && !["localhost", "127.0.0.1"].includes(window.location.hostname)) {
        throw new Error("Trang dang ky camera chi chay tren HTTPS hoac localhost.");
    }

    registerStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
    });
    registerVideo.srcObject = registerStream;
    await registerVideo.play();
}

function stopRegisterCamera() {
    if (registerInterval) {
        clearInterval(registerInterval);
        registerInterval = null;
    }

    if (registerStream) {
        registerStream.getTracks().forEach((track) => track.stop());
        registerStream = null;
    }

    registerVideo.srcObject = null;
    clearRegisterCanvas();
}

async function startPreviewDetection() {
    if (registerInterval) {
        clearInterval(registerInterval);
    }

    registerInterval = setInterval(async () => {
        if (!registerVideo.videoWidth) {
            return;
        }

        const displaySize = { width: registerVideo.videoWidth, height: registerVideo.videoHeight };
        faceapi.matchDimensions(registerOverlay, displaySize);

        const detections = await faceapi
            .detectAllFaces(registerVideo, new faceapi.TinyFaceDetectorOptions())
            .withFaceLandmarks()
            .withFaceDescriptors();

        latestDetection = detections.length === 1 ? detections[0] : null;
        const resizedDetections = faceapi.resizeResults(detections, displaySize);
        const context = registerOverlay.getContext("2d");
        context.clearRect(0, 0, registerOverlay.width, registerOverlay.height);
        drawGuideEllipse(context, registerOverlay.width, registerOverlay.height, detections.length === 1 && faceInsideGuide(detections[0].detection.box, registerOverlay.width, registerOverlay.height));

        resizedDetections.forEach((detection) => {
            new faceapi.draw.DrawBox(detection.detection.box, {
                label: detections.length === 1 ? "Khuon mat hop le" : "Can 1 khuon mat",
            }).draw(registerOverlay);
        });

        if (detections.length === 1) {
            if (faceInsideGuide(detections[0].detection.box, registerOverlay.width, registerOverlay.height)) {
                updateStatus(`San sang chup mau ${capturedDescriptors.length + 1}/${REQUIRED_SAMPLES}.`);
            } else {
                updateStatus("Can dua khuon mat vao dung khung elip.");
            }
        } else if (detections.length === 0) {
            updateStatus("Khong tim thay khuon mat.");
        } else {
            updateStatus("Phat hien nhieu hon 1 khuon mat.");
        }
    }, 400);
}

async function bootRegisterFlow() {
    try {
        if (!registerModelsLoaded) {
            modelStatus.textContent = "Dang tai model nhan dien...";
            await loadFaceModels();
        }
        await startRegisterCamera();
        await startPreviewDetection();
        updateStatus(`Camera da bat. Hay chup du ${REQUIRED_SAMPLES} mau.`);
    } catch (error) {
        updateStatus(error.message || "Khong the khoi dong camera dang ky.");
    }
}

captureFaceButton?.addEventListener("click", () => {
    if (!latestDetection) {
        updateStatus("Chua co khuon mat hop le de chup.");
        return;
    }
    if (capturedDescriptors.length >= REQUIRED_SAMPLES) {
        updateStatus(`Da du ${REQUIRED_SAMPLES} mau. Bam Dat lai neu muon chup lai.`);
        return;
    }

    const snapshotCanvas = snapshotCurrentFrameCanvas();
    const quality = evaluateImageQuality(snapshotCanvas, latestDetection);
    if (!quality.ok) {
        updateStatus(quality.message);
        return;
    }

    const descriptor = normalizeDescriptor(Array.from(latestDetection.descriptor));
    if (capturedDescriptors.length > 0) {
        const minDistance = Math.min(
            ...capturedDescriptors.map((existing) => descriptorDistance(existing, descriptor))
        );
        if (minDistance < MIN_DESCRIPTOR_DISTANCE) {
            updateStatus("Mau moi qua giong mau truoc. Hay doi goc mat nhe roi chup lai.");
            return;
        }
    }

    const faceSampleCanvas = createFaceSampleCanvas(snapshotCanvas, latestDetection);

    capturedDescriptors.push(descriptor);
    capturedSamples.push(faceSampleCanvas.toDataURL("image/jpeg", 0.92));
    syncHiddenFields();
    renderSampleGrid();

    if (capturedDescriptors.length === REQUIRED_SAMPLES) {
        updateStatus(`Da luu du ${REQUIRED_SAMPLES} mau. Ban co the luu sinh vien.`);
    } else {
        updateStatus(`Da luu mau ${capturedDescriptors.length}/${REQUIRED_SAMPLES}.`);
    }
});

resetFaceButton?.addEventListener("click", () => {
    capturedDescriptors = [];
    capturedSamples = [];
    latestDetection = null;
    syncHiddenFields();
    renderSampleGrid();
    updateStatus("Da xoa tat ca mau. Bat dau chup lai tu dau.");
});

startRegisterCameraButton?.addEventListener("click", async () => {
    await bootRegisterFlow();
});

studentForm?.addEventListener("submit", (event) => {
    if (capturedDescriptors.length !== REQUIRED_SAMPLES || capturedSamples.length !== REQUIRED_SAMPLES) {
        event.preventDefault();
        updateStatus(`Can chup du ${REQUIRED_SAMPLES} mau khuon mat truoc khi luu.`);
    }
});

window.addEventListener("beforeunload", () => {
    stopRegisterCamera();
});

renderSampleGrid();
capturedSamples = parseBootstrapJson("initial-face-samples");
capturedDescriptors = parseBootstrapJson("initial-face-descriptors");
renderSampleGrid();
syncHiddenFields();
if (capturedSamples.length === REQUIRED_SAMPLES && capturedDescriptors.length === REQUIRED_SAMPLES) {
    updateStatus(`Da tai san ${REQUIRED_SAMPLES} mau khuon mat hien co. Bam Dat lai neu muon chup lai.`);
}
loadFaceModels().catch(() => {
    modelStatus.textContent = "Khong tai duoc model nhan dien. Can Internet de nap model face-api.js.";
});
